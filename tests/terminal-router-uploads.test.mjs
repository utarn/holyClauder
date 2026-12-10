import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';
import vm from 'node:vm';

const repoRoot = fileURLToPath(new URL('..', import.meta.url));

function runPython(source, input = '') {
  const result = spawnSync('python3', ['-I', '-c', source], {
    cwd: repoRoot,
    input,
    encoding: 'utf8',
  });
  assert.equal(result.status, 0, result.stderr);
  return result.stdout;
}

function getTerminalHtml(target) {
  const page =
    '<html><head><title>ttyd</title></head><body><div id="terminal-container"></div><script>void 0;</script></body></html>';
  const output = runPython(
    [
      'import json, sys',
      'sys.path.insert(0, "scripts")',
      'import terminal_router_html as helper',
      'req = json.load(sys.stdin)',
      'body, _ = helper.rewrite_response("GET", req["target"], req["html"].encode("utf-8"), "text/html; charset=utf-8", "")',
      'json.dump({"html": body.decode("utf-8")}, sys.stdout)',
    ].join('\n'),
    JSON.stringify({ target, html: page }),
  );
  return JSON.parse(output).html;
}

function extractScripts(html) {
  return [...html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/g)]
    .map((match) => match[1])
    .filter((body) => body.trim() !== '');
}

class MiniClassList {
  constructor(el) {
    this.el = el;
    this.set = new Set((el.attrs.class || '').split(/\s+/).filter(Boolean));
  }
  sync() {
    this.el.attrs.class = [...this.set].join(' ');
  }
  contains(name) {
    return this.set.has(name);
  }
  add(name) {
    this.set.add(name);
    this.sync();
  }
  remove(name) {
    this.set.delete(name);
    this.sync();
  }
  toggle(name, force) {
    const on = force === undefined ? !this.set.has(name) : Boolean(force);
    if (on) this.set.add(name);
    else this.set.delete(name);
    this.sync();
    return on;
  }
}

class MiniElement {
  constructor(tag, attrs = {}) {
    this.tagName = tag.toUpperCase();
    this.attrs = { ...attrs };
    this.children = [];
    this.parentNode = null;
    this._text = '';
    this.value = '';
    this.files = [];
    this.title = attrs.title || '';
    this.lang = attrs.lang || '';
    this.listeners = new Map();
    this.classList = new MiniClassList(this);
    this.selected = false;
    this.clickedCount = 0;
  }
  get className() {
    return this.attrs.class || '';
  }
  set className(value) {
    const str = String(value);
    this.attrs.class = str;
    this.classList.set = new Set(str.split(/\s+/).filter(Boolean));
  }
  get textContent() {
    if (this.children.length === 0) return this._text;
    return this.children.map((child) => child.textContent).join('');
  }
  set textContent(value) {
    this.children = [];
    this._text = String(value);
  }
  appendChild(child) {
    if (child.parentNode) {
      child.parentNode.removeChild(child);
    }
    child.parentNode = this;
    this.children.push(child);
    return child;
  }
  removeChild(child) {
    const idx = this.children.indexOf(child);
    if (idx !== -1) this.children.splice(idx, 1);
    child.parentNode = null;
    return child;
  }
  getAttribute(name) {
    return Object.prototype.hasOwnProperty.call(this.attrs, name) ? this.attrs[name] : null;
  }
  setAttribute(name, value) {
    const str = String(value);
    this.attrs[name] = str;
    if (name === 'title') this.title = str;
    if (name === 'lang') this.lang = str;
  }
  removeAttribute(name) {
    delete this.attrs[name];
  }
  hasAttribute(name) {
    return Object.prototype.hasOwnProperty.call(this.attrs, name);
  }
  addEventListener(type, fn, capture = false) {
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push({ fn, capture: Boolean(capture) });
  }
  click() {
    this.clickedCount += 1;
    this.dispatch('click');
  }
  select() {
    this.selected = true;
  }
  setSelectionRange() {}
  dispatch(type, event = {}) {
    let defaultPrevented = false;
    let propagationStopped = false;
    const fullEvent = {
      type,
      target: this,
      preventDefault() {
        defaultPrevented = true;
      },
      stopPropagation() {
        propagationStopped = true;
      },
      ...event,
    };
    let node = this;
    while (node) {
      for (const entry of node.listeners.get(type) || []) {
        entry.fn(fullEvent);
      }
      if (propagationStopped) break;
      node = node.parentNode;
    }
    return { defaultPrevented, propagationStopped, event: fullEvent };
  }
  matches(selector) {
    const s = selector.trim();
    if (s.startsWith('.')) return this.classList.contains(s.slice(1));
    if (s.startsWith('#')) return this.attrs.id === s.slice(1);
    const attrEq = s.match(/^\[([^\]=]+)="([^"]*)"\]$/);
    if (attrEq) return this.getAttribute(attrEq[1]) === attrEq[2];
    const attrOnly = s.match(/^\[([^\]]+)\]$/);
    if (attrOnly) return this.hasAttribute(attrOnly[1]);
    return this.tagName === s.toUpperCase();
  }
  querySelectorAll(selector) {
    const out = [];
    const walk = (node) => {
      for (const child of node.children) {
        if (child.matches(selector)) out.push(child);
        walk(child);
      }
    };
    walk(this);
    return out;
  }
  querySelector(selector) {
    return this.querySelectorAll(selector)[0] || null;
  }
}

