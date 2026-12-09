# Desktop Keyboard Toggle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Hide ttyd-mobile's always-on on-screen keyboard by default on mouse-driven screens and add a persistent floating ⌨ toggle to both `/shell` and `/claude`.

**Architecture:** Keep the pinned ttyd-mobile 1.7.9 binary untouched. A stdlib-only Python helper rewrites the terminal index HTML (injecting a `<style>`, a fixed button, and a small script); `scripts/terminal-router.py` strips `Accept-Encoding` for the index GET, calls the helper on `text/html` responses, and drops a stale `Content-Encoding` header when it decoded gzip.

**Tech Stack:** Python 3 stdlib (`gzip`) for the helper, aiohttp in the router, Node's built-in test runner for tests, Docker for packaging.

**Spec:** `docs/superpowers/specs/2026-12-06-desktop-keyboard-toggle-design.md`

## Global Constraints

- Do not modify the ttyd-mobile 1.7.9 sources, tag, SHA-256, or npm frontend build.
- The toggle must work for both `/shell` and `/claude` with no per-endpoint configuration.
- Default hidden when `(hover: hover) and (pointer: fine)` matches; default shown otherwise.
- Preference key is exactly `holyclauder.keyboard` with values `shown` / `hidden`.
- The control is a fixed top-right button with class `hc-kb-toggle`; when hidden, `html.hc-kb-hidden .keyboard { display:none !important }`.
- Toggling must dispatch `resize` so ttyd's `updateViewport()` refits xterm.
- The helper module must import only the Python standard library (the router itself keeps aiohttp).
- Tests run via `node --test` and are capped at 4 vCPUs with `taskset -c 0-3`.

## Review Focus

1. A client that accepts gzip and upstream still compresses the index: the helper must decompress, inject, and the router must drop `Content-Encoding` so the browser does not try to gunzip plain text.
2. `localStorage` throwing (private mode, disabled storage): the script must not abort before applying the toggle.
3. HTML missing `</head>` or `</body>`: injection must still add exactly one control and preserve the document.
4. A second injection pass: exactly one button and one style block must remain.
5. Non-HTML responses (`/token`, 404, websocket handshakes) and unknown encodings (`br`, `deflate`): must pass through byte-for-byte.

---

### Task 1: Pure HTML rewrite helper

**Files:**
- Create: `scripts/terminal_router_html.py`
- Test: `tests/terminal-router-keyboard.test.mjs`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `KEYBOARD_TOGGLE_MARKER: str = "hc-kb-toggle"`
  - `inject_keyboard_toggle(html: str) -> str` — returns `html` unchanged when the marker is already present; otherwise inserts the style block before `</head>` (prepends when absent) and the button/script before `</body>` (appends when absent).
  - `rewrite_index_html(payload: bytes, content_type: str, content_encoding: str) -> tuple[bytes, bool]` — returns `(payload, False)` for non-HTML, unknown encodings, or decode failures; for HTML returns `(injected_utf8, True)` when the body was gzip-encoded (caller must drop `Content-Encoding`) or `(injected_utf8, False)` when it was identity.

- [ ] **Step 1: Write the failing test file**

Create `tests/terminal-router-keyboard.test.mjs`:

