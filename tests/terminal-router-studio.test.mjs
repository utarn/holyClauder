import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';
import vm from 'node:vm';

const repoRoot = fileURLToPath(new URL('..', import.meta.url));
const VOID_TAGS = new Set(['meta', 'link', 'input', 'br', 'hr', 'img']);
const SAMPLE_APPS = [
  {
    port: 5173,
    source: 'container',
    label: '<script>vite</script>',
    project: 'web-app',
    process: 'vite',
    direct_url: 'http://127.0.0.1:5173',
  },
  {
    port: 9000,
    source: 'docker',
    label: 'api-ui',
    service: 'web',
    direct_url: 'http://127.0.0.1:9000',
  },
];

function getStudioHtml(options = {}) {
  const kwargs = [];
  if (options.browserMode) kwargs.push(`browser_mode=${JSON.stringify(options.browserMode)}`);
  else if (options.browserEnabled === false) kwargs.push('browser_mode="off"');
  if (options.browserUrl) {
    kwargs.push(`browser_url=${JSON.stringify(options.browserUrl)}`);
  }
  if (options.agentCwd !== undefined) {
    kwargs.push(`agent_cwd=${JSON.stringify(options.agentCwd)}`);
  }
  const code = [
    'import json, sys',
    'sys.path.insert(0, "scripts")',
    'from holyclauder_router.studio import render_studio_html',
    `json.dump({"html": render_studio_html(${kwargs.join(', ')})}, sys.stdout)`,
  ].join('\n');
  const res = spawnSync('python3', ['-I', '-c', code], { cwd: repoRoot, encoding: 'utf8' });
  assert.equal(res.status, 0, res.stderr);
  return JSON.parse(res.stdout).html;
}

function extractScripts(html) {
  return [...html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/g)]
    .map((m) => m[1])
    .filter((body) => body.trim() !== '');
}

function createStyleBag() {
  const props = {};
  return {
    props,
    setProperty(name, value) {
      props[name] = String(value);
    },
    getPropertyValue(name) {
      return props[name] || '';
    },
  };
}

function createClassList(node) {
  const set = new Set((node.attrs.class || '').split(/\s+/).filter(Boolean));
  const sync = () => {
    node.attrs.class = [...set].join(' ');
  };
  return {
    set,
    contains: (name) => set.has(name),
    add: (name) => {
      set.add(name);
      sync();
    },
    remove: (name) => {
      set.delete(name);
      sync();
    },
    toggle(name, force) {
      const on = force === undefined ? !set.has(name) : Boolean(force);
      if (on) set.add(name);
      else set.delete(name);
      sync();
      return on;
    },
  };
}

function matchSingleSelector(el, sel) {
  if (sel.startsWith('.')) return el.classList.contains(sel.slice(1));
  if (sel.startsWith('#')) return el.attrs.id === sel.slice(1);
  if (sel.startsWith('[')) return matchAttrSelector(el, sel);
  return el.tagName === sel.toUpperCase();
}

function matchAttrSelector(el, sel) {
  const eq = sel.match(/^\[([^\]=]+)="([^"]*)"\]$/);
  if (eq) return el.getAttribute(eq[1]) === eq[2];
  const bare = sel.match(/^\[([^\]]+)\]$/);
  return bare ? el.hasAttribute(bare[1]) : false;
}

function walkDescendants(node, sel, out) {
  for (const child of node.children) {
    if (matchSingleSelector(child, sel)) out.push(child);
    walkDescendants(child, sel, out);
  }
  return out;
}

function findById(node, id) {
  if (node.attrs.id === id) return node;
  for (const child of node.children) {
    const found = findById(child, id);
    if (found) return found;
  }
  return null;
}

function initNodeFields(node, attrs) {
  node.value = attrs.value || '';
  node.hidden = 'hidden' in attrs;
  node.disabled = 'disabled' in attrs;
  node.selected = 'selected' in attrs;
  node.title = attrs.title || '';
  node.lang = attrs.lang || '';
}