function parseTagAttrs(attrText) {
  const attrs = {};
  for (const [, k, v1, v2] of attrText.matchAll(/([a-zA-Z0-9_-]+)(?:="([^"]*)"|='([^']*)')?/g)) {
    attrs[k] = v1 ?? v2 ?? '';
  }
  return attrs;
}

const VOID_TAGS = new Set(['meta', 'link', 'br', 'hr', 'img', 'input']);

function applyHtmlToken(stack, match) {
  const [, closing, tag, attrText, text] = match;
  if (text !== undefined) {
    if (text.trim() !== '' && stack.length > 0) {
      const current = stack[stack.length - 1];
      if (current.children.length === 0) current._text += text;
    }
    return;
  }
  const lowerTag = tag.toLowerCase();
  if (closing) {
    if (stack.length > 1) stack.pop();
    return;
  }
  const el = new MiniElement(lowerTag, parseTagAttrs(attrText));
  stack[stack.length - 1].appendChild(el);
  if (!VOID_TAGS.has(lowerTag) && !attrText.trim().endsWith('/')) {
    stack.push(el);
  }
}

function parseMiniDom(html) {
  const withoutHeadScripts = html
    .replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, '')
    .replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, '');
  const htmlTag = withoutHeadScripts.match(/<html\b([^>]*)>/i);
  const docEl = new MiniElement('html', htmlTag ? parseTagAttrs(htmlTag[1]) : {});
  const body = new MiniElement('body');
  docEl.appendChild(body);
  const bodyMatch = withoutHeadScripts.match(/<body\b[^>]*>([\s\S]*?)<\/body>/i);
  const bodyHtml = bodyMatch ? bodyMatch[1] : withoutHeadScripts;
  const stack = [body];
  for (const match of bodyHtml.matchAll(/<(\/)?([a-zA-Z0-9-]+)([^>]*)>|([^<]+)/g)) {
    applyHtmlToken(stack, match);
  }

  const docListeners = new Map();
  const execCopied = [];
  let execCopyShouldSucceed = true;

  const doc = {
    documentElement: docEl,
    body,
    title: '',
    _listeners: docListeners,
    _execCopied: execCopied,
    setExecCopyResult(ok) {
      execCopyShouldSucceed = ok;
    },
    createElement(tag) {
      return new MiniElement(tag);
    },
    getElementById(id) {
      return docEl.querySelector(`#${id}`);
    },
    querySelector(sel) {
      return docEl.querySelector(sel);
    },
    querySelectorAll(sel) {
      return docEl.querySelectorAll(sel);
    },
    addEventListener(type, fn, capture = false) {
      if (!docListeners.has(type)) docListeners.set(type, []);
      docListeners.get(type).push({ fn, capture: Boolean(capture) });
    },
    dispatchCapture(type, event = {}) {
      let defaultPrevented = false;
      let propagationStopped = false;
      const fullEvent = {
        type,
        preventDefault() {
          defaultPrevented = true;
        },
        stopPropagation() {
          propagationStopped = true;
        },
        ...event,
      };
      for (const entry of docListeners.get(type) || []) {
        if (entry.capture) entry.fn(fullEvent);
      }
      return { defaultPrevented, propagationStopped };
    },
    execCommand(cmd) {
      if (cmd !== 'copy') return false;
      const textarea = body.querySelector('textarea');
      if (textarea) execCopied.push(textarea.value);
      return execCopyShouldSucceed;
    },
  };
  return doc;
}

class MockFormData {
  constructor() {
    this.entries = [];
  }
  append(name, value, filename) {
    this.entries.push({ name, value, filename });
  }
}

