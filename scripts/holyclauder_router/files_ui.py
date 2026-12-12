"""Authenticated /files browser & plain-text / masked .env editor HTML renderer."""
from __future__ import annotations

from html import escape

from .chrome import (
    mission_control_css,
    render_i18n_script,
    render_mission_control_bar,
    render_theme_bootstrap_script,
)
from .i18n import DEFAULT_LANG, translate

FILES_PAGE_MARKER = "hc-files-page"


def _files_css() -> str:
    return (
        ":root{"
        "--bg:#0f1117;--surface:#171a23;--surface-2:#1f2432;--border:#2a3042;"
        "--text:#e8ecf5;--muted:#94a0b8;--accent:#6c8cff;--accent-2:#4f6ef7;"
        "--ok:#22c55e;--warn:#f59e0b;--err:#ef4444;--radius:10px;"
        "--font:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'Noto Sans Thai',sans-serif;"
        "--mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"
        "}"
        "*{box-sizing:border-box}"
        "html,body{margin:0;padding:0;min-height:100%;background:var(--bg);color:var(--text);font-family:var(--font)}"
        "a,button,input,textarea{font:inherit;color:inherit}"
        ".hc-files-main{"
        "max-width:1360px;width:100%;margin:0 auto;"
        "padding:14px 14px 28px;display:flex;flex-direction:column;gap:12px"
        "}"
        ".hc-files-head{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}"
        ".hc-files-head-copy{min-width:0}"
        ".hc-files-title{margin:0;font-size:18px;font-weight:600;display:flex;align-items:center;gap:8px}"
        ".hc-files-sub{margin:2px 0 0;font-size:12px;color:var(--muted)}"
        ".hc-files-status{min-height:20px;font-size:12px;display:flex;align-items:center;gap:8px}"
        ".hc-files-status-pill{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:999px;border:1px solid var(--border);background:var(--surface-2);font-size:12px}"
        ".hc-files-status-pill.ok{border-color:var(--ok-soft-border);background:var(--ok-soft-bg);color:var(--ok-soft-text)}"
        ".hc-files-status-pill.err{border-color:var(--err-soft-border);background:var(--err-soft-bg);color:var(--err-soft-text)}"
        ".hc-files-status-pill.warn{border-color:var(--warn-soft-border);background:var(--warn-soft-bg);color:var(--warn-soft-text)}"
        ".hc-files-status-pill[hidden]{display:none}"
        ".hc-btn{"
        "display:inline-flex;align-items:center;justify-content:center;gap:5px;"
        "padding:7px 12px;border-radius:8px;border:1px solid var(--border);"
        "background:var(--surface-2);color:var(--text);cursor:pointer;"
        "font-size:12px;font-weight:500;text-decoration:none;white-space:nowrap;"
        "touch-action:manipulation;-webkit-tap-highlight-color:transparent"
        "}"
        ".hc-btn:hover{border-color:var(--accent);background:var(--hover)}"
        ".hc-btn:disabled{opacity:.5;cursor:not-allowed}"
        ".hc-btn.primary{background:var(--accent-2);border-color:var(--accent);color:#fff;font-weight:600}"
        ".hc-btn.primary:hover{background:var(--accent)}"
        ".hc-btn.warn{background:var(--warn-soft-bg);border-color:var(--warn-soft-border);color:var(--warn-soft-text);font-weight:600}"
        ".hc-btn.warn:hover{background:var(--warn-soft-bg);border-color:var(--warn)}"
        ".hc-btn.danger{background:var(--err-soft-bg);border-color:var(--err-soft-border);color:var(--err-soft-text)}"
        ".hc-btn.danger:hover{background:var(--err-soft-bg);border-color:var(--err)}"
        ".hc-btn.active{border-color:var(--accent);background:var(--chip-bg);color:var(--text-strong)}"
        ".hc-btn.sm{padding:4px 9px;font-size:12px}"
        ".hc-btn.xs{padding:3px 7px;font-size:11px;border-radius:6px}"
        ".hc-files-layout{display:grid;grid-template-columns:minmax(310px,460px) minmax(0,1fr);gap:14px;align-items:start}"
        ".hc-panel{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);overflow:hidden;position:relative}"
        ".hc-panel.is-drop-active{border-color:var(--accent);box-shadow:0 0 0 2px var(--chip-border)}"
        ".hc-pane-head{padding:10px 12px;border-bottom:1px solid var(--border);background:var(--surface-2);display:flex;flex-direction:column;gap:8px}"
        ".hc-crumbs-row{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}"
        ".hc-crumbs{display:flex;align-items:center;gap:4px;flex-wrap:wrap;min-width:0;font-family:var(--mono);font-size:12px}"
        ".hc-crumb-btn{background:transparent;border:1px solid transparent;border-radius:6px;padding:2px 6px;color:var(--muted-strong);cursor:pointer}"
        ".hc-crumb-btn:hover{background:var(--surface-2);border-color:var(--border);color:var(--text-strong)}"
        ".hc-crumb-sep{color:var(--muted)}"
        ".hc-toolbar{display:flex;align-items:center;gap:6px;flex-wrap:wrap}"
        ".hc-upload-input{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}"
        ".hc-slot-dir-actions{display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap}"
        ".hc-slot-dir-actions:empty{display:none}"
        ".hc-zip-env-toggle{display:inline-flex;align-items:center;gap:5px;padding:4px 8px;border-radius:8px;border:1px solid var(--border);background:var(--surface-2);color:var(--muted);font-size:11.5px;cursor:pointer;user-select:none;white-space:nowrap}"
        ".hc-zip-env-toggle:hover{border-color:var(--accent);color:var(--text)}"
        ".hc-zip-env-toggle input{margin:0;accent-color:var(--accent);cursor:pointer}"
        ".hc-env-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:8px 12px;border-bottom:1px solid var(--border);background:var(--chip-bg);font-size:12px}"
        ".hc-env-bar[hidden]{display:none}"
        ".hc-env-bar-copy{color:var(--chip-text);line-height:1.4}"
        ".hc-file-list{max-height:calc(100vh - 230px);min-height:260px;overflow-y:auto}"
        ".hc-file-row{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:7px 12px;border-bottom:1px solid var(--divider);font-size:13px}"
        ".hc-file-row:hover{background:var(--hover)}"
        ".hc-file-row.is-selected{background:var(--chip-bg)}"
        ".hc-file-main{display:flex;align-items:center;gap:8px;min-width:0;flex:1 1 auto;background:transparent;border:0;padding:2px 0;text-align:left;cursor:pointer}"
        ".hc-file-icon{flex-shrink:0;width:18px;text-align:center}"
        ".hc-file-name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-family:var(--mono);font-size:12.5px}"
        ".hc-file-row.is-dir .hc-file-name{font-weight:600;color:var(--text-strong)}"
        ".hc-file-badge{font-size:10px;padding:1px 6px;border-radius:999px;border:1px solid var(--warn-soft-border);background:var(--warn-soft-bg);color:var(--warn-soft-text);flex-shrink:0}"
        ".hc-file-meta{font-size:11px;color:var(--muted);white-space:nowrap;flex-shrink:0}"
        ".hc-file-actions{display:flex;align-items:center;gap:4px;flex-shrink:0}"
        ".hc-list-empty{padding:24px 14px;text-align:center;color:var(--muted);font-size:13px}"
        ".hc-drop-banner{position:absolute;inset:0;background:var(--overlay-bg);display:flex;align-items:center;justify-content:center;text-align:center;padding:16px;font-size:14px;font-weight:600;color:var(--text);pointer-events:none;opacity:0;transition:opacity .12s;z-index:5}"
        ".hc-panel.is-drop-active .hc-drop-banner{opacity:1}"
        ".hc-editor-empty{padding:36px 20px;text-align:center;display:flex;flex-direction:column;align-items:center;gap:8px}"
        ".hc-editor-empty[hidden]{display:none}"
        ".hc-editor-empty-title{font-size:15px;font-weight:600}"
        ".hc-editor-empty-body{max-width:460px;font-size:13px;line-height:1.5;color:var(--muted)}"
        ".hc-editor-wrap{display:flex;flex-direction:column}"
        ".hc-editor-wrap[hidden]{display:none}"
        ".hc-editor-head{padding:10px 12px;border-bottom:1px solid var(--border);display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;background:var(--surface-2)}"
        ".hc-editor-title-wrap{display:flex;align-items:center;gap:8px;min-width:0;flex-wrap:wrap}"
        ".hc-editor-path{font-family:var(--mono);font-size:13px;font-weight:600;word-break:break-all}"
        ".hc-chip{display:inline-flex;align-items:center;gap:4px;font-size:11px;padding:2px 7px;border-radius:999px;border:1px solid var(--border);background:var(--surface-2);color:var(--muted);font-family:var(--mono)}"
        ".hc-chip.warn{border-color:var(--warn-soft-border);background:var(--warn-soft-bg);color:var(--warn-soft-text)}"
        ".hc-chip[hidden]{display:none}"
        ".hc-editor-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap}"
        ".hc-gitignore-banner{padding:10px 12px;border-bottom:1px solid var(--warn-soft-border);background:var(--warn-soft-bg);display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}"
        ".hc-gitignore-banner[hidden]{display:none}"
        ".hc-gitignore-copy{min-width:0;flex:1 1 260px}"
        ".hc-gitignore-title{font-size:13px;font-weight:600;color:var(--warn-soft-text)}"
        ".hc-gitignore-body{font-size:12px;color:var(--warn-soft-text);margin-top:2px;line-height:1.45}"
        ".hc-gitignore-tracked{font-size:11.5px;color:var(--warn-soft-text);margin-top:4px;line-height:1.4}"
        ".hc-gitignore-tracked[hidden]{display:none}"
        ".hc-env-mode-bar{padding:8px 12px;border-bottom:1px solid var(--border);background:var(--surface-2);display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}"
        ".hc-env-mode-bar[hidden]{display:none}"
        ".hc-env-tabs{display:inline-flex;align-items:center;gap:4px}"
        ".hc-env-kv-wrap{padding:12px;display:flex;flex-direction:column;gap:8px;max-height:calc(100vh - 300px);overflow-y:auto}"
        ".hc-env-kv-wrap[hidden]{display:none}"
        ".hc-env-masked-note{font-size:12px;color:var(--muted)}"
        ".hc-env-kv-list{display:flex;flex-direction:column;gap:8px}"
        ".hc-env-kv-row{display:grid;grid-template-columns:minmax(130px,220px) minmax(0,1fr) auto auto;gap:6px;align-items:center}"
        ".hc-input{width:100%;padding:7px 9px;border-radius:7px;border:1px solid var(--border);background:var(--input-bg);color:var(--text);font-family:var(--mono);font-size:12.5px}"
        ".hc-input:focus{outline:none;border-color:var(--accent)}"
        ".hc-editor-textarea{width:100%;min-height:420px;height:calc(100vh - 300px);padding:12px;border:0;background:var(--input-bg);color:var(--text);font-family:var(--mono);font-size:13px;line-height:1.55;resize:vertical;display:block}"
        ".hc-editor-textarea:focus{outline:none}"
        ".hc-editor-textarea[hidden]{display:none}"
        ".hc-fallback{padding:28px 18px;display:flex;flex-direction:column;align-items:center;text-align:center;gap:10px}"
        ".hc-fallback[hidden]{display:none}"
        ".hc-fallback-title{font-size:15px;font-weight:600}"
        ".hc-fallback-body{max-width:440px;font-size:13px;color:var(--muted);line-height:1.5}"
        ".hc-modal-backdrop{position:fixed;inset:0;background:var(--backdrop);display:flex;align-items:center;justify-content:center;padding:16px;z-index:120}"
        ".hc-modal-backdrop[hidden]{display:none}"
        ".hc-modal{width:100%;max-width:420px;background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:16px;display:flex;flex-direction:column;gap:12px;box-shadow:var(--shadow)}"
        ".hc-modal-title{margin:0;font-size:15px;font-weight:600}"
        ".hc-modal-body{margin:0;font-size:13px;color:var(--muted);line-height:1.5;word-break:break-word}"
        ".hc-modal-target{font-family:var(--mono);font-size:12px;padding:6px 8px;border-radius:6px;background:var(--surface-2);border:1px solid var(--border);color:var(--code-text);word-break:break-all}"
        ".hc-modal-target[hidden]{display:none}"
        ".hc-modal-input[hidden]{display:none}"
        ".hc-modal-actions{display:flex;justify-content:flex-end;gap:8px;flex-wrap:wrap}"
        "@media (max-width:860px){"
        ".hc-files-layout{grid-template-columns:1fr}"
        ".hc-file-list{max-height:360px;min-height:160px}"
        ".hc-editor-textarea{min-height:300px;height:360px}"
        ".hc-env-kv-row{grid-template-columns:1fr auto auto}"
        ".hc-env-kv-row .hc-env-key{grid-column:1 / -1}"
        "}"
    )


