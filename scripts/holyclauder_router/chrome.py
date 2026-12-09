"""Shared 40px Mission Control Strip chrome and bilingual client runtime.

Reused across the Dashboard (/), terminal pages (/claude/, /shell/), and upcoming
router-owned routes (/files, /studio) so every surface shares one navigation
bar and one persisted EN/TH language switch.
"""
from __future__ import annotations

from dataclasses import dataclass
from html import escape

from .i18n import (
    DEFAULT_LANG,
    KEYBOARD_LANG_STORAGE_KEY,
    THEME_STORAGE_KEY,
    UI_LANG_STORAGE_KEY,
    translate,
    ui_strings_json,
)

MISSION_CONTROL_MARKER = "hc-mc-bar"
MISSION_CONTROL_HEIGHT_PX = 40


@dataclass(frozen=True)
class NavItem:
    key: str
    href: str
    icon: str
    i18n_key: str
    external: bool = False
    title_i18n_key: str = ""


NAV_ITEMS: tuple[NavItem, ...] = (
    NavItem("home", "/", "⚡", "nav.home"),
    NavItem("claude", "/claude", "🤖", "nav.agent"),
    NavItem("studio", "/studio", "◫", "nav.studio"),
    NavItem("files", "/files", "📁", "nav.files"),
    NavItem("shell", "/shell", "$_", "nav.shell"),
    NavItem(
        "database",
        "/database",
        "🗄",
        "nav.database",
        external=True,
        title_i18n_key="nav.databaseTitle",
    ),
)


