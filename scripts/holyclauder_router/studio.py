"""Authenticated /studio split-screen Agent and live Preview workspace renderer."""
from __future__ import annotations

from html import escape
import json
import re

from .chrome import (
    mission_control_css,
    render_i18n_script,
    render_mission_control_bar,
    render_theme_bootstrap_script,
)
from .config import (
    BROWSER_MODE_LOCAL,
    BROWSER_MODE_OFF,
    BROWSER_MODE_REMOTE,
    DEFAULT_BROWSER_HOST_PORT,
)
from .i18n import DEFAULT_LANG, translate
from .preview import PREVIEW_RESERVED_PORTS

STUDIO_PAGE_MARKER = "hc-studio-page"
STUDIO_SPLIT_STORAGE_KEY = "holyclauder.studio.splitRatio"
STUDIO_DEFAULT_SPLIT_RATIO = 0.5
STUDIO_MIN_SPLIT_RATIO = 0.2
STUDIO_MAX_SPLIT_RATIO = 0.8
STUDIO_MOBILE_BREAKPOINT_PX = 900
STUDIO_MOBILE_FRAME_WIDTH_PX = 390
STUDIO_MOBILE_FRAME_HEIGHT_PX = 844
# The workspace root maps to the historical single ``claude`` session.
STUDIO_DEFAULT_AGENT_DIR = "/workspace"
# ttyd-mobile 1.7.9 passes the raw ``arg=`` value to the launcher without
# percent-decoding (``protocol.c`` uses ``strdup(&buf[4])``), so the agent
# directory is embedded verbatim. Only segments that survive the query
# unchanged and never terminate it are safe; unsafe characters (for example
# spaces and URL/HTML structural characters such as ``%``, ``&``, ``#``, ``?``,
# quotes, and non-ASCII) make the renderer keep the default ``/claude/``
# instead of producing a URL the launcher would reject.
_SAFE_AGENT_SEGMENT = re.compile(r"^[A-Za-z0-9._~@+-]+$")


def _studio_css() -> str:
    narrow_max = STUDIO_MOBILE_BREAKPOINT_PX - 1
    return (
        ":root{"
        "--bg:#0f1117;--surface:#171a23;--surface-2:#1f2432;--border:#2a3042;"
        "--text:#e8ecf5;--muted:#94a0b8;--accent:#6c8cff;--accent-2:#4f6ef7;"
        "--ok:#22c55e;--warn:#f59e0b;--err:#ef4444;--radius:10px;"
        "--font:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'Noto Sans Thai',sans-serif;"
        "--mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"
        "}"
        "*{box-sizing:border-box}"
        "html,body{margin:0;padding:0;height:100%;overflow:hidden;background:var(--bg);color:var(--text);font-family:var(--font)}"
        "a,button,input,select{font:inherit;color:inherit}"
        ".hc-studio-shell{"
        "display:flex;flex-direction:column;"
        "height:calc(100vh - 40px - env(safe-area-inset-top,0px));"
        "height:calc(100dvh - 40px - env(safe-area-inset-top,0px));"
        "min-height:0;overflow:hidden;background:var(--bg)"
        "}"
        ".hc-studio-mobile-tabs{"
        "display:none;align-items:center;gap:6px;padding:6px 8px;"
        "background:var(--surface);border-bottom:1px solid var(--border);flex-shrink:0"
        "}"
        ".hc-studio-mobile-tab{"
        "flex:1 1 0;height:32px;padding:0 10px;border-radius:8px;"
        "border:1px solid var(--border);background:var(--surface-2);color:var(--muted-strong);"
        "font-size:13px;font-weight:500;cursor:pointer;"
        "display:inline-flex;align-items:center;justify-content:center;gap:6px;"
        "touch-action:manipulation;-webkit-tap-highlight-color:transparent"
        "}"
        ".hc-studio-mobile-tab.active{background:var(--chip-bg);border-color:var(--accent);color:var(--text-strong);font-weight:600}"
        ".hc-studio-tab-port{font-family:var(--mono);font-size:11px;padding:1px 6px;border-radius:999px;background:var(--chip-bg);color:var(--chip-text)}"
        ".hc-studio-tab-port:empty{display:none}"
        ".hc-studio-workspace{"
        "flex:1 1 auto;min-height:0;display:flex;flex-direction:row;"
        "position:relative;overflow:hidden"
        "}"
        ".hc-studio-workspace.is-resizing{user-select:none;-webkit-user-select:none;cursor:col-resize}"
        ".hc-studio-workspace.is-resizing iframe{pointer-events:none}"
        ".hc-studio-pane{min-width:0;min-height:0;height:100%;display:flex;flex-direction:column;overflow:hidden}"
        ".hc-studio-agent-pane{flex:0 0 var(--hc-split-pct,50%);width:var(--hc-split-pct,50%);background:var(--bg)}"
        ".hc-studio-preview-pane{flex:1 1 0;background:var(--bg)}"
        ".hc-studio-splitter{"
        "flex:0 0 8px;width:8px;background:var(--surface-2);"
        "border-left:1px solid var(--border);border-right:1px solid var(--border);"
        "cursor:col-resize;display:flex;align-items:center;justify-content:center;"
        "touch-action:none;user-select:none;-webkit-user-select:none;position:relative;z-index:5"
        "}"
        ".hc-studio-splitter-grip{width:2px;height:36px;border-radius:999px;background:var(--border);transition:background .12s,height .12s}"
        ".hc-studio-splitter:hover,.hc-studio-splitter:focus-visible,.hc-studio-workspace.is-resizing .hc-studio-splitter{"
        "background:var(--chip-bg);border-color:var(--accent);outline:none"
        "}"
        ".hc-studio-splitter:hover .hc-studio-splitter-grip,.hc-studio-splitter:focus-visible .hc-studio-splitter-grip,.hc-studio-workspace.is-resizing .hc-studio-splitter-grip{"
        "background:var(--accent);height:52px"
        "}"
        ".hc-studio-toolbar{"
        "min-height:40px;padding:5px 8px;background:var(--surface-2);border-bottom:1px solid var(--border);"
        "display:flex;align-items:center;gap:6px;flex-wrap:wrap;flex-shrink:0"
        "}"
        ".hc-studio-select{"
        "height:28px;min-width:148px;max-width:240px;padding:0 8px;border-radius:7px;"
        "border:1px solid var(--border);background:var(--input-bg);color:var(--text);"
        "font-size:12px;cursor:pointer;flex:0 1 200px"
        "}"
        ".hc-studio-select:focus{outline:none;border-color:var(--accent)}"
        ".hc-studio-path-form{flex:1 1 130px;min-width:110px;display:flex;align-items:center}"
        ".hc-studio-path-input{"
        "width:100%;height:28px;padding:0 9px;border-radius:7px;"
        "border:1px solid var(--border);background:var(--input-bg);color:var(--text);"
        "font-family:var(--mono);font-size:12px"
        "}"
        ".hc-studio-path-input:focus{outline:none;border-color:var(--accent)}"
        ".hc-studio-path-input:disabled{opacity:.55;cursor:not-allowed}"
        ".hc-btn{"
        "display:inline-flex;align-items:center;justify-content:center;gap:4px;"
        "height:28px;padding:0 9px;border-radius:7px;border:1px solid var(--border);"
        "background:var(--surface-2);color:var(--text);cursor:pointer;"
        "font-size:12px;font-weight:500;text-decoration:none;white-space:nowrap;flex-shrink:0;"
        "touch-action:manipulation;-webkit-tap-highlight-color:transparent"
        "}"
        ".hc-btn:hover{border-color:var(--accent);background:var(--hover)}"
        ".hc-btn:disabled,.hc-btn.is-disabled{opacity:.48;cursor:not-allowed;pointer-events:none}"
        ".hc-btn.primary{background:var(--accent-2);border-color:var(--accent);color:#fff;font-weight:600}"
        ".hc-btn.primary:hover{background:var(--accent)}"
        ".hc-btn.active{border-color:var(--accent);background:var(--chip-bg);color:var(--text-strong);font-weight:600}"
        ".hc-studio-vp-group{display:inline-flex;align-items:center;gap:3px;flex-shrink:0}"
        ".hc-studio-vp-dims{font-family:var(--mono);font-size:10.5px;opacity:.8}"
        ".hc-studio-actions{display:inline-flex;align-items:center;gap:5px;flex-shrink:0}"
        ".hc-studio-error-banner{"
        "padding:6px 10px;background:var(--err-soft-bg);border-bottom:1px solid var(--err-soft-border);"
        "color:var(--err-soft-text);font-size:12px;display:flex;align-items:center;justify-content:space-between;gap:8px;flex-shrink:0"
        "}"
        ".hc-studio-error-banner[hidden]{display:none}"
        ".hc-studio-stage{"
        "flex:1 1 auto;min-height:0;position:relative;overflow:hidden;"
        "display:flex;flex-direction:column;background:var(--bg)"
        "}"
        ".hc-studio-empty{"
        "flex:1 1 auto;display:flex;flex-direction:column;align-items:center;justify-content:center;"
        "text-align:center;padding:28px 20px;gap:12px;overflow:auto"
        "}"
        ".hc-studio-empty[hidden]{display:none}"
        ".hc-studio-empty-icon{font-size:34px;line-height:1}"
        ".hc-studio-empty-title{margin:0;font-size:16px;font-weight:600;color:var(--text-strong)}"
        ".hc-studio-empty-body{margin:0;max-width:440px;font-size:13px;line-height:1.55;color:var(--muted)}"
        ".hc-studio-empty-actions{display:flex;align-items:center;justify-content:center;gap:8px;flex-wrap:wrap;margin-top:4px}"
        ".hc-studio-frame-wrap{flex:1 1 auto;min-height:0;width:100%;height:100%;display:flex;flex-direction:column}"
        ".hc-studio-frame-wrap[hidden]{display:none}"
        ".hc-studio-mobile-badge{"
        "display:none;align-items:center;justify-content:center;padding:2px 10px;"
        "border-radius:999px;border:1px solid var(--border);background:var(--surface);"
        "font-family:var(--mono);font-size:11px;color:var(--muted);flex-shrink:0"
        "}"
        ".hc-studio-frame-shell{flex:1 1 auto;width:100%;height:100%;background:#fff;overflow:hidden}"
        ".hc-studio-shell[data-hc-viewport=\"mobile\"] .hc-studio-frame-wrap{"
        "overflow:auto;align-items:center;justify-content:flex-start;padding:14px 12px 20px;gap:8px;background:var(--bg)"
        "}"
        ".hc-studio-shell[data-hc-viewport=\"mobile\"] .hc-studio-mobile-badge{display:inline-flex}"
        ".hc-studio-shell[data-hc-viewport=\"mobile\"] .hc-studio-frame-shell{"
        f"flex:0 0 auto;width:{STUDIO_MOBILE_FRAME_WIDTH_PX}px;height:{STUDIO_MOBILE_FRAME_HEIGHT_PX}px;"
        "max-width:100%;border-radius:28px;border:8px solid var(--border);"
        "box-shadow:var(--shadow)"
        "}"
        ".hc-studio-iframe{width:100%;height:100%;border:0;display:block;background:var(--bg)}"
        ".hc-studio-preview-pane .hc-studio-iframe{background:#fff}"
        f"@media (max-width:{narrow_max}px){{"
        ".hc-studio-mobile-tabs{display:flex}"
        ".hc-studio-splitter{display:none}"
        ".hc-studio-agent-pane,.hc-studio-preview-pane{"
        "position:absolute;inset:0;width:100%!important;flex:none!important;height:100%"
        "}"
        ".hc-studio-shell[data-hc-studio-tab=\"agent\"] .hc-studio-agent-pane{"
        "visibility:visible;opacity:1;pointer-events:auto;z-index:2"
        "}"
        ".hc-studio-shell[data-hc-studio-tab=\"agent\"] .hc-studio-preview-pane{"
        "visibility:hidden;opacity:0;pointer-events:none;z-index:1"
        "}"
        ".hc-studio-shell[data-hc-studio-tab=\"preview\"] .hc-studio-preview-pane{"
        "visibility:visible;opacity:1;pointer-events:auto;z-index:2"
        "}"
        ".hc-studio-shell[data-hc-studio-tab=\"preview\"] .hc-studio-agent-pane{"
        "visibility:hidden;opacity:0;pointer-events:none;z-index:1"
        "}"
        ".hc-studio-select{max-width:none;flex:1 1 140px}"
        "}"
    )


