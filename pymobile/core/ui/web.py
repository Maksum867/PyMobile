"""A browser-based interactive preview.

The Tk preview needs a display; this one needs a browser, which is what a
remote machine, a container or a Codespace actually has. It serves the running
application over HTTP: the widget tree is rendered as HTML, interactions are
posted back, and the page polls for a new tree so a timer tick or a background
update appears on its own.

Nothing is compiled or bundled — the page is a few hundred bytes of hand-written
HTML and JavaScript built from the same serialised tree the phone receives, so
the preview cannot drift from the real renderer.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import secrets
import threading
from collections.abc import Callable, Sequence
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, Protocol
from urllib.parse import unquote, urlsplit

from ...log import get_logger
from .contract import text_value
from .extras_preview import EXTRA_SCRIPT, render_extra_html
from .registry import preview_renderer
from .style import GRADIENT_DIRECTIONS

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..app import App

__all__ = ["WebPreview", "render_html", "serve"]

_log = get_logger("ui.web")

#: Interfaces that are only reachable from this machine. A preview bound to
#: one of them is a private developer window; anything else is a service on the
#: network and gets the full policy below.
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "[::1]", ""})

#: Largest accepted /event body. The widget protocol is tiny; a multi-megabyte
#: body is either a mistake or an attempt to make the server allocate it.
MAX_EVENT_BYTES = 64 * 1024

#: A rejected request is answered without using its body, but the bytes are
#: already in the socket. A client that is still sending then sees the
#: connection reset instead of the status line (Windows: WinError 10053), so
#: the body is consumed first — bounded, so a lying ``Content-Length`` cannot
#: make the preview read forever.
DRAIN_LIMIT = 8 * 1024 * 1024
DRAIN_CHUNK = 64 * 1024


class _Readable(Protocol):
    """What draining needs: ``BinaryIO`` refuses ``BufferedIOBase.read``."""

    """Read up to ``size`` bytes, or to the end of the stream."""

    def read(self, size: int = ..., /) -> bytes | None:
        """Read up to ``size`` bytes, or to the end of the stream."""
        ...  # pragma: no cover


def _drain_body(rfile: _Readable, length: int, limit: int = DRAIN_LIMIT) -> int:
    """Read and discard an unused request body; return how much was consumed.

    Stops at ``limit`` bytes or at end of file, whichever comes first.
    """
    remaining = min(max(length, 0), limit)
    consumed = 0
    while remaining > 0:
        chunk = rfile.read(min(DRAIN_CHUNK, remaining))
        if not chunk:
            break
        consumed += len(chunk)
        remaining -= len(chunk)
    return consumed


def _is_loopback(host: str) -> bool:
    """Whether ``host`` names this machine only (wildcards do not)."""
    text = (host or "").strip()
    return text in LOOPBACK_HOSTS or text.startswith("127.")


def _host_header_allowed(header: str, port: int, allow_hosts: Sequence[str] = ()) -> str | None:
    """Whether a ``Host`` header may reach a loopback preview; ``None`` if not.

    The loopback preview carries no token, so the *only* thing standing between
    a hostile page and the developer's screen was ``Origin`` — and a DNS-rebinding
    attack never sends one: the browser believes it is talking to
    ``evil.example``, so it sends ``Host: evil.example:8765`` and no ``Origin``
    on a top-level GET. The name resolves to 127.0.0.1, the request is served,
    and the attacker reads the screen and presses its buttons.

    A request addressed to this machine by name therefore has to *name* this
    machine: ``localhost``, ``127.0.0.1`` or ``[::1]``, with any port. Anything
    else is refused unless it was added to ``allow_hosts`` (a preview behind a
    reverse proxy legitimately sees its own public name here; that is also why
    the check is skipped for an exposed preview, which carries a token instead).

    Returns a short reason when the header is refused, so the caller can say
    which name was rejected.
    """
    if not header:
        # HTTP/1.0 clients and tests may omit it; nothing to verify.
        return None
    name = header.strip()
    hostname, _, port_text = name.rpartition(":")
    if not hostname:  # a bare host without a port
        hostname, port_text = name, ""
    if port_text and port_text.isdigit() and int(port_text) != port:
        return f"Host {name!r} names port {port_text}, not {port}"
    allowed_names = {allowed.lower() for allowed in allow_hosts}
    if allow_hosts and (name.lower() in allowed_names or hostname.lower() in allowed_names):
        return None
    if hostname.lower() in LOOPBACK_HOSTS or hostname.startswith("127."):
        return None
    return (
        f"Host {name!r} is not a loopback name. A local preview answers to "
        "localhost, 127.0.0.1 and [::1] only, so a DNS name that resolves here "
        "cannot reach it."
    )


def browser_url(host: str, port: int, token: str = "") -> str:
    """A URL a human can actually open in a browser.

    ``0.0.0.0`` and ``::`` are *bind* addresses ("listen on every interface");
    they are not destinations — Windows browsers refuse them outright with
    ``ERR_ADDRESS_INVALID``. Point humans at loopback instead, and keep the
    wildcard bind for containers, SSH tunnels and LAN devices.

    The session token travels in the query string, so the address printed on
    the terminal is the one that works; opening the bare host without it is
    refused when the preview is exposed.
    """
    if host in ("0.0.0.0", "::", "[::]"):
        host = "127.0.0.1"
    suffix = f"/?t={token}" if token else ""
    return f"http://{host}:{port}{suffix}"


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


def _input_type(keyboard: str, password: bool) -> str:
    """The ``<input type>`` a ``TextInput(keyboard=…)`` maps to."""
    if password or keyboard == "password":
        return "password"
    return {
        "email": "email",
        "phone": "tel",
        "url": "url",
        "number": "number",
        "decimal": "number",
        "search": "search",
    }.get(keyboard, "text")


def _input_mode(keyboard: str) -> str:
    """``inputmode`` gives a phone browser the right keys where ``type`` cannot."""
    return {
        "email": "email",
        "phone": "tel",
        "url": "url",
        "number": "numeric",
        "decimal": "decimal",
        "search": "search",
    }.get(keyboard, "text")


def _style_css(style: dict[str, Any]) -> str:
    """Translate a serialised Style into inline CSS."""
    parts: list[str] = []
    colour = style.get("color")
    if isinstance(colour, str):
        parts.append(f"color:{_css_colour(colour)}")
    background = style.get("background")
    if isinstance(background, str):
        parts.append(f"background:{_css_colour(background)}")
    if style.get("font_size"):
        parts.append(f"font-size:{style['font_size']}px")
    if style.get("bold"):
        parts.append("font-weight:700")
    if style.get("italic"):
        parts.append("font-style:italic")
    for name, prop in (("padding", "padding"), ("margin", "margin")):
        box = style.get(name)
        if isinstance(box, list) and len(box) == 4:
            left, top, right, bottom = box
            parts.append(f"{prop}:{top}px {right}px {bottom}px {left}px")
    if style.get("corner_radius"):
        parts.append(f"border-radius:{style['corner_radius']}px")
    for key, prop in (
        ("min_width", "min-width"),
        ("max_width", "max-width"),
        ("min_height", "min-height"),
        ("max_height", "max-height"),
    ):
        if style.get(key) is not None:
            parts.append(f"{prop}:{style[key]}px")
    if style.get("aspect_ratio"):
        parts.append(f"aspect-ratio:{style['aspect_ratio']:.4f}")
    for key, prop in (("width", "width"), ("height", "height")):
        value = style.get(key)
        if isinstance(value, int):
            parts.append(f"{prop}:{value}px")
        elif isinstance(value, str) and value in ("match", "fill", "match_parent"):
            parts.append(f"{prop}:100%")
    if style.get("elevation"):
        depth = int(style["elevation"])
        parts.append(f"box-shadow:0 {depth}px {depth * 2}px rgba(0,0,0,.2)")
    # -- surface ----------------------------------------------------------
    if style.get("opacity") is not None:
        parts.append(f"opacity:{float(style['opacity']):.3f}".rstrip("0").rstrip("."))
    gradient = style.get("gradient")
    if isinstance(gradient, dict) and gradient.get("stops"):
        parts.append(f"background:{_gradient_css(gradient)}")
    border = style.get("border")
    if isinstance(border, dict) and border.get("sides"):
        width = border.get("width", 1)
        colour = _css_colour(str(border.get("color", "#E0E0E0")))
        sides = border.get("sides") or []
        if len(sides) == 4:
            parts.append(f"border:{width}px solid {colour}")
        else:
            for side in sides:
                parts.append(f"border-{side}:{width}px solid {colour}")
    # -- type -------------------------------------------------------------
    if style.get("line_height") is not None:
        parts.append(f"line-height:{style['line_height']}px")
    if style.get("letter_spacing") is not None:
        parts.append(f"letter-spacing:{style['letter_spacing']}px")
    if style.get("font_family"):
        # A family list carries its own fallbacks (``Georgia, serif``), so it is
        # written as-is; names with a space are quoted the way CSS wants.
        families = []
        for name in str(style["font_family"]).split(","):
            name = name.strip()
            quoted = " " in name and not name.startswith(("'", '"'))
            families.append(f"'{name}'" if quoted else name)
        parts.append("font-family:" + ",".join(families))
    if style.get("text_transform"):
        parts.append(f"text-transform:{style['text_transform']}")
    if style.get("underline"):
        parts.append("text-decoration-line:underline")
    if style.get("strikethrough"):
        parts.append("text-decoration-line:line-through")
    if style.get("underline") and style.get("strikethrough"):
        parts[-1] = "text-decoration-line:underline line-through"
    if style.get("max_lines"):
        parts.append(f"-webkit-line-clamp:{int(style['max_lines'])}")
        parts.append("display:-webkit-box")
        parts.append("-webkit-box-orient:vertical")
        parts.append("overflow:hidden")
    elif style.get("text_overflow"):
        parts.append(f"text-overflow:{style['text_overflow']}")
        parts.append("white-space:nowrap")
        parts.append("overflow:hidden")
    return ";".join(parts)


def _gradient_css(gradient: dict[str, Any]) -> str:
    """A ``linear-gradient`` aimed the way the serializer recorded it.

    CSS measures the angle from "to top" clockwise, so the direction table of
    :data:`~pymobile.core.ui.style.GRADIENT_DIRECTIONS` is turned into a vector
    and then into that angle — the same arithmetic the Pillow and Java
    renderers do, which is what keeps the preview honest.
    """
    from math import atan2, degrees

    start_x, start_y, end_x, end_y = GRADIENT_DIRECTIONS.get(
        str(gradient.get("direction", "to_bottom")), GRADIENT_DIRECTIONS["to_bottom"]
    )
    angle = (degrees(atan2(end_x - start_x, start_y - end_y)) + 360) % 360
    stops = ", ".join(
        f"{_css_colour(str(colour))} {float(offset) * 100:.4g}%"
        for offset, colour in gradient["stops"]
    )
    return f"linear-gradient({angle:.4g}deg, {stops})"


def _css_colour(value: str) -> str:
    """#AARRGGBB is an Android convention; CSS wants #RRGGBBAA."""
    if len(value) == 9 and value.startswith("#"):
        return f"#{value[3:]}{value[1:3]}"
    return value