class StudioNode {
  constructor(tag, attrs = {}) {
    this.tagName = tag.toUpperCase();
    this.attrs = { ...attrs };
    this.children = [];
    this.parentNode = null;
    this._text = '';
    initNodeFields(this, attrs);
    this.style = createStyleBag();
    this.listeners = new Map();
    this.classList = createClassList(this);
    this.contentWindow = null;
    this.srcHistory = attrs.src ? [attrs.src] : [];
  }
  get textContent() {
    if (this.children.length === 0) return this._text;
    return this.children.map((c) => c.textContent).join('');
  }
  set textContent(val) {
    this.children = [];
    this._text = String(val);
  }
  appendChild(child) {
    child.parentNode = this;
    this.children.push(child);
    return child;
  }
  getAttribute(name) {
    return Object.prototype.hasOwnProperty.call(this.attrs, name) ? this.attrs[name] : null;
  }
  setAttribute(name, val) {
    const str = String(val);
    this.attrs[name] = str;
    if (name === 'title') this.title = str;
    if (name === 'lang') this.lang = str;
    if (name === 'src') this.srcHistory.push(str);
  }
  removeAttribute(name) {
    delete this.attrs[name];
  }
  hasAttribute(name) {
    return Object.prototype.hasOwnProperty.call(this.attrs, name);
  }
  addEventListener(type, fn) {
    const list = this.listeners.get(type) || [];
    list.push(fn);
    this.listeners.set(type, list);
  }
  dispatch(type, extra = {}) {
    const ev = {
      type,
      target: this,
      defaultPrevented: false,
      preventDefault() {
        this.defaultPrevented = true;
      },
      ...extra,
    };
    for (const fn of this.listeners.get(type) || []) fn(ev);
    return ev;
  }
  querySelector(sel) {
    return walkDescendants(this, sel.trim(), [])[0] || null;
  }
  querySelectorAll(sel) {
    return walkDescendants(this, sel.trim(), []);
  }
}

function decodeEntities(text) {
  return text
    .replaceAll('&quot;', '"')
    .replaceAll('&amp;', '&')
    .replaceAll('&lt;', '<')
    .replaceAll('&gt;', '>');
}

function parseAttrs(raw) {
  const attrs = {};
  const re = /([a-zA-Z0-9:-]+)(?:\s*=\s*"([^"]*)")?/g;
  for (const m of raw.matchAll(re)) {
    attrs[m[1]] = m[2] === undefined ? '' : decodeEntities(m[2]);
  }
  return attrs;
}

function openTagToken(token, stack) {
  const match = token.match(/^<([a-zA-Z0-9-]+)([\s\S]*?)(\/?)>$/);
  if (!match) return;
  const tag = match[1].toLowerCase();
  const el = new StudioNode(tag, parseAttrs(match[2]));
  stack[stack.length - 1].appendChild(el);
  if (!match[3] && !VOID_TAGS.has(tag)) stack.push(el);
}

function closeTagToken(stack) {
  if (stack.length > 1) stack.pop();
}

function applyToken(tok, stack) {
  if (tok.startsWith('</')) return closeTagToken(stack);
  if (tok.startsWith('<')) return openTagToken(tok, stack);
  if (tok.trim()) stack[stack.length - 1]._text += decodeEntities(tok);
}

function parseStudioDom(html) {
  const cleaned = html
    .replace(/<!doctype[^>]*>/i, '')
    .replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, '')
    .replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, '');
  const root = new StudioNode('#document');
  const stack = [root];
  for (const tok of cleaned.match(/<[^>]+>|[^<]+/g) || []) applyToken(tok, stack);
  return {
    documentElement: root.querySelector('html') || root,
    title: '',
    createElement: (tag) => new StudioNode(tag),
    getElementById: (id) => findById(root, id),
    querySelector: (sel) => root.querySelector(sel),
    querySelectorAll: (sel) => root.querySelectorAll(sel),
  };
}

function createMemoryStorage(seed = {}) {
  const map = new Map(Object.entries(seed));
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
  };
}

function createWindowEvents() {
  const map = new Map();
  return {
    addEventListener(type, fn) {
      const list = map.get(type) || [];
      list.push(fn);
      map.set(type, list);
    },
    dispatchEvent(ev) {
      for (const fn of map.get(ev.type) || []) fn(ev);
    },
  };
}

function createMockFetch(handler, fetchUrls) {
  return async (url, init) => {
    fetchUrls.push(url);
    return handler(url, init);
  };
}

