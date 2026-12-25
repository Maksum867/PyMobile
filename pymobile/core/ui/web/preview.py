"""The browser preview: its page, the WebPreview class and serve()."""

from __future__ import annotations

import base64
import json
import mimetypes
import secrets
import threading
from collections.abc import Sequence
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlsplit

from ....log import get_logger
from ..extras_preview import EXTRA_SCRIPT
from .css import _css_colour
from .render import render_html
from .server import (
    MAX_EVENT_BYTES,
    _drain_body,
    _host_header_allowed,
    _is_loopback,
    browser_url,
)

if TYPE_CHECKING:
    from ...app import App

_log = get_logger("ui.web")


_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  /* The chrome colours are custom properties, not literals baked into the
     rules: the polling loop rewrites them when App.set_theme() switches the
     palette, so the phone shell follows dark mode without a page reload. */
  :root {{ color-scheme: {color_scheme};
    --page-bg: {page_bg}; --phone-bg: {phone_bg}; --text: {text}; --bar-bg: {bar_bg};
    --line: {line}; --primary: {primary}; --on-primary: {on_primary}; --muted: {muted};
    --snack-bg: {snack_bg}; --snack-fg: {snack_fg}; --snack-action: {snack_action}; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: var(--page-bg); color: var(--text);
          font: 15px/1.45 system-ui, sans-serif; }}
  .phone {{ max-width: 420px; margin: 24px auto; background: var(--phone-bg); min-height: 80vh;
           border-radius: 22px; box-shadow: 0 6px 32px rgba(0,0,0,.18); overflow: hidden;
           display: flex; flex-direction: column; color: var(--text); }}
  .bar {{ background: var(--bar-bg); border-bottom: 1px solid var(--line); padding: 10px 16px;
          display: flex; align-items: center; gap: 12px; font-weight: 600; }}
  .bar button {{ font: inherit; font-weight: 500; border: 0; background: none;
                 color: var(--primary); cursor: pointer; padding: 0; }}
  .screen {{ padding: 16px; flex: 1; }}
  .status {{ background: var(--bar-bg); border-top: 1px solid var(--line); padding: 6px 16px;
             min-height: 28px; color: var(--muted); font-size: 13px; }}
  .row {{ display: flex; }}
  .col {{ display: flex; flex-direction: column; }}
  .stack {{ display: grid; }}
  .stack > * {{ grid-area: 1 / 1; min-width: 0; }}
  .grid {{ display: grid; }}
  button.w {{ font: inherit; padding: 9px 14px; border-radius: 8px; cursor: pointer;
              border: 1px solid var(--line); background: var(--bar-bg); color: var(--text);
              width: 100%; }}
  button.w:disabled {{ opacity: .45; cursor: not-allowed; }}
  input.w, textarea.w, select.w {{ font: inherit; padding: 8px 10px; border: 1px solid var(--line);
             border-radius: 8px; width: 100%; background: var(--phone-bg); color: var(--text); }}
  progress.w {{ width: 100%; height: 10px; }}
  hr.w {{ border: 0; border-top: 1px solid var(--line); margin: 8px 0; width: 100%; }}
  .muted {{ color: var(--muted); }}
  table.w {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  table.w th, table.w td {{ border: 1px solid var(--line); padding: 6px 8px; text-align: left; }}
  a.w {{ color: var(--primary); }}
  .avatar {{ display: inline-flex; align-items: center; justify-content: center;
             border-radius: 50%; font-weight: 600; }}
  .seg {{ display: flex; gap: 0; overflow-x: auto; }}
  .seg button {{ flex: 1 0 auto; border-radius: 0; width: auto; white-space: nowrap; }}
  .seg.wrap {{ flex-wrap: wrap; overflow-x: visible; }}
  .seg.wrap button {{ white-space: normal; }}
  .phone {{ position: relative; }}
  #modals {{ position: absolute; inset: 0; z-index: 30; pointer-events: none; }}
  .modal-overlay {{ position: absolute; inset: 0; background: rgba(0,0,0,.45);
    display: flex; align-items: center; justify-content: center; padding: 16px;
    pointer-events: auto; }}
  .modal-overlay.sheet {{ align-items: flex-end; padding: 0; }}
  .modal-surface {{ width: 100%; max-height: 100%; overflow: auto; padding: 16px;
    background: var(--bar-bg); color: var(--text); border: 1px solid var(--line);
    box-shadow: 0 6px 18px rgba(0,0,0,.18); }}
  .swipe {{ width: auto; flex: 0 0 auto; padding: 9px 10px; color: #fff; border: 0; }}
  .refresh {{ text-align: center; }}
  #snack {{ position: absolute; left: 12px; right: 12px; bottom: 40px; display: none;
            align-items: center; gap: 8px; padding: 6px 8px 6px 16px; min-height: 48px;
            border-radius: 4px; background: var(--snack-bg); color: var(--snack-fg);
            box-shadow: 0 3px 10px rgba(0,0,0,.3); }}
  #snack span {{ flex: 1; }}
  #snack button {{ font: inherit; font-weight: 700; border: 0; background: none;
                   color: var(--snack-action); cursor: pointer; padding: 8px; }}
  #inspect-toggle {{ margin-left: auto; font-size: 12px; opacity: .85; }}
  #inspector-panel {{ display: none; border-top: 1px solid var(--line); background: var(--bar-bg);
                      padding: 10px 14px; font-size: 12px; max-height: 220px; overflow: auto; }}
  #inspector-panel pre {{ margin: 6px 0 0; white-space: pre-wrap; word-break: break-word; }}
  .pm-inspect-highlight {{ outline: 2px solid var(--primary) !important; outline-offset: 2px; }}