def _studio_script(
    reserved_ports: frozenset[int] | None = None,
    *,
    browser_mode: str = BROWSER_MODE_REMOTE,
    browser_url: str | None = None,
) -> str:
    effective_reserved = (
        PREVIEW_RESERVED_PORTS
        if reserved_ports is None
        else frozenset(reserved_ports)
    )
    reserved_literal = json.dumps(sorted(effective_reserved))
    browser_enabled_literal = json.dumps(browser_mode == BROWSER_MODE_REMOTE)
    # The surface URL embeds the request Host; escape `<` so a hostile Host
    # header cannot close the script element.
    browser_url_literal = json.dumps(
        browser_url or f"http://127.0.0.1:{DEFAULT_BROWSER_HOST_PORT}/"
    ).replace("<", "\\u003c")
    return (
        "<script>\n"
        "(function () {\n"
        f'  var SPLIT_KEY = "{STUDIO_SPLIT_STORAGE_KEY}";\n'
        f"  var DEFAULT_RATIO = {STUDIO_DEFAULT_SPLIT_RATIO};\n"
        f"  var MIN_RATIO = {STUDIO_MIN_SPLIT_RATIO};\n"
        f"  var MAX_RATIO = {STUDIO_MAX_SPLIT_RATIO};\n"
        f"  var MOBILE_BREAKPOINT = {STUDIO_MOBILE_BREAKPOINT_PX};\n"
        f"  var RESERVED_PORTS = {reserved_literal};\n"
        f"  var BROWSER_ENABLED = {browser_enabled_literal};\n"
        f"  var BROWSER_SURFACE_URL = {browser_url_literal};\n"
        '  var shellEl = document.getElementById("hc-studio-shell");\n'
        '  var workspaceEl = document.getElementById("hc-studio-workspace");\n'
        '  var agentPane = document.getElementById("hc-studio-agent-pane");\n'
        '  var previewPane = document.getElementById("hc-studio-preview-pane");\n'
        '  var splitterEl = document.getElementById("hc-studio-splitter");\n'
        '  var claudeFrame = document.getElementById("hc-studio-claude-frame");\n'
        '  var previewFrame = document.getElementById("hc-studio-preview-frame");\n'
        '  var frameWrap = document.getElementById("hc-studio-frame-wrap");\n'
        '  var emptyEl = document.getElementById("hc-studio-empty");\n'
        '  var errorBanner = document.getElementById("hc-studio-error-banner");\n'
        '  var appSelect = document.getElementById("hc-studio-app-select");\n'
        '  var refreshBtn = document.getElementById("hc-studio-refresh-apps");\n'
        '  var emptyRefreshBtn = document.getElementById("hc-studio-empty-refresh");\n'
        '  var pathForm = document.getElementById("hc-studio-path-form");\n'
        '  var pathInput = document.getElementById("hc-studio-path-input");\n'
        '  var reloadBtn = document.getElementById("hc-studio-reload");\n'
        '  var vpDesktopBtn = document.getElementById("hc-studio-vp-desktop");\n'
        '  var vpMobileBtn = document.getElementById("hc-studio-vp-mobile");\n'
        '  var openPreviewLink = document.getElementById("hc-studio-open-preview");\n'
        '  var openDirectLink = document.getElementById("hc-studio-open-direct");\n'
        '  var openBrowserLink = document.getElementById("hc-studio-open-browser");\n'
        '  var tabAgentBtn = document.getElementById("hc-studio-tab-agent");\n'
        '  var tabPreviewBtn = document.getElementById("hc-studio-tab-preview");\n'
        '  var tabPortBadge = document.getElementById("hc-studio-tab-port");\n'
        "  if (!shellEl || !workspaceEl || !agentPane || !previewPane) return;\n"
        "\n"
        "  var appsList = [];\n"
        "  var appsLoading = false;\n"
        "  var appsFailed = false;\n"
        "  var appsReqSeq = 0;\n"
        "  var activePort = null;\n"
        "  var deepLinkPort = null;\n"
        '  var currentPath = "/";\n'
        '  var loadedPreviewUrl = "";\n'
        '  var viewportMode = "desktop";\n'
        '  var mobileTab = "agent";\n'
        "  var splitRatio = DEFAULT_RATIO;\n"
        "  var dragging = false;\n"
        "  var dragMode = null;\n"
        "\n"
        "  function t(key) {\n"
        '    if (window.HolyClauderI18n && typeof window.HolyClauderI18n.t === "function") {\n'
        "      return window.HolyClauderI18n.t(key);\n"
        "    }\n"
        "    return key;\n"
        "  }\n"
        "\n"
        "  function clampRatio(value) {\n"
        "    var num = Number(value);\n"
        "    if (!isFinite(num)) return DEFAULT_RATIO;\n"
        "    if (num < MIN_RATIO) num = MIN_RATIO;\n"
        "    if (num > MAX_RATIO) num = MAX_RATIO;\n"
        "    return Math.round(num * 10000) / 10000;\n"
        "  }\n"
        "\n"
        "  function isReservedPort(port) {\n"
        "    for (var i = 0; i < RESERVED_PORTS.length; i++) {\n"
        "      if (RESERVED_PORTS[i] === port) return true;\n"
        "    }\n"
        "    return false;\n"
        "  }\n"
        "\n"
        "  function parsePortValue(raw) {\n"
        "    if (raw === null || raw === undefined) return null;\n"
        "    var text = String(raw).trim();\n"
        "    if (!/^[1-9][0-9]{0,4}$/.test(text)) return null;\n"
        "    var port = parseInt(text, 10);\n"
        "    if (port < 1 || port > 65535 || isReservedPort(port)) return null;\n"
        "    return port;\n"
        "  }\n"
        "\n"
        "  function normalizePreviewPath(raw) {\n"
        '    if (raw === null || raw === undefined) return "/";\n'
        '    var text = String(raw).trim().replace(/[\\x00-\\x1f\\x7f]/g, "").replace(/\\\\/g, "/");\n'
        '    if (!text) return "/";\n'
        '    if (/^\\/\\//.test(text) || /^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(text)) return "/";\n'
        '    if (text.charAt(0) !== "/") text = "/" + text;\n'
        '    var qIdx = text.indexOf("?");\n'
        '    var hIdx = text.indexOf("#");\n'
        "    var splitIdx = -1;\n"
        "    if (qIdx !== -1 && hIdx !== -1) splitIdx = Math.min(qIdx, hIdx);\n"
        "    else if (qIdx !== -1) splitIdx = qIdx;\n"
        "    else if (hIdx !== -1) splitIdx = hIdx;\n"
        '    var pathPart = splitIdx === -1 ? text : text.slice(0, splitIdx);\n'
        '    var suffix = splitIdx === -1 ? "" : text.slice(splitIdx);\n'
        '    var hasTrailingSlash = pathPart.length > 1 && pathPart.charAt(pathPart.length - 1) === "/";\n'
        '    var parts = pathPart.split("/");\n'
        "    var stack = [];\n"
        "    for (var i = 0; i < parts.length; i++) {\n"
        "      var seg = parts[i];\n"
        '      if (!seg || seg === ".") continue;\n'
        '      if (seg === "..") {\n'
        "        if (stack.length > 0) stack.pop();\n"
        "      } else {\n"
        "        stack.push(seg);\n"
        "      }\n"
        "    }\n"
        '    var normalized = "/" + stack.join("/");\n'
        '    if (hasTrailingSlash && normalized !== "/") normalized += "/";\n'
        "    return normalized + suffix;\n"
        "  }\n"
        "\n"
        "  function findAppByPort(port) {\n"
        "    for (var i = 0; i < appsList.length; i++) {\n"
        "      if (appsList[i].port === port) return appsList[i];\n"
        "    }\n"
        "    return null;\n"
        "  }\n"
        "\n"
        "  function buildPreviewUrl(port, path) {\n"
        '    return "/preview/" + port + normalizePreviewPath(path);\n'
        "  }\n"
        "\n"
        "  function buildDirectUrl(app, port, path) {\n"
        '    var base = "http://127.0.0.1:" + port;\n'
        '    if (app && typeof app.direct_url === "string" && /^http:\\/\\/(?:127\\.0\\.0\\.1|\\[::1\\]):\\d+$/.test(app.direct_url)) {\n'
        "      base = app.direct_url;\n"
        "    }\n"
        "    var norm = normalizePreviewPath(path);\n"
        '    return norm === "/" ? base : base + norm;\n'
        "  }\n"
        "\n"
        "  function requestRemoteBrowser(port) {\n"
        '    if (!BROWSER_ENABLED || typeof window.fetch !== "function") return;\n'
        "    if (port === null) return;\n"
        "    try {\n"
        '      window.fetch("/api/browser/open", {\n'
        '        method: "POST",\n'
        '        credentials: "same-origin",\n'
        '        cache: "no-store",\n'
        '        headers: { "Content-Type": "application/json", "X-Requested-With": "holyclauder" },\n'
        "        body: JSON.stringify({ port: port })\n"
        '      }).catch(function () {});\n'
        "    } catch (e) {}\n"
        "  }\n"
        "\n"
        "  function refitClaudeFrame() {\n"
        "    try {\n"
        "      if (!claudeFrame || !claudeFrame.contentWindow) return;\n"
        '      if (typeof claudeFrame.contentWindow.dispatchEvent === "function" && typeof Event === "function") {\n'
        '        claudeFrame.contentWindow.dispatchEvent(new Event("resize"));\n'
        "      }\n"
        '      if (claudeFrame.contentWindow.term && typeof claudeFrame.contentWindow.term.fit === "function") {\n'
        "        claudeFrame.contentWindow.term.fit();\n"
        "      }\n"
        "    } catch (e) {}\n"
        "  }\n"
        "\n"
        "  function syncClaudeFrameLang(lang) {\n"
        "    try {\n"
        "      if (\n"
        "        claudeFrame &&\n"
        "        claudeFrame.contentWindow &&\n"
        "        claudeFrame.contentWindow.HolyClauderI18n &&\n"
        '        typeof claudeFrame.contentWindow.HolyClauderI18n.setLang === "function" &&\n'
        "        claudeFrame.contentWindow.HolyClauderI18n.getLang() !== lang\n"
        "      ) {\n"
        "        claudeFrame.contentWindow.HolyClauderI18n.setLang(lang, true);\n"
        "      }\n"
        "    } catch (e) {}\n"
        "  }\n"
        "\n"
        "  function isNarrowViewport() {\n"
        "    try {\n"
        '      if (window.matchMedia) return Boolean(window.matchMedia("(max-width: " + (MOBILE_BREAKPOINT - 1) + "px)").matches);\n'
        "    } catch (e) {}\n"
        '    if (typeof window.innerWidth === "number") return window.innerWidth < MOBILE_BREAKPOINT;\n'
        "    return false;\n"
        "  }\n"
        "\n"
        "  function applySplitRatio(ratio, persist) {\n"
        "    splitRatio = clampRatio(ratio);\n"
        '    var pct = (splitRatio * 100).toFixed(2) + "%";\n'
        "    if (workspaceEl.style && typeof workspaceEl.style.setProperty === \"function\") {\n"
        '      workspaceEl.style.setProperty("--hc-split-pct", pct);\n'
        "    }\n"
        "    if (agentPane.style) {\n"
        "      agentPane.style.flexBasis = pct;\n"
        "      agentPane.style.width = pct;\n"
        "    }\n"
        "    if (splitterEl) {\n"
        '      splitterEl.setAttribute("aria-valuenow", String(Math.round(splitRatio * 100)));\n'
        "    }\n"
        "    if (persist) {\n"
        "      try { localStorage.setItem(SPLIT_KEY, String(splitRatio)); } catch (e) {}\n"
        "    }\n"
        "  }\n"
        "\n"
        "  function readStoredSplitRatio() {\n"
        "    var raw = null;\n"
        "    try { raw = localStorage.getItem(SPLIT_KEY); } catch (e) {}\n"
        "    if (raw === null || raw === \"\") return DEFAULT_RATIO;\n"
        "    return clampRatio(parseFloat(raw));\n"
        "  }\n"
        "\n"
        "  function syncPaneAria() {\n"
        "    if (isNarrowViewport()) {\n"
        '      agentPane.setAttribute("aria-hidden", mobileTab === "agent" ? "false" : "true");\n'
        '      previewPane.setAttribute("aria-hidden", mobileTab === "preview" ? "false" : "true");\n'
        "    } else {\n"
        '      agentPane.setAttribute("aria-hidden", "false");\n'
        '      previewPane.setAttribute("aria-hidden", "false");\n'
        "    }\n"
        "  }\n"
        "\n"
        "  function setMobileTab(nextTab) {\n"
        '    mobileTab = nextTab === "preview" ? "preview" : "agent";\n'
        '    shellEl.setAttribute("data-hc-studio-tab", mobileTab);\n'
        "    if (tabAgentBtn) {\n"
        '      var isAgent = mobileTab === "agent";\n'
        '      tabAgentBtn.classList.toggle("active", isAgent);\n'
        '      tabAgentBtn.setAttribute("aria-selected", isAgent ? "true" : "false");\n'
        "    }\n"
        "    if (tabPreviewBtn) {\n"
        '      var isPreview = mobileTab === "preview";\n'
        '      tabPreviewBtn.classList.toggle("active", isPreview);\n'
        '      tabPreviewBtn.setAttribute("aria-selected", isPreview ? "true" : "false");\n'
        "    }\n"
        "    syncPaneAria();\n"
        '    if (mobileTab === "agent") refitClaudeFrame();\n'
        "  }\n"
        "\n"
        "  function setViewportMode(nextMode) {\n"
        '    viewportMode = nextMode === "mobile" ? "mobile" : "desktop";\n'
        '    shellEl.setAttribute("data-hc-viewport", viewportMode);\n'
        "    if (vpDesktopBtn) {\n"
        '      var isDesktop = viewportMode === "desktop";\n'
        '      vpDesktopBtn.classList.toggle("active", isDesktop);\n'
        '      vpDesktopBtn.setAttribute("aria-pressed", isDesktop ? "true" : "false");\n'
        "    }\n"
        "    if (vpMobileBtn) {\n"
        '      var isMobile = viewportMode === "mobile";\n'
        '      vpMobileBtn.classList.toggle("active", isMobile);\n'
        '      vpMobileBtn.setAttribute("aria-pressed", isMobile ? "true" : "false");\n'
        "    }\n"
        "  }\n"
        "\n"
        "  function syncUrlQuery(port) {\n"
        "    try {\n"
        '      if (!window.history || typeof window.history.replaceState !== "function" || !window.location) return;\n'
        '      var basePath = window.location.pathname || "/studio";\n'
        '      var nextUrl = port ? basePath + "?port=" + encodeURIComponent(String(port)) : basePath;\n'
        '      var currentUrl = basePath + (window.location.search || "");\n'
        "      if (currentUrl !== nextUrl) {\n"
        '        window.history.replaceState(null, "", nextUrl);\n'
        "      }\n"
        "    } catch (e) {}\n"
        "  }\n"
        "\n"
        "  function formatAppOptionLabel(app) {\n"
        '    var srcKey = app.source === "docker" ? "apps.sourceDocker" : "apps.sourceContainer";\n'
        '    var name = app.label || app.project || app.process || ("Port " + app.port);\n'
        '    return name + " (:" + app.port + " · " + t(srcKey) + ")";\n'
        "  }\n"
        "\n"
        "  function renderRefreshButton() {\n"
        '    var key = appsLoading ? "studio.refreshing" : "studio.refresh";\n'
        "    if (refreshBtn) {\n"
        "      refreshBtn.disabled = appsLoading;\n"
        '      var labelSpan = refreshBtn.querySelector("[data-i18n]");\n'
        "      if (labelSpan) {\n"
        '        labelSpan.setAttribute("data-i18n", key);\n'
        "        labelSpan.textContent = t(key);\n"
        "      }\n"
        "    }\n"
        "    if (emptyRefreshBtn) {\n"
        "      emptyRefreshBtn.disabled = appsLoading;\n"
        "    }\n"
        "  }\n"
        "\n"
        "  function renderErrorBanner() {\n"
        "    if (!errorBanner) return;\n"
        "    errorBanner.hidden = !appsFailed;\n"
        "  }\n"
        "\n"
        "  function renderAppSelect() {\n"
        "    if (!appSelect) return;\n"
        '    appSelect.textContent = "";\n'
        "    var hasActiveInList = false;\n"
        "    for (var i = 0; i < appsList.length; i++) {\n"
        "      var app = appsList[i];\n"
        '      var opt = document.createElement("option");\n'
        "      opt.value = String(app.port);\n"
        "      opt.textContent = formatAppOptionLabel(app);\n"
        "      if (activePort === app.port) {\n"
        "        opt.selected = true;\n"
        "        hasActiveInList = true;\n"
        "      }\n"
        "      appSelect.appendChild(opt);\n"
        "    }\n"
        "    if (activePort !== null && !hasActiveInList) {\n"
        '      var customOpt = document.createElement("option");\n'
        "      customOpt.value = String(activePort);\n"
        '      customOpt.textContent = t("studio.deepLinkOption").replace("{port}", String(activePort));\n'
        "      customOpt.selected = true;\n"
        "      appSelect.appendChild(customOpt);\n"
        "    }\n"
        "    if (appsList.length === 0 && activePort === null) {\n"
        '      var emptyOpt = document.createElement("option");\n'
        '      emptyOpt.value = "";\n'
        '      emptyOpt.textContent = t("studio.noAppsOption");\n'
        "      emptyOpt.disabled = true;\n"
        "      emptyOpt.selected = true;\n"
        "      appSelect.appendChild(emptyOpt);\n"
        "      appSelect.disabled = true;\n"
        '      appSelect.value = "";\n'
        "    } else {\n"
        "      appSelect.disabled = false;\n"
        '      appSelect.value = activePort !== null ? String(activePort) : "";\n'
        "    }\n"
        "  }\n"
        "\n"
        "  function updateToolbarLinksAndStage(forceNavigate) {\n"
        "    var hasPort = activePort !== null;\n"
        "    if (tabPortBadge) {\n"
        '      tabPortBadge.textContent = hasPort ? ":" + activePort : "";\n'
        "    }\n"
        "    if (pathInput) {\n"
        "      pathInput.disabled = !hasPort;\n"
        "      pathInput.value = currentPath;\n"
        "    }\n"
        "    if (reloadBtn) {\n"
        "      reloadBtn.disabled = !hasPort;\n"
        "    }\n"
        "    if (emptyEl) emptyEl.hidden = hasPort;\n"
        "    if (frameWrap) frameWrap.hidden = !hasPort;\n"
        "    if (!hasPort) {\n"
        "      if (openPreviewLink) {\n"
        '        openPreviewLink.setAttribute("href", "#");\n'
        '        openPreviewLink.classList.add("is-disabled");\n'
        '        openPreviewLink.setAttribute("aria-disabled", "true");\n'
        '        openPreviewLink.setAttribute("tabindex", "-1");\n'
        '        openPreviewLink.title = t("studio.openPreviewTitle");\n'
        "      }\n"
        "      if (openDirectLink) {\n"
        '        openDirectLink.setAttribute("href", "#");\n'
        '        openDirectLink.classList.add("is-disabled");\n'
        '        openDirectLink.setAttribute("aria-disabled", "true");\n'
        '        openDirectLink.setAttribute("tabindex", "-1");\n'
        '        openDirectLink.title = t("studio.openDirectTitle");\n'
        "      }\n"
        "      return;\n"
        "    }\n"
        "    var app = findAppByPort(activePort);\n"
        "    var previewUrl = buildPreviewUrl(activePort, currentPath);\n"
        "    var directUrl = buildDirectUrl(app, activePort, currentPath);\n"
        "    if (openPreviewLink) {\n"
        '      openPreviewLink.setAttribute("href", previewUrl);\n'
        '      openPreviewLink.classList.remove("is-disabled");\n'
        '      openPreviewLink.removeAttribute("aria-disabled");\n'
        '      openPreviewLink.removeAttribute("tabindex");\n'
        '      openPreviewLink.title = t("studio.openPreviewTitle") + " (" + previewUrl + ")";\n'
        "    }\n"
        "    if (openDirectLink) {\n"
        '      openDirectLink.setAttribute("href", directUrl);\n'
        '      openDirectLink.classList.remove("is-disabled");\n'
        '      openDirectLink.removeAttribute("aria-disabled");\n'
        '      openDirectLink.removeAttribute("tabindex");\n'
        '      openDirectLink.title = t("studio.openDirectTitle").replace("http://127.0.0.1:<port>", directUrl);\n'
        "    }\n"
        "    if (previewFrame && (forceNavigate || loadedPreviewUrl !== previewUrl)) {\n"
        "      loadedPreviewUrl = previewUrl;\n"
        '      previewFrame.setAttribute("src", previewUrl);\n'
        "    }\n"
        "  }\n"
        "\n"
        "  function selectPort(port, path, updateHistory) {\n"
        "    var validPort = parsePortValue(port);\n"
        "    activePort = validPort;\n"
        '    currentPath = normalizePreviewPath(path === undefined ? "/" : path);\n'
        "    if (updateHistory) syncUrlQuery(activePort);\n"
        "    renderAppSelect();\n"
        "    updateToolbarLinksAndStage(false);\n"
        "  }\n"
        "\n"
        "  function reloadPreview() {\n"
        "    if (activePort === null || !previewFrame) return;\n"
        "    if (pathInput) {\n"
        "      currentPath = normalizePreviewPath(pathInput.value);\n"
        "    }\n"
        "    var previewUrl = buildPreviewUrl(activePort, currentPath);\n"
        "    var sameUrl = loadedPreviewUrl === previewUrl;\n"
        "    updateToolbarLinksAndStage(!sameUrl);\n"
        "    if (!sameUrl) return;\n"
        "    try {\n"
        "      if (\n"
        "        previewFrame.contentWindow &&\n"
        "        previewFrame.contentWindow.location &&\n"
        '        typeof previewFrame.contentWindow.location.reload === "function"\n'
        "      ) {\n"
        "        previewFrame.contentWindow.location.reload();\n"
        "        return;\n"
        "      }\n"
        "    } catch (e) {}\n"
        '    previewFrame.setAttribute("src", previewUrl);\n'
        "  }\n"
        "\n"
        "  function sanitizeAppsPayload(payload) {\n"
        "    var raw = payload && Array.isArray(payload.apps) ? payload.apps : [];\n"
        "    var out = [];\n"
        "    var seen = {};\n"
        "    for (var i = 0; i < raw.length; i++) {\n"
        "      var item = raw[i];\n"
        "      if (!item || typeof item !== \"object\") continue;\n"
        "      var port = parsePortValue(item.port);\n"
        "      if (port === null || seen[port]) continue;\n"
        "      seen[port] = true;\n"
        "      out.push({\n"
        "        port: port,\n"
        '        source: item.source === "docker" ? "docker" : "container",\n'
        '        label: typeof item.label === "string" ? item.label : "",\n'
        '        project: typeof item.project === "string" ? item.project : "",\n'
        '        process: typeof item.process === "string" ? item.process : "",\n'
        '        direct_url: typeof item.direct_url === "string" ? item.direct_url : ""\n'
        "      });\n"
        "    }\n"
        "    return out;\n"
        "  }\n"
        "\n"
        "  function loadApps(forceRefresh) {\n"
        '    if (typeof window.fetch !== "function") return;\n'
        "    var seq = ++appsReqSeq;\n"
        "    appsLoading = true;\n"
        "    renderRefreshButton();\n"
        '    var url = forceRefresh ? "/api/apps?refresh=1" : "/api/apps";\n'
        '    window.fetch(url, { credentials: "same-origin", cache: "no-store" })\n'
        "      .then(function (resp) {\n"
        '        if (!resp || !resp.ok) throw new Error("apps_http_error");\n'
        "        return resp.json();\n"
        "      })\n"
        "      .then(function (payload) {\n"
        "        if (seq !== appsReqSeq) return;\n"
        "        appsLoading = false;\n"
        "        appsFailed = false;\n"
        "        appsList = sanitizeAppsPayload(payload);\n"
        "        renderRefreshButton();\n"
        "        renderErrorBanner();\n"
        "        if (activePort === null && appsList.length > 0) {\n"
        '          selectPort(appsList[0].port, "/", true);\n'
        "          return;\n"
        "        }\n"
        "        if (activePort !== null && !findAppByPort(activePort) && activePort !== deepLinkPort) {\n"
        "          if (appsList.length > 0) {\n"
        '            selectPort(appsList[0].port, "/", true);\n'
        "            return;\n"
        "          }\n"
        "          activePort = null;\n"
        '          currentPath = "/";\n'
        '          loadedPreviewUrl = "";\n'
        "          syncUrlQuery(null);\n"
        "        }\n"
        "        renderAppSelect();\n"
        "        updateToolbarLinksAndStage(false);\n"
        "      })\n"
        "      .catch(function () {\n"
        "        if (seq !== appsReqSeq) return;\n"
        "        appsLoading = false;\n"
        "        appsFailed = true;\n"
        "        renderRefreshButton();\n"
        "        renderErrorBanner();\n"
        "        renderAppSelect();\n"
        "      });\n"
        "  }\n"
        "\n"
        "  function updateRatioFromClientX(clientX) {\n"
        '    if (!workspaceEl || typeof workspaceEl.getBoundingClientRect !== "function") return;\n'
        "    var rect = workspaceEl.getBoundingClientRect();\n"
        "    if (!rect || !rect.width || rect.width <= 0) return;\n"
        "    var nextRatio = (clientX - rect.left) / rect.width;\n"
        "    applySplitRatio(nextRatio, false);\n"
        "  }\n"
        "\n"
        "  function startDrag(mode, ev) {\n"
        "    if (dragging) return;\n"
        '    if (ev && typeof ev.button === "number" && ev.button !== 0) return;\n'
        '    if (ev && typeof ev.preventDefault === "function") ev.preventDefault();\n'
        "    dragging = true;\n"
        "    dragMode = mode;\n"
        '    workspaceEl.classList.add("is-resizing");\n'
        '    if (splitterEl && ev && typeof ev.pointerId === "number" && typeof splitterEl.setPointerCapture === "function") {\n'
        "      try { splitterEl.setPointerCapture(ev.pointerId); } catch (e) {}\n"
        "    }\n"
        '    if (ev && typeof ev.clientX === "number") updateRatioFromClientX(ev.clientX);\n'
        "  }\n"
        "\n"
        "  function endDrag() {\n"
        "    if (!dragging) return;\n"
        "    dragging = false;\n"
        "    dragMode = null;\n"
        '    workspaceEl.classList.remove("is-resizing");\n'
        "    applySplitRatio(splitRatio, true);\n"
        "    refitClaudeFrame();\n"
        "  }\n"
        "\n"
        "  if (splitterEl) {\n"
        '    splitterEl.addEventListener("pointerdown", function (ev) { startDrag("pointer", ev); });\n'
        '    splitterEl.addEventListener("mousedown", function (ev) { startDrag("mouse", ev); });\n'
        '    splitterEl.addEventListener("dblclick", function () {\n'
        "      applySplitRatio(DEFAULT_RATIO, true);\n"
        "      refitClaudeFrame();\n"
        "    });\n"
        '    splitterEl.addEventListener("keydown", function (ev) {\n'
        "      if (!ev) return;\n"
        "      var step = ev.shiftKey ? 0.05 : 0.02;\n"
        '      if (ev.key === "ArrowLeft") {\n'
        '        if (typeof ev.preventDefault === "function") ev.preventDefault();\n'
        "        applySplitRatio(splitRatio - step, true);\n"
        "        refitClaudeFrame();\n"
        '      } else if (ev.key === "ArrowRight") {\n'
        '        if (typeof ev.preventDefault === "function") ev.preventDefault();\n'
        "        applySplitRatio(splitRatio + step, true);\n"
        "        refitClaudeFrame();\n"
        '      } else if (ev.key === "Home") {\n'
        '        if (typeof ev.preventDefault === "function") ev.preventDefault();\n'
        "        applySplitRatio(MIN_RATIO, true);\n"
        "        refitClaudeFrame();\n"
        '      } else if (ev.key === "End") {\n'
        '        if (typeof ev.preventDefault === "function") ev.preventDefault();\n'
        "        applySplitRatio(MAX_RATIO, true);\n"
        "        refitClaudeFrame();\n"
        '      } else if (ev.key === "Enter") {\n'
        '        if (typeof ev.preventDefault === "function") ev.preventDefault();\n'
        "        applySplitRatio(DEFAULT_RATIO, true);\n"
        "        refitClaudeFrame();\n"
        "      }\n"
        "    });\n"
        "  }\n"
        '  window.addEventListener("pointermove", function (ev) {\n'
        '    if (!dragging || dragMode !== "pointer") return;\n'
        '    if (ev && typeof ev.clientX === "number") updateRatioFromClientX(ev.clientX);\n'
        "  });\n"
        '  window.addEventListener("pointerup", function () { if (dragMode === "pointer") endDrag(); });\n'
        '  window.addEventListener("pointercancel", function () { if (dragMode === "pointer") endDrag(); });\n'
        '  window.addEventListener("mousemove", function (ev) {\n'
        '    if (!dragging || dragMode !== "mouse") return;\n'
        '    if (ev && typeof ev.clientX === "number") updateRatioFromClientX(ev.clientX);\n'
        "  });\n"
        '  window.addEventListener("mouseup", function () { if (dragMode === "mouse") endDrag(); });\n'
        '  window.addEventListener("resize", syncPaneAria);\n'
        "\n"
        "  if (appSelect) {\n"
        '    appSelect.addEventListener("change", function () {\n'
        "      var nextPort = parsePortValue(appSelect.value);\n"
        "      if (nextPort === null) return;\n"
        "      deepLinkPort = nextPort;\n"
        '      selectPort(nextPort, "/", true);\n'
        "    });\n"
        "  }\n"
        "  if (refreshBtn) {\n"
        '    refreshBtn.addEventListener("click", function () { loadApps(true); });\n'
        "  }\n"
        "  if (emptyRefreshBtn) {\n"
        '    emptyRefreshBtn.addEventListener("click", function () { loadApps(true); });\n'
        "  }\n"
        "  if (pathForm) {\n"
        '    pathForm.addEventListener("submit", function (ev) {\n'
        '      if (ev && typeof ev.preventDefault === "function") ev.preventDefault();\n'
        "      if (activePort === null || !pathInput) return;\n"
        "      currentPath = normalizePreviewPath(pathInput.value);\n"
        "      if (loadedPreviewUrl === buildPreviewUrl(activePort, currentPath)) {\n"
        "        reloadPreview();\n"
        "      } else {\n"
        "        updateToolbarLinksAndStage(true);\n"
        "      }\n"
        "    });\n"
        "  }\n"
        "  if (reloadBtn) {\n"
        '    reloadBtn.addEventListener("click", reloadPreview);\n'
        "  }\n"
        "  if (vpDesktopBtn) {\n"
        '    vpDesktopBtn.addEventListener("click", function () { setViewportMode("desktop"); });\n'
        "  }\n"
        "  if (vpMobileBtn) {\n"
        '    vpMobileBtn.addEventListener("click", function () { setViewportMode("mobile"); });\n'
        "  }\n"
        "  if (tabAgentBtn) {\n"
        '    tabAgentBtn.addEventListener("click", function () { setMobileTab("agent"); });\n'
        "  }\n"
        "  if (tabPreviewBtn) {\n"
        '    tabPreviewBtn.addEventListener("click", function () { setMobileTab("preview"); });\n'
        "  }\n"
        "  function guardDisabledLink(ev, linkEl) {\n"
        '    if (linkEl && linkEl.getAttribute("aria-disabled") === "true" && ev && typeof ev.preventDefault === "function") {\n'
        "      ev.preventDefault();\n"
        "    }\n"
        "  }\n"
        "  if (openPreviewLink) {\n"
        '    openPreviewLink.addEventListener("click", function (ev) { guardDisabledLink(ev, openPreviewLink); });\n'
        "  }\n"
        "  if (openDirectLink) {\n"
        '    openDirectLink.addEventListener("click", function (ev) { guardDisabledLink(ev, openDirectLink); });\n'
        "  }\n"
        "  if (openBrowserLink && openBrowserLink.tagName === \"A\") {\n"
        '    openBrowserLink.addEventListener("click", function () {\n'
        "      requestRemoteBrowser(activePort);\n"
        "    });\n"
        "  }\n"
        "  if (previewFrame) {\n"
        '    previewFrame.addEventListener("load", function () {\n'
        "      if (activePort === null) return;\n"
        "      try {\n"
        "        var loc = previewFrame.contentWindow && previewFrame.contentWindow.location;\n"
        '        if (!loc || typeof loc.pathname !== "string") return;\n'
        '        var prefix = "/preview/" + activePort;\n'
        "        if (loc.pathname === prefix || loc.pathname.indexOf(prefix + \"/\") === 0) {\n"
        '          var subPath = loc.pathname.slice(prefix.length) || "/";\n'
        '          var fullSub = normalizePreviewPath(subPath + (loc.search || "") + (loc.hash || ""));\n'
        "          currentPath = fullSub;\n"
        "          loadedPreviewUrl = buildPreviewUrl(activePort, currentPath);\n"
        "          if (pathInput) pathInput.value = currentPath;\n"
        "          updateToolbarLinksAndStage(false);\n"
        "        }\n"
        "      } catch (e) {}\n"
        "    });\n"
        "  }\n"
        "  if (claudeFrame) {\n"
        '    claudeFrame.addEventListener("load", function () {\n'
        '      if (window.HolyClauderI18n && typeof window.HolyClauderI18n.getLang === "function") {\n'
        "        syncClaudeFrameLang(window.HolyClauderI18n.getLang());\n"
        "      }\n"
        "      refitClaudeFrame();\n"
        "    });\n"
        "  }\n"
        '  if (window.HolyClauderI18n && typeof window.HolyClauderI18n.subscribe === "function") {\n'
        "    window.HolyClauderI18n.subscribe(function (lang) {\n"
        "      renderRefreshButton();\n"
        "      renderAppSelect();\n"
        "      updateToolbarLinksAndStage(false);\n"
        "      syncClaudeFrameLang(lang);\n"
        "    });\n"
        "  }\n"
        "\n"
        "  function readInitialParams() {\n"
        "    var port = null;\n"
        '    var path = "/";\n'
        "    try {\n"
        '      var search = (window.location && window.location.search) || "";\n'
        '      if (typeof URLSearchParams === "function") {\n'
        "        var params = new URLSearchParams(search);\n"
        '        port = parsePortValue(params.get("port"));\n'
        '        if (params.get("path")) path = normalizePreviewPath(params.get("path"));\n'
        "      }\n"
        "    } catch (e) {}\n"
        "    return { port: port, path: path };\n"
        "  }\n"
        "\n"
        "  applySplitRatio(readStoredSplitRatio(), false);\n"
        '  setViewportMode("desktop");\n'
        '  setMobileTab("agent");\n'
        "  var initial = readInitialParams();\n"
        "  if (initial.port !== null) {\n"
        "    deepLinkPort = initial.port;\n"
        "    selectPort(initial.port, initial.path, false);\n"
        "  } else {\n"
        "    renderAppSelect();\n"
        "    updateToolbarLinksAndStage(false);\n"
        "  }\n"
        "  renderRefreshButton();\n"
        "  renderErrorBanner();\n"
        "  loadApps(false);\n"
        "})();\n"
        "</script>"
    )


