# Thai / English On-Screen Keyboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a switchable Thai Kedmanee layout to the ttyd-mobile on-screen keyboard for both `/shell` and `/claude`, without forking or rebuilding ttyd.

**Architecture:** Extend the dependency-free HTML rewriter that already injects the desktop keyboard toggle. A new hidden keyboard panel (full Kedmanee layout) is injected into the served index, then a small script appends it into `#terminal-container`, toggles it against the upstream English keyboard, persists the language, and sends Thai characters through the exposed `window.term.input()` path. The pinned ttyd-mobile 1.7.9 source, tag, SHA-256, and `src/html.h` stay untouched.

**Tech Stack:** Python 3 standard library (`gzip`, `html`) for the helper; aiohttp in the router; plain injected CSS/JS; Node's built-in test runner; Docker for packaging.

**Spec:** `docs/superpowers/specs/2026-12-06-thai-keyboard-design.md`

## Global Constraints

- Do not modify ttyd-mobile 1.7.9 sources, tag, SHA-256, `src/html.h`, or add a frontend build stage.
- The helper module imports only the Python standard library.
- The feature works on both `/shell` and `/claude` with no per-endpoint configuration.
- `localStorage` keys are exactly `holyclauder.keyboard` (`shown` / `hidden`) and `holyclauder.keyboard.lang` (`en` / `th`); default language is `en`.
- The existing fine-pointer default (keyboard hidden on desktop) and the `hc-kb-toggle` contract must not change.
- Toggling visibility or language must dispatch `resize` and call `window.term.fit()` when available.
- Tests run with `node --test`; cap runs at 4 vCPUs with `taskset -c 0-3`.

## Review Focus

1. **Attribute escaping:** the shifted value of `ไ` is `"`, so the markup must emit `data-shift="&quot;"`; an unescaped quote would break the button and swallow following markup.
2. **`window.term` not ready:** a tap before the token fetch completes (or on a page where xterm failed) must not throw; `send()` must no-op when `window.term` or `term.input` is absent.
3. **Touch double-fire / repeat leaks:** character keys must send once per tap (bind `pointerdown` only), and the Bksp repeat timer must stop on `pointerup`, `pointerleave`, and `pointercancel`.
4. **Visibility × language:** `hc-kb-hidden` must hide whichever layout is active, and switching language must never leave the English and Thai keyboards visible at the same time.
5. **Private-mode storage:** a throwing `localStorage` on read or write must not stop the visibility toggle, the language toggle, or key input.

---

### Task 1: Inject the hidden Kedmanee keyboard panel

**Files:**
- Modify: `scripts/terminal_router_html.py`
- Test: `tests/terminal-router-keyboard.test.mjs`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `THAI_KEYBOARD_MARKER: str = "hc-th-keyboard"`
  - `THAI_NUMBER_ROW`, `THAI_TOP_ROW`, `THAI_HOME_ROW`, `THAI_BOTTOM_ROW`: tuples of `(unshifted, shifted)` character pairs.
  - `thai_keyboard_html() -> str` — returns a `<div class="keyboard hc-th-keyboard" aria-label="Thai keyboard" aria-hidden="true">` containing the four character rows and one control row.
  - `inject_keyboard_toggle(html: str) -> str` — unchanged signature; now also inserts the Thai panel before `</body>` and returns `html` unchanged when `KEYBOARD_TOGGLE_MARKER` is already present.

- [ ] **Step 1: Write the failing markup test**

Append to `tests/terminal-router-keyboard.test.mjs`:

```js
test('the Thai keyboard ships the full Kedmanee layout', () => {
  const html = inject(page);
  const start = html.indexOf('class="keyboard hc-th-keyboard"');
  assert.ok(start >= 0, 'Thai keyboard container missing');
  const block = html.slice(start, html.indexOf('</script>', start));
  assert.equal((block.match(/<div class="kb-row">/g) || []).length, 5);
  for (const pair of [
    'data-char="ๅ" data-shift="+"',
    'data-char="/" data-shift="๑"',
    'data-char="ๆ" data-shift="๐"',
    'data-char="ไ" data-shift="&quot;"',
    'data-char="ฟ" data-shift="ฤ"',
    'data-char="ผ" data-shift="("',
    'data-char="ฝ" data-shift="ฦ"',
  ]) {
    assert.ok(block.includes(pair), `Kedmanee key missing: ${pair}`);
  }
  for (const control of ['data-key="shift"', 'data-key="backspace"', 'data-key="enter"', 'kb-space']) {
    assert.ok(block.includes(control), `control missing: ${control}`);
  }
});

test('the Thai keyboard is hidden until Thai mode is active', () => {
  const html = inject(page);
  for (const rule of [
    '.hc-th-keyboard{display:none',
    'html.hc-th-active:not(.hc-kb-hidden) .hc-th-keyboard{display:flex}',
    'html.hc-th-active .keyboard:not(.hc-th-keyboard){display:none!important}',
    '.hc-th-keyboard .kb-key{font-size:15px}',
  ]) {
    assert.ok(html.includes(rule), `style missing: ${rule}`);
  }
});
```

Also extend the existing idempotency test with:

```js
  assert.equal(twice.match(/class="keyboard hc-th-keyboard"/g).length, 1);
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `taskset -c 0-3 node --test tests/terminal-router-keyboard.test.mjs`
Expected: FAIL — no `hc-th-keyboard` markup and no Thai style rules.

- [ ] **Step 3: Implement the layout and markup**

In `scripts/terminal_router_html.py`, add `from html import escape` next to `import gzip`, add the marker, then add the layout constants. Use these exact pairs (from the freedesktop XKB `th` basic layout; the archaic `ฃ` / `ฅ` key is omitted):

```python
THAI_KEYBOARD_MARKER = "hc-th-keyboard"

THAI_NUMBER_ROW = (
    ("ๅ", "+"), ("/", "๑"), ("-", "๒"), ("ภ", "๓"), ("ถ", "๔"), ("ุ", "ู"),
    ("ึ", "฿"), ("ค", "๕"), ("ต", "๖"), ("จ", "๗"), ("ข", "๘"), ("ช", "๙"),
)
THAI_TOP_ROW = (
    ("ๆ", "๐"), ("ไ", '"'), ("ำ", "ฎ"), ("พ", "ฑ"), ("ะ", "ฐ"), ("ั", "ํ"),
    ("ี", "๊"), ("ร", "ณ"), ("น", "ฯ"), ("ย", "ญ"), ("บ", "ธ"), ("ล", ","),
)
THAI_HOME_ROW = (
    ("ฟ", "ฤ"), ("ห", "ฆ"), ("ก", "ฏ"), ("ด", "โ"), ("เ", "ฌ"), ("้", "็"),
    ("่", "๋"), ("า", "ษ"), ("ส", "ศ"), ("ว", "ซ"), ("ง", "."),
)
THAI_BOTTOM_ROW = (
    ("ผ", "("), ("ป", ")"), ("แ", "ฉ"), ("อ", "ฮ"), ("ิ", "ฺ"), ("ื", "์"),
    ("ท", "?"), ("ม", "ฒ"), ("ใ", "ฬ"), ("ฝ", "ฦ"),
)
```

Render one key as `_thai_key(unshifted: str, shifted: str) -> str`: a `button` with class `kb-key`, `data-char` and `data-shift` attributes produced by `escape(value)` (the default `quote=True` turns `"` into `&quot;`), and the unshifted character as its text. Render a row as `_thai_row(pairs) -> str` wrapping the keys in `<div class="kb-row">`. `thai_keyboard_html()` joins the four character rows plus this control row:

```html
<div class="kb-row">
  <button type="button" class="kb-key kb-wide" data-key="shift">Shift</button>
  <button type="button" class="kb-key kb-wide" data-key="backspace">Bksp</button>
  <button type="button" class="kb-key kb-space" data-char=" " data-shift=" "> </button>
  <button type="button" class="kb-key kb-enter" data-key="enter">Enter</button>
</div>
```