```js
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const repoRoot = fileURLToPath(new URL('..', import.meta.url));

function runPython(source, input) {
  const result = spawnSync('python3', ['-I', '-c', source], {
    cwd: repoRoot,
    input,
    encoding: 'utf8',
  });
  assert.equal(result.status, 0, result.stderr);
  return result.stdout;
}

function inject(html) {
  const output = runPython(
    [
      'import json, sys',
      'sys.path.insert(0, "scripts")',
      'import terminal_router_html as helper',
      'json.dump({"html": helper.inject_keyboard_toggle(sys.stdin.read())}, sys.stdout)',
    ].join('\n'),
    html,
  );
  return JSON.parse(output).html;
}

function rewrite(payloadBase64, contentType, contentEncoding) {
  const source = [
    'import base64, json, sys',
    'sys.path.insert(0, "scripts")',
    'import terminal_router_html as helper',
    'request = json.load(sys.stdin)',
    'body, removed = helper.rewrite_index_html(',
    '    base64.b64decode(request["payload"]), request["type"], request["encoding"])',
    'json.dump({"body": base64.b64encode(body).decode(), "removed": removed}, sys.stdout)',
  ].join('\n');
  const output = runPython(
    source,
    JSON.stringify({
      payload: payloadBase64,
      type: contentType,
      encoding: contentEncoding,
    }),
  );
  const parsed = JSON.parse(output);
  return {
    body: Buffer.from(parsed.body, 'base64'),
    removed: parsed.removed,
  };
}

const page = '<html><head><title>t</title></head><body><script>x()</script></body></html>';

test('the injected control hides the keyboard on fine pointers and persists the choice', () => {
  const html = inject(page);
  assert.match(html, /\(hover: hover\) and \(pointer: fine\)/);
  assert.match(html, /holyclauder\.keyboard/);
  assert.match(html, /hc-kb-hidden/);
  assert.match(html, /hc-kb-toggle/);
  assert.match(html, /dispatchEvent\(new Event\("resize"\)\)/);
  assert.match(html, /try \{ stored = localStorage\.getItem\(KEY\); \} catch \(e\) \{\}/);
  assert.match(html, /try \{ localStorage\.setItem\(KEY, hidden \? "hidden" : "shown"\); \} catch \(e\) \{\}/);
});

test('style lands in head and the control lands before body close', () => {
  const html = inject(page);
  const style = html.indexOf('<style>');
  const head = html.indexOf('</head>');
  const control = html.indexOf('hc-kb-toggle');
  const body = html.indexOf('</body>');
  assert.ok(style >= 0 && style < head, 'style must be inside head');
  assert.ok(control > head && control < body, 'control must be inside body');
  assert.ok(html.includes('<script>x()</script>'), 'original markup preserved');
});

test('injection is idempotent', () => {
  const once = inject(page);
  const twice = inject(once);
  assert.equal(twice, once);
  assert.equal(twice.match(/class="hc-kb-toggle"/g).length, 1);
});

test('documents without head or body anchors still get one control', () => {
  const html = inject('<div>only</div>');
  assert.equal(html.match(/class="hc-kb-toggle"/g).length, 1);
  assert.ok(html.startsWith('<style>'));
  assert.ok(html.includes('<div>only</div>'));
});

test('non-html responses pass through untouched', () => {
  const result = rewrite(Buffer.from('{"ok":true}').toString('base64'), 'application/json', '');
  assert.deepEqual(result, { body: Buffer.from('{"ok":true}'), removed: false });
});

test('gzip-encoded html is decoded, injected, and flagged for header removal', () => {
  const gzipped = runPython(
    [
      'import base64, gzip, sys',
      'sys.stdout.write(base64.b64encode(gzip.compress(sys.stdin.buffer.read())).decode())',
    ].join('\n'),
    page,
  );
  const result = rewrite(gzipped, 'text/html; charset=utf-8', 'gzip');
  assert.equal(result.removed, true);
  assert.match(result.body.toString('utf8'), /hc-kb-toggle/);
});

test('unknown content encodings pass through untouched', () => {
  const result = rewrite(Buffer.from(page).toString('base64'), 'text/html', 'br');
  assert.deepEqual(result, { body: Buffer.from(page), removed: false });
});
```

- [ ] **Step 2: Run the test and verify it fails**

Run: `taskset -c 0-3 node --test tests/terminal-router-keyboard.test.mjs`
Expected: FAIL — `ModuleNotFoundError: No module named 'terminal_router_html'`.

- [ ] **Step 3: Implement `scripts/terminal_router_html.py`**

Create the module with `from __future__ import annotations`, `import gzip`, the marker constant, and these two blocks exactly:

```python
KEYBOARD_TOGGLE_MARKER = "hc-kb-toggle"

_STYLE_BLOCK = """<style>
html.hc-kb-hidden .keyboard{display:none!important}
.hc-kb-toggle{position:fixed;top:calc(8px + env(safe-area-inset-top,0px));right:10px;z-index:50;width:34px;height:30px;border:1px solid #555;border-radius:6px;background:rgba(45,45,45,.75);color:#eee;font-size:16px;line-height:1;cursor:pointer;touch-action:manipulation;-webkit-tap-highlight-color:transparent;padding:0}
.hc-kb-toggle:active{background:rgba(90,90,90,.85)}
</style>"""

_CONTROL_BLOCK = """<button type="button" class="hc-kb-toggle" aria-label="Toggle keyboard" aria-pressed="true">⌨</button>
<script>
(function () {
  var KEY = "holyclauder.keyboard";
  var root = document.documentElement;
  var stored = null;
  try { stored = localStorage.getItem(KEY); } catch (e) {}
  var fine = !!(window.matchMedia && window.matchMedia("(hover: hover) and (pointer: fine)").matches);
  var hidden = stored ? stored === "hidden" : fine;
  var button = document.querySelector(".hc-kb-toggle");
  function apply() {
    root.classList.toggle("hc-kb-hidden", hidden);
    button.setAttribute("aria-pressed", String(!hidden));
    button.title = hidden ? "Show keyboard" : "Hide keyboard";
    try { localStorage.setItem(KEY, hidden ? "hidden" : "shown"); } catch (e) {}
    window.dispatchEvent(new Event("resize"));
  }
  button.addEventListener("click", function () { hidden = !hidden; apply(); });
  apply();
})();
</script>"""
```

Add `_insert_before(html: str, anchor: str, block: str) -> tuple[bool, str]` (case-insensitive `html.lower().find(anchor)`; splice at the found index), then:

```python
def inject_keyboard_toggle(html: str) -> str:
    if KEYBOARD_TOGGLE_MARKER in html:
        return html
    inserted, html = _insert_before(html, "</head>", _STYLE_BLOCK)
    if not inserted:
        html = _STYLE_BLOCK + html
    inserted, html = _insert_before(html, "</body>", _CONTROL_BLOCK)
    if not inserted:
        html = html + _CONTROL_BLOCK
    return html


def rewrite_index_html(
    payload: bytes, content_type: str, content_encoding: str
) -> tuple[bytes, bool]:
    if not content_type.lower().startswith("text/html"):
        return payload, False
    encoding = content_encoding.strip().lower()
    if encoding in ("", "identity"):
        try:
            return inject_keyboard_toggle(payload.decode("utf-8")).encode("utf-8"), False
        except UnicodeDecodeError:
            return payload, False
    if encoding == "gzip":
        try:
            decoded = gzip.decompress(payload).decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return payload, False
        return inject_keyboard_toggle(decoded).encode("utf-8"), True
    return payload, False
```

- [ ] **Step 4: Run the tests and verify they pass**

Run: `taskset -c 0-3 node --test tests/terminal-router-keyboard.test.mjs`
Expected: PASS for all 7 tests.

- [ ] **Step 5: Commit**

```bash
git add scripts/terminal_router_html.py tests/terminal-router-keyboard.test.mjs
git commit -m "feat(terminal): add keyboard-toggle HTML rewriter

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 2: Wire the rewriter into the router and image

**Files:**
- Modify: `scripts/terminal-router.py` (imports near the top; `proxy_http` around lines 150-200)
- Modify: `Dockerfile:403` (next to the router `COPY`)
- Test: `tests/terminal-router-keyboard.test.mjs` (append contract tests)

**Interfaces:**
- Consumes: `rewrite_index_html(payload, content_type, content_encoding) -> tuple[bytes, bool]` and `KEYBOARD_TOGGLE_MARKER` from Task 1.
- Produces: no new callable surface; the router imports the helper as a sibling module from `/usr/local/bin/`.

- [ ] **Step 1: Add the failing contract tests**

Append to `tests/terminal-router-keyboard.test.mjs`, adding `readFileSync` to the existing `node:fs` import (or as a new top-level import anywhere before use):

```js
import { readFileSync } from 'node:fs';

const routerSource = readFileSync(
  fileURLToPath(new URL('../scripts/terminal-router.py', import.meta.url)),
  'utf8',
);
const dockerfile = readFileSync(
  fileURLToPath(new URL('../Dockerfile', import.meta.url)),
  'utf8',
);

