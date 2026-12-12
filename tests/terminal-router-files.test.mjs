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

function getFilesHtml() {
  const output = runPython(
    [
      'import json, sys',
      'sys.path.insert(0, "scripts")',
      'from holyclauder_router.files_ui import render_files_html',
      'json.dump({"html": render_files_html()}, sys.stdout)',
    ].join('\n'),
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
    this.value = attrs.value || '';
    this.checked = 'checked' in attrs;
    this.files = [];
    this.hidden = 'hidden' in attrs;
    this.disabled = 'disabled' in attrs;
    this.title = attrs.title || '';
    this.lang = attrs.lang || '';
    this.listeners = new Map();
    this.classList = new MiniClassList(this);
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
      child.parentNode.children = child.parentNode.children.filter((c) => c !== child);
    }
    child.parentNode = this;
    this.children.push(child);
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
  addEventListener(type, fn) {
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push(fn);
  }
  focus() {}
  select() {}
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
      for (const fn of node.listeners.get(type) || []) {
        fn(fullEvent);
      }
      if (propagationStopped) break;
      node = node.parentNode;
    }
    return { defaultPrevented, propagationStopped };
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

  return {
    documentElement: docEl,
    body,
    title: '',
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
  };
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

function mountFilesPage({ search = '', storage = createStorage(), fetchImpl }) {
  const html = getFilesHtml();
  const document = parseMiniDom(html);
  const windowListeners = new Map();
  const windowObj = {
    document,
    localStorage: storage,
    location: { pathname: '/files', search },
    FormData: MockFormData,
    fetch: fetchImpl,
    CustomEvent: class MiniCustomEvent {
      constructor(type, init = {}) {
        this.type = type;
        this.detail = init.detail;
      }
    },
    addEventListener(type, fn) {
      if (!windowListeners.has(type)) windowListeners.set(type, []);
      windowListeners.get(type).push(fn);
    },
    dispatchEvent(ev) {
      for (const fn of windowListeners.get(ev.type) || []) fn(ev);
    },
    setTimeout,
    clearTimeout,
  };
  windowObj.window = windowObj;

  const context = vm.createContext(windowObj);
  for (const script of extractScripts(html)) {
    vm.runInContext(script, context);
  }
  return { window: windowObj, document, storage };
}

async function flushMicrotasks() {
  for (let i = 0; i < 30; i += 1) {
    await Promise.resolve();
  }
}

test('every script block on /files parses as valid JavaScript', () => {
  const html = getFilesHtml();
  const scripts = extractScripts(html);
  assert.ok(scripts.length >= 2, '/files should contain i18n and files scripts');
  for (const body of scripts) {
    assert.doesNotThrow(() => new Function(body), '/files script has a syntax error');
  }
});