function jsonResponse(body, status = 200) {
  return { ok: status >= 200 && status < 300, status, json: async () => body };
}

async function flushMicrotasks() {
  for (let i = 0; i < 6; i++) await Promise.resolve();
}

function createMockHistory(location, historyCalls) {
  return {
    replaceState: (_s, _t, url) => {
      historyCalls.push(url);
      const [pathPart, queryPart] = String(url).split('?');
      location.pathname = pathPart;
      location.search = queryPart ? `?${queryPart}` : '';
    },
  };
}

function createLocation(opts) {
  return { pathname: opts.pathname || '/studio', search: opts.search || '' };
}

function buildStudioWindow(doc, storage, opts, historyCalls, fetchUrls) {
  const width = opts.innerWidth ?? 1280;
  const location = createLocation(opts);
  const defaultFetch = () => jsonResponse({ ok: true, apps: SAMPLE_APPS });
  const win = {
    document: doc,
    localStorage: storage,
    location,
    innerWidth: width,
    history: createMockHistory(location, historyCalls),
    matchMedia: (q) => ({ matches: q.includes('899px') && width < 900 }),
    fetch: createMockFetch(opts.fetchImpl || defaultFetch, fetchUrls),
    URLSearchParams,
    Event: class {
      constructor(type) {
        this.type = type;
      }
    },
    CustomEvent: class {
      constructor(type, init = {}) {
        this.type = type;
        this.detail = init.detail;
      }
    },
    ...createWindowEvents(),
  };
  win.window = win;
  return win;
}

function mountStudio(opts = {}) {
  const html = opts.html || getStudioHtml(opts);
  const doc = parseStudioDom(html);
  const storage = createMemoryStorage(opts.storage || {});
  const historyCalls = [];
  const fetchUrls = [];
  const claudeRefits = [];
  const claudeLangCalls = [];
  const previewReloads = [];

  attachFrameMocks(doc, claudeRefits, claudeLangCalls, previewReloads);
  doc.getElementById('hc-studio-workspace').getBoundingClientRect = () => ({
    left: 0,
    width: 1000,
    top: 0,
    height: 700,
  });

  const win = buildStudioWindow(doc, storage, opts, historyCalls, fetchUrls);
  const ctx = vm.createContext({ ...win, globalThis: win });
  for (const script of extractScripts(html)) vm.runInContext(script, ctx);

  return { doc, win, storage, historyCalls, fetchUrls, claudeRefits, claudeLangCalls, previewReloads };
}

function attachFrameMocks(doc, claudeRefits, claudeLangCalls, previewReloads) {
  const claudeFrame = doc.getElementById('hc-studio-claude-frame');
  let claudeLang = 'en';
  claudeFrame.contentWindow = {
    dispatchEvent: (ev) => claudeRefits.push(ev.type),
    term: { fit: () => claudeRefits.push('term.fit') },
    HolyClauderI18n: {
      getLang: () => claudeLang,
      setLang: (next) => {
        claudeLang = next;
        claudeLangCalls.push(next);
      },
    },
  };
  const previewFrame = doc.getElementById('hc-studio-preview-frame');
  previewFrame.contentWindow = {
    location: {
      pathname: '/preview/5173/',
      search: '',
      hash: '',
      reload: () => previewReloads.push('reload'),
    },
  };
}

test('every script block on /studio parses as valid JavaScript', () => {
  const scripts = extractScripts(getStudioHtml());
  assert.ok(scripts.length >= 2, 'expected i18n and studio scripts');
  for (const body of scripts) {
    assert.doesNotThrow(() => new Function(body));
  }
});

