"""Module-level constants and helpers of the application."""

from __future__ import annotations

import os
import re
import shutil
import sys
import sysconfig
import weakref
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .app import App

from ..log import get_logger
from .api.storage import default_storage_path
from .platform import current_platform
from .ui.screen import Screen
from .ui.widget import Widget

WAKE_EVENT = "__wake__"
#: The platform telling the app that its window is going away (or arriving).
#: The value is ``"stop"`` or ``"resume"``; see :meth:`App.save_state`.


LIFECYCLE_EVENT = "__lifecycle__"

#: Event the application emits when the data behind its screens changed.
#: Subscribing to it is optional — :meth:`App.notify_data_changed` emits it and
#: the framework's own listener rebuilds the screens stacked below the visible
#: one, so a detail screen that saves and pops back leaves a fresh list behind.


DATA_CHANGED = "data:changed"

#: How many frames in a row may be requested while a frame is being built.
#: A handful is normal (a widget updated inside build()); a long run means a
#: feedback loop, and the loop is stopped and reported instead of spinning.


_MAX_DEFERRED_FRAMES = 8

#: Event kinds that act on a widget the user pointed at (as opposed to system
#: events such as ``back`` or ``locale``).


_INTERACTIVE_EVENT_KINDS = frozenset(
    {
        "press",
        "long_press",
        "change",
        "select",
        "toggle",
        "search",
        "submit",
        "increment",
        "decrement",
        "swipe",
        "refresh",
        "load_more",
    }
)

#: Non-interactive platform/system events that remain safe and necessary to
#: process while the Activity window is stopped (e.g. a system theme or locale
#: switch while backgrounded, a deep link, push token, or crash report).
#: Interactive widget taps/text/back events stay blocked while stopped.


_BACKGROUND_ALLOWED_EVENTS = frozenset(
    {
        WAKE_EVENT,
        LIFECYCLE_EVENT,
        "theme",
        "locale",
        "orientation",
        "insets",
        "deep_link",
        "fcm_token",
        "fcm_message",
        "connectivity",
        "background_task",
        "anr",
        "native_crash",
    }
)

#: Widget ids travel to a front end qualified with the frame generation —
#: ``"3:button-1"`` — and come back the same way. The token is what lets an
#: event from a screen that is no longer displayed be recognised and dropped:
#: automatic ids restart per screen, so the Delete button of a dialog and the
#: Open button of the menu it replaced are both ``button-1``.


_WIRE_ID = re.compile(r"^(?P<generation>\d+):(?P<widget>.*)$")


_log = get_logger("app")


def _noop() -> None:
    return None


#: The application started most recently, or None. Developer tooling (the
#: interactive preview, the reloader) needs a handle on the running app
#: without dictating where the author keeps theirs.


def _app_store_path(package: str) -> Path:
    """Where this application keeps its store when nothing was configured.

    On a device each app already owns a private directory, but on a desktop
    every PyMobile project used to share a single ``pymobile_store.json`` —
    two projects open at once would overwrite each other's settings while you
    developed them. The file is named after the application id instead.

    A store written by an older version — or placed by hand under the
    package's dotted name, ``com.example.notes.json`` — is adopted once, so
    upgrading does not look like the user's data disappeared.
    """
    slug = re.sub(r"[^a-z0-9]+", "-", package.lower()).strip("-") or "app"
    path = default_storage_path(f"{slug}.json")
    if not path.exists():
        legacies = [default_storage_path()]
        # The store is named with dashes (com-example-notes.json). A file
        # named after the package verbatim, dots and all, is the obvious
        # guess when seeding or restoring one by hand; it is specific to this
        # app, so it is adopted everywhere, before any generic legacy name.
        for dotted in dict.fromkeys((f"{package}.json", f"{package.lower()}.json")):
            legacies.insert(0, default_storage_path(dotted))
        # Before the package was read from pymobile.toml an app without an
        # explicit ``package=`` wrote org-pymobile-app.json. On a device the
        # directory is private to this app, so adopting it is safe there (on a
        # desktop it would be shared by every project, so it is not adopted).
        if current_platform().value == "android":
            legacies.insert(0, default_storage_path("org-pymobile-app.json"))
        for legacy in legacies:
            if legacy.exists() and legacy != path:
                with suppress(OSError):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(legacy, path)
                    _log.debug("adopted the store %s for %s", legacy, package)
                break
    return path


_sandbox_warned: set[str] = set()