def agent_iframe_src(agent_cwd: str | None) -> str:
    """Return the ``/claude`` iframe URL for a selected app's agent directory.

    ``None`` and the workspace root keep the default ``/claude/`` (the
    ``claude`` tmux session at ``/workspace``). Any other absolute directory
    under ``/workspace/`` becomes ``/claude/?arg=<container path>`` with the
    path embedded raw because the shipped ttyd does not URL-decode URL
    arguments. Paths outside ``/workspace`` (for example ``/etc/passwd``) and
    paths whose segments contain unsafe characters (for example spaces or
    URL/HTML structural characters such as ``&``, ``#``, ``?``, and ``%``)
    safely fall back to ``/claude/``; the launcher also validates containment
    and existence at runtime.
    """
    if not isinstance(agent_cwd, str) or not agent_cwd:
        return "/claude/"
    path = agent_cwd.rstrip("/") or "/"
    if path == STUDIO_DEFAULT_AGENT_DIR:
        return "/claude/"
    # Defense in depth: the renderer only ever points the agent at the
    # workspace or a descendant, even though the launcher independently
    # enforces the same containment check.
    if not path.startswith(STUDIO_DEFAULT_AGENT_DIR + "/"):
        return "/claude/"
    segments = path[1:].split("/")
    if any(
        segment in ("", ".", "..") or not _SAFE_AGENT_SEGMENT.match(segment)
        for segment in segments
    ):
        return "/claude/"
    return "/claude/?arg=" + path