def mission_control_css(*, terminal_mode: bool = False) -> str:
    """Return CSS for the 40px Mission Control Strip (without <style> tags)."""
    base = (
        # --- shared design tokens (dark defaults, light overrides) ---
        ":root,html[data-hc-theme='dark']{"
        "color-scheme:dark;"
        "--bg:#0f1117;--surface:#171a23;--surface-2:#1f2432;--border:#2a3042;"
        "--text:#e8ecf5;--muted:#94a0b8;--accent:#6c8cff;--accent-2:#4f6ef7;"
        "--ok:#22c55e;--warn:#f59e0b;--err:#ef4444;--radius:10px;"
        "--font:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'Noto Sans Thai',"
        "'PingFang SC','Microsoft YaHei','Noto Sans CJK SC',sans-serif;"
        "--mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;"
        "--text-strong:#fff;--muted-strong:#cfd8ea;--hover:#262c3d;--active:#343d57;"
        "--input-bg:#0d1018;--divider:rgba(255,255,255,.08);"
        "--hero-bg:linear-gradient(135deg,#1a2340,#161b2a);--hero-border:#304170;"
        "--code-bg:rgba(0,0,0,.35);--code-text:#dbeafe;"
        "--chip-bg:rgba(108,140,255,.12);--chip-border:rgba(108,140,255,.25);--chip-text:#c7d2fe;"
        "--ok-soft-bg:rgba(34,197,94,.14);--ok-soft-border:rgba(34,197,94,.45);--ok-soft-text:#bbf7d0;"
        "--warn-soft-bg:rgba(245,158,11,.14);--warn-soft-border:rgba(245,158,11,.45);--warn-soft-text:#fde68a;"
        "--err-soft-bg:rgba(239,68,68,.14);--err-soft-border:rgba(239,68,68,.45);--err-soft-text:#fecaca;"
        "--shadow:0 16px 40px rgba(0,0,0,.45);"
        "--timeline-bg:rgba(0,0,0,.22);--timeline-border:rgba(255,255,255,.06);--backdrop:rgba(0,0,0,.65);"
        "--overlay-bg:rgba(15,19,30,.78);--overlay-card:#151a27;--overlay-card-border:#45527a;"
        "--toast-bg:#171c2b;--toast-border:#394466;--toast-err-bg:#26171c;--toast-err-border:#d9534f;"
        "--toast-status:#8fb0ff;--toast-err-status:#ff9b99;--toast-path-bg:#10141f;--toast-path-border:#262e45;"
        "--kb-bg:#000;--kb-key-bg:#2d2d2d;--kb-key-text:#eee;--kb-key-active:#4d4d4d;"
        "--kb-accent:#0078d4;--kb-enter:#0d6efd;"
        "--term-bg:#000;--term-fg:#fff"
        "}"
        "html[data-hc-theme='light']{"
        "color-scheme:light;"
        "--bg:#f4f6fb;--surface:#fff;--surface-2:#eef2f9;--border:#d5dceb;"
        "--text:#1b2233;--muted:#5b667d;--accent:#3b5bfd;--accent-2:#3350e8;"
        "--ok:#16a34a;--warn:#b45309;--err:#dc2626;"
        "--text-strong:#0d1220;--muted-strong:#3f4a61;--hover:#e8edf8;--active:#dbe3f3;"
        "--input-bg:#fff;--divider:#e3e8f2;"
        "--hero-bg:linear-gradient(135deg,#e8eeff,#f7f9ff);--hero-border:#c3cff7;"
        "--code-bg:#f1f4fa;--code-text:#1d4ed8;"
        "--chip-bg:#e9eeff;--chip-border:#c7d4ff;--chip-text:#2a45c7;"
        "--ok-soft-bg:#e8f8ee;--ok-soft-border:#a7e3bd;--ok-soft-text:#137a3b;"
        "--warn-soft-bg:#fff5e5;--warn-soft-border:#f5cf94;--warn-soft-text:#8a4b06;"
        "--err-soft-bg:#fdecec;--err-soft-border:#f3b4b4;--err-soft-text:#a61b1b;"
        "--shadow:0 16px 40px rgba(24,39,75,.16);"
        "--timeline-bg:#f6f8fc;--timeline-border:#e3e8f2;--backdrop:rgba(24,39,75,.35);"
        "--overlay-bg:rgba(244,246,251,.82);--overlay-card:#fff;--overlay-card-border:#b9c6e6;"
        "--toast-bg:#fff;--toast-border:#c7d2e8;--toast-err-bg:#fdecec;--toast-err-border:#dc2626;"
        "--toast-status:#2a45c7;--toast-err-status:#a61b1b;--toast-path-bg:#f5f7fc;--toast-path-border:#d5dceb;"
        "--kb-bg:#e9edf6;--kb-key-bg:#fff;--kb-key-text:#1b2233;--kb-key-active:#d7e0f5;"
        "--kb-accent:#3b5bfd;--kb-enter:#3b5bfd;"
        "--term-bg:#f7f8fb;--term-fg:#1f2430"
        "}"
        ".hc-mc-bar,.hc-mc-bar *{box-sizing:border-box}"
        ".hc-mc-bar{"
        "height:calc(40px + env(safe-area-inset-top,0px));"
        "min-height:40px;"
        "padding:env(safe-area-inset-top,0px) 10px 0 10px;"
        "background:var(--surface);"
        "border-bottom:1px solid var(--border);"
        "color:var(--text);"
        "font-family:var(--font);"
        "display:flex;align-items:center;justify-content:space-between;gap:8px;"
        "user-select:none;-webkit-user-select:none"
        "}"
        ".hc-mc-tabs{"
        "display:flex;align-items:center;gap:4px;"
        "overflow-x:auto;overflow-y:hidden;min-width:0;flex:1 1 auto;"
        "scrollbar-width:none;-webkit-overflow-scrolling:touch"
        "}"
        ".hc-mc-tabs::-webkit-scrollbar{display:none}"
        ".hc-mc-tab{"
        "display:inline-flex;align-items:center;gap:5px;flex-shrink:0;"
        "height:28px;padding:0 10px;border-radius:6px;"
        "border:1px solid transparent;background:transparent;"
        "color:var(--muted-strong);font-size:13px;line-height:1;text-decoration:none;"
        "white-space:nowrap;cursor:pointer;"
        "touch-action:manipulation;-webkit-tap-highlight-color:transparent"
        "}"
        ".hc-mc-tab:hover{background:var(--surface-2);color:var(--text-strong)}"
        ".hc-mc-tab.active{background:var(--surface-2);border-color:var(--accent);color:var(--text-strong);font-weight:600}"
        ".hc-mc-ext{font-size:11px;opacity:.75}"
        ".hc-embed-title{display:none;align-items:center;gap:6px;font-size:13px;font-weight:600;color:var(--text);min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}"
        ".hc-mc-right{display:flex;align-items:center;gap:6px;flex-shrink:0;position:relative}"
        ".hc-mc-slot-actions{display:inline-flex;align-items:center;gap:6px}"
        ".hc-mc-slot-actions:empty{display:none}"
        ".hc-mc-tool,.hc-kb-toggle,.hc-kb-lang{"
        "position:static;display:inline-flex;align-items:center;justify-content:center;gap:4px;"
        "height:28px;min-width:34px;padding:0 8px;border-radius:6px;"
        "border:1px solid var(--border);background:var(--surface-2);color:var(--text);"
        "font:inherit;font-size:12px;font-weight:600;line-height:1;"
        "cursor:pointer;touch-action:manipulation;-webkit-tap-highlight-color:transparent"
        "}"
        ".hc-kb-toggle{width:34px;padding:0;font-size:15px;font-weight:400}"
        ".hc-kb-lang{min-width:38px;font-size:13px}"
        ".hc-settings-toggle{width:34px;padding:0;font-size:15px;font-weight:400}"
        ".hc-mc-tool:hover,.hc-kb-toggle:hover,.hc-kb-lang:hover,.hc-settings-toggle:hover{border-color:var(--accent);background:var(--active)}"
        ".hc-mc-tool:active,.hc-kb-toggle:active,.hc-kb-lang:active,.hc-settings-toggle:active{background:var(--active)}"
        ".hc-settings-panel{"
        "position:absolute;top:calc(100% + 6px);right:0;z-index:70;"
        "display:flex;flex-direction:column;gap:8px;min-width:216px;padding:10px;"
        "border:1px solid var(--border);border-radius:10px;background:var(--surface);"
        "box-shadow:var(--shadow)"
        "}"
        ".hc-settings-panel[hidden]{display:none}"
        ".hc-settings-field{display:flex;align-items:center;justify-content:space-between;gap:10px;font-size:12px;color:var(--muted);white-space:nowrap}"
        ".hc-settings-field .hc-mc-select{max-width:none;min-width:120px}"
        ".hc-mc-select{"
        "height:28px;max-width:118px;padding:0 5px;border-radius:6px;"
        "border:1px solid var(--border);background:var(--surface-2);color:var(--text);"
        "font:inherit;font-size:12px;cursor:pointer;"
        "touch-action:manipulation;-webkit-tap-highlight-color:transparent"
        "}"
        ".hc-mc-select:hover{border-color:var(--accent)}"
        ".hc-mc-select:focus-visible{outline:2px solid var(--accent);outline-offset:1px}"
        ".hc-lang-select{max-width:96px}"
        ".hc-theme-select{max-width:118px}"
        "@media (max-width:600px){"
        ".hc-mc-bar{padding:env(safe-area-inset-top,0px) 6px 0 6px;gap:6px}"
        ".hc-mc-tab{padding:0 8px;font-size:12px}"
        ".hc-mc-select{max-width:88px;font-size:11.5px}"
        ".hc-theme-select{max-width:96px}"
        "}"
        # On wide screens the settings selects sit inline in the bar; on phones
        # they collapse into the gear popover to keep the tab strip usable.
        "@media (min-width:601px){"
        ".hc-settings-toggle{display:none}"
        ".hc-settings-panel{"
        "position:static;display:flex;flex-direction:row;gap:8px;align-items:center;"
        "min-width:0;padding:0;border:0;background:transparent;box-shadow:none"
        "}"
        ".hc-settings-panel[hidden]{display:flex}"
        ".hc-settings-field>span{display:none}"
        ".hc-settings-field .hc-mc-select{min-width:0}"
        "}"
    )
    if terminal_mode:
        base += (
            ".hc-mc-bar{position:fixed;top:0;left:0;right:0;z-index:60}"
            "#terminal-container{"
            "position:fixed!important;"
            "top:calc(40px + env(safe-area-inset-top,0px))!important;"
            "left:0!important;right:0!important;bottom:0!important;"
            "width:100%!important;"
            "height:calc(100% - 40px - env(safe-area-inset-top,0px))!important;"
            "box-sizing:border-box!important"
            "}"
            "html.hc-embed-mode .hc-mc-bar{padding-top:0;height:40px;min-height:40px;background:var(--surface)}"
            "html.hc-embed-mode .hc-mc-tabs{display:none}"
            "html.hc-embed-mode .hc-embed-title{display:inline-flex}"
            "html.hc-embed-mode #terminal-container{"
            "top:40px!important;height:calc(100% - 40px)!important"
            "}"
        )
    else:
        base += ".hc-mc-bar{position:sticky;top:0;z-index:60}"
    return base


