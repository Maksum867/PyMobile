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

from .css import _style_css as _style_css
from .preview import _PAGE as _PAGE
from .preview import WebPreview, serve
from .render import _HTML_RENDERERS as _HTML_RENDERERS
from .render import render_html
from .server import DRAIN_LIMIT as DRAIN_LIMIT
from .server import _drain_body as _drain_body
from .server import browser_url as browser_url

__all__ = ["WebPreview", "render_html", "serve"]