function createStorage(initial = {}) {
  const store = new Map(Object.entries(initial));
  return {
    getItem(key) {
      return store.has(key) ? store.get(key) : null;
    },
    setItem(key, value) {
      store.set(key, String(value));
    },
    removeItem(key) {
      store.delete(key);
    },
  };
}

function mountTerminal(
  target,
  {
    storage = createStorage(),
    fetchImpl = null,
    clipboardMode = 'async',
    termAvailable = true,
  } = {},
) {
  const html = getTerminalHtml(target);
  const document = parseMiniDom(html);
  const windowListeners = new Map();
  const pasted = [];
  const rawInputs = [];
  let focusCount = 0;
  const clipboardWrites = [];
  const scheduledTimers = [];
  let nextTimerId = 1;

  const termMock = {
    paste(text) {
      pasted.push(text);
    },
    input(text) {
      rawInputs.push(text);
    },
    focus() {
      focusCount += 1;
    },
  };
  termMock['fit'] = () => {};

  let navigatorObj = {};
  if (clipboardMode === 'async') {
    navigatorObj = {
      clipboard: {
        writeText(text) {
          clipboardWrites.push(text);
          return Promise.resolve();
        },
      },
    };
  } else if (clipboardMode === 'reject') {
    navigatorObj = {
      clipboard: {
        writeText() {
          return Promise.reject(new Error('NotAllowedError'));
        },
      },
    };
  } else if (clipboardMode === 'none') {
    navigatorObj = {};
  }

  const windowObj = {
    document,
    localStorage: storage,
    location: { pathname: target },
    term: termAvailable ? termMock : null,
    navigator: navigatorObj,
    FormData: MockFormData,
    matchMedia() {
      return { matches: true };
    },
    Event: class MiniEvent {
      constructor(type) {
        this.type = type;
      }
    },
    CustomEvent: class MiniCustomEvent {
      constructor(type, init = {}) {
        this.type = type;
        this.detail = init.detail;
      }
    },
    addEventListener(type, fn, capture = false) {
      if (!windowListeners.has(type)) windowListeners.set(type, []);
      windowListeners.get(type).push({ fn, capture: Boolean(capture) });
    },
    dispatchEvent(ev) {
      for (const entry of windowListeners.get(ev.type) || []) {
        entry.fn(ev);
      }
    },
    dispatchWindow(type, event = {}) {
      let defaultPrevented = false;
      let propagationStopped = false;
      const fullEvent = {
        type,
        preventDefault() {
          defaultPrevented = true;
        },
        stopPropagation() {
          propagationStopped = true;
        },
        ...event,
      };
      for (const entry of windowListeners.get(type) || []) {
        entry.fn(fullEvent);
      }
      return { defaultPrevented, propagationStopped, event: fullEvent };
    },
    requestAnimationFrame(fn) {
      fn();
    },
    setTimeout(fn, ms) {
      const id = nextTimerId++;
      scheduledTimers.push({ id, fn, ms, cleared: false });
      return id;
    },
    clearTimeout(id) {
      const entry = scheduledTimers.find((t) => t.id === id);
      if (entry) entry.cleared = true;
    },
    setInterval() {
      return 0;
    },
    clearInterval() {},
  };
  if (fetchImpl) {
    windowObj.fetch = fetchImpl;
  }
  windowObj.window = windowObj;

  const context = vm.createContext(windowObj);
  for (const script of extractScripts(html)) {
    vm.runInContext(script, context);
  }

  return {
    html,
    window: windowObj,
    document,
    storage,
    termMock,
    pasted,
    rawInputs,
    clipboardWrites,
    scheduledTimers,
    get focusCount() {
      return focusCount;
    },
    flushTimersUpTo(maxMs) {
      for (const t of [...scheduledTimers]) {
        if (!t.cleared && t.ms <= maxMs) {
          t.cleared = true;
          t.fn();
        }
      }
    },
  };
}

async function flushMicrotasks() {
  for (let i = 0; i < 8; i += 1) {
    await Promise.resolve();
  }
}