def _alignment(value: str | None) -> str:
    return {
        "center": "center",
        "end": "flex-end",
        "space_between": "space-between",
        "stretch": "stretch",
        "start": "flex-start",
    }.get(value or "", "flex-start")


def _js_value(value: str) -> str:
    """Escape ``value`` for embedding inside a single-quoted JS string.

    Inline handlers are plain attributes: the browser decodes HTML entities
    before evaluating the JavaScript, so HTML-escaping alone was never enough
    and an option label like ``O'Reilly`` could close the JS string. This
    escapes the characters that matter inside a ''-quoted JS string first,
    then HTML-escapes the whole thing so the attribute stays well-formed.
    """
    return escape(
        str(value)
        .replace("\\", "\\\\")
        .replace("'", "\\'")
        .replace("\r", "\\r")
        .replace("\n", "\\n"),
        quote=True,
    )


class _RenderContext(NamedTuple):
    """Everything an ``_html_*`` helper reads about the node it draws."""

    node: dict[str, Any]
    kind: str
    props: dict[str, Any]
    style: dict[str, Any]
    css: str
    widget_id: str
    disabled: str
    children: Sequence[Any]
    inner: str


def _render_html_node(node: dict[str, Any]) -> str:
    """Render one serialised widget node (and its children) as HTML.

    The drawing itself lives in the ``_html_*`` helpers below, one per widget
    family; this function keeps the shared prologue, the custom-renderer hook
    and the ``_HTML_RENDERERS`` lookup.
    """
    if not node.get("visible", True):
        return ""

    kind = node.get("type", "Label")
    props = node.get("props", {})
    style = node.get("style", {})
    css = _style_css(style)
    widget_id = escape(str(node.get("id", "")), quote=True)
    disabled = "" if node.get("enabled", True) else " disabled"
    children = node.get("children", ())

    # A project can teach the browser preview how to draw its own widget type.
    custom = preview_renderer(kind, "web")
    if custom is not None:
        try:
            markup = custom(node)
        except Exception as error:  # pragma: no cover - depends on user code
            _log.warning(
                "the web preview renderer for %r failed: %s: %s",
                kind,
                type(error).__name__,
                error,
            )
            return (
                f'<div class="muted">&lt;{escape(kind)}: {escape(type(error).__name__)}&gt;</div>'
            )
        if not isinstance(markup, str):
            raise TypeError(
                f"a web preview renderer must return an HTML string, got {type(markup).__name__}"
            )
        return markup

    inner = "".join(render_html(child) for child in children)
    ctx = _RenderContext(node, kind, props, style, css, widget_id, disabled, children, inner)
    # A helper that draws several kinds keeps one guard per kind, so it returns
    # None for the kinds it did not draw; the table above sends it the right one.
    handler = _HTML_RENDERERS.get(kind)
    if handler is not None:
        markup = handler(ctx)
        if markup is not None:
            return markup

    return f'<div class="muted">&lt;{escape(kind)}&gt;</div>'


