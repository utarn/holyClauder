"""Loopback-only app picker served as the remote Chromium start page.

Chromium, the terminal router, and every in-container dev server share the
container's network namespace. The picker therefore binds ``127.0.0.1`` on a
dedicated port that Compose never publishes, so only the in-container browser
can reach it. It lists the live app inventory with each app's native origin
(``localhost`` for in-container apps, service DNS/bridge IP for sibling
containers, and ``host.docker.internal`` for published host apps) plus an
address bar for arbitrary URLs.

The published authenticated browser surface (noVNC) remains the only host
entry point; this module is never mounted on it.
"""
from __future__ import annotations

from html import escape
import ipaddress
from typing import Any, Iterable, Mapping
from urllib.parse import parse_qs, urlsplit

try:
    from aiohttp import web
except ImportError:  # pragma: no cover - aiohttp is pinned in the runtime image
    web = None  # type: ignore[assignment]

from .i18n import DEFAULT_LANG, SUPPORTED_LANGS, translate

BROWSER_PICKER_MARKER = "hc-browser-picker"

# Only these Host values may reach the picker (defense in depth against DNS
# rebinding; the listener itself is loopback-only).
ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

_SOURCE_I18N_KEYS = {
    "container": "browser.pickerSourceContainer",
    "host": "browser.pickerSourceHost",
    "sibling": "browser.pickerSourceSibling",
}

# Address-bar normalization shared with the inline submit handler. It is a
# standalone function so tests can execute the exact logic the page runs.
# Accepts explicit http(s):// URLs, protocol-relative ``//host``, ``host:port``
# (including IPv4 and bracketed IPv6), bare hosts, and paths. A scheme-like
# prefix is only treated as ``host:port`` when a numeric port follows, so
# ``javascript:``/``data:``/``mailto:`` and other unsafe schemes return null.
PICKER_ADDRESS_NORMALIZER_JS = r"""
function normalizePickerAddress(value) {
  var raw = String(value == null ? "" : value).trim();
  if (!raw) return null;
  if (raw.indexOf("//") === 0) {
    raw = "http:" + raw;
  } else if (!/^https?:\/\//i.test(raw)) {
    if (/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(raw)) {
      if (!/^[a-zA-Z][a-zA-Z0-9+.-]*:\d+(?:[/?#].*)?$/.test(raw)) return null;
    }
    raw = "http://" + raw;
  }
  var parsed;
  try {
    parsed = new URL(raw);
  } catch (error) {
    return null;
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;
  if (!parsed.hostname) return null;
  return parsed.href;
}
"""

