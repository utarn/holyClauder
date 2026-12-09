"""HTML rewriting for the HolyClauder terminal frontend.

Injects the shared 40px Mission Control Strip, unified EN/TH language toggle,
on-screen keyboard toggle, and Thai Kedmanee keyboard panel into ttyd-mobile's
/shell/ and /claude/ HTML responses. Intentionally dependency-free (stdlib only)
so it can be unit tested without aiohttp.
"""
from __future__ import annotations

import gzip
from html import escape

from holyclauder_router.chrome import (
    MISSION_CONTROL_MARKER,
    mission_control_css,
    render_i18n_script,
    render_mission_control_bar,
    render_theme_bootstrap_script,
)
from holyclauder_router.i18n import UI_LANG_STORAGE_KEY, translate

KEYBOARD_TOGGLE_MARKER = "hc-kb-toggle"

THAI_KEYBOARD_MARKER = "hc-th-keyboard"

UPLOAD_MARKER = "hc-upload-trigger"

_KEYBOARD_STYLE_RULES = (
    "html.hc-kb-hidden .keyboard{display:none!important}"
    ".hc-th-keyboard{display:none;gap:4px;padding:4px;padding-bottom:calc(4px + env(safe-area-inset-bottom,0px))}"
    "html.hc-th-active:not(.hc-kb-hidden) .hc-th-keyboard{display:flex}"
    "html.hc-th-active .keyboard:not(.hc-th-keyboard){display:none!important}"
    ".hc-th-keyboard .kb-row{gap:4px}"
    ".hc-th-keyboard .kb-key{font-size:15px}"
)

# Theme overrides for ttyd's own frontend (page background, xterm viewport,
# and the on-screen keyboard), which is styled outside the router's CSS.
_TERMINAL_THEME_STYLE_RULES = (
    "html[data-hc-theme='light']{background:var(--term-bg);color:var(--term-fg)}"
    "html[data-hc-theme='light'] body{background:var(--term-bg);color:var(--term-fg)}"
    "html[data-hc-theme='light'] #terminal-container{background:var(--term-bg)}"
    "html[data-hc-theme='light'] .xterm .xterm-viewport{background-color:var(--term-bg)!important}"
    "html[data-hc-theme='light'] .xterm .composition-view{background:var(--term-bg);color:var(--term-fg)}"
    "html[data-hc-theme='light'] .keyboard{background:var(--kb-bg)}"
    "html[data-hc-theme='light'] .keyboard .kb-key{background:var(--kb-key-bg);color:var(--kb-key-text)}"
    "html[data-hc-theme='light'] .keyboard .kb-key:active{background:var(--kb-key-active)}"
    "html[data-hc-theme='light'] .keyboard .kb-key.active{background:var(--kb-accent);color:#fff}"
    "html[data-hc-theme='light'] .keyboard .kb-key.kb-enter{background:var(--kb-enter);color:#fff}"
)

_UPLOAD_STYLE_RULES = (
    ".hc-upload-trigger{width:34px;padding:0;font-size:15px;font-weight:400}"
    ".hc-upload-input{"
    "position:fixed;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;"
    "clip:rect(0,0,0,0);white-space:nowrap;border:0;opacity:0;pointer-events:none"
    "}"
    ".hc-drop-overlay{"
    "position:fixed;inset:0;z-index:80;display:none;align-items:center;justify-content:center;"
    "background:var(--overlay-bg);border:2px dashed var(--accent);pointer-events:none;"
    "color:var(--text);font-family:var(--font)"
    "}"
    ".hc-drop-overlay.is-visible{display:flex}"
    ".hc-drop-card{"
    "pointer-events:none;background:var(--overlay-card);border:1px solid var(--overlay-card-border);border-radius:12px;"
    "padding:20px 26px;text-align:center;max-width:min(90vw,420px);box-shadow:var(--shadow)"
    "}"
    ".hc-drop-icon{font-size:28px;margin-bottom:8px}"
    ".hc-drop-title{font-size:16px;font-weight:600;margin-bottom:4px;color:var(--text-strong)}"
    ".hc-drop-hint{font-size:12px;color:var(--muted);line-height:1.4}"
    ".hc-toast-region{"
    "position:fixed;top:calc(48px + env(safe-area-inset-top,0px));right:10px;z-index:90;"
    "display:flex;flex-direction:column;gap:8px;max-width:min(92vw,360px);pointer-events:none;"
    "font-family:var(--font)"
    "}"
    ".hc-toast{"
    "pointer-events:auto;background:var(--toast-bg);border:1px solid var(--toast-border);border-radius:10px;"
    "padding:10px 12px;color:var(--text);box-shadow:var(--shadow);"
    "display:flex;flex-direction:column;gap:6px"
    "}"
    ".hc-toast.is-error{border-color:var(--toast-err-border);background:var(--toast-err-bg)}"
    ".hc-toast-head{display:flex;align-items:center;justify-content:space-between;gap:8px}"
    ".hc-toast-status{font-size:12px;font-weight:600;color:var(--toast-status)}"
    ".hc-toast.is-error .hc-toast-status{color:var(--toast-err-status)}"
    ".hc-toast-close{"
    "background:transparent;border:0;color:var(--muted);cursor:pointer;font-size:16px;line-height:1;"
    "padding:0 4px;border-radius:4px"
    "}"
    ".hc-toast-close:hover{color:var(--text-strong);background:var(--active)}"
    ".hc-toast-name{font-size:13px;font-weight:600;color:var(--text-strong);word-break:break-word}"
    ".hc-toast-path{"
    "font-family:var(--mono);font-size:11px;"
    "color:var(--muted);background:var(--toast-path-bg);border:1px solid var(--toast-path-border);border-radius:6px;"
    "padding:4px 6px;word-break:break-all;user-select:text;-webkit-user-select:text"
    "}"
    ".hc-toast-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap}"
    ".hc-toast-btn{"
    "height:26px;padding:0 9px;border-radius:6px;border:1px solid var(--border);background:var(--surface-2);"
    "color:var(--text);font:inherit;font-size:12px;font-weight:600;cursor:pointer;"
    "touch-action:manipulation;-webkit-tap-highlight-color:transparent"
    "}"
    ".hc-toast-btn:hover{border-color:var(--accent);background:var(--active)}"
    ".hc-toast-btn-primary{border-color:var(--accent);background:var(--accent-2);color:#fff}"
    ".hc-toast-btn-primary:hover{background:var(--accent)}"
)