_SELECTED_CSS = (
    "font-weight:700;background:var(--primary);color:var(--on-primary);border-color:var(--primary);"
)

#: Colours of the five ButtonVariant roles in the browser preview.
_BUTTON_VARIANTS = {
    "primary": (
        "background:var(--primary);color:var(--on-primary);border:1px solid var(--primary);"
        "box-shadow:0 1px 3px rgba(0,0,0,.24);"
    ),
    "tonal": (
        "background:var(--bar-bg);"
        "background:color-mix(in srgb,var(--primary) 18%,var(--bar-bg));"
        "color:var(--text);border:1px solid var(--primary);"
    ),
    "outlined": "background:transparent;color:var(--primary);border:1px solid var(--primary);",
    "text": "background:transparent;color:var(--primary);border:1px solid transparent;",
    "danger": (
        "background:#C62828;color:#fff;border:1px solid #C62828;"
        "box-shadow:0 1px 3px rgba(0,0,0,.24);"
    ),
}


def _html_list(ctx: _RenderContext) -> str | None:
    """A List: numbered rows, pull-to-refresh and paging."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    children = ctx.children
    inner = ctx.inner
    if kind == "List":
        # Rows are numbered so List.scroll_to() can find its target, and the
        # pull gesture becomes a button (a mouse cannot pull).
        inner = "".join(
            f'<div class="col" data-row="{index}">{render_html(child)}</div>'
            for index, child in enumerate(children)
        )
        if props.get("refreshable"):
            if props.get("refreshing"):
                head = '<div class="muted refresh">⟳ Refreshing…</div>'
            else:
                head = (
                    f'<button class="w refresh" data-wid="{widget_id}"{disabled} '
                    f"onclick=\"send(this.dataset.wid,'refresh','')\">"
                    "↻ Pull to refresh</button>"
                )
            inner = head + inner

    if kind == "List" and props.get("has_more"):
        # The browser has no "last row became visible" hook wired up: a button
        # stands in for scrolling to the end.
        loaded = int(props.get("loaded", len(children)))
        total = int(props.get("item_count", loaded))
        inner += (
            f'<button class="w" data-wid="{widget_id}" data-seen="{loaded}" '
            f"onclick=\"send(this.dataset.wid,'load_more',this.dataset.seen)\">"
            f"Load more ({loaded} of {total})</button>"
        )

    if kind == "List":
        gap = props.get("spacing", 0)
        align = _alignment(props.get("cross_align"))
        serial = int(props.get("scroll_serial", 0) or 0)
        target = int(props.get("scroll_to", -1) if props.get("scroll_to") is not None else -1)
        extra = f"gap:{gap}px;align-items:{align};{css}"
        return (
            f'<div class="col" data-wid="{widget_id}" data-scroll-to="{target}" '
            f'data-scroll-serial="{serial}" style="{extra}">{inner}</div>'
        )
    return None


def _html_layout(ctx: _RenderContext) -> str | None:
    """The plain containers: Stack and the column-like ones."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    inner = ctx.inner
    if kind == "Stack":
        tap = _tap_attributes(kind, props, widget_id, disabled)
        access = ' role="button" tabindex="0"' if tap else ""
        return f'<div class="stack" style="{css}"{access}{tap}>{inner}</div>'

    if kind in ("Column", "Container", "SafeArea", "RadioGroup"):
        gap = props.get("spacing", 0)
        align = _alignment(props.get("cross_align"))
        extra = f"gap:{gap}px;align-items:{align};{css}"
        tap = _tap_attributes(kind, props, widget_id, disabled)
        if tap:
            # C-3: a tappable container is one touch target. role=button keeps
            # it reachable by keyboard and screen readers, like the phone.
            extra += ";cursor:pointer"
            return f'<div class="col" role="button" tabindex="0" style="{extra}"{tap}>{inner}</div>'
        return f'<div class="col" style="{extra}">{inner}</div>'
    return None