test('all injected upload, keyboard, and i18n scripts on /claude/ and /shell/ pass JS syntax validation', () => {
  for (const target of ['/claude/', '/shell/']) {
    const html = getTerminalHtml(target);
    const scripts = extractScripts(html);
    assert.ok(scripts.length >= 4, `${target} should include page, i18n, keyboard, and upload scripts`);
    for (const body of scripts) {
      assert.doesNotThrow(() => new Function(body), `${target} script syntax error`);
    }
    // Drop overlay must always keep pointer-events:none
    assert.match(html, /\.hc-drop-overlay\{[^}]*pointer-events:none/);
    // Toolbar upload trigger is a <label> linked to <input type="file" multiple>
    assert.match(html, /<label class="hc-mc-tool hc-upload-trigger" for="hc-upload-input"/);
    assert.match(html, /<input id="hc-upload-input" class="hc-upload-input" type="file" multiple/);
  }
});

test('capture-phase paste intercepts clipboard files while leaving text paste completely untouched', async () => {
  const fetchCalls = [];
  const fetchImpl = (url, opts) => {
    fetchCalls.push({ url, opts });
    return Promise.resolve({
      ok: true,
      status: 200,
      json: () =>
        Promise.resolve({
          ok: true,
          target: 'claude',
          files: [
            {
              name: '20261207-063000-a1b2-image.png',
              original_name: 'image.png',
              path: '/workspace/.uploads/20261207-063000-a1b2-image.png',
              size: 512,
              content_type: 'image/png',
              is_media: true,
            },
          ],
        }),
    });
  };

  const env = mountTerminal('/claude/', { fetchImpl });

  // Verify capture-phase registration on document
  const pasteListeners = env.document._listeners.get('paste') || [];
  assert.equal(pasteListeners.length, 1);
  assert.equal(pasteListeners[0].capture, true, 'paste listener must use capture phase');

  // 1. Ordinary text paste -> untouched, no fetch
  const textRes = env.document.dispatchCapture('paste', {
    clipboardData: {
      items: [{ kind: 'string', type: 'text/plain' }],
      files: [],
    },
  });
  assert.equal(textRes.defaultPrevented, false);
  assert.equal(textRes.propagationStopped, false);
  assert.equal(fetchCalls.length, 0);

  // 2. Clipboard screenshot paste -> intercepted, uploaded, inserted as @path (no Enter)
  const clipFile = { name: 'image.png', type: 'image/png', size: 512 };
  const imgRes = env.document.dispatchCapture('paste', {
    clipboardData: {
      items: [
        { kind: 'string', type: 'text/plain' },
        { kind: 'file', type: 'image/png', getAsFile: () => clipFile },
      ],
      files: [clipFile],
    },
  });
  assert.equal(imgRes.defaultPrevented, true);
  assert.equal(imgRes.propagationStopped, true);

  await flushMicrotasks();

  assert.equal(fetchCalls.length, 1);
  assert.equal(fetchCalls[0].url, '/claude/upload');
  assert.equal(fetchCalls[0].opts.method, 'POST');
  assert.equal(fetchCalls[0].opts.credentials, 'same-origin');
  assert.equal(fetchCalls[0].opts.headers['X-Requested-With'], 'holyclauder');
  assert.equal(fetchCalls[0].opts.body.entries.length, 1);

  assert.deepEqual(env.pasted, ['@/workspace/.uploads/20261207-063000-a1b2-image.png ']);
  assert.equal(env.rawInputs.length, 0);
  assert.ok(!env.pasted[0].includes('\r') && !env.pasted[0].includes('\n'));
});