_KEYBOARD_SCRIPT = (
    "<script>\n"
    "(function () {\n"
    '  var KEY = "holyclauder.keyboard";\n'
    '  var LANG_KEY = "holyclauder.keyboard.lang";\n'
    '  var UI_LANG_KEY = "' + UI_LANG_STORAGE_KEY + '";\n'
    "  var root = document.documentElement;\n"
    "  var isEmbedded = false;\n"
    "  try { isEmbedded = window.self !== window.top; } catch (e) { isEmbedded = true; }\n"
    "  try {\n"
    '    if (!isEmbedded && window.location && /(?:[?&])embed=1(?:&|$)/.test(window.location.search || "")) {\n'
    "      isEmbedded = true;\n"
    "    }\n"
    "  } catch (e) {}\n"
    '  if (isEmbedded && root && root.classList) root.classList.add("hc-embed-mode");\n'
    "  var stored = null;\n"
    "  try { stored = localStorage.getItem(KEY); } catch (e) {}\n"
    '  var fine = !!(window.matchMedia && window.matchMedia("(hover: hover) and (pointer: fine)").matches);\n'
    '  var hidden = stored ? stored === "hidden" : fine;\n'
    "  var storedLang = null;\n"
    "  try { storedLang = localStorage.getItem(LANG_KEY); } catch (e) {}\n"
    '  if (storedLang !== "th" && storedLang !== "en") {\n'
    "    try {\n"
    "      var uiLang = localStorage.getItem(UI_LANG_KEY);\n"
    '      storedLang = uiLang === "th" ? "th" : "en";\n'
    "    } catch (e) { storedLang = \"en\"; }\n"
    "  }\n"
    '  var lang = storedLang === "th" ? "th" : "en";\n'
    "  var shift = false;\n"
    '  var button = document.querySelector(".hc-kb-toggle");\n'
    '  var langButton = document.querySelector(".hc-kb-lang");\n'
    '  var thai = document.querySelector(".hc-th-keyboard");\n'
    '  var container = document.getElementById("terminal-container");\n'
    "  if (thai && container && thai.parentNode !== container) container.appendChild(thai);\n"
    "\n"
    "  function refit() {\n"
    '    window.dispatchEvent(new Event("resize"));\n'
    '    if (window.term && typeof window.term.fit === "function") window.term.fit();\n'
    "  }\n"
    "  function send(text) {\n"
    "    var term = window.term;\n"
    '    if (!term || typeof term.input !== "function") return;\n'
    "    term.input(text);\n"
    "  }\n"
    "  function i18nText(key, fallback) {\n"
    '    if (window.HolyClauderI18n && typeof window.HolyClauderI18n.t === "function") {\n'
    "      return window.HolyClauderI18n.t(key);\n"
    "    }\n"
    "    return fallback;\n"
    "  }\n"
    "  function updateToggleTitle() {\n"
    "    if (!button) return;\n"
    '    var label = hidden ? i18nText("nav.keyboardShow", "Show keyboard") : i18nText("nav.keyboardHide", "Hide keyboard");\n'
    "    button.title = label;\n"
    '    button.setAttribute("aria-label", label);\n'
    "  }\n"
    "  function renderThai() {\n"
    "    if (!thai) return;\n"
    '    var keys = thai.querySelectorAll("[data-char]");\n'
    "    for (var i = 0; i < keys.length; i++) {\n"
    '      keys[i].textContent = shift ? keys[i].getAttribute("data-shift") : keys[i].getAttribute("data-char");\n'
    "    }\n"
    '    var shiftKey = thai.querySelector(\'[data-key="shift"]\');\n'
    '    if (shiftKey) shiftKey.classList.toggle("active", shift);\n'
    "  }\n"
    "  function applyLang(skipPersist) {\n"
    '    root.classList.toggle("hc-th-active", lang === "th");\n'
    '    if (thai) thai.setAttribute("aria-hidden", lang === "th" ? "false" : "true");\n'
    "    if (langButton) {\n"
    '      var target = lang === "th" ? "en" : "th";\n'
    '      var label = target === "th" ? "ไทย" : "EN";\n'
    '      var description = i18nText(target === "th" ? "nav.langSwitchToTh" : "nav.langSwitchToEn", "Switch keyboard to " + (target === "th" ? "Thai" : "English"));\n'
    "      langButton.textContent = label;\n"
    "      langButton.title = description;\n"
    '      langButton.setAttribute("aria-label", description);\n'
    "    }\n"
    "    if (!skipPersist) {\n"
    "      try { localStorage.setItem(LANG_KEY, lang); } catch (e) {}\n"
    "    }\n"
    "    updateToggleTitle();\n"
    "    refit();\n"
    "  }\n"
    "  function apply() {\n"
    '    root.classList.toggle("hc-kb-hidden", hidden);\n'
    "    if (button) {\n"
    '      button.setAttribute("aria-pressed", String(!hidden));\n'
    "      updateToggleTitle();\n"
    "    }\n"
    '    try { localStorage.setItem(KEY, hidden ? "hidden" : "shown"); } catch (e) {}\n'
    "    refit();\n"
    "  }\n"
    "  function toggleLang() {\n"
    '    lang = lang === "th" ? "en" : "th";\n'
    "    shift = false;\n"
    "    renderThai();\n"
    "    applyLang(false);\n"
    "  }\n"
    "  function pressKey(key) {\n"
    '    var text = shift ? key.getAttribute("data-shift") : key.getAttribute("data-char");\n'
    "    if (text === null) return;\n"
    "    send(text);\n"
    "    if (shift) { shift = false; renderThai(); }\n"
    "  }\n"
    "  if (thai) {\n"
    '    var keys = thai.querySelectorAll("button");\n'
    "    for (var i = 0; i < keys.length; i++) {\n"
    "      (function (key) {\n"
    '        var action = key.getAttribute("data-key");\n'
    '        if (action === "shift") {\n'
    '          key.addEventListener("pointerdown", function (event) { event.preventDefault(); shift = !shift; renderThai(); });\n'
    '        } else if (action === "backspace") {\n'
    "          var delay, repeat;\n"
    "          function stop() { clearTimeout(delay); clearInterval(repeat); delay = repeat = null; }\n"
    "          function start() {\n"
    "            stop();\n"
    '            send("\\x7f");\n'
    '            delay = setTimeout(function () { repeat = setInterval(function () { send("\\x7f"); }, 75); }, 400);\n'
    "          }\n"
    '          key.addEventListener("pointerdown", function (event) { event.preventDefault(); start(); });\n'
    '          key.addEventListener("pointerup", stop);\n'
    '          key.addEventListener("pointerleave", stop);\n'
    '          key.addEventListener("pointercancel", stop);\n'
    '          window.addEventListener("blur", stop);\n'
    '        } else if (action === "enter") {\n'
    '          key.addEventListener("pointerdown", function (event) { event.preventDefault(); send("\\r"); });\n'
    '        } else if (key.hasAttribute("data-char")) {\n'
    '          key.addEventListener("pointerdown", function (event) { event.preventDefault(); pressKey(key); });\n'
    "        }\n"
    "      })(keys[i]);\n"
    "    }\n"
    "  }\n"
    "  if (langButton) {\n"
    '    langButton.addEventListener("pointerdown", function (event) {\n'
    "      event.preventDefault();\n"
    "      toggleLang();\n"
    "    });\n"
    '    langButton.addEventListener("keydown", function (event) {\n'
    '      if (event.key === "Enter" || event.key === " ") {\n'
    "        event.preventDefault();\n"
    "        toggleLang();\n"
    "      }\n"
    "    });\n"
    "  }\n"
    "  if (button) {\n"
    '    button.addEventListener("click", function () { hidden = !hidden; apply(); });\n'
    "  }\n"
    "  renderThai();\n"
    "  apply();\n"
    "  applyLang(false);\n"
    '  window.addEventListener("load", refit);\n'
    '  if (typeof window.requestAnimationFrame === "function") {\n'
    "    window.requestAnimationFrame(refit);\n"
    "  }\n"
    "})();\n"
    "</script>"
)