test('Studio remote-browser action opens the surface and navigates the active app via CDP', async () => {
  const surface = 'http://myhost.example:27683/';
  const calls = [];
  const env = mountStudio({
    browserUrl: surface,
    fetchImpl: (url, init = {}) => {
      calls.push({ url, init });
      if (url.startsWith('/api/apps')) {
        return jsonResponse({ ok: true, apps: SAMPLE_APPS });
      }
      if (url === '/api/browser/open') {
        return jsonResponse({ ok: true, navigated: true });
      }
      return jsonResponse({ ok: false }, 404);
    },
  });
  await flushMicrotasks();

  const link = env.doc.getElementById('hc-studio-open-browser');
  assert.ok(link, 'remote-browser action should render');
  assert.equal(link.getAttribute('href'), surface);
  assert.equal(link.getAttribute('target'), '_blank');
  assert.equal(link.getAttribute('rel'), 'noopener noreferrer');

  link.dispatch('click');
  await flushMicrotasks();
  const open = calls.find((call) => call.url === '/api/browser/open');
  assert.ok(open, 'click should POST /api/browser/open');
  assert.equal(open.init.method, 'POST');
  assert.equal(open.init.headers['X-Requested-With'], 'holyclauder');
  assert.equal(open.init.headers['Content-Type'], 'application/json');
  assert.deepEqual(JSON.parse(open.init.body), { port: 5173 });

  // Disabled mode renders a clear span state, not a dead link.
  const disabled = mountStudio({
    browserEnabled: false,
    fetchImpl: (url) => {
      if (url.startsWith('/api/apps')) {
        return jsonResponse({ ok: true, apps: SAMPLE_APPS });
      }
      return jsonResponse({ ok: false }, 404);
    },
  });
  await flushMicrotasks();
  const disabledAction = disabled.doc.getElementById('hc-studio-open-browser');
  assert.equal(disabledAction.tagName, 'SPAN');
  assert.equal(disabledAction.getAttribute('data-hc-browser-state'), 'disabled');
  assert.equal(disabled.doc.querySelector('[data-hc-action="open-browser"]'), null);

  // Local mode omits the remote action entirely while keeping the rest of the
  // split-screen workspace and the local Preview/Direct affordances.
  const local = mountStudio({
    browserMode: 'local',
    fetchImpl: (url) => {
      if (url.startsWith('/api/apps')) {
        return jsonResponse({ ok: true, apps: SAMPLE_APPS });
      }
      return jsonResponse({ ok: false }, 404);
    },
  });
  await flushMicrotasks();
  assert.equal(local.doc.getElementById('hc-studio-open-browser'), null);
  assert.equal(local.doc.querySelector('[data-hc-action="open-browser"]'), null);
  assert.equal(local.doc.querySelector('[data-hc-browser-state="disabled"]'), null);
  assert.ok(local.doc.getElementById('hc-studio-open-preview'), 'Open Preview should remain');
  assert.ok(local.doc.getElementById('hc-studio-open-direct'), 'Open Direct should remain');
  assert.ok(local.doc.getElementById('hc-studio-app-select'), 'app selector should remain');
  assert.ok(local.doc.getElementById('hc-studio-path-input'), 'path bar should remain');
  assert.ok(local.doc.getElementById('hc-studio-vp-desktop'), 'Desktop toggle should remain');
  assert.ok(local.doc.getElementById('hc-studio-vp-mobile'), 'Mobile toggle should remain');
  assert.ok(local.doc.getElementById('hc-studio-agent-pane'), 'agent pane should remain');

  // /api/apps still loads and the preview selector still drives navigation.
  assert.deepEqual(local.fetchUrls, ['/api/apps']);
  const localSelect = local.doc.getElementById('hc-studio-app-select');
  assert.equal(localSelect.value, '5173');
  localSelect.value = '9000';
  localSelect.dispatch('change');
  assert.equal(local.doc.getElementById('hc-studio-preview-frame').getAttribute('src'), '/preview/9000/');
});

test('loads /api/apps, populates selector safely, updates preview/direct links and URL', async () => {
  const env = mountStudio();
  await flushMicrotasks();

  assert.deepEqual(env.fetchUrls, ['/api/apps']);
  const select = env.doc.getElementById('hc-studio-app-select');
  assert.equal(select.disabled, false);
  assert.equal(select.children.length, 2);
  assert.equal(select.value, '5173');
  assert.ok(select.children[0].textContent.includes('<script>vite</script> (:5173'));
  assert.ok(select.children[1].textContent.includes('api-ui (:9000'));

  const previewFrame = env.doc.getElementById('hc-studio-preview-frame');
  assert.equal(previewFrame.getAttribute('src'), '/preview/5173/');
  assert.equal(env.doc.getElementById('hc-studio-open-preview').getAttribute('href'), '/preview/5173/');
  assert.equal(env.doc.getElementById('hc-studio-open-direct').getAttribute('href'), 'http://127.0.0.1:5173');
  assert.equal(env.doc.getElementById('hc-studio-empty').hidden, true);
  assert.equal(env.doc.getElementById('hc-studio-frame-wrap').hidden, false);
  assert.deepEqual(env.historyCalls, ['/studio?port=5173']);
});

