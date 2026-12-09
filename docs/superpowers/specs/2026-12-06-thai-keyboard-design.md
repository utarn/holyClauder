# Thai / English on-screen keyboard for the browser terminal

Date: 2026-12-06
Status: approved (2026-12-06)
Size: small change

## Intent

ttyd-mobile's on-screen keyboard is English-only. Thai users need to type Thai
in `/shell` and `/claude` from a phone or tablet without an OS-level Thai keyboard.
Add a switchable Thai (Kedmanee) layout to the same on-screen keyboard while
leaving the English keyboard unchanged.

## Goals

- A floating `ไทย` / `EN` button sits next to the existing `⌨` button and works
  on both `/shell` and `/claude` (they share one frontend).
- English mode is the upstream ttyd-mobile keyboard, byte-for-byte unchanged.
- Thai mode shows a full Kedmanee layout: the Thai number row, the three
  Kedmanee letter rows, a one-shot Shift, Bksp (hold to repeat), Space, and
  Enter.
- Every key sends through the terminal's normal input path, so Thai arrives at
  the PTY as UTF-8 and the user sees it echoed in xterm.
- The language choice persists per browser in
  `localStorage["holyclauder.keyboard.lang"]` (`"th"` / `"en"`, default `"en"`).
- The language toggle composes correctly with the existing keyboard visibility
  toggle (`holyclauder.keyboard`): hiding the keyboard hides whichever layout is
  active, and showing it restores that layout.
- Switching layout or visibility refits xterm so the terminal does not overlap
  the keyboard.

## Non-goals

- No fork, patch, or rebuild of ttyd-mobile. The pinned 1.7.9 source archive,
  SHA-256, and `src/html.h` stay untouched.
- No OS soft-keyboard / IME changes. ttyd keeps `inputmode="none"` on its
  textarea, and the injected keyboard stays the only input surface.
- No bundled Thai font. Glyphs render through the browser's normal font
  fallback.
- No changes to the English layout, the modifier keys, or other terminal
  features.

## Anti-goals

- Two keyboards visible at once.
- A Thai mode that cannot produce the modern Kedmanee characters. The archaic
  `ฃ` / `ฅ` pair may be omitted; every other Kedmanee character must be present.

## Constraints found during investigation

- ttyd-mobile 1.7.9 sets `window.term` to the xterm `Terminal` instance and
  exposes `window.term.fit()`. `Terminal.input(data)` is public in xterm 5.5 and
  fires `onData`, which the app forwards to its WebSocket — the exact path the
  on-screen keys use. Injected keys only need `window.term.input(char)`.
- The Preact app renders `<App />` into `document.body`. `#terminal-container`
  is the flex column holding `.terminal-main` and `.keyboard`. An extra trailing
  child appended to `#terminal-container` is not reconciled away: Preact only
  diffs the two children it owns.
- `window.term` is assigned asynchronously in `componentDidMount` after the
  token fetch, so the injected script must tolerate it being absent until the
  user can actually tap a key.
- The router already strips `Accept-Encoding` for the index GET and rewrites
  the identity HTML, so added markup is served uncompressed with no extra
  plumbing.
- Thai combining marks used as key labels may render with a dotted circle in
  some fonts. This is expected and acceptable.

## Approaches considered

1. **Router-injected Thai keyboard (chosen).** Extend the existing
   dependency-free HTML rewriter with the Thai markup, styles, and script. The
   English keyboard is untouched; a language toggle swaps the visible layout and
   the Thai keys send Unicode through `window.term.input()`.
   - No fork or rebuild; fits the existing injection design; unit-testable;
     supports the full Kedmanee layout.
2. **Rebuild the ttyd-mobile frontend with a native Thai layer.** Patch
   `html/src/components/keyboard/index.tsx` and rebuild `html.h`.
   - Cleanest integration with Shift/Caps, but adds a Node/npm build stage to the
     pinned ttyd build, which this project deliberately avoided.