def _render_nav_link(item: NavItem, active_tab: str, lang: str) -> str:
    is_active = bool(active_tab) and item.key == active_tab
    classes = "hc-mc-tab active" if is_active else "hc-mc-tab"
    attrs = [
        f'class="{classes}"',
        f'href="{escape(item.href, quote=True)}"',
        f'data-hc-nav="{escape(item.key, quote=True)}"',
    ]
    if is_active:
        attrs.append('aria-current="page"')
    if item.external:
        attrs.append('target="_blank"')
        attrs.append('rel="noopener noreferrer"')
    if item.title_i18n_key:
        title_text = escape(translate(item.title_i18n_key, lang), quote=True)
        attrs.append(f'title="{title_text}"')
        attrs.append(f'data-i18n-title="{escape(item.title_i18n_key, quote=True)}"')
    label = escape(translate(item.i18n_key, lang))
    ext = ' <span class="hc-mc-ext" aria-hidden="true">↗</span>' if item.external else ""
    return (
        f'<a {" ".join(attrs)}>'
        f'<span aria-hidden="true">{escape(item.icon)}</span>'
        f'<span data-i18n="{escape(item.i18n_key, quote=True)}">{label}</span>'
        f"{ext}</a>"
    )


def render_mission_control_bar(
    active_tab: str = "",
    *,
    include_terminal_controls: bool = False,
    extra_right_html: str = "",
    lang: str = DEFAULT_LANG,
) -> str:
    """Render the shared 40px Mission Control Strip header HTML."""
    nav_links = "".join(_render_nav_link(item, active_tab, lang) for item in NAV_ITEMS)
    nav_aria = escape(translate("nav.ariaLabel", lang), quote=True)
    lang_aria = escape(translate("nav.langLabel", lang), quote=True)
    theme_aria = escape(translate("theme.ariaLabel", lang), quote=True)
    kb_aria = escape(translate("nav.keyboardHide", lang), quote=True)

    lang_select = (
        f'<select class="hc-mc-select hc-lang-select" data-hc-lang-select="1" '
        f'aria-label="{lang_aria}" data-i18n-aria-label="nav.langLabel">'
        '<option value="en"'
        f'{" selected" if lang == "en" else ""}>English</option>'
        '<option value="th"'
        f'{" selected" if lang == "th" else ""}>ไทย</option>'
        '<option value="zh"'
        f'{" selected" if lang == "zh" else ""}>中文</option>'
        "</select>"
    )
    theme_select = (
        f'<select class="hc-mc-select hc-theme-select" data-hc-theme-select="1" '
        f'aria-label="{theme_aria}" data-i18n-aria-label="theme.ariaLabel">'
        '<option value="system" selected'
        f' data-i18n="theme.system">{escape(translate("theme.system", lang))}</option>'
        f'<option value="light" data-i18n="theme.light">{escape(translate("theme.light", lang))}</option>'
        f'<option value="dark" data-i18n="theme.dark">{escape(translate("theme.dark", lang))}</option>'
        "</select>"
    )
    settings_aria = escape(translate("nav.settings", lang), quote=True)
    lang_label = escape(translate("nav.langLabel", lang))
    theme_label = escape(translate("theme.ariaLabel", lang))
    settings_button = (
        '<button type="button" class="hc-mc-tool hc-settings-toggle" '
        'data-hc-settings-toggle="1" aria-expanded="false" aria-controls="hc-settings-panel" '
        f'title="{settings_aria}" data-i18n-title="nav.settings" '
        f'aria-label="{settings_aria}" data-i18n-aria-label="nav.settings">⚙</button>'
    )
    settings_panel = (
        '<div class="hc-settings-panel" id="hc-settings-panel" '
        'data-hc-settings-panel="1" hidden>'
        f'<label class="hc-settings-field"><span data-i18n="nav.langLabel">{lang_label}</span>'
        f"{lang_select}</label>"
        f'<label class="hc-settings-field"><span data-i18n="theme.ariaLabel">{theme_label}</span>'
        f"{theme_select}</label>"
        "</div>"
    )

    embed_title = ""
    if include_terminal_controls:
        embed_icon = "$_" if active_tab == "shell" else "🤖"
        embed_key = "nav.shell" if active_tab == "shell" else "nav.agent"
        embed_label = escape(translate(embed_key, lang))
        embed_title = (
            f'<div class="hc-embed-title">'
            f'<span aria-hidden="true">{escape(embed_icon)}</span>'
            f'<span data-i18n="{embed_key}">{embed_label}</span>'
            f"</div>"
        )
        right_controls = (
            f'<span class="hc-mc-slot-actions" data-hc-slot="bar-actions">{extra_right_html}</span>'
            f"{settings_button}"
            f'<button type="button" class="hc-kb-toggle" aria-label="{kb_aria}" aria-pressed="true">⌨</button>'
            f'<button type="button" class="hc-kb-lang" '
            f'aria-label="{escape(translate("nav.langSwitchToTh", lang), quote=True)}">ไทย</button>'
            f"{settings_panel}"
        )
    else:
        right_controls = (
            f'<span class="hc-mc-slot-actions" data-hc-slot="bar-actions">{extra_right_html}</span>'
            f"{settings_button}"
            f"{settings_panel}"
        )

    return (
        f'<header class="{MISSION_CONTROL_MARKER}" data-hc-active="{escape(active_tab, quote=True)}" role="banner">'
        f"{embed_title}"
        f'<nav class="hc-mc-tabs" aria-label="{nav_aria}" data-i18n-aria-label="nav.ariaLabel">'
        f"{nav_links}"
        f"</nav>"
        f'<div class="hc-mc-right">{right_controls}</div>'
        f"</header>"
    )