_UPLOAD_SCRIPT = (
    "<script>\n"
    "(function () {\n"
    "  var MAX_FILE_BYTES = 25 * 1024 * 1024;\n"
    "  var MAX_REQUEST_BYTES = 50 * 1024 * 1024;\n"
    "  var TOAST_TTL_MS = 12000;\n"
    "  var MAX_TOASTS = 5;\n"
    "  var MEDIA_EXT_RE = /\\.(png|jpe?g|gif|webp|bmp|tiff?|svg|mp4|mov|webm|avi)$/i;\n"
    "  var MEDIA_MIMES = {\n"
    '    "image/png": 1, "image/jpeg": 1, "image/jpg": 1, "image/gif": 1,\n'
    '    "image/webp": 1, "image/bmp": 1, "image/x-ms-bmp": 1, "image/tiff": 1,\n'
    '    "image/svg+xml": 1, "video/mp4": 1, "video/quicktime": 1,\n'
    '    "video/webm": 1, "video/x-msvideo": 1\n'
    "  };\n"
    '  var input = document.getElementById("hc-upload-input");\n'
    '  var trigger = document.querySelector(".hc-upload-trigger");\n'
    '  var overlay = document.getElementById("hc-drop-overlay");\n'
    '  var toastRegion = document.getElementById("hc-toast-region");\n'
    "  var dragDepth = 0;\n"
    "\n"
    "  function i18nText(key, fallback) {\n"
    '    if (window.HolyClauderI18n && typeof window.HolyClauderI18n.t === "function") {\n'
    "      return window.HolyClauderI18n.t(key);\n"
    "    }\n"
    "    return fallback;\n"
    "  }\n"
    "  function detectMode() {\n"
    '    var bar = document.querySelector(".hc-mc-bar");\n'
    '    var active = bar ? bar.getAttribute("data-hc-active") : "";\n'
    '    if (active === "shell" || active === "claude") return active;\n'
    '    var p = (window.location && window.location.pathname) || "";\n'
    '    if (/^\\/shell(\\/|$)/.test(p)) return "shell";\n'
    '    return "claude";\n'
    "  }\n"
    "  function isMediaFile(item) {\n"
    '    if (item && typeof item.is_media === "boolean") return item.is_media;\n'
    '    var candidate = String((item && (item.path || item.name)) || "");\n'
    "    if (MEDIA_EXT_RE.test(candidate)) return true;\n"
    '    var mime = String((item && item.content_type) || "").split(";")[0].trim().toLowerCase();\n'
    "    return !!MEDIA_MIMES[mime];\n"
    "  }\n"
    "  function formatPayload(item, mode) {\n"
    '    var absPath = String((item && item.path) || "");\n'
    '    if (!absPath) return "";\n'
    '    if (mode === "shell") return absPath + " ";\n'
    "    if (isMediaFile(item)) return absPath;\n"
    '    return "@" + absPath + " ";\n'
    "  }\n"
    "  function sendPayload(payload) {\n"
    "    var term = window.term;\n"
    "    if (!term || !payload) return false;\n"
    '    if (typeof term.paste === "function") {\n'
    "      term.paste(payload);\n"
    "      return true;\n"
    "    }\n"
    '    if (typeof term.input === "function") {\n'
    "      term.input(payload);\n"
    "      return true;\n"
    "    }\n"
    "    return false;\n"
    "  }\n"
    "  function dispatchFiles(items, mode) {\n"
    "    if (!items || !items.length) return;\n"
    "    for (var i = 0; i < items.length; i++) {\n"
    "      (function (item, idx) {\n"
    "        var payload = formatPayload(item, mode);\n"
    "        if (!payload) return;\n"
    "        if (idx === 0) {\n"
    "          try { sendPayload(payload); } catch (e) {}\n"
    "        } else {\n"
    "          setTimeout(function () {\n"
    "            try { sendPayload(payload); } catch (e) {}\n"
    "          }, idx * 30);\n"
    "        }\n"
    "      })(items[i], i);\n"
    "    }\n"
    "  }\n"
    "  function removeNode(node) {\n"
    "    if (!node || !node.parentNode) return;\n"
    '    if (typeof node.parentNode.removeChild === "function") {\n'
    "      node.parentNode.removeChild(node);\n"
    "    } else if (Array.isArray(node.parentNode.children)) {\n"
    "      var idx = node.parentNode.children.indexOf(node);\n"
    "      if (idx !== -1) node.parentNode.children.splice(idx, 1);\n"
    "      node.parentNode = null;\n"
    "    }\n"
    "  }\n"
    "  function trimToasts() {\n"
    "    if (!toastRegion || !toastRegion.children) return;\n"
    "    while (toastRegion.children.length > MAX_TOASTS) {\n"
    "      removeNode(toastRegion.children[0]);\n"
    "    }\n"
    "  }\n"
    "  function execCommandCopy(text) {\n"
    '    if (!document || !document.body || typeof document.createElement !== "function") return false;\n'
    '    var area = document.createElement("textarea");\n'
    "    area.value = text;\n"
    '    area.setAttribute("readonly", "");\n'
    '    area.setAttribute("style", "position:fixed;left:-9999px;top:0;opacity:0");\n'
    "    document.body.appendChild(area);\n"
    "    var ok = false;\n"
    "    try {\n"
    '      if (typeof area.select === "function") area.select();\n'
    '      if (typeof area.setSelectionRange === "function") area.setSelectionRange(0, text.length);\n'
    '      ok = typeof document.execCommand === "function" && !!document.execCommand("copy");\n'
    "    } catch (e) {\n"
    "      ok = false;\n"
    "    }\n"
    "    removeNode(area);\n"
    "    return ok;\n"
    "  }\n"
    "  function copyText(text, onDone) {\n"
    "    var nav = window.navigator;\n"
    '    if (nav && nav.clipboard && typeof nav.clipboard.writeText === "function") {\n'
    "      try {\n"
    "        var promise = nav.clipboard.writeText(text);\n"
    '        if (promise && typeof promise.then === "function") {\n'
    "          promise.then(\n"
    "            function () { if (onDone) onDone(true); },\n"
    "            function () { if (onDone) onDone(execCommandCopy(text)); }\n"
    "          );\n"
    "          return;\n"
    "        }\n"
    "        if (onDone) onDone(true);\n"
    "        return;\n"
    "      } catch (e) {}\n"
    "    }\n"
    "    if (onDone) onDone(execCommandCopy(text));\n"
    "  }\n"
    "  function flashButtonLabel(btn, activeKey, activeFallback, restKey, restFallback) {\n"
    "    if (!btn) return;\n"
    "    if (btn._hgFlashTimer) { clearTimeout(btn._hgFlashTimer); }\n"
    '    btn.setAttribute("data-i18n", activeKey);\n'
    "    btn.textContent = i18nText(activeKey, activeFallback);\n"
    "    btn._hgFlashTimer = setTimeout(function () {\n"
    "      btn._hgFlashTimer = null;\n"
    '      btn.setAttribute("data-i18n", restKey);\n'
    "      btn.textContent = i18nText(restKey, restFallback);\n"
    "    }, 1800);\n"
    "  }\n"
    "  function createToastShell(statusKey, statusFallback, isError) {\n"
    "    if (!toastRegion) return null;\n"
    '    var toast = document.createElement("div");\n'
    '    toast.className = isError ? "hc-toast is-error" : "hc-toast";\n'
    '    var head = document.createElement("div");\n'
    '    head.className = "hc-toast-head";\n'
    '    var statusEl = document.createElement("span");\n'
    '    statusEl.className = "hc-toast-status";\n'
    '    statusEl.setAttribute("data-i18n", statusKey);\n'
    "    statusEl.textContent = i18nText(statusKey, statusFallback);\n"
    '    var closeBtn = document.createElement("button");\n'
    '    closeBtn.setAttribute("type", "button");\n'
    '    closeBtn.className = "hc-toast-close";\n'
    '    closeBtn.setAttribute("data-hc-toast-action", "close");\n'
    '    closeBtn.setAttribute("data-i18n-aria-label", "upload.dismiss");\n'
    '    closeBtn.setAttribute("aria-label", i18nText("upload.dismiss", "Dismiss"));\n'
    '    closeBtn.textContent = "×";\n'
    "    var timer = null;\n"
    "    function dismiss() {\n"
    "      if (timer) { clearTimeout(timer); timer = null; }\n"
    "      removeNode(toast);\n"
    "    }\n"
    '    closeBtn.addEventListener("click", dismiss);\n'
    "    head.appendChild(statusEl);\n"
    "    head.appendChild(closeBtn);\n"
    "    toast.appendChild(head);\n"
    "    toastRegion.appendChild(toast);\n"
    "    trimToasts();\n"
    "    return {\n"
    "      el: toast,\n"
    "      dismiss: dismiss,\n"
    "      armTimer: function (ms) {\n"
    "        if (timer) clearTimeout(timer);\n"
    "        timer = setTimeout(dismiss, ms);\n"
    "      }\n"
    "    };\n"
    "  }\n"
    "  function showUploadingToast(count) {\n"
    '    var shell = createToastShell("upload.uploading", "Uploading...", false);\n'
    "    if (!shell) return null;\n"
    "    if (count > 1) {\n"
    '      var detail = document.createElement("div");\n'
    '      detail.className = "hc-toast-name";\n'
    '      detail.textContent = count + " files";\n'
    "      shell.el.appendChild(detail);\n"
    "    }\n"
    "    return shell;\n"
    "  }\n"
    "  function showErrorToast(statusKey, detailText) {\n"
    '    var shell = createToastShell(statusKey, "Upload failed", true);\n'
    "    if (!shell) return;\n"
    "    if (detailText) {\n"
    '      var detail = document.createElement("div");\n'
    '      detail.className = "hc-toast-name";\n'
    "      detail.textContent = detailText;\n"
    "      shell.el.appendChild(detail);\n"
    "    }\n"
    "    shell.armTimer(TOAST_TTL_MS);\n"
    "  }\n"
    "  function showFileToast(item, mode) {\n"
    '    var statusKey = mode === "shell" ? "upload.uploadedShell" : (isMediaFile(item) ? "upload.uploadedMedia" : "upload.uploadedFile");\n'
    '    var statusFallback = mode === "shell" ? "Saved to /workspace/.uploads/" : (isMediaFile(item) ? "Attached to claude" : "Inserted path");\n'
    "    var shell = createToastShell(statusKey, statusFallback, false);\n"
    "    if (!shell) return;\n"
    '    var displayName = String((item && (item.original_name || item.name)) || "");\n'
    '    var absPath = String((item && item.path) || "");\n'
    '    shell.el.setAttribute("data-hc-toast-path", absPath);\n'
    '    shell.el.setAttribute("data-hc-toast-name", displayName);\n'
    '    var nameEl = document.createElement("div");\n'
    '    nameEl.className = "hc-toast-name";\n'
    "    nameEl.textContent = displayName || absPath;\n"
    '    var pathEl = document.createElement("div");\n'
    '    pathEl.className = "hc-toast-path";\n'
    "    pathEl.textContent = absPath;\n"
    '    var actions = document.createElement("div");\n'
    '    actions.className = "hc-toast-actions";\n'
    '    var copyBtn = document.createElement("button");\n'
    '    copyBtn.setAttribute("type", "button");\n'
    '    copyBtn.className = "hc-toast-btn";\n'
    '    copyBtn.setAttribute("data-hc-toast-action", "copy");\n'
    '    copyBtn.setAttribute("data-i18n", "upload.copyPath");\n'
    '    copyBtn.textContent = i18nText("upload.copyPath", "Copy path");\n'
    '    copyBtn.addEventListener("click", function () {\n'
    "      copyText(absPath, function (ok) {\n"
    "        if (ok) {\n"
    '          flashButtonLabel(copyBtn, "upload.copied", "Copied!", "upload.copyPath", "Copy path");\n'
    "        }\n"
    "      });\n"
    "    });\n"
    '    var reinsertBtn = document.createElement("button");\n'
    '    reinsertBtn.setAttribute("type", "button");\n'
    '    reinsertBtn.className = "hc-toast-btn hc-toast-btn-primary";\n'
    '    reinsertBtn.setAttribute("data-hc-toast-action", "reinsert");\n'
    '    reinsertBtn.setAttribute("data-i18n", "upload.reinsert");\n'
    '    reinsertBtn.textContent = i18nText("upload.reinsert", "Re-insert");\n'
    '    reinsertBtn.addEventListener("click", function () {\n'
    "      var ok = false;\n"
    "      try { ok = sendPayload(formatPayload(item, mode)); } catch (e) { ok = false; }\n"
    '      if (window.term && typeof window.term.focus === "function") {\n'
    "        try { window.term.focus(); } catch (e) {}\n"
    "      }\n"
    "      if (ok) {\n"
    '        flashButtonLabel(reinsertBtn, "upload.reinserted", "Inserted!", "upload.reinsert", "Re-insert");\n'
    "      }\n"
    "    });\n"
    "    actions.appendChild(copyBtn);\n"
    "    actions.appendChild(reinsertBtn);\n"
    "    shell.el.appendChild(nameEl);\n"
    "    shell.el.appendChild(pathEl);\n"
    "    shell.el.appendChild(actions);\n"
    "    shell.armTimer(TOAST_TTL_MS);\n"
    "  }\n"
    "  function setOverlay(visible) {\n"
    "    if (!overlay) return;\n"
    '    overlay.classList.toggle("is-visible", !!visible);\n'
    '    overlay.setAttribute("aria-hidden", visible ? "false" : "true");\n'
    "  }\n"
    "  function hasDragFiles(ev) {\n"
    "    var dt = ev && ev.dataTransfer;\n"
    "    if (!dt) return false;\n"
    "    var types = dt.types;\n"
    '    if (types && typeof types.length === "number") {\n'
    "      for (var i = 0; i < types.length; i++) {\n"
    '        if (types[i] === "Files") return true;\n'
    "      }\n"
    "    }\n"
    "    return false;\n"
    "  }\n"
    "  function extractClipboardFiles(ev) {\n"
    "    var cd = ev && ev.clipboardData;\n"
    "    var out = [];\n"
    "    if (!cd) return out;\n"
    "    var items = cd.items;\n"
    '    if (items && typeof items.length === "number") {\n'
    "      for (var i = 0; i < items.length; i++) {\n"
    "        var it = items[i];\n"
    '        if (it && it.kind === "file" && typeof it.getAsFile === "function") {\n'
    "          var f = it.getAsFile();\n"
    "          if (f) out.push(f);\n"
    "        }\n"
    "      }\n"
    "    }\n"
    '    if (out.length === 0 && cd.files && typeof cd.files.length === "number") {\n'
    "      for (var j = 0; j < cd.files.length; j++) {\n"
    "        if (cd.files[j]) out.push(cd.files[j]);\n"
    "      }\n"
    "    }\n"
    "    return out;\n"
    "  }\n"
    "  function uploadFiles(fileList) {\n"
    "    var files = [];\n"
    '    if (fileList && typeof fileList.length === "number") {\n'
    "      for (var i = 0; i < fileList.length; i++) {\n"
    "        if (fileList[i]) files.push(fileList[i]);\n"
    "      }\n"
    "    }\n"
    "    if (!files.length) return;\n"
    "    var totalBytes = 0;\n"
    "    for (var s = 0; s < files.length; s++) {\n"
    '      var sz = typeof files[s].size === "number" ? files[s].size : 0;\n'
    "      if (sz > MAX_FILE_BYTES) {\n"
    '        showErrorToast("upload.errorTooLarge", files[s].name || "");\n'
    "        return;\n"
    "      }\n"
    "      totalBytes += sz;\n"
    "    }\n"
    "    if (totalBytes > MAX_REQUEST_BYTES) {\n"
    '      showErrorToast("upload.errorTooLarge", "");\n'
    "      return;\n"
    "    }\n"
    '    if (typeof window.fetch !== "function" || typeof window.FormData !== "function") {\n'
    '      showErrorToast("upload.errorGeneric", "");\n'
    "      return;\n"
    "    }\n"
    "    var mode = detectMode();\n"
    '    var endpoint = mode === "shell" ? "/shell/upload" : "/claude/upload";\n'
    "    var formData = new window.FormData();\n"
    "    for (var k = 0; k < files.length; k++) {\n"
    "      if (files[k].name) {\n"
    '        formData.append("file", files[k], files[k].name);\n'
    "      } else {\n"
    '        formData.append("file", files[k]);\n'
    "      }\n"
    "    }\n"
    "    var progress = showUploadingToast(files.length);\n"
    "    window.fetch(endpoint, {\n"
    '      method: "POST",\n'
    '      credentials: "same-origin",\n'
    '      headers: { "X-Requested-With": "holyclauder" },\n'
    "      body: formData\n"
    "    }).then(function (resp) {\n"
    "      if (progress) progress.dismiss();\n"
    '      var parseJson = resp && typeof resp.json === "function" ? resp.json().catch(function () { return null; }) : Promise.resolve(null);\n'
    "      return parseJson.then(function (data) {\n"
    "        if (!resp || !resp.ok) {\n"
    "          var status = resp ? resp.status : 0;\n"
    "          var msg = data && data.error ? String(data.error) : \"\";\n"
    '          if (status === 413) showErrorToast("upload.errorTooLarge", msg);\n'
    '          else if (status === 401) showErrorToast("upload.errorAuth", "");\n'
    '          else if (status === 403) showErrorToast("upload.errorCsrf", "");\n'
    '          else showErrorToast("upload.errorGeneric", msg);\n'
    "          return;\n"
    "        }\n"
    "        var uploaded = data && Array.isArray(data.files) ? data.files : [];\n"
    "        if (!uploaded.length) {\n"
    '          showErrorToast("upload.errorGeneric", "");\n'
    "          return;\n"
    "        }\n"
    "        dispatchFiles(uploaded, mode);\n"
    "        for (var u = 0; u < uploaded.length; u++) {\n"
    "          showFileToast(uploaded[u], mode);\n"
    "        }\n"
    "      });\n"
    "    }).catch(function () {\n"
    "      if (progress) progress.dismiss();\n"
    '      showErrorToast("upload.errorNetwork", "");\n'
    "    });\n"
    "  }\n"
    "  if (input) {\n"
    '    input.addEventListener("change", function () {\n'
    "      var picked = input.files ? Array.prototype.slice.call(input.files) : [];\n"
    '      try { input.value = ""; } catch (e) {}\n'
    "      if (picked.length) uploadFiles(picked);\n"
    "    });\n"
    "  }\n"
    "  if (trigger) {\n"
    '    trigger.addEventListener("keydown", function (ev) {\n'
    '      if (ev && (ev.key === "Enter" || ev.key === " ")) {\n'
    '        if (typeof ev.preventDefault === "function") ev.preventDefault();\n'
    '        if (input && typeof input.click === "function") input.click();\n'
    "      }\n"
    "    });\n"
    "  }\n"
    "  function onPaste(ev) {\n"
    "    var files = extractClipboardFiles(ev);\n"
    "    if (!files.length) return;\n"
    '    if (typeof ev.preventDefault === "function") ev.preventDefault();\n'
    '    if (typeof ev.stopPropagation === "function") ev.stopPropagation();\n'
    "    uploadFiles(files);\n"
    "  }\n"
    '  if (typeof document.addEventListener === "function") {\n'
    '    document.addEventListener("paste", onPaste, true);\n'
    "  }\n"
    '  if (typeof window.addEventListener === "function") {\n'
    '    window.addEventListener("dragenter", function (ev) {\n'
    "      if (!hasDragFiles(ev)) return;\n"
    '      if (typeof ev.preventDefault === "function") ev.preventDefault();\n'
    "      dragDepth += 1;\n"
    "      setOverlay(true);\n"
    "    });\n"
    '    window.addEventListener("dragover", function (ev) {\n'
    "      if (!hasDragFiles(ev)) return;\n"
    '      if (typeof ev.preventDefault === "function") ev.preventDefault();\n'
    '      try { if (ev.dataTransfer) ev.dataTransfer.dropEffect = "copy"; } catch (e) {}\n'
    "      setOverlay(true);\n"
    "    });\n"
    '    window.addEventListener("dragleave", function () {\n'
    "      if (dragDepth <= 0) return;\n"
    "      dragDepth = Math.max(0, dragDepth - 1);\n"
    "      if (dragDepth === 0) setOverlay(false);\n"
    "    });\n"
    '    window.addEventListener("drop", function (ev) {\n'
    "      if (!hasDragFiles(ev)) {\n"
    "        dragDepth = 0;\n"
    "        setOverlay(false);\n"
    "        return;\n"
    "      }\n"
    '      if (typeof ev.preventDefault === "function") ev.preventDefault();\n'
    '      if (typeof ev.stopPropagation === "function") ev.stopPropagation();\n'
    "      dragDepth = 0;\n"
    "      setOverlay(false);\n"
    "      var dropped = ev.dataTransfer && ev.dataTransfer.files ? Array.prototype.slice.call(ev.dataTransfer.files) : [];\n"
    "      if (dropped.length) uploadFiles(dropped);\n"
    "    });\n"
    '    window.addEventListener("dragend", function () { dragDepth = 0; setOverlay(false); });\n'
    '    window.addEventListener("blur", function () { dragDepth = 0; setOverlay(false); });\n'
    "  }\n"
    "})();\n"
    "</script>"
)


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