def _files_script() -> str:
    return (
        "<script>\n"
        "(function () {\n"
        '  var CSRF_HEADERS = { "X-Requested-With": "holyclauder" };\n'
        '  var JSON_HEADERS = { "Content-Type": "application/json", "X-Requested-With": "holyclauder" };\n'
        '  var browserPane = document.getElementById("hc-files-browser");\n'
        '  var crumbsEl = document.getElementById("hc-files-crumbs");\n'
        '  var listEl = document.getElementById("hc-files-list");\n'
        '  var envBarEl = document.getElementById("hc-files-env-bar");\n'
        '  var envBarCopyEl = document.getElementById("hc-files-env-copy");\n'
        '  var envBarBtn = document.getElementById("hc-files-env-action");\n'
        '  var hiddenToggleBtn = document.getElementById("hc-files-hidden-toggle");\n'
        '  var uploadsShortcutBtn = document.getElementById("hc-files-uploads-btn");\n'
        '  var downloadsShortcutBtn = document.getElementById("hc-files-downloads-btn");\n'
        '  var newFolderBtn = document.getElementById("hc-files-mkdir-btn");\n'
        '  var newFileBtn = document.getElementById("hc-files-newfile-btn");\n'
        '  var refreshBtn = document.getElementById("hc-files-refresh-btn");\n'
        '  var zipBtn = document.getElementById("hc-files-zip-btn");\n'
        '  var zipIncludeEnvInput = document.getElementById("hc-files-zip-include-env");\n'
        '  var uploadInput = document.getElementById("hc-files-upload-input");\n'
        '  var statusPill = document.getElementById("hc-files-status-pill");\n'
        '  var editorEmptyEl = document.getElementById("hc-editor-empty");\n'
        '  var editorWrapEl = document.getElementById("hc-editor-wrap");\n'
        '  var editorPathEl = document.getElementById("hc-editor-path");\n'
        '  var editorModeChip = document.getElementById("hc-editor-mode-chip");\n'
        '  var editorLinesChip = document.getElementById("hc-editor-lines-chip");\n'
        '  var editorDirtyChip = document.getElementById("hc-editor-dirty-chip");\n'
        '  var editorSaveBtn = document.getElementById("hc-editor-save");\n'
        '  var editorRevertBtn = document.getElementById("hc-editor-revert");\n'
        '  var editorDownloadLink = document.getElementById("hc-editor-download");\n'
        '  var editorCloseBtn = document.getElementById("hc-editor-close");\n'
        '  var gitignoreBanner = document.getElementById("hc-env-gitignore-banner");\n'
        '  var gitignoreTracked = document.getElementById("hc-env-gitignore-tracked");\n'
        '  var gitignoreFixBtn = document.getElementById("hc-env-gitignore-fix");\n'
        '  var envModeBar = document.getElementById("hc-env-mode-bar");\n'
        '  var envTabMasked = document.getElementById("hc-env-tab-masked");\n'
        '  var envTabRaw = document.getElementById("hc-env-tab-raw");\n'
        '  var envRevealAllBtn = document.getElementById("hc-env-reveal-all");\n'
        '  var envAddVarBtn = document.getElementById("hc-env-add-var");\n'
        '  var envKvWrap = document.getElementById("hc-env-kv-wrap");\n'
        '  var envKvList = document.getElementById("hc-env-kv-list");\n'
        '  var editorTextarea = document.getElementById("hc-editor-textarea");\n'
        '  var fallbackWrap = document.getElementById("hc-editor-fallback");\n'
        '  var fallbackTitle = document.getElementById("hc-fallback-title");\n'
        '  var fallbackBody = document.getElementById("hc-fallback-body");\n'
        '  var fallbackDownload = document.getElementById("hc-fallback-download");\n'
        '  var modalBackdrop = document.getElementById("hc-files-modal");\n'
        '  var modalTitle = document.getElementById("hc-modal-title");\n'
        '  var modalBody = document.getElementById("hc-modal-body");\n'
        '  var modalTarget = document.getElementById("hc-modal-target");\n'
        '  var modalInput = document.getElementById("hc-modal-input");\n'
        '  var modalCancel = document.getElementById("hc-modal-cancel");\n'
        '  var modalConfirm = document.getElementById("hc-modal-confirm");\n'
        "  if (!listEl || !editorTextarea) return;\n"
        "\n"
        "  var state = {\n"
        '    dir: "",\n'
        "    showHidden: false,\n"
        "    zipIncludeEnv: false,\n"
        "    listing: null,\n"
        "    activeFile: null,\n"
        '    originalContent: "",\n'
        '    draftContent: "",\n'
        "    dirty: false,\n"
        "    saving: false,\n"
        "    isEnv: false,\n"
        "    isEnvExample: false,\n"
        '    envMode: "raw",\n'
        "    revealAll: false,\n"
        "    revealedRows: {},\n"
        "    envLines: [],\n"
        "    gitignore: null,\n"
        "    fallback: null,\n"
        "    fileMode: \"\",\n"
        "    modalHandler: null,\n"
        "    statusTimer: null\n"
        "  };\n"
        "\n"
        "  function t(key) {\n"
        '    if (window.HolyClauderI18n && typeof window.HolyClauderI18n.t === "function") {\n'
        "      return window.HolyClauderI18n.t(key);\n"
        "    }\n"
        "    return key;\n"
        "  }\n"
        "\n"
        "  function formatBytes(n) {\n"
        '    if (typeof n !== "number" || isNaN(n) || n < 0) return "";\n'
        '    if (n < 1024) return n + " B";\n'
        '    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + " KiB";\n'
        '    return (n / (1024 * 1024)).toFixed(1) + " MiB";\n'
        "  }\n"
        "\n"
        "  function countLines(text) {\n"
        '    if (!text) return 0;\n'
        '    var lines = text.split(/\\r?\\n/);\n'
        '    if (lines.length > 0 && lines[lines.length - 1] === "") lines.pop();\n'
        "    return lines.length;\n"
        "  }\n"
        "\n"
        "  function downloadUrlFor(relPath) {\n"
        '    return "/api/files/download?path=" + encodeURIComponent(relPath || "");\n'
        "  }\n"
        "\n"
        "  function zipUrlFor(relPath, includeEnv) {\n"
        '    return "/api/files/zip?path=" + encodeURIComponent(relPath || "") + "&include_env=" + (includeEnv ? "1" : "0");\n'
        "  }\n"
        "\n"
        "  function syncZipControls() {\n"
        "    if (zipBtn) {\n"
        '      zipBtn.setAttribute("href", zipUrlFor(state.dir, state.zipIncludeEnv));\n'
        '      zipBtn.setAttribute("data-hc-zip-path", state.dir || "");\n'
        "    }\n"
        "    if (listEl) {\n"
        '      var links = listEl.querySelectorAll("[data-hc-zip-path]");\n'
        "      for (var i = 0; i < links.length; i++) {\n"
        '        var targetPath = links[i].getAttribute("data-hc-zip-path") || "";\n'
        '        links[i].setAttribute("href", zipUrlFor(targetPath, state.zipIncludeEnv));\n'
        "      }\n"
        "    }\n"
        "  }\n"
        "\n"
        "  function showStatus(message, tone) {\n"
        "    if (!statusPill) return;\n"
        "    if (state.statusTimer) {\n"
        "      clearTimeout(state.statusTimer);\n"
        "      state.statusTimer = null;\n"
        "    }\n"
        "    if (!message) {\n"
        "      statusPill.hidden = true;\n"
        '      statusPill.textContent = "";\n'
        "      return;\n"
        "    }\n"
        "    statusPill.hidden = false;\n"
        '    statusPill.className = "hc-files-status-pill" + (tone ? " " + tone : "");\n'
        "    statusPill.textContent = message;\n"
        "    state.statusTimer = setTimeout(function () {\n"
        "      state.statusTimer = null;\n"
        "      statusPill.hidden = true;\n"
        "    }, 4000);\n"
        "  }\n"
        "\n"
        "  function apiFetch(url, options) {\n"
        '    if (typeof window.fetch !== "function") {\n'
        '      return Promise.reject(new Error("fetch_unavailable"));\n'
        "    }\n"
        "    var opts = options ? Object.assign({}, options) : {};\n"
        '    opts.credentials = "same-origin";\n'
        '    opts.cache = "no-store";\n'
        "    return window.fetch(url, opts).then(function (resp) {\n"
        "      return resp.json().catch(function () {\n"
        '        return { ok: false, error: t("files.errorGeneric") };\n'
        "      }).then(function (data) {\n"
        "        return { ok: Boolean(resp.ok && data && data.ok !== false), status: resp.status, data: data || {} };\n"
        "      });\n"
        "    });\n"
        "  }\n"
        "\n"
        "  // Lossless .env parser/serializer preserving comments and untouched lines\n"
        "  function parseEnvContent(text) {\n"
        '    if (!text) return [];\n'
        '    var rawLines = text.split(/\\r?\\n/);\n'
        '    var hasTrailingNewline = rawLines.length > 0 && rawLines[rawLines.length - 1] === "";\n'
        "    if (hasTrailingNewline) rawLines.pop();\n"
        "    var out = [];\n"
        "    var kvRe = /^(\\s*(?:export\\s+)?)([A-Za-z_][A-Za-z0-9_.-]*)(\\s*=\\s*)(.*)$/;\n"
        "    for (var i = 0; i < rawLines.length; i++) {\n"
        "      var line = rawLines[i];\n"
        "      var m = kvRe.exec(line);\n"
        "      if (!m) {\n"
        '        out.push({ type: "other", raw: line });\n'
        "        continue;\n"
        "      }\n"
        "      var rawVal = m[4];\n"
        '      var quote = "";\n'
        "      var val = rawVal;\n"
        '      if (rawVal.length >= 2 && rawVal.charAt(0) === "\\"" && rawVal.charAt(rawVal.length - 1) === "\\"") {\n'
        '        quote = "\\"";\n'
        '        val = rawVal.slice(1, -1).replace(/\\\\n/g, "\\n").replace(/\\\\r/g, "\\r").replace(/\\\\"/g, "\\"").replace(/\\\\\\\\/g, "\\\\");\n'
        '      } else if (rawVal.length >= 2 && rawVal.charAt(0) === "\'" && rawVal.charAt(rawVal.length - 1) === "\'") {\n'
        '        quote = "\'";\n'
        "        val = rawVal.slice(1, -1);\n"
        "      }\n"
        "      out.push({\n"
        '        type: "kv",\n'
        "        prefix: m[1],\n"
        "        key: m[2],\n"
        "        value: val,\n"
        "        quote: quote,\n"
        "        raw: line,\n"
        "        dirty: false\n"
        "      });\n"
        "    }\n"
        "    return out;\n"
        "  }\n"
        "\n"
        "  function formatEnvValue(val, quote) {\n"
        '    var s = String(val == null ? "" : val);\n'
        "    var needsDouble = /[\\s#\"'$\\\\\\r\\n]/.test(s) || (s.length > 0 && s.trim() !== s);\n"
        '    if (quote === "\'" && s.indexOf("\'") === -1 && s.indexOf("\\n") === -1 && s.indexOf("\\r") === -1) {\n'
        '      return "\'" + s + "\'";\n'
        "    }\n"
        '    if (needsDouble || quote === "\\"") {\n'
        '      return "\\"" + s.replace(/\\\\/g, "\\\\\\\\").replace(/"/g, "\\\\\\"").replace(/\\r/g, "\\\\r").replace(/\\n/g, "\\\\n") + "\\"";\n'
        "    }\n"
        "    return s;\n"
        "  }\n"
        "\n"
        "  function serializeEnvLines(lines) {\n"
        "    if (!lines || lines.length === 0) return \"\";\n"
        "    var rendered = [];\n"
        "    for (var i = 0; i < lines.length; i++) {\n"
        "      var item = lines[i];\n"
        '      if (item.type !== "kv") {\n'
        "        rendered.push(item.raw);\n"
        "      } else if (!item.dirty) {\n"
        "        rendered.push(item.raw);\n"
        "      } else {\n"
        '        rendered.push((item.prefix || "") + (item.key || "") + "=" + formatEnvValue(item.value, item.quote));\n'
        "      }\n"
        "    }\n"
        '    return rendered.join("\\n") + "\\n";\n'
        "  }\n"
        "\n"
        "  function openModal(opts) {\n"
        "    if (!modalBackdrop) return;\n"
        "    state.modalHandler = opts.onConfirm || null;\n"
        '    modalTitle.textContent = opts.title || "";\n'
        '    modalBody.textContent = opts.body || "";\n'
        "    modalBody.hidden = !opts.body;\n"
        "    if (opts.targetText) {\n"
        "      modalTarget.textContent = opts.targetText;\n"
        "      modalTarget.hidden = false;\n"
        "    } else {\n"
        '      modalTarget.textContent = "";\n'
        "      modalTarget.hidden = true;\n"
        "    }\n"
        "    if (opts.input) {\n"
        "      modalInput.hidden = false;\n"
        '      modalInput.value = opts.inputValue || "";\n'
        '      modalInput.setAttribute("placeholder", opts.inputPlaceholder || "");\n'
        "    } else {\n"
        "      modalInput.hidden = true;\n"
        '      modalInput.value = "";\n'
        "    }\n"
        '    modalConfirm.textContent = opts.confirmLabel || t("files.modalConfirm");\n'
        '    modalConfirm.className = "hc-btn " + (opts.danger ? "danger" : "primary");\n'
        '    modalCancel.textContent = t("files.modalCancel");\n'
        "    modalBackdrop.hidden = false;\n"
        '    if (opts.input && typeof modalInput.focus === "function") {\n'
        "      modalInput.focus();\n"
        '      if (typeof modalInput.select === "function") modalInput.select();\n'
        "    }\n"
        "  }\n"
        "\n"
        "  function closeModal() {\n"
        "    if (!modalBackdrop) return;\n"
        "    modalBackdrop.hidden = true;\n"
        "    state.modalHandler = null;\n"
        "  }\n"
        "\n"
        "  function guardUnsaved(proceed) {\n"
        "    if (!state.dirty) {\n"
        "      proceed();\n"
        "      return;\n"
        "    }\n"
        "    openModal({\n"
        '      title: t("files.modalUnsavedTitle"),\n'
        '      body: t("files.modalUnsavedBody"),\n'
        '      targetText: state.activeFile || "",\n'
        '      confirmLabel: t("files.modalDiscardBtn"),\n'
        "      danger: true,\n"
        "      onConfirm: function () {\n"
        "        closeModal();\n"
        "        state.dirty = false;\n"
        "        proceed();\n"
        "      }\n"
        "    });\n"
        "  }\n"
        "\n"
        "  function updateDirtyState() {\n"
        "    state.dirty = state.activeFile !== null && !state.fallback && state.draftContent !== state.originalContent;\n"
        "    if (editorDirtyChip) {\n"
        "      editorDirtyChip.hidden = !state.dirty;\n"
        '      editorDirtyChip.textContent = t("files.unsaved");\n'
        "    }\n"
        "    if (editorLinesChip) {\n"
        '      editorLinesChip.textContent = countLines(state.draftContent) + " " + t("files.lines");\n'
        "    }\n"
        "    if (editorSaveBtn) {\n"
        "      editorSaveBtn.disabled = state.saving || !state.dirty;\n"
        '      editorSaveBtn.textContent = state.saving ? t("files.saving") : t("files.save");\n'
        "    }\n"
        "    if (editorRevertBtn) {\n"
        "      editorRevertBtn.disabled = state.saving || !state.dirty;\n"
        "    }\n"
        "  }\n"
        "\n"
        "  function renderGitignoreBanner() {\n"
        "    if (!gitignoreBanner) return;\n"
        "    var info = state.gitignore;\n"
        "    var show = Boolean(info && info.in_git_repo && info.needs_gitignore);\n"
        "    gitignoreBanner.hidden = !show;\n"
        "    if (!show) return;\n"
        "    if (gitignoreTracked) {\n"
        "      gitignoreTracked.hidden = !info.tracked;\n"
        "    }\n"
        "    if (gitignoreFixBtn) {\n"
        "      gitignoreFixBtn.disabled = false;\n"
        '      gitignoreFixBtn.textContent = t("files.gitignoreFixBtn");\n'
        "    }\n"
        "  }\n"
        "\n"
        "  function renderEnvKvRows() {\n"
        "    if (!envKvList) return;\n"
        '    envKvList.textContent = "";\n'
        "    var kvCount = 0;\n"
        "    for (var i = 0; i < state.envLines.length; i++) {\n"
        "      (function (idx) {\n"
        "        var item = state.envLines[idx];\n"
        '        if (item.type !== "kv") return;\n'
        "        kvCount += 1;\n"
        '        var row = document.createElement("div");\n'
        '        row.className = "hc-env-kv-row";\n'
        '        row.setAttribute("data-hc-env-row", String(idx));\n'
        "\n"
        '        var keyInput = document.createElement("input");\n'
        '        keyInput.className = "hc-input hc-env-key";\n'
        '        keyInput.setAttribute("type", "text");\n'
        '        keyInput.setAttribute("placeholder", t("files.keyPlaceholder"));\n'
        '        keyInput.setAttribute("autocomplete", "off");\n'
        '        keyInput.setAttribute("spellcheck", "false");\n'
        "        keyInput.value = item.key;\n"
        '        keyInput.addEventListener("input", function () {\n'
        "          item.key = keyInput.value;\n"
        "          item.dirty = true;\n"
        "          state.draftContent = serializeEnvLines(state.envLines);\n"
        "          editorTextarea.value = state.draftContent;\n"
        "          updateDirtyState();\n"
        "        });\n"
        "\n"
        "        var isRevealed = Boolean(state.revealAll || state.revealedRows[idx]);\n"
        '        var valInput = document.createElement("input");\n'
        '        valInput.className = "hc-input hc-env-val";\n'
        '        valInput.setAttribute("type", isRevealed ? "text" : "password");\n'
        '        valInput.setAttribute("data-hc-masked", isRevealed ? "0" : "1");\n'
        '        valInput.setAttribute("placeholder", t("files.valuePlaceholder"));\n'
        '        valInput.setAttribute("autocomplete", "off");\n'
        '        valInput.setAttribute("spellcheck", "false");\n'
        "        valInput.value = item.value;\n"
        '        valInput.addEventListener("input", function () {\n'
        "          item.value = valInput.value;\n"
        "          item.dirty = true;\n"
        "          state.draftContent = serializeEnvLines(state.envLines);\n"
        "          editorTextarea.value = state.draftContent;\n"
        "          updateDirtyState();\n"
        "        });\n"
        "\n"
        '        var revealBtn = document.createElement("button");\n'
        '        revealBtn.setAttribute("type", "button");\n'
        '        revealBtn.className = "hc-btn xs";\n'
        '        revealBtn.setAttribute("data-hc-action", "toggle-row-reveal");\n'
        '        revealBtn.setAttribute("aria-pressed", String(isRevealed));\n'
        '        revealBtn.textContent = isRevealed ? t("files.hide") : t("files.reveal");\n'
        '        revealBtn.addEventListener("click", function () {\n'
        "          var currently = Boolean(state.revealAll || state.revealedRows[idx]);\n"
        "          if (state.revealAll) {\n"
        "            state.revealAll = false;\n"
        "            for (var r = 0; r < state.envLines.length; r++) {\n"
        '              if (state.envLines[r].type === "kv" && r !== idx) state.revealedRows[r] = true;\n'
        "            }\n"
        "            state.revealedRows[idx] = false;\n"
        "          } else {\n"
        "            state.revealedRows[idx] = !currently;\n"
        "          }\n"
        "          renderEditorView();\n"
        "        });\n"
        "\n"
        '        var delBtn = document.createElement("button");\n'
        '        delBtn.setAttribute("type", "button");\n'
        '        delBtn.className = "hc-btn xs danger";\n'
        '        delBtn.setAttribute("data-hc-action", "env-remove-row");\n'
        '        delBtn.textContent = t("files.removeVar");\n'
        '        delBtn.addEventListener("click", function () {\n'
        "          state.envLines.splice(idx, 1);\n"
        "          state.revealedRows = {};\n"
        "          state.draftContent = serializeEnvLines(state.envLines);\n"
        "          editorTextarea.value = state.draftContent;\n"
        "          updateDirtyState();\n"
        "          renderEnvKvRows();\n"
        "        });\n"
        "\n"
        "        row.appendChild(keyInput);\n"
        "        row.appendChild(valInput);\n"
        "        row.appendChild(revealBtn);\n"
        "        row.appendChild(delBtn);\n"
        "        envKvList.appendChild(row);\n"
        "      })(i);\n"
        "    }\n"
        "    if (kvCount === 0) {\n"
        '      var empty = document.createElement("div");\n'
        '      empty.className = "hc-list-empty";\n'
        '      empty.textContent = t("files.envEmptyKv");\n'
        "      envKvList.appendChild(empty);\n"
        "    }\n"
        "  }\n"
        "\n"
        "  function renderEditorView() {\n"
        "    var hasFile = state.activeFile !== null;\n"
        "    if (editorEmptyEl) editorEmptyEl.hidden = hasFile;\n"
        "    if (editorWrapEl) editorWrapEl.hidden = !hasFile;\n"
        "    if (!hasFile) return;\n"
        "\n"
        '    if (editorPathEl) editorPathEl.textContent = "/workspace/" + state.activeFile;\n'
        "    if (editorDownloadLink) {\n"
        '      editorDownloadLink.setAttribute("href", downloadUrlFor(state.activeFile));\n'
        "    }\n"
        "    if (editorModeChip) {\n"
        "      editorModeChip.hidden = !state.fileMode;\n"
        '      editorModeChip.textContent = state.fileMode || "";\n'
        "    }\n"
        "\n"
        "    if (state.fallback) {\n"
        "      if (gitignoreBanner) gitignoreBanner.hidden = true;\n"
        "      if (envModeBar) envModeBar.hidden = true;\n"
        "      if (envKvWrap) envKvWrap.hidden = true;\n"
        "      editorTextarea.hidden = true;\n"
        "      if (editorSaveBtn) editorSaveBtn.hidden = true;\n"
        "      if (editorRevertBtn) editorRevertBtn.hidden = true;\n"
        "      if (editorLinesChip) editorLinesChip.hidden = true;\n"
        "      if (editorDirtyChip) editorDirtyChip.hidden = true;\n"
        "      if (fallbackWrap) {\n"
        "        fallbackWrap.hidden = false;\n"
        '        var isLarge = state.fallback.code === "file_too_large";\n'
        '        fallbackTitle.textContent = t(isLarge ? "files.fallbackLargeTitle" : "files.fallbackBinaryTitle");\n'
        '        fallbackBody.textContent = t(isLarge ? "files.fallbackLargeBody" : "files.fallbackBinaryBody");\n'
        '        fallbackDownload.setAttribute("href", downloadUrlFor(state.activeFile));\n'
        "      }\n"
        "      return;\n"
        "    }\n"
        "\n"
        "    if (fallbackWrap) fallbackWrap.hidden = true;\n"
        "    if (editorSaveBtn) editorSaveBtn.hidden = false;\n"
        "    if (editorRevertBtn) editorRevertBtn.hidden = false;\n"
        "    if (editorLinesChip) editorLinesChip.hidden = false;\n"
        "    renderGitignoreBanner();\n"
        "\n"
        "    var showEnvControls = Boolean(state.isEnv);\n"
        "    if (envModeBar) envModeBar.hidden = !showEnvControls;\n"
        '    var inMaskedMode = showEnvControls && state.envMode === "masked";\n'
        "    if (envTabMasked) {\n"
        '      envTabMasked.classList.toggle("active", inMaskedMode);\n'
        '      envTabMasked.setAttribute("aria-pressed", String(inMaskedMode));\n'
        "    }\n"
        "    if (envTabRaw) {\n"
        '      envTabRaw.classList.toggle("active", !inMaskedMode);\n'
        '      envTabRaw.setAttribute("aria-pressed", String(!inMaskedMode));\n'
        "    }\n"
        "    if (envRevealAllBtn) {\n"
        "      envRevealAllBtn.hidden = !inMaskedMode;\n"
        '      envRevealAllBtn.setAttribute("aria-pressed", String(state.revealAll));\n'
        '      envRevealAllBtn.textContent = state.revealAll ? t("files.hideAll") : t("files.revealAll");\n'
        "    }\n"
        "    if (envAddVarBtn) {\n"
        "      envAddVarBtn.hidden = !inMaskedMode;\n"
        "    }\n"
        "    if (envKvWrap) envKvWrap.hidden = !inMaskedMode;\n"
        "    editorTextarea.hidden = inMaskedMode;\n"
        "    if (inMaskedMode) {\n"
        "      renderEnvKvRows();\n"
        "    } else {\n"
        "      editorTextarea.value = state.draftContent;\n"
        "    }\n"
        "    updateDirtyState();\n"
        "  }\n"
        "\n"
        "  function renderBreadcrumbs(listing) {\n"
        "    if (!crumbsEl) return;\n"
        '    crumbsEl.textContent = "";\n'
        '    var crumbs = (listing && listing.breadcrumbs) || [{ name: "/workspace", path: "" }];\n'
        "    for (var i = 0; i < crumbs.length; i++) {\n"
        "      (function (crumb, idx) {\n"
        "        if (idx > 0) {\n"
        '          var sep = document.createElement("span");\n'
        '          sep.className = "hc-crumb-sep";\n'
        '          sep.textContent = "/";\n'
        "          crumbsEl.appendChild(sep);\n"
        "        }\n"
        '        var btn = document.createElement("button");\n'
        '        btn.setAttribute("type", "button");\n'
        '        btn.className = "hc-crumb-btn";\n'
        '        btn.setAttribute("data-hc-crumb-path", crumb.path);\n'
        "        btn.textContent = crumb.name;\n"
        '        btn.addEventListener("click", function () {\n'
        "          loadDirectory(crumb.path);\n"
        "        });\n"
        "        crumbsEl.appendChild(btn);\n"
        "      })(crumbs[i], i);\n"
        "    }\n"
        "  }\n"
        "\n"
        "  function renderEnvQuickBar(listing) {\n"
        "    if (!envBarEl || !envBarCopyEl || !envBarBtn) return;\n"
        "    if (!listing) {\n"
        "      envBarEl.hidden = true;\n"
        "      return;\n"
        "    }\n"
        "    if (listing.has_env) {\n"
        "      envBarEl.hidden = false;\n"
        '      envBarCopyEl.textContent = t("files.envQuickHint");\n'
        '      envBarBtn.textContent = t("files.editEnv");\n'
        '      envBarBtn.setAttribute("data-hc-action", "edit-env");\n'
        '      envBarBtn.setAttribute("data-hc-env-target", listing.env_path || ".env");\n'
        "    } else if (listing.has_env_example) {\n"
        "      envBarEl.hidden = false;\n"
        '      envBarCopyEl.textContent = t("files.envExampleHint");\n'
        '      envBarBtn.textContent = t("files.createEnvFromExample");\n'
        '      envBarBtn.setAttribute("data-hc-action", "create-env-from-example");\n'
        '      envBarBtn.setAttribute("data-hc-env-target", listing.env_path || ".env");\n'
        '      envBarBtn.setAttribute("data-hc-env-example", listing.env_example_path || ".env.example");\n'
        "    } else {\n"
        "      envBarEl.hidden = true;\n"
        "    }\n"
        "  }\n"
        "\n"
        "  function renderHiddenButton(listing) {\n"
        "    if (!hiddenToggleBtn) return;\n"
        '    hiddenToggleBtn.classList.toggle("active", state.showHidden);\n'
        '    hiddenToggleBtn.setAttribute("aria-pressed", String(state.showHidden));\n'
        "    var count = listing && typeof listing.hidden_count === \"number\" ? listing.hidden_count : 0;\n"
        '    hiddenToggleBtn.textContent = t("files.showHidden") + (count > 0 ? " (" + count + ")" : "");\n'
        "  }\n"
        "\n"
        "  function renderDirectory(listing) {\n"
        "    renderBreadcrumbs(listing);\n"
        "    renderEnvQuickBar(listing);\n"
        "    renderHiddenButton(listing);\n"
        "    syncZipControls();\n"
        '    listEl.textContent = "";\n'
        "\n"
        "    if (listing && listing.parent !== null && listing.parent !== undefined) {\n"
        '      var upRow = document.createElement("div");\n'
        '      upRow.className = "hc-file-row is-dir";\n'
        '      upRow.setAttribute("data-hc-entry-type", "parent");\n'
        '      var upBtn = document.createElement("button");\n'
        '      upBtn.setAttribute("type", "button");\n'
        '      upBtn.className = "hc-file-main";\n'
        '      var upIcon = document.createElement("span");\n'
        '      upIcon.className = "hc-file-icon";\n'
        '      upIcon.setAttribute("aria-hidden", "true");\n'
        '      upIcon.textContent = "↩";\n'
        '      var upName = document.createElement("span");\n'
        '      upName.className = "hc-file-name";\n'
        '      upName.textContent = ".. (" + t("files.upDir") + ")";\n'
        "      upBtn.appendChild(upIcon);\n"
        "      upBtn.appendChild(upName);\n"
        '      upBtn.addEventListener("click", function () {\n'
        "        loadDirectory(listing.parent);\n"
        "      });\n"
        "      upRow.appendChild(upBtn);\n"
        "      listEl.appendChild(upRow);\n"
        "    }\n"
        "\n"
        "    var entries = (listing && listing.entries) || [];\n"
        "    if (entries.length === 0) {\n"
        '      var emptyEl = document.createElement("div");\n'
        '      emptyEl.className = "hc-list-empty";\n'
        '      emptyEl.textContent = t("files.emptyDir");\n'
        "      listEl.appendChild(emptyEl);\n"
        "      return;\n"
        "    }\n"
        "\n"
        "    for (var i = 0; i < entries.length; i++) {\n"
        "      (function (entry) {\n"
        '        var isDir = entry.type === "dir";\n'
        '        var row = document.createElement("div");\n'
        '        row.className = "hc-file-row" + (isDir ? " is-dir" : "") + (state.activeFile === entry.path ? " is-selected" : "");\n'
        '        row.setAttribute("data-hc-entry-path", entry.path);\n'
        '        row.setAttribute("data-hc-entry-type", entry.type);\n'
        "\n"
        '        var mainBtn = document.createElement("button");\n'
        '        mainBtn.setAttribute("type", "button");\n'
        '        mainBtn.className = "hc-file-main";\n'
        '        var icon = document.createElement("span");\n'
        '        icon.className = "hc-file-icon";\n'
        '        icon.setAttribute("aria-hidden", "true");\n'
        '        icon.textContent = isDir ? "📁" : (entry.is_env ? "🔐" : "📄");\n'
        '        var nameEl = document.createElement("span");\n'
        '        nameEl.className = "hc-file-name";\n'
        "        nameEl.textContent = entry.name;\n"
        "        mainBtn.appendChild(icon);\n"
        "        mainBtn.appendChild(nameEl);\n"
        "        if (entry.is_env) {\n"
        '          var badge = document.createElement("span");\n'
        '          badge.className = "hc-file-badge";\n'
        '          badge.textContent = entry.is_env_example ? "template" : ".env";\n'
        "          mainBtn.appendChild(badge);\n"
        "        }\n"
        '        mainBtn.addEventListener("click", function () {\n'
        "          if (isDir) {\n"
        "            loadDirectory(entry.path);\n"
        "          } else {\n"
        "            guardUnsaved(function () { openFile(entry.path); });\n"
        "          }\n"
        "        });\n"
        "        row.appendChild(mainBtn);\n"
        "\n"
        "        if (!isDir) {\n"
        '          var meta = document.createElement("span");\n'
        '          meta.className = "hc-file-meta";\n'
        "          meta.textContent = formatBytes(entry.size);\n"
        "          row.appendChild(meta);\n"
        "        }\n"
        "\n"
        '        var actions = document.createElement("div");\n'
        '        actions.className = "hc-file-actions";\n'
        "        if (isDir) {\n"
        '          var zipLink = document.createElement("a");\n'
        '          zipLink.className = "hc-btn xs";\n'
        '          zipLink.setAttribute("href", zipUrlFor(entry.path, state.zipIncludeEnv));\n'
        '          zipLink.setAttribute("data-hc-action", "download-zip");\n'
        '          zipLink.setAttribute("data-hc-zip-path", entry.path);\n'
        '          zipLink.setAttribute("title", t("files.actionZipTitle"));\n'
        '          zipLink.textContent = t("files.actionZip");\n'
        "          actions.appendChild(zipLink);\n"
        "        } else {\n"
        '          var dl = document.createElement("a");\n'
        '          dl.className = "hc-btn xs";\n'
        '          dl.setAttribute("href", downloadUrlFor(entry.path));\n'
        '          dl.setAttribute("data-hc-action", "download");\n'
        '          dl.setAttribute("title", t("files.actionDownload"));\n'
        '          dl.textContent = "↓";\n'
        "          actions.appendChild(dl);\n"
        "        }\n"
        '        var renameBtn = document.createElement("button");\n'
        '        renameBtn.setAttribute("type", "button");\n'
        '        renameBtn.className = "hc-btn xs";\n'
        '        renameBtn.setAttribute("data-hc-action", "rename");\n'
        '        renameBtn.textContent = t("files.actionRename");\n'
        '        renameBtn.addEventListener("click", function (ev) {\n'
        '          if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();\n'
        "          promptRename(entry);\n"
        "        });\n"
        '        var deleteBtn = document.createElement("button");\n'
        '        deleteBtn.setAttribute("type", "button");\n'
        '        deleteBtn.className = "hc-btn xs danger";\n'
        '        deleteBtn.setAttribute("data-hc-action", "delete");\n'
        '        deleteBtn.textContent = t("files.actionDelete");\n'
        '        deleteBtn.addEventListener("click", function (ev) {\n'
        '          if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();\n'
        "          promptDelete(entry);\n"
        "        });\n"
        "        actions.appendChild(renameBtn);\n"
        "        actions.appendChild(deleteBtn);\n"
        "        row.appendChild(actions);\n"
        "        listEl.appendChild(row);\n"
        "      })(entries[i]);\n"
        "    }\n"
        "  }\n"
        "\n"
        "  function loadDirectory(dirPath) {\n"
        '    var target = dirPath || "";\n'
        '    var url = "/api/files/list?path=" + encodeURIComponent(target) + (state.showHidden ? "&show_hidden=1" : "");\n'
        "    return apiFetch(url).then(function (res) {\n"
        "      if (!res.ok) {\n"
        '        showStatus(res.data.error || t("files.errorGeneric"), "err");\n'
        "        return null;\n"
        "      }\n"
        '      state.dir = res.data.path || "";\n'
        "      state.listing = res.data;\n"
        "      renderDirectory(res.data);\n"
        "      return res.data;\n"
        "    }).catch(function () {\n"
        '      showStatus(t("files.errorNetwork"), "err");\n'
        "      return null;\n"
        "    });\n"
        "  }\n"
        "\n"
        "  function openFile(relPath) {\n"
        '    var url = "/api/files/read?path=" + encodeURIComponent(relPath);\n'
        "    return apiFetch(url).then(function (res) {\n"
        "      if (!res.ok) {\n"
        '        var code = res.data && res.data.code;\n'
        '        if (code === "binary_file" || code === "file_too_large") {\n'
        "          state.activeFile = relPath;\n"
        '          state.originalContent = "";\n'
        '          state.draftContent = "";\n'
        "          state.dirty = false;\n"
        "          state.isEnv = false;\n"
        "          state.isEnvExample = false;\n"
        "          state.gitignore = null;\n"
        '          state.fileMode = "";\n'
        "          state.fallback = { code: code, error: res.data.error || \"\" };\n"
        "          renderEditorView();\n"
        "          if (state.listing) renderDirectory(state.listing);\n"
        "          return null;\n"
        "        }\n"
        '        showStatus(res.data.error || t("files.errorGeneric"), "err");\n'
        "        return null;\n"
        "      }\n"
        "      var d = res.data;\n"
        "      state.activeFile = d.path;\n"
        '      state.originalContent = typeof d.content === "string" ? d.content : "";\n'
        "      state.draftContent = state.originalContent;\n"
        "      state.dirty = false;\n"
        "      state.fallback = null;\n"
        "      state.isEnv = Boolean(d.is_env);\n"
        "      state.isEnvExample = Boolean(d.is_env_example);\n"
        '      state.envMode = (state.isEnv && !state.isEnvExample) ? "masked" : "raw";\n'
        "      state.revealAll = false;\n"
        "      state.revealedRows = {};\n"
        "      state.envLines = state.isEnv ? parseEnvContent(state.draftContent) : [];\n"
        "      state.gitignore = d.gitignore || null;\n"
        '      state.fileMode = d.mode || "";\n'
        "      renderEditorView();\n"
        "      if (state.listing) renderDirectory(state.listing);\n"
        "      return d;\n"
        "    }).catch(function () {\n"
        '      showStatus(t("files.errorNetwork"), "err");\n'
        "      return null;\n"
        "    });\n"
        "  }\n"
        "\n"
        "  function saveActiveFile() {\n"
        "    if (!state.activeFile || state.fallback || state.saving) return Promise.resolve(null);\n"
        "    state.saving = true;\n"
        "    updateDirtyState();\n"
        '    return apiFetch("/api/files/write", {\n'
        '      method: "POST",\n'
        "      headers: JSON_HEADERS,\n"
        "      body: JSON.stringify({ path: state.activeFile, content: state.draftContent })\n"
        "    }).then(function (res) {\n"
        "      state.saving = false;\n"
        "      if (!res.ok) {\n"
        '        showStatus(res.data.error || t("files.errorGeneric"), "err");\n'
        "        updateDirtyState();\n"
        "        return null;\n"
        "      }\n"
        "      state.originalContent = state.draftContent;\n"
        "      state.dirty = false;\n"
        '      state.fileMode = res.data.mode || state.fileMode;\n'
        "      if (res.data.gitignore !== undefined) {\n"
        "        state.gitignore = res.data.gitignore;\n"
        "      }\n"
        "      if (state.isEnv) {\n"
        "        state.envLines = parseEnvContent(state.draftContent);\n"
        "      }\n"
        "      renderEditorView();\n"
        '      showStatus(t("files.saved"), "ok");\n'
        "      loadDirectory(state.dir);\n"
        "      return res.data;\n"
        "    }).catch(function () {\n"
        "      state.saving = false;\n"
        "      updateDirtyState();\n"
        '      showStatus(t("files.errorNetwork"), "err");\n'
        "      return null;\n"
        "    });\n"
        "  }\n"
        "\n"
        "  function createEnvFromExample(examplePath, envPath) {\n"
        '    return apiFetch("/api/files/read?path=" + encodeURIComponent(examplePath)).then(function (readRes) {\n'
        "      if (!readRes.ok) {\n"
        '        showStatus(readRes.data.error || t("files.errorGeneric"), "err");\n'
        "        return null;\n"
        "      }\n"
        '      return apiFetch("/api/files/write", {\n'
        '        method: "POST",\n'
        "        headers: JSON_HEADERS,\n"
        '        body: JSON.stringify({ path: envPath, content: readRes.data.content || "", create_only: true })\n'
        "      }).then(function (writeRes) {\n"
        "        if (!writeRes.ok) {\n"
        '          showStatus(writeRes.data.error || t("files.errorGeneric"), "err");\n'
        "          return null;\n"
        "        }\n"
        '        showStatus(t("files.statusCreatedEnv"), "ok");\n'
        "        return loadDirectory(state.dir).then(function () {\n"
        "          return openFile(writeRes.data.path || envPath);\n"
        "        });\n"
        "      });\n"
        "    }).catch(function () {\n"
        '      showStatus(t("files.errorNetwork"), "err");\n'
        "      return null;\n"
        "    });\n"
        "  }\n"
        "\n"
        "  function fixEnvGitignore() {\n"
        "    if (!state.activeFile || !gitignoreFixBtn) return Promise.resolve(null);\n"
        "    gitignoreFixBtn.disabled = true;\n"
        '    gitignoreFixBtn.textContent = t("files.gitignoreFixing");\n'
        '    return apiFetch("/api/files/env-gitignore", {\n'
        '      method: "POST",\n'
        "      headers: JSON_HEADERS,\n"
        "      body: JSON.stringify({ path: state.activeFile })\n"
        "    }).then(function (res) {\n"
        "      if (!res.ok) {\n"
        "        gitignoreFixBtn.disabled = false;\n"
        '        gitignoreFixBtn.textContent = t("files.gitignoreFixBtn");\n'
        '        showStatus(res.data.error || t("files.errorGeneric"), "err");\n'
        "        return null;\n"
        "      }\n"
        "      state.gitignore = res.data;\n"
        "      renderGitignoreBanner();\n"
        '      showStatus(t("files.gitignoreFixed"), "ok");\n'
        "      loadDirectory(state.dir);\n"
        "      return res.data;\n"
        "    }).catch(function () {\n"
        "      gitignoreFixBtn.disabled = false;\n"
        '      gitignoreFixBtn.textContent = t("files.gitignoreFixBtn");\n'
        '      showStatus(t("files.errorNetwork"), "err");\n'
        "      return null;\n"
        "    });\n"
        "  }\n"
        "\n"
        "  function uploadFiles(fileList) {\n"
        "    if (!fileList || fileList.length === 0) return Promise.resolve(null);\n"
        '    if (typeof window.FormData !== "function") return Promise.resolve(null);\n'
        "    var form = new window.FormData();\n"
        "    for (var i = 0; i < fileList.length; i++) {\n"
        '      form.append("file", fileList[i], fileList[i].name || "upload");\n'
        "    }\n"
        '    showStatus(t("upload.uploading"), "");\n'
        '    var url = "/api/files/upload?path=" + encodeURIComponent(state.dir || "");\n'
        "    return apiFetch(url, {\n"
        '      method: "POST",\n'
        "      headers: CSRF_HEADERS,\n"
        "      body: form\n"
        "    }).then(function (res) {\n"
        "      if (!res.ok) {\n"
        '        var msg = res.status === 413 ? t("upload.errorTooLarge") : (res.data.error || t("upload.errorGeneric"));\n'
        '        showStatus(msg, "err");\n'
        "        return null;\n"
        "      }\n"
        '      showStatus(t("files.statusUploaded") + " (" + ((res.data.files && res.data.files.length) || 0) + ")", "ok");\n'
        "      return loadDirectory(state.dir);\n"
        "    }).catch(function () {\n"
        '      showStatus(t("files.errorNetwork"), "err");\n'
        "      return null;\n"
        "    });\n"
        "  }\n"
        "\n"
        "  function promptNewFolder() {\n"
        "    openModal({\n"
        '      title: t("files.modalNewFolderTitle"),\n'
        "      input: true,\n"
        '      inputPlaceholder: t("files.modalNewFolderPlaceholder"),\n'
        '      confirmLabel: t("files.modalNewFolderBtn"),\n'
        "      onConfirm: function (value) {\n"
        '        var name = (value || "").trim();\n'
        "        if (!name) return;\n"
        "        closeModal();\n"
        '        apiFetch("/api/files/mkdir", {\n'
        '          method: "POST",\n'
        "          headers: JSON_HEADERS,\n"
        "          body: JSON.stringify({ dir: state.dir, name: name })\n"
        "        }).then(function (res) {\n"
        "          if (!res.ok) {\n"
        '            showStatus(res.data.error || t("files.errorGeneric"), "err");\n'
        "            return;\n"
        "          }\n"
        '          showStatus(t("files.statusCreatedFolder"), "ok");\n'
        "          loadDirectory(state.dir);\n"
        "        }).catch(function () {\n"
        '          showStatus(t("files.errorNetwork"), "err");\n'
        "        });\n"
        "      }\n"
        "    });\n"
        "  }\n"
        "\n"
        "  function promptNewFile() {\n"
        "    openModal({\n"
        '      title: t("files.modalNewFileTitle"),\n'
        "      input: true,\n"
        '      inputPlaceholder: t("files.modalNewFilePlaceholder"),\n'
        '      confirmLabel: t("files.modalNewFileBtn"),\n'
        "      onConfirm: function (value) {\n"
        '        var name = (value || "").trim();\n'
        "        if (!name) return;\n"
        "        closeModal();\n"
        '        var fullPath = state.dir ? state.dir + "/" + name : name;\n'
        '        apiFetch("/api/files/write", {\n'
        '          method: "POST",\n'
        "          headers: JSON_HEADERS,\n"
        '          body: JSON.stringify({ path: fullPath, content: "", create_only: true })\n'
        "        }).then(function (res) {\n"
        "          if (!res.ok) {\n"
        '            showStatus(res.data.error || t("files.errorGeneric"), "err");\n'
        "            return;\n"
        "          }\n"
        "          loadDirectory(state.dir).then(function () {\n"
        "            openFile(res.data.path || fullPath);\n"
        "          });\n"
        "        }).catch(function () {\n"
        '          showStatus(t("files.errorNetwork"), "err");\n'
        "        });\n"
        "      }\n"
        "    });\n"
        "  }\n"
        "\n"
        "  function promptRename(entry) {\n"
        "    openModal({\n"
        '      title: t("files.modalRenameTitle"),\n'
        "      targetText: entry.path,\n"
        "      input: true,\n"
        "      inputValue: entry.name,\n"
        '      inputPlaceholder: t("files.modalRenamePlaceholder"),\n'
        '      confirmLabel: t("files.modalRenameBtn"),\n'
        "      onConfirm: function (value) {\n"
        '        var nextName = (value || "").trim();\n'
        "        if (!nextName || nextName === entry.name) {\n"
        "          closeModal();\n"
        "          return;\n"
        "        }\n"
        "        closeModal();\n"
        '        apiFetch("/api/files/rename", {\n'
        '          method: "POST",\n'
        "          headers: JSON_HEADERS,\n"
        "          body: JSON.stringify({ path: entry.path, new_name: nextName })\n"
        "        }).then(function (res) {\n"
        "          if (!res.ok) {\n"
        '            showStatus(res.data.error || t("files.errorGeneric"), "err");\n'
        "            return;\n"
        "          }\n"
        "          if (state.activeFile === entry.path) {\n"
        "            state.activeFile = res.data.path;\n"
        "            renderEditorView();\n"
        '          } else if (state.activeFile && state.activeFile.indexOf(entry.path + "/") === 0) {\n'
        "            state.activeFile = res.data.path + state.activeFile.slice(entry.path.length);\n"
        "            renderEditorView();\n"
        "          }\n"
        '          showStatus(t("files.statusRenamed"), "ok");\n'
        "          loadDirectory(state.dir);\n"
        "        }).catch(function () {\n"
        '          showStatus(t("files.errorNetwork"), "err");\n'
        "        });\n"
        "      }\n"
        "    });\n"
        "  }\n"
        "\n"
        "  function promptDelete(entry) {\n"
        '    var isDir = entry.type === "dir";\n'
        "    openModal({\n"
        '      title: t("files.modalDeleteTitle"),\n'
        '      body: t(isDir ? "files.modalDeleteBodyDir" : "files.modalDeleteBodyFile"),\n'
        '      targetText: "/workspace/" + entry.path,\n'
        '      confirmLabel: t("files.modalDeleteBtn"),\n'
        "      danger: true,\n"
        "      onConfirm: function () {\n"
        "        closeModal();\n"
        '        apiFetch("/api/files/delete", {\n'
        '          method: "POST",\n'
        "          headers: JSON_HEADERS,\n"
        "          body: JSON.stringify({ path: entry.path })\n"
        "        }).then(function (res) {\n"
        "          if (!res.ok) {\n"
        '            showStatus(res.data.error || t("files.errorGeneric"), "err");\n'
        "            return;\n"
        "          }\n"
        '          if (state.activeFile === entry.path || (state.activeFile && state.activeFile.indexOf(entry.path + "/") === 0)) {\n'
        "            state.activeFile = null;\n"
        "            state.dirty = false;\n"
        "            state.fallback = null;\n"
        "            renderEditorView();\n"
        "          }\n"
        '          showStatus(t("files.statusDeleted"), "ok");\n'
        "          loadDirectory(state.dir);\n"
        "        }).catch(function () {\n"
        '          showStatus(t("files.errorNetwork"), "err");\n'
        "        });\n"
        "      }\n"
        "    });\n"
        "  }\n"
        "\n"
        "  // Event wiring\n"
        "  if (hiddenToggleBtn) {\n"
        '    hiddenToggleBtn.addEventListener("click", function () {\n'
        "      state.showHidden = !state.showHidden;\n"
        "      loadDirectory(state.dir);\n"
        "    });\n"
        "  }\n"
        "  if (uploadsShortcutBtn) {\n"
        '    uploadsShortcutBtn.addEventListener("click", function () {\n'
        '      loadDirectory(".uploads");\n'
        "    });\n"
        "  }\n"
        "  if (downloadsShortcutBtn) {\n"
        '    downloadsShortcutBtn.addEventListener("click", function () {\n'
        '      loadDirectory(".downloads");\n'
        "    });\n"
        "  }\n"
        "  if (newFolderBtn) {\n"
        '    newFolderBtn.addEventListener("click", promptNewFolder);\n'
        "  }\n"
        "  if (newFileBtn) {\n"
        '    newFileBtn.addEventListener("click", function () {\n'
        "      guardUnsaved(promptNewFile);\n"
        "    });\n"
        "  }\n"
        "  if (refreshBtn) {\n"
        '    refreshBtn.addEventListener("click", function () {\n'
        "      loadDirectory(state.dir);\n"
        "    });\n"
        "  }\n"
        "  if (zipIncludeEnvInput) {\n"
        "    zipIncludeEnvInput.checked = false;\n"
        '    zipIncludeEnvInput.addEventListener("change", function () {\n'
        "      state.zipIncludeEnv = Boolean(zipIncludeEnvInput.checked);\n"
        "      syncZipControls();\n"
        "    });\n"
        "  }\n"
        "  syncZipControls();\n"
        "  if (uploadInput) {\n"
        '    uploadInput.addEventListener("change", function () {\n'
        "      var files = uploadInput.files;\n"
        "      if (files && files.length > 0) {\n"
        "        var list = [];\n"
        "        for (var i = 0; i < files.length; i++) list.push(files[i]);\n"
        '        uploadInput.value = "";\n'
        "        uploadFiles(list);\n"
        "      }\n"
        "    });\n"
        "  }\n"
        "  if (browserPane) {\n"
        "    var dragDepth = 0;\n"
        "    function hasFilesTransfer(ev) {\n"
        "      var dt = ev && ev.dataTransfer;\n"
        "      if (!dt || !dt.types) return false;\n"
        "      for (var i = 0; i < dt.types.length; i++) {\n"
        '        if (dt.types[i] === "Files") return true;\n'
        "      }\n"
        "      return false;\n"
        "    }\n"
        '    browserPane.addEventListener("dragenter", function (ev) {\n'
        "      if (!hasFilesTransfer(ev)) return;\n"
        "      ev.preventDefault();\n"
        "      dragDepth += 1;\n"
        '      browserPane.classList.add("is-drop-active");\n'
        "    });\n"
        '    browserPane.addEventListener("dragover", function (ev) {\n'
        "      if (!hasFilesTransfer(ev)) return;\n"
        "      ev.preventDefault();\n"
        "    });\n"
        '    browserPane.addEventListener("dragleave", function (ev) {\n'
        "      if (!hasFilesTransfer(ev)) return;\n"
        "      dragDepth = Math.max(0, dragDepth - 1);\n"
        '      if (dragDepth === 0) browserPane.classList.remove("is-drop-active");\n'
        "    });\n"
        '    browserPane.addEventListener("drop", function (ev) {\n'
        "      if (!hasFilesTransfer(ev)) return;\n"
        "      ev.preventDefault();\n"
        "      ev.stopPropagation();\n"
        "      dragDepth = 0;\n"
        '      browserPane.classList.remove("is-drop-active");\n'
        "      var files = ev.dataTransfer && ev.dataTransfer.files;\n"
        "      if (files && files.length > 0) uploadFiles(files);\n"
        "    });\n"
        "  }\n"
        "  if (envBarBtn) {\n"
        '    envBarBtn.addEventListener("click", function () {\n'
        '      var action = envBarBtn.getAttribute("data-hc-action");\n'
        '      var target = envBarBtn.getAttribute("data-hc-env-target") || ".env";\n'
        '      if (action === "edit-env") {\n'
        "        guardUnsaved(function () { openFile(target); });\n"
        '      } else if (action === "create-env-from-example") {\n'
        '        var example = envBarBtn.getAttribute("data-hc-env-example") || ".env.example";\n'
        "        guardUnsaved(function () { createEnvFromExample(example, target); });\n"
        "      }\n"
        "    });\n"
        "  }\n"
        '  editorTextarea.addEventListener("input", function () {\n'
        "    state.draftContent = editorTextarea.value;\n"
        "    if (state.isEnv) {\n"
        "      state.envLines = parseEnvContent(state.draftContent);\n"
        "    }\n"
        "    updateDirtyState();\n"
        "  });\n"
        '  editorTextarea.addEventListener("keydown", function (ev) {\n'
        '    if ((ev.ctrlKey || ev.metaKey) && (ev.key === "s" || ev.key === "S")) {\n'
        "      ev.preventDefault();\n"
        "      if (state.dirty) saveActiveFile();\n"
        "    }\n"
        "  });\n"
        "  if (editorSaveBtn) {\n"
        '    editorSaveBtn.addEventListener("click", saveActiveFile);\n'
        "  }\n"
        "  if (editorRevertBtn) {\n"
        '    editorRevertBtn.addEventListener("click", function () {\n'
        "      state.draftContent = state.originalContent;\n"
        "      if (state.isEnv) {\n"
        "        state.envLines = parseEnvContent(state.draftContent);\n"
        "      }\n"
        "      renderEditorView();\n"
        "    });\n"
        "  }\n"
        "  if (editorCloseBtn) {\n"
        '    editorCloseBtn.addEventListener("click", function () {\n'
        "      guardUnsaved(function () {\n"
        "        state.activeFile = null;\n"
        "        state.dirty = false;\n"
        "        state.fallback = null;\n"
        "        renderEditorView();\n"
        "        if (state.listing) renderDirectory(state.listing);\n"
        "      });\n"
        "    });\n"
        "  }\n"
        "  if (gitignoreFixBtn) {\n"
        '    gitignoreFixBtn.addEventListener("click", fixEnvGitignore);\n'
        "  }\n"
        "  if (envTabMasked) {\n"
        '    envTabMasked.addEventListener("click", function () {\n'
        '      if (state.envMode === "masked") return;\n'
        "      state.envLines = parseEnvContent(state.draftContent);\n"
        '      state.envMode = "masked";\n'
        "      renderEditorView();\n"
        "    });\n"
        "  }\n"
        "  if (envTabRaw) {\n"
        '    envTabRaw.addEventListener("click", function () {\n'
        '      if (state.envMode === "raw") return;\n'
        '      state.envMode = "raw";\n'
        "      renderEditorView();\n"
        "    });\n"
        "  }\n"
        "  if (envRevealAllBtn) {\n"
        '    envRevealAllBtn.addEventListener("click", function () {\n'
        "      state.revealAll = !state.revealAll;\n"
        "      state.revealedRows = {};\n"
        "      renderEditorView();\n"
        "    });\n"
        "  }\n"
        "  if (envAddVarBtn) {\n"
        '    envAddVarBtn.addEventListener("click", function () {\n'
        '      state.envLines.push({ type: "kv", prefix: "", key: "", value: "", quote: "", raw: "=", dirty: true });\n'
        "      state.draftContent = serializeEnvLines(state.envLines);\n"
        "      editorTextarea.value = state.draftContent;\n"
        "      renderEditorView();\n"
        "    });\n"
        "  }\n"
        "  if (modalCancel) {\n"
        '    modalCancel.addEventListener("click", closeModal);\n'
        "  }\n"
        "  if (modalConfirm) {\n"
        '    modalConfirm.addEventListener("click", function () {\n'
        "      if (typeof state.modalHandler === \"function\") {\n"
        "        state.modalHandler(modalInput ? modalInput.value : \"\");\n"
        "      } else {\n"
        "        closeModal();\n"
        "      }\n"
        "    });\n"
        "  }\n"
        "  if (modalInput) {\n"
        '    modalInput.addEventListener("keydown", function (ev) {\n'
        '      if (ev.key === "Enter" && typeof state.modalHandler === "function") {\n'
        "        ev.preventDefault();\n"
        "        state.modalHandler(modalInput.value);\n"
        '      } else if (ev.key === "Escape") {\n'
        "        closeModal();\n"
        "      }\n"
        "    });\n"
        "  }\n"
        '  window.addEventListener("beforeunload", function (ev) {\n'
        "    if (!state.dirty) return;\n"
        "    ev.preventDefault();\n"
        '    ev.returnValue = "";\n'
        "  });\n"
        '  if (window.HolyClauderI18n && typeof window.HolyClauderI18n.subscribe === "function") {\n'
        "    window.HolyClauderI18n.subscribe(function () {\n"
        "      if (state.listing) renderDirectory(state.listing);\n"
        "      renderEditorView();\n"
        "    });\n"
        "  }\n"
        "\n"
        "  window.HolyClauderFiles = {\n"
        "    getState: function () { return state; },\n"
        "    loadDirectory: loadDirectory,\n"
        "    openFile: openFile,\n"
        "    zipUrlFor: zipUrlFor,\n"
        "    parseEnvContent: parseEnvContent,\n"
        "    serializeEnvLines: serializeEnvLines\n"
        "  };\n"
        "\n"
        "  // Deep-link support: /files?path=myapp&edit=myapp/.env\n"
        "  var initialDir = \"\";\n"
        "  var initialFile = \"\";\n"
        '  if (window.location && typeof window.location.search === "string" && window.location.search.length > 1) {\n'
        "    var query = window.location.search.slice(1).split(\"&\");\n"
        "    for (var q = 0; q < query.length; q++) {\n"
        '      var parts = query[q].split("=");\n'
        "      var k = decodeURIComponent(parts[0] || \"\");\n"
        '      var v = decodeURIComponent((parts.slice(1).join("=") || "").replace(/\\+/g, " "));\n'
        '      if (k === "path") initialDir = v;\n'
        '      else if (k === "edit" || k === "file") initialFile = v;\n'
        "    }\n"
        "  }\n"
        "  if (!initialDir && initialFile && initialFile.indexOf(\"/\") !== -1) {\n"
        '    initialDir = initialFile.slice(0, initialFile.lastIndexOf("/"));\n'
        "  }\n"
        "  loadDirectory(initialDir).then(function () {\n"
        "    if (initialFile) openFile(initialFile);\n"
        "  });\n"
        "})();\n"
        "</script>"
    )