def render_i18n_script() -> str:
    """Render the shared client-side i18n, language-select, and theme runtime."""
    strings_literal = ui_strings_json()
    return (
        "<script>\n"
        "(function () {\n"
        '  var UI_KEY = "' + UI_LANG_STORAGE_KEY + '";\n'
        '  var KB_KEY = "' + KEYBOARD_LANG_STORAGE_KEY + '";\n'
        '  var THEME_KEY = "' + THEME_STORAGE_KEY + '";\n'
        "  var STRINGS = " + strings_literal + ";\n"
        "  var listeners = [];\n"
        "  var themeListeners = [];\n"
        "  function normalize(value) {\n"
        '    return value === "th" || value === "zh" ? value : "en";\n'
        "  }\n"
        "  function readStored() {\n"
        "    var v = null;\n"
        "    try { v = localStorage.getItem(UI_KEY); } catch (e) {}\n"
        '    if (v === "th" || v === "zh" || v === "en") return v;\n'
        "    try { v = localStorage.getItem(KB_KEY); } catch (e) {}\n"
        '    if (v === "th") return "th";\n'
        '    return "en";\n'
        "  }\n"
        "  var current = readStored();\n"
        "  function t(key) {\n"
        '    var dict = STRINGS[current] || STRINGS.en;\n'
        "    if (dict && Object.prototype.hasOwnProperty.call(dict, key)) return dict[key];\n"
        "    if (STRINGS.en && Object.prototype.hasOwnProperty.call(STRINGS.en, key)) return STRINGS.en[key];\n"
        "    return key;\n"
        "  }\n"
        "  function syncActiveTab() {\n"
        '    var bar = document.querySelector(".hc-mc-bar");\n'
        "    if (!bar) return;\n"
        '    var active = bar.getAttribute("data-hc-active");\n'
        "    if (!active && window.location && window.location.pathname) {\n"
        "      var p = window.location.pathname;\n"
        '      if (p === "/") active = "home";\n'
        '      else if (/^\\/claude(\\/|$)/.test(p)) active = "claude";\n'
        '      else if (/^\\/studio(\\/|$)/.test(p)) active = "studio";\n'
        '      else if (/^\\/files(\\/|$)/.test(p)) active = "files";\n'
        '      else if (/^\\/shell(\\/|$)/.test(p)) active = "shell";\n'
        '      else if (/^\\/database(\\/|$)/.test(p)) active = "database";\n'
        "    }\n"
        "    if (!active) return;\n"
        '    var links = bar.querySelectorAll("[data-hc-nav]");\n'
        "    for (var i = 0; i < links.length; i++) {\n"
        '      var match = links[i].getAttribute("data-hc-nav") === active;\n'
        '      links[i].classList.toggle("active", match);\n'
        '      if (match) links[i].setAttribute("aria-current", "page");\n'
        '      else links[i].removeAttribute("aria-current");\n'
        "    }\n"
        "  }\n"
        "  function apply(rootNode) {\n"
        "    var scope = rootNode || document;\n"
        "    if (document.documentElement) {\n"
        "      document.documentElement.lang = current;\n"
        '      document.documentElement.setAttribute("data-hc-lang", current);\n'
        '      var titleKey = document.documentElement.getAttribute("data-i18n-page-title");\n'
        "      if (titleKey) document.title = t(titleKey);\n"
        "    }\n"
        '    var textNodes = scope.querySelectorAll("[data-i18n]");\n'
        "    for (var i = 0; i < textNodes.length; i++) {\n"
        '      textNodes[i].textContent = t(textNodes[i].getAttribute("data-i18n"));\n'
        "    }\n"
        '    var titleNodes = scope.querySelectorAll("[data-i18n-title]");\n'
        "    for (var j = 0; j < titleNodes.length; j++) {\n"
        '      titleNodes[j].title = t(titleNodes[j].getAttribute("data-i18n-title"));\n'
        "    }\n"
        '    var ariaNodes = scope.querySelectorAll("[data-i18n-aria-label]");\n'
        "    for (var k = 0; k < ariaNodes.length; k++) {\n"
        '      ariaNodes[k].setAttribute("aria-label", t(ariaNodes[k].getAttribute("data-i18n-aria-label")));\n'
        "    }\n"
        '    var placeholderNodes = scope.querySelectorAll("[data-i18n-placeholder]");\n'
        "    for (var p = 0; p < placeholderNodes.length; p++) {\n"
        '      placeholderNodes[p].setAttribute("placeholder", t(placeholderNodes[p].getAttribute("data-i18n-placeholder")));\n'
        "    }\n"
        '    var selects = scope.querySelectorAll("[data-hc-lang-select]");\n'
        "    for (var s = 0; s < selects.length; s++) {\n"
        "      selects[s].value = current;\n"
        "    }\n"
        "  }\n"
        "  function notify() {\n"
        "    for (var i = 0; i < listeners.length; i++) {\n"
        "      try { listeners[i](current); } catch (e) {}\n"
        "    }\n"
        '    if (typeof window.CustomEvent === "function") {\n'
        '      try { window.dispatchEvent(new CustomEvent("hg:langchange", { detail: { lang: current } })); } catch (e) {}\n'
        "    }\n"
        "  }\n"
        "  function setLang(nextLang, skipPersist) {\n"
        "    current = normalize(nextLang);\n"
        "    if (!skipPersist) {\n"
        "      try { localStorage.setItem(UI_KEY, current); } catch (e) {}\n"
        "    }\n"
        "    apply(document);\n"
        "    notify();\n"
        "    return current;\n"
        "  }\n"
        "  function toggleLang() {\n"
        '    return setLang(current === "th" ? "en" : "th", false);\n'
        "  }\n"
        "  function subscribe(fn) {\n"
        '    if (typeof fn === "function") listeners.push(fn);\n'
        "  }\n"
        # --- theme runtime ---
        "  function normalizeTheme(value) {\n"
        '    return value === "light" || value === "dark" ? value : "system";\n'
        "  }\n"
        "  function readTheme() {\n"
        "    var v = null;\n"
        "    try { v = localStorage.getItem(THEME_KEY); } catch (e) {}\n"
        '    if (v === "light" || v === "dark" || v === "system") return v;\n'
        '    return "system";\n'
        "  }\n"
        "  var themePref = readTheme();\n"
        "  function prefersLight() {\n"
        "    try {\n"
        '      var mq = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)");\n'
        "      return !!(mq && mq.matches);\n"
        "    } catch (e) { return false; }\n"
        "  }\n"
        "  function resolveTheme(pref) {\n"
        '    if (pref === "light") return "light";\n'
        '    if (pref === "dark") return "dark";\n'
        '    return prefersLight() ? "light" : "dark";\n'
        "  }\n"
        "  var LIGHT_TERM_THEME = {\n"
        '    background: "#f7f8fb", foreground: "#1f2430", cursor: "#1f2430",\n'
        '    cursorAccent: "#f7f8fb", selectionBackground: "rgba(59,91,253,.22)",\n'
        '    black: "#383a42", red: "#e45649", green: "#50a14f", yellow: "#986801",\n'
        '    blue: "#4078f2", magenta: "#a626a4", cyan: "#0184bc", white: "#696c77",\n'
        '    brightBlack: "#4f525e", brightRed: "#e06c75", brightGreen: "#98c379",\n'
        '    brightYellow: "#e5c07b", brightBlue: "#61afef", brightMagenta: "#c678dd",\n'
        '    brightCyan: "#56b6c2", brightWhite: "#3f4451"\n'
        "  };\n"
        "  var DARK_TERM_THEME = {\n"
        '    background: "#000000", foreground: "#ffffff", cursor: "#ffffff",\n'
        '    cursorAccent: "#000000", selectionBackground: "rgba(255,255,255,.3)",\n'
        '    black: "#2e3436", red: "#cc0000", green: "#4e9a06", yellow: "#c4a000",\n'
        '    blue: "#3465a4", magenta: "#75507b", cyan: "#06989a", white: "#d3d7cf",\n'
        '    brightBlack: "#555753", brightRed: "#ef2929", brightGreen: "#8ae234",\n'
        '    brightYellow: "#fce94f", brightBlue: "#729fcf", brightMagenta: "#ad7fa8",\n'
        '    brightCyan: "#34e2e2", brightWhite: "#eeeeec"\n'
        "  };\n"
        "  function applyTerminalTheme(theme) {\n"
        "    var term = window.term;\n"
        "    if (!term) return false;\n"
        "    try {\n"
        "      if (theme === 'dark' && term.__hgOriginalTheme) {\n"
        "        if (term.options && typeof term.options === 'object') term.options.theme = term.__hgOriginalTheme;\n"
        "        else if (typeof term.setOption === 'function') term.setOption('theme', term.__hgOriginalTheme);\n"
        "        else return false;\n"
        "      } else {\n"
        "        if (!Object.prototype.hasOwnProperty.call(term, '__hgOriginalTheme')) {\n"
        "          var original = term.options && term.options.theme;\n"
        "          term.__hgOriginalTheme = original ? original : null;\n"
        "        }\n"
        '        var next = theme === "light" ? LIGHT_TERM_THEME : DARK_TERM_THEME;\n'
        "        if (term.options && typeof term.options === 'object') term.options.theme = next;\n"
        "        else if (typeof term.setOption === 'function') term.setOption('theme', next);\n"
        "        else return false;\n"
        "      }\n"
        "      if (typeof term.refresh === 'function') term.refresh(0, (term.rows || 24) - 1);\n"
        "    } catch (e) { return false; }\n"
        "    return true;\n"
        "  }\n"
        "  function syncTheme(rootNode) {\n"
        "    var resolved = resolveTheme(themePref);\n"
        "    var root = document.documentElement;\n"
        "    if (root) {\n"
        '      root.setAttribute("data-hc-theme", resolved);\n'
        '      root.setAttribute("data-hc-theme-pref", themePref);\n'
        "    }\n"
        '    var selects = (rootNode || document).querySelectorAll("[data-hc-theme-select]");\n'
        "    for (var i = 0; i < selects.length; i++) {\n"
        "      selects[i].value = themePref;\n"
        "    }\n"
        "    applyTerminalTheme(resolved);\n"
        "    return resolved;\n"
        "  }\n"
        "  function notifyTheme() {\n"
        "    var resolved = resolveTheme(themePref);\n"
        "    for (var i = 0; i < themeListeners.length; i++) {\n"
        "      try { themeListeners[i](themePref, resolved); } catch (e) {}\n"
        "    }\n"
        '    if (typeof window.CustomEvent === "function") {\n'
        '      try { window.dispatchEvent(new CustomEvent("hg:themechange", { detail: { preference: themePref, theme: resolved } })); } catch (e) {}\n'
        "    }\n"
        "  }\n"
        "  function setTheme(next, skipPersist) {\n"
        "    themePref = normalizeTheme(next);\n"
        "    if (!skipPersist) {\n"
        "      try { localStorage.setItem(THEME_KEY, themePref); } catch (e) {}\n"
        "    }\n"
        "    syncTheme(document);\n"
        "    notifyTheme();\n"
        "    return themePref;\n"
        "  }\n"
        "  function subscribeTheme(fn) {\n"
        '    if (typeof fn === "function") themeListeners.push(fn);\n'
        "  }\n"
        "  window.HolyClauderI18n = {\n"
        "    getLang: function () { return current; },\n"
        "    setLang: setLang,\n"
        "    toggleLang: toggleLang,\n"
        "    t: t,\n"
        "    apply: apply,\n"
        "    subscribe: subscribe,\n"
        "    STRINGS: STRINGS\n"
        "  };\n"
        "  window.HolyClauderTheme = {\n"
        "    getPreference: function () { return themePref; },\n"
        "    getTheme: function () { return resolveTheme(themePref); },\n"
        "    setTheme: setTheme,\n"
        "    subscribe: subscribeTheme,\n"
        "    STORAGE_KEY: THEME_KEY\n"
        "  };\n"
        '  var langSelects = document.querySelectorAll("[data-hc-lang-select]");\n'
        "  for (var ls = 0; ls < langSelects.length; ls++) {\n"
        "    (function (select) {\n"
        "      select.value = current;\n"
        '      select.addEventListener("change", function () { setLang(select.value); });\n'
        "    })(langSelects[ls]);\n"
        "  }\n"
        '  var themeSelects = document.querySelectorAll("[data-hc-theme-select]");\n'
        "  for (var ts = 0; ts < themeSelects.length; ts++) {\n"
        "    (function (select) {\n"
        "      select.value = themePref;\n"
        '      select.addEventListener("change", function () { setTheme(select.value); });\n'
        "    })(themeSelects[ts]);\n"
        "  }\n"
        '  var settingsButton = document.querySelector("[data-hc-settings-toggle]");\n'
        '  var settingsPanel = document.querySelector("[data-hc-settings-panel]");\n'
        "  function setSettingsOpen(open) {\n"
        "    if (!settingsButton || !settingsPanel) return;\n"
        "    settingsPanel.hidden = !open;\n"
        '    settingsButton.setAttribute("aria-expanded", open ? "true" : "false");\n'
        "  }\n"
        "  function isInside(node, target) {\n"
        "    if (!node || !target) return false;\n"
        '    if (typeof node.contains === "function") return node.contains(target);\n'
        "    var cursor = target;\n"
        "    while (cursor) {\n"
        "      if (cursor === node) return true;\n"
        "      cursor = cursor.parentNode;\n"
        "    }\n"
        "    return false;\n"
        "  }\n"
        "  if (settingsButton && typeof settingsButton.addEventListener === 'function') {\n"
        '    settingsButton.addEventListener("click", function (ev) {\n'
        '      if (ev && typeof ev.preventDefault === "function") ev.preventDefault();\n'
        '      if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();\n'
        "      setSettingsOpen(!!settingsPanel.hidden);\n"
        "    });\n"
        "  }\n"
        "  if (typeof document.addEventListener === 'function') {\n"
        '    document.addEventListener("click", function (ev) {\n'
        "      if (!settingsPanel || settingsPanel.hidden) return;\n"
        "      if (isInside(settingsPanel, ev.target) || isInside(settingsButton, ev.target)) return;\n"
        "      setSettingsOpen(false);\n"
        "    });\n"
        '    document.addEventListener("keydown", function (ev) {\n'
        '      if (ev && ev.key === "Escape") setSettingsOpen(false);\n'
        "    });\n"
        "  }\n"
        '  window.addEventListener("storage", function (ev) {\n'
        "    if (!ev) return;\n"
        "    if (ev.key === UI_KEY) {\n"
        "      var updatedLang = normalize(ev.newValue);\n"
        "      if (updatedLang !== current) setLang(updatedLang, true);\n"
        "    } else if (ev.key === THEME_KEY) {\n"
        "      var updatedTheme = normalizeTheme(ev.newValue);\n"
        "      if (updatedTheme !== themePref) setTheme(updatedTheme, true);\n"
        "    }\n"
        "  });\n"
        "  try {\n"
        '    var mq = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)");\n'
        "    if (mq) {\n"
        "      var onScheme = function () { syncTheme(document); notifyTheme(); };\n"
        '      if (typeof mq.addEventListener === "function") mq.addEventListener("change", onScheme);\n'
        '      else if (typeof mq.addListener === "function") mq.addListener(onScheme);\n'
        "    }\n"
        "  } catch (e) {}\n"
        "  function ensureTerminalTheme() {\n"
        "    if (applyTerminalTheme(resolveTheme(themePref))) return;\n"
        "    if (window.term) return;\n"
        '    if (!document.getElementById || !document.getElementById("terminal-container")) return;\n'
        "    var tries = 0;\n"
        "    function tick() {\n"
        "      if (applyTerminalTheme(resolveTheme(themePref))) return;\n"
        "      tries += 1;\n"
        "      if (tries < 20) setTimeout(tick, 100);\n"
        "    }\n"
        "    setTimeout(tick, 100);\n"
        "  }\n"
        "  syncActiveTab();\n"
        "  apply(document);\n"
        "  syncTheme(document);\n"
        "  ensureTerminalTheme();\n"
        '  window.addEventListener("load", ensureTerminalTheme);\n'
        "})();\n"
        "</script>"
    )


def render_theme_bootstrap_script() -> str:
    """Inline pre-paint theme bootstrap so a reload never flashes the wrong theme."""
    return (
        "<script>\n"
        "(function () {\n"
        "  try {\n"
        "    var root = document.documentElement;\n"
        '    var pref = "system";\n'
        "    try {\n"
        '      var stored = localStorage.getItem("' + THEME_STORAGE_KEY + '");\n'
        '      if (stored === "light" || stored === "dark" || stored === "system") pref = stored;\n'
        "    } catch (e) {}\n"
        '    var resolved = pref === "system" ? "dark" : pref;\n'
        '    if (pref === "system") {\n'
        "      try {\n"
        '        var mq = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)");\n'
        '        if (mq && mq.matches) resolved = "light";\n'
        "      } catch (e) {}\n"
        "    }\n"
        '    if (root) {\n'
        '      root.setAttribute("data-hc-theme", resolved);\n'
        '      root.setAttribute("data-hc-theme-pref", pref);\n'
        "    }\n"
        "  } catch (e) {}\n"
        "})();\n"
        "</script>"
    )