test('mixed multi-file drag-and-drop on /claude/ guards Files, toggles overlay, and dispatches every file as @path individually without Enter', async () => {
  const fetchCalls = [];
  const fetchImpl = (url, opts) => {
    fetchCalls.push({ url, opts });
    return Promise.resolve({
      ok: true,
      status: 200,
      json: () =>
        Promise.resolve({
          ok: true,
          target: 'claude',
          files: [
            {
              name: '20261207-063000-0001-ui.png',
              original_name: 'ui.png',
              path: '/workspace/.uploads/20261207-063000-0001-ui.png',
              size: 100,
              content_type: 'image/png',
              is_media: true,
            },
            {
              name: '20261207-063000-0002-demo.mp4',
              original_name: 'demo.mp4',
              path: '/workspace/.uploads/20261207-063000-0002-demo.mp4',
              size: 200,
              content_type: 'video/mp4',
              is_media: true,
            },
            {
              name: '20261207-063000-0003-spec.pdf',
              original_name: 'spec.pdf',
              path: '/workspace/.uploads/20261207-063000-0003-spec.pdf',
              size: 300,
              content_type: 'application/pdf',
              is_media: false,
            },
            {
              name: '20261207-063000-0004-data.csv',
              original_name: 'data.csv',
              path: '/workspace/.uploads/20261207-063000-0004-data.csv',
              size: 400,
              content_type: 'text/csv',
              is_media: false,
            },
          ],
        }),
    });
  };

  const env = mountTerminal('/claude/', { fetchImpl });
  const overlay = env.document.getElementById('hc-drop-overlay');

  // Non-file drag (e.g. selected text) must NOT show overlay or preventDefault
  const textDrag = env.window.dispatchWindow('dragenter', {
    dataTransfer: { types: ['text/plain'], files: [] },
  });
  assert.equal(textDrag.defaultPrevented, false);
  assert.equal(overlay.classList.contains('is-visible'), false);

  // Nested file dragenter / dragleave keeps overlay visible until depth returns to 0
  const enter1 = env.window.dispatchWindow('dragenter', {
    dataTransfer: { types: ['Files'] },
  });
  assert.equal(enter1.defaultPrevented, true);
  assert.equal(overlay.classList.contains('is-visible'), true);

  env.window.dispatchWindow('dragenter', { dataTransfer: { types: ['Files'] } });
  env.window.dispatchWindow('dragleave', { dataTransfer: { types: ['Files'] } });
  assert.equal(overlay.classList.contains('is-visible'), true, 'overlay stays visible while nested');

  // Drop 4 mixed files
  const dropRes = env.window.dispatchWindow('drop', {
    dataTransfer: {
      types: ['Files'],
      files: [
        { name: 'ui.png', size: 100 },
        { name: 'demo.mp4', size: 200 },
        { name: 'spec.pdf', size: 300 },
        { name: 'data.csv', size: 400 },
      ],
    },
  });
  assert.equal(dropRes.defaultPrevented, true);
  assert.equal(dropRes.propagationStopped, true);
  assert.equal(overlay.classList.contains('is-visible'), false);

  await flushMicrotasks();

  // File 0 dispatched immediately; files 1..3 spaced by 30ms
  assert.deepEqual(env.pasted, ['@/workspace/.uploads/20261207-063000-0001-ui.png ']);

  env.flushTimersUpTo(120);
  assert.deepEqual(env.pasted, [
    '@/workspace/.uploads/20261207-063000-0001-ui.png ',
    '@/workspace/.uploads/20261207-063000-0002-demo.mp4 ',
    '@/workspace/.uploads/20261207-063000-0003-spec.pdf ',
    '@/workspace/.uploads/20261207-063000-0004-data.csv ',
  ]);
  for (const item of env.pasted) {
    assert.ok(!item.includes('\r') && !item.includes('\n'), 'Enter must never be auto-sent');
  }
});

test('/shell/ uploads to /shell/upload and pastes every path with a trailing space', async () => {
  const fetchCalls = [];
  const fetchImpl = (url, opts) => {
    fetchCalls.push({ url, opts });
    return Promise.resolve({
      ok: true,
      status: 200,
      json: () =>
        Promise.resolve({
          ok: true,
          target: 'shell',
          files: [
            {
              name: '20261207-063000-1111-shot.png',
              original_name: 'shot.png',
              path: '/workspace/.uploads/20261207-063000-1111-shot.png',
              size: 120,
              content_type: 'image/png',
              is_media: true,
            },
            {
              name: '20261207-063000-2222-notes.txt',
              original_name: 'notes.txt',
              path: '/workspace/.uploads/20261207-063000-2222-notes.txt',
              size: 80,
              content_type: 'text/plain',
              is_media: false,
            },
          ],
        }),
    });
  };

  const env = mountTerminal('/shell/', { fetchImpl });

  // Verify picker <label> has no pointerdown handler (iOS Safari requirement)
  const trigger = env.document.querySelector('.hc-upload-trigger');
  assert.equal((trigger.listeners.get('pointerdown') || []).length, 0);

  // Trigger file picker via input change event (what tapping <label for="hc-upload-input"> produces)
  const input = env.document.getElementById('hc-upload-input');
  input.value = 'C:\\fakepath\\shot.png';
  input.files = [
    { name: 'shot.png', size: 120 },
    { name: 'notes.txt', size: 80 },
  ];
  input.dispatch('change');
  assert.equal(input.value, '', 'input.value must reset so re-picking the same file works');

  await flushMicrotasks();
  env.flushTimersUpTo(100);

  assert.equal(fetchCalls.length, 1);
  assert.equal(fetchCalls[0].url, '/shell/upload');
  assert.deepEqual(env.pasted, [
    '/workspace/.uploads/20261207-063000-1111-shot.png ',
    '/workspace/.uploads/20261207-063000-2222-notes.txt ',
  ]);
});

