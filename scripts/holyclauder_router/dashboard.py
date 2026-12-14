"""Variant A Dashboard renderer for the HolyClauder terminal router (GET /)."""
from __future__ import annotations

from html import escape
import json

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

DASHBOARD_MARKER = "hc-dashboard"
CHECKLIST_COLLAPSE_STORAGE_KEY = "holyclauder.checklist.collapsed"


def _dashboard_css() -> str:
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
        "a,button{font:inherit;color:inherit}"
        ".hc-dash-main{"
        "max-width:1120px;width:100%;margin:0 auto;"
        "padding:18px 16px 40px;display:flex;flex-direction:column;gap:16px"
        "}"
        ".hc-card{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);padding:16px}"
        ".hc-card-head{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:12px}"
        ".hc-card-title{margin:0;font-size:15px;font-weight:600;display:flex;align-items:center;gap:8px}"
        ".hc-card-head-right{display:flex;align-items:center;gap:8px;flex-wrap:wrap}"
        ".hc-badge{display:inline-flex;align-items:center;gap:6px;font-size:12px;padding:3px 9px;border-radius:999px;border:1px solid var(--border);background:var(--surface-2);color:var(--muted)}"
        ".hc-badge.ok{border-color:var(--ok-soft-border);background:var(--ok-soft-bg);color:var(--ok-soft-text)}"
        ".hc-badge.warn{border-color:var(--warn-soft-border);background:var(--warn-soft-bg);color:var(--warn-soft-text)}"
        ".hc-badge.err{border-color:var(--err-soft-border);background:var(--err-soft-bg);color:var(--err-soft-text)}"
        ".hc-dot{width:8px;height:8px;border-radius:50%;display:inline-block;flex-shrink:0}"
        ".hc-dot.ok{background:var(--ok)}"
        ".hc-dot.warn{background:var(--warn)}"
        ".hc-dot.err{background:var(--err)}"
        ".hc-dot.muted{background:var(--muted)}"
        ".hc-btn{"
        "display:inline-flex;align-items:center;justify-content:center;gap:6px;"
        "padding:8px 14px;border-radius:8px;border:1px solid var(--border);"
        "background:var(--surface-2);color:var(--text);cursor:pointer;"
        "font-size:13px;font-weight:500;text-decoration:none;white-space:nowrap;"
        "touch-action:manipulation;-webkit-tap-highlight-color:transparent"
        "}"
        ".hc-btn:hover{border-color:var(--accent);background:var(--hover)}"
        ".hc-btn:disabled{opacity:.5;cursor:not-allowed}"
        ".hc-btn.primary{background:var(--accent-2);border-color:var(--accent);color:#fff;font-weight:600}"
        ".hc-btn.primary:hover{background:var(--accent)}"
        ".hc-btn.warn{border-color:var(--warn-soft-border);background:var(--warn-soft-bg);color:var(--warn-soft-text)}"
        ".hc-btn.warn:hover{border-color:var(--warn);background:var(--warn-soft-bg)}"
        ".hc-btn.is-disabled{opacity:.48;cursor:not-allowed;pointer-events:none}"
        ".hc-btn.sm{padding:5px 10px;font-size:12px}"
        ".hc-btn.xs{padding:4px 8px;font-size:11.5px;border-radius:6px}"
        ".hc-muted{color:var(--muted)}"
        ".hc-mono{font-family:var(--mono)}"
        ".hc-checklist{border-color:var(--warn-soft-border);background:var(--warn-soft-bg);transition:border-color .15s,background .15s}"
        ".hc-checklist.is-ready{border-color:var(--ok-soft-border);background:var(--ok-soft-bg)}"
        ".hc-checklist.is-collapsed .hc-card-head{margin-bottom:0;cursor:pointer}"
        ".hc-checklist.is-ready.is-collapsed{padding:10px 14px;border-radius:999px}"
        ".hc-checklist.is-ready.is-collapsed:hover{border-color:var(--ok);background:var(--ok-soft-bg)}"
        ".hc-checklist-body[hidden]{display:none}"
        ".hc-check-row{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;padding:10px 0;border-top:1px solid var(--divider);font-size:13px}"
        ".hc-check-row:first-child{border-top:none;padding-top:2px}"
        ".hc-check-copy{min-width:0;flex:1 1 auto}"
        ".hc-check-label{display:flex;align-items:center;flex-wrap:wrap;gap:6px;font-weight:600;margin-bottom:3px}"
        ".hc-tag{font-size:11px;font-weight:500;padding:1px 6px;border-radius:999px;border:1px solid var(--border);background:var(--surface-2);color:var(--muted)}"
        ".hc-check-meta{font-family:var(--mono);font-size:11px;color:var(--chip-text);background:var(--chip-bg);border:1px solid var(--chip-border);padding:1px 6px;border-radius:6px;max-width:100%;overflow:hidden;text-overflow:ellipsis}"
        ".hc-check-hint{font-size:12px;color:var(--muted);line-height:1.45}"
        ".hc-check-warn-note{font-size:12px;color:var(--warn-soft-text);margin-top:4px;line-height:1.4}"
        ".hc-check-cmd-wrap{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-top:6px}"
        ".hc-check-cmd{font-family:var(--mono);font-size:11px;background:var(--code-bg);border:1px solid var(--border);border-radius:6px;padding:4px 8px;color:var(--code-text);word-break:break-all}"
        ".hc-check-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap;flex-shrink:0}"
        ".hc-hero{"
        "display:flex;flex-wrap:wrap;gap:16px;align-items:center;justify-content:space-between;"
        "background:var(--hero-bg);"
        "border:1px solid var(--hero-border);border-radius:var(--radius);padding:20px"
        "}"
        ".hc-hero-copy{flex:1 1 320px;min-width:0}"
        ".hc-hero-title{margin:0 0 6px;font-size:20px;line-height:1.25}"
        ".hc-hero-sub{margin:0;font-size:13px;line-height:1.5;color:var(--muted)}"
        ".hc-hero-actions{display:flex;flex-direction:column;gap:8px;align-items:flex-end}"
        ".hc-hero-primary{display:flex;flex-wrap:wrap;gap:8px}"
        ".hc-hero-secondary{display:flex;flex-wrap:wrap;gap:6px}"
        ".hc-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}"
        ".hc-empty{background:var(--surface-2);border:1px dashed var(--border);border-radius:8px;padding:16px;display:flex;flex-direction:column;gap:8px}"
        ".hc-empty-title{font-size:13px;font-weight:600}"
        ".hc-empty-body{font-size:12px;line-height:1.5;color:var(--muted)}"
        ".hc-empty-actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:4px}"
        ".hc-app-list{display:flex;flex-direction:column;gap:10px}"
        ".hc-app-card{background:var(--surface-2);border:1px solid var(--border);border-radius:8px;padding:12px;display:flex;flex-direction:column;gap:8px}"
        ".hc-app-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}"
        ".hc-app-name{font-size:13.5px;font-weight:600;color:var(--text-strong);text-decoration:none;display:inline-flex;align-items:center;gap:7px;min-width:0;word-break:break-word}"
        ".hc-app-name:hover{color:var(--text-strong);text-decoration:underline}"
        ".hc-app-badges{display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap}"
        ".hc-app-meta{font-size:11.5px;color:var(--muted);font-family:var(--mono);line-height:1.4;word-break:break-word}"
        ".hc-app-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap}"
        ".hc-project-list{display:flex;flex-direction:column;gap:10px}"
        ".hc-project-card{background:var(--surface-2);border:1px solid var(--border);border-radius:8px;padding:12px;display:flex;flex-direction:column;gap:9px}"
        ".hc-project-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}"
        ".hc-project-name{font-family:var(--mono);font-size:13.5px;font-weight:600;color:var(--text-strong);text-decoration:none;display:inline-flex;align-items:center;gap:6px;min-width:0;word-break:break-word}"
        ".hc-project-name:hover{color:var(--text-strong);text-decoration:underline}"
        ".hc-project-meta-slot{display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap}"
        ".hc-project-meta-slot:empty{display:none}"
        ".hc-project-latest{font-size:11.5px;color:var(--muted);line-height:1.4;word-break:break-word}"
        ".hc-project-actions{display:flex;flex-direction:column;gap:8px}"
        ".hc-project-slot-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap}"
        ".hc-project-slot-actions:empty{display:none}"
        ".hc-project-links{display:flex;align-items:center;gap:6px;flex-wrap:wrap}"
        ".hc-checkpoint-note{flex:1 1 150px;min-width:120px;padding:4px 8px;border-radius:6px;border:1px solid var(--border);background:var(--code-bg);color:var(--text);font-size:11.5px;font-family:var(--font)}"
        ".hc-checkpoint-note:focus{outline:none;border-color:var(--accent)}"
        ".hc-checkpoint-note::placeholder{color:var(--muted)}"
        ".hc-project-feedback{font-size:11.5px;line-height:1.4;padding:6px 9px;border-radius:6px;border:1px solid var(--border);background:var(--timeline-bg);color:var(--text)}"
        ".hc-project-feedback.ok{border-color:var(--ok-soft-border);background:var(--ok-soft-bg);color:var(--ok-soft-text)}"
        ".hc-project-feedback.err{border-color:var(--err-soft-border);background:var(--err-soft-bg);color:var(--err-soft-text)}"
        ".hc-project-timeline{border-top:1px solid var(--divider);padding-top:8px;display:flex;flex-direction:column;gap:6px}"
        ".hc-timeline-msg{font-size:12px;color:var(--muted)}"
        ".hc-timeline-item{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 8px;border-radius:6px;background:var(--timeline-bg);border:1px solid var(--timeline-border);flex-wrap:wrap}"
        ".hc-timeline-copy{display:flex;flex-direction:column;gap:2px;min-width:0;flex:1 1 160px}"
        ".hc-timeline-desc{font-size:12px;color:var(--text);font-weight:500;word-break:break-word}"
        ".hc-timeline-time{font-size:11px;color:var(--muted);font-family:var(--mono)}"
        ".hc-zip-env-toggle{display:inline-flex;align-items:center;gap:5px;padding:3px 7px;border-radius:6px;border:1px solid var(--border);background:var(--timeline-bg);color:var(--muted);font-size:11.5px;cursor:pointer;user-select:none;white-space:nowrap}"
        ".hc-zip-env-toggle:hover{border-color:var(--accent);color:var(--text)}"
        ".hc-zip-env-toggle input{margin:0;accent-color:var(--accent);cursor:pointer}"
        "@media (max-width:760px){"
        ".hc-dash-main{padding:12px 10px 28px;gap:12px}"
        ".hc-grid{grid-template-columns:1fr}"
        ".hc-hero{padding:16px}"
        ".hc-hero-actions{align-items:stretch;width:100%}"
        ".hc-hero-primary .hc-btn{flex:1 1 auto}"
        ".hc-check-row{flex-direction:column;align-items:flex-start}"
        "}"
    )


def _default_browser_surface_url() -> str:
    return f"http://127.0.0.1:{DEFAULT_BROWSER_HOST_PORT}/"


def _browser_action_html(
    tr: object,
    browser_url: str,
    browser_enabled: bool,
    *,
    element_id: str,
    css_class: str = "hc-btn sm",
) -> str:
    """Render one localized remote-browser action or its disabled state."""
    if browser_enabled:
        return (
            f'<a class="{css_class}" id="{escape(element_id, quote=True)}" '
            'data-hc-action="open-browser" '
            f'href="{escape(browser_url, quote=True)}" '
            'target="_blank" rel="noopener noreferrer" '
            f'title="{escape(tr("browser.openTitle"), quote=True)}" '
            'data-i18n-title="browser.openTitle">'
            '<span aria-hidden="true">🌐</span> '
            f'<span data-i18n="browser.open">{escape(tr("browser.open"))}</span> '
            '<span aria-hidden="true">↗</span></a>'
        )
    return (
        f'<span class="{css_class} is-disabled" '
        f'id="{escape(element_id, quote=True)}" '
        'data-hc-browser-state="disabled" aria-disabled="true" '
        f'title="{escape(tr("browser.disabledTitle"), quote=True)}" '
        'data-i18n-title="browser.disabledTitle">'
        '<span aria-hidden="true">🌐</span> '
        f'<span data-i18n="browser.disabled">{escape(tr("browser.disabled"))}</span>'
        "</span>"
    )