test('/files supports folder navigation, Show Hidden toggle, .uploads shortcut, XSS-safe rendering, and EN/TH switch', async () => {
  const fetchCalls = [];
  const fetchImpl = (url, opts) => {
    fetchCalls.push({ url, opts });
    if (url.startsWith('/api/files/list')) {
      const showHidden = url.includes('show_hidden=1');
      const isUploads = url.includes('path=.uploads');
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () =>
          Promise.resolve({
            ok: true,
            path: isUploads ? '.uploads' : '',
            parent: isUploads ? '' : null,
            breadcrumbs: isUploads
              ? [
                  { name: '/workspace', path: '' },
                  { name: '.uploads', path: '.uploads' },
                ]
              : [{ name: '/workspace', path: '' }],
            hidden_count: 2,
            has_uploads_dir: true,
            uploads_path: '.uploads',
            has_env: false,
            has_env_example: false,
            entries: isUploads
              ? [
                  {
                    name: 'shot.png',
                    path: '.uploads/shot.png',
                    type: 'file',
                    size: 2048,
                    is_env: false,
                    is_env_example: false,
                  },
                ]
              : [
                  {
                    name: 'myapp',
                    path: 'myapp',
                    type: 'dir',
                    size: 0,
                    is_env: false,
                    is_env_example: false,
                  },
                  {
                    name: '<img src=x onerror=alert(1)>.txt',
                    path: '<img src=x onerror=alert(1)>.txt',
                    type: 'file',
                    size: 42,
                    is_env: false,
                    is_env_example: false,
                  },
                  ...(showHidden
                    ? [
                        {
                          name: '.gitignore',
                          path: '.gitignore',
                          type: 'file',
                          size: 12,
                          is_env: false,
                          is_env_example: false,
                        },
                      ]
                    : []),
                ],
          }),
      });
    }
    return Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve({ ok: false }) });
  };

  const env = mountFilesPage({ fetchImpl });
  await flushMicrotasks();

  // XSS-safe rendering: zero injected <img> tags
  const listEl = env.document.getElementById('hc-files-list');
  assert.equal(listEl.querySelector('img'), null);
  assert.ok(listEl.textContent.includes('<img src=x onerror=alert(1)>.txt'));

  // Show Hidden toggle triggers ?show_hidden=1
  const hiddenBtn = env.document.getElementById('hc-files-hidden-toggle');
  hiddenBtn.dispatch('click');
  await flushMicrotasks();
  assert.equal(fetchCalls[1].url, '/api/files/list?path=&show_hidden=1');
  assert.ok(listEl.textContent.includes('.gitignore'));

  // Quick .uploads shortcut jumps directly to .uploads
  env.document.getElementById('hc-files-uploads-btn').dispatch('click');
  await flushMicrotasks();
  assert.equal(fetchCalls[2].url, '/api/files/list?path=.uploads&show_hidden=1');
  assert.ok(listEl.textContent.includes('shot.png'));

  // Quick .downloads shortcut jumps directly to the remote-browser downloads
  env.document.getElementById('hc-files-downloads-btn').dispatch('click');
  await flushMicrotasks();
  assert.equal(fetchCalls[3].url, '/api/files/list?path=.downloads&show_hidden=1');

  // EN -> TH switch updates chrome and page copy live
  const filesLangSelect = env.document.querySelector('[data-hc-lang-select]');
  filesLangSelect.value = 'th';
  filesLangSelect.dispatch('change');
  assert.equal(env.document.documentElement.lang, 'th');
  assert.equal(env.document.querySelector('[data-i18n="files.title"]').textContent, 'ไฟล์ในเวิร์กสเปซ');
  assert.equal(env.document.querySelector('[data-i18n="nav.files"]').textContent, 'ไฟล์');
});