test('EN/TH toast shows filename, Copy path (with non-HTTPS execCommand fallback), and Re-insert after reconnect', async () => {
  const fetchImpl = () =>
    Promise.resolve({
      ok: true,
      status: 200,
      json: () =>
        Promise.resolve({
          ok: true,
          target: 'claude',
          files: [
            {
              name: '20261207-063000-beef-report.pdf',
              original_name: '<img src=x> report.pdf',
              path: '/workspace/.uploads/20261207-063000-beef-report.pdf',
              size: 4096,
              content_type: 'application/pdf',
              is_media: false,
            },
          ],
        }),
    });

  // Simulate mobile reconnect: window.term is null during upload AND non-HTTPS (no navigator.clipboard)
  const env = mountTerminal('/claude/', {
    fetchImpl,
    clipboardMode: 'none',
    termAvailable: false,
  });

  const input = env.document.getElementById('hc-upload-input');
  input.files = [{ name: '<img src=x> report.pdf', size: 4096 }];
  input.dispatch('change');
  await flushMicrotasks();

  const region = env.document.getElementById('hc-toast-region');
  const toasts = region.querySelectorAll('.hc-toast');
  assert.equal(toasts.length, 1);

  const toast = toasts[0];
  // XSS-safe rendering: no <img> element injected, raw text shown
  assert.equal(toast.querySelector('img'), null);
  assert.ok(toast.textContent.includes('<img src=x> report.pdf'));
  assert.ok(toast.textContent.includes('/workspace/.uploads/20261207-063000-beef-report.pdf'));

  const copyBtn = toast.querySelector('[data-hc-toast-action="copy"]');
  const reinsertBtn = toast.querySelector('[data-hc-toast-action="reinsert"]');
  assert.equal(copyBtn.textContent, 'Copy path');
  assert.equal(reinsertBtn.textContent, 'Re-insert');

  // Switch EN -> TH live while toast is open
  const uploadLangSelect = env.document.querySelector('[data-hc-lang-select]');
  uploadLangSelect.value = 'th';
  uploadLangSelect.dispatch('change');
  assert.equal(copyBtn.textContent, 'คัดลอกพาธ');
  assert.equal(reinsertBtn.textContent, 'แทรกอีกครั้ง');

  // Copy path falls back to document.execCommand('copy') on non-HTTPS origins
  copyBtn.dispatch('click');
  assert.deepEqual(env.document._execCopied, [
    '/workspace/.uploads/20261207-063000-beef-report.pdf',
  ]);
  assert.equal(copyBtn.textContent, 'คัดลอกแล้ว');

  // Terminal finishes reconnecting; user taps Re-insert -> pastes @<path> + space and focuses
  env.window.term = env.termMock;
  reinsertBtn.dispatch('click');
  assert.deepEqual(env.pasted, ['@/workspace/.uploads/20261207-063000-beef-report.pdf ']);
  assert.equal(env.focusCount, 1);
  assert.equal(reinsertBtn.textContent, 'แทรกแล้ว');
});

test('upload error responses (413, 403, network) show localized error toasts without crashing', async () => {
  let nextResponse = () =>
    Promise.resolve({
      ok: false,
      status: 413,
      json: () => Promise.resolve({ ok: false, error: 'File exceeds maximum size of 25 MiB' }),
    });

  const env = mountTerminal('/claude/', { fetchImpl: () => nextResponse() });
  const input = env.document.getElementById('hc-upload-input');

  // Server 413 error
  input.files = [{ name: 'big.mp4', size: 1024 }];
  input.dispatch('change');
  await flushMicrotasks();

  const region = env.document.getElementById('hc-toast-region');
  let errToast = region.querySelector('.is-error');
  assert.ok(errToast, '413 should render an error toast');
  assert.ok(errToast.textContent.includes('25 MiB'));

  // Dismiss error toast
  errToast.querySelector('[data-hc-toast-action="close"]').dispatch('click');
  assert.equal(region.querySelectorAll('.hc-toast').length, 0);

  // Network error
  nextResponse = () => Promise.reject(new Error('offline'));
  input.files = [{ name: 'shot.png', size: 256 }];
  input.dispatch('change');
  await flushMicrotasks();

  errToast = region.querySelector('.is-error');
  assert.ok(errToast, 'network failure should render an error toast');
  assert.ok(errToast.textContent.includes('Network error'));
});