_PICKER_CSS = (
    ":root{--bg:#0f1117;--surface:#171a23;--surface-2:#1f2432;--border:#2a3042;"
    "--text:#e8ecf5;--muted:#94a0b8;--accent:#6c8cff;--accent-2:#4f6ef7;"
    "--ok:#22c55e;--radius:10px;"
    "--font:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'Noto Sans Thai',sans-serif;"
    "--mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}"
    "*{box-sizing:border-box}"
    "html,body{margin:0;padding:0;min-height:100%;background:var(--bg);color:var(--text);font-family:var(--font)}"
    ".hc-picker{max-width:980px;margin:0 auto;padding:28px 20px 48px;display:flex;flex-direction:column;gap:18px}"
    ".hc-picker-head{display:flex;align-items:flex-start;justify-content:space-between;gap:14px;flex-wrap:wrap}"
    ".hc-picker-title{margin:0 0 6px;font-size:22px;line-height:1.25}"
    ".hc-picker-sub{margin:0;color:var(--muted);font-size:13.5px;line-height:1.5}"
    ".hc-picker-langs{display:flex;gap:8px;font-size:12px}"
    ".hc-picker-langs a{color:var(--muted);text-decoration:none;border:1px solid var(--border);"
    "background:var(--surface-2);border-radius:999px;padding:3px 10px}"
    ".hc-picker-langs a[aria-current='true']{color:var(--text);border-color:var(--accent)}"
    ".hc-picker-form{display:flex;gap:8px;align-items:center;background:var(--surface);"
    "border:1px solid var(--border);border-radius:var(--radius);padding:10px}"
    ".hc-picker-form label{font-size:12px;color:var(--muted);white-space:nowrap}"
    ".hc-picker-address{flex:1 1 auto;min-width:0;background:var(--surface-2);color:var(--text);"
    "border:1px solid var(--border);border-radius:8px;padding:9px 11px;font:inherit;font-size:13px}"
    ".hc-picker-address:focus{outline:none;border-color:var(--accent)}"
    ".hc-picker-go{background:var(--accent-2);border:1px solid var(--accent);color:#fff;"
    "border-radius:8px;padding:9px 16px;font:inherit;font-size:13px;font-weight:600;cursor:pointer}"
    ".hc-picker-refresh{background:var(--surface-2);border:1px solid var(--border);color:var(--text);"
    "border-radius:8px;padding:8px 13px;font:inherit;font-size:12px;text-decoration:none;white-space:nowrap}"
    ".hc-picker-list{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:12px}"
    ".hc-picker-card{display:flex;flex-direction:column;gap:8px;background:var(--surface);"
    "border:1px solid var(--border);border-radius:var(--radius);padding:14px}"
    ".hc-picker-card-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}"
    ".hc-picker-name{font-size:14px;font-weight:600;word-break:break-word}"
    ".hc-picker-badges{display:inline-flex;gap:6px;flex-wrap:wrap;align-items:center}"
    ".hc-picker-badge{font-size:11px;padding:2px 8px;border-radius:999px;border:1px solid var(--border);"
    "background:var(--surface-2);color:var(--muted);white-space:nowrap}"
    ".hc-picker-badge.source-container{border-color:#1f6f43;background:#0f2f20;color:#6ee7a5}"
    ".hc-picker-badge.source-sibling{border-color:#3b4f9e;background:#171f3d;color:#a9b8ff}"
    ".hc-picker-badge.source-host{border-color:#7a5a18;background:#2d2410;color:#f5c568}"
    ".hc-picker-badge.port{font-family:var(--mono)}"
    ".hc-picker-url{font-family:var(--mono);font-size:11.5px;color:var(--muted);"
    "word-break:break-all}"
    ".hc-picker-open{align-self:flex-start;background:var(--accent-2);border:1px solid var(--accent);"
    "color:#fff;border-radius:8px;padding:6px 13px;font:inherit;font-size:12px;font-weight:600;"
    "text-decoration:none}"
    ".hc-picker-empty{background:var(--surface);border:1px dashed var(--border);border-radius:var(--radius);"
    "padding:22px;display:flex;flex-direction:column;gap:6px}"
    ".hc-picker-empty-title{font-size:14px;font-weight:600}"
    ".hc-picker-empty-body{font-size:12.5px;color:var(--muted);line-height:1.5}"
    ".hc-picker-error{margin:0;padding:8px 11px;border:1px solid #7f1d1d;background:#2a1414;"
    "color:#fca5a5;border-radius:8px;font-size:12.5px;line-height:1.4}"
    ".hc-picker-error[hidden]{display:none}"
)


def _field(app: Any, name: str, default: Any = None) -> Any:
    if isinstance(app, Mapping):
        return app.get(name, default)
    return getattr(app, name, default)


def _normalize_browser_source(app: Any) -> str:
    source = str(_field(app, "browser_source") or "").strip().lower()
    if source in _SOURCE_I18N_KEYS:
        return source
    if str(_field(app, "source") or "").strip().lower() == "container":
        return "container"
    return "host"


def _normalize_browser_url(app: Any) -> str:
    url = str(_field(app, "browser_url") or "").strip()
    if url:
        return url
    port = _field(app, "port")
    if _normalize_browser_source(app) == "container":
        return f"http://localhost:{port}/"
    direct = str(_field(app, "direct_url") or "").strip().rstrip("/")
    return f"{direct}/" if direct else f"http://localhost:{port}/"


def _is_http_url(raw: str) -> bool:
    try:
        parts = urlsplit(raw)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.netloc)


def _safe_href(raw: str) -> str:
    if not _is_http_url(raw):
        return "#"
    return escape(raw, quote=True)