_THAI_CONTROL_ROW = """<div class="kb-row">
  <button type="button" class="kb-key kb-wide" data-key="shift">Shift</button>
  <button type="button" class="kb-key kb-wide" data-key="backspace">Bksp</button>
  <button type="button" class="kb-key kb-space" data-char=" " data-shift=" "> </button>
  <button type="button" class="kb-key kb-enter" data-key="enter">Enter</button>
</div>"""


def _thai_key(unshifted: str, shifted: str) -> str:
    char = escape(unshifted)
    return (
        f'<button type="button" class="kb-key" '
        f'data-char="{char}" data-shift="{escape(shifted)}">{char}</button>'
    )


def _thai_row(pairs: tuple[tuple[str, str], ...]) -> str:
    return '<div class="kb-row">' + "".join(
        _thai_key(unshifted, shifted) for unshifted, shifted in pairs
    ) + "</div>"


def thai_keyboard_html() -> str:
    """Render the hidden Kedmanee keyboard panel."""
    rows = [
        _thai_row(THAI_NUMBER_ROW),
        _thai_row(THAI_TOP_ROW),
        _thai_row(THAI_HOME_ROW),
        _thai_row(THAI_BOTTOM_ROW),
        _THAI_CONTROL_ROW,
    ]
    return (
        '<div class="keyboard hc-th-keyboard" aria-label="Thai keyboard" '
        'aria-hidden="true">' + "".join(rows) + "</div>"
    )


