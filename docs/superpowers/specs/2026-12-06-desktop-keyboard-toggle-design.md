# Desktop keyboard toggle for the browser terminal

Date: 2026-12-06
Status: approved (2026-12-06)
Size: small change

## Intent

The bundled ttyd-mobile frontend always renders its on-screen keyboard, so on a
laptop or desktop it consumes roughly half the viewport for both `/shell` and
`/claude`. Add a small floating toggle that is hidden by default on
mouse-driven screens while phones and tablets keep the keyboard.

## Goals

- The toggle works on both `/shell` and `/claude` (they share one frontend).
- First visit: keyboard hidden when the primary pointer is fine (mouse),
  shown when the primary pointer is coarse (touch).
- The user can show or hide the keyboard at any time; the choice persists in
  the browser (`localStorage`).
- Hiding the keyboard returns the space to the terminal and makes xterm refit.

## Non-goals

- No change to the pinned ttyd-mobile 1.7.9 binary or its npm frontend build.
- No server-side or per-user setting; the preference is per-browser.
- No other terminal UI redesign.

## Constraints found during investigation

- Upstream 1.7.9 (newest tag) has no option to disable the keyboard: the
  `Terminal` component always mounts `<Keyboard>`, and `.keyboard` is
  `display:flex` with no media query or toggle.
- ttyd serves its single self-contained `index.html` (inline JS/CSS) through
  `scripts/terminal-router.py`, which already buffers the full upstream body,
  so the router is the natural injection point.
- When the browser sends `Accept-Encoding: gzip`, libwebsockets may
  stream-compress the page. The router must request the index without that
  header so it receives plain HTML to edit.
- The terminal component only refits on window/`visualViewport` resize events,
  so the injected script must dispatch one after toggling.

## Approach chosen (option 2)

Inject a self-contained snippet into the terminal index response inside
`scripts/terminal-router.py`:

- `<style>` for a small translucent top-right ⌨ button and
  `html.hc-kb-hidden .keyboard { display: none !important; }`.
- `<button class="hc-kb-toggle" aria-label="Toggle keyboard">⌨</button>`.
- `<script>` that reads `localStorage["holyclauder.keyboard"]`; if unset,
  defaults to hidden when `matchMedia("(hover: hover) and (pointer: fine)")`
  matches. Clicking flips the class, saves the choice, and dispatches a
  `resize` event so `updateViewport()` refits xterm.

Router changes:

- For the index GET, strip `Accept-Encoding` from the forwarded request and
  pass `skip_auto_headers=("Accept-Encoding",)` so aiohttp does not add its own
  default; otherwise libwebsockets receives `gzip, deflate` and compresses the
  page anyway.
- If the response is still compressed (defense in depth), decompress gzip
  before injecting; skip injection for unknown encodings and log it.
- Replace upstream `content-length`/`content-encoding` headers with the
  rewritten body's length (aiohttp computes it for `web.Response`).
- Inject only for the terminal index (`GET /shell/` or `/claude/`, optionally with
  a query): the style before `</head>` and the control before `</body>`; leave
  every other response, including ttyd's HTML 404 pages, byte-for-byte
  untouched.

The alternative (patch `html/src` and rebuild with npm, or rewrite the gzipped
`src/html.h` blob) was rejected: it forks a pinned third-party artifact and
adds a Node build stage or fragile blob editing for a small UI change.

## Files

- `scripts/terminal_router_html.py` — dependency-free module holding the snippet,
  `inject_keyboard_toggle()`, and `rewrite_index_html()` so the rewrite is unit
  testable without aiohttp.
- `scripts/terminal-router.py` — strips `Accept-Encoding` on the index GET and
  calls the rewriter on `text/html` responses, dropping `Content-Encoding` when
  the body was decompressed.
- `Dockerfile` — copies the helper next to `terminal-router.py` in
  `/usr/local/bin/`.
- `tests/terminal-router-keyboard.test.mjs` — contract and behavior tests run by
  `node --test`.

## Verification

- `taskset -c 0-3 node --test tests/terminal-router-keyboard.test.mjs`.
- Rebuild the image and run the stack; in Chrome on a desktop the keyboard is
  hidden, the ⌨ button shows/hides it, xterm refits, and a reload keeps the
  choice. With DevTools touch emulation the keyboard is shown by default.
  Repeat on both `/shell` and `/claude`.
- Existing smoke tests (`ttyd_runtime`, `compose_contract_smoke`) must still
  pass.

## Decisions left to the builder

- Button placement is top-right so it never covers the keyboard's bottom row.
- `localStorage` key `holyclauder.keyboard` with values `shown` / `hidden`.
- The rewritten page is served uncompressed; a ~745 KB identity response on
  the already-authenticated terminal link is acceptable.