test('supports ?port= deep-link (known and starting), ignores invalid ports, and switches apps', async () => {
  const env = mountStudio({ search: '?port=9000' });
  await flushMicrotasks();

  const select = env.doc.getElementById('hc-studio-app-select');
  assert.equal(select.value, '9000');
  assert.equal(env.doc.getElementById('hc-studio-preview-frame').getAttribute('src'), '/preview/9000/');
  assert.equal(env.doc.getElementById('hc-studio-open-direct').getAttribute('href'), 'http://127.0.0.1:9000');

  select.value = '5173';
  select.dispatch('change');
  assert.equal(env.doc.getElementById('hc-studio-preview-frame').getAttribute('src'), '/preview/5173/');
  assert.equal(env.doc.getElementById('hc-studio-open-direct').getAttribute('href'), 'http://127.0.0.1:5173');
  assert.equal(env.win.location.search, '?port=5173');

  const starting = mountStudio({ search: '?port=3000', fetchImpl: () => jsonResponse({ ok: true, apps: [] }) });
  await flushMicrotasks();
  assert.equal(starting.doc.getElementById('hc-studio-app-select').value, '3000');
  assert.equal(starting.doc.getElementById('hc-studio-preview-frame').getAttribute('src'), '/preview/3000/');

  const reserved = mountStudio({ search: '?port=5432', fetchImpl: () => jsonResponse({ ok: true, apps: [] }) });
  await flushMicrotasks();
  assert.equal(reserved.doc.getElementById('hc-studio-empty').hidden, false);
  assert.equal(reserved.doc.getElementById('hc-studio-preview-frame').getAttribute('src'), null);
});

test('the Studio agent iframe directory is fixed for the page load', async () => {
  const env = mountStudio({
    search: '?port=9000',
    agentCwd: '/workspace/web-app',
  });
  const frame = env.doc.getElementById('hc-studio-claude-frame');
  assert.equal(frame.getAttribute('src'), '/claude/?arg=/workspace/web-app');
  assert.deepEqual(frame.srcHistory, ['/claude/?arg=/workspace/web-app']);
  await flushMicrotasks();

  // Switching the preview app re-points only the Preview frame and URL; the
  // Agent frame stays in the directory resolved when the page was rendered.
  const select = env.doc.getElementById('hc-studio-app-select');
  select.value = '5173';
  select.dispatch('change');
  await flushMicrotasks();

  assert.equal(
    env.doc.getElementById('hc-studio-preview-frame').getAttribute('src'),
    '/preview/5173/',
  );
  assert.equal(env.win.location.search, '?port=5173');
  assert.equal(frame.getAttribute('src'), '/claude/?arg=/workspace/web-app');
  assert.deepEqual(frame.srcHistory, ['/claude/?arg=/workspace/web-app']);
});

test('the Studio agent iframe keeps /claude/ without a selected app directory', () => {
  const env = mountStudio({ search: '?port=9000' });
  const frame = env.doc.getElementById('hc-studio-claude-frame');
  assert.equal(frame.getAttribute('src'), '/claude/');
  assert.deepEqual(frame.srcHistory, ['/claude/']);
});