def _sandboxed_storage_for_tests(package: str) -> str | None:
    """Return a sandbox storage path when we detect a test runner.

    Without this, a test that instantiates ``App(...)`` silently writes
    to ``~/.pymobile/<package>.json`` and can wipe the developer's real data.
    When pytest or unittest is in ``sys.modules`` *and* the user did not set
    ``PYMOBILE_STORAGE_DIR``, we isolate the store under ``$TMPDIR/pymobile-test/``
    and warn once per package so the behaviour is visible but not destructive.
    """
    if os.environ.get("PYMOBILE_STORAGE_DIR"):
        return None  # caller explicitly picked a directory — respect it
    if "pytest" not in sys.modules and "unittest" not in sys.modules:
        return None
    import tempfile

    sandbox_root = Path(tempfile.gettempdir()) / "pymobile-test"
    sandbox_root.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", package.lower()).strip("-") or "app"
    target = sandbox_root / f"{slug}.json"
    if package not in _sandbox_warned:
        _sandbox_warned.add(package)
        _log.warning(
            "detected a test runner; sandboxing storage for %r at %s "
            "(pass App(..., storage_path=...) or set PYMOBILE_STORAGE_DIR to silence)",
            package,
            target,
        )
    return str(target)


def _package_from_project() -> str:
    """The ``package`` declared in the project's ``pymobile.toml``, if any.

    ``App(...)`` without ``package=`` used to fall back to ``org.pymobile.app``
    even inside a configured project, so on the desktop every project shared
    one store file. The project is looked up next to the ``__main__`` script
    (and its parents), then in the working directory. ``PYMOBILE_PACKAGE``
    overrides the lookup. Any problem simply means "not found".
    """
    override = os.environ.get("PYMOBILE_PACKAGE", "").strip()
    if override:
        return override
    starts: list[Path] = []
    main_file = getattr(sys.modules.get("__main__"), "__file__", None)
    if main_file:
        starts.append(Path(main_file).resolve().parent)
    with suppress(OSError):
        starts.append(Path.cwd())
    seen: set[Path] = set()
    for start in starts:
        for folder in (start, *list(start.parents)[:3]):
            if folder in seen:
                continue
            seen.add(folder)
            if not (folder / "pymobile.toml").is_file():
                continue
            try:
                from .config import load_config

                return load_config(folder).package
            except Exception as exc:  # a broken toml must not stop the app
                # ...but it must not go unnoticed either: the app would fall
                # back to the shared org.pymobile.app store.
                _log.warning(
                    "ignoring %s/pymobile.toml (%s); using package %r — pass "
                    "App(package=...) or fix the file",
                    folder,
                    exc,
                    "org.pymobile.app",
                )
                return ""
    return ""


_PACKAGE_DIR = str(Path(__file__).resolve().parents[1])


_STDLIB_DIRS = tuple(
    {
        str(Path(path).resolve())
        for path in (sysconfig.get_path("stdlib"), sysconfig.get_path("platstdlib"))
        if path
    }
)


def _raised_by_user_code(error: BaseException) -> bool:
    """Whether ``error`` came out of application code rather than the framework.

    A ``TypeError``/``ValueError`` from a widget's value conversion (a front end
    sending ``"abc"`` to a Stepper) is bad input; the same exception raised
    inside the app's own ``on_press`` is a bug in the app and needs a traceback.
    """
    tb = error.__traceback__
    while tb is not None:
        filename = tb.tb_frame.f_code.co_filename
        if filename and not filename.startswith("<"):
            resolved = str(Path(filename).resolve())
            if not resolved.startswith(_PACKAGE_DIR) and not resolved.startswith(_STDLIB_DIRS):
                return True
        tb = tb.tb_next
    return False


def _weak_language_listener(app: App) -> Callable[[str], None]:
    """A translations listener that does not keep ``app`` alive."""
    ref = weakref.ref(app)

    def listener(language: str) -> None:
        target = ref()
        if target is not None:
            target._on_language_change(language)

    return listener


class _WidgetScreen(Screen):
    """A retained widget tree hosted by a normal screen and navigator."""

    def __init__(self, widget: Widget, title: str) -> None:
        if widget.parent is not None or widget.screen is not None:
            raise ValueError("the root widget is already attached to a container or screen")
        super().__init__(title)
        self._widget = widget

    def build(self) -> Widget:
        """The single widget this screen shows."""
        return self._widget

    def on_unmount(self) -> None:
        """Detach the widget tree when the screen goes away."""
        self._detach_tree()


def _remote_image_sources(tree: dict[str, Any]) -> list[str]:
    """Image sources the Android renderer cannot load (A19)."""
    found: list[str] = []
    stack: list[Any] = [tree]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if node.get("type") == "Image":
                props = node.get("props")
                source = str(props.get("source", "")) if isinstance(props, dict) else ""
                if source.startswith(("http://", "https://", "data:")):
                    found.append(source)
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return found
