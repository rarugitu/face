// A service worker: browsers run it beside the pages of Face. It only helps when a page cannot be
// loaded, and then shows the one below. It stores nothing, so nobody gets an old version of Face, and
// no photo or name stays on the device. Everything but opening a page goes past it.
/* global self, fetch, Response, URL */

// The colours are those of style.css, and the setting for the language is that of src/text/index.ts.
const PAGE = `<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <meta name="color-scheme" content="light dark" />
    <meta name="theme-color" content="#ffffff" media="(prefers-color-scheme: light)" />
    <meta name="theme-color" content="#16181c" media="(prefers-color-scheme: dark)" />
    <title>Face</title>
    <style>
      :root {
        color-scheme: light dark;
        background: light-dark(#ffffff, #16181c);
        color: light-dark(#1b1d21, #eceef1);
        font-family: system-ui, sans-serif;
        line-height: 1.5;
      }
      main { max-width: 26rem; margin: 20vh auto 0; padding: 0 1.5rem; text-align: center; }
      svg { width: 5rem; }
      h1 { font-size: 1.5rem; }
      button {
        min-height: 2.75rem;
        padding: 0 1.5rem;
        border: 0;
        border-radius: 0.375rem;
        background: light-dark(#1d4ed8, #a8c5ff);
        color: light-dark(#ffffff, #10203f);
        font: inherit;
      }
      button:focus-visible { outline: 3px solid currentcolor; outline-offset: 3px; }
    </style>
  </head>
  <body>
    <main>
      <svg viewBox="0 0 64 64" aria-hidden="true">
        <rect width="64" height="64" rx="14" fill="#1d4ed8" />
        <g fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round" stroke-linejoin="round">
          <path d="M12 22v-5a5 5 0 0 1 5-5h5M42 12h5a5 5 0 0 1 5 5v5M52 42v5a5 5 0 0 1-5 5h-5M22 52h-5a5 5 0 0 1-5-5v-5" />
          <path d="M23 38c4 6.5 14 6.5 18 0" />
        </g>
        <g fill="#fff"><circle cx="24.5" cy="27" r="3.5" /><circle cx="39.5" cy="27" r="3.5" /></g>
      </svg>
      <h1></h1>
      <p></p>
      <button type="button"></button>
    </main>
    <script>
      const TEXTS = {
        en: [
          "No connection to Face",
          "Your photos are not stored on this device, so Face needs a connection to show them. Check the internet connection. This page opens again by itself once you are back online.",
          "Try again",
        ],
        pl: [
          "Brak połączenia z Face",
          "Zdjęcia nie są zapisane na tym urządzeniu, więc Face potrzebuje połączenia, żeby je pokazać. Sprawdź połączenie z internetem. Gdy wróci, strona otworzy się sama.",
          "Spróbuj ponownie",
        ],
      };
      let chosen = null;
      try {
        chosen = localStorage.getItem("face-language");
      } catch {}
      const wanted = [chosen, ...navigator.languages.map((name) => name.toLowerCase().split("-")[0])];
      const language = wanted.find((code) => code && Object.hasOwn(TEXTS, code)) ?? "en";
      document.documentElement.lang = language;
      ["h1", "p", "button"].forEach((name, index) => {
        document.querySelector(name).textContent = TEXTS[language][index];
      });
      const again = () => location.reload();
      document.querySelector("button").addEventListener("click", again);
      addEventListener("online", again);
      // An installed app that someone comes back to has no button of a browser for this.
      document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible" && navigator.onLine) again();
      });
    </script>
  </body>
</html>
`;

const noConnection = () =>
  new Response(PAGE, {
    status: 503,
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "no-store",
      "Content-Security-Policy":
        "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'",
    },
  });

// A new version counts at once, also for pages that are open.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) =>
  event.waitUntil(self.clients.claim()),
);

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.mode !== "navigate") return;
  // Downloads, and the way to iam and back.
  if (new URL(request.url).pathname.startsWith("/api/")) return;
  event.respondWith(fetch(request).catch(noConnection));
});