def render_studio_html(
    lang: str = DEFAULT_LANG,
    *,
    reserved_ports: frozenset[int] | None = None,
    browser_url: str | None = None,
    browser_mode: str = "remote",
    agent_cwd: str | None = None,
) -> str:
    """Render the authenticated /studio split-screen Agent and Preview page.

    ``reserved_ports`` carries the configured browser-stack and listener ports
    so the app selector refuses them even when ``HOLYCLAUDER_BROWSER_*`` ports
    are overridden. ``browser_url`` is derived by the router from the current
    request host plus the published browser port. ``browser_mode`` is the
    resolved router mode: ``remote`` renders the Open remote browser action,
    ``local`` omits it (the browser lives on the Docker host), and ``off``
    renders the existing disabled placeholder. ``agent_cwd``
    is the detected app's container project directory; the agent iframe is
    fixed to it for this page load and is never re-pointed when the preview
    selector changes.
    """
    t = lambda key: escape(translate(key, lang))
    ta = lambda key: escape(translate(key, lang), quote=True)
    tr = lambda key: translate(key, lang)
    effective_browser_url = (
        browser_url or f"http://127.0.0.1:{DEFAULT_BROWSER_HOST_PORT}/"
    )
    if browser_mode == BROWSER_MODE_LOCAL:
        browser_action_html = ""
    elif browser_mode == BROWSER_MODE_OFF:
        browser_action_html = (
            '<span id="hc-studio-open-browser" class="hc-btn is-disabled" '
            'data-hc-browser-state="disabled" aria-disabled="true" '
            f'title="{ta("browser.disabledTitle")}" '
            'data-i18n-title="browser.disabledTitle">'
            f'<span aria-hidden="true">🌐</span> '
            f'<span data-i18n="browser.disabled">{t("browser.disabled")}</span>'
            "</span>\n"
        )
    else:
        browser_action_html = (
            '<a id="hc-studio-open-browser" class="hc-btn" '
            'data-hc-action="open-browser" '
            f'href="{escape(effective_browser_url, quote=True)}" '
            'target="_blank" rel="noopener noreferrer" '
            f'title="{ta("studio.openBrowserTitle")}" '
            'data-i18n-title="studio.openBrowserTitle">'
            f'<span aria-hidden="true">🌐</span> '
            f'<span data-i18n="studio.openBrowser">{t("studio.openBrowser")}</span>'
            '<span aria-hidden="true"> ↗</span>'
            "</a>\n"
        )

    bar_html = render_mission_control_bar(active_tab="studio", lang=lang)
    i18n_script = render_i18n_script()
    css = mission_control_css(terminal_mode=False) + _studio_css()
    script = _studio_script(
        reserved_ports,
        browser_mode=browser_mode,
        browser_url=effective_browser_url,
    )
    agent_src = escape(agent_iframe_src(agent_cwd), quote=True)
    dims_label = f"{STUDIO_MOBILE_FRAME_WIDTH_PX}×{STUDIO_MOBILE_FRAME_HEIGHT_PX}"
    dims_spaced = f"{STUDIO_MOBILE_FRAME_WIDTH_PX} × {STUDIO_MOBILE_FRAME_HEIGHT_PX}"

    return (
        "<!doctype html>\n"
        f'<html lang="{escape(lang, quote=True)}" data-hc-lang="{escape(lang, quote=True)}" '
        'data-i18n-page-title="page.studioTitle">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">\n'
        f"<title>{t('page.studioTitle')}</title>\n"
        f"{render_theme_bootstrap_script()}\n"
        f"<style>{css}</style>\n"
        "</head>\n"
        "<body>\n"
        f"{bar_html}\n"
        f'<main class="{STUDIO_PAGE_MARKER} hc-studio-shell" id="hc-studio-shell" '
        'data-hc-studio-tab="agent" data-hc-viewport="desktop">\n'
        '  <div class="hc-studio-mobile-tabs" id="hc-studio-mobile-tabs" role="tablist" '
        f'aria-label="{ta("studio.mobileTabsAria")}" data-i18n-aria-label="studio.mobileTabsAria">\n'
        '    <button type="button" id="hc-studio-tab-agent" class="hc-studio-mobile-tab active" '
        'role="tab" aria-selected="true" aria-controls="hc-studio-agent-pane" data-hc-studio-tab="agent">'
        f'<span aria-hidden="true">🤖</span><span data-i18n="studio.tabAgent">{t("studio.tabAgent")}</span>'
        "</button>\n"
        '    <button type="button" id="hc-studio-tab-preview" class="hc-studio-mobile-tab" '
        'role="tab" aria-selected="false" aria-controls="hc-studio-preview-pane" data-hc-studio-tab="preview">'
        f'<span aria-hidden="true">🌐</span><span data-i18n="studio.tabPreview">{t("studio.tabPreview")}</span>'
        '<span class="hc-studio-tab-port" id="hc-studio-tab-port"></span>'
        "</button>\n"
        "  </div>\n"
        '  <div class="hc-studio-workspace" id="hc-studio-workspace">\n'
        '    <section class="hc-studio-pane hc-studio-agent-pane" id="hc-studio-agent-pane" '
        f'aria-label="{ta("studio.agentPaneAria")}" data-i18n-aria-label="studio.agentPaneAria">\n'
        '      <iframe id="hc-studio-claude-frame" class="hc-studio-iframe" '
        f'src="{agent_src}" '
        f'title="{ta("studio.agentFrameTitle")}" data-i18n-title="studio.agentFrameTitle" '
        'allow="clipboard-read; clipboard-write"></iframe>\n'
        "    </section>\n"
        '    <div class="hc-studio-splitter" id="hc-studio-splitter" role="separator" '
        'aria-orientation="vertical" aria-valuemin="20" aria-valuemax="80" aria-valuenow="50" '
        f'tabindex="0" aria-label="{ta("studio.splitterAria")}" data-i18n-aria-label="studio.splitterAria">'
        '<span class="hc-studio-splitter-grip" aria-hidden="true"></span>'
        "</div>\n"
        '    <section class="hc-studio-pane hc-studio-preview-pane" id="hc-studio-preview-pane" '
        f'aria-label="{ta("studio.previewPaneAria")}" data-i18n-aria-label="studio.previewPaneAria">\n'
        '      <div class="hc-studio-toolbar" id="hc-studio-toolbar">\n'
        '        <select id="hc-studio-app-select" class="hc-studio-select" '
        f'aria-label="{ta("studio.selectAppAria")}" data-i18n-aria-label="studio.selectAppAria">'
        f'<option value="" disabled selected>{t("studio.noAppsOption")}</option>'
        "</select>\n"
        '        <button type="button" id="hc-studio-refresh-apps" class="hc-btn" '
        f'title="{ta("studio.refreshTitle")}" data-i18n-title="studio.refreshTitle">'
        f'<span aria-hidden="true">↻</span><span data-i18n="studio.refresh">{t("studio.refresh")}</span>'
        "</button>\n"
        '        <form id="hc-studio-path-form" class="hc-studio-path-form">\n'
        '          <input type="text" id="hc-studio-path-input" class="hc-studio-path-input" value="/" '
        f'placeholder="{ta("studio.pathPlaceholder")}" data-i18n-placeholder="studio.pathPlaceholder" '
        f'aria-label="{ta("studio.pathAria")}" data-i18n-aria-label="studio.pathAria" '
        'spellcheck="false" autocomplete="off">\n'
        "        </form>\n"
        '        <button type="button" id="hc-studio-reload" class="hc-btn" '
        f'title="{ta("studio.reloadTitle")}" data-i18n-title="studio.reloadTitle" disabled>'
        f'<span aria-hidden="true">⟳</span><span data-i18n="studio.reload">{t("studio.reload")}</span>'
        "</button>\n"
        '        <div class="hc-studio-vp-group" role="group" '
        f'aria-label="{ta("studio.viewportAria")}" data-i18n-aria-label="studio.viewportAria">\n'
        '          <button type="button" id="hc-studio-vp-desktop" class="hc-btn active" '
        'aria-pressed="true" data-hc-vp="desktop" '
        f'title="{ta("studio.viewportDesktopTitle")}" data-i18n-title="studio.viewportDesktopTitle">'
        f'<span aria-hidden="true">🖥</span><span data-i18n="studio.viewportDesktop">{t("studio.viewportDesktop")}</span>'
        "</button>\n"
        '          <button type="button" id="hc-studio-vp-mobile" class="hc-btn" '
        'aria-pressed="false" data-hc-vp="mobile" '
        f'title="{ta("studio.viewportMobileTitle")}" data-i18n-title="studio.viewportMobileTitle">'
        f'<span aria-hidden="true">📱</span><span data-i18n="studio.viewportMobile">{t("studio.viewportMobile")}</span>'
        f' <span class="hc-studio-vp-dims">{dims_label}</span>'
        "</button>\n"
        "        </div>\n"
        '        <div class="hc-studio-actions">\n'
        '          <a id="hc-studio-open-preview" class="hc-btn is-disabled" href="#" '
        'target="_blank" rel="noopener noreferrer" aria-disabled="true" '
        f'title="{ta("studio.openPreviewTitle")}" data-i18n-title="studio.openPreviewTitle">'
        f'<span data-i18n="studio.openPreview">{t("studio.openPreview")}</span>'
        '<span aria-hidden="true">↗</span>'
        "</a>\n"
        '          <a id="hc-studio-open-direct" class="hc-btn is-disabled" href="#" '
        'target="_blank" rel="noopener noreferrer" aria-disabled="true" '
        f'title="{ta("studio.openDirectTitle")}" data-i18n-title="studio.openDirectTitle">'
        f'<span data-i18n="studio.openDirect">{t("studio.openDirect")}</span>'
        '<span aria-hidden="true">↗</span>'
        "</a>\n"
        f"{'          ' + browser_action_html if browser_action_html else ''}"
        "        </div>\n"
        "      </div>\n"
        '      <div class="hc-studio-error-banner" id="hc-studio-error-banner" role="alert" hidden>'
        f'<span data-i18n="studio.loadError">{t("studio.loadError")}</span>'
        "</div>\n"
        '      <div class="hc-studio-stage" id="hc-studio-stage">\n'
        '        <div class="hc-studio-empty" id="hc-studio-empty">\n'
        '          <div class="hc-studio-empty-icon" aria-hidden="true">◫</div>\n'
        f'          <h2 class="hc-studio-empty-title" data-i18n="studio.emptyTitle">{t("studio.emptyTitle")}</h2>\n'
        f'          <p class="hc-studio-empty-body" data-i18n="studio.emptyBody">{t("studio.emptyBody")}</p>\n'
        '          <div class="hc-studio-empty-actions">\n'
        '            <button type="button" id="hc-studio-empty-refresh" class="hc-btn primary">'
        f'<span aria-hidden="true">↻</span><span data-i18n="studio.emptyRefresh">{t("studio.emptyRefresh")}</span>'
        "</button>\n"
        '            <a class="hc-btn" href="/">'
        f'<span aria-hidden="true">⚡</span><span data-i18n="studio.emptyDashboard">{t("studio.emptyDashboard")}</span>'
        "</a>\n"
        "          </div>\n"
        "        </div>\n"
        '        <div class="hc-studio-frame-wrap" id="hc-studio-frame-wrap" hidden>\n'
        f'          <div class="hc-studio-mobile-badge" id="hc-studio-mobile-badge" aria-hidden="true">{dims_spaced}</div>\n'
        '          <div class="hc-studio-frame-shell" id="hc-studio-frame-shell">\n'
        '            <iframe id="hc-studio-preview-frame" class="hc-studio-iframe" '
        f'title="{ta("studio.previewFrameTitle")}" data-i18n-title="studio.previewFrameTitle"></iframe>\n'
        "          </div>\n"
        "        </div>\n"
        "      </div>\n"
        "    </section>\n"
        "  </div>\n"
        "</main>\n"
        f"{i18n_script}\n"
        f"{script}\n"
        "</body>\n"
        "</html>\n"
    )