test('the router imports and calls the HTML rewriter', () => {
  assert.match(routerSource, /from terminal_router_html import rewrite_index_html/);
  assert.match(routerSource, /rewrite_index_html\(/);
});

test('the router requests the terminal index without content encoding', () => {
  assert.match(routerSource, /INDEX_PATHS/);
  assert.match(routerSource, /accept-encoding/i);
});

test('the image ships the helper next to the router', () => {
  assert.match(
    dockerfile,
    /COPY scripts\/terminal_router_html\.py \/usr\/local\/bin\/terminal_router_html\.py/,
  );
});
```

- [ ] **Step 2: Run the tests and verify the new ones fail**

Run: `taskset -c 0-3 node --test tests/terminal-router-keyboard.test.mjs`
Expected: the three new tests FAIL (no import, no `INDEX_PATHS`, no Dockerfile copy); Task 1 tests still pass.

- [ ] **Step 3: Modify `scripts/terminal-router.py`**

Add the import after the stdlib imports:

```python
from terminal_router_html import rewrite_index_html
```

Add the index predicate near `route`:

```python
INDEX_PATHS = frozenset({"/shell/", "/claude/"})


def is_terminal_index(method: str, target: str) -> bool:
    """True for the GET that returns the terminal frontend HTML."""
    return method.upper() == "GET" and target.partition("?")[0] in INDEX_PATHS
```

In `proxy_http`, after `headers = forward_request_headers(request)`, add:

```python
    if is_terminal_index(request.method, target):
        headers = {name: value for name, value in headers.items() if name.lower() != "accept-encoding"}
```

Replace the plain `payload = await upstream.read()` block so the body is rewritten before the response is built:

```python
            payload = await upstream.read()
            payload, encoding_removed = rewrite_index_html(
                payload,
                upstream.headers.get("Content-Type", ""),
                upstream.headers.get("Content-Encoding", ""),
            )
            if encoding_removed and "Content-Encoding" in response_headers:
                del response_headers["Content-Encoding"]
```

- [ ] **Step 4: Modify `Dockerfile`**

After line 403 (`COPY scripts/terminal-router.py /usr/local/bin/terminal-router.py`) add:

```dockerfile
COPY scripts/terminal_router_html.py /usr/local/bin/terminal_router_html.py
```

- [ ] **Step 5: Run the tests and syntax check**

Run: `taskset -c 0-3 node --test tests/terminal-router-keyboard.test.mjs`
Expected: PASS for all 10 tests.

Run: `python3 -m py_compile scripts/terminal-router.py scripts/terminal_router_html.py`
Expected: exit 0 with no output.

- [ ] **Step 6: Commit**

```bash
git add scripts/terminal-router.py Dockerfile tests/terminal-router-keyboard.test.mjs
git commit -m "feat(terminal): serve a keyboard toggle with the terminal UI

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 3: End-to-end verification and docs

**Files:**
- Modify: `README.md` (the ttyd-mobile bullet around line 43)
- Modify: `docs/configuration.md` (the terminal paragraph around line 163)

**Interfaces:**
- Consumes: the behavior from Tasks 1-2.
- Produces: documentation that matches the shipped behavior.

- [ ] **Step 1: Build and start the stack**

Run: `docker compose build && docker compose up -d`
Expected: image builds; container healthy.

- [ ] **Step 2: Verify desktop behavior**

Open `http://localhost:7681/` in a desktop Chrome (mouse pointer, window > 769px). Expected: keyboard hidden, translucent ⌨ button at top-right, terminal fills the viewport. Click ⌨: keyboard appears and xterm refits; reload: choice persists. Repeat on `/claude`.

- [ ] **Step 3: Verify touch behavior**

In Chrome DevTools device emulation (touch), open `/shell` in a fresh profile (clear `localStorage`). Expected: keyboard visible by default; ⌨ hides it and the terminal grows. Repeat on `/claude`.

- [ ] **Step 4: Verify the served page and headers**

Run: `curl -s -u :mdmt -D - -o /tmp/terminal-page.html http://localhost:7681/shell/`
Expected: `200`, `Content-Type: text/html`, no `Content-Encoding`, and `grep -c hc-kb-toggle /tmp/terminal-page.html` returns at least 1. Repeat for `/claude/`. (The gzip fallback itself is covered by Task 1's unit test.)

- [ ] **Step 5: Update docs**

In `README.md`, extend the ttyd-mobile bullet to say the keyboard is hidden by default on mouse-driven screens and a floating ⌨ button shows/hides it (choice remembered per browser). Mirror the sentence in `docs/configuration.md` near the `/shell` and `/claude` description. Keep the existing ttyd-mobile version line unchanged.

- [ ] **Step 6: Run the full unit suite**

Run: `taskset -c 0-3 node --test tests/*.test.mjs`
Expected: PASS (all existing tests plus the 10 new ones).

- [ ] **Step 7: Commit**

```bash
git add README.md docs/configuration.md
git commit -m "docs(terminal): describe the keyboard toggle

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```
