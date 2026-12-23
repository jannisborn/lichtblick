// Network-only. Never put API responses, credentials or photos in Cache Storage.
self.addEventListener("fetch", (event) => {
  if (event.request.mode === "navigate") {
    event.respondWith(
      fetch(event.request).catch(
        () =>
          new Response(
            '<html lang="de"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><body style="font:18px system-ui;padding:10%">Keine Verbindung zu Lichtblick. <a href="/">Erneut versuchen</a></body></html>',
            { headers: { "Content-Type": "text/html" } },
          ),
      ),
    );
  }
});