def _normalize_apps(apps: Iterable[Any]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for app in apps:
        port = _field(app, "port")
        if not isinstance(port, int) or isinstance(port, bool):
            continue
        browser_url = _normalize_browser_url(app)
        source = _normalize_browser_source(app)
        label = str(_field(app, "label") or f"Port {port}")
        normalized.append(
            {
                "port": port,
                "label": label,
                "browser_url": browser_url,
                "browser_source": source,
            }
        )
    return normalized


def _linked_url_port(url: str, fallback: int) -> int:
    """Return the port encoded in *url*, or *fallback* when it has none."""
    try:
        parsed = urlsplit(url)
        if parsed.port is not None:
            return parsed.port
    except ValueError:
        pass
    return fallback


def _render_app_card(app: Mapping[str, Any], t: Any) -> str:
    source = app["browser_source"]
    source_key = _SOURCE_I18N_KEYS[source]
    port = app["port"]
    label = escape(str(app["label"]))
    url = str(app["browser_url"])
    # The card's `port` is the discovered/public port while the link points at
    # the native origin (often a sibling's private port). Show both when they
    # differ so the badge never contradicts the link.
    linked_port = _linked_url_port(url, port)
    port_badge = f":{port}" if linked_port == port else f":{port} → :{linked_port}"
    return (
        f'<article class="hc-picker-card" data-hc-browser-app="{port}" '
        f'data-hc-browser-source="{escape(source, quote=True)}">\n'
        '  <div class="hc-picker-card-head">\n'
        f'    <span class="hc-picker-name">{label}</span>\n'
        '    <span class="hc-picker-badges">\n'
        f'      <span class="hc-picker-badge port">{port_badge}</span>\n'
        f'      <span class="hc-picker-badge source-{escape(source, quote=True)}" '
        f'data-hc-browser-badge="source" data-i18n="{source_key}">{escape(t(source_key))}</span>\n'
        "    </span>\n"
        "  </div>\n"
        f'  <div class="hc-picker-url">{escape(url)}</div>\n'
        f'  <a class="hc-picker-open" href="{_safe_href(url)}" target="_self" '
        f'data-hc-browser-open="{port}">{escape(t("browser.pickerOpen"))} ↗</a>\n'
        "</article>"
    )


def render_browser_picker_html(
    apps: Iterable[Any],
    *,
    lang: str = DEFAULT_LANG,
    browser_enabled: bool = True,
) -> str:
    """Render the Chromium start-page app picker (no preview prefixing)."""
    effective_lang = lang if lang in SUPPORTED_LANGS else DEFAULT_LANG
    t = lambda key: translate(key, effective_lang)
    items = _normalize_apps(apps)

    lang_links = []
    for code in SUPPORTED_LANGS:
        current = ' aria-current="true"' if code == effective_lang else ""
        lang_links.append(
            f'<a href="/?lang={escape(code, quote=True)}"{current}>{code.upper()}</a>'
        )

    if not browser_enabled:
        body = (
            f'<div class="hc-picker-empty" data-hc-browser-state="disabled">\n'
            f'  <div class="hc-picker-empty-title" data-i18n="browser.disabled">'
            f'{escape(t("browser.disabled"))}</div>\n'
            f'  <div class="hc-picker-empty-body" data-i18n="browser.disabledTitle">'
            f'{escape(t("browser.disabledTitle"))}</div>\n'
            "</div>"
        )
    elif items:
        body = (
            '<div class="hc-picker-list" id="hc-browser-picker-list">\n'
            + "\n".join(_render_app_card(app, t) for app in items)
            + "\n</div>"
        )
    else:
        body = (
            '<div class="hc-picker-empty" id="hc-browser-picker-empty">\n'
            f'  <div class="hc-picker-empty-title" data-i18n="browser.pickerEmpty">'
            f'{escape(t("browser.pickerEmpty"))}</div>\n'
            f'  <div class="hc-picker-empty-body" data-i18n="browser.pickerEmptyHint">'
            f'{escape(t("browser.pickerEmptyHint"))}</div>\n'
            "</div>"
        )

    return (
        "<!doctype html>\n"
        f'<html lang="{escape(effective_lang, quote=True)}">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
        '<meta name="referrer" content="no-referrer">\n'
        f"<title>{escape(t('browser.pickerTitle'))}</title>\n"
        f"<style>{_PICKER_CSS}</style>\n"
        "</head>\n"
        f'<body class="{BROWSER_PICKER_MARKER}">\n'
        '<main class="hc-picker">\n'
        '  <header class="hc-picker-head">\n'
        "    <div>\n"
        f'      <h1 class="hc-picker-title" data-i18n="browser.pickerTitle">'
        f'{escape(t("browser.pickerTitle"))}</h1>\n'
        f'      <p class="hc-picker-sub" data-i18n="browser.pickerSubtitle">'
        f'{escape(t("browser.pickerSubtitle"))}</p>\n'
        "    </div>\n"
        f'    <nav class="hc-picker-langs" aria-label="{escape(t("browser.pickerLangLabel"), quote=True)}" '
        f'data-i18n-aria-label="browser.pickerLangLabel">{" ".join(lang_links)}</nav>\n'
        "  </header>\n"
        '  <form class="hc-picker-form" id="hc-browser-picker-form" '
        f'data-hc-browser-address-form="1" role="search">\n'
        f'    <label for="hc-browser-picker-address" data-i18n="browser.pickerAddressLabel">'
        f'{escape(t("browser.pickerAddressLabel"))}</label>\n'
        '    <input class="hc-picker-address" id="hc-browser-picker-address" '
        'type="text" inputmode="url" autocomplete="off" spellcheck="false" '
        f'placeholder="{escape(t("browser.pickerAddressPlaceholder"), quote=True)}" '
        f'data-i18n-placeholder="browser.pickerAddressPlaceholder">\n'
        f'    <button type="submit" class="hc-picker-go" data-i18n="browser.pickerGo">'
        f'{escape(t("browser.pickerGo"))}</button>\n'
        f'    <a class="hc-picker-refresh" href="/?lang={escape(effective_lang, quote=True)}" '
        f'data-i18n="browser.pickerRefresh">{escape(t("browser.pickerRefresh"))}</a>\n'
        "  </form>\n"
        '  <p class="hc-picker-error" id="hc-browser-picker-error" role="alert" '
        'aria-live="polite" data-i18n="browser.pickerAddressInvalid" hidden>'
        f'{escape(t("browser.pickerAddressInvalid"))}</p>\n'
        f"{body}\n"
        "</main>\n"
        "<script>\n"
        "(function () {\n"
        f"{PICKER_ADDRESS_NORMALIZER_JS}\n"
        '  var form = document.getElementById("hc-browser-picker-form");\n'
        '  var input = document.getElementById("hc-browser-picker-address");\n'
        "  if (!form || !input) return;\n"
        '  form.addEventListener("submit", function (ev) {\n'
        '    if (ev && typeof ev.preventDefault === "function") ev.preventDefault();\n'
        "    var target = normalizePickerAddress(input.value);\n"
        '    var error = document.getElementById("hc-browser-picker-error");\n'
        "    if (!target) {\n"
        '      input.setAttribute("aria-invalid", "true");\n'
        '      input.setAttribute("aria-describedby", "hc-browser-picker-error");\n'
        "      if (error) error.hidden = false;\n"
        "      return;\n"
        "    }\n"
        '    input.removeAttribute("aria-invalid");\n'
        '    input.removeAttribute("aria-describedby");\n'
        "    if (error) error.hidden = true;\n"
        "    window.location.href = target;\n"
        "  });\n"
        "})();\n"
        "</script>\n"
        "</body>\n"
        "</html>\n"
    )


def _request_remote_is_loopback(request: Any) -> bool:
    remote = getattr(request, "remote", None)
    if not remote:
        return False
    try:
        return ipaddress.ip_address(str(remote)).is_loopback
    except ValueError:
        return str(remote) in ("localhost", "::1")


def _host_header_allowed(host_header: str) -> bool:
    if not host_header:
        return False
    try:
        hostname = urlsplit("//" + host_header).hostname
    except ValueError:
        return False
    return bool(hostname) and hostname in ALLOWED_HOSTS


def request_is_private(request: Any) -> bool:
    """Return True only for a loopback peer with a loopback Host header."""
    return _request_remote_is_loopback(request) and _host_header_allowed(
        str(getattr(request, "host", "") or "")
    )


def _requested_lang(request: Any) -> str:
    raw = ""
    try:
        raw = str(request.query.get("lang") or "")
    except AttributeError:
        pass
    if not raw:
        try:
            raw = str(parse_qs(urlsplit(request.raw_path).query).get("lang", [""])[0])
        except (AttributeError, ValueError):
            raw = ""
    return raw if raw in SUPPORTED_LANGS else DEFAULT_LANG


def _picker_headers() -> dict[str, str]:
    return {
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": (
            "default-src 'none'; style-src 'unsafe-inline'; "
            "script-src 'unsafe-inline'; form-action http: https:"
        ),
        "X-Content-Type-Options": "nosniff",
    }