test('.env workflow: Create .env from .env.example, Masked KV mode with reveal toggle, Raw sync, and one-click Add .env to .gitignore', async () => {
  const fetchCalls = [];
  let hasEnv = false;
  let envContent = '';
  let gitIgnored = false;

  const fetchImpl = (url, opts = {}) => {
    fetchCalls.push({ url, opts });
    if (url.startsWith('/api/files/list')) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () =>
          Promise.resolve({
            ok: true,
            path: 'demo',
            parent: '',
            breadcrumbs: [
              { name: '/workspace', path: '' },
              { name: 'demo', path: 'demo' },
            ],
            hidden_count: 1,
            has_uploads_dir: true,
            has_env: hasEnv,
            has_env_example: true,
            env_path: 'demo/.env',
            env_example_path: 'demo/.env.example',
            entries: [
              ...(hasEnv
                ? [{ name: '.env', path: 'demo/.env', type: 'file', size: envContent.length, is_env: true, is_env_example: false }]
                : []),
              { name: '.env.example', path: 'demo/.env.example', type: 'file', size: 40, is_env: true, is_env_example: true },
            ],
          }),
      });
    }
    if (url === '/api/files/read?path=demo%2F.env.example') {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () =>
          Promise.resolve({
            ok: true,
            path: 'demo/.env.example',
            name: '.env.example',
            content: '# App secrets\nAPI_KEY=placeholder\nDB_URL=postgres://localhost/app\n',
            is_env: true,
            is_env_example: true,
            mode: '0644',
          }),
      });
    }
    if (url === '/api/files/write') {
      const body = JSON.parse(opts.body);
      hasEnv = true;
      envContent = body.content;
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () =>
          Promise.resolve({
            ok: true,
            path: body.path,
            name: '.env',
            created: true,
            mode: '0600',
            is_env: true,
            is_env_example: false,
            gitignore: {
              in_git_repo: true,
              ignored: gitIgnored,
              tracked: false,
              needs_gitignore: !gitIgnored,
            },
          }),
      });
    }
    if (url === '/api/files/read?path=demo%2F.env') {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () =>
          Promise.resolve({
            ok: true,
            path: 'demo/.env',
            name: '.env',
            content: envContent,
            mode: '0600',
            is_env: true,
            is_env_example: false,
            gitignore: {
              in_git_repo: true,
              ignored: gitIgnored,
              tracked: false,
              needs_gitignore: !gitIgnored,
            },
          }),
      });
    }
    if (url === '/api/files/env-gitignore') {
      gitIgnored = true;
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () =>
          Promise.resolve({
            ok: true,
            in_git_repo: true,
            ignored: true,
            tracked: false,
            needs_gitignore: false,
            added: true,
          }),
      });
    }
    return Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve({ ok: false }) });
  };

  const env = mountFilesPage({ search: '?path=demo', fetchImpl });
  await flushMicrotasks();

  // 1. Contextual quick bar offers "Create .env from .env.example"
  const envBarBtn = env.document.getElementById('hc-files-env-action');
  assert.equal(envBarBtn.getAttribute('data-hc-action'), 'create-env-from-example');
  assert.equal(envBarBtn.textContent, 'Create .env from .env.example');

  // Click it -> creates demo/.env with create_only + CSRF and opens in Masked KV mode
  envBarBtn.dispatch('click');
  await flushMicrotasks();

  const writeCall = fetchCalls.find((c) => c.url === '/api/files/write');
  assert.ok(writeCall, 'expected POST /api/files/write');
  assert.equal(writeCall.opts.headers['X-Requested-With'], 'holyclauder');
  assert.equal(JSON.parse(writeCall.opts.body).create_only, true);

  // 2. .gitignore warning banner is visible because demo/.env is not ignored yet
  const giBanner = env.document.getElementById('hc-env-gitignore-banner');
  assert.equal(giBanner.hidden, false);

  // Click one-click "Add .env to .gitignore" -> POST with CSRF -> banner hides
  const giFixBtn = env.document.getElementById('hc-env-gitignore-fix');
  giFixBtn.dispatch('click');
  await flushMicrotasks();
  const giCall = fetchCalls.find((c) => c.url === '/api/files/env-gitignore');
  assert.ok(giCall);
  assert.equal(giCall.opts.method, 'POST');
  assert.equal(giCall.opts.headers['X-Requested-With'], 'holyclauder');
  assert.equal(giBanner.hidden, true);

  // 3. Masked Key-Value mode hides values by default (type="password")
  const kvList = env.document.getElementById('hc-env-kv-list');
  const valInputs = kvList.querySelectorAll('.hc-env-val');
  assert.equal(valInputs.length, 2);
  assert.equal(valInputs[0].getAttribute('type'), 'password');
  assert.equal(valInputs[0].getAttribute('data-hc-masked'), '1');
  assert.equal(valInputs[1].getAttribute('type'), 'password');

  // Reveal single row
  const rowRevealBtns = kvList.querySelectorAll('[data-hc-action="toggle-row-reveal"]');
  rowRevealBtns[0].dispatch('click');
  const afterRowReveal = kvList.querySelectorAll('.hc-env-val');
  assert.equal(afterRowReveal[0].getAttribute('type'), 'text');
  assert.equal(afterRowReveal[1].getAttribute('type'), 'password');

  // Reveal all -> both become text
  env.document.getElementById('hc-env-reveal-all').dispatch('click');
  const afterAllReveal = kvList.querySelectorAll('.hc-env-val');
  assert.equal(afterAllReveal[0].getAttribute('type'), 'text');
  assert.equal(afterAllReveal[1].getAttribute('type'), 'text');

  // Edit first value in KV mode -> preserves comment & marks dirty -> saves cleanly
  afterAllReveal[0].value = 'sk-real-key-123';
  afterAllReveal[0].dispatch('input');
  assert.equal(env.document.getElementById('hc-editor-save').disabled, false);

  // Switch to Raw mode and confirm comment + updated value are synced
  env.document.getElementById('hc-env-tab-raw').dispatch('click');
  const rawTa = env.document.getElementById('hc-editor-textarea');
  assert.equal(rawTa.hidden, false);
  assert.ok(rawTa.value.includes('# App secrets'));
  assert.ok(rawTa.value.includes('API_KEY=sk-real-key-123'));

  // Save updated .env
  env.document.getElementById('hc-editor-save').dispatch('click');
  await flushMicrotasks();
  assert.ok(envContent.includes('API_KEY=sk-real-key-123'));
  assert.equal(env.document.getElementById('hc-editor-save').disabled, true);
});