def _html_flow(ctx: _RenderContext) -> str | None:
    """Layouts that flow their children: scroll, row, grid, wrap, flex."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    inner = ctx.inner
    if kind == "ScrollView":
        gap = props.get("spacing", 0)
        horizontal = props.get("horizontal")
        flow = "row" if horizontal else "column"
        overflow = "overflow-x:auto" if horizontal else "overflow-y:auto"
        return (
            f'<div class="col" style="flex-direction:{flow};gap:{gap}px;{overflow};{css}">'
            f"{inner}</div>"
        )

    if kind == "Row":
        gap = props.get("spacing", 0)
        justify = _alignment(props.get("align"))
        align = _alignment(props.get("cross_align")) if props.get("cross_align") else "center"
        tap = _tap_attributes(kind, props, widget_id, disabled)
        if tap:
            css = f"{css};cursor:pointer"
            return (
                f'<div class="row" role="button" tabindex="0" style="gap:{gap}px;'
                f'justify-content:{justify};align-items:{align};{css}"{tap}>{inner}</div>'
            )
        return (
            f'<div class="row" style="gap:{gap}px;justify-content:{justify};'
            f'align-items:{align};{css}">{inner}</div>'
        )

    if kind == "Grid":
        columns = max(1, int(props.get("columns", 2)))
        row_gap = props.get("row_spacing", 0)
        column_gap = props.get("column_spacing", 0)
        return (
            f'<div class="grid" style="grid-template-columns:repeat({columns},1fr);'
            f'row-gap:{row_gap}px;column-gap:{column_gap}px;{css}">{inner}</div>'
        )

    if kind == "Wrap":
        gap = props.get("spacing", 0)
        run_gap = props.get("run_spacing", gap)
        justify = _alignment(props.get("align"))
        return (
            f'<div class="wrap" style="display:flex;flex-wrap:wrap;gap:{run_gap}px {gap}px;'
            f'justify-content:{justify};align-items:flex-start;{css}">{inner}</div>'
        )

    if kind in ("Expanded", "Flexible"):
        flex = int(props.get("flex", 1))
        basis = "0" if props.get("fit", "tight") == "tight" else "auto"
        return f'<div style="flex:{flex} {flex} {basis};min-width:0;{css}">{inner}</div>'
    return None


def _html_ornament(ctx: _RenderContext) -> str | None:
    """Non-interactive decoration: a divider, a spacer, a badge."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    if kind == "Divider":
        thickness = props.get("thickness", 1)
        inset = props.get("inset", 0)
        colour = text_value(props.get("color", ""))
        colour = "var(--line)" if colour in ("", "#1F000000") else _css_colour(colour)
        if props.get("vertical"):
            return (
                f'<div role="separator" aria-orientation="vertical" '
                f'style="width:{thickness}px;flex-shrink:0;align-self:stretch;'
                f'margin:{inset}px 0;background:{colour};{css}"></div>'
            )
        return (
            f'<hr class="w" style="border-top:{thickness}px solid {colour};'
            f'margin:8px {inset}px;width:calc(100% - {2 * inset}px);{css}">'
        )

    if kind == "Spacer":
        return f'<div style="height:{props.get("size", 8)}px;flex:0 0 auto"></div>'

    if kind == "Badge":
        label = escape(text_value(props.get("text", "")))
        bg = _css_colour(text_value(props.get("background", "var(--primary)")))
        fg = _css_colour(text_value(props.get("color", "#FFFFFF")))
        return (
            f'<span data-wid="{widget_id}" style="align-self:flex-start;'
            "display:inline-block;padding:2px 8px;"
            f'border-radius:999px;background:{bg};color:{fg};font-size:12px;{css}">'
            f"{label}</span>"
        )
    return None