</style>
</head>
<body>
<div class="phone">
  <div class="bar"><span id="title">{title}</span>
    <button id="back" style="display:none" onclick="send('system','back','')">← back</button>
    <button id="inspect-toggle" title="Toggle Widget Inspector"
            onclick="toggleInspector()">Inspect</button>
  </div>
  <div class="screen" id="screen">{body}</div>
  <aside id="inspector-panel" aria-label="Widget Inspector">
    <strong>Widget Inspector</strong> — click any widget to inspect its props and bounds
    <pre id="inspector-details"></pre>
  </aside>
  <div class="status" id="status"></div>
  <div id="modals"></div>
  <div id="snack"><span id="snack-text"></span>
    <button id="snack-action" onclick="send('__snackbar__','press',this.dataset.token)"></button>
    <button title="dismiss" onclick="send('__snackbar__','dismiss',this.dataset.token)"
            id="snack-close">✕</button>
  </div>
</div>
<script>
{extra_script}
let version = {version};
const token = {token_literal};
const scrolled = {{}};
function url(path, params) {{
  const query = new URLSearchParams(params || {{}});
  if (token) query.set('t', token);
  const text = query.toString();
  return text ? path + '?' + text : path;
}}
async function send(id, kind, value) {{
  const r = await fetch(url('/event'), {{
    method: 'POST',
    headers: {{'Content-Type': 'application/json', 'X-PMB-Token': token}},
    body: JSON.stringify({{id, kind, value}})
  }});
  if (r.status !== 200) {{ document.getElementById('status').textContent =
      'refused (' + r.status + ')'; return; }}
  apply(await r.json());
}}
function applyChrome(chrome) {{
  if (!chrome) return;
  const root = document.documentElement;
  for (const name in chrome) {{
    root.style.setProperty('--' + name.replace(/_/g, '-'), chrome[name]);
  }}
  if (chrome.color_scheme) root.style.colorScheme = chrome.color_scheme;
}}
let modalReturn = null;
function syncModals(previousFocus) {{
  const host = document.getElementById('modals');
  const hadModal = host.children.length > 0;
  host.replaceChildren();
  document.querySelectorAll('#screen .modal-overlay').forEach(layer => host.append(layer));
  const layers = Array.from(host.children);
  const top = layers[layers.length - 1];
  if (top && !hadModal) modalReturn = previousFocus || document.activeElement.dataset.wid;
  document.querySelectorAll('.phone > .bar, #screen, #status, #snack')
    .forEach(el => el.inert = !!top);
  layers.forEach(layer => layer.inert = layer !== top);
  if (top && !top.contains(document.activeElement)) {{
    (top.querySelector('button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),a[href]')
      || top.querySelector('[role="dialog"]')).focus();
  }} else if (!top && modalReturn) {{
    const trigger = Array.from(document.querySelectorAll('[data-wid]'))
      .find(el => el.dataset.wid === modalReturn);
    if (trigger) trigger.focus();
    modalReturn = null;
  }}
}}
document.addEventListener('keydown', function(event) {{
  const top = document.getElementById('modals').lastElementChild;
  if (!top) return;
  if (event.key === 'Escape') {{
    event.preventDefault(); send(top.dataset.dialogId, 'dismiss', ''); return;
  }}
  if (event.key !== 'Tab') return;
  const focusable = Array.from(top.querySelectorAll(
    'button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),a[href],[tabindex="0"]'
  )).filter(el => el.getClientRects().length);
  const current = focusable.indexOf(document.activeElement);
  if (!focusable.length) {{ event.preventDefault(); return; }}
  if (event.shiftKey && current <= 0) {{
    event.preventDefault(); focusable[focusable.length - 1].focus();
  }}
  else if (!event.shiftKey && (current < 0 || current === focusable.length - 1)) {{
    event.preventDefault(); focusable[0].focus();
  }}
}});
function apply(state) {{
  applyChrome(state.chrome);  // the shell follows App.set_theme() every poll
  if (state.version === version) return;
  version = state.version;
  const active = document.activeElement;
  const keep = active && active.dataset ? active.dataset.wid : null;
  const start = active && active.selectionStart;
  document.getElementById('screen').innerHTML = state.body;
  document.getElementById('title').textContent = state.title;
  document.getElementById('back').style.display = state.depth > 1 ? '' : 'none';
  document.getElementById('status').textContent = state.status || '';
  const snack = document.getElementById('snack');
  if (state.snackbar) {{
    snack.style.display = 'flex';
    document.getElementById('snack-text').textContent = state.snackbar.message;
    const action = document.getElementById('snack-action');
    action.textContent = state.snackbar.action || '';
    action.style.display = state.snackbar.action ? '' : 'none';
    action.dataset.token = state.snackbar.token;
    document.getElementById('snack-close').dataset.token = state.snackbar.token;
  }} else {{ snack.style.display = 'none'; }}
  syncModals(keep);
  document.querySelectorAll('[data-scroll-serial]').forEach(function (list) {{
    const serial = list.dataset.scrollSerial;
    if (serial === '0' || scrolled[list.dataset.wid] === serial) return;
    scrolled[list.dataset.wid] = serial;
    const row = list.querySelector('[data-row="' + list.dataset.scrollTo + '"]');
    if (row) row.scrollIntoView({{behavior: 'smooth', block: 'nearest'}});
  }});
  if (keep) {{  // typing must survive a redraw
    let again = null;
    try {{
      again = document.querySelector('[data-wid="' + keep + '"]');
      if (again === null && typeof CSS !== 'undefined' && CSS.escape) {{
        again = document.querySelector('[data-wid="' + CSS.escape(keep) + '"]');
      }}
    }} catch (e) {{ again = null; }}
    if (again) {{ again.focus(); if (start != null && again.setSelectionRange)
      again.setSelectionRange(start, start); }}
  }}
}}
let inspectMode = false;
function toggleInspector() {{
  inspectMode = !inspectMode;
  const panel = document.getElementById('inspector-panel');
  const btn = document.getElementById('inspect-toggle');
  panel.style.display = inspectMode ? 'block' : 'none';
  btn.style.fontWeight = inspectMode ? '700' : '500';
  document.querySelectorAll('.pm-inspect-highlight')
    .forEach(el => el.classList.remove('pm-inspect-highlight'));
}}
document.getElementById('screen').addEventListener('click', async function(ev) {{
  if (!inspectMode) return;
  const target = ev.target && ev.target.closest ? ev.target.closest('[data-wid]') : null;
  if (!target) return;
  ev.preventDefault();
  ev.stopPropagation();
  document.querySelectorAll('.pm-inspect-highlight')
    .forEach(el => el.classList.remove('pm-inspect-highlight'));
  target.classList.add('pm-inspect-highlight');
  const wid = target.dataset.wid;
  const res = await fetch(url('/inspect', {{wid}}));
  const data = await res.json();
  document.getElementById('inspector-details').textContent =
    JSON.stringify(data.selected || data.tree, null, 2);
}}, true);
async function poll() {{
  try {{ apply(await (await fetch(url('/state', {{v: version}}))).json()); }}
  catch (e) {{ document.getElementById('status').textContent = 'disconnected'; }}
  setTimeout(poll, 400);
}}
syncModals();
poll();
</script>
</body>
</html>
"""


class WebPreview:
    """Serves an application to a browser and feeds interactions back.

    The preview runs an HTTP server that can read the app's state and trigger
    its widgets, so **where it listens** is a security decision:

    * the default is loopback (``127.0.0.1``) — reachable only from this
      machine, which is what a preview is for;
    * binding to another interface (``--host 0.0.0.0``) is an explicit opt-in
      and switches on the session token: every request must carry it, the page
      hands it to its own JavaScript, and requests from another origin are
      refused. Without that, anyone able to reach the port could read the
      screen and press its buttons.
    * a ``--host`` that is not the default prints a warning saying so.

    Unknown routes are refused (the handler used to accept a POST to *any*
    path), the body of an event is size-limited, and only ``application/json``
    is accepted for events.
    """

    def __init__(
        self,
        app: App,
        *,
        host: str = "127.0.0.1",
        port: int = 8765,
        token: str | None = None,
        require_token: bool = True,
        allow_origins: Sequence[str] = (),
        allow_hosts: Sequence[str] = (),
        frame_options: str = "DENY",
        assets: str | Path | None = None,
    ) -> None:
        self.app = app
        self.assets = (Path(assets) if assets is not None else Path.cwd() / "assets").resolve()
        self.host = host
        self.port = port
        self.exposed = not _is_loopback(host)
        #: Whether every request must carry the session token. On by default;
        #: ``False`` is the explicit opt-out for a preview already fenced off by
        #: something else (a container network, an authenticating proxy).
        self.require_token = bool(require_token)
        #: Browser origins allowed to drive the preview. Empty keeps the strict
        #: same-host check; ``("*",)`` trusts every origin — only sane when the
        #: preview sits behind an authenticating gateway.
        self.allow_origins = tuple(
            origin.strip() for origin in allow_origins if str(origin).strip()
        )
        #: Extra ``Host`` names a token-less preview answers to. Only a proxy
        #: needs them: on loopback the request must name this machine, which is
        #: what stops a DNS-rebinding page from reading the screen.
        self.allow_hosts = tuple(host.strip() for host in allow_hosts if str(host).strip())
        #: Value of the ``X-Frame-Options`` header. ``""`` omits it, which is
        #: what a preview embedded in a portal's iframe needs.
        self.frame_options = str(frame_options or "")
        #: Session token. Generated whenever the preview leaves loopback; a
        #: loopback preview does not need one and stays click-to-open.
        if not self.require_token:
            self.token = ""
            if self.exposed:
                _log.warning(
                    "the exposed preview was started without a session token: anyone "
                    "who can reach %s:%s can read the screen and press its widgets",
                    host,
                    port,
                )
        else:
            self.token = token or (secrets.token_urlsafe(18) if self.exposed else "")
            if self.token and token is None:
                _log.info("preview token generated for the exposed preview")
        self._tree: dict[str, Any] = {}
        self._status = ""
        self._version = 0
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None

    # -- state -------------------------------------------------------------
    def update(self, tree: dict[str, Any]) -> None:
        """Publish a newly rendered tree to connected browsers."""
        with self._lock:
            self._tree = tree
            self._version += 1

    def toast(self, message: str) -> None:
        """Show a message in the status strip."""
        with self._lock:
            self._status = message
            self._version += 1

    def state(self) -> dict[str, Any]:
        """The payload the page polls for.

        ``chrome`` travels with every poll, not only with the initial page: a
        theme switched at runtime (``App.set_theme("dark")``) darkens the
        widgets the moment the next tree is rendered, and without the colours
        here the phone frame around them would stay light until a reload.
        """
        with self._lock:
            tree = self._tree
            status = self._status
            version = self._version
        return {
            "version": version,
            "title": str(tree.get("screen") or self.app.name),
            "body": render_html(self._asset_tree(tree)) if tree else "",
            "depth": self.app.navigator.depth,
            "status": status,
            "snackbar": tree.get("snackbar") if tree else None,
            "chrome": self._theme_vars(),
        }

    def inspect(self, wid: str | None = None) -> dict[str, Any]:
        """Return the widget inspector tree and optional selected node."""
        from ...devtools import find_inspected_node, inspect_widget_tree

        with self._lock:
            tree = self._tree
        inspector_tree = inspect_widget_tree(tree if tree else self.app)
        selected = find_inspected_node(inspector_tree, wid) if wid else None
        return {
            "version": self._version,
            "tree": inspector_tree,
            "selected": selected,
        }

    def _asset_tree(self, node: dict[str, Any]) -> dict[str, Any]:
        """Copy the tree and embed only bounded image files under the assets root.

        No arbitrary project files, remote fetches or file:// access. Resolving
        before the containment check rejects traversal and escaping symlinks.
        """
        result = dict(node)
        props = node.get("props", {})
        if node.get("type") in ("Image", "Avatar") and props.get("source"):
            source = str(props["source"])
            try:
                parts = urlsplit(source)
            except ValueError:
                parts = None
            if parts is not None and not parts.scheme and not parts.netloc:
                relative = unquote(parts.path).replace("\\", "/")
                if relative.startswith("assets/"):
                    relative = relative[len("assets/") :]
                try:
                    path = (self.assets / relative).resolve()
                    mime = mimetypes.guess_type(path.name)[0]
                    allowed = {
                        "image/png",
                        "image/jpeg",
                        "image/gif",
                        "image/webp",
                        "image/bmp",
                        "image/x-icon",
                        "image/svg+xml",
                    }
                    if path.is_relative_to(self.assets) and path.is_file() and mime in allowed:
                        with path.open("rb") as file:
                            data = file.read(8 * 1024 * 1024 + 1)
                        if len(data) <= 8 * 1024 * 1024:
                            source = f"data:{mime};base64," + base64.b64encode(data).decode("ascii")
                except (OSError, ValueError):
                    pass  # retain the normal image-unavailable fallback
                result["props"] = {**props, "source": source}
        if "children" in node:
            result["children"] = [self._asset_tree(child) for child in node["children"]]
        return result

    def _theme_vars(self) -> dict[str, str]:
        """Chrome colours that follow ``App(theme=...)``."""
        theme = getattr(self.app, "theme", None)
        dark = bool(getattr(theme, "is_dark", False))
        colour = getattr(theme, "color", None)

        def pick(name: str, light: str, dark_value: str) -> str:
            if colour is not None:
                try:
                    return str(colour(name))
                except Exception:
                    # A custom theme object that does not know this name: fall
                    # back to the built-in palette rather than fail the page.
                    _log.debug("theme has no colour %r", name, exc_info=True)
            return dark_value if dark else light

        from ..theme import _readable_on

        primary = pick("PRIMARY", "#3F51B5", "#9fa8da")
        on_primary = _readable_on(primary, pick("SURFACE", "#FFFFFF", "#1E1E1E"))
        return {
            "on_primary": _css_colour(pick("ON_PRIMARY", on_primary, on_primary)),
            "color_scheme": "dark" if dark else "light",
            "page_bg": "#121212" if dark else "#eceff1",
            "phone_bg": pick("BACKGROUND", "#fff", "#121212"),
            "bar_bg": pick("SURFACE", "#f7f8fa", "#1e1e1e"),
            "text": pick("TEXT", "#212121", "#EEEEEE"),
            "muted": pick("TEXT_MUTED", "#607d8b", "#9e9e9e"),
            "primary": _css_colour(primary),
            "line": "#333" if dark else "#e3e7ea",
            "snack_bg": "#e6e6e6" if dark else "#323232",
            "snack_fg": "#212121" if dark else "#ffffff",
            "snack_action": pick("PRIMARY", "#8c9eff", "#3F51B5") if dark else "#8c9eff",
        }

    def page(self) -> str:
        """The full HTML document."""
        state = self.state()
        return _PAGE.format(
            title=escape(state["title"]),
            body=state["body"],
            version=state["version"],
            # json.dumps, not repr: the value is going inside JavaScript.
            token_literal=json.dumps(self.token),
            extra_script=EXTRA_SCRIPT,
            **self._theme_vars(),
        )

    def dispatch(self, widget_id: str, kind: str, value: str) -> None:
        """Apply a browser interaction to the application."""
        try:
            self.app.handle_ui_event(widget_id, kind, value)
        except Exception as error:  # pragma: no cover - user callback failed
            _log.exception("handler for %s failed", widget_id)
            self.toast(f"{type(error).__name__}: {error}")

    # -- server ------------------------------------------------------------
    def serve_forever(self) -> None:
        """Run the HTTP server until interrupted."""
        server = self._build_server()
        _log.info("serving on %s", browser_url(self.host, server.server_port))
        try:
            server.serve_forever()
        except KeyboardInterrupt:  # pragma: no cover - interactive
            pass
        finally:
            server.shutdown()
            server.server_close()

    def start_background(self) -> int:
        """Start serving on a daemon thread and return the bound port."""
        server = self._build_server()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return int(server.server_port)

    def stop(self) -> None:
        """Shut the server down."""
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    def _route(self, raw_path: str) -> tuple[str, dict[str, list[str]]]:
        """Split a request target into (path, query)."""
        from urllib.parse import parse_qs, urlsplit

        parts = urlsplit(raw_path)
        return parts.path.rstrip("/") or "/", parse_qs(parts.query)

    def _authorised(self, path: str, query: dict[str, list[str]], headers: Any) -> bool:
        """Whether a request may be served.

        A loopback preview is private and needs no token (a local tool, a
        test). An exposed one requires the token, in the query string (that is
        how the browser gets it from the printed URL) or in ``X-PMB-Token``
        (scripts). A request that states a different ``Origin`` is refused
        even with a valid token: a page on another site must not be able to
        drive this app through the user's browser.
        """
        if not self.token:
            # No token: the host name is the whole fence. A DNS-rebinding page
            # sends its own name here and no Origin at all, so checking Origin
            # alone left the screen readable.
            if self.host_refusal(headers) is not None:
                return False
            return self._origin_allowed(headers) and path in ("/", "/state", "/event", "/inspect")
        if not self._origin_allowed(headers):
            return False
        supplied = (query.get("t") or [""])[0] or headers.get("X-PMB-Token", "")
        if not secrets.compare_digest(supplied, self.token):
            return False
        return path in ("/", "/state", "/event", "/inspect")

    def host_refusal(self, headers: Any) -> str | None:
        """Why this request's ``Host`` is not this preview, or ``None``.

        Only a token-less preview needs the check: an exposed one already
        refuses requests that lack its session token, and the page that holds
        the token came from this machine. Loopback is where the check earns its
        keep — the preview there is reachable without any credential, so the
        request has to name the machine it reached.
        """
        if self.token:
            return None
        return _host_header_allowed(headers.get("Host", ""), self.port, self.allow_hosts)

    def _origin_allowed(self, headers: Any) -> bool:
        """Whether the request's ``Origin`` may drive this preview.

        A page on another site must not be able to act through the user's
        browser, so the origin's host has to match the one the request was
        addressed to. Behind a TLS-terminating proxy the scheme is rewritten
        (https in the browser, http here), so both are accepted — and
        ``X-Forwarded-Host`` is trusted when the proxy sets it.

        ``allow_origins`` is the escape hatch for setups where that check is
        wrong by construction: a portal embedding the preview as an iframe from
        its own hostname, or a proxy reachable under a public URL the preview
        never learns. It names the exact origins, or ``"*"`` for "the gateway in
        front decides who gets in".
        """
        origin = headers.get("Origin")
        if not origin:
            return True
        if self.allow_origins:
            if "*" in self.allow_origins:
                return True
            normalised = origin.rstrip("/").lower()
            if normalised in {allowed.rstrip("/").lower() for allowed in self.allow_origins}:
                return True
            # A sandboxed iframe sends the literal origin "null"; listing
            # "null" is how such a page opts in.
            _log.debug(
                "refusing a request from origin %s (allowed: %s)",
                origin,
                ", ".join(self.allow_origins),
            )
            return False
        from urllib.parse import urlsplit

        try:
            origin_parts = urlsplit(origin.rstrip("/"))
            origin_host = origin_parts.netloc
            origin_scheme = origin_parts.scheme
        except ValueError:
            _log.debug("refusing a request from malformed origin %s", origin)
            return False
        if origin_scheme not in ("http", "https"):
            _log.debug("refusing a request from origin with scheme %s", origin_scheme)
            return False
        host = (
            (
                headers.get("X-Forwarded-Host")
                or headers.get("X-Forwarded-Server")
                or headers.get("Host", "")
            )
            .split(",")[0]
            .strip()
        )
        # Host header sometimes carries :port — compare host and port
        # against the origin host which may include a port.
        if origin_host != host:
            _log.debug("refusing a request from origin %s (host %s)", origin, host)
            return False
        return True

    def _build_server(self) -> ThreadingHTTPServer:
        preview = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: Any) -> None:
                """Silence the default per-request stderr logging."""

            def _reply(
                self,
                body: bytes,
                content_type: str,
                status: int = 200,
                extra: dict[str, str] | None = None,
            ) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                # A preview must never be embedded by another page — unless the
                # application explicitly asked off (``--embed``), which is what
                # a company portal showing the preview in a frame needs.
                if preview.frame_options:
                    self.send_header("X-Frame-Options", preview.frame_options)
                for name, value in (extra or {}).items():
                    self.send_header(name, value)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def _discard_body(self) -> None:
                """Consume a body the handler is not going to use.

                Rejecting a request without reading its body leaves those bytes
                in the socket; the client is still sending and loses the status
                line to a connection reset (WinError 10053 on Windows). Reading
                them first makes the error visible, and closing after the reply
                keeps a half-read request from being parsed as a new one.
                """
                if self.command in ("GET", "HEAD"):
                    self.close_connection = True
                    return
                length = int(self.headers.get("Content-Length") or 0)
                if length > 0:
                    _drain_body(self.rfile, length)
                self.close_connection = True

            def _reject(self, body: bytes, status: int) -> None:
                """Answer with an error, having first consumed the body."""
                self._discard_body()
                self._reply(body, "text/plain; charset=utf-8", status=status)

            def _forbidden(self, reason: str | None = None) -> None:
                if reason is None:
                    reason = (
                        "this preview was started with a session token.\n"
                        "Open the URL printed by `pymobile run --web` (it carries "
                        "?t=…), or pass the token in the X-PMB-Token header."
                    )
                message = f"Refused: {reason}\n".encode()
                self._reply(message, "text/plain; charset=utf-8", status=403)

            def _refuse_unless_authorised(self, path: str, query: dict[str, list[str]]) -> bool:
                """Answer 403 and return ``False`` when the request must not run."""
                if preview._authorised(path, query, self.headers):
                    return True
                self._forbidden(preview.host_refusal(self.headers))
                return False

            def _not_found(self, path: str) -> None:
                body = f"No such route: {path}\n".encode()
                self._reply(body, "text/plain; charset=utf-8", status=404)

            def do_GET(self) -> None:  # required name of the http.server API
                """Serve the page, its assets or its JSON state, depending on the path."""
                path, query = preview._route(self.path)
                if path not in ("/", "/state", "/inspect"):
                    self._not_found(path)
                    return
                if not self._refuse_unless_authorised(path, query):
                    return
                if path == "/state":
                    payload = json.dumps(preview.state()).encode("utf-8")
                    self._reply(payload, "application/json; charset=utf-8")
                    return
                if path == "/inspect":
                    wid = (query.get("wid") or [""])[0] or None
                    payload = json.dumps(preview.inspect(wid)).encode("utf-8")
                    self._reply(payload, "application/json; charset=utf-8")
                    return
                self._reply(preview.page().encode("utf-8"), "text/html; charset=utf-8")

            def do_POST(self) -> None:  # required name of the http.server API
                """Accept an interaction: update the tree and answer with the new one."""
                path, query = preview._route(self.path)
                # The handler used to accept a POST to *any* path and run the
                # event it carried. Only /event is an event.
                if path != "/event":
                    self._discard_body()
                    self._not_found(path)
                    return
                if not preview._authorised(path, query, self.headers):
                    self._discard_body()
                    self._forbidden(preview.host_refusal(self.headers))
                    return
                content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip()
                if content_type and content_type != "application/json":
                    self._reject(b"Content-Type must be application/json\n", 415)
                    return
                length = int(self.headers.get("Content-Length") or 0)
                if length > MAX_EVENT_BYTES:
                    self._reject(f"event body larger than {MAX_EVENT_BYTES} bytes\n".encode(), 413)
                    return
                try:
                    event = json.loads(self.rfile.read(length) or b"{}")
                except (json.JSONDecodeError, ValueError):
                    self._reply(
                        b"event body is not valid JSON\n",
                        "text/plain; charset=utf-8",
                        status=400,
                    )
                    return
                if not isinstance(event, dict):
                    self._reply(
                        b"event body must be a JSON object\n",
                        "text/plain; charset=utf-8",
                        status=400,
                    )
                    return
                preview.dispatch(
                    str(event.get("id", "")),
                    str(event.get("kind", "")),
                    str(event.get("value", "")),
                )
                payload = json.dumps(preview.state()).encode("utf-8")
                self._reply(payload, "application/json; charset=utf-8")

        server = ThreadingHTTPServer((self.host, self.port), Handler)
        server.daemon_threads = True
        self._server = server
        self.port = int(server.server_port)
        return server


def serve(
    app: App,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    token: str | None = None,
    require_token: bool = True,
    allow_origins: Sequence[str] = (),
    allow_hosts: Sequence[str] = (),
    frame_options: str = "DENY",
) -> WebPreview:
    """Serve ``app`` in a browser, blocking until interrupted.

    Binds loopback by default; pass ``host="0.0.0.0"`` explicitly to serve the
    LAN (the preview then requires its session token). ``require_token=False``,
    ``allow_origins`` and ``frame_options=""`` are the explicit opt-outs for a
    preview behind a proxy or embedded in a portal — each one weakens a
    protection, so none of them is on by default.
    """
    preview = WebPreview(
        app,
        host=host,
        port=port,
        token=token,
        require_token=require_token,
        allow_origins=allow_origins,
        allow_hosts=allow_hosts,
        frame_options=frame_options,
    )
    preview.serve_forever()
    return preview