def _upload_bar_action_html() -> str:
    upload_title = escape(translate("nav.uploadTitle"), quote=True)
    return (
        f'<label class="hc-mc-tool {UPLOAD_MARKER}" for="hc-upload-input" '
        f'title="{upload_title}" data-i18n-title="nav.uploadTitle" '
        f'aria-label="{upload_title}" data-i18n-aria-label="nav.uploadTitle" '
        f'tabindex="0" role="button"><span aria-hidden="true">📎</span></label>'
        f'<input id="hc-upload-input" class="hc-upload-input" type="file" '
        f'multiple tabindex="-1" aria-hidden="true">'
    )


def _upload_overlay_and_toast_html(active_tab: str = "") -> str:
    drop_title = escape(translate("upload.dropTitle"))
    hint_key = (
        "upload.dropHintShell" if active_tab == "shell" else "upload.dropHintAgy"
    )
    drop_hint = escape(translate(hint_key))
    return (
        '<div class="hc-drop-overlay" id="hc-drop-overlay" aria-hidden="true">'
        '<div class="hc-drop-card">'
        '<div class="hc-drop-icon" aria-hidden="true">📎</div>'
        f'<div class="hc-drop-title" data-i18n="upload.dropTitle">{drop_title}</div>'
        f'<div class="hc-drop-hint" data-i18n="{hint_key}">{drop_hint}</div>'
        "</div>"
        "</div>"
        '<div class="hc-toast-region" id="hc-toast-region" '
        'role="status" aria-live="polite"></div>'
    )