def _html_label(ctx: _RenderContext) -> str | None:
    """A label: its text, transform and overflow."""
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    # The id is carried through so the browser inspector shows which
    # widget a node is — the same readable ids find() uses.
    text = escape(text_value(props.get("text", "")))
    return f'<div data-wid="{widget_id}" style="{css}">{text}</div>'


def _html_button(ctx: _RenderContext) -> str | None:
    """A button, styled by variant."""
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    label = escape(text_value(props.get("text", "")))
    look = _button_css(props.get("variant"))
    return (
        f'<button class="w" data-wid="{widget_id}"{disabled} style="{look}{css}" '
        f"onclick=\"send(this.dataset.wid,'press','')\">{label}</button>"
    )


def _html_text_field(ctx: _RenderContext) -> str | None:
    """Text entry: the text field and the search bar."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    if kind == "TextInput":
        value = escape(text_value(props.get("value", "")), quote=True)
        placeholder = escape(text_value(props.get("placeholder", "")), quote=True)
        keyboard = text_value(props.get("keyboard", "text"))
        kind_attr = _input_type(keyboard, bool(props.get("password")))
        submit = ""
        if props.get("on_submit"):
            # The keyboard's action key is Enter in a browser: one submit event
            # per press, and the page does not reload.
            submit = (
                " onkeydown=\"if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();"
                "send(this.dataset.wid,'submit',this.value)}\""
            )
        if props.get("multiline") or keyboard == "multiline":
            body = escape(text_value(props.get("value", "")))
            return (
                f'<textarea class="w" data-wid="{widget_id}" placeholder="{placeholder}"'
                f'{disabled} style="{css}" '
                f"oninput=\"send(this.dataset.wid,'change',this.value)\">{body}</textarea>"
            )
        return (
            f'<input class="w" type="{kind_attr}" data-wid="{widget_id}" value="{value}" '
            f'placeholder="{placeholder}" inputmode="{_input_mode(keyboard)}"{disabled} '
            f'style="{css}"{submit} '
            f"oninput=\"send(this.dataset.wid,'change',this.value)\">"
        )

    if kind == "SearchBar":
        value = escape(text_value(props.get("value", "")), quote=True)
        placeholder = escape(text_value(props.get("placeholder", "")), quote=True)
        return (
            f'<input class="w" type="search" data-wid="{widget_id}" value="{value}" '
            f'placeholder="{placeholder}"{disabled} style="{css}" '
            f"oninput=\"send(this.dataset.wid,'change',this.value)\" "
            f"onkeydown=\"if(event.key==='Enter')send(this.dataset.wid,'search',this.value)\">"
        )
    return None


def _html_choice(ctx: _RenderContext) -> str | None:
    """On/off choices: a switch, a checkbox, a radio button."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    if kind == "Switch":
        checked = " checked" if props.get("checked") else ""
        return (
            f'<label style="display:flex;gap:8px;align-items:center;{css}">'
            f'<input type="checkbox" data-wid="{widget_id}"{checked}{disabled} '
            f"onchange=\"send(this.dataset.wid,'toggle',this.checked?'true':'false')\">"
            f'<span class="muted">{"on" if props.get("checked") else "off"}</span></label>'
        )

    if kind == "Checkbox":
        checked = " checked" if props.get("checked") else ""
        return (
            f'<label style="display:flex;gap:8px;align-items:center;{css}">'
            f'<input type="checkbox" data-wid="{widget_id}"{checked}{disabled} '
            f"onchange=\"send(this.dataset.wid,'toggle',this.checked?'true':'false')\">"
            f"{escape(text_value(props.get('text', '')))}</label>"
        )

    if kind == "RadioButton":
        checked = " checked" if props.get("selected") else ""
        label = escape(text_value(props.get("text", "")))
        return (
            f'<label style="display:flex;gap:8px;align-items:center;{css}">'
            f'<input type="radio" data-wid="{widget_id}"{checked}{disabled} '
            f"onchange=\"send(this.dataset.wid,'press','')\">"
            f"<span>{label}</span></label>"
        )
    return None