Add these rules to `_STYLE_BLOCK` (they must come after the page's own inline styles; injection before `</head>` already guarantees that):

```css
.hc-th-keyboard{display:none;gap:4px;padding:4px;padding-bottom:calc(4px + env(safe-area-inset-bottom,0px))}
html.hc-th-active:not(.hc-kb-hidden) .hc-th-keyboard{display:flex}
html.hc-th-active .keyboard:not(.hc-th-keyboard){display:none!important}
.hc-th-keyboard .kb-row{gap:4px}
.hc-th-keyboard .kb-key{font-size:15px}
```

In `inject_keyboard_toggle()`, insert `thai_keyboard_html()` before `</body>` (falling back to appending when absent), between the style insertion and the existing `_CONTROL_BLOCK` insertion, so the final body order is Thai panel then control script.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `taskset -c 0-3 node --test tests/terminal-router-keyboard.test.mjs`
Expected: PASS, including all pre-existing tests.

- [ ] **Step 5: Commit**

```bash
git add scripts/terminal_router_html.py tests/terminal-router-keyboard.test.mjs
git commit -m "feat(terminal): add the Thai Kedmanee keyboard markup

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 2: Wire the ไทย/EN toggle and Thai key input

**Files:**
- Modify: `scripts/terminal_router_html.py`
- Modify: `README.md:43-46`
- Modify: `docs/configuration.md:166-168`
- Test: `tests/terminal-router-keyboard.test.mjs`

**Interfaces:**
- Consumes: `thai_keyboard_html()`, the Thai panel classes/attributes, and `KEYBOARD_TOGGLE_MARKER` from Task 1.
- Produces: a `hc-kb-lang` button and an extended control script. The control script reads `localStorage["holyclauder.keyboard.lang"]`, toggles `html.hc-th-active`, binds the Thai buttons, sends through `window.term.input(text)`, and calls `window.term.fit()` plus a `resize` event after layout changes.

- [ ] **Step 1: Write the failing contract tests**

Append to `tests/terminal-router-keyboard.test.mjs`:

```js
test('the language toggle persists and composes with keyboard visibility', () => {
  const html = inject(page);
  assert.match(html, /class="hc-kb-lang"/);
  assert.ok(html.includes('holyclauder.keyboard.lang'));
  assert.ok(html.includes('try { storedLang = localStorage.getItem(LANG_KEY); } catch (e) {}'));
  assert.ok(html.includes('try { localStorage.setItem(LANG_KEY, lang); } catch (e) {}'));
  assert.ok(html.includes('root.classList.toggle("hc-th-active", lang === "th")'));
  assert.ok(html.includes('lang = lang === "th" ? "en" : "th"'));
});

test('Thai keys use the exposed xterm input path and refit', () => {
  const html = inject(page);
  assert.ok(html.includes('var term = window.term;'));
  assert.ok(html.includes('typeof term.input !== "function"'));
  assert.ok(html.includes('term.input(text)'));
  assert.ok(html.includes('if (window.term && typeof window.term.fit === "function") window.term.fit();'));
  assert.ok(html.includes('window.dispatchEvent(new Event("resize"))'));
  assert.ok(html.includes('container.appendChild(thai)'));
});

test('shift, backspace repeat, and language switch reset correctly', () => {
  const html = inject(page);
  assert.ok(html.includes('shift = !shift'));
  assert.ok(html.includes('if (shift) { shift = false; renderThai(); }'));
  assert.ok(html.includes('setInterval(function () { send("\\x7f"); }, 75)'));
  assert.ok(html.includes('addEventListener("pointerup", stop)'));
  assert.ok(html.includes('addEventListener("pointerleave", stop)'));
  assert.ok(html.includes('addEventListener("pointercancel", stop)'));
  assert.ok(html.includes('key.addEventListener("pointerdown"'));
  assert.ok(!html.includes('key.addEventListener("click"'));
  assert.ok(html.includes('shift = false;'));
});
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `taskset -c 0-3 node --test tests/terminal-router-keyboard.test.mjs`
Expected: FAIL — no `hc-kb-lang` button and none of the language/script contract strings.

- [ ] **Step 3: Add the language button and control script**

In `scripts/terminal_router_html.py`:

1. Add the `.hc-kb-lang` rules to `_STYLE_BLOCK` (left of the existing `.hc-kb-toggle`, same top offset):

```css
.hc-kb-lang{position:fixed;top:calc(8px + env(safe-area-inset-top,0px));right:50px;z-index:50;height:30px;min-width:38px;padding:0 6px;border:1px solid #555;border-radius:6px;background:rgba(45,45,45,.75);color:#eee;font-size:14px;line-height:1;cursor:pointer;touch-action:manipulation;-webkit-tap-highlight-color:transparent}
.hc-kb-lang:active{background:rgba(90,90,90,.85)}
```

2. Change `_CONTROL_BLOCK` into a **raw** triple-quoted string (`r"""..."""`) so JS `\x7f` and `\r` survive Python unescaping.
3. Put the `hc-kb-lang` button immediately after the `hc-kb-toggle` button: `<button type="button" class="hc-kb-lang" aria-label="Switch keyboard to Thai">ไทย</button>`.
4. Replace the existing IIFE with one that keeps the visibility logic and adds the language/keyboard logic below. Keep the existing `hc-kb-hidden` / `holyclauder.keyboard` behavior and the `apply()` persistence exactly as they are; only replace the trailing `window.dispatchEvent(...)` with `refit()`.

```js
<script>
(function () {
  var KEY = "holyclauder.keyboard";
  var LANG_KEY = "holyclauder.keyboard.lang";
  var root = document.documentElement;
  var stored = null;
  try { stored = localStorage.getItem(KEY); } catch (e) {}
  var fine = !!(window.matchMedia && window.matchMedia("(hover: hover) and (pointer: fine)").matches);
  var hidden = stored ? stored === "hidden" : fine;
  var storedLang = null;
  try { storedLang = localStorage.getItem(LANG_KEY); } catch (e) {}
  var lang = storedLang === "th" ? "th" : "en";
  var shift = false;
  var button = document.querySelector(".hc-kb-toggle");
  var langButton = document.querySelector(".hc-kb-lang");
  var thai = document.querySelector(".hc-th-keyboard");
  var container = document.getElementById("terminal-container");
  if (thai && container && thai.parentNode !== container) container.appendChild(thai);

  function refit() {
    window.dispatchEvent(new Event("resize"));
    if (window.term && typeof window.term.fit === "function") window.term.fit();
  }
  function send(text) {
    var term = window.term;
    if (!term || typeof term.input !== "function") return;
    term.input(text);
  }
  function renderThai() {
    if (!thai) return;
    var keys = thai.querySelectorAll("[data-char]");
    for (var i = 0; i < keys.length; i++) {
      keys[i].textContent = shift ? keys[i].getAttribute("data-shift") : keys[i].getAttribute("data-char");
    }
    var shiftKey = thai.querySelector('[data-key="shift"]');
    if (shiftKey) shiftKey.classList.toggle("active", shift);
  }
  function applyLang() {
    root.classList.toggle("hc-th-active", lang === "th");
    if (thai) thai.setAttribute("aria-hidden", lang === "th" ? "false" : "true");
    if (langButton) {
      var target = lang === "th" ? "en" : "th";
      var label = target === "th" ? "ไทย" : "EN";
      var description = "Switch keyboard to " + (target === "th" ? "Thai" : "English");
      langButton.textContent = label;
      langButton.title = description;
      langButton.setAttribute("aria-label", description);
    }
    try { localStorage.setItem(LANG_KEY, lang); } catch (e) {}
    refit();
  }
  function apply() {
    root.classList.toggle("hc-kb-hidden", hidden);
    button.setAttribute("aria-pressed", String(!hidden));
    button.title = hidden ? "Show keyboard" : "Hide keyboard";
    try { localStorage.setItem(KEY, hidden ? "hidden" : "shown"); } catch (e) {}
    refit();
  }
  function pressKey(key) {
    var text = shift ? key.getAttribute("data-shift") : key.getAttribute("data-char");
    if (text === null) return;
    send(text);
    if (shift) { shift = false; renderThai(); }
  }
  if (thai) {
    var keys = thai.querySelectorAll("button");
    for (var i = 0; i < keys.length; i++) {
      (function (key) {
        var action = key.getAttribute("data-key");
        if (action === "shift") {
          key.addEventListener("pointerdown", function (event) { event.preventDefault(); shift = !shift; renderThai(); });
        } else if (action === "backspace") {
          var delay, repeat;
          function stop() { clearTimeout(delay); clearInterval(repeat); delay = repeat = null; }
          function start() {
            stop();
            send("\x7f");
            delay = setTimeout(function () { repeat = setInterval(function () { send("\x7f"); }, 75); }, 400);
          }
          key.addEventListener("pointerdown", function (event) { event.preventDefault(); start(); });
          key.addEventListener("pointerup", stop);
          key.addEventListener("pointerleave", stop);
          key.addEventListener("pointercancel", stop);
        } else if (action === "enter") {
          key.addEventListener("pointerdown", function (event) { event.preventDefault(); send("\r"); });
        } else if (key.hasAttribute("data-char")) {
          key.addEventListener("pointerdown", function (event) { event.preventDefault(); pressKey(key); });
        }
      })(keys[i]);
    }
  }
  langButton.addEventListener("pointerdown", function (event) {
    event.preventDefault();
    lang = lang === "th" ? "en" : "th";
    shift = false;
    renderThai();
    applyLang();
  });
  button.addEventListener("click", function () { hidden = !hidden; apply(); });
  renderThai();
  apply();
  applyLang();
})();
</script>
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `taskset -c 0-3 node --test tests/terminal-router-keyboard.test.mjs`
Expected: PASS, including Task 1's markup tests and every pre-existing test.

- [ ] **Step 5: Document the toggle**

In `README.md`, change the keyboard sentence to end with: "the `ไทย` / `EN` button switches between the English and Thai Kedmanee layouts, and both choices are remembered per browser."

In `docs/configuration.md`, change the same paragraph to end with: "and the `ไทย` / `EN` button switches the keyboard between the English and Thai Kedmanee layouts."

- [ ] **Step 6: Run the documentation and keyboard contracts**

Run: `taskset -c 0-3 node --test tests/terminal-router-keyboard.test.mjs tests/docs_contract.test.mjs`
Expected: PASS. If `docs_contract` complains about an excluded tool, check that no new doc line mentions `pandoc`, `ffmpeg`, `libvips`, `CloudCLI`, `Claude Code`, or `claude-claude-proxy` without an exclusion marker.

- [ ] **Step 7: Commit**

```bash
git add scripts/terminal_router_html.py tests/terminal-router-keyboard.test.mjs README.md docs/configuration.md
git commit -m "feat(terminal): switch the on-screen keyboard between Thai and English

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

## Manual verification (after the image is rebuilt)

Run the stack and open `/shell` and `/claude` at phone width (or DevTools touch emulation):

1. The `ไทย` button shows next to `⌨`; tapping it swaps in the Thai panel and the button label becomes `EN`.
2. Type `สวัสดี` — the characters echo in the terminal and reach bash.
3. Toggle Shift and type `ฎ`, `โ`, `์`, `฿`; confirm they match the Kedmanee layout and shift releases after one character.
4. Hold Bksp and confirm repeat; tap Space and Enter.
5. Reload: the language selection and keyboard visibility persist.
6. Toggle `⌨`: whichever layout is active hides and returns; the terminal refits with no overlap.
7. Switch back to English and confirm the upstream keyboard is unchanged.