test('normalizes path bar, blocks escapes, and reloads preview safely', async () => {
  const env = mountStudio();
  await flushMicrotasks();

  const pathForm = env.doc.getElementById('hc-studio-path-form');
  const pathInput = env.doc.getElementById('hc-studio-path-input');
  const previewFrame = env.doc.getElementById('hc-studio-preview-frame');

  pathInput.value = 'dashboard/users?tab=2#top';
  pathForm.dispatch('submit');
  assert.equal(pathInput.value, '/dashboard/users?tab=2#top');
  assert.equal(previewFrame.getAttribute('src'), '/preview/5173/dashboard/users?tab=2#top');
  assert.equal(
    env.doc.getElementById('hc-studio-open-direct').getAttribute('href'),
    'http://127.0.0.1:5173/dashboard/users?tab=2#top',
  );

  for (const unsafe of ['//evil.com/phish', 'https://evil.com/x', 'javascript:alert(1)']) {
    pathInput.value = unsafe;
    pathForm.dispatch('submit');
    assert.equal(pathInput.value, '/', `unsafe path should reset: ${unsafe}`);
    assert.equal(previewFrame.getAttribute('src'), '/preview/5173/');
  }

  pathInput.value = '/../files/secret';
  pathForm.dispatch('submit');
  assert.equal(pathInput.value, '/files/secret');
  assert.equal(previewFrame.getAttribute('src'), '/preview/5173/files/secret');

  env.previewReloads.length = 0;
  env.doc.getElementById('hc-studio-reload').dispatch('click');
  assert.deepEqual(env.previewReloads, ['reload']);

  // Submitting the already-loaded path also triggers a real reload.
  pathForm.dispatch('submit');
  assert.deepEqual(env.previewReloads, ['reload', 'reload']);
});

test('toggles Desktop and Mobile (390x844) viewport without reloading iframes', async () => {
  const env = mountStudio();
  await flushMicrotasks();

  const shell = env.doc.getElementById('hc-studio-shell');
  const claudeFrame = env.doc.getElementById('hc-studio-claude-frame');
  const previewFrame = env.doc.getElementById('hc-studio-preview-frame');
  const claudeCountBefore = claudeFrame.srcHistory.length;
  const previewCountBefore = previewFrame.srcHistory.length;

  env.doc.getElementById('hc-studio-vp-mobile').dispatch('click');
  assert.equal(shell.getAttribute('data-hc-viewport'), 'mobile');
  assert.equal(env.doc.getElementById('hc-studio-vp-mobile').getAttribute('aria-pressed'), 'true');
  assert.equal(env.doc.getElementById('hc-studio-vp-desktop').getAttribute('aria-pressed'), 'false');

  env.doc.getElementById('hc-studio-vp-desktop').dispatch('click');
  assert.equal(shell.getAttribute('data-hc-viewport'), 'desktop');
  assert.equal(claudeFrame.srcHistory.length, claudeCountBefore);
  assert.equal(previewFrame.srcHistory.length, previewCountBefore);
});

test('drags and keyboard-resizes splitter, clamps ratio, persists in localStorage, and refits claude', async () => {
  const env = mountStudio({ storage: { 'holyclauder.studio.splitRatio': '0.35' } });
  await flushMicrotasks();

  const workspace = env.doc.getElementById('hc-studio-workspace');
  const splitter = env.doc.getElementById('hc-studio-splitter');
  assert.equal(splitter.getAttribute('aria-valuenow'), '35');
  assert.equal(workspace.style.getPropertyValue('--hc-split-pct'), '35.00%');

  splitter.dispatch('pointerdown', { button: 0, clientX: 350, pointerId: 1 });
  assert.equal(workspace.classList.contains('is-resizing'), true);
  env.win.dispatchEvent({ type: 'pointermove', clientX: 620 });
  assert.equal(splitter.getAttribute('aria-valuenow'), '62');
  env.win.dispatchEvent({ type: 'pointerup' });
  assert.equal(workspace.classList.contains('is-resizing'), false);
  assert.equal(env.storage.getItem('holyclauder.studio.splitRatio'), '0.62');
  assert.ok(env.claudeRefits.includes('term.fit'));

  splitter.dispatch('keydown', { key: 'End' });
  assert.equal(splitter.getAttribute('aria-valuenow'), '80');
  assert.equal(env.storage.getItem('holyclauder.studio.splitRatio'), '0.8');

  splitter.dispatch('keydown', { key: 'Home' });
  assert.equal(splitter.getAttribute('aria-valuenow'), '20');
  assert.equal(env.storage.getItem('holyclauder.studio.splitRatio'), '0.2');
});