test('delete requires explicit confirmation, unsaved changes are guarded, binary files show Download fallback, and upload sends CSRF', async () => {
  const fetchCalls = [];
  const fetchImpl = (url, opts = {}) => {
    fetchCalls.push({ url, opts });
    if (url.startsWith('/api/files/list')) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () =>
          Promise.resolve({
            ok: true,
            path: '',
            parent: null,
            breadcrumbs: [{ name: '/workspace', path: '' }],
            hidden_count: 0,
            has_uploads_dir: false,
            has_env: false,
            has_env_example: false,
            entries: [
              { name: 'notes.txt', path: 'notes.txt', type: 'file', size: 10, is_env: false, is_env_example: false },
              { name: 'image.png', path: 'image.png', type: 'file', size: 999, is_env: false, is_env_example: false },
            ],
          }),
      });
    }
    if (url === '/api/files/read?path=notes.txt') {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () =>
          Promise.resolve({
            ok: true,
            path: 'notes.txt',
            name: 'notes.txt',
            content: 'hello\n',
            mode: '0644',
            is_env: false,
            is_env_example: false,
          }),
      });
    }
    if (url === '/api/files/read?path=image.png') {
      return Promise.resolve({
        ok: false,
        status: 415,
        json: () =>
          Promise.resolve({
            ok: false,
            code: 'binary_file',
            error: 'Binary file',
          }),
      });
    }
    if (url === '/api/files/delete') {
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ ok: true }) });
    }
    if (url.startsWith('/api/files/upload')) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () => Promise.resolve({ ok: true, files: [{ name: 'doc.txt', path: 'doc.txt', size: 5 }] }),
      });
    }
    return Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve({ ok: false }) });
  };

  const env = mountFilesPage({ fetchImpl });
  await flushMicrotasks();

  // 1. Delete requires explicit modal confirmation
  const deleteButtons = env.document.getElementById('hc-files-list').querySelectorAll('[data-hc-action="delete"]');
  deleteButtons[0].dispatch('click');
  const modal = env.document.getElementById('hc-files-modal');
  assert.equal(modal.hidden, false, 'delete modal must open before deleting');
  assert.equal(fetchCalls.filter((c) => c.url === '/api/files/delete').length, 0);

  // Cancel -> still zero delete calls
  env.document.getElementById('hc-modal-cancel').dispatch('click');
  assert.equal(modal.hidden, true);
  assert.equal(fetchCalls.filter((c) => c.url === '/api/files/delete').length, 0);

  // Open again and explicitly Confirm -> calls POST /api/files/delete with CSRF
  deleteButtons[0].dispatch('click');
  env.document.getElementById('hc-modal-confirm').dispatch('click');
  await flushMicrotasks();
  const delCall = fetchCalls.find((c) => c.url === '/api/files/delete');
  assert.ok(delCall);
  assert.equal(delCall.opts.headers['X-Requested-With'], 'holyclauder');
  assert.equal(JSON.parse(delCall.opts.body).path, 'notes.txt');

  // 2. Open notes.txt, edit without saving, then try opening image.png -> unsaved guard modal appears
  const rows = env.document.getElementById('hc-files-list').querySelectorAll('.hc-file-main');
  rows[0].dispatch('click');
  await flushMicrotasks();

  const ta = env.document.getElementById('hc-editor-textarea');
  ta.value = 'hello edited\n';
  ta.dispatch('input');
  assert.equal(env.document.getElementById('hc-editor-dirty-chip').hidden, false);

  rows[1].dispatch('click');
  assert.equal(modal.hidden, false, 'unsaved changes modal must guard switching files');

  // Confirm discard -> loads image.png -> triggers Download fallback
  env.document.getElementById('hc-modal-confirm').dispatch('click');
  await flushMicrotasks();
  const fallback = env.document.getElementById('hc-editor-fallback');
  assert.equal(fallback.hidden, false);
  assert.equal(
    env.document.getElementById('hc-fallback-download').getAttribute('href'),
    '/api/files/download?path=image.png',
  );

  // 3. Upload file via input sends FormData with CSRF header
  const uploadInput = env.document.getElementById('hc-files-upload-input');
  uploadInput.files = [{ name: 'doc.txt', size: 5 }];
  uploadInput.dispatch('change');
  await flushMicrotasks();
  const upCall = fetchCalls.find((c) => c.url.startsWith('/api/files/upload'));
  assert.ok(upCall);
  assert.equal(upCall.opts.method, 'POST');
  assert.equal(upCall.opts.headers['X-Requested-With'], 'holyclauder');
  assert.equal(upCall.opts.body.entries.length, 1);
});