def _dashboard_script(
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
    # The per-app Browser action and its CDP navigation request only exist in
    # remote mode. Local mode instead promotes the direct Open action.
    browser_enabled_literal = json.dumps(browser_mode == BROWSER_MODE_REMOTE)
    direct_primary_literal = json.dumps(browser_mode == BROWSER_MODE_LOCAL)
    # The surface URL embeds the request Host; escape `<` so a hostile Host
    # header cannot close the script element.
    browser_url_literal = json.dumps(
        browser_url or _default_browser_surface_url()
    ).replace("<", "\\u003c")
    return (
        "<script>\n"
        "(function () {\n"
        '  var COLLAPSE_KEY = "' + CHECKLIST_COLLAPSE_STORAGE_KEY + '";\n'
        '  var section = document.getElementById("hc-checklist-slot");\n'
        '  var head = document.getElementById("hc-checklist-head");\n'
        '  var body = document.getElementById("hc-checklist-body");\n'
        '  var toggle = document.getElementById("hc-checklist-toggle");\n'
        '  var recheck = document.getElementById("hc-checklist-recheck");\n'
        '  var summary = document.getElementById("hc-checklist-summary");\n'
        '  var pillDot = document.getElementById("hc-checklist-pill-dot");\n'
        "  if (!section || !body || !toggle) return;\n"
        "  var collapsed = false;\n"
        "  var userToggled = false;\n"
        "  var lastPayload = null;\n"
        "  var loadFailed = false;\n"
        "  var loading = false;\n"
        '  try { collapsed = localStorage.getItem(COLLAPSE_KEY) === "1"; } catch (e) {}\n'
        "  function t(key) {\n"
        '    if (window.HolyClauderI18n && typeof window.HolyClauderI18n.t === "function") {\n'
        "      return window.HolyClauderI18n.t(key);\n"
        "    }\n"
        "    return key;\n"
        "  }\n"
        "  function copyText(text, btn) {\n"
        "    function markCopied() {\n"
        '      btn.textContent = t("checklist.copied");\n'
        '      btn.setAttribute("data-hc-copied", "1");\n'
        "      if (btn._hgCopyTimer) clearTimeout(btn._hgCopyTimer);\n"
        "      btn._hgCopyTimer = setTimeout(function () {\n"
        "        btn._hgCopyTimer = null;\n"
        '        btn.removeAttribute("data-hc-copied");\n'
        '        btn.textContent = t("checklist.copy");\n'
        "      }, 1800);\n"
        "    }\n"
        "    function fallbackCopy() {\n"
        '      if (!document.body || typeof document.execCommand !== "function") return;\n'
        '      var ta = document.createElement("textarea");\n'
        "      ta.value = text;\n"
        '      ta.setAttribute("readonly", "");\n'
        '      if (ta.style) { ta.style.position = "fixed"; ta.style.opacity = "0"; }\n'
        "      document.body.appendChild(ta);\n"
        '      if (typeof ta.select === "function") ta.select();\n'
        "      var ok = false;\n"
        '      try { ok = Boolean(document.execCommand("copy")); } catch (e) {}\n'
        '      if (ta.parentNode && typeof ta.parentNode.removeChild === "function") ta.parentNode.removeChild(ta);\n'
        "      if (ok) markCopied();\n"
        "    }\n"
        "    if (window.navigator && window.navigator.clipboard && typeof window.navigator.clipboard.writeText === \"function\") {\n"
        "      Promise.resolve(window.navigator.clipboard.writeText(text)).then(markCopied, fallbackCopy);\n"
        "      return;\n"
        "    }\n"
        "    fallbackCopy();\n"
        "  }\n"
        "  function renderCollapse() {\n"
        "    body.hidden = collapsed;\n"
        '    section.classList.toggle("is-collapsed", collapsed);\n'
        '    toggle.setAttribute("aria-expanded", String(!collapsed));\n'
        '    var key = collapsed ? "checklist.show" : "checklist.hide";\n'
        '    toggle.setAttribute("data-i18n", key);\n'
        "    toggle.textContent = t(key);\n"
        "  }\n"
        "  function renderSummary() {\n"
        "    if (recheck) {\n"
        "      recheck.disabled = loading;\n"
        '      var rKey = loading ? "checklist.rechecking" : "checklist.recheck";\n'
        '      recheck.setAttribute("data-i18n", rKey);\n'
        "      recheck.textContent = t(rKey);\n"
        "    }\n"
        "    if (!summary) return;\n"
        "    if (loading && !lastPayload) {\n"
        '      summary.className = "hc-badge";\n'
        '      summary.setAttribute("data-i18n", "checklist.summaryChecking");\n'
        '      summary.textContent = t("checklist.summaryChecking");\n'
        "      return;\n"
        "    }\n"
        "    if (loadFailed) {\n"
        '      section.classList.remove("is-ready");\n'
        '      section.setAttribute("data-hc-ready", "0");\n'
        '      if (pillDot) pillDot.className = "hc-dot err";\n'
        '      summary.className = "hc-badge err";\n'
        '      summary.setAttribute("data-i18n", "checklist.summaryError");\n'
        '      summary.textContent = t("checklist.summaryError");\n'
        "      return;\n"
        "    }\n"
        "    if (!lastPayload) {\n"
        '      summary.className = "hc-badge";\n'
        '      summary.setAttribute("data-i18n", "checklist.summaryDefault");\n'
        '      summary.textContent = t("checklist.summaryDefault");\n'
        "      return;\n"
        "    }\n"
        "    var ready = isRequiredReady(lastPayload);\n"
        '    section.classList.toggle("is-ready", ready);\n'
        '    section.setAttribute("data-hc-ready", ready ? "1" : "0");\n'
        '    if (pillDot) pillDot.className = "hc-dot " + (ready ? "ok" : "warn");\n'
        '    summary.className = "hc-badge " + (ready ? "ok" : "warn");\n'
        '    var sKey = ready ? "checklist.summaryReady" : "checklist.summaryNeedsSetup";\n'
        '    summary.setAttribute("data-i18n", sKey);\n'
        "    summary.textContent = t(sKey);\n"
        "  }\n"
        "  function isRequiredReady(payload) {\n"
        "    if (!payload) return false;\n"
        '    if (typeof payload.required_ready === "boolean") return payload.required_ready;\n'
        "    var checks = payload.checks || {};\n"
        '    return Boolean(checks.claude && checks.claude.status === "ok" && checks.postgres && checks.postgres.status === "ok");\n'
        "  }\n"
        "  function buildAction(href, labelKey, opts) {\n"
        '    var link = document.createElement("a");\n'
        '    link.className = opts && opts.primary ? "hc-btn primary sm" : "hc-btn sm";\n'
        '    link.setAttribute("href", href);\n'
        "    if (opts && opts.external) {\n"
        '      link.setAttribute("target", "_blank");\n'
        '      link.setAttribute("rel", "noopener noreferrer");\n'
        "    }\n"
        '    var span = document.createElement("span");\n'
        '    span.setAttribute("data-i18n", labelKey);\n'
        "    span.textContent = t(labelKey);\n"
        "    link.appendChild(span);\n"
        "    if (opts && opts.external) {\n"
        '      var ext = document.createElement("span");\n'
        '      ext.setAttribute("aria-hidden", "true");\n'
        '      ext.textContent = " ↗";\n'
        "      link.appendChild(ext);\n"
        "    }\n"
        "    return link;\n"
        "  }\n"
        "  function buildCommandBox(cmd) {\n"
        '    var wrap = document.createElement("div");\n'
        '    wrap.className = "hc-check-cmd-wrap";\n'
        '    var code = document.createElement("code");\n'
        '    code.className = "hc-check-cmd";\n'
        "    code.textContent = cmd;\n"
        '    var copyBtn = document.createElement("button");\n'
        '    copyBtn.setAttribute("type", "button");\n'
        '    copyBtn.className = "hc-btn sm hc-copy-btn";\n'
        '    copyBtn.setAttribute("data-hc-copy-cmd", cmd);\n'
        '    copyBtn.textContent = t("checklist.copy");\n'
        '    copyBtn.addEventListener("click", function (ev) {\n'
        '      if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();\n'
        "      copyText(cmd, copyBtn);\n"
        "    });\n"
        "    wrap.appendChild(code);\n"
        "    wrap.appendChild(copyBtn);\n"
        "    return wrap;\n"
        "  }\n"
        "  function describeCheck(id, item) {\n"
        "    var st = (item && item.status) || \"error\";\n"
        "    var dc = (item && item.detail_code) || \"\";\n"
        '    var info = { id: id, status: st, required: false, dot: "warn", titleKey: "checklist.item." + id + ".name", hintKey: "checklist.item.genericError", meta: "", warnKey: "", cmd: "", actions: [] };\n'
        '    if (id === "claude") {\n'
        "      info.required = true;\n"
        '      if (st === "ok") {\n'
        '        info.dot = "ok";\n'
        '        if (item.mode === "oauth") info.hintKey = "checklist.item.claude.okOauth";\n'
        '        else info.hintKey = "checklist.item.claude.okApiKey";\n'
        '        if (item.mode) info.meta = item.mode;\n'
        '        info.actions.push({ href: "/claude", labelKey: "checklist.claudeAction", primary: false });\n'
        '      } else if (st === "corrupted") {\n'
        '        info.dot = "err";\n'
        '        info.hintKey = "checklist.item.claude.unreadable";\n'
        '        info.actions.push({ href: "/shell", labelKey: "checklist.gitAction", primary: false });\n'
        '        info.actions.push({ href: "/claude", labelKey: "checklist.claudeAction", primary: true });\n'
        '      } else if (st === "unconfigured") {\n'
        '        info.dot = "warn";\n'
        '        info.hintKey = dc === "placeholder" ? "checklist.item.claude.placeholder" : "checklist.item.claude.missing";\n'
        '        info.actions.push({ href: "/claude", labelKey: "checklist.claudeAction", primary: true });\n'
        "      } else {\n"
        '        info.dot = "err";\n'
        '        info.hintKey = "checklist.item.genericError";\n'
        '        info.actions.push({ href: "/claude", labelKey: "checklist.claudeAction", primary: true });\n'
        "      }\n"
        '    } else if (id === "postgres") {\n'
        "      info.required = true;\n"
        "      if (item && item.host) {\n"
        '        info.meta = item.host + (item.port ? ":" + item.port : "") + (item.database ? "/" + item.database : "");\n'
        "      }\n"
        '      if (st === "ok") {\n'
        '        info.dot = "ok";\n'
        '        info.hintKey = "checklist.item.postgres.ok";\n'
        '        info.actions.push({ href: "/database", labelKey: "checklist.dbAction", external: true });\n'
        '      } else if (st === "unconfigured") {\n'
        '        info.dot = "warn";\n'
        '        info.hintKey = "checklist.item.postgres.unconfigured";\n'
        '        info.actions.push({ href: "/shell", labelKey: "checklist.gitAction" });\n'
        '      } else if (st === "starting") {\n'
        '        info.dot = "warn";\n'
        '        info.hintKey = "checklist.item.postgres.starting";\n'
        '        info.actions.push({ href: "/database", labelKey: "checklist.dbAction", external: true });\n'
        '      } else if (st === "timeout") {\n'
        '        info.dot = "err";\n'
        '        info.hintKey = "checklist.item.postgres.timeout";\n'
        '        info.actions.push({ href: "/shell", labelKey: "checklist.gitAction" });\n'
        '      } else if (st === "misconfigured") {\n'
        '        info.dot = "err";\n'
        '        info.hintKey = "checklist.item.postgres.misconfigured";\n'
        '        info.actions.push({ href: "/shell", labelKey: "checklist.gitAction" });\n'
        '      } else if (st === "unreachable") {\n'
        '        info.dot = "err";\n'
        '        info.hintKey = "checklist.item.postgres.unreachable";\n'
        '        info.actions.push({ href: "/shell", labelKey: "checklist.gitAction" });\n'
        '        info.actions.push({ href: "/database", labelKey: "checklist.dbAction", external: true });\n'
        "      } else {\n"
        '        info.dot = "err";\n'
        '        info.hintKey = "checklist.item.genericError";\n'
        '        info.actions.push({ href: "/shell", labelKey: "checklist.gitAction" });\n'
        "      }\n"
        '    } else if (id === "gh") {\n'
        "      var hostList = item && Array.isArray(item.hosts) ? item.hosts : [];\n"
        "      if (hostList.length > 0) {\n"
        '        info.meta = hostList[0] + (item.user ? " (@" + item.user + ")" : "");\n'
        "      }\n"
        '      if (st === "ok") {\n'
        '        info.dot = "ok";\n'
        '        info.hintKey = item.source === "env" ? "checklist.item.gh.okEnv" : "checklist.item.gh.okHosts";\n'
        '      } else if (st === "warning") {\n'
        '        info.dot = "warn";\n'
        '        info.hintKey = "checklist.item.gh.keyring";\n'
        '        info.cmd = "gh auth login";\n'
        '        info.actions.push({ href: "/shell", labelKey: "checklist.gitAction" });\n'
        '      } else if (st === "corrupted") {\n'
        '        info.dot = "err";\n'
        '        info.hintKey = "checklist.item.gh.corrupted";\n'
        '        info.cmd = "gh auth login";\n'
        '        info.actions.push({ href: "/shell", labelKey: "checklist.gitAction" });\n'
        '      } else if (st === "unconfigured") {\n'
        '        info.dot = "muted";\n'
        '        info.hintKey = "checklist.item.gh.missing";\n'
        '        info.cmd = "gh auth login";\n'
        '        info.actions.push({ href: "/shell", labelKey: "checklist.gitAction" });\n'
        "      } else {\n"
        '        info.dot = "err";\n'
        '        info.hintKey = "checklist.item.genericError";\n'
        '        info.actions.push({ href: "/shell", labelKey: "checklist.gitAction" });\n'
        "      }\n"
        '    } else if (id === "git") {\n'
        "      if (item && (item.name || item.email)) {\n"
        '        info.meta = (item.name || "") + (item.email ? " <" + item.email + ">" : "");\n'
        "      }\n"
        '      var persistCmd = \'mkdir -p ~/.config/git && git config --file ~/.config/git/config user.name "Your Name" && git config --file ~/.config/git/config user.email "you@example.com"\';\n'
        '      if (st === "ok" && item && item.persisted === true) {\n'
        '        info.dot = "ok";\n'
        '        info.hintKey = "checklist.item.git.ok";\n'
        '      } else if (st === "ok") {\n'
        '        info.dot = "warn";\n'
        '        info.hintKey = "checklist.item.git.ephemeral";\n'
        "        info.cmd = persistCmd;\n"
        '        info.actions.push({ href: "/shell", labelKey: "checklist.gitAction" });\n'
        '      } else if (st === "placeholder") {\n'
        '        info.dot = "warn";\n'
        '        info.hintKey = "checklist.item.git.placeholder";\n'
        "        info.cmd = persistCmd;\n"
        '        info.actions.push({ href: "/shell", labelKey: "checklist.gitAction" });\n'
        '      } else if (st === "unconfigured") {\n'
        '        info.dot = "warn";\n'
        '        info.hintKey = "checklist.item.git.missing";\n'
        "        info.cmd = persistCmd;\n"
        '        info.actions.push({ href: "/shell", labelKey: "checklist.gitAction" });\n'
        "      } else {\n"
        '        info.dot = "err";\n'
        '        info.hintKey = "checklist.item.git.error";\n'
        '        info.actions.push({ href: "/shell", labelKey: "checklist.gitAction" });\n'
        "      }\n"
        '    } else if (id === "docker") {\n'
        '      if (item && item.api_version) info.meta = "API " + item.api_version;\n'
        '      if (st === "ok") {\n'
        '        info.dot = "ok";\n'
        '        info.hintKey = "checklist.item.docker.ok";\n'
        '      } else if (st === "unmounted") {\n'
        '        info.dot = "muted";\n'
        '        info.hintKey = "checklist.item.docker.unmounted";\n'
        '      } else if (st === "permission_denied") {\n'
        '        info.dot = "warn";\n'
        '        info.hintKey = "checklist.item.docker.permDenied";\n'
        '        info.actions.push({ href: "/shell", labelKey: "checklist.gitAction" });\n'
        '      } else if (st === "external_host") {\n'
        '        info.dot = "muted";\n'
        '        info.hintKey = "checklist.item.docker.external";\n'
        "      } else {\n"
        '        info.dot = "warn";\n'
        '        info.hintKey = "checklist.item.docker.unreachable";\n'
        '        info.actions.push({ href: "/shell", labelKey: "checklist.gitAction" });\n'
        "      }\n"
        "    }\n"
        "    return info;\n"
        "  }\n"
        "  function renderChecks(payload) {\n"
        '    body.textContent = "";\n'
        "    if (!payload || !payload.checks) {\n"
        '      var errRow = document.createElement("div");\n'
        '      errRow.className = "hc-check-row";\n'
        '      var errCopy = document.createElement("div");\n'
        '      errCopy.className = "hc-check-hint";\n'
        '      errCopy.textContent = t("checklist.loadError");\n'
        "      errRow.appendChild(errCopy);\n"
        "      body.appendChild(errRow);\n"
        "      return;\n"
        "    }\n"
        '    var order = ["claude", "postgres", "gh", "git", "docker"];\n'
        "    for (var i = 0; i < order.length; i++) {\n"
        "      var id = order[i];\n"
        "      var desc = describeCheck(id, payload.checks[id]);\n"
        '      var row = document.createElement("div");\n'
        '      row.className = "hc-check-row";\n'
        '      row.setAttribute("data-hc-check", id);\n'
        '      row.setAttribute("data-hc-status", desc.status);\n'
        '      var copy = document.createElement("div");\n'
        '      copy.className = "hc-check-copy";\n'
        '      var label = document.createElement("div");\n'
        '      label.className = "hc-check-label";\n'
        '      var dot = document.createElement("span");\n'
        '      dot.className = "hc-dot " + desc.dot;\n'
        '      dot.setAttribute("aria-hidden", "true");\n'
        '      var nameEl = document.createElement("span");\n'
        '      nameEl.setAttribute("data-i18n", desc.titleKey);\n'
        "      nameEl.textContent = t(desc.titleKey);\n"
        '      var tag = document.createElement("span");\n'
        '      tag.className = "hc-tag";\n'
        '      var tagKey = desc.required ? "checklist.requiredTag" : "checklist.optionalTag";\n'
        '      tag.setAttribute("data-i18n", tagKey);\n'
        "      tag.textContent = t(tagKey);\n"
        "      label.appendChild(dot);\n"
        "      label.appendChild(nameEl);\n"
        "      label.appendChild(tag);\n"
        "      if (desc.meta) {\n"
        '        var metaEl = document.createElement("span");\n'
        '        metaEl.className = "hc-check-meta";\n'
        "        metaEl.textContent = desc.meta;\n"
        "        label.appendChild(metaEl);\n"
        "      }\n"
        "      copy.appendChild(label);\n"
        '      var hint = document.createElement("div");\n'
        '      hint.className = "hc-check-hint";\n'
        '      hint.setAttribute("data-i18n", desc.hintKey);\n'
        "      hint.textContent = t(desc.hintKey);\n"
        "      copy.appendChild(hint);\n"
        "      if (desc.warnKey) {\n"
        '        var warnEl = document.createElement("div");\n'
        '        warnEl.className = "hc-check-warn-note";\n'
        '        warnEl.setAttribute("data-i18n", desc.warnKey);\n'
        "        warnEl.textContent = t(desc.warnKey);\n"
        "        copy.appendChild(warnEl);\n"
        "      }\n"
        "      if (desc.cmd) {\n"
        "        copy.appendChild(buildCommandBox(desc.cmd));\n"
        "      }\n"
        "      row.appendChild(copy);\n"
        "      if (desc.actions.length > 0) {\n"
        '        var actWrap = document.createElement("div");\n'
        '        actWrap.className = "hc-check-actions";\n'
        "        for (var j = 0; j < desc.actions.length; j++) {\n"
        "          var a = desc.actions[j];\n"
        "          actWrap.appendChild(buildAction(a.href, a.labelKey, a));\n"
        "        }\n"
        "        row.appendChild(actWrap);\n"
        "      }\n"
        "      body.appendChild(row);\n"
        "    }\n"
        "  }\n"
        "  function loadStatus(forceRefresh) {\n"
        '    if (typeof window.fetch !== "function" || loading) return;\n'
        "    loading = true;\n"
        "    loadFailed = false;\n"
        "    renderSummary();\n"
        '    var url = forceRefresh ? "/api/status?refresh=1" : "/api/status";\n'
        '    window.fetch(url, { credentials: "same-origin", cache: "no-store" })\n'
        "      .then(function (resp) {\n"
        '        if (!resp || !resp.ok) throw new Error("status_http_error");\n'
        "        return resp.json();\n"
        "      })\n"
        "      .then(function (payload) {\n"
        "        loading = false;\n"
        "        loadFailed = false;\n"
        "        lastPayload = payload;\n"
        "        if (!userToggled) {\n"
        "          collapsed = isRequiredReady(payload);\n"
        "        }\n"
        "        renderSummary();\n"
        "        renderChecks(payload);\n"
        "        renderCollapse();\n"
        "      })\n"
        "      .catch(function () {\n"
        "        loading = false;\n"
        "        loadFailed = true;\n"
        "        if (!userToggled) collapsed = false;\n"
        "        renderSummary();\n"
        "        renderChecks(null);\n"
        "        renderCollapse();\n"
        "      });\n"
        "  }\n"
        '  toggle.addEventListener("click", function (ev) {\n'
        '    if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();\n'
        "    userToggled = true;\n"
        "    collapsed = !collapsed;\n"
        '    try { localStorage.setItem(COLLAPSE_KEY, collapsed ? "1" : "0"); } catch (e) {}\n'
        "    renderCollapse();\n"
        "  });\n"
        "  if (head) {\n"
        '    head.addEventListener("click", function () {\n'
        "      if (!collapsed) return;\n"
        "      userToggled = true;\n"
        "      collapsed = false;\n"
        '      try { localStorage.setItem(COLLAPSE_KEY, "0"); } catch (e) {}\n'
        "      renderCollapse();\n"
        "    });\n"
        "  }\n"
        "  if (recheck) {\n"
        '    recheck.addEventListener("click", function (ev) {\n'
        '      if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();\n'
        "      loadStatus(true);\n"
        "    });\n"
        "  }\n"
        '  if (window.HolyClauderI18n && typeof window.HolyClauderI18n.subscribe === "function") {\n'
        "    window.HolyClauderI18n.subscribe(function () {\n"
        "      renderSummary();\n"
        "      if (loadFailed) renderChecks(null);\n"
        "      else if (lastPayload) renderChecks(lastPayload);\n"
        "      renderCollapse();\n"
        "    });\n"
        "  }\n"
        "  renderSummary();\n"
        "  renderCollapse();\n"
        "  loadStatus(false);\n"
        "})();\n"
        "(function () {\n"
        '  var projectsSection = document.getElementById("hc-projects-slot");\n'
        '  var projectsListEl = document.getElementById("hc-projects-list");\n'
        '  var projectsBadge = projectsSection ? projectsSection.querySelector("[data-hc-slot=\\"projects-badge\\"]") : null;\n'
        '  var projectsRefresh = document.getElementById("hc-projects-refresh");\n'
        "  if (!projectsSection || !projectsListEl) return;\n"
        "  var projectsData = null;\n"
        "  var projectsFailed = false;\n"
        "  var projectsReqSeq = 0;\n"
        "  var includeEnvByPath = {};\n"
        "  var noteDraftByProject = {};\n"
        "  var busyActionByProject = {};\n"
        "  var feedbackByProject = {};\n"
        "  var timelineOpenByProject = {};\n"
        "  var timelineStateByProject = {};\n"
        "  var timelineReqSeqByProject = {};\n"
        "  function t(key) {\n"
        '    if (window.HolyClauderI18n && typeof window.HolyClauderI18n.t === "function") {\n'
        "      return window.HolyClauderI18n.t(key);\n"
        "    }\n"
        "    return key;\n"
        "  }\n"
        "  function pad2(n) {\n"
        '    return n < 10 ? "0" + n : String(n);\n'
        "  }\n"
        "  function formatTimestamp(isoStr) {\n"
        '    if (!isoStr || typeof isoStr !== "string") return "";\n'
        "    var d = new Date(isoStr);\n"
        "    if (isNaN(d.getTime())) return isoStr;\n"
        '    return d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate()) + " " + pad2(d.getHours()) + ":" + pad2(d.getMinutes());\n'
        "  }\n"
        "  function formatCheckpointCount(count) {\n"
        '    if (count === 1) return t("projects.checkpointOne");\n'
        '    return t("projects.checkpointMany").replace("{n}", String(count));\n'
        "  }\n"
        "  function formatUnsavedLabel(count) {\n"
        '    var base = t("projects.statusUnsaved");\n'
        '    if (typeof count === "number" && count > 0) return base + " (" + count + ")";\n'
        "    return base;\n"
        "  }\n"
        "  function canUndoProject(project) {\n"
        '    if (typeof project.can_undo === "boolean") return project.can_undo;\n'
        "    var count = Number(project.checkpoint_count) || 0;\n"
        "    return Boolean(project.has_git && count > 0 && (project.dirty || count >= 2));\n"
        "  }\n"
        "  function zipUrlFor(projectPath, includeEnv) {\n"
        '    return "/api/files/zip?path=" + encodeURIComponent(projectPath || "") + "&include_env=" + (includeEnv ? "1" : "0");\n'
        "  }\n"
        "  function filesUrlFor(projectPath) {\n"
        '    return "/files?path=" + encodeURIComponent(projectPath || "");\n'
        "  }\n"
        "  function envUrlFor(project) {\n"
        "    var projectPath = project.path || project.name;\n"
        "    if (project.has_env) {\n"
        '      return "/files?path=" + encodeURIComponent(projectPath) + "&file=" + encodeURIComponent(projectPath + "/.env");\n'
        "    }\n"
        "    return filesUrlFor(projectPath);\n"
        "  }\n"
        "  function filterProjects(payload) {\n"
        "    var rawList = [];\n"
        "    if (payload && Array.isArray(payload.projects)) {\n"
        "      rawList = payload.projects;\n"
        "    } else if (payload && Array.isArray(payload.entries)) {\n"
        "      rawList = payload.entries;\n"
        "    }\n"
        "    var out = [];\n"
        "    for (var i = 0; i < rawList.length; i++) {\n"
        "      var entry = rawList[i];\n"
        "      if (!entry) continue;\n"
        '      if (entry.type && entry.type !== "dir") continue;\n'
        '      if (entry.is_hidden || typeof entry.name !== "string" || !entry.name || entry.name.charAt(0) === ".") continue;\n'
        "      out.push(entry);\n"
        "    }\n"
        "    return out;\n"
        "  }\n"
        "  function updateProjectInCache(updated) {\n"
        "    if (!updated || !projectsData) return;\n"
        "    for (var i = 0; i < projectsData.length; i++) {\n"
        "      if (projectsData[i].name === updated.name) {\n"
        "        projectsData[i] = updated;\n"
        "        return;\n"
        "      }\n"
        "    }\n"
        "  }\n"
        "  function postCheckpointJson(url, body) {\n"
        '    if (typeof window.fetch !== "function") return Promise.reject(new Error("fetch_unavailable"));\n'
        "    return window.fetch(url, {\n"
        '      method: "POST",\n'
        '      credentials: "same-origin",\n'
        '      cache: "no-store",\n'
        "      headers: {\n"
        '        "Content-Type": "application/json",\n'
        '        "X-Requested-With": "holyclauder"\n'
        "      },\n"
        "      body: JSON.stringify(body)\n"
        "    }).then(function (resp) {\n"
        "      return Promise.resolve(resp && typeof resp.json === \"function\" ? resp.json() : null)\n"
        "        .catch(function () { return null; })\n"
        "        .then(function (data) {\n"
        "          if (!resp || !resp.ok || (data && data.ok === false)) {\n"
        '            var err = new Error((data && data.error) || "checkpoint_http_error");\n'
        "            err.apiError = data && data.error ? String(data.error) : \"\";\n"
        "            throw err;\n"
        "          }\n"
        "          return data || { ok: true };\n"
        "        });\n"
        "    });\n"
        "  }\n"
        "  function loadTimeline(projectName) {\n"
        '    if (typeof window.fetch !== "function") return;\n'
        "    var seq = (timelineReqSeqByProject[projectName] || 0) + 1;\n"
        "    timelineReqSeqByProject[projectName] = seq;\n"
        "    var prev = timelineStateByProject[projectName];\n"
        "    timelineStateByProject[projectName] = {\n"
        "      loading: true,\n"
        "      error: false,\n"
        "      checkpoints: prev && Array.isArray(prev.checkpoints) ? prev.checkpoints : []\n"
        "    };\n"
        "    renderProjects();\n"
        '    var url = "/api/checkpoints?project=" + encodeURIComponent(projectName) + "&limit=15";\n'
        '    window.fetch(url, { credentials: "same-origin", cache: "no-store" })\n'
        "      .then(function (resp) {\n"
        '        if (!resp || !resp.ok) throw new Error("timeline_http_error");\n'
        "        return resp.json();\n"
        "      })\n"
        "      .then(function (payload) {\n"
        "        if (timelineReqSeqByProject[projectName] !== seq) return;\n"
        "        if (!payload || payload.ok === false) {\n"
        "          timelineStateByProject[projectName] = { loading: false, error: true, checkpoints: [] };\n"
        "        } else {\n"
        "          timelineStateByProject[projectName] = {\n"
        "            loading: false,\n"
        "            error: false,\n"
        "            checkpoints: Array.isArray(payload.checkpoints) ? payload.checkpoints : []\n"
        "          };\n"
        "        }\n"
        "        renderProjects();\n"
        "      })\n"
        "      .catch(function () {\n"
        "        if (timelineReqSeqByProject[projectName] !== seq) return;\n"
        "        timelineStateByProject[projectName] = { loading: false, error: true, checkpoints: [] };\n"
        "        renderProjects();\n"
        "      });\n"
        "  }\n"
        "  function runSaveCheckpoint(projectName) {\n"
        "    if (busyActionByProject[projectName]) return;\n"
        '    busyActionByProject[projectName] = "save";\n'
        "    feedbackByProject[projectName] = null;\n"
        "    renderProjects();\n"
        '    var rawNote = typeof noteDraftByProject[projectName] === "string" ? noteDraftByProject[projectName].trim() : "";\n'
        "    var body = { project: projectName };\n"
        "    if (rawNote) body.message = rawNote;\n"
        '    postCheckpointJson("/api/checkpoints/save", body)\n'
        "      .then(function (data) {\n"
        "        busyActionByProject[projectName] = null;\n"
        '        if (data && data.created) noteDraftByProject[projectName] = "";\n'
        "        var hasGuarded = data && Array.isArray(data.ignored_secrets) && data.ignored_secrets.length > 0;\n"
        "        feedbackByProject[projectName] = {\n"
        '          kind: "ok",\n'
        '          key: data && data.created === false ? "projects.feedbackNoChanges" : "projects.feedbackSaved",\n'
        "          secretsProtected: hasGuarded,\n"
        '          detail: ""\n'
        "        };\n"
        "        if (data && data.project_status) updateProjectInCache(data.project_status);\n"
        "        renderProjects();\n"
        "        loadProjects();\n"
        "        if (timelineOpenByProject[projectName]) loadTimeline(projectName);\n"
        "      })\n"
        "      .catch(function (err) {\n"
        "        busyActionByProject[projectName] = null;\n"
        "        feedbackByProject[projectName] = {\n"
        '          kind: "err",\n'
        '          key: "projects.feedbackError",\n'
        "          secretsProtected: false,\n"
        '          detail: err && err.apiError ? err.apiError : ""\n'
        "        };\n"
        "        renderProjects();\n"
        "      });\n"
        "  }\n"
        "  function runUndoCheckpoint(projectName, targetSha) {\n"
        "    if (busyActionByProject[projectName]) return;\n"
        '    busyActionByProject[projectName] = targetSha ? "restore:" + targetSha : "undo";\n'
        "    feedbackByProject[projectName] = null;\n"
        "    renderProjects();\n"
        "    var body = { project: projectName };\n"
        "    if (targetSha) body.to = targetSha;\n"
        '    postCheckpointJson("/api/checkpoints/undo", body)\n'
        "      .then(function (data) {\n"
        "        busyActionByProject[projectName] = null;\n"
        "        var hasGuarded = data && Array.isArray(data.ignored_secrets) && data.ignored_secrets.length > 0;\n"
        "        feedbackByProject[projectName] = {\n"
        '          kind: "ok",\n'
        '          key: data && data.changed === false ? "projects.feedbackAlreadyTarget" : "projects.feedbackUndone",\n'
        "          secretsProtected: hasGuarded,\n"
        '          detail: ""\n'
        "        };\n"
        "        if (data && data.project_status) updateProjectInCache(data.project_status);\n"
        "        renderProjects();\n"
        "        loadProjects();\n"
        "        if (timelineOpenByProject[projectName]) loadTimeline(projectName);\n"
        "      })\n"
        "      .catch(function (err) {\n"
        "        busyActionByProject[projectName] = null;\n"
        "        feedbackByProject[projectName] = {\n"
        '          kind: "err",\n'
        '          key: "projects.feedbackError",\n'
        "          secretsProtected: false,\n"
        '          detail: err && err.apiError ? err.apiError : ""\n'
        "        };\n"
        "        renderProjects();\n"
        "      });\n"
        "  }\n"
        "  function runRedoCheckpoint(projectName) {\n"
        "    if (busyActionByProject[projectName]) return;\n"
        '    busyActionByProject[projectName] = "redo";\n'
        "    feedbackByProject[projectName] = null;\n"
        "    renderProjects();\n"
        '    postCheckpointJson("/api/checkpoints/redo", { project: projectName })\n'
        "      .then(function (data) {\n"
        "        busyActionByProject[projectName] = null;\n"
        "        var hasGuarded = data && Array.isArray(data.ignored_secrets) && data.ignored_secrets.length > 0;\n"
        "        feedbackByProject[projectName] = {\n"
        '          kind: "ok",\n'
        '          key: "projects.feedbackRedone",\n'
        "          secretsProtected: hasGuarded,\n"
        '          detail: ""\n'
        "        };\n"
        "        if (data && data.project_status) updateProjectInCache(data.project_status);\n"
        "        renderProjects();\n"
        "        loadProjects();\n"
        "        if (timelineOpenByProject[projectName]) loadTimeline(projectName);\n"
        "      })\n"
        "      .catch(function (err) {\n"
        "        busyActionByProject[projectName] = null;\n"
        "        feedbackByProject[projectName] = {\n"
        '          kind: "err",\n'
        '          key: "projects.feedbackError",\n'
        "          secretsProtected: false,\n"
        '          detail: err && err.apiError ? err.apiError : ""\n'
        "        };\n"
        "        renderProjects();\n"
        "      });\n"
        "  }\n"
        "  function renderProjectsBadge() {\n"
        "    if (!projectsBadge) return;\n"
        "    if (projectsData && projectsData.length > 0) {\n"
        '      projectsBadge.removeAttribute("data-i18n");\n'
        '      projectsBadge.textContent = "/workspace (" + projectsData.length + ")";\n'
        "    } else {\n"
        '      projectsBadge.setAttribute("data-i18n", "projects.badgeReady");\n'
        '      projectsBadge.textContent = t("projects.badgeReady");\n'
        "    }\n"
        "  }\n"
        "  function renderStatusBadges(metaSlot, project) {\n"
        "    var count = Number(project.checkpoint_count) || 0;\n"
        "    var hasGit = Boolean(project.has_git);\n"
        "    var dirty = Boolean(project.dirty);\n"
        "    var changedCount = Number(project.changed_count) || 0;\n"
        "    if (!hasGit || count === 0) {\n"
        '      var untrack = document.createElement("span");\n'
        '      untrack.className = "hc-badge";\n'
        '      untrack.setAttribute("data-hc-status-badge", "untracked");\n'
        '      untrack.setAttribute("data-i18n", "projects.statusUntracked");\n'
        '      untrack.textContent = t("projects.statusUntracked");\n'
        "      metaSlot.appendChild(untrack);\n"
        "      if (hasGit && dirty) {\n"
        '        var initDirty = document.createElement("span");\n'
        '        initDirty.className = "hc-badge warn";\n'
        '        initDirty.setAttribute("data-hc-status-badge", "dirty");\n'
        "        initDirty.textContent = formatUnsavedLabel(changedCount);\n"
        "        metaSlot.appendChild(initDirty);\n"
        "      }\n"
        "      return;\n"
        "    }\n"
        '    var countBadge = document.createElement("span");\n'
        '    countBadge.className = "hc-badge";\n'
        '    countBadge.setAttribute("data-hc-status-badge", "count");\n'
        "    countBadge.textContent = formatCheckpointCount(count);\n"
        "    metaSlot.appendChild(countBadge);\n"
        "    if (dirty) {\n"
        '      var dirtyBadge = document.createElement("span");\n'
        '      dirtyBadge.className = "hc-badge warn";\n'
        '      dirtyBadge.setAttribute("data-hc-status-badge", "dirty");\n'
        "      dirtyBadge.textContent = formatUnsavedLabel(changedCount);\n"
        "      metaSlot.appendChild(dirtyBadge);\n"
        "    } else {\n"
        '      var savedBadge = document.createElement("span");\n'
        '      savedBadge.className = "hc-badge ok";\n'
        '      savedBadge.setAttribute("data-hc-status-badge", "clean");\n'
        '      savedBadge.setAttribute("data-i18n", "projects.statusAllSaved");\n'
        '      savedBadge.textContent = t("projects.statusAllSaved");\n'
        "      metaSlot.appendChild(savedBadge);\n"
        "    }\n"
        "  }\n"
        "  function renderTimelineSection(card, project, busyAction) {\n"
        "    if (!timelineOpenByProject[project.name]) return;\n"
        '    var panel = document.createElement("div");\n'
        '    panel.className = "hc-project-timeline";\n'
        '    panel.setAttribute("data-hc-slot", "project-timeline");\n'
        '    panel.setAttribute("data-hc-project", project.name);\n'
        "    var state = timelineStateByProject[project.name];\n"
        "    if (!state || (state.loading && (!state.checkpoints || state.checkpoints.length === 0))) {\n"
        '      var loadingMsg = document.createElement("div");\n'
        '      loadingMsg.className = "hc-timeline-msg";\n'
        '      loadingMsg.textContent = t("projects.timelineLoading");\n'
        "      panel.appendChild(loadingMsg);\n"
        "      card.appendChild(panel);\n"
        "      return;\n"
        "    }\n"
        "    if (state.error) {\n"
        '      var errMsg = document.createElement("div");\n'
        '      errMsg.className = "hc-timeline-msg";\n'
        '      errMsg.textContent = t("projects.timelineError");\n'
        "      panel.appendChild(errMsg);\n"
        "      card.appendChild(panel);\n"
        "      return;\n"
        "    }\n"
        "    var items = Array.isArray(state.checkpoints) ? state.checkpoints : [];\n"
        "    if (items.length === 0) {\n"
        '      var emptyMsg = document.createElement("div");\n'
        '      emptyMsg.className = "hc-timeline-msg";\n'
        '      emptyMsg.textContent = t("projects.timelineEmpty");\n'
        "      panel.appendChild(emptyMsg);\n"
        "      card.appendChild(panel);\n"
        "      return;\n"
        "    }\n"
        "    for (var idx = 0; idx < items.length; idx++) {\n"
        "      (function (item, position) {\n"
        '        var row = document.createElement("div");\n'
        '        row.className = "hc-timeline-item";\n'
        '        row.setAttribute("data-hc-checkpoint-sha", item.sha || "");\n'
        '        var copy = document.createElement("div");\n'
        '        copy.className = "hc-timeline-copy";\n'
        '        var desc = document.createElement("div");\n'
        '        desc.className = "hc-timeline-desc";\n'
        '        desc.textContent = item.message || "";\n'
        '        var timeEl = document.createElement("div");\n'
        '        timeEl.className = "hc-timeline-time";\n'
        "        timeEl.textContent = formatTimestamp(item.timestamp);\n"
        "        copy.appendChild(desc);\n"
        "        copy.appendChild(timeEl);\n"
        "        row.appendChild(copy);\n"
        "        if (position === 0 && !project.dirty) {\n"
        '          var curBadge = document.createElement("span");\n'
        '          curBadge.className = "hc-badge ok";\n'
        '          curBadge.setAttribute("data-hc-current-checkpoint", "1");\n'
        '          curBadge.textContent = t("projects.currentPoint");\n'
        "          row.appendChild(curBadge);\n"
        "        } else if (item && item.sha) {\n"
        '          var restoreBtn = document.createElement("button");\n'
        '          restoreBtn.setAttribute("type", "button");\n'
        '          restoreBtn.className = "hc-btn xs";\n'
        '          restoreBtn.setAttribute("data-hc-action", "restore-checkpoint");\n'
        '          restoreBtn.setAttribute("data-hc-project", project.name);\n'
        '          restoreBtn.setAttribute("data-hc-checkpoint-sha", item.sha || "");\n'
        '          var isRestoringThis = busyAction === "restore:" + (item.sha || "");\n'
        "          restoreBtn.disabled = Boolean(busyAction);\n"
        '          restoreBtn.textContent = isRestoringThis ? t("projects.restoring") : t("projects.restorePoint");\n'
        '          restoreBtn.addEventListener("click", function () {\n'
        "            runUndoCheckpoint(project.name, item.sha);\n"
        "          });\n"
        "          row.appendChild(restoreBtn);\n"
        "        }\n"
        "        panel.appendChild(row);\n"
        "      })(items[idx], idx);\n"
        "    }\n"
        "    card.appendChild(panel);\n"
        "  }\n"
        "  function renderProjects() {\n"
        "    renderProjectsBadge();\n"
        '    projectsListEl.textContent = "";\n'
        "    if (projectsFailed) {\n"
        '      var errBox = document.createElement("div");\n'
        '      errBox.className = "hc-empty";\n'
        '      var errTitle = document.createElement("div");\n'
        '      errTitle.className = "hc-empty-title";\n'
        '      errTitle.textContent = t("projects.loadError");\n'
        '      var errActions = document.createElement("div");\n'
        '      errActions.className = "hc-empty-actions";\n'
        '      var retryBtn = document.createElement("button");\n'
        '      retryBtn.setAttribute("type", "button");\n'
        '      retryBtn.className = "hc-btn sm";\n'
        '      retryBtn.setAttribute("data-hc-action", "retry-projects");\n'
        '      retryBtn.textContent = t("projects.retry");\n'
        '      retryBtn.addEventListener("click", loadProjects);\n'
        "      errActions.appendChild(retryBtn);\n"
        "      errBox.appendChild(errTitle);\n"
        "      errBox.appendChild(errActions);\n"
        "      projectsListEl.appendChild(errBox);\n"
        "      return;\n"
        "    }\n"
        "    if (!projectsData || projectsData.length === 0) {\n"
        '      var emptyBox = document.createElement("div");\n'
        '      emptyBox.className = "hc-empty";\n'
        '      var emptyTitle = document.createElement("div");\n'
        '      emptyTitle.className = "hc-empty-title";\n'
        '      emptyTitle.setAttribute("data-i18n", "projects.emptyTitle");\n'
        '      emptyTitle.textContent = t("projects.emptyTitle");\n'
        '      var emptyBody = document.createElement("div");\n'
        '      emptyBody.className = "hc-empty-body";\n'
        '      emptyBody.setAttribute("data-i18n", "projects.emptyBody");\n'
        '      emptyBody.textContent = t("projects.emptyBody");\n'
        '      var emptyActions = document.createElement("div");\n'
        '      emptyActions.className = "hc-empty-actions";\n'
        '      var browseLink = document.createElement("a");\n'
        '      browseLink.className = "hc-btn sm";\n'
        '      browseLink.setAttribute("href", "/files");\n'
        '      var browseIcon = document.createElement("span");\n'
        '      browseIcon.setAttribute("aria-hidden", "true");\n'
        '      browseIcon.textContent = "📁 ";\n'
        '      var browseSpan = document.createElement("span");\n'
        '      browseSpan.setAttribute("data-i18n", "projects.browseFiles");\n'
        '      browseSpan.textContent = t("projects.browseFiles");\n'
        "      browseLink.appendChild(browseIcon);\n"
        "      browseLink.appendChild(browseSpan);\n"
        "      emptyActions.appendChild(browseLink);\n"
        "      emptyBox.appendChild(emptyTitle);\n"
        "      emptyBox.appendChild(emptyBody);\n"
        "      emptyBox.appendChild(emptyActions);\n"
        "      projectsListEl.appendChild(emptyBox);\n"
        "      return;\n"
        "    }\n"
        '    var listWrap = document.createElement("div");\n'
        '    listWrap.className = "hc-project-list";\n'
        "    for (var i = 0; i < projectsData.length; i++) {\n"
        "      (function (project) {\n"
        "        var projectPath = project.path || project.name;\n"
        "        var includeEnv = Boolean(includeEnvByPath[projectPath]);\n"
        "        var busyAction = busyActionByProject[project.name] || null;\n"
        "        var count = Number(project.checkpoint_count) || 0;\n"
        '        var card = document.createElement("article");\n'
        '        card.className = "hc-project-card";\n'
        '        card.setAttribute("data-hc-project", project.name);\n'
        '        card.setAttribute("data-hc-project-path", projectPath);\n'
        "\n"
        '        var head = document.createElement("div");\n'
        '        head.className = "hc-project-head";\n'
        '        var nameLink = document.createElement("a");\n'
        '        nameLink.className = "hc-project-name";\n'
        '        nameLink.setAttribute("href", filesUrlFor(projectPath));\n'
        '        var folderIcon = document.createElement("span");\n'
        '        folderIcon.setAttribute("aria-hidden", "true");\n'
        '        folderIcon.textContent = "📁";\n'
        '        var nameText = document.createElement("span");\n'
        "        nameText.textContent = project.name;\n"
        "        nameLink.appendChild(folderIcon);\n"
        "        nameLink.appendChild(nameText);\n"
        '        var metaSlot = document.createElement("span");\n'
        '        metaSlot.className = "hc-project-meta-slot";\n'
        '        metaSlot.setAttribute("data-hc-slot", "project-checkpoint-status");\n'
        "        renderStatusBadges(metaSlot, project);\n"
        "        head.appendChild(nameLink);\n"
        "        head.appendChild(metaSlot);\n"
        "        card.appendChild(head);\n"
        "\n"
        "        if (project.latest_checkpoint && project.latest_checkpoint.message) {\n"
        '          var latestEl = document.createElement("div");\n'
        '          latestEl.className = "hc-project-latest";\n'
        '          latestEl.setAttribute("data-hc-slot", "project-latest-checkpoint");\n'
        "          var tsText = formatTimestamp(project.latest_checkpoint.timestamp);\n"
        '          latestEl.textContent = t("projects.latestLabel") + " " + project.latest_checkpoint.message + (tsText ? " · " + tsText : "");\n'
        "          card.appendChild(latestEl);\n"
        "        }\n"
        "\n"
        '        var actions = document.createElement("div");\n'
        '        actions.className = "hc-project-actions";\n'
        '        var checkpointSlot = document.createElement("div");\n'
        '        checkpointSlot.className = "hc-project-slot-actions";\n'
        '        checkpointSlot.setAttribute("data-hc-slot", "project-checkpoint-actions");\n'
        "\n"
        '        var noteInput = document.createElement("input");\n'
        '        noteInput.setAttribute("type", "text");\n'
        '        noteInput.className = "hc-checkpoint-note";\n'
        '        noteInput.setAttribute("data-hc-checkpoint-note", project.name);\n'
        '        noteInput.setAttribute("placeholder", t("projects.notePlaceholder"));\n'
        '        noteInput.setAttribute("aria-label", t("projects.notePlaceholder"));\n'
        '        noteInput.value = noteDraftByProject[project.name] || "";\n'
        "        noteInput.disabled = Boolean(busyAction);\n"
        '        noteInput.addEventListener("input", function () {\n'
        '          noteDraftByProject[project.name] = noteInput.value || "";\n'
        "        });\n"
        '        noteInput.addEventListener("keydown", function (ev) {\n'
        '          if (ev && ev.key === "Enter") {\n'
        '            if (typeof ev.preventDefault === "function") ev.preventDefault();\n'
        "            runSaveCheckpoint(project.name);\n"
        "          }\n"
        "        });\n"
        "        checkpointSlot.appendChild(noteInput);\n"
        "\n"
        '        var saveBtn = document.createElement("button");\n'
        '        saveBtn.setAttribute("type", "button");\n'
        '        saveBtn.className = "hc-btn primary xs";\n'
        '        saveBtn.setAttribute("data-hc-action", "save-checkpoint");\n'
        '        saveBtn.setAttribute("data-hc-project", project.name);\n'
        "        saveBtn.disabled = Boolean(busyAction);\n"
        '        var saveLabelKey = busyAction === "save" ? "projects.saving" : "projects.saveCheckpoint";\n'
        '        var saveSpan = document.createElement("span");\n'
        '        saveSpan.setAttribute("data-i18n", saveLabelKey);\n'
        "        saveSpan.textContent = t(saveLabelKey);\n"
        "        saveBtn.appendChild(saveSpan);\n"
        '        saveBtn.addEventListener("click", function () {\n'
        "          runSaveCheckpoint(project.name);\n"
        "        });\n"
        "        checkpointSlot.appendChild(saveBtn);\n"
        "\n"
        '        var undoBtn = document.createElement("button");\n'
        '        undoBtn.setAttribute("type", "button");\n'
        '        undoBtn.className = "hc-btn xs";\n'
        '        undoBtn.setAttribute("data-hc-action", "undo-checkpoint");\n'
        '        undoBtn.setAttribute("data-hc-project", project.name);\n'
        "        undoBtn.disabled = Boolean(busyAction) || !canUndoProject(project);\n"
        '        var undoLabelKey = busyAction === "undo" ? "projects.undoing" : "projects.undo";\n'
        '        var undoSpan = document.createElement("span");\n'
        '        undoSpan.setAttribute("data-i18n", undoLabelKey);\n'
        "        undoSpan.textContent = t(undoLabelKey);\n"
        "        undoBtn.appendChild(undoSpan);\n"
        '        undoBtn.addEventListener("click", function () {\n'
        "          runUndoCheckpoint(project.name, null);\n"
        "        });\n"
        "        checkpointSlot.appendChild(undoBtn);\n"
        "\n"
        "        if (project.can_redo) {\n"
        '          var redoBtn = document.createElement("button");\n'
        '          redoBtn.setAttribute("type", "button");\n'
        '          redoBtn.className = "hc-btn warn xs";\n'
        '          redoBtn.setAttribute("data-hc-action", "redo-checkpoint");\n'
        '          redoBtn.setAttribute("data-hc-project", project.name);\n'
        "          redoBtn.disabled = Boolean(busyAction);\n"
        '          var redoLabelKey = busyAction === "redo" ? "projects.redoing" : "projects.redo";\n'
        '          var redoSpan = document.createElement("span");\n'
        '          redoSpan.setAttribute("data-i18n", redoLabelKey);\n'
        "          redoSpan.textContent = t(redoLabelKey);\n"
        "          redoBtn.appendChild(redoSpan);\n"
        '          redoBtn.addEventListener("click", function () {\n'
        "            runRedoCheckpoint(project.name);\n"
        "          });\n"
        "          checkpointSlot.appendChild(redoBtn);\n"
        "        }\n"
        "\n"
        "        if (project.has_git && count > 0) {\n"
        "          var isOpen = Boolean(timelineOpenByProject[project.name]);\n"
        '          var timelineBtn = document.createElement("button");\n'
        '          timelineBtn.setAttribute("type", "button");\n'
        '          timelineBtn.className = "hc-btn xs";\n'
        '          timelineBtn.setAttribute("data-hc-action", "toggle-timeline");\n'
        '          timelineBtn.setAttribute("data-hc-project", project.name);\n'
        '          timelineBtn.setAttribute("aria-expanded", String(isOpen));\n'
        '          var tlKey = isOpen ? "projects.timelineHide" : "projects.timelineShow";\n'
        '          var tlSpan = document.createElement("span");\n'
        '          tlSpan.setAttribute("data-i18n", tlKey);\n'
        "          tlSpan.textContent = t(tlKey);\n"
        "          timelineBtn.appendChild(tlSpan);\n"
        '          timelineBtn.addEventListener("click", function () {\n'
        "            var nextOpen = !timelineOpenByProject[project.name];\n"
        "            timelineOpenByProject[project.name] = nextOpen;\n"
        "            if (nextOpen) {\n"
        "              loadTimeline(project.name);\n"
        "            } else {\n"
        "              renderProjects();\n"
        "            }\n"
        "          });\n"
        "          checkpointSlot.appendChild(timelineBtn);\n"
        "        }\n"
        "        actions.appendChild(checkpointSlot);\n"
        "\n"
        '        var linksRow = document.createElement("div");\n'
        '        linksRow.className = "hc-project-links";\n'
        "\n"
        "        if (project.has_env || project.has_env_example) {\n"
        '          var envLink = document.createElement("a");\n'
        '          envLink.className = "hc-btn xs";\n'
        '          envLink.setAttribute("href", envUrlFor(project));\n'
        '          envLink.setAttribute("data-hc-action", "open-project-env");\n'
        '          envLink.setAttribute("data-hc-project", project.name);\n'
        '          envLink.setAttribute("title", project.has_env ? t("projects.envTitle") : t("projects.envExampleTitle"));\n'
        '          var envIcon = document.createElement("span");\n'
        '          envIcon.setAttribute("aria-hidden", "true");\n'
        '          envIcon.textContent = "🔑 ";\n'
        '          var envLabel = document.createElement("span");\n'
        '          envLabel.setAttribute("data-i18n", "projects.env");\n'
        '          envLabel.textContent = t("projects.env");\n'
        "          envLink.appendChild(envIcon);\n"
        "          envLink.appendChild(envLabel);\n"
        "          linksRow.appendChild(envLink);\n"
        "        }\n"
        "\n"
        '        var filesLink = document.createElement("a");\n'
        '        filesLink.className = "hc-btn xs";\n'
        '        filesLink.setAttribute("href", filesUrlFor(projectPath));\n'
        '        filesLink.setAttribute("data-hc-action", "open-project-files");\n'
        '        var filesIcon = document.createElement("span");\n'
        '        filesIcon.setAttribute("aria-hidden", "true");\n'
        '        filesIcon.textContent = "📁 ";\n'
        '        var filesLabel = document.createElement("span");\n'
        '        filesLabel.setAttribute("data-i18n", "projects.openFiles");\n'
        '        filesLabel.textContent = t("projects.openFiles");\n'
        "        filesLink.appendChild(filesIcon);\n"
        "        filesLink.appendChild(filesLabel);\n"
        "        linksRow.appendChild(filesLink);\n"
        "\n"
        '        var zipLink = document.createElement("a");\n'
        '        zipLink.className = "hc-btn xs";\n'
        '        zipLink.setAttribute("href", zipUrlFor(projectPath, includeEnv));\n'
        '        zipLink.setAttribute("data-hc-action", "download-zip");\n'
        '        zipLink.setAttribute("data-hc-zip-path", projectPath);\n'
        '        zipLink.setAttribute("title", t("projects.downloadZipTitle"));\n'
        '        var zipIcon = document.createElement("span");\n'
        '        zipIcon.setAttribute("aria-hidden", "true");\n'
        '        zipIcon.textContent = "📦 ";\n'
        '        var zipLabel = document.createElement("span");\n'
        '        zipLabel.setAttribute("data-i18n", "projects.downloadZip");\n'
        '        zipLabel.textContent = t("projects.downloadZip");\n'
        "        zipLink.appendChild(zipIcon);\n"
        "        zipLink.appendChild(zipLabel);\n"
        "        linksRow.appendChild(zipLink);\n"
        "\n"
        '        var envToggle = document.createElement("label");\n'
        '        envToggle.className = "hc-zip-env-toggle";\n'
        '        envToggle.setAttribute("title", t("projects.includeEnvTitle"));\n'
        '        var envCheck = document.createElement("input");\n'
        '        envCheck.setAttribute("type", "checkbox");\n'
        '        envCheck.className = "hc-zip-env-checkbox";\n'
        '        envCheck.setAttribute("data-hc-action", "toggle-zip-include-env");\n'
        '        envCheck.setAttribute("data-hc-project", project.name);\n'
        "        envCheck.checked = includeEnv;\n"
        '        envCheck.addEventListener("change", function () {\n'
        "          includeEnvByPath[projectPath] = Boolean(envCheck.checked);\n"
        '          zipLink.setAttribute("href", zipUrlFor(projectPath, includeEnvByPath[projectPath]));\n'
        "        });\n"
        '        var envText = document.createElement("span");\n'
        '        envText.setAttribute("data-i18n", "projects.includeEnv");\n'
        '        envText.textContent = t("projects.includeEnv");\n'
        "        envToggle.appendChild(envCheck);\n"
        "        envToggle.appendChild(envText);\n"
        "        linksRow.appendChild(envToggle);\n"
        "        actions.appendChild(linksRow);\n"
        "        card.appendChild(actions);\n"
        "\n"
        "        var fb = feedbackByProject[project.name];\n"
        "        if (fb) {\n"
        '          var fbEl = document.createElement("div");\n'
        '          fbEl.className = "hc-project-feedback " + (fb.kind === "err" ? "err" : "ok");\n'
        '          fbEl.setAttribute("data-hc-slot", "project-feedback");\n'
        '          fbEl.setAttribute("role", "status");\n'
        '          var msgText = fb.kind === "err" && fb.detail ? fb.detail : t(fb.key);\n'
        "          if (fb.secretsProtected) {\n"
        '            msgText = msgText + " " + t("projects.feedbackSecretsProtected");\n'
        "          }\n"
        "          fbEl.textContent = msgText;\n"
        "          card.appendChild(fbEl);\n"
        "        }\n"
        "\n"
        "        renderTimelineSection(card, project, busyAction);\n"
        "        listWrap.appendChild(card);\n"
        "      })(projectsData[i]);\n"
        "    }\n"
        "    projectsListEl.appendChild(listWrap);\n"
        "  }\n"
        "  function loadProjects() {\n"
        '    if (typeof window.fetch !== "function") return;\n'
        "    var seq = ++projectsReqSeq;\n"
        "    if (projectsRefresh) projectsRefresh.disabled = true;\n"
        '    window.fetch("/api/projects", { credentials: "same-origin", cache: "no-store" })\n'
        "      .then(function (resp) {\n"
        '        if (!resp || !resp.ok) throw new Error("projects_http_error");\n'
        "        return resp.json();\n"
        "      })\n"
        "      .then(function (payload) {\n"
        "        if (seq !== projectsReqSeq) return;\n"
        "        if (projectsRefresh) projectsRefresh.disabled = false;\n"
        "        if (payload && payload.ok === false) {\n"
        "          projectsFailed = true;\n"
        "          renderProjects();\n"
        "          return;\n"
        "        }\n"
        "        projectsFailed = false;\n"
        "        projectsData = filterProjects(payload);\n"
        "        renderProjects();\n"
        "      })\n"
        "      .catch(function () {\n"
        "        if (seq !== projectsReqSeq) return;\n"
        "        if (projectsRefresh) projectsRefresh.disabled = false;\n"
        "        projectsFailed = true;\n"
        "        renderProjects();\n"
        "      });\n"
        "  }\n"
        "  if (projectsRefresh) {\n"
        '    projectsRefresh.addEventListener("click", loadProjects);\n'
        "  }\n"
        '  if (window.HolyClauderI18n && typeof window.HolyClauderI18n.subscribe === "function") {\n'
        "    window.HolyClauderI18n.subscribe(function () {\n"
        "      if (projectsFailed || projectsData !== null) renderProjects();\n"
        "    });\n"
        "  }\n"
        "  loadProjects();\n"
        "})();\n"
        "(function () {\n"
        '  var appsSection = document.getElementById("hc-apps-slot");\n'
        '  var appsListEl = document.getElementById("hc-apps-list");\n'
        '  var appsBadge = appsSection ? appsSection.querySelector("[data-hc-slot=\\"apps-count\\"]") : null;\n'
        '  var appsRefresh = document.getElementById("hc-apps-refresh");\n'
        "  if (!appsSection || !appsListEl) return;\n"
        "  var appsData = null;\n"
        "  var appsFailed = false;\n"
        "  var appsLoading = false;\n"
        "  var appsReqSeq = 0;\n"
        f"  var RESERVED_PORTS = {reserved_literal};\n"
        f"  var BROWSER_ENABLED = {browser_enabled_literal};\n"
        f"  var DIRECT_PRIMARY = {direct_primary_literal};\n"
        f"  var BROWSER_SURFACE_URL = {browser_url_literal};\n"
        "  function t(key) {\n"
        '    if (window.HolyClauderI18n && typeof window.HolyClauderI18n.t === "function") {\n'
        "      return window.HolyClauderI18n.t(key);\n"
        "    }\n"
        "    return key;\n"
        "  }\n"
        "  function formatAppCount(count) {\n"
        '    if (count === 1) return t("apps.countOne");\n'
        '    return t("apps.countMany").replace("{n}", String(count));\n'
        "  }\n"
        "  function safePort(app) {\n"
        "    var p = Number(app && app.port);\n"
        "    if (!Number.isInteger(p) || p < 1 || p > 65535) return null;\n"
        "    for (var i = 0; i < RESERVED_PORTS.length; i++) {\n"
        "      if (RESERVED_PORTS[i] === p) return null;\n"
        "    }\n"
        "    return p;\n"
        "  }\n"
        "  function previewUrlFor(app, port) {\n"
        '    if (app && typeof app.preview_url === "string" && /^\\/preview\\/\\d+\\/$/.test(app.preview_url)) {\n'
        "      return app.preview_url;\n"
        "    }\n"
        '    return "/preview/" + port + "/";\n'
        "  }\n"
        "  function studioUrlFor(app, port) {\n"
        '    if (app && typeof app.studio_url === "string" && /^\\/studio\\?port=\\d+$/.test(app.studio_url)) {\n'
        "      return app.studio_url;\n"
        "    }\n"
        '    return "/studio?port=" + port;\n'
        "  }\n"
        "  function directUrlFor(app, port) {\n"
        '    if (app && typeof app.direct_url === "string" && /^http:\\/\\/(?:127\\.0\\.0\\.1|\\[::1\\]):\\d+$/.test(app.direct_url)) {\n'
        "      return app.direct_url;\n"
        "    }\n"
        '    return "http://127.0.0.1:" + port;\n'
        "  }\n"
        "  function requestRemoteBrowser(port) {\n"
        '    if (!BROWSER_ENABLED || typeof window.fetch !== "function") return;\n'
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
        "  function renderAppsHeader() {\n"
        "    if (appsRefresh) {\n"
        "      appsRefresh.disabled = appsLoading;\n"
        '      var rKey = appsLoading ? "apps.refreshing" : "apps.refresh";\n'
        '      appsRefresh.setAttribute("data-i18n", rKey);\n'
        "      appsRefresh.textContent = t(rKey);\n"
        "    }\n"
        "    if (!appsBadge) return;\n"
        "    if (appsData && appsData.length > 0) {\n"
        '      appsBadge.className = "hc-badge ok";\n'
        '      appsBadge.removeAttribute("data-i18n");\n'
        "      appsBadge.textContent = formatAppCount(appsData.length);\n"
        "    } else {\n"
        '      appsBadge.className = "hc-badge";\n'
        '      appsBadge.setAttribute("data-i18n", "apps.badgeReady");\n'
        '      appsBadge.textContent = t("apps.badgeReady");\n'
        "    }\n"
        "  }\n"
        "  function renderAppsEmpty() {\n"
        '    var emptyBox = document.createElement("div");\n'
        '    emptyBox.className = "hc-empty";\n'
        '    var emptyTitle = document.createElement("div");\n'
        '    emptyTitle.className = "hc-empty-title";\n'
        '    emptyTitle.setAttribute("data-i18n", "apps.emptyTitle");\n'
        '    emptyTitle.textContent = t("apps.emptyTitle");\n'
        '    var emptyBody = document.createElement("div");\n'
        '    emptyBody.className = "hc-empty-body";\n'
        '    emptyBody.setAttribute("data-i18n", "apps.emptyBody");\n'
        '    emptyBody.textContent = t("apps.emptyBody");\n'
        '    var emptyActions = document.createElement("div");\n'
        '    emptyActions.className = "hc-empty-actions";\n'
        '    var claudeLink = document.createElement("a");\n'
        '    claudeLink.className = "hc-btn primary sm";\n'
        '    claudeLink.setAttribute("href", "/claude");\n'
        '    var claudeIcon = document.createElement("span");\n'
        '    claudeIcon.setAttribute("aria-hidden", "true");\n'
        '    claudeIcon.textContent = "🤖 ";\n'
        '    var claudeSpan = document.createElement("span");\n'
        '    claudeSpan.setAttribute("data-i18n", "apps.startClaude");\n'
        '    claudeSpan.textContent = t("apps.startClaude");\n'
        "    claudeLink.appendChild(claudeIcon);\n"
        "    claudeLink.appendChild(claudeSpan);\n"
        '    var studioLink = document.createElement("a");\n'
        '    studioLink.className = "hc-btn sm";\n'
        '    studioLink.setAttribute("href", "/studio");\n'
        '    var studioIcon = document.createElement("span");\n'
        '    studioIcon.setAttribute("aria-hidden", "true");\n'
        '    studioIcon.textContent = "◫ ";\n'
        '    var studioSpan = document.createElement("span");\n'
        '    studioSpan.setAttribute("data-i18n", "apps.emptyAction");\n'
        '    studioSpan.textContent = t("apps.emptyAction");\n'
        "    studioLink.appendChild(studioIcon);\n"
        "    studioLink.appendChild(studioSpan);\n"
        "    emptyActions.appendChild(claudeLink);\n"
        "    emptyActions.appendChild(studioLink);\n"
        "    emptyBox.appendChild(emptyTitle);\n"
        "    emptyBox.appendChild(emptyBody);\n"
        "    emptyBox.appendChild(emptyActions);\n"
        "    appsListEl.appendChild(emptyBox);\n"
        "  }\n"
        "  function buildAppMetaText(app, port) {\n"
        "    var parts = [];\n"
        '    if (app.source === "docker") {\n'
        '      if (app.container_name) parts.push(String(app.container_name));\n'
        '      if (app.private_port && app.private_port !== port) parts.push(":" + port + " → :" + app.private_port);\n'
        "    } else {\n"
        '      if (app.project) parts.push("/workspace/" + app.project);\n'
        '      if (app.process) parts.push(String(app.process));\n'
        '      if (app.ipv6_only && app.bind === "::1") parts.push("[::1]");\n'
        "    }\n"
        '    return parts.join(" · ");\n'
        "  }\n"
        "  function renderApps() {\n"
        "    renderAppsHeader();\n"
        '    appsListEl.textContent = "";\n'
        "    if (appsFailed) {\n"
        '      var errBox = document.createElement("div");\n'
        '      errBox.className = "hc-empty";\n'
        '      var errTitle = document.createElement("div");\n'
        '      errTitle.className = "hc-empty-title";\n'
        '      errTitle.setAttribute("data-i18n", "apps.loadError");\n'
        '      errTitle.textContent = t("apps.loadError");\n'
        '      var errActions = document.createElement("div");\n'
        '      errActions.className = "hc-empty-actions";\n'
        '      var retryBtn = document.createElement("button");\n'
        '      retryBtn.setAttribute("type", "button");\n'
        '      retryBtn.className = "hc-btn sm";\n'
        '      retryBtn.setAttribute("data-hc-action", "retry-apps");\n'
        '      retryBtn.textContent = t("apps.retry");\n'
        '      retryBtn.addEventListener("click", function () { loadApps(true); });\n'
        "      errActions.appendChild(retryBtn);\n"
        "      errBox.appendChild(errTitle);\n"
        "      errBox.appendChild(errActions);\n"
        "      appsListEl.appendChild(errBox);\n"
        "      return;\n"
        "    }\n"
        "    if (!appsData || appsData.length === 0) {\n"
        "      renderAppsEmpty();\n"
        "      return;\n"
        "    }\n"
        '    var listWrap = document.createElement("div");\n'
        '    listWrap.className = "hc-app-list";\n'
        "    for (var i = 0; i < appsData.length; i++) {\n"
        "      var app = appsData[i];\n"
        "      var port = safePort(app);\n"
        "      if (port === null) continue;\n"
        '      var source = app.source === "docker" ? "docker" : "container";\n'
        '      var labelText = (app.label && typeof app.label === "string") ? app.label : ("Port " + port);\n'
        "      var studioUrl = studioUrlFor(app, port);\n"
        "      var previewUrl = previewUrlFor(app, port);\n"
        "      var directUrl = directUrlFor(app, port);\n"
        "\n"
        '      var card = document.createElement("article");\n'
        '      card.className = "hc-app-card";\n'
        '      card.setAttribute("data-hc-app-port", String(port));\n'
        '      card.setAttribute("data-hc-app-source", source);\n'
        "\n"
        '      var head = document.createElement("div");\n'
        '      head.className = "hc-app-head";\n'
        '      var nameLink = document.createElement("a");\n'
        '      nameLink.className = "hc-app-name";\n'
        '      nameLink.setAttribute("href", studioUrl);\n'
        '      nameLink.setAttribute("data-hc-action", "open-app-card");\n'
        '      var dot = document.createElement("span");\n'
        '      dot.className = "hc-dot ok";\n'
        '      dot.setAttribute("aria-hidden", "true");\n'
        '      var nameSpan = document.createElement("span");\n'
        "      nameSpan.textContent = labelText;\n"
        "      nameLink.appendChild(dot);\n"
        "      nameLink.appendChild(nameSpan);\n"
        "\n"
        '      var badges = document.createElement("div");\n'
        '      badges.className = "hc-app-badges";\n'
        '      var portBadge = document.createElement("span");\n'
        '      portBadge.className = "hc-badge hc-mono ok";\n'
        '      portBadge.setAttribute("data-hc-app-badge", "port");\n'
        '      portBadge.textContent = ":" + port;\n'
        '      var srcBadge = document.createElement("span");\n'
        '      srcBadge.className = "hc-badge";\n'
        '      srcBadge.setAttribute("data-hc-app-badge", "source");\n'
        '      var srcKey = source === "docker" ? "apps.sourceDocker" : "apps.sourceContainer";\n'
        '      srcBadge.setAttribute("data-i18n", srcKey);\n'
        "      srcBadge.textContent = t(srcKey);\n"
        "      badges.appendChild(portBadge);\n"
        "      badges.appendChild(srcBadge);\n"
        "      head.appendChild(nameLink);\n"
        "      head.appendChild(badges);\n"
        "      card.appendChild(head);\n"
        "\n"
        "      var metaText = buildAppMetaText(app, port);\n"
        "      if (metaText) {\n"
        '        var metaEl = document.createElement("div");\n'
        '        metaEl.className = "hc-app-meta";\n'
        "        metaEl.textContent = metaText;\n"
        "        card.appendChild(metaEl);\n"
        "      }\n"
        "\n"
        '      var actions = document.createElement("div");\n'
        '      actions.className = "hc-app-actions";\n'
        "\n"
        '      var studioBtn = document.createElement("a");\n'
        '      studioBtn.className = DIRECT_PRIMARY ? "hc-btn xs" : "hc-btn primary xs";\n'
        '      studioBtn.setAttribute("href", studioUrl);\n'
        '      studioBtn.setAttribute("data-hc-action", "open-app-studio");\n'
        '      var studioIc = document.createElement("span");\n'
        '      studioIc.setAttribute("aria-hidden", "true");\n'
        '      studioIc.textContent = "◫ ";\n'
        '      var studioLbl = document.createElement("span");\n'
        '      studioLbl.setAttribute("data-i18n", "apps.studio");\n'
        '      studioLbl.textContent = t("apps.studio");\n'
        "      studioBtn.appendChild(studioIc);\n"
        "      studioBtn.appendChild(studioLbl);\n"
        "      actions.appendChild(studioBtn);\n"
        "\n"
        '      var previewBtn = document.createElement("a");\n'
        '      previewBtn.className = "hc-btn xs";\n'
        '      previewBtn.setAttribute("href", previewUrl);\n'
        '      previewBtn.setAttribute("data-hc-action", "open-app-preview");\n'
        '      var previewLbl = document.createElement("span");\n'
        '      previewLbl.setAttribute("data-i18n", "apps.preview");\n'
        '      previewLbl.textContent = t("apps.preview");\n'
        "      previewBtn.appendChild(previewLbl);\n"
        "      actions.appendChild(previewBtn);\n"
        "\n"
        '      var directBtn = document.createElement("a");\n'
        '      directBtn.className = DIRECT_PRIMARY ? "hc-btn primary xs" : "hc-btn xs";\n'
        '      directBtn.setAttribute("href", directUrl);\n'
        '      directBtn.setAttribute("target", "_blank");\n'
        '      directBtn.setAttribute("rel", "noopener noreferrer");\n'
        '      directBtn.setAttribute("data-hc-action", "open-app-direct");\n'
        '      directBtn.setAttribute("title", t("apps.openDirectTitle") + " (" + directUrl + ")");\n'
        '      var directLbl = document.createElement("span");\n'
        '      directLbl.setAttribute("data-i18n", "apps.open");\n'
        '      directLbl.textContent = t("apps.open");\n'
        '      var directHost = document.createElement("span");\n'
        '      directHost.className = "hc-mono";\n'
        '      directHost.textContent = " " + directUrl;\n'
        '      var directExt = document.createElement("span");\n'
        '      directExt.setAttribute("aria-hidden", "true");\n'
        '      directExt.textContent = " ↗";\n'
        "      directBtn.appendChild(directLbl);\n"
        "      directBtn.appendChild(directHost);\n"
        "      directBtn.appendChild(directExt);\n"
        "      actions.appendChild(directBtn);\n"
        "\n"
        "      if (BROWSER_ENABLED) {\n"
        '        var browserBtn = document.createElement("a");\n'
        '        browserBtn.className = "hc-btn xs";\n'
        '        browserBtn.setAttribute("href", BROWSER_SURFACE_URL);\n'
        '        browserBtn.setAttribute("target", "_blank");\n'
        '        browserBtn.setAttribute("rel", "noopener noreferrer");\n'
        '        browserBtn.setAttribute("data-hc-action", "open-app-browser");\n'
        '        browserBtn.setAttribute("title", t("apps.browserTitle"));\n'
        '        var browserIc = document.createElement("span");\n'
        '        browserIc.setAttribute("aria-hidden", "true");\n'
        '        browserIc.textContent = "🌐 ";\n'
        '        var browserLbl = document.createElement("span");\n'
        '        browserLbl.setAttribute("data-i18n", "apps.browser");\n'
        '        browserLbl.textContent = t("apps.browser");\n'
        "        browserBtn.appendChild(browserIc);\n"
        "        browserBtn.appendChild(browserLbl);\n"
        "        browserBtn.addEventListener(\"click\", function () {\n"
        "          requestRemoteBrowser(port);\n"
        "        });\n"
        "        actions.appendChild(browserBtn);\n"
        "      }\n"
        "\n"
        "      card.appendChild(actions);\n"
        "      listWrap.appendChild(card);\n"
        "    }\n"
        "    if (listWrap.children.length === 0) {\n"
        "      renderAppsEmpty();\n"
        "      return;\n"
        "    }\n"
        "    appsListEl.appendChild(listWrap);\n"
        "  }\n"
        "  function loadApps(forceRefresh) {\n"
        '    if (typeof window.fetch !== "function") return;\n'
        "    if (appsLoading && !forceRefresh) return;\n"
        "    var seq = ++appsReqSeq;\n"
        "    appsLoading = true;\n"
        "    renderAppsHeader();\n"
        '    var url = forceRefresh ? "/api/apps?refresh=1" : "/api/apps";\n'
        '    window.fetch(url, { credentials: "same-origin", cache: "no-store" })\n'
        "      .then(function (resp) {\n"
        '        if (!resp || !resp.ok) throw new Error("apps_http_error");\n'
        "        return resp.json();\n"
        "      })\n"
        "      .then(function (payload) {\n"
        "        if (seq !== appsReqSeq) return;\n"
        "        appsLoading = false;\n"
        "        if (payload && payload.ok === false) {\n"
        "          appsFailed = true;\n"
        "          renderApps();\n"
        "          return;\n"
        "        }\n"
        "        appsFailed = false;\n"
        "        appsData = (payload && Array.isArray(payload.apps)) ? payload.apps.filter(function (app) { return safePort(app) !== null; }) : [];\n"
        "        renderApps();\n"
        "      })\n"
        "      .catch(function () {\n"
        "        if (seq !== appsReqSeq) return;\n"
        "        appsLoading = false;\n"
        "        appsFailed = true;\n"
        "        renderApps();\n"
        "      });\n"
        "  }\n"
        "  if (appsRefresh) {\n"
        '    appsRefresh.addEventListener("click", function () { loadApps(true); });\n'
        "  }\n"
        '  if (typeof window.addEventListener === "function") {\n'
        '    window.addEventListener("focus", function () {\n'
        "      if (!appsLoading) loadApps(false);\n"
        "    });\n"
        "  }\n"
        '  if (typeof document.addEventListener === "function") {\n'
        '    document.addEventListener("visibilitychange", function () {\n'
        "      if (!document.hidden && !appsLoading) loadApps(false);\n"
        "    });\n"
        "  }\n"
        '  if (window.HolyClauderI18n && typeof window.HolyClauderI18n.subscribe === "function") {\n'
        "    window.HolyClauderI18n.subscribe(function () {\n"
        "      if (appsFailed || appsData !== null) renderApps();\n"
        "      else renderAppsHeader();\n"
        "    });\n"
        "  }\n"
        "  loadApps(false);\n"
        "})();\n"
        "</script>"
    )


def render_dashboard_html(
    lang: str = DEFAULT_LANG,
    *,
    reserved_ports: frozenset[int] | None = None,
    browser_url: str | None = None,
    browser_mode: str = BROWSER_MODE_REMOTE,
) -> str:
    """Render the responsive Variant A Dashboard HTML document.

    ``reserved_ports`` lets the router pass the configured browser-stack and
    listener ports so the Running Apps panel never renders a card (or count)
    for HolyClauder's own plumbing. ``browser_url`` is derived by the router
    from the current request host and the published browser port; when it is
    omitted a loopback-host default is used for standalone renders.
    ``browser_mode`` is the resolved router mode:

    * ``remote`` keeps today's enabled **Remote browser** actions.
    * ``off`` keeps today's disabled span.
    * ``local`` omits the remote-browser actions entirely and promotes each
      app card's Direct **Open** action to the primary button.
    """
    tr = lambda key: translate(key, lang)
    t = lambda key: escape(tr(key))
    effective_browser_url = browser_url or _default_browser_surface_url()
    if browser_mode == BROWSER_MODE_LOCAL:
        # No remote surface is running: omit the global actions rather than
        # rendering them disabled, and drop the per-app Browser action (see
        # _dashboard_script). The direct Open action becomes primary instead.
        hero_browser_action = ""
        apps_browser_action = ""
    else:
        browser_enabled = browser_mode != BROWSER_MODE_OFF
        hero_browser_action = _browser_action_html(
            tr,
            effective_browser_url,
            browser_enabled,
            element_id="hc-open-browser",
        )
        apps_browser_action = _browser_action_html(
            tr,
            effective_browser_url,
            browser_enabled,
            element_id="hc-apps-open-browser",
        )
    bar = render_mission_control_bar(active_tab="home", include_terminal_controls=False, lang=lang)
    css = mission_control_css(terminal_mode=False) + _dashboard_css()

    return (
        f'<!doctype html>\n<html lang="{escape(lang, quote=True)}" data-i18n-page-title="page.dashboardTitle">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">\n'
        f"<title>{t('page.dashboardTitle')}</title>\n"
        f"{render_theme_bootstrap_script()}\n"
        f"<style>{css}</style>\n"
        "</head>\n"
        "<body>\n"
        f"{bar}\n"
        f'<main class="{DASHBOARD_MARKER} hc-dash-main">\n'
        '  <section id="hc-checklist-slot" class="hc-card hc-checklist" data-hc-slot="checklist" aria-labelledby="hc-checklist-heading">\n'
        '    <div class="hc-card-head" id="hc-checklist-head">\n'
        f'      <h2 id="hc-checklist-heading" class="hc-card-title"><span class="hc-dot warn" id="hc-checklist-pill-dot" aria-hidden="true"></span> <span data-i18n="checklist.title">{t("checklist.title")}</span></h2>\n'
        '      <div class="hc-card-head-right">\n'
        f'        <span class="hc-badge" id="hc-checklist-summary" data-hc-slot="checklist-summary" data-i18n="checklist.summaryDefault">{t("checklist.summaryDefault")}</span>\n'
        f'        <button type="button" class="hc-btn sm hc-checklist-recheck" id="hc-checklist-recheck" data-hc-action="recheck" data-i18n="checklist.recheck">{t("checklist.recheck")}</button>\n'
        f'        <button type="button" class="hc-btn sm hc-checklist-toggle" id="hc-checklist-toggle" aria-expanded="true" aria-controls="hc-checklist-body" data-i18n="checklist.hide">{t("checklist.hide")}</button>\n'
        "      </div>\n"
        "    </div>\n"
        '    <div id="hc-checklist-body" class="hc-checklist-body" data-hc-slot="checklist-items">\n'
        '      <div class="hc-check-row">\n'
        '        <div class="hc-check-copy">\n'
        f'          <div class="hc-check-label"><span class="hc-dot warn" aria-hidden="true"></span> <span data-i18n="checklist.claudeTitle">{t("checklist.claudeTitle")}</span></div>\n'
        f'          <div class="hc-check-hint" data-i18n="checklist.claudeHint">{t("checklist.claudeHint")}</div>\n'
        "        </div>\n"
        f'        <a class="hc-btn primary sm" href="/claude" data-i18n="checklist.claudeAction">{t("checklist.claudeAction")}</a>\n'
        "      </div>\n"
        '      <div class="hc-check-row">\n'
        '        <div class="hc-check-copy">\n'
        f'          <div class="hc-check-label"><span class="hc-dot ok" aria-hidden="true"></span> <span data-i18n="checklist.gitTitle">{t("checklist.gitTitle")}</span></div>\n'
        f'          <div class="hc-check-hint" data-i18n="checklist.gitHint">{t("checklist.gitHint")}</div>\n'
        "        </div>\n"
        f'        <a class="hc-btn sm" href="/shell" data-i18n="checklist.gitAction">{t("checklist.gitAction")}</a>\n'
        "      </div>\n"
        '      <div class="hc-check-row">\n'
        '        <div class="hc-check-copy">\n'
        f'          <div class="hc-check-label"><span class="hc-dot ok" aria-hidden="true"></span> <span data-i18n="checklist.dbTitle">{t("checklist.dbTitle")}</span></div>\n'
        f'          <div class="hc-check-hint" data-i18n="checklist.dbHint">{t("checklist.dbHint")}</div>\n'
        "        </div>\n"
        f'        <a class="hc-btn sm" href="/database" target="_blank" rel="noopener noreferrer"><span data-i18n="checklist.dbAction">{t("checklist.dbAction")}</span> <span aria-hidden="true">↗</span></a>\n'
        "      </div>\n"
        "    </div>\n"
        "  </section>\n"
        '  <section class="hc-hero" data-hc-slot="hero">\n'
        '    <div class="hc-hero-copy">\n'
        f'      <h1 class="hc-hero-title" data-i18n="hero.title">{t("hero.title")}</h1>\n'
        f'      <p class="hc-hero-sub" data-i18n="hero.subtitle">{t("hero.subtitle")}</p>\n'
        "    </div>\n"
        '    <div class="hc-hero-actions">\n'
        '      <div class="hc-hero-primary">\n'
        f'        <a class="hc-btn primary" href="/claude"><span aria-hidden="true">🤖</span> <span data-i18n="hero.startCoding">{t("hero.startCoding")}</span></a>\n'
        f'        <a class="hc-btn" href="/studio"><span aria-hidden="true">◫</span> <span data-i18n="hero.openStudio">{t("hero.openStudio")}</span></a>\n'
        "      </div>\n"
        '      <div class="hc-hero-secondary">\n'
        f'        <a class="hc-btn sm" href="/files"><span aria-hidden="true">📁</span> <span data-i18n="hero.openFiles">{t("hero.openFiles")}</span></a>\n'
        f'        <a class="hc-btn sm" href="/shell"><span aria-hidden="true">$_</span> <span data-i18n="hero.openShell">{t("hero.openShell")}</span></a>\n'
        f'        {hero_browser_action}\n'
        f'        <a class="hc-btn sm" href="/database" target="_blank" rel="noopener noreferrer"><span aria-hidden="true">🗄</span> <span data-i18n="hero.openDatabase">{t("hero.openDatabase")}</span> <span aria-hidden="true">↗</span></a>\n'
        "      </div>\n"
        "    </div>\n"
        "  </section>\n"
        '  <div class="hc-grid">\n'
        '    <section id="hc-apps-slot" class="hc-card" data-hc-slot="running-apps" aria-labelledby="hc-apps-heading">\n'
        '      <div class="hc-card-head">\n'
        f'        <h2 id="hc-apps-heading" class="hc-card-title"><span aria-hidden="true">🚀</span> <span data-i18n="apps.title">{t("apps.title")}</span></h2>\n'
        '        <div class="hc-card-head-right">\n'
        f'          <span class="hc-badge" id="hc-apps-count" data-hc-slot="apps-count" data-i18n="apps.badgeReady">{t("apps.badgeReady")}</span>\n'
        f'          {apps_browser_action}\n'
        f'          <button type="button" class="hc-btn sm" id="hc-apps-refresh" data-hc-action="refresh-apps" data-i18n="apps.refresh">{t("apps.refresh")}</button>\n'
        "        </div>\n"
        "      </div>\n"
        '      <div id="hc-apps-list" class="hc-slot-body" data-hc-slot="running-apps-list">\n'
        '        <div class="hc-empty">\n'
        f'          <div class="hc-empty-title" data-i18n="apps.emptyTitle">{t("apps.emptyTitle")}</div>\n'
        f'          <div class="hc-empty-body" data-i18n="apps.emptyBody">{t("apps.emptyBody")}</div>\n'
        '          <div class="hc-empty-actions">\n'
        f'            <a class="hc-btn primary sm" href="/claude"><span aria-hidden="true">🤖</span> <span data-i18n="apps.startClaude">{t("apps.startClaude")}</span></a>\n'
        f'            <a class="hc-btn sm" href="/studio"><span aria-hidden="true">◫</span> <span data-i18n="apps.emptyAction">{t("apps.emptyAction")}</span></a>\n'
        "          </div>\n"
        "        </div>\n"
        "      </div>\n"
        "    </section>\n"
        '    <section id="hc-projects-slot" class="hc-card" data-hc-slot="workspace-projects" aria-labelledby="hc-projects-heading">\n'
        '      <div class="hc-card-head">\n'
        f'        <h2 id="hc-projects-heading" class="hc-card-title"><span aria-hidden="true">⏱</span> <span data-i18n="projects.title">{t("projects.title")}</span></h2>\n'
        '        <div class="hc-card-head-right">\n'
        f'          <span class="hc-badge hc-mono" data-hc-slot="projects-badge" data-i18n="projects.badgeReady">{t("projects.badgeReady")}</span>\n'
        f'          <button type="button" class="hc-btn sm" id="hc-projects-refresh" data-hc-action="refresh-projects" data-i18n="projects.refresh">{t("projects.refresh")}</button>\n'
        "        </div>\n"
        "      </div>\n"
        '      <div id="hc-projects-list" class="hc-slot-body" data-hc-slot="workspace-projects-list">\n'
        '        <div class="hc-empty">\n'
        f'          <div class="hc-empty-title" data-i18n="projects.emptyTitle">{t("projects.emptyTitle")}</div>\n'
        f'          <div class="hc-empty-body" data-i18n="projects.emptyBody">{t("projects.emptyBody")}</div>\n'
        '          <div class="hc-empty-actions">\n'
        f'            <a class="hc-btn sm" href="/files"><span aria-hidden="true">📁</span> <span data-i18n="projects.browseFiles">{t("projects.browseFiles")}</span></a>\n'
        "          </div>\n"
        "        </div>\n"
        "      </div>\n"
        "    </section>\n"
        "  </div>\n"
        "</main>\n"
        f"{render_i18n_script()}\n"
        f"{_dashboard_script(reserved_ports, browser_mode=browser_mode, browser_url=effective_browser_url)}\n"
        "</body>\n"
        "</html>\n"
    )
