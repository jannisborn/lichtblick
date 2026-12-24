"""Read-only, explicit FTPS with passive, certificate-verified data connections."""

import ftplib
import os
import ssl
import time
from contextlib import contextmanager, suppress
from datetime import UTC, datetime, timedelta
from queue import Empty, Full, LifoQueue


def validate(path):
    if any(c in path for c in "\r\n\0\\") or any(
        p in ("", ".", "..") for p in path.split("/")
    ):
        raise ValueError("Invalid FTP path")


class Connection(ftplib.FTP_TLS):
    def ntransfercmd(self, cmd, rest=None):
        # Some FTPS servers require the data socket to resume the control TLS session.
        sock, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        try:
            return self.context.wrap_socket(
                sock, server_hostname=self.host, session=self.sock.session
            ), size
        except BaseException:
            sock.close()
            raise


def parse_entry(line, machine):
    if machine:
        raw, _, name = line.partition(" ")
        facts = dict(pair.split("=", 1) for pair in raw.lower().rstrip(";").split(";"))
        kind = facts["type"]
        if kind in ("pdir", "cdir"):
            return None
        if kind == "dir":
            return name, None, None
        if kind != "file":
            raise ValueError
        size = int(facts["size"])
        date = datetime.strptime(facts["modify"][:14], "%Y%m%d%H%M%S").replace(
            tzinfo=UTC
        )
    else:
        # Older appliances expose Unix LIST only. Old entries have day precision.
        mode, _, _, _, length, month, day, when, name = line.split(None, 8)
        if name in (".", "..") or mode.startswith("l"):
            return None
        if mode.startswith("d"):
            return name, None, None
        if not mode.startswith("-"):
            raise ValueError
        size = int(length)
        today = datetime.now()
        year = today.year if ":" in when else int(when)
        clock = when if ":" in when else "00:00"
        date = datetime.strptime(f"{year} {month} {day} {clock}", "%Y %b %d %H:%M")
        if date > today + timedelta(days=1) and ":" in when:
            date = date.replace(year=year - 1)
    if not 0 <= size < 2**63:
        raise ValueError
    return name, size, int(date.timestamp()) * 1_000_000_000


class Transfer:
    """Detect premature EOF even when the FTP server omits the transfer size."""

    def __init__(self, stream, size):
        self.stream = stream
        self.remaining = size

    def read(self, n):
        data = self.stream.read(n)
        self.remaining -= len(data)
        if self.remaining < 0 or (len(data) < n and self.remaining):
            raise OSError("Unexpected FTPS file size")
        return data


class FTPS:
    def __init__(self):
        self.host = os.environ["FTPS_HOST"]
        self.port = int(os.getenv("FTPS_PORT", "21"))
        self.user = os.environ["FTPS_USER"]
        self.password = os.environ["FTPS_PASSWORD"]
        self.root = os.getenv("FTPS_ROOT", "/").replace("\\", "/").strip("/")
        if self.root:
            validate(self.root)
        if (
            not all((self.host, self.user, self.password))
            or not 1 <= self.port <= 65535
        ):
            raise ValueError("Check FTPS configuration")
        self.identity = f"ftps://{self.user}@{self.host}:{self.port}/{self.root}"
        self.context = ssl.create_default_context(cafile=os.getenv("FTPS_CA_FILE"))
        self.idle = LifoQueue(maxsize=2)
        self.machine = True

    def close(self):
        with suppress(Empty):
            while True:
                self.idle.get_nowait().close()

    @contextmanager
    def connection(self):
        try:
            ftp = self.idle.get_nowait()
            if time.monotonic() - ftp.last_used > 15:
                ftp.close()
                raise Empty
        except Empty:
            ftp = Connection(context=self.context, timeout=20)
        stage = "data transfer"
        try:
            if ftp.sock is None:
                stage = "connection (host and port)"
                ftp.connect(self.host, self.port)
                stage = "explicit TLS and login"
                ftp.login(self.user, self.password)
                stage = "encrypted data channel"
                ftp.prot_p()
                # FRITZ!Box sends legacy filenames until UTF-8 is enabled per login.
                with suppress(ftplib.error_perm):
                    ftp.voidcmd("OPTS UTF8 ON")
                ftp.voidcmd("TYPE I")
                if self.root:
                    stage = "photo folder (FTPS_ROOT and permissions)"
                    ftp.cwd("/" + self.root)
                stage = "passive transfer or directory listing"
            yield ftp
            ftp.last_used = time.monotonic()
            try:
                self.idle.put_nowait(ftp)
            except Full:
                ftp.close()
        except ftplib.all_errors as error:
            ftp.close()
            if isinstance(error, ssl.SSLCertVerificationError):
                stage = "certificate verification (hostname and trust chain)"
            raise ConnectionError(f"FTPS failed during {stage}.") from None
        except BaseException:
            ftp.close()
            raise

    def entries(self, folder):
        if folder:
            validate(folder)
        arg = " " + folder if folder else ""
        with self.connection() as ftp:
            if self.machine:
                try:
                    sock = ftp.transfercmd("MLSD" + arg)
                except ftplib.error_perm as e:
                    if str(e)[:3] not in ("500", "501", "502", "504"):
                        raise
                    self.machine = False
            if not self.machine:
                sock = ftp.transfercmd("LIST" + arg)
            with sock, sock.makefile("rb") as stream:
                while raw := stream.readline(16385):
                    if len(raw) > 16384 or not raw.endswith(b"\n"):
                        raise OSError("Truncated FTPS listing")
                    try:
                        line = raw.decode().rstrip("\r\n")
                        entry = parse_entry(line, self.machine)
                        if entry:
                            name = entry[0]
                            validate(name)
                            if "/" in name:
                                raise ValueError
                            yield entry
                    except (ValueError, KeyError, OverflowError):
                        raise OSError("Invalid FTPS listing") from None
            ftp.voidresp()

    @contextmanager
    def original(self, row):
        validate(row["path"])
        with self.connection() as ftp:
            sock, size = ftp.ntransfercmd("RETR " + row["path"])
            with sock, sock.makefile("rb") as stream:
                if size is not None and size != row["size"]:
                    raise OSError("File changed")
                transfer = Transfer(stream, row["size"])
                yield transfer
            # A header-only read can end with 426. Reuse the control
            # connection only when a new NOOP gets its own 200 reply.
            try:
                ftp.voidresp()
            except ftplib.error_temp as error:
                if not transfer.remaining or not str(error).startswith("426"):
                    raise
                if not ftp.voidcmd("NOOP").startswith("200"):
                    ftp.close()


def check():
    try:
        share = FTPS()
        count = sum(1 for _ in share.entries(""))
        print(f"FTPS OK: {count} entries in configured folder.")
        share.close()
    except ConnectionError as error:
        raise SystemExit(str(error)) from None
    except (OSError, ValueError, KeyError):
        raise SystemExit("Check FTPS configuration and CA file.") from None


if __name__ == "__main__":
    check()