def _terminal_style_block() -> str:
    return (
        render_theme_bootstrap_script()
        + "\n<style>\n"
        + mission_control_css(terminal_mode=True)
        + "\n"
        + _KEYBOARD_STYLE_RULES
        + "\n"
        + _TERMINAL_THEME_STYLE_RULES
        + "\n"
        + _UPLOAD_STYLE_RULES
        + "\n</style>"
    )


def _terminal_chrome_block(active_tab: str = "") -> str:
    bar = render_mission_control_bar(
        active_tab=active_tab,
        include_terminal_controls=True,
        extra_right_html=_upload_bar_action_html(),
    )
    return (
        bar
        + "\n"
        + _upload_overlay_and_toast_html(active_tab=active_tab)
        + "\n"
        + render_i18n_script()
        + "\n"
        + _KEYBOARD_SCRIPT
        + "\n"
        + _UPLOAD_SCRIPT
    )


def _insert_before(html: str, anchor: str, block: str) -> tuple[bool, str]:
    index = html.lower().find(anchor)
    if index == -1:
        return False, html
    return True, html[:index] + block + html[index:]


def inject_keyboard_toggle(html: str, active_tab: str = "") -> str:
    """Insert the Mission Control Strip, upload controls, and keyboard toggle once; re-injecting is a no-op."""
    if (
        KEYBOARD_TOGGLE_MARKER in html
        or THAI_KEYBOARD_MARKER in html
        or MISSION_CONTROL_MARKER in html
        or UPLOAD_MARKER in html
    ):
        return html
    style_block = _terminal_style_block()
    inserted, html = _insert_before(html, "</head>", style_block)
    if not inserted:
        html = style_block + html
    panel = thai_keyboard_html()
    inserted, html = _insert_before(html, "</body>", panel)
    if not inserted:
        html = html + panel
    chrome_block = _terminal_chrome_block(active_tab=active_tab)
    inserted, html = _insert_before(html, "</body>", chrome_block)
    if not inserted:
        html = html + chrome_block
    return html