def _html_indicator(ctx: _RenderContext) -> str | None:
    """Progress, shown as a bar or as text."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    if kind == "ProgressBar":
        if props.get("indeterminate"):
            return f'<progress class="w" style="{css}"></progress>'
        maximum = props.get("maximum", 100) or 100
        value = props.get("value", 0)
        return f'<progress class="w" max="{maximum}" value="{value}" style="{css}"></progress>'

    if kind == "ProgressText":
        text = escape(text_value(props.get("text", "")))
        maximum = props.get("maximum", 100) or 100
        value = props.get("value", 0)
        return (
            f'<div data-wid="{widget_id}" style="{css}">'
            f'<progress class="w" max="{maximum}" value="{value}"></progress>'
            f'<div class="muted">{text}</div></div>'
        )
    return None


def _html_media(ctx: _RenderContext) -> str | None:
    """A picture: an image and an avatar."""
    kind = ctx.kind
    props = ctx.props
    style = ctx.style
    css = ctx.css
    widget_id = ctx.widget_id
    if kind == "Image":
        source = escape(text_value(props.get("source", "")), quote=True)
        label = "" if props.get("decorative") else text_value(props.get("accessibility_label", ""))
        alt = escape(label, quote=True)
        hidden = ' aria-hidden="true"' if props.get("decorative") else ""
        # WebPreview embeds safe local assets; other sources use the normal
        # browser loader and retain this unavailable-image fallback.
        onerror = "this.replaceWith(document.createTextNode('[image unavailable]'))"
        fit = props.get("fit", "contain")
        fit = fit if fit in ("contain", "cover", "fill", "none") else "contain"
        height = "100%" if style.get("height") is not None or style.get("aspect_ratio") else "auto"
        return (
            f'<div style="{css}">'
            f'<img data-wid="{widget_id}" src="{source}" alt="{alt}"{hidden} '
            f'style="width:100%;height:{height};object-fit:{fit};display:block" '
            f'onerror="{onerror}">'
            f"</div>"
        )

    if kind == "Avatar":
        text = escape(text_value(props.get("text", "") or "?")[:2].upper())
        source = escape(text_value(props.get("source")), quote=True)
        photo = (
            f'<img src="{source}" alt="" style="position:absolute;inset:0;width:100%;'
            'height:100%;object-fit:cover;border-radius:50%" onerror="this.remove()">'
            if source
            else ""
        )
        size = int(props.get("size", 48) or 48)
        bg = _css_colour(text_value(props.get("background", "var(--primary)")))
        fg = _css_colour(text_value(props.get("color", "#FFFFFF")))
        return (
            f'<div class="avatar" data-wid="{widget_id}" '
            f'style="position:relative;overflow:hidden;flex-shrink:0;align-self:flex-start;'
            f'width:{size}px;height:{size}px;background:{bg};color:{fg};{css}">'
            f"{text}{photo}</div>"
        )
    return None


def _html_range(ctx: _RenderContext) -> str | None:
    """Numeric input along a scale: a slider and a rating bar."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    if kind == "Slider":
        minimum = props.get("minimum", 0)
        maximum = props.get("maximum", 100)
        value = props.get("value", 0)
        return (
            f'<input class="w" type="range" data-wid="{widget_id}" min="{minimum}" '
            f'max="{maximum}" value="{value}"{disabled} style="{css}" '
            f"oninput=\"send(this.dataset.wid,'change',this.value)\">"
        )

    if kind == "RatingBar":
        rating = props.get("rating", 0)
        maximum = int(props.get("maximum", 5) or 5)
        stars = "".join(
            f'<button type="button" data-wid="{widget_id}"{disabled} '
            f"onclick=\"send(this.dataset.wid,'change','{i}')\">"
            f"{'★' if i <= float(rating or 0) else '☆'}</button>"
            for i in range(1, maximum + 1)
        )
        return f'<div style="display:flex;gap:2px;{css}">{stars}</div>'
    return None


