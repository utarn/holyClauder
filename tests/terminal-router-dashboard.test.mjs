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

function getDashboardHtml(options = {}) {
  const kwargs = [];
  if (options.browserMode) {
    kwargs.push(`browser_mode=${JSON.stringify(options.browserMode)}`);
  } else if (options.browserEnabled === false) {
    kwargs.push('browser_mode="off"');
  }
  if (options.browserUrl) {
    kwargs.push(`browser_url=${JSON.stringify(options.browserUrl)}`);
  }
  const output = runPython(
    [
      'import json, sys',
      'sys.path.insert(0, "scripts")',
      'from holyclauder_router.dashboard import render_dashboard_html',
      `json.dump({"html": render_dashboard_html(${kwargs.join(', ')})}, sys.stdout)`,
    ].join('\n'),
  );
  return JSON.parse(output).html;
}

function getTerminalHtml(target) {
  const page =
    '<html><head><title>ttyd</title></head><body><div id="terminal-container"></div><script>void 0;</script></body></html>';
  const output = runPython(
    [
      'import base64, json, sys',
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

// Minimal DOM tree parser & querySelector shim sufficient to run our real
// router-generated vanilla JS in Node without external browser dependencies.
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
    this.hidden = 'hidden' in attrs;
    this.disabled = 'disabled' in attrs;
    this.checked = 'checked' in attrs;
    this.value = attrs.value || '';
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
  dispatch(type, event = {}) {
    let stopped = false;
    const fullEvent = {
      type,
      target: this,
      preventDefault() {},
      stopPropagation() {
        stopped = true;
      },
      ...event,
    };
    let node = this;
    while (node) {
      for (const fn of node.listeners.get(type) || []) {
        fn(fullEvent);
      }
      if (stopped) break;
      node = node.parentNode;
    }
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

function createStorage(initial = {}) {
  const store = new Map(Object.entries(initial));
  return {
    _map: store,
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

function setLang(page, lang) {
  const select = page.document.querySelector('[data-hc-lang-select]');
  assert.ok(select, 'language select should be present');
  select.value = lang;
  select.dispatch('change');
}

function setTheme(page, pref) {
  const select = page.document.querySelector('[data-hc-theme-select]');
  assert.ok(select, 'theme select should be present');
  select.value = pref;
  select.dispatch('change');
}

function mountPage(
  html,
  { pathname = '/', storage = createStorage(), finePointer = true, prefersLight = false, fetchImpl = null } = {},
) {
  const document = parseMiniDom(html);
  const windowListeners = new Map();
  let fitCount = 0;
  let resizeCount = 0;
  const termInputs = [];
  const copiedTexts = [];

  const termMock = {
    input(text) {
      termInputs.push(text);
    },
  };
  termMock['fit'] = () => {
    fitCount += 1;
  };

  const windowObj = {
    document,
    localStorage: storage,
    location: { pathname },
    term: termMock,
    navigator: {
      clipboard: {
        writeText(text) {
          copiedTexts.push(text);
          return Promise.resolve();
        },
      },
    },
    matchMedia(query) {
      if (query.includes('prefers-color-scheme: light')) {
        return { matches: prefersLight };
      }
      return {
        matches: query.includes('pointer: fine') ? finePointer : false,
      };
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
    addEventListener(type, fn) {
      if (!windowListeners.has(type)) windowListeners.set(type, []);
      windowListeners.get(type).push(fn);
    },
    dispatchEvent(ev) {
      if (ev && ev.type === 'resize') resizeCount += 1;
      for (const fn of windowListeners.get(ev.type) || []) {
        fn(ev);
      }
    },
    requestAnimationFrame(fn) {
      fn();
    },
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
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
    window: windowObj,
    document,
    storage,
    copiedTexts,
    get fitCount() {
      return fitCount;
    },
    get resizeCount() {
      return resizeCount;
    },
    termInputs,
  };
}

test('every script block on /, /claude/, and /shell/ parses as valid JavaScript', () => {
  for (const [label, html] of [
    ['/', getDashboardHtml()],
    ['/claude/', getTerminalHtml('/claude/')],
    ['/shell/', getTerminalHtml('/shell/')],
  ]) {
    const scripts = extractScripts(html);
    assert.ok(scripts.length >= 2, `${label} should contain injected scripts`);
    for (const body of scripts) {
      assert.doesNotThrow(() => new Function(body), `${label} script has a syntax error`);
    }
  }
});

test('Dashboard language select switches EN/TH/ZH chrome & copy and persists across reloads', () => {
  const dashboardHtml = getDashboardHtml();
  const storage = createStorage();

  const first = mountPage(dashboardHtml, { pathname: '/', storage });
  assert.equal(first.document.documentElement.lang, 'en');
  assert.equal(first.document.querySelector('[data-i18n="hero.title"]').textContent, 'Ready to vibe code?');
  assert.equal(first.document.querySelector('[data-i18n="nav.home"]').textContent, 'Home');
  assert.equal(first.document.querySelector('[data-i18n="nav.database"]').textContent, 'Database');
  const langSelect = first.document.querySelector('[data-hc-lang-select]');
  assert.equal(langSelect.value, 'en');
  assert.equal(langSelect.querySelectorAll('option').length, 3);

  // Switch EN -> TH
  setLang(first, 'th');
  assert.equal(first.document.documentElement.lang, 'th');
  assert.equal(storage.getItem('holyclauder.lang'), 'th');
  assert.equal(storage.getItem('holyclauder.keyboard.lang'), null);
  assert.equal(
    first.document.querySelector('[data-i18n="hero.title"]').textContent,
    'พร้อมเริ่ม Vibe Code แล้วหรือยัง?',
  );
  assert.equal(first.document.querySelector('[data-i18n="nav.home"]').textContent, 'หน้าหลัก');
  assert.equal(first.document.querySelector('[data-i18n="nav.agent"]').textContent, 'เอเจนต์');
  assert.equal(first.document.querySelector('[data-i18n="nav.database"]').textContent, 'ฐานข้อมูล');
  assert.equal(
    first.document.querySelector('[data-i18n="apps.title"]').textContent,
    'แอปที่กำลังรันอยู่',
  );
  assert.equal(
    first.document.querySelector('[data-i18n="projects.title"]').textContent,
    'โปรเจกต์ & ย้อนเวลา (Time Machine)',
  );

  // Reload Dashboard with persisted storage -> remains Thai
  const reloaded = mountPage(dashboardHtml, { pathname: '/', storage });
  assert.equal(reloaded.document.documentElement.lang, 'th');
  assert.equal(reloaded.document.querySelector('[data-i18n="nav.home"]').textContent, 'หน้าหลัก');
  assert.equal(reloaded.document.querySelector('[data-hc-lang-select]').value, 'th');

  // Switch TH -> ZH and verify Chinese copy
  setLang(reloaded, 'zh');
  assert.equal(reloaded.document.documentElement.lang, 'zh');
  assert.equal(storage.getItem('holyclauder.lang'), 'zh');
  assert.equal(
    reloaded.document.querySelector('[data-i18n="hero.title"]').textContent,
    '准备好开始 Vibe Coding 了吗？',
  );
  assert.equal(reloaded.document.querySelector('[data-i18n="nav.home"]').textContent, '主页');
  assert.equal(reloaded.document.querySelector('[data-i18n="nav.agent"]').textContent, '智能体');
  assert.equal(reloaded.document.querySelector('[data-i18n="nav.database"]').textContent, '数据库');
  assert.equal(
    reloaded.document.querySelector('[data-i18n="apps.title"]').textContent,
    '运行中的应用',
  );

  // Reload with persisted Chinese, then switch ZH -> EN
  const zhReload = mountPage(dashboardHtml, { pathname: '/', storage });
  assert.equal(zhReload.document.documentElement.lang, 'zh');
  assert.equal(zhReload.document.querySelector('[data-i18n="nav.home"]').textContent, '主页');
  assert.equal(zhReload.document.querySelector('[data-hc-lang-select]').value, 'zh');
  setLang(zhReload, 'en');
  assert.equal(zhReload.document.documentElement.lang, 'en');
  assert.equal(storage.getItem('holyclauder.lang'), 'en');
  assert.equal(zhReload.document.querySelector('[data-i18n="nav.home"]').textContent, 'Home');
});

test('language select stays coordinated across Dashboard, /claude/, and /shell/ while keyboard layout stays independent', () => {
  const dashboardHtml = getDashboardHtml();
  const claudeHtml = getTerminalHtml('/claude/');
  const shellHtml = getTerminalHtml('/shell/');
  const storage = createStorage();

  // Start on Dashboard and switch to Thai
  const dash = mountPage(dashboardHtml, { pathname: '/', storage });
  setLang(dash, 'th');
  assert.equal(storage.getItem('holyclauder.lang'), 'th');

  // Open /claude/ on desktop (fine pointer): Thai UI, Thai keyboard layout defaulted from UI, keyboard hidden
  const claude = mountPage(claudeHtml, { pathname: '/claude', storage, finePointer: true });
  assert.equal(claude.document.documentElement.classList.contains('hc-th-active'), true);
  assert.equal(claude.document.documentElement.classList.contains('hc-kb-hidden'), true);
  assert.equal(claude.document.querySelector('[data-i18n="nav.agent"]').textContent, 'เอเจนต์');
  assert.equal(claude.document.querySelector('.hc-kb-lang').textContent, 'EN');
  assert.ok(claude.fitCount > 0, 'terminal should refit on init');

  // Show keyboard independently without changing language
  claude.document.querySelector('.hc-kb-toggle').dispatch('click');
  assert.equal(claude.document.documentElement.classList.contains('hc-kb-hidden'), false);
  assert.equal(claude.document.documentElement.classList.contains('hc-th-active'), true);
  assert.equal(storage.getItem('holyclauder.keyboard'), 'shown');

  // Keyboard layout toggle only changes the layout, not the UI language
  claude.document.querySelector('.hc-kb-lang').dispatch('pointerdown');
  assert.equal(claude.document.documentElement.classList.contains('hc-th-active'), false);
  assert.equal(claude.document.documentElement.classList.contains('hc-kb-hidden'), false);
  assert.equal(claude.document.querySelector('[data-i18n="nav.agent"]').textContent, 'เอเจนต์');
  assert.equal(claude.document.querySelector('.hc-kb-lang').textContent, 'ไทย');
  assert.equal(storage.getItem('holyclauder.lang'), 'th');
  assert.equal(storage.getItem('holyclauder.keyboard.lang'), 'en');

  // UI language select switches to EN without resetting the keyboard layout
  setLang(claude, 'en');
  assert.equal(claude.document.documentElement.classList.contains('hc-th-active'), false);
  assert.equal(claude.document.querySelector('[data-i18n="nav.agent"]').textContent, 'Agent');
  assert.equal(storage.getItem('holyclauder.lang'), 'en');

  // Navigating to /shell/ reflects EN language AND persisted shown keyboard
  const shell = mountPage(shellHtml, { pathname: '/shell', storage, finePointer: true });
  assert.equal(shell.document.documentElement.classList.contains('hc-th-active'), false);
  assert.equal(shell.document.documentElement.classList.contains('hc-kb-hidden'), false);
  assert.equal(shell.document.querySelector('[data-i18n="nav.shell"]').textContent, 'Shell');
});

test('legacy holyclauder.keyboard.lang preference upgrades seamlessly to shared chrome', () => {
  const storage = createStorage({ 'holyclauder.keyboard.lang': 'th' });
  const dash = mountPage(getDashboardHtml(), { pathname: '/', storage });
  assert.equal(dash.document.documentElement.lang, 'th');
  assert.equal(dash.document.querySelector('[data-i18n="nav.home"]').textContent, 'หน้าหลัก');

  // Chinese is a first-class interface language even though the keyboard stays Thai/English.
  setLang(dash, 'zh');
  assert.equal(dash.document.documentElement.lang, 'zh');
  assert.equal(dash.document.querySelector('[data-i18n="nav.home"]').textContent, '主页');
});

test('Dashboard theme select applies system/light/dark, persists, and bootstraps before paint', () => {
  const html = getDashboardHtml();
  assert.ok(html.indexOf('holyclauder.theme') >= 0);
  assert.ok(html.indexOf('holyclauder.theme') < html.indexOf('<style'));
  assert.match(html, /html\[data-hc-theme='light'\]/);

  const storage = createStorage();
  const page = mountPage(html, { pathname: '/', storage });
  assert.equal(page.document.documentElement.getAttribute('data-hc-theme'), 'dark');
  assert.equal(page.document.documentElement.getAttribute('data-hc-theme-pref'), 'system');
  assert.equal(page.document.querySelector('[data-hc-theme-select]').value, 'system');

  // Language and theme selects live in the compact settings popover.
  const settingsButton = page.document.querySelector('[data-hc-settings-toggle]');
  const settingsPanel = page.document.querySelector('[data-hc-settings-panel]');
  assert.equal(settingsPanel.hidden, true);
  settingsButton.dispatch('click');
  assert.equal(settingsPanel.hidden, false);
  assert.equal(settingsButton.getAttribute('aria-expanded'), 'true');
  settingsButton.dispatch('click');
  assert.equal(settingsPanel.hidden, true);
  assert.equal(settingsButton.getAttribute('aria-expanded'), 'false');

  setTheme(page, 'light');
  assert.equal(page.document.documentElement.getAttribute('data-hc-theme'), 'light');
  assert.equal(page.document.documentElement.getAttribute('data-hc-theme-pref'), 'light');
  assert.equal(storage.getItem('holyclauder.theme'), 'light');

  const reloaded = mountPage(html, { pathname: '/', storage });
  assert.equal(reloaded.document.documentElement.getAttribute('data-hc-theme'), 'light');
  assert.equal(reloaded.document.querySelector('[data-hc-theme-select]').value, 'light');

  setTheme(reloaded, 'dark');
  assert.equal(reloaded.document.documentElement.getAttribute('data-hc-theme'), 'dark');
  assert.equal(storage.getItem('holyclauder.theme'), 'dark');

  // system preference resolves to light when the OS prefers light
  const systemLight = mountPage(html, {
    pathname: '/',
    storage: createStorage(),
    prefersLight: true,
  });
  assert.equal(systemLight.document.documentElement.getAttribute('data-hc-theme'), 'light');
  assert.equal(systemLight.document.documentElement.getAttribute('data-hc-theme-pref'), 'system');

  // terminal pages share the same bootstrap and xterm theming hook
  const terminal = getTerminalHtml('/claude/');
  assert.match(terminal, /data-hc-theme/);
  assert.match(terminal, /prefers-color-scheme: light/);
  assert.match(terminal, /LIGHT_TERM_THEME/);
  assert.match(terminal, /var\(--term-bg\)/);
});

test('Dashboard First-Run Status Checklist collapses, updates localized button text, and persists across reloads', () => {
  const dashboardHtml = getDashboardHtml();
  const storage = createStorage();

  const page = mountPage(dashboardHtml, { pathname: '/', storage });
  const body = page.document.getElementById('hc-checklist-body');
  const toggle = page.document.getElementById('hc-checklist-toggle');

  assert.equal(body.hidden, false);
  assert.equal(toggle.getAttribute('aria-expanded'), 'true');
  assert.equal(toggle.textContent, 'Hide');

  toggle.dispatch('click');
  assert.equal(body.hidden, true);
  assert.equal(toggle.getAttribute('aria-expanded'), 'false');
  assert.equal(toggle.textContent, 'Show');
  assert.equal(storage.getItem('holyclauder.checklist.collapsed'), '1');

  // Switching to Thai while collapsed updates toggle label to แสดง
  setLang(page, 'th');
  assert.equal(toggle.textContent, 'แสดง');

  // Reloading keeps collapsed state and Thai label
  const reloaded = mountPage(dashboardHtml, { pathname: '/', storage });
  assert.equal(reloaded.document.getElementById('hc-checklist-body').hidden, true);
  assert.equal(reloaded.document.getElementById('hc-checklist-toggle').textContent, 'แสดง');
});

async function flushMicrotasks() {
  for (let i = 0; i < 6; i += 1) {
    await Promise.resolve();
  }
}

test('Dashboard checklist stays expanded when required checks fail, renders EN/TH guidance & copyable commands, and switches to green pill on Recheck', async () => {
  const dashboardHtml = getDashboardHtml();
  const storage = createStorage();
  const fetchUrls = [];

  const needsSetupPayload = {
    checked_at: '2026-12-07T06:00:00Z',
    required_ready: false,
    checks: {
      claude: { status: 'corrupted', mode: 'none', detail_code: 'unreadable' },
      postgres: {
        status: 'ok',
        host: 'postgres',
        port: 5432,
        database: 'holyclauder',
        detail_code: 'pg_accepting',
      },
      gh: {
        status: 'warning',
        source: 'hosts.yml',
        hosts: ['github.com'],
        user: 'octocat',
        detail_code: 'keyring_token_unavailable',
      },
      git: {
        status: 'placeholder',
        name: '<img src=x> HolyClauder User',
        email: 'mdmt@scigrad.com',
        persisted: true,
        detail_code: 'git_identity_placeholder',
      },
      docker: {
        status: 'unmounted',
        api_version: null,
        detail_code: 'socket_not_mounted',
      },
    },
  };

  const allReadyPayload = {
    checked_at: '2026-12-07T06:05:00Z',
    required_ready: true,
    checks: {
      claude: { status: 'ok', mode: 'oauth', detail_code: 'configured' },
      postgres: {
        status: 'ok',
        host: 'postgres',
        port: 5432,
        database: 'holyclauder',
        detail_code: 'pg_accepting',
      },
      gh: {
        status: 'ok',
        source: 'hosts.yml',
        hosts: ['github.com'],
        user: 'octocat',
        detail_code: 'hosts_yml_configured',
      },
      git: {
        status: 'ok',
        name: 'Ada Lovelace',
        email: 'ada@example.com',
        persisted: true,
        detail_code: 'git_identity_ok',
      },
      docker: {
        status: 'ok',
        api_version: '1.56',
        os_type: 'linux',
        detail_code: 'docker_ok',
      },
    },
  };

  let currentPayload = needsSetupPayload;
  const fetchImpl = (url) => {
    fetchUrls.push(url);
    if (url.startsWith('/api/projects') || url.startsWith('/api/files/list')) {
      return Promise.resolve({
        ok: true,
        json: () => Promise.resolve({ ok: true, projects: [], entries: [] }),
      });
    }
    return Promise.resolve({
      ok: true,
      json: () => Promise.resolve(currentPayload),
    });
  };

  const page = mountPage(dashboardHtml, { pathname: '/', storage, fetchImpl });
  await flushMicrotasks();

  const section = page.document.getElementById('hc-checklist-slot');
  const head = page.document.getElementById('hc-checklist-head');
  const body = page.document.getElementById('hc-checklist-body');
  const summary = page.document.getElementById('hc-checklist-summary');
  const recheck = page.document.getElementById('hc-checklist-recheck');

  // Initial load calls /api/status (without refresh=1) and stays expanded
  assert.deepEqual(
    fetchUrls.filter((u) => u.startsWith('/api/status')),
    ['/api/status'],
  );
  assert.equal(body.hidden, false);
  assert.equal(section.classList.contains('is-ready'), false);
  assert.equal(summary.textContent, 'Setup needed');

  // All 5 rows render in order with expected guidance, actions, and XSS-safe metadata
  const rows = body.querySelectorAll('[data-hc-check]');
  assert.deepEqual(
    rows.map((r) => r.getAttribute('data-hc-check')),
    ['claude', 'postgres', 'gh', 'git', 'docker'],
  );
  const claudeRow = body.querySelector('[data-hc-check="claude"]');
  assert.ok(claudeRow.textContent.includes('Claude credential settings are unreadable'));
  assert.ok(claudeRow.querySelector('[href="/claude"]'));
  assert.ok(claudeRow.querySelector('[href="/shell"]'));
  assert.equal(claudeRow.querySelector('[data-hc-copy-cmd]'), null);

  // Git metadata is rendered as plain text (no injected <img> element)
  const gitRow = body.querySelector('[data-hc-check="git"]');
  assert.equal(gitRow.querySelector('img'), null);
  assert.ok(gitRow.textContent.includes('<img src=x> HolyClauder User'));

  // Docker unmounted renders cleanly without breaking other checks
  const dockerRow = body.querySelector('[data-hc-check="docker"]');
  assert.equal(dockerRow.getAttribute('data-hc-status'), 'unmounted');
  assert.ok(dockerRow.textContent.includes('not mounted'));

  // Switch EN -> TH updates all dynamic checklist text immediately
  setLang(page, 'th');
  assert.equal(summary.textContent, 'ต้องตั้งค่าก่อนเริ่ม');
  assert.equal(recheck.textContent, 'ตรวจสอบอีกครั้ง');
  assert.ok(body.querySelector('[data-hc-check="claude"]').textContent.includes('อ่านไฟล์ตั้งค่าข้อมูลรับรอง Claude ไม่ได้'));

  // Now simulate both required services becoming healthy and click Recheck
  currentPayload = allReadyPayload;
  recheck.dispatch('click');
  await flushMicrotasks();

  assert.deepEqual(
    fetchUrls.filter((u) => u.startsWith('/api/status')),
    ['/api/status', '/api/status?refresh=1'],
  );
  assert.equal(section.classList.contains('is-ready'), true);
  assert.equal(section.classList.contains('is-collapsed'), true);
  assert.equal(body.hidden, true);
  assert.equal(summary.textContent, 'บริการหลักพร้อมใช้งานแล้ว');

  // Click-to-expand on the green summary pill header expands the checklist
  head.dispatch('click');
  assert.equal(body.hidden, false);
  assert.equal(section.classList.contains('is-collapsed'), false);

  // Clicking Recheck while expanded stays expanded and calls ?refresh=1 again
  recheck.dispatch('click');
  await flushMicrotasks();
  assert.deepEqual(
    fetchUrls.filter((u) => u.startsWith('/api/status')),
    [
      '/api/status',
      '/api/status?refresh=1',
      '/api/status?refresh=1',
    ],
  );
  assert.equal(body.hidden, false);
});

test('Dashboard renders Workspace Project cards with bilingual EN/TH Smart ZIP actions, per-card Include .env toggles, XSS safety, and Issue #48 slots', async () => {
  const dashboardHtml = getDashboardHtml();
  const storage = createStorage();
  const fetchUrls = [];
  let failList = false;

  const fetchImpl = (url) => {
    fetchUrls.push(url);
    if (url.startsWith('/api/status')) {
      return Promise.resolve({
        ok: true,
        json: () => Promise.resolve({ required_ready: true, checks: {} }),
      });
    }
    if (url.startsWith('/api/projects')) {
      if (failList) {
        return Promise.resolve({ ok: false, status: 500, json: () => Promise.resolve({ ok: false }) });
      }
      return Promise.resolve({
        ok: true,
        json: () =>
          Promise.resolve({
            ok: true,
            projects: [
              { name: '.uploads', path: '.uploads', has_git: false, dirty: false, changed_count: 0, checkpoint_count: 0, latest_checkpoint: null, can_undo: false, can_redo: false, has_env: false, has_env_example: false },
              { name: '.hidden_proj', path: '.hidden_proj', has_git: false, dirty: false, changed_count: 0, checkpoint_count: 0, latest_checkpoint: null, can_undo: false, can_redo: false, has_env: false, has_env_example: false },
              { name: 'alpha-app', path: 'alpha-app', has_git: true, dirty: false, changed_count: 0, checkpoint_count: 2, latest_checkpoint: { sha: 'aaaa1111', short_sha: 'aaaa111', timestamp: '2026-12-07T07:00:00Z', message: 'Working home page' }, can_undo: true, can_redo: false, has_env: true, has_env_example: true },
              { name: '<img src=x>beta', path: '<img src=x>beta', has_git: false, dirty: false, changed_count: 0, checkpoint_count: 0, latest_checkpoint: null, can_undo: false, can_redo: false, has_env: false, has_env_example: true },
            ],
          }),
      });
    }
    return Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve({ ok: false }) });
  };

  const page = mountPage(dashboardHtml, { pathname: '/', storage, fetchImpl });
  await flushMicrotasks();

  assert.ok(fetchUrls.includes('/api/projects'));
  const projectsList = page.document.getElementById('hc-projects-list');
  const cards = projectsList.querySelectorAll('.hc-project-card');
  assert.equal(cards.length, 2, 'only top-level non-hidden directories should render as projects');
  assert.equal(cards[0].getAttribute('data-hc-project'), 'alpha-app');
  assert.equal(cards[1].getAttribute('data-hc-project'), '<img src=x>beta');

  // XSS-safe: no injected <img> elements
  assert.equal(projectsList.querySelector('img'), null);
  assert.ok(cards[1].textContent.includes('<img src=x>beta'));

  // Extensibility slots for Issue #48 Time Machine controls exist on each project card
  assert.ok(cards[0].querySelector('[data-hc-slot="project-checkpoint-status"]'));
  assert.ok(cards[0].querySelector('[data-hc-slot="project-checkpoint-actions"]'));

  // Links to /files?path=<project> and /api/files/zip?path=<project>&include_env=0
  const alphaFiles = cards[0].querySelector('[data-hc-action="open-project-files"]');
  const alphaZip = cards[0].querySelector('[data-hc-action="download-zip"]');
  const alphaCheck = cards[0].querySelector('[data-hc-action="toggle-zip-include-env"]');
  const betaZip = cards[1].querySelector('[data-hc-action="download-zip"]');
  const betaCheck = cards[1].querySelector('[data-hc-action="toggle-zip-include-env"]');

  assert.equal(alphaFiles.getAttribute('href'), '/files?path=alpha-app');
  assert.equal(alphaZip.getAttribute('href'), '/api/files/zip?path=alpha-app&include_env=0');
  assert.equal(alphaCheck.checked, false);
  assert.equal(
    betaZip.getAttribute('href'),
    '/api/files/zip?path=%3Cimg%20src%3Dx%3Ebeta&include_env=0',
  );
  assert.equal(betaCheck.checked, false);

  // Toggling Include .env on alpha-app affects ONLY alpha-app
  alphaCheck.checked = true;
  alphaCheck.dispatch('change');
  assert.equal(alphaZip.getAttribute('href'), '/api/files/zip?path=alpha-app&include_env=1');
  assert.equal(
    betaZip.getAttribute('href'),
    '/api/files/zip?path=%3Cimg%20src%3Dx%3Ebeta&include_env=0',
  );

  // Switching EN -> TH translates card actions while preserving alpha-app's checked state
  setLang(page, 'th');
  const thCards = projectsList.querySelectorAll('.hc-project-card');
  assert.equal(
    thCards[0].querySelector('[data-i18n="projects.downloadZip"]').textContent,
    'ดาวน์โหลด ZIP',
  );
  assert.equal(
    thCards[0].querySelector('[data-i18n="projects.includeEnv"]').textContent,
    'รวม .env และคีย์',
  );
  assert.equal(
    thCards[0].querySelector('[data-i18n="projects.openFiles"]').textContent,
    'ไฟล์',
  );
  assert.equal(
    thCards[0].querySelector('[data-hc-action="toggle-zip-include-env"]').checked,
    true,
  );
  assert.equal(
    thCards[0].querySelector('[data-hc-action="download-zip"]').getAttribute('href'),
    '/api/files/zip?path=alpha-app&include_env=1',
  );
  assert.equal(
    thCards[1].querySelector('[data-hc-action="toggle-zip-include-env"]').checked,
    false,
  );

  // Error + Retry flow
  failList = true;
  page.document.getElementById('hc-projects-refresh').dispatch('click');
  await flushMicrotasks();
  const retryBtn = projectsList.querySelector('[data-hc-action="retry-projects"]');
  assert.ok(retryBtn, 'expected retry button on project load error');

  failList = false;
  retryBtn.dispatch('click');
  await flushMicrotasks();
  assert.equal(projectsList.querySelectorAll('.hc-project-card').length, 2);
});

test('Dashboard Time Machine wires Save Checkpoint, Undo, conditional Redo, expandable Timeline restore, .env links, and EN/TH live switching', async () => {
  const dashboardHtml = getDashboardHtml();
  const storage = createStorage();
  const calls = [];

  let projectsState = [
    {
      name: 'shop-app',
      path: 'shop-app',
      has_git: true,
      dirty: true,
      changed_count: 3,
      checkpoint_count: 2,
      latest_checkpoint: {
        sha: '2222222222222222',
        short_sha: '2222222',
        timestamp: '2026-12-07T07:15:00Z',
        message: 'Added checkout flow',
      },
      can_undo: true,
      can_redo: false,
      has_env: true,
      has_env_example: true,
    },
    {
      name: 'fresh-app',
      path: 'fresh-app',
      has_git: false,
      dirty: false,
      changed_count: 0,
      checkpoint_count: 0,
      latest_checkpoint: null,
      can_undo: false,
      can_redo: false,
      has_env: false,
      has_env_example: true,
    },
    {
      name: 'plain-app',
      path: 'plain-app',
      has_git: false,
      dirty: false,
      changed_count: 0,
      checkpoint_count: 0,
      latest_checkpoint: null,
      can_undo: false,
      can_redo: false,
      has_env: false,
      has_env_example: false,
    },
  ];

  let timelineItems = [
    {
      sha: '2222222222222222',
      short_sha: '2222222',
      timestamp: '2026-12-07T07:15:00Z',
      message: 'Added checkout flow',
    },
    {
      sha: '1111111111111111',
      short_sha: '1111111',
      timestamp: '2026-12-07T07:00:00Z',
      message: '<script>alert(1)</script> Initial setup',
    },
  ];

  const fetchImpl = (url, opts = {}) => {
    calls.push({ url, opts });
    if (url.startsWith('/api/status')) {
      return Promise.resolve({
        ok: true,
        json: () => Promise.resolve({ required_ready: true, checks: {} }),
      });
    }
    if (url === '/api/projects') {
      return Promise.resolve({
        ok: true,
        json: () => Promise.resolve({ ok: true, projects: projectsState }),
      });
    }
    if (url.startsWith('/api/checkpoints?')) {
      return Promise.resolve({
        ok: true,
        json: () =>
          Promise.resolve({
            ok: true,
            project: 'shop-app',
            checkpoints: timelineItems,
            total: timelineItems.length,
          }),
      });
    }
    if (url === '/api/checkpoints/save') {
      const parsed = JSON.parse(opts.body);
      projectsState = projectsState.map((p) =>
        p.name === parsed.project
          ? {
              ...p,
              has_git: true,
              dirty: false,
              changed_count: 0,
              checkpoint_count: p.checkpoint_count + 1,
              can_undo: p.checkpoint_count + 1 >= 2,
              latest_checkpoint: {
                sha: '3333333333333333',
                short_sha: '3333333',
                timestamp: '2026-12-07T07:20:00Z',
                message: parsed.message || 'Checkpoint saved',
              },
            }
          : p,
      );
      if (parsed.project === 'shop-app') {
        timelineItems = [
          {
            sha: '3333333333333333',
            short_sha: '3333333',
            timestamp: '2026-12-07T07:20:00Z',
            message: parsed.message || 'Checkpoint saved',
          },
          ...timelineItems,
        ];
      }
      return Promise.resolve({
        ok: true,
        json: () =>
          Promise.resolve({
            ok: true,
            action: 'save',
            created: true,
            ignored_secrets: ['.env'],
            project_status: projectsState.find((p) => p.name === parsed.project),
          }),
      });
    }
    if (url === '/api/checkpoints/undo') {
      const parsed = JSON.parse(opts.body);
      projectsState = projectsState.map((p) =>
        p.name === parsed.project
          ? {
              ...p,
              dirty: false,
              changed_count: 0,
              can_undo: true,
              can_redo: true,
            }
          : p,
      );
      return Promise.resolve({
        ok: true,
        json: () =>
          Promise.resolve({
            ok: true,
            action: 'undo',
            changed: true,
            project_status: projectsState.find((p) => p.name === parsed.project),
          }),
      });
    }
    if (url === '/api/checkpoints/redo') {
      const parsed = JSON.parse(opts.body);
      projectsState = projectsState.map((p) =>
        p.name === parsed.project
          ? {
              ...p,
              dirty: false,
              changed_count: 0,
              can_redo: false,
            }
          : p,
      );
      return Promise.resolve({
        ok: true,
        json: () =>
          Promise.resolve({
            ok: true,
            action: 'redo',
            created: true,
            project_status: projectsState.find((p) => p.name === parsed.project),
          }),
      });
    }
    return Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve({ ok: false }) });
  };

  const page = mountPage(dashboardHtml, { pathname: '/', storage, fetchImpl });
  await flushMicrotasks();

  const list = page.document.getElementById('hc-projects-list');
  const shopCard = list.querySelector('[data-hc-project="shop-app"]');
  const freshCard = list.querySelector('[data-hc-project="fresh-app"]');
  const plainCard = list.querySelector('[data-hc-project="plain-app"]');

  // 1. Jargon-free status badges
  assert.ok(shopCard.querySelector('[data-hc-status-badge="count"]').textContent.includes('2 checkpoints'));
  assert.equal(shopCard.querySelector('[data-hc-status-badge="dirty"]').textContent, 'Unsaved changes (3)');
  assert.equal(freshCard.querySelector('[data-hc-status-badge="untracked"]').textContent, 'Not tracked yet');

  // 2. Quick .env links reflect has_env vs has_env_example vs neither
  assert.equal(
    shopCard.querySelector('[data-hc-action="open-project-env"]').getAttribute('href'),
    '/files?path=shop-app&file=shop-app%2F.env',
  );
  assert.equal(
    freshCard.querySelector('[data-hc-action="open-project-env"]').getAttribute('href'),
    '/files?path=fresh-app',
  );
  assert.equal(plainCard.querySelector('[data-hc-action="open-project-env"]'), null);

  // 3. Conditional Redo hidden initially; Undo disabled on untracked project
  assert.equal(shopCard.querySelector('[data-hc-action="redo-checkpoint"]'), null);
  assert.equal(shopCard.querySelector('[data-hc-action="undo-checkpoint"]').disabled, false);
  assert.equal(freshCard.querySelector('[data-hc-action="undo-checkpoint"]').disabled, true);

  // 4. Save Checkpoint with optional note sends CSRF header + JSON body
  const noteInput = shopCard.querySelector('[data-hc-checkpoint-note="shop-app"]');
  noteInput.value = 'Before payment refactor';
  noteInput.dispatch('input');
  shopCard.querySelector('[data-hc-action="save-checkpoint"]').dispatch('click');
  await flushMicrotasks();

  const saveCall = calls.find((c) => c.url === '/api/checkpoints/save');
  assert.ok(saveCall, 'expected POST /api/checkpoints/save');
  assert.equal(saveCall.opts.method, 'POST');
  assert.equal(saveCall.opts.credentials, 'same-origin');
  assert.equal(saveCall.opts.headers['X-Requested-With'], 'holyclauder');
  assert.equal(saveCall.opts.headers['Content-Type'], 'application/json');
  assert.deepEqual(JSON.parse(saveCall.opts.body), {
    project: 'shop-app',
    message: 'Before payment refactor',
  });

  // After save: All saved badge, 3 checkpoints, feedback shows secret protection note
  const shopAfterSave = list.querySelector('[data-hc-project="shop-app"]');
  assert.equal(shopAfterSave.querySelector('[data-hc-status-badge="clean"]').textContent, 'All saved');
  assert.equal(shopAfterSave.querySelector('[data-hc-status-badge="count"]').textContent, '3 checkpoints');
  assert.ok(
    shopAfterSave.querySelector('[data-hc-slot="project-feedback"]').textContent.includes('Secret files'),
  );

  // 5. Expand timeline -> fetches GET /api/checkpoints?project=shop-app, XSS-safe, Restore this point works
  shopAfterSave.querySelector('[data-hc-action="toggle-timeline"]').dispatch('click');
  await flushMicrotasks();

  const tlCall = calls.find((c) => c.url.startsWith('/api/checkpoints?project=shop-app'));
  assert.ok(tlCall, 'expected GET /api/checkpoints?project=shop-app');
  const shopWithTl = list.querySelector('[data-hc-project="shop-app"]');
  const timelineEl = shopWithTl.querySelector('[data-hc-slot="project-timeline"]');
  assert.ok(timelineEl, 'timeline panel should be visible');
  assert.equal(timelineEl.querySelector('script'), null, 'timeline messages must be XSS-safe');
  assert.ok(timelineEl.textContent.includes('<script>alert(1)</script> Initial setup'));
  assert.ok(timelineEl.querySelector('[data-hc-current-checkpoint="1"]'), 'top clean checkpoint shows Current');

  // Click "Restore this point" on the earliest checkpoint
  const restoreBtns = timelineEl.querySelectorAll('[data-hc-action="restore-checkpoint"]');
  assert.equal(restoreBtns.length, 2);
  const oldestBtn = restoreBtns.find(
    (b) => b.getAttribute('data-hc-checkpoint-sha') === '1111111111111111',
  );
  assert.ok(oldestBtn);
  oldestBtn.dispatch('click');
  await flushMicrotasks();

  const restoreCall = calls.find((c) => c.url === '/api/checkpoints/undo');
  assert.ok(restoreCall);
  assert.equal(restoreCall.opts.headers['X-Requested-With'], 'holyclauder');
  assert.deepEqual(JSON.parse(restoreCall.opts.body), {
    project: 'shop-app',
    to: '1111111111111111',
  });

  // 6. Conditional Redo now appears! Switch EN -> TH and verify Thai copy before clicking Redo
  setLang(page, 'th');
  const shopTh = list.querySelector('[data-hc-project="shop-app"]');
  assert.equal(shopTh.querySelector('[data-hc-status-badge="clean"]').textContent, 'บันทึกแล้ว');
  assert.equal(shopTh.querySelector('[data-hc-action="save-checkpoint"]').textContent, 'บันทึกจุดเซฟ');
  assert.equal(shopTh.querySelector('[data-hc-action="undo-checkpoint"]').textContent, 'ย้อนกลับ');
  const redoBtn = shopTh.querySelector('[data-hc-action="redo-checkpoint"]');
  assert.ok(redoBtn, 'Redo button should appear when can_redo is true');
  assert.equal(redoBtn.textContent, 'ทำซ้ำ');

  // Click Redo -> sends POST /api/checkpoints/redo with CSRF header and hides Redo afterward
  redoBtn.dispatch('click');
  await flushMicrotasks();

  const redoCall = calls.find((c) => c.url === '/api/checkpoints/redo');
  assert.ok(redoCall);
  assert.equal(redoCall.opts.headers['X-Requested-With'], 'holyclauder');
  assert.deepEqual(JSON.parse(redoCall.opts.body), { project: 'shop-app' });
  const shopAfterRedo = list.querySelector('[data-hc-project="shop-app"]');
  assert.equal(shopAfterRedo.querySelector('[data-hc-action="redo-checkpoint"]'), null);
});

test('Dashboard app cards open the remote browser and ask CDP to navigate to the native origin', async () => {
  const surface = 'http://myhost.example:27683/';
  const dashboardHtml = getDashboardHtml({ browserUrl: surface });
  const calls = [];
  const jsonResponse = (body) =>
    Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
  const fetchImpl = (url, opts = {}) => {
    calls.push({ url, opts });
    if (url.startsWith('/api/status')) {
      return jsonResponse({ required_ready: true, checks: {} });
    }
    if (url.startsWith('/api/projects')) {
      return jsonResponse({ ok: true, projects: [] });
    }
    if (url.startsWith('/api/apps')) {
      return jsonResponse({
        ok: true,
        apps: [
          {
            port: 5173,
            source: 'container',
            label: 'todo (vite)',
            project: 'todo',
            process: 'vite',
            preview_url: '/preview/5173/',
            studio_url: '/studio?port=5173',
            direct_url: 'http://127.0.0.1:5173',
            browser_url: 'http://localhost:5173/',
            browser_source: 'container',
          },
        ],
      });
    }
    if (url === '/api/browser/open') {
      return jsonResponse({ ok: true, navigated: true });
    }
    return Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve({}) });
  };

  const page = mountPage(dashboardHtml, {
    pathname: '/',
    storage: createStorage(),
    fetchImpl,
  });
  await flushMicrotasks();

  // The page-level action targets the published authenticated surface.
  const global = page.document.getElementById('hc-open-browser');
  assert.ok(global, 'global remote-browser action should render');
  assert.equal(global.getAttribute('href'), surface);
  assert.equal(global.getAttribute('target'), '_blank');
  assert.equal(global.getAttribute('rel'), 'noopener noreferrer');

  const card = page.document.querySelector('[data-hc-app-port="5173"]');
  const action = card.querySelector('[data-hc-action="open-app-browser"]');
  assert.ok(action, 'per-app remote-browser action should render');
  assert.equal(action.getAttribute('href'), surface);
  assert.equal(action.getAttribute('target'), '_blank');

  action.dispatch('click');
  await flushMicrotasks();

  const openCall = calls.find((c) => c.url === '/api/browser/open');
  assert.ok(openCall, 'click should POST /api/browser/open');
  assert.equal(openCall.opts.method, 'POST');
  assert.equal(openCall.opts.credentials, 'same-origin');
  assert.equal(openCall.opts.headers['X-Requested-With'], 'holyclauder');
  assert.equal(openCall.opts.headers['Content-Type'], 'application/json');
  assert.deepEqual(JSON.parse(openCall.opts.body), { port: 5173 });

  // Disabled mode renders a localized disabled state and no dead links.
  const disabledHtml = getDashboardHtml({ browserEnabled: false, browserUrl: surface });
  const disabledPage = mountPage(disabledHtml, {
    pathname: '/',
    storage: createStorage(),
    fetchImpl,
  });
  await flushMicrotasks();
  assert.ok(disabledPage.document.querySelector('[data-hc-browser-state="disabled"]'));
  assert.equal(
    disabledPage.document.querySelector('[data-hc-action="open-app-browser"]'),
    null,
  );
  assert.equal(disabledPage.document.querySelector(`a[href="${surface}"]`), null);
  assert.match(disabledPage.window.document.body.textContent, /Remote browser disabled/);

  // Local mode omits the remote-browser actions entirely and promotes the
  // direct Open action instead of rendering a disabled state.
  const localHtml = getDashboardHtml({ browserMode: 'local', browserUrl: surface });
  const localCalls = [];
  const localFetchImpl = (url, opts) => {
    localCalls.push({ url, opts });
    return fetchImpl(url, opts);
  };
  const localPage = mountPage(localHtml, {
    pathname: '/',
    storage: createStorage(),
    fetchImpl: localFetchImpl,
  });
  await flushMicrotasks();

  assert.equal(localPage.document.getElementById('hc-open-browser'), null);
  assert.equal(localPage.document.getElementById('hc-apps-open-browser'), null);
  assert.equal(
    localPage.document.querySelector('[data-hc-browser-state="disabled"]'),
    null,
  );
  assert.deepEqual(
    localCalls.filter((c) => c.url.startsWith('/api/apps')).map((c) => c.url),
    ['/api/apps'],
  );
  const localList = localPage.document.getElementById('hc-apps-list');
  assert.equal(localList.querySelectorAll('.hc-app-card').length, 1);
  const localCard = localList.querySelector('[data-hc-app-port="5173"]');
  const localStudio = localCard.querySelector('[data-hc-action="open-app-studio"]');
  const localPreview = localCard.querySelector('[data-hc-action="open-app-preview"]');
  const localDirect = localCard.querySelector('[data-hc-action="open-app-direct"]');
  assert.ok(localStudio, 'local cards keep Studio');
  assert.ok(localPreview, 'local cards keep Preview');
  assert.ok(localDirect, 'local cards keep the direct Open action');
  assert.equal(localCard.querySelector('[data-hc-action="open-app-browser"]'), null);
  assert.equal(localStudio.classList.contains('primary'), false);
  assert.equal(localDirect.classList.contains('primary'), true);

  // Refresh still works in local mode and renders the same card count.
  localPage.document.getElementById('hc-apps-refresh').dispatch('click');
  await flushMicrotasks();
  assert.ok(localCalls.some((c) => c.url === '/api/apps?refresh=1'));
  assert.equal(localList.querySelectorAll('.hc-app-card').length, 1);
});

test('Dashboard Running Apps panel renders live in-container & sibling Docker cards, XSS-safe labels, empty/error states, Refresh, and EN/TH switching', async () => {
  const dashboardHtml = getDashboardHtml();
  const storage = createStorage();
  const fetchUrls = [];
  let appsMode = 'empty';

  const sampleApps = [
    {
      port: 5173,
      source: 'container',
      label: '<img src=x>todo-web (vite)',
      project: 'todo-web',
      process: 'vite',
      bind: '::1',
      family: 'ipv6',
      ipv6_only: true,
      preview_url: '/preview/5173/',
      studio_url: '/studio?port=5173',
      direct_url: 'http://127.0.0.1:5173',
    },
    {
      port: 9000,
      source: 'docker',
      label: 'shop (web)',
      project: 'shop',
      service: 'web',
      container_name: 'shop-web-1',
      private_port: 3000,
      public_port: 9000,
      host_ip: '127.0.0.1',
      family: 'dual',
      preview_url: '/preview/9000/',
      studio_url: '/studio?port=9000',
      direct_url: 'http://127.0.0.1:9000',
    },
    {
      // HolyClauder's own browser-surface listener must never render a card.
      port: 7684,
      source: 'container',
      label: 'python',
      preview_url: '/preview/7684/',
      studio_url: '/studio?port=7684',
      direct_url: 'http://127.0.0.1:7684',
    },
  ];

  const jsonResponse = (body, ok = true, status = 200) =>
    Promise.resolve({ ok, status, json: () => Promise.resolve(body) });

  const appsResponse = () => {
    if (appsMode === 'error') {
      return jsonResponse({ ok: false }, false, 500);
    }
    return jsonResponse({
      ok: true,
      checked_at: '2026-12-07T07:45:00Z',
      docker: { available: true, status: 'ok' },
      apps: appsMode === 'populated' ? sampleApps : [],
    });
  };

  const fetchImpl = (url) => {
    fetchUrls.push(url);
    if (url.startsWith('/api/status')) return jsonResponse({ required_ready: true, checks: {} });
    if (url.startsWith('/api/projects')) return jsonResponse({ ok: true, projects: [] });
    if (url.startsWith('/api/apps')) return appsResponse();
    return jsonResponse({ ok: false }, false, 404);
  };

  const page = mountPage(dashboardHtml, { pathname: '/', storage, fetchImpl });
  await flushMicrotasks();

  const appsList = page.document.getElementById('hc-apps-list');
  const appsCount = page.document.getElementById('hc-apps-count');
  const appsRefresh = page.document.getElementById('hc-apps-refresh');

  // 1. Initial load calls /api/apps and renders EN empty state
  assert.deepEqual(
    fetchUrls.filter((u) => u.startsWith('/api/apps')),
    ['/api/apps'],
  );
  assert.equal(appsList.querySelectorAll('.hc-app-card').length, 0);
  assert.equal(
    appsList.querySelector('[data-i18n="apps.emptyTitle"]').textContent,
    'No running web apps detected yet',
  );
  assert.equal(appsCount.textContent, 'Preview ready');

  // Switch EN -> TH while empty -> Thai empty state
  setLang(page, 'th');
  assert.equal(
    appsList.querySelector('[data-i18n="apps.emptyTitle"]').textContent,
    'ยังไม่พบเว็บแอปที่กำลังรันอยู่',
  );
  assert.equal(appsCount.textContent, 'พร้อมดูตัวอย่าง');

  // Switch back to EN and click Refresh with populated apps -> calls /api/apps?refresh=1
  setLang(page, 'en');
  appsMode = 'populated';
  appsRefresh.dispatch('click');
  await flushMicrotasks();

  assert.deepEqual(
    fetchUrls.filter((u) => u.startsWith('/api/apps')),
    ['/api/apps', '/api/apps?refresh=1'],
  );
  assert.equal(appsCount.textContent, '2 running');
  const cards = appsList.querySelectorAll('.hc-app-card');
  assert.equal(cards.length, 2);
  // The reserved browser-surface port is filtered out client-side as well.
  assert.equal(appsList.querySelector('[data-hc-app-port="7684"]'), null);
  assert.equal(appsList.querySelector('a[href="/preview/7684/"]'), null);

  // XSS-safe rendering: no injected <img> elements
  assert.equal(appsList.querySelector('img'), null);
  assert.ok(cards[0].textContent.includes('<img src=x>todo-web (vite)'));

  // Card 0: in-container app
  assert.equal(cards[0].getAttribute('data-hc-app-port'), '5173');
  assert.equal(cards[0].getAttribute('data-hc-app-source'), 'container');
  assert.equal(cards[0].querySelector('[data-hc-app-badge="port"]').textContent, ':5173');
  assert.equal(cards[0].querySelector('[data-hc-app-badge="source"]').textContent, 'In-container');
  assert.equal(
    cards[0].querySelector('[data-hc-action="open-app-studio"]').getAttribute('href'),
    '/studio?port=5173',
  );
  assert.equal(
    cards[0].querySelector('[data-hc-action="open-app-preview"]').getAttribute('href'),
    '/preview/5173/',
  );
  const direct0 = cards[0].querySelector('[data-hc-action="open-app-direct"]');
  assert.equal(direct0.getAttribute('href'), 'http://127.0.0.1:5173');
  assert.equal(direct0.getAttribute('target'), '_blank');
  assert.equal(direct0.getAttribute('rel'), 'noopener noreferrer');

  // Card 1: Docker sibling app
  assert.equal(cards[1].getAttribute('data-hc-app-port'), '9000');
  assert.equal(cards[1].getAttribute('data-hc-app-source'), 'docker');
  assert.equal(cards[1].querySelector('[data-hc-app-badge="port"]').textContent, ':9000');
  assert.equal(cards[1].querySelector('[data-hc-app-badge="source"]').textContent, 'Docker sibling');
  assert.equal(
    cards[1].querySelector('[data-hc-action="open-app-studio"]').getAttribute('href'),
    '/studio?port=9000',
  );
  assert.equal(
    cards[1].querySelector('[data-hc-action="open-app-preview"]').getAttribute('href'),
    '/preview/9000/',
  );
  assert.equal(
    cards[1].querySelector('[data-hc-action="open-app-direct"]').getAttribute('href'),
    'http://127.0.0.1:9000',
  );

  // Switch EN -> TH updates count badge, source badges, and action labels
  setLang(page, 'th');
  assert.equal(appsCount.textContent, 'กำลังรัน 2 แอป');
  const thCards = appsList.querySelectorAll('.hc-app-card');
  assert.equal(
    thCards[0].querySelector('[data-hc-app-badge="source"]').textContent,
    'ในคอนเทนเนอร์',
  );
  assert.equal(
    thCards[1].querySelector('[data-hc-app-badge="source"]').textContent,
    'Docker แยกคอนเทนเนอร์',
  );
  assert.equal(
    thCards[0].querySelector('[data-i18n="apps.studio"]').textContent,
    'สตูดิโอ',
  );
  assert.equal(
    thCards[0].querySelector('[data-i18n="apps.preview"]').textContent,
    'ดูตัวอย่าง',
  );
  assert.equal(
    thCards[0].querySelector('[data-i18n="apps.open"]').textContent,
    'เปิดตรง',
  );

  // Error + Retry flow
  appsMode = 'error';
  appsRefresh.dispatch('click');
  await flushMicrotasks();
  const retryBtn = appsList.querySelector('[data-hc-action="retry-apps"]');
  assert.ok(retryBtn, 'expected Retry button on /api/apps error');

  appsMode = 'populated';
  retryBtn.dispatch('click');
  await flushMicrotasks();
  assert.equal(appsList.querySelectorAll('.hc-app-card').length, 2);
});
