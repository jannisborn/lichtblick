"""Read-only loopback FTPS with a temporary test CA."""

import logging
import secrets
import threading
from contextlib import contextmanager

import trustme
from pyftpdlib.authorizers import DummyAuthorizer
from pyftpdlib.handlers import TLS_FTPHandler
from pyftpdlib.ioloop import IOLoop
from pyftpdlib.servers import FTPServer


@contextmanager
def server_fixture(tmp, root, *, machine=True):
    ca = trustme.CA()
    cert = ca.issue_cert("127.0.0.1")
    cert.private_key_pem.write_to_path(tmp / "key.pem")
    cert.cert_chain_pems[0].write_to_path(tmp / "cert.pem")
    ca.cert_pem.write_to_path(tmp / "ca.pem")
    password = secrets.token_hex(16)
    auth = DummyAuthorizer()
    auth.add_user("reader", password, str(root), perm="elr")
    commands = []

    class Handler(TLS_FTPHandler):
        authorizer = auth
        certfile = str(tmp / "cert.pem")
        keyfile = str(tmp / "key.pem")
        tls_control_required = True
        tls_data_required = True
        auth_failed_timeout = 0

        def pre_process_command(self, line, cmd, arg):
            commands.append(cmd)
            return super().pre_process_command(line, cmd, arg)

        # Emulate legacy LIST servers that need an explicit UTF-8 opt-in.
        encoding = "utf-8" if machine else "latin-1"

        def ftp_OPTS(self, line):
            if line.upper() == "UTF8 ON":
                if machine:
                    return self.respond("502 UTF8 already enabled")
                self.encoding = "utf-8"
                return self.respond("200 UTF8 enabled")
            return super().ftp_OPTS(line)

        def ftp_MLSD(self, path):
            if not machine:
                return self.respond("502 MLSD unsupported")
            return super().ftp_MLSD(path)

    logger = logging.getLogger("pyftpdlib")
    disabled = logger.disabled
    logger.disabled = True
    server = FTPServer(("127.0.0.1", 0), Handler, ioloop=IOLoop())
    env = {
        "FTPS_HOST": "127.0.0.1",
        "FTPS_PORT": str(server.socket.getsockname()[1]),
        "FTPS_USER": "reader",
        "FTPS_PASSWORD": password,
        "FTPS_ROOT": "/",
        "FTPS_CA_FILE": str(tmp / "ca.pem"),
    }
    stop = threading.Event()

    def serve():
        while not stop.is_set():
            server.ioloop.loop(timeout=0.05, blocking=False)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield env, commands
    finally:
        stop.set()
        thread.join()
        server.close_all()
        logger.disabled = disabled