def _html_options(ctx: _RenderContext) -> str | None:
    """A fixed list of options: a drop-down and segmented buttons."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    if kind == "Dropdown":
        options = [str(o) for o in (props.get("options") or [])]
        labels = [str(lbl) for lbl in (props.get("labels") or options)]
        # Pad labels in case someone crafted the props by hand.
        while len(labels) < len(options):
            labels.append(options[len(labels)])
        selected = text_value(props.get("value", ""))
        items = "".join(
            f'<option value="{escape(val, quote=True)}"'
            f"{' selected' if val == selected else ''}>{escape(lbl)}</option>"
            for val, lbl in zip(options, labels, strict=False)
        )
        return (
            f'<select class="w" data-wid="{widget_id}"{disabled} style="{css}" '
            f"onchange=\"send(this.dataset.wid,'change',this.value)\">{items}</select>"
        )

    if kind == "SegmentedButtons":
        options = [str(o) for o in (props.get("options") or [])]
        labels = [str(lbl) for lbl in (props.get("labels") or options)]
        while len(labels) < len(options):
            labels.append(options[len(labels)])
        selected = text_value(props.get("value", ""))
        buttons = ""
        for val, lbl in zip(options, labels, strict=False):
            active = _SELECTED_CSS if val == selected else ""
            buttons += (
                f'<button class="w" data-wid="{widget_id}"{disabled} '
                f'style="{active}" '
                f"onclick=\"send(this.dataset.wid,'change','{_js_value(val)}')\">"
                f"{escape(lbl)}</button>"
            )
        classes = "seg wrap" if props.get("wrap") else "seg"
        return f'<div class="{classes}" style="{css}">{buttons}</div>'
    return None


def _html_chip(ctx: _RenderContext) -> str | None:
    """A chip, selected or not."""
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    label = escape(text_value(props.get("text", "")))
    selected = _SELECTED_CSS if props.get("selected") else ""
    return (
        f'<button class="w" data-wid="{widget_id}"{disabled} '
        f'style="border-radius:999px;{selected}{css}" '
        f"onclick=\"send(this.dataset.wid,'press','')\">{label}</button>"
    )


def _html_stepper(ctx: _RenderContext) -> str | None:
    """A stepper with its minus and plus buttons."""
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    value = escape(text_value(props.get("value", 0)))
    return (
        f'<div data-wid="{widget_id}" style="display:flex;gap:8px;align-items:center;{css}">'
        f'<button class="w" style="width:auto"{disabled} '
        f"onclick=\"send(this.parentElement.dataset.wid,'decrement','')\">-</button>"
        f"<span>{value}</span>"
        f'<button class="w" style="width:auto"{disabled} '
        f"onclick=\"send(this.parentElement.dataset.wid,'increment','')\">+</button>"
        f"</div>"
    )


def _html_link(ctx: _RenderContext) -> str | None:
    """A link, with the scheme it was validated for."""
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    label = escape(text_value(props.get("text", "")))
    url = escape(text_value(props.get("url", "")), quote=True)
    return (
        f'<a class="w" data-wid="{widget_id}" href="{url or "#"}" '
        f'style="{css}" '
        f"onclick=\"event.preventDefault();send(this.dataset.wid,'press','')\">{label}</a>"
    )


def _html_data_table(ctx: _RenderContext) -> str | None:
    """A data table: a header row and one row per record."""
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    headers = "".join(f"<th>{escape(str(h))}</th>" for h in (props.get("headers") or []))
    rows = "".join(
        "<tr>" + "".join(f"<td>{escape(str(c))}</td>" for c in row) + "</tr>"
        for row in (props.get("rows") or [])
    )
    return (
        f'<table class="w" data-wid="{widget_id}" style="{css}">'
        f"<thead><tr>{headers}</tr></thead><tbody>{rows}</tbody></table>"
    )


def _html_list_tile(ctx: _RenderContext) -> str | None:
    """A list row: leading, title, trailing and its action."""
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    title = escape(text_value(props.get("title", "")))
    subtitle = escape(text_value(props.get("subtitle", "")))
    trailing = escape(text_value(props.get("trailing", "")))
    # A long press has no mouse equivalent, so the browser preview maps it
    # to the context menu (right click / touch-and-hold), which is what a
    # desktop tester reaches for anyway.
    long_press = (
        " oncontextmenu=\"send(this.dataset.wid,'long_press','');return false\""
        if props.get("long_pressable")
        else ""
    )
    tile = (
        f'<button class="w" data-wid="{widget_id}"{disabled} style="text-align:left;{css}" '
        f"onclick=\"send(this.dataset.wid,'press','')\"{long_press}>"
        f"<div>{title}</div>"
        f'<div class="muted">{subtitle}</div>'
        f'<div class="muted">{trailing}</div></button>'
    )
    if not (props.get("swipe_left") or props.get("swipe_right")):
        return tile
    # No finger to drag with: each swipe direction becomes a button.
    buttons = ""
    for direction, arrow in (("right", "⟶"), ("left", "⟵")):
        if props.get(f"swipe_{direction}"):
            colour = _css_colour(text_value(props.get(f"swipe_{direction}_color", "#757575")))
            buttons += (
                f'<button class="w swipe" data-wid="{widget_id}"{disabled} '
                f'title="swipe {direction}" style="background:{colour}" '
                f"onclick=\"send(this.dataset.wid,'swipe','{direction}')\">{arrow}</button>"
            )
    return f'<div class="row" style="gap:4px;align-items:stretch">{tile}{buttons}</div>'


def _html_bottom_navigation(ctx: _RenderContext) -> str | None:
    """The bottom navigation bar and its tabs."""
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    options = [str(o) for o in (props.get("options") or [])]
    labels = [str(lbl) for lbl in (props.get("labels") or options)]
    while len(labels) < len(options):
        labels.append(options[len(labels)])
    tabs = []
    for val, lbl in zip(options, labels, strict=False):
        active = val == props.get("value")
        look = _SELECTED_CSS if active else ""
        tabs.append(
            f'<button class="w" data-wid="{widget_id}"{disabled} '
            f'style="flex:1;border-radius:0;{look}" '
            f"onclick=\"send(this.dataset.wid,'change','{_js_value(val)}')\">"
            f"{escape(lbl)}</button>"
        )
    return f'<nav class="row" style="gap:0;{css}">{"".join(tabs)}</nav>'


def _html_dialog(ctx: _RenderContext) -> str | None:
    """A dialog or a sheet rendered as an overlay."""
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    inner = ctx.inner
    title = escape(text_value(props.get("title", "")))
    accessible = escape(text_value(props.get("title") or "Dialog"), quote=True)
    sheet = bool(props.get("sheet"))
    radius = "16px 16px 0 0" if sheet else "12px"
    head = f'<h4 style="margin:0 0 8px">{title}</h4>' if title else ""
    gap = props.get("spacing", 0)
    body = f'<div class="col" style="gap:{gap}px">{inner}</div>'
    classes = "modal-overlay sheet" if sheet else "modal-overlay"
    return (
        f'<div class="{classes}" data-dialog-id="{widget_id}" '
        f"onclick=\"if(event.target===this)send(this.dataset.dialogId,'dismiss','')\">"
        f'<section class="modal-surface" role="dialog" aria-modal="true" '
        f'aria-label="{accessible}" tabindex="-1" style="border-radius:{radius};{css}">'
        f"{head}{body}</section></div>"
    )


def _html_picker(ctx: _RenderContext) -> str | None:
    """The date and the time picker."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    if kind == "DatePicker":
        value = escape(text_value(props.get("value", "")), quote=True)
        return (
            f'<input type="date" class="w" data-wid="{widget_id}"{disabled} '
            f'value="{value}" style="{css}" '
            f"onchange=\"send(this.dataset.wid,'change',this.value)\">"
        )

    if kind == "TimePicker":
        value = escape(text_value(props.get("value", "")), quote=True)
        return (
            f'<input type="time" class="w" data-wid="{widget_id}"{disabled} '
            f'value="{value}" style="{css}" '
            f"onchange=\"send(this.dataset.wid,'change',this.value)\">"
        )
    return None


