import { useEffect, useRef, useState, useMemo } from "react";
import { createRoot } from "react-dom/client";
import { useVirtualizer } from "@tanstack/react-virtual";
import {
  CalendarDays,
  ChevronRight,
  Folder,
  Images,
  LogOut,
  Moon,
  Search,
  Sun,
  RefreshCw,
  ImageOff,
  ArrowLeft,
  ArrowDownNarrowWide,
  ArrowDownWideNarrow,
  X,
  LockKeyhole,
} from "lucide-react";
import PhotoSwipe from "photoswipe";
import "photoswipe/style.css";
import "./style.css";

type Photo = {
  id: number;
  path: string;
  taken: string;
  width: number;
  height: number;
  modified: number;
};
type Status = { state: string; count: number };
const url = (p: Photo, k = "thumb") =>
  "/api/image/" + p.id + "/" + k + "?v=" + p.modified;
const monthName = (i: number) =>
  new Date(2020, i, 1).toLocaleString("de", { month: "long" });
const dayName = (d: string) =>
  new Date(d + "T12:00").toLocaleDateString("de", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  });
let viewer: PhotoSwipe | undefined;
async function api(path: string, body?: object) {
  const r = await fetch(
    "/api/" + path,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {},
  );
  if (r.status === 401 && path !== "login")
    window.dispatchEvent(new Event("locked"));
  if (path === "login" && r.status === 429) {
    const seconds = Number(r.headers.get("Retry-After"));
    if (!seconds) throw Error("Zu viele Anfragen. Bitte kurz warten.");
    const until = new Date(Date.now() + seconds * 1000).toLocaleString("de-DE", {
      dateStyle: "short",
      timeStyle: "short",
    });
    throw Error(`Drei Fehlversuche. Anmeldung über diese IP bis ${until} gesperrt.`);
  }
  if (!r.ok)
    throw Error(
      r.status === 401
        ? "Passwort stimmt nicht."
        : "Verbindung fehlgeschlagen.",
    );
  return r.json();
}
function Brand() {
  return (
    <div className="brand">
      <img width="38" height="38" src="/192.png" alt="" />
      Lichtblick
    </div>
  );
}
function Login({ refresh }: { refresh: () => void }) {
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  return (
    <main className="login">
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            await api("login", {
              password: new FormData(e.currentTarget).get("password"),
            });
            refresh();
          } catch (e) {
            setError((e as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        <Brand />
        <h1>Deine Fotos</h1>
        <label>
          Passwort
          <input
            type="password"
            autoComplete="current-password"
            name="password"
            required
          />
        </label>
        {error && <p role="alert">{error}</p>}
        <button disabled={busy} className="primary">
          <LockKeyhole />
          {busy ? "Anmelden …" : "Galerie öffnen"}
        </button>
      </form>
    </main>
  );
}
function slide(p: Photo) {
  const scale = Math.min(1, 1920 / Math.max(p.width, p.height));
  return {
    src: url(p, "preview"),
    msrc: url(p),
    width: Math.round(p.width * scale),
    height: Math.round(p.height * scale),
    alt: p.path,
  };
}
function openViewer(photos: Photo[], index: number, next: () => void) {
  const box = new PhotoSwipe({
    dataSource: photos.map(slide),
    index,
    loop: false,
    preload: [0, 1],
    bgOpacity: 1,
    showHideAnimationType: "fade",
    closeTitle: "Schließen",
    zoomTitle: "Zoom",
    arrowPrevTitle: "Zurück",
    arrowNextTitle: "Weiter",
    errorMsg: "Vorschau nicht verfügbar",
  });
  viewer = box;
  box.addFilter("placeholderSrc", (src, content) => content.data.msrc || src);
  box.addFilter("contentErrorElement", (message, content) => {
    if (content.data.msrc) {
      const fallback = new Image();
      fallback.src = content.data.msrc;
      fallback.alt = content.data.alt || "";
      fallback.style.cssText =
        "display:block;margin:auto;max-height:70vh;max-width:90vw";
      message.prepend(fallback);
    }
    return message;
  });
  box.on("uiRegister", () => {
    box.ui?.registerElement({
      name: "original",
      order: 8,
      isButton: false,
      tagName: "a",
      html: "↓ Original",
      onInit: (el) => {
        box.on("change", () => {
          const src = box.getItemData(box.currIndex).src;
          if (src) {
            el.setAttribute("href", src.replace("/preview", "/original"));
            el.setAttribute("download", "");
          }
        });
      },
    });
  });
  box.on("change", () => {
    if (box.currIndex >= box.getNumItems() - 4) next();
  });
  box.on("destroy", () => {
    viewer = undefined;
  });
  box.init();
}
function Tile({ photo, click }: { photo: Photo; click: () => void }) {
  const [failed, setFailed] = useState(false);
  return (
    <button
      className="tile"
      onClick={failed ? () => setFailed(false) : click}
      title={photo.path}
    >
      {failed ? (
        <>
          <ImageOff />
          Neu laden
        </>
      ) : (
        <img
          loading="lazy"
          decoding="async"
          src={url(photo)}
          alt={photo.path}
          onError={() => setFailed(true)}
        />
      )}
    </button>
  );
}

function Grid({
  children,
  newest,
  filter,
  state,
  revision,
}: {
  children: React.ReactNode;
  newest: boolean;
  filter: string;
  state: Status;
  revision: number;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const above = useRef<HTMLDivElement>(null);
  const [offset, setOffset] = useState(0);
  const [width, setWidth] = useState(360),
    [list, setList] = useState<Photo[]>([]),
    [more, setMore] = useState(true),
    [error, setError] = useState(false);
  const [history, setHistory] = useState<string[]>([""]);
  const busy = useRef(false);
  const cols = width < 530 ? 3 : Math.max(4, Math.floor(width / 178));
  const size = (width + 5) / cols;
  const rows = useMemo(() => {
    const result: { start: number; day: string; items: Photo[] }[] = [];
    let last = "";
    list.forEach((p, i) => {
      const day = p.taken.slice(0, 10);
      if (day !== last || result.at(-1)?.items.length === cols)
        result.push({ start: i, day: day !== last ? day : "", items: [] });
      result.at(-1)!.items.push(p);
      last = day;
    });
    return result;
  }, [list, cols]);
  const virtual = useVirtualizer({
    count: rows.length,
    scrollMargin: offset,
    getScrollElement: () => ref.current,
    estimateSize: (i) => size + (rows[i].day ? 59 : 0),
    overscan: 2,
  });
  useEffect(() => {
    const scroll = ref.current!;
    const header = above.current!;
    const obs = new ResizeObserver(() => {
      setWidth(scroll.clientWidth);
      setOffset(header.offsetHeight);
    });
    obs.observe(header);
    obs.observe(scroll);
    return () => obs.disconnect();
  }, []);
  useEffect(() => virtual.measure(), [width, list]);
  const visible = virtual.getVirtualItems();
  const end = visible.at(-1)?.index ?? 0;
  const cursor = (p: Photo) =>
    "&before=" + encodeURIComponent(p.taken) + "&last=" + p.id;
  const active = useRef(true);
  useEffect(
    () => () => {
      active.current = false;
    },
    [],
  );
  const current = useRef({ list, more, error, history });
  current.current = { list, more, error, history };
  async function next() {
    const { list, more, history } = current.current;
    if (busy.current || !more || list.length >= 300) return;
    busy.current = true;
    const initialBox = viewer;
    try {
      const page: { items: Photo[]; more: boolean } = await api(
        "photos?" +
          filter +
          (list.length ? cursor(list.at(-1)!) : history.at(-1)),
      );
      if (!active.current) return;
      setList([...list, ...page.items]);
      setMore(page.more);
      setError(false);
      const box = viewer;
      if (
        box &&
        (!initialBox || box === initialBox) &&
        Array.isArray(box.options.dataSource)
      ) {
        box.options.dataSource.push(...page.items.map(slide));
        if (page.items.length) {
          box.refreshSlideContent(box.currIndex + 1);
          box.dispatch("change");
        }
      }
    } catch {
      setError(true);
    } finally {
      busy.current = false;
    }
  }
  useEffect(() => {
    if (!error && end >= rows.length - 3) next();
  }, [end, list, error, history]);
  function jump(h: string[]) {
    setHistory(h);
    setList([]);
    setMore(true);
    ref.current!.scrollTop = 0;
  }
  return (
    <div className="scroll" ref={ref}>
      <div ref={above}>
        {children}
        {history.length > 1 && (
          <button onClick={() => jump(history.slice(0, -1))}>
            ← {newest ? "Neuere" : "Ältere"} Bilder
          </button>
        )}
      </div>
      <div style={{ height: virtual.getTotalSize(), position: "relative" }}>
        {visible.map(({ index, start }) => {
          const row = rows[index];
          return (
            <div
              key={index}
              className="row"
              style={{ transform: `translateY(${start - offset}px)` }}
            >
              {row.day && <h2>{dayName(row.day)}</h2>}
              <div
                className="tiles"
                style={{ gridTemplateColumns: "repeat(" + cols + ",1fr)" }}
              >
                {row.items.map((p, i) => (
                  <Tile
                    key={p.id + ":" + revision}
                    photo={p}
                    click={() => openViewer(list, row.start + i, next)}
                  />
                ))}
              </div>
            </div>
          );
        })}
      </div>
      <div className="foot">
        {error ? (
          <button onClick={next}>
            <RefreshCw />
            Erneut versuchen
          </button>
        ) : more ? (
          list.length >= 300 ? (
            <button onClick={() => jump([...history, cursor(list.at(-1)!)])}>
              {newest ? "Ältere" : "Neuere"} Bilder →
            </button>
          ) : (
            "Fotos laden …"
          )
        ) : !list.length ? (
          state.state === "scanning" ? (
            "Fotos werden eingelesen …"
          ) : (
            "Keine Fotos gefunden"
          )
        ) : (
          ""
        )}
      </div>
    </div>
  );
}
function Folders({ parent, go }: { parent: string; go: (s: string) => void }) {
  const [paths, setPaths] = useState<string[]>([]),
    [more, setMore] = useState(false),
    [error, setError] = useState(false);
  async function load() {
    try {
      const p = await api(
        "folders?" + new URLSearchParams({ parent, after: paths.at(-1) || "" }),
      );
      setPaths([...paths, ...p.items]);
      setMore(p.more);
      setError(false);
    } catch {
      setError(true);
    }
  }
  useEffect(() => {
    load();
  }, []);
  return (
    <div className="folders">
      {parent && (
        <button onClick={() => go(parent.split("/").slice(0, -1).join("/"))}>
          <ArrowLeft />
          Zurück
        </button>
      )}
      {paths.map((path) => (
        <button key={path} onClick={() => go(path)}>
          <Folder />
          <span>{path.split("/").at(-1)}</span>
          <ChevronRight />
        </button>
      ))}
      {(more || error) && (
        <button onClick={load}>{error ? "Neu laden" : "Mehr …"}</button>
      )}
    </div>
  );
}
const messages: Record<string, string> = {
  offline: "NAS nicht erreichbar · Gespeicherte Bilder bleiben verfügbar",
  paused: "Einlesen pausiert",
  review: "Viele Dateien fehlen · Index geschützt",
  error: "Einlesen fehlgeschlagen",
  scanning: "Fotos werden eingelesen …",
  starting: "Galerie startet …",
};
function App() {
  const [state, setState] = useState<Status | null>(),
    [failed, setFailed] = useState(false);
  const [dark, setDark] = useState(() =>
    localStorage.theme
      ? localStorage.theme === "dark"
      : matchMedia("(prefers-color-scheme: dark)").matches,
  );
  const [folder, go] = useState<string | null>(null),
    [search, setSearch] = useState(""),
    [q, setQ] = useState(""),
    [date, setDate] = useState(""),
    [newest, setNewest] = useState(false),
    [rev, bump] = useState(0);
  const refresh = () =>
    api("status")
      .then((s) => {
        setState(s);
        setFailed(false);
      })
      .catch((e) => setFailed(e.message !== "Passwort stimmt nicht."));
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    localStorage.theme = dark ? "dark" : "light";
  }, [dark]);
  useEffect(() => {
    const lock = () => {
      viewer?.destroy();
      setState(null);
      setSearch("");
      go(null);
      setDate("");
    };
    window.addEventListener("locked", lock);
    refresh();
    window.addEventListener("online", refresh);
    window.addEventListener("pageshow", (e) => {
      if (e.persisted) location.reload();
    });
  }, []);
  useEffect(() => {
    if (state) {
      const t = setInterval(
        refresh,
        state.state === "scanning" || state.state === "starting" ? 5000 : 60000,
      );
      return () => clearInterval(t);
    }
  }, [state?.state]);
  useEffect(() => {
    const t = setTimeout(() => setQ(search.trim()), 260);
    return () => clearTimeout(t);
  }, [search]);
  if (state === null) return <Login refresh={refresh} />;
  if (!state)
    return (
      <main className="login">
        {failed ? (
          <button onClick={refresh}>Keine Verbindung · Neu laden</button>
        ) : (
          <Brand />
        )}
      </main>
    );
  const params = new URLSearchParams({ q, month: date });
  if (newest) params.set("newest", "true");
  if (folder !== null) params.set("folder", folder);
  const filter = params.toString();
  const year = date.slice(0, 4);
  return (
    <main className="app">
      <header>
        <Brand />
        <nav>
          {[
            ["Fotos", Images],
            ["Ordner", Folder],
          ].map(([label, Icon], i) => (
            <button
              key={i}
              aria-pressed={(folder !== null) === !!i}
              onClick={() => go(i ? "" : null)}
            >
              <Icon />
              {String(label)}
            </button>
          ))}
        </nav>
        <div className="actions">
          <button aria-label="Farbschema" onClick={() => setDark(!dark)}>
            {dark ? <Sun /> : <Moon />}
          </button>
          <button
            aria-label="Abmelden"
            onClick={() =>
              api("logout", {})
                .then(() => location.reload())
                .catch(() => setFailed(true))
            }
          >
            <LogOut />
          </button>
        </div>
      </header>
      <section>
        <div className="title">
          <h1>{folder === null ? "Alle Fotos" : folder || "Ordner"}</h1>
          {folder === null && (
            <span>{state.count.toLocaleString("de")} Fotos</span>
          )}
          <button
            className="sort"
            aria-label={newest ? "Älteste zuerst anzeigen" : "Neueste zuerst anzeigen"}
            title="Reihenfolge umkehren"
            onClick={() => setNewest(!newest)}
          >
            {newest ? <ArrowDownWideNarrow /> : <ArrowDownNarrowWide />}
            {newest ? "Neueste" : "Älteste"} zuerst
          </button>
          <button
            aria-label="Aktualisieren"
            onClick={() => {
              refresh();
              bump(rev + 1);
            }}
          >
            <RefreshCw />
          </button>
        </div>
        <div className="filters">
          <label className="search">
            <Search />
            <input
              aria-label="Suchen"
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={
                folder === null
                  ? "Datei, Ordner oder Datum"
                  : "Inklusive Unterordner suchen"
              }
            />
          </label>
          <div className="date">
            <CalendarDays />
            <select
              aria-label="Jahr"
              value={year}
              onChange={(e) => setDate(e.target.value)}
            >
              <option value="">Jahr</option>
              {Array.from(
                { length: 130 },
                (_, i) => new Date().getFullYear() - i,
              ).map((y) => (
                <option key={y}>{y}</option>
              ))}
            </select>
            <select
              aria-label="Monat"
              value={date.slice(5)}
              onChange={(e) =>
                setDate(
                  e.target.value
                    ? (year || new Date().getFullYear()) + "-" + e.target.value
                    : year,
                )
              }
            >
              <option value="">Monat</option>
              {Array.from({ length: 12 }, (_, i) => (
                <option key={i} value={String(i + 1).padStart(2, "0")}>
                  {monthName(i)}
                </option>
              ))}
            </select>
            {date && (
              <button aria-label="Datum löschen" onClick={() => setDate("")}>
                <X />
              </button>
            )}
          </div>
        </div>
        {(failed || messages[state.state]) && (
          <small role="status">
            {failed
              ? "Keine Verbindung · Bitte erneut laden"
              : messages[state.state]}
          </small>
        )}
      </section>
      <Grid
        key={
          filter +
          ":" +
          rev +
          ":" +
          (state.state === "ready" || state.count === 0)
        }
        newest={newest}
        filter={filter}
        state={state}
        revision={rev}
      >
        {folder !== null && !q && <Folders parent={folder} go={go} />}
      </Grid>
    </main>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
if ("serviceWorker" in navigator && import.meta.env.PROD)
  navigator.serviceWorker.register("/sw.js");