def _forbidden() -> Any:
    return web.Response(status=403, text="Forbidden\n")


async def _handle_picker_index(request: Any) -> Any:
    if not request_is_private(request):
        return _forbidden()
    apps_service = request.app.get("apps_service")
    if apps_service is None:
        return web.Response(status=503, text="Apps service unavailable\n")
    payload = await apps_service.get_apps()
    apps = payload.get("apps") if isinstance(payload, Mapping) else []
    html = render_browser_picker_html(
        apps if isinstance(apps, list) else [],
        lang=_requested_lang(request),
        browser_enabled=bool(request.app.get("browser_enabled", True)),
    )
    return web.Response(
        status=200,
        text=html,
        content_type="text/html",
        charset="utf-8",
        headers=_picker_headers(),
    )


async def _handle_picker_apps(request: Any) -> Any:
    if not request_is_private(request):
        return _forbidden()
    apps_service = request.app.get("apps_service")
    if apps_service is None:
        return web.Response(status=503, text="Apps service unavailable\n")
    payload = await apps_service.get_apps()
    return web.json_response(payload, headers=_picker_headers())


async def _handle_picker_health(request: Any) -> Any:
    if not request_is_private(request):
        return _forbidden()
    return web.json_response(
        {"ok": True, "service": "browser-picker"},
        headers=_picker_headers(),
    )


def create_browser_picker_app(
    apps_service: Any,
    *,
    browser_enabled: bool = True,
) -> Any:
    """Create the loopback-only picker aiohttp application."""
    app = web.Application(client_max_size=1024 * 1024)
    app["apps_service"] = apps_service
    app["browser_enabled"] = bool(browser_enabled)
    app.router.add_get("/", _handle_picker_index)
    app.router.add_get("/api/apps", _handle_picker_apps)
    app.router.add_get("/healthz", _handle_picker_health)
    return app