test('/files Smart ZIP toolbar & folder actions default to include_env=0, toggle to include_env=1, and switch EN/TH', async () => {
  const fetchImpl = (url) => {
    if (url.startsWith('/api/files/list')) {
      const inApp = url.includes('path=myapp');
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () =>
          Promise.resolve({
            ok: true,
            path: inApp ? 'myapp' : '',
            parent: inApp ? '' : null,
            breadcrumbs: inApp
              ? [
                  { name: '/workspace', path: '' },
                  { name: 'myapp', path: 'myapp' },
                ]
              : [{ name: '/workspace', path: '' }],
            hidden_count: 0,
            has_uploads_dir: false,
            has_env: inApp,
            has_env_example: false,
            entries: inApp
              ? [
                  { name: 'src', path: 'myapp/src', type: 'dir', size: 0, is_env: false, is_env_example: false },
                  { name: '.env', path: 'myapp/.env', type: 'file', size: 12, is_env: true, is_env_example: false },
                ]
              : [
                  { name: 'myapp', path: 'myapp', type: 'dir', size: 0, is_env: false, is_env_example: false },
                ],
          }),
      });
    }
    return Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve({ ok: false }) });
  };

  const env = mountFilesPage({ fetchImpl });
  await flushMicrotasks();

  const zipBtn = env.document.getElementById('hc-files-zip-btn');
  const includeEnvCheckbox = env.document.getElementById('hc-files-zip-include-env');
  assert.ok(zipBtn, 'expected toolbar Download ZIP button inside files-dir-actions slot');
  assert.ok(includeEnvCheckbox, 'expected Include .env checkbox');
  assert.equal(includeEnvCheckbox.checked, false, 'Include .env must be unchecked by default');
  assert.equal(zipBtn.getAttribute('href'), '/api/files/zip?path=&include_env=0');

  // Folder row in listing also exposes a ZIP download link defaulting to include_env=0
  const rowZipLink = env.document.getElementById('hc-files-list').querySelector('[data-hc-action="download-zip"]');
  assert.ok(rowZipLink);
  assert.equal(rowZipLink.getAttribute('href'), '/api/files/zip?path=myapp&include_env=0');

  // Navigate into myapp -> toolbar ZIP button updates to myapp
  env.document.getElementById('hc-files-list').querySelector('.hc-file-main').dispatch('click');
  await flushMicrotasks();
  assert.equal(zipBtn.getAttribute('href'), '/api/files/zip?path=myapp&include_env=0');
  const subZipLink = env.document.getElementById('hc-files-list').querySelector('[data-hc-action="download-zip"]');
  assert.equal(subZipLink.getAttribute('href'), '/api/files/zip?path=myapp%2Fsrc&include_env=0');

  // Opt in to include .env -> both toolbar and subfolder ZIP links switch to include_env=1
  includeEnvCheckbox.checked = true;
  includeEnvCheckbox.dispatch('change');
  assert.equal(zipBtn.getAttribute('href'), '/api/files/zip?path=myapp&include_env=1');
  assert.equal(subZipLink.getAttribute('href'), '/api/files/zip?path=myapp%2Fsrc&include_env=1');

  // Uncheck -> switches back to include_env=0
  includeEnvCheckbox.checked = false;
  includeEnvCheckbox.dispatch('change');
  assert.equal(zipBtn.getAttribute('href'), '/api/files/zip?path=myapp&include_env=0');
  assert.equal(subZipLink.getAttribute('href'), '/api/files/zip?path=myapp%2Fsrc&include_env=0');

  // Switch EN -> TH updates Download ZIP and Include .env labels live
  const zipLangSelect = env.document.querySelector('[data-hc-lang-select]');
  zipLangSelect.value = 'th';
  zipLangSelect.dispatch('change');
  assert.equal(env.document.querySelector('[data-i18n="files.downloadZip"]').textContent, 'ดาวน์โหลด ZIP');
  assert.equal(env.document.querySelector('[data-i18n="files.includeEnv"]').textContent, 'รวม .env และคีย์');
});