test('mobile <900px switches Agent and Preview tabs while keeping both iframes mounted and alive', async () => {
  const env = mountStudio({ innerWidth: 390 });
  await flushMicrotasks();

  const shell = env.doc.getElementById('hc-studio-shell');
  const agentPane = env.doc.getElementById('hc-studio-agent-pane');
  const previewPane = env.doc.getElementById('hc-studio-preview-pane');
  const claudeFrame = env.doc.getElementById('hc-studio-claude-frame');
  const previewFrame = env.doc.getElementById('hc-studio-preview-frame');
  const claudeWrites = claudeFrame.srcHistory.length;
  const previewWrites = previewFrame.srcHistory.length;

  assert.equal(shell.getAttribute('data-hc-studio-tab'), 'agent');
  assert.equal(agentPane.getAttribute('aria-hidden'), 'false');
  assert.equal(previewPane.getAttribute('aria-hidden'), 'true');
  assert.equal(env.doc.getElementById('hc-studio-tab-port').textContent, ':5173');

  env.doc.getElementById('hc-studio-tab-preview').dispatch('click');
  assert.equal(shell.getAttribute('data-hc-studio-tab'), 'preview');
  assert.equal(agentPane.getAttribute('aria-hidden'), 'true');
  assert.equal(previewPane.getAttribute('aria-hidden'), 'false');
  assert.equal(env.doc.getElementById('hc-studio-claude-frame'), claudeFrame);
  assert.equal(env.doc.getElementById('hc-studio-preview-frame'), previewFrame);

  env.doc.getElementById('hc-studio-tab-agent').dispatch('click');
  assert.equal(shell.getAttribute('data-hc-studio-tab'), 'agent');
  assert.equal(claudeFrame.srcHistory.length, claudeWrites);
  assert.equal(previewFrame.srcHistory.length, previewWrites);
  assert.ok(env.claudeRefits.includes('resize'));
});

test('shows bilingual empty state, refreshes /api/apps?refresh=1, and switches EN/TH without reload', async () => {
  let call = 0;
  const env = mountStudio({
    fetchImpl: () => {
      call += 1;
      if (call === 1) return jsonResponse({ ok: true, apps: [] });
      if (call === 2) return jsonResponse({}, 500);
      return jsonResponse({ ok: true, apps: SAMPLE_APPS });
    },
  });
  await flushMicrotasks();

  assert.equal(env.doc.getElementById('hc-studio-empty').hidden, false);
  assert.equal(env.doc.getElementById('hc-studio-reload').disabled, true);
  assert.equal(env.doc.getElementById('hc-studio-open-direct').getAttribute('aria-disabled'), 'true');

  env.doc.getElementById('hc-studio-refresh-apps').dispatch('click');
  await flushMicrotasks();
  assert.deepEqual(env.fetchUrls, ['/api/apps', '/api/apps?refresh=1']);
  assert.equal(env.doc.getElementById('hc-studio-error-banner').hidden, false);

  env.doc.getElementById('hc-studio-empty-refresh').dispatch('click');
  await flushMicrotasks();
  assert.equal(env.doc.getElementById('hc-studio-error-banner').hidden, true);
  assert.equal(env.doc.getElementById('hc-studio-empty').hidden, true);

  const claudeWrites = env.doc.getElementById('hc-studio-claude-frame').srcHistory.length;
  const previewWrites = env.doc.getElementById('hc-studio-preview-frame').srcHistory.length;
  const studioLangSelect = env.doc.querySelector('[data-hc-lang-select]');
  studioLangSelect.value = 'th';
  studioLangSelect.dispatch('change');

  assert.equal(env.doc.documentElement.lang, 'th');
  assert.equal(env.storage.getItem('holyclauder.lang'), 'th');
  assert.equal(env.doc.getElementById('hc-studio-tab-preview').querySelector('[data-i18n]').textContent, 'ดูตัวอย่าง');
  assert.equal(env.doc.getElementById('hc-studio-path-input').getAttribute('placeholder'), '/พาธ?พารามิเตอร์');
  assert.ok(env.doc.getElementById('hc-studio-app-select').children[0].textContent.includes('ในคอนเทนเนอร์'));
  assert.deepEqual(env.claudeLangCalls, ['th']);
  assert.equal(env.doc.getElementById('hc-studio-claude-frame').srcHistory.length, claudeWrites);
  assert.equal(env.doc.getElementById('hc-studio-preview-frame').srcHistory.length, previewWrites);
});