def render_files_html(lang: str = DEFAULT_LANG) -> str:
    """Render the authenticated ``/files`` browser and plain-text / masked ``.env`` editor."""
    t = lambda key: escape(translate(key, lang))
    bar = render_mission_control_bar(
        active_tab="files", include_terminal_controls=False, lang=lang
    )
    css = mission_control_css(terminal_mode=False) + _files_css()

    return (
        f'<!doctype html>\n<html lang="{escape(lang, quote=True)}" data-i18n-page-title="page.filesTitle">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">\n'
        f"<title>{t('page.filesTitle')}</title>\n"
        f"{render_theme_bootstrap_script()}\n"
        f"<style>{css}</style>\n"
        "</head>\n"
        "<body>\n"
        f"{bar}\n"
        f'<main class="{FILES_PAGE_MARKER} hc-files-main">\n'
        '  <div class="hc-files-head">\n'
        '    <div class="hc-files-head-copy">\n'
        f'      <h1 class="hc-files-title"><span aria-hidden="true">📁</span> <span data-i18n="files.title">{t("files.title")}</span></h1>\n'
        f'      <p class="hc-files-sub" data-i18n="files.subtitle">{t("files.subtitle")}</p>\n'
        "    </div>\n"
        '    <div class="hc-files-status" role="status" aria-live="polite">\n'
        '      <span id="hc-files-status-pill" class="hc-files-status-pill" hidden></span>\n'
        "    </div>\n"
        "  </div>\n"
        '  <div class="hc-files-layout">\n'
        '    <section id="hc-files-browser" class="hc-panel" data-hc-slot="files-browser">\n'
        '      <div class="hc-pane-head">\n'
        '        <div class="hc-crumbs-row">\n'
        '          <nav id="hc-files-crumbs" class="hc-crumbs" aria-label="Breadcrumb"></nav>\n'
        f'          <button type="button" id="hc-files-uploads-btn" class="hc-btn xs" data-hc-action="jump-uploads" title="{t("files.uploadsShortcutTitle")}" data-i18n-title="files.uploadsShortcutTitle"><span aria-hidden="true">📎</span> <span data-i18n="files.uploadsShortcut">{t("files.uploadsShortcut")}</span></button>\n'
        f'          <button type="button" id="hc-files-downloads-btn" class="hc-btn xs" data-hc-action="jump-downloads" title="{t("files.downloadsShortcutTitle")}" data-i18n-title="files.downloadsShortcutTitle"><span aria-hidden="true">⬇</span> <span data-i18n="files.downloadsShortcut">{t("files.downloadsShortcut")}</span></button>\n'
        "        </div>\n"
        '        <div class="hc-toolbar">\n'
        f'          <label class="hc-btn primary sm" for="hc-files-upload-input" title="{t("files.uploadTitle")}" data-i18n-title="files.uploadTitle"><span aria-hidden="true">⬆</span> <span data-i18n="files.upload">{t("files.upload")}</span></label>\n'
        '          <input id="hc-files-upload-input" class="hc-upload-input" type="file" multiple>\n'
        f'          <button type="button" id="hc-files-mkdir-btn" class="hc-btn sm" data-hc-action="mkdir"><span aria-hidden="true">📁</span> <span data-i18n="files.newFolder">{t("files.newFolder")}</span></button>\n'
        f'          <button type="button" id="hc-files-newfile-btn" class="hc-btn sm" data-hc-action="new-file"><span aria-hidden="true">＋</span> <span data-i18n="files.newFile">{t("files.newFile")}</span></button>\n'
        f'          <button type="button" id="hc-files-hidden-toggle" class="hc-btn sm" data-hc-action="toggle-hidden" aria-pressed="false" data-i18n="files.showHidden">{t("files.showHidden")}</button>\n'
        f'          <button type="button" id="hc-files-refresh-btn" class="hc-btn sm" data-hc-action="refresh" data-i18n="files.refresh">{t("files.refresh")}</button>\n'
        '          <span class="hc-slot-dir-actions" data-hc-slot="files-dir-actions">\n'
        f'            <a id="hc-files-zip-btn" class="hc-btn sm" href="/api/files/zip?path=&amp;include_env=0" data-hc-action="download-zip" data-hc-zip-path="" title="{t("files.downloadZipTitle")}" data-i18n-title="files.downloadZipTitle"><span aria-hidden="true">📦</span> <span data-i18n="files.downloadZip">{t("files.downloadZip")}</span></a>\n'
        f'            <label id="hc-files-zip-env-label" class="hc-zip-env-toggle" title="{t("files.includeEnvTitle")}" data-i18n-title="files.includeEnvTitle"><input id="hc-files-zip-include-env" type="checkbox" data-hc-action="toggle-zip-include-env"> <span data-i18n="files.includeEnv">{t("files.includeEnv")}</span></label>\n'
        "          </span>\n"
        "        </div>\n"
        "      </div>\n"
        '      <div id="hc-files-env-bar" class="hc-env-bar" hidden>\n'
        '        <span id="hc-files-env-copy" class="hc-env-bar-copy"></span>\n'
        f'        <button type="button" id="hc-files-env-action" class="hc-btn primary sm" data-hc-action="edit-env">{t("files.editEnv")}</button>\n'
        "      </div>\n"
        '      <div id="hc-files-list" class="hc-file-list" data-hc-slot="files-list">\n'
        f'        <div class="hc-list-empty" data-i18n="files.loading">{t("files.loading")}</div>\n'
        "      </div>\n"
        f'      <div class="hc-drop-banner" aria-hidden="true" data-i18n="files.dropHint">{t("files.dropHint")}</div>\n'
        "    </section>\n"
        '    <section id="hc-files-editor-panel" class="hc-panel" data-hc-slot="files-editor">\n'
        '      <div id="hc-editor-empty" class="hc-editor-empty">\n'
        f'        <div class="hc-editor-empty-title" data-i18n="files.editorEmptyTitle">{t("files.editorEmptyTitle")}</div>\n'
        f'        <div class="hc-editor-empty-body" data-i18n="files.editorEmptyBody">{t("files.editorEmptyBody")}</div>\n'
        "      </div>\n"
        '      <div id="hc-editor-wrap" class="hc-editor-wrap" hidden>\n'
        '        <div class="hc-editor-head">\n'
        '          <div class="hc-editor-title-wrap">\n'
        '            <span id="hc-editor-path" class="hc-editor-path"></span>\n'
        '            <span id="hc-editor-mode-chip" class="hc-chip" hidden></span>\n'
        '            <span id="hc-editor-lines-chip" class="hc-chip"></span>\n'
        f'            <span id="hc-editor-dirty-chip" class="hc-chip warn" hidden data-i18n="files.unsaved">{t("files.unsaved")}</span>\n'
        "          </div>\n"
        '          <div class="hc-editor-actions">\n'
        f'            <button type="button" id="hc-editor-save" class="hc-btn primary sm" disabled data-hc-action="save" data-i18n="files.save">{t("files.save")}</button>\n'
        f'            <button type="button" id="hc-editor-revert" class="hc-btn sm" disabled data-hc-action="revert" data-i18n="files.revert">{t("files.revert")}</button>\n'
        f'            <a id="hc-editor-download" class="hc-btn sm" href="#" data-hc-action="editor-download" data-i18n="files.actionDownload">{t("files.actionDownload")}</a>\n'
        f'            <button type="button" id="hc-editor-close" class="hc-btn sm" data-hc-action="close-editor" data-i18n="files.close">{t("files.close")}</button>\n'
        "          </div>\n"
        "        </div>\n"
        '        <div id="hc-env-gitignore-banner" class="hc-gitignore-banner" role="alert" hidden>\n'
        '          <div class="hc-gitignore-copy">\n'
        f'            <div class="hc-gitignore-title" data-i18n="files.gitignoreWarningTitle">{t("files.gitignoreWarningTitle")}</div>\n'
        f'            <div class="hc-gitignore-body" data-i18n="files.gitignoreWarningBody">{t("files.gitignoreWarningBody")}</div>\n'
        f'            <div id="hc-env-gitignore-tracked" class="hc-gitignore-tracked" hidden data-i18n="files.gitignoreTrackedNote">{t("files.gitignoreTrackedNote")}</div>\n'
        "          </div>\n"
        f'          <button type="button" id="hc-env-gitignore-fix" class="hc-btn warn sm" data-hc-action="fix-gitignore" data-i18n="files.gitignoreFixBtn">{t("files.gitignoreFixBtn")}</button>\n'
        "        </div>\n"
        '        <div id="hc-env-mode-bar" class="hc-env-mode-bar" hidden>\n'
        '          <div class="hc-env-tabs">\n'
        f'            <button type="button" id="hc-env-tab-masked" class="hc-btn xs active" data-hc-env-mode="masked" aria-pressed="true" data-i18n="files.modeMasked">{t("files.modeMasked")}</button>\n'
        f'            <button type="button" id="hc-env-tab-raw" class="hc-btn xs" data-hc-env-mode="raw" aria-pressed="false" data-i18n="files.modeRaw">{t("files.modeRaw")}</button>\n'
        "          </div>\n"
        '          <div class="hc-env-tabs">\n'
        f'            <button type="button" id="hc-env-reveal-all" class="hc-btn xs" data-hc-action="toggle-reveal-all" aria-pressed="false" data-i18n="files.revealAll">{t("files.revealAll")}</button>\n'
        f'            <button type="button" id="hc-env-add-var" class="hc-btn xs" data-hc-action="env-add-row" data-i18n="files.addVar">{t("files.addVar")}</button>\n'
        "          </div>\n"
        "        </div>\n"
        '        <div id="hc-env-kv-wrap" class="hc-env-kv-wrap" hidden>\n'
        f'          <div class="hc-env-masked-note" data-i18n="files.maskedNotice">{t("files.maskedNotice")}</div>\n'
        '          <div id="hc-env-kv-list" class="hc-env-kv-list"></div>\n'
        "        </div>\n"
        '        <textarea id="hc-editor-textarea" class="hc-editor-textarea" spellcheck="false" autocapitalize="off" autocomplete="off"></textarea>\n'
        '        <div id="hc-editor-fallback" class="hc-fallback" hidden>\n'
        '          <div id="hc-fallback-title" class="hc-fallback-title"></div>\n'
        '          <div id="hc-fallback-body" class="hc-fallback-body"></div>\n'
        f'          <a id="hc-fallback-download" class="hc-btn primary" href="#" data-i18n="files.fallbackDownload">{t("files.fallbackDownload")}</a>\n'
        "        </div>\n"
        "      </div>\n"
        "    </section>\n"
        "  </div>\n"
        "</main>\n"
        '<div id="hc-files-modal" class="hc-modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="hc-modal-title" hidden>\n'
        '  <div class="hc-modal">\n'
        '    <h2 id="hc-modal-title" class="hc-modal-title"></h2>\n'
        '    <p id="hc-modal-body" class="hc-modal-body"></p>\n'
        '    <div id="hc-modal-target" class="hc-modal-target" hidden></div>\n'
        '    <input id="hc-modal-input" class="hc-input hc-modal-input" type="text" autocomplete="off" spellcheck="false" hidden>\n'
        '    <div class="hc-modal-actions">\n'
        f'      <button type="button" id="hc-modal-cancel" class="hc-btn" data-hc-modal-action="cancel" data-i18n="files.modalCancel">{t("files.modalCancel")}</button>\n'
        f'      <button type="button" id="hc-modal-confirm" class="hc-btn primary" data-hc-modal-action="confirm" data-i18n="files.modalConfirm">{t("files.modalConfirm")}</button>\n'
        "    </div>\n"
        "  </div>\n"
        "</div>\n"
        f"{render_i18n_script()}\n"
        f"{_files_script()}\n"
        "</body>\n"
        "</html>\n"
    )