def rewrite_index_html(
    payload: bytes,
    content_type: str,
    content_encoding: str,
    *,
    active_tab: str = "",
) -> tuple[bytes, bool]:
    """Rewrite an HTML response body, reporting whether its encoding header is stale."""
    if not content_type.lower().startswith("text/html"):
        return payload, False
    encoding = content_encoding.strip().lower()
    if encoding in ("", "identity"):
        try:
            return (
                inject_keyboard_toggle(
                    payload.decode("utf-8"), active_tab=active_tab
                ).encode("utf-8"),
                False,
            )
        except UnicodeDecodeError:
            return payload, False
    if encoding == "gzip":
        try:
            decoded = gzip.decompress(payload).decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return payload, False
        return (
            inject_keyboard_toggle(decoded, active_tab=active_tab).encode("utf-8"),
            True,
        )
    return payload, False


INDEX_PATH_TABS: dict[str, str] = {
    "/shell/": "shell",
    "/claude/": "claude",
}

INDEX_PATHS = frozenset(INDEX_PATH_TABS)


def is_terminal_index(method: str, target: str) -> bool:
    """True for the GET that returns the terminal frontend HTML."""
    return method.upper() == "GET" and target.partition("?")[0] in INDEX_PATHS


def rewrite_response(
    method: str,
    target: str,
    payload: bytes,
    content_type: str,
    content_encoding: str,
) -> tuple[bytes, bool]:
    """Rewrite only the terminal index response; pass every other response through."""
    if not is_terminal_index(method, target):
        return payload, False
    active_tab = INDEX_PATH_TABS.get(target.partition("?")[0], "")
    return rewrite_index_html(
        payload, content_type, content_encoding, active_tab=active_tab
    )