def _html_extras(ctx: _RenderContext) -> str | None:
    """Widget types the browser preview cannot draw itself."""
    return render_extra_html(ctx.node, render_html, ctx.css)


#: Which helper draws which widget type.
_HTML_RENDERERS: dict[str, Callable[[_RenderContext], str | None]] = {
    "List": _html_list,
    "Stack": _html_layout,
    "Column": _html_layout,
    "Container": _html_layout,
    "SafeArea": _html_layout,
    "RadioGroup": _html_layout,
    "ScrollView": _html_flow,
    "Row": _html_flow,
    "Grid": _html_flow,
    "Wrap": _html_flow,
    "Expanded": _html_flow,
    "Flexible": _html_flow,
    "Divider": _html_ornament,
    "Spacer": _html_ornament,
    "Badge": _html_ornament,
    "Label": _html_label,
    "Button": _html_button,
    "TextInput": _html_text_field,
    "SearchBar": _html_text_field,
    "Switch": _html_choice,
    "Checkbox": _html_choice,
    "RadioButton": _html_choice,
    "ProgressBar": _html_indicator,
    "ProgressText": _html_indicator,
    "Image": _html_media,
    "Avatar": _html_media,
    "Slider": _html_range,
    "RatingBar": _html_range,
    "Dropdown": _html_options,
    "SegmentedButtons": _html_options,
    "Chip": _html_chip,
    "Stepper": _html_stepper,
    "Link": _html_link,
    "DataTable": _html_data_table,
    "ListTile": _html_list_tile,
    "BottomNavigation": _html_bottom_navigation,
    "Dialog": _html_dialog,
    "DatePicker": _html_picker,
    "TimePicker": _html_picker,
    "Icon": _html_extras,
    "IconButton": _html_extras,
    "AutoComplete": _html_extras,
    "RangeSlider": _html_extras,
    "PageView": _html_extras,
    "Chart": _html_extras,
    "Canvas": _html_extras,
}


def _button_css(variant: object) -> str:
    """The preview look of a button variant (P1: every button was the same grey)."""
    name = str(variant or "primary").lower()
    return _BUTTON_VARIANTS.get(name, _BUTTON_VARIANTS["primary"]) + "border-radius:10px;"


def _tap_attributes(kind: str, props: dict[str, Any], widget_id: str, disabled: str) -> str:
    """``onclick``/``oncontextmenu`` for a container that has a tap handler (C-3).

    Empty when the container is not tappable, so a plain layout stays inert.
    The event is sent for the container's own id, which is how ``press()`` —
    and therefore a long press, a test and the device — finds the handler.
    """
    if not (props.get("on_press") or props.get("on_long_press")):
        return ""
    parts = []
    if props.get("on_press"):
        parts.append("onclick=\"send(this.dataset.wid,'press','')\"")
    if props.get("on_long_press"):
        parts.append("oncontextmenu=\"send(this.dataset.wid,'long_press','');return false\"")
    if disabled:
        parts.append('aria-disabled="true"')
    return f' data-wid="{widget_id}"' + (" " + " ".join(parts) if parts else "")


def render_html(node: dict[str, Any]) -> str:
    """Render a widget node and preserve an explicit screen-reader label."""
    markup = _render_html_node(node)
    props = node.get("props", {})
    label = props.get("accessibility_label") if isinstance(props, dict) else None
    if not isinstance(label, str) or not label.strip() or not markup or node.get("type") == "Image":
        return markup

    aria_label = escape(label.strip(), quote=True)
    kind = node.get("type")
    direct_controls = {
        "Button",
        "IconButton",
        "TextInput",
        "AutoComplete",
        "Switch",
        "Checkbox",
        "Slider",
        "Dropdown",
        "SearchBar",
        "RadioButton",
        "Link",
        "Chip",
    }
    if kind in direct_controls:
        for tag in ("input", "textarea", "button", "select", "a"):
            start = markup.find(f"<{tag} ")
            if start >= 0:
                end = markup.find(">", start)
                if end >= 0:
                    opening = markup[start:end]
                    if "aria-label=" not in opening:
                        return markup[:end] + f' aria-label="{aria_label}"' + markup[end:]
                    return markup
    widget_id = escape(str(node.get("id", "")), quote=True)
    return (
        f'<span role="group" aria-label="{aria_label}" data-wid="{widget_id}" '
        f'style="display:contents">{markup}</span>'
    )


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
        from ..devtools import find_inspected_node, inspect_widget_tree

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

        from .theme import _readable_on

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