3. **Relabel the existing English keys in place.** Swap letter-row labels and
   intercept taps.
   - Smallest change, but the upstream letter rows are short (10/9/7), so it
     cannot reach `บ ล / ว ง / ม ใ ฝ`; it also fights Preact re-renders.

Approach 1 was picked. The user authorized vendoring a fork if needed, but the
injection path makes that unnecessary.

## Layout

Kedmanee, from the freedesktop XKB `th` basic layout. Each cell is
`unshifted / shifted`. Keys omitted by the compact upstream keyboard are
restored; the archaic `\` key (`ฃ` / `ฅ`) is dropped.

Number row (12):

```
ๅ  /  +      /  /  ๑      -  /  ๒      ภ  /  ๓      ถ  /  ๔      ุ  /  ู
ึ  /  ฿      ค  /  ๕      ต  /  ๖      จ  /  ๗      ข  /  ๘      ช  /  ๙
```

Letter rows:

```
ๆ / ๐   ไ / "    ำ / ฎ    พ / ฑ    ะ / ฐ    ั / ํ    ี / ๊    ร / ณ    น / ฯ    ย / ญ    บ / ธ    ล / ,
ฟ / ฤ    ห / ฆ    ก / ฏ    ด / โ    เ / ฌ    ้ / ็    ่ / ๋    า / ษ    ส / ศ    ว / ซ    ง / .
ผ / (    ป / )    แ / ฉ    อ / ฮ    ิ / ฺ    ื / ์    ท / ?    ม / ฒ    ใ / ฬ    ฝ / ฦ
```

Controls: `Shift` (wide, one-shot), `Bksp` (wide, hold to repeat), `Space`,
`Enter`.

## Behaviour

- The floating button shows the language you will switch *to*: `ไทย` while
  English is active, `EN` while Thai is active.
- The Thai keyboard is appended into `#terminal-container` so it is a sibling
  flex child of the upstream `.keyboard`. CSS hides the inactive one.
  `html.hc-th-active` hides the upstream keyboard; `html.hc-kb-hidden` still
  hides both.
- Shift toggles the labels of the character keys between their unshifted and
  shifted values via `data-char` / `data-shift` attributes. It releases after
  one character.
- On any layout or visibility change, dispatch a `resize` event (so ttyd's
  `updateViewport()` refits) and call `window.term.fit()` when present.
- `localStorage` access is wrapped in `try` / `catch` like the existing toggle,
  so private-mode storage failures do not break the keyboard.

## Files

- `scripts/terminal_router_html.py` — Thai layout constants, markup builder,
  toggle styles, and an extended script inside `inject_keyboard_toggle()`.
- `tests/terminal-router-keyboard.test.mjs` — contract tests for the Thai
  markup, language persistence key, `window.term.input` usage, and idempotency.
- `README.md`, `docs/configuration.md` — one line each documenting the
  `ไทย` / `EN` toggle.
- `Dockerfile` — unchanged; the helper is already copied next to the router.

## Verification

- `taskset -c 0-3 node --test tests/terminal-router-keyboard.test.mjs`.
- Rebuild the image and run the stack. On touch emulation, toggle to Thai on
  both `/shell` and `/claude`, type `สวัสดี`, exercise Shift (`ฎ`, `โ`), Bksp
  repeat, Enter, and Space; reload and confirm the language persists; confirm
  the English layout is unchanged and that `⌨` hides/shows whichever layout is
  active.
- Existing `ttyd_runtime` and `compose_contract_smoke` tests still pass.

## Decisions left to the builder

- Key sizing: the Thai keyboard overrides the upstream gap/font slightly to fit
  the 12-column number and letter rows on a 360 CSS-px phone.
- Whether to also put an `EN` key inside the Thai controls row, in addition to
  the floating toggle.
- Exact placement of the `ไทย` / `EN` button (left of `⌨` at the same top
  offset), and its label/aria wording.
