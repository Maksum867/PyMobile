"""The application object.

:class:`App` is the single entry point an application author touches. It wires
together the platform bridge, the feature APIs, the event bus and navigation —
but it owns none of their logic, so each part stays independently testable.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import sysconfig
import threading
import weakref
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any, overload

from ..errors import PyMobileError
from ..log import configure, get_logger
from .api.app_settings import AppSettings
from .api.audio import AudioPlayer, AudioRecorder
from .api.background_tasks import BackgroundTasks
from .api.biometrics import Biometrics
from .api.ble import BleManager
from .api.calendar import CalendarService
from .api.camera import Camera
from .api.connectivity import Connectivity
from .api.contacts import Contacts
from .api.deep_links import DeepLinks
from .api.device_info import DeviceInfo
from .api.foreground_service import ForegroundService
from .api.iap import InAppPurchases
from .api.location import LocationService
from .api.maps import Maps
from .api.nfc import NfcManager
from .api.notifications import Notifications
from .api.permissions import Permission, PermissionManager
from .api.push import PushNotifications
from .api.sensors import Sensors
from .api.share import Share
from .api.storage import Storage, default_storage_path
from .api.vibration import Vibration
from .bridge import Bridge, PickedFile, get_bridge, pick_filters
from .dispatcher import UiDispatcher
from .events import Event, EventBus, Subscription
from .i18n import translations
from .jobs import JobHandle, JobManager
from .net.http import HttpClient
from .platform import current_platform
from .plugins import plugins as _plugin_registry
from .scheduler import Scheduler, TimerHandle
from .telemetry import AnrReport, AnrWatchdog, CrashReporter, TransportFn
from .ui.registry import unknown_types
from .ui.screen import Navigator, Screen, ScreenT
from .ui.snackbar import DEFAULT_ACTION_DURATION, DEFAULT_DURATION, SNACKBAR_ID, Snackbar
from .ui.theme import Theme
from .ui.widget import Widget

#: Event kind the device bridge uses to wake the event loop for UI calls.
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

__all__ = ["App"]

#: Screen transitions the Android renderer can play. ``fade`` cross-dissolves,
#: ``fade_through`` fades out then in (Material's change of context), ``slide``
#: moves horizontally, ``slide_up`` rises from the bottom, ``scale`` grows the
#: incoming screen. Anything unknown falls back to a fade on the device.
SCREEN_TRANSITIONS = (
    "none",
    "fade",
    "fade_through",
    "slide",
    "slide_up",
    "slide_down",
    "scale",
)

_log = get_logger("app")


def _noop() -> None:
    return None


#: The application started most recently, or None. Developer tooling (the
#: interactive preview, the reloader) needs a handle on the running app
#: without dictating where the author keeps theirs.
_current: App | None = None

#: Guards ``_current``. ``run()`` publishes an app, ``stop()`` withdraws it *only
#: if it is still the published one* (a check followed by a write), and worker
#: threads read it: without one lock around all three, a ``stop()`` racing a
#: ``run()`` could withdraw the app that had just been published.
_current_lock = threading.Lock()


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


class App:
    """Root object of a PyMobile application.

    Example::

        app = App("Demo")
        app.run(HomeScreen())

    A custom light ``theme`` gets a derived dark counterpart for
    ``set_theme("dark")``. Pass ``dark_theme=Theme("dark", ...)`` to use a
    hand-tuned counterpart instead. The theme name determines whether a Theme
    is light or dark, as described by :attr:`Theme.is_dark`.
    """

    #: Event kinds the platform sends that are *not* widget interactions. They
    #: are module constants (``app.WAKE_EVENT``) and used to be reachable only
    #: through that name; a front end written elsewhere — the SwiftUI host, for
    #: one — could not spell them from the public API and had to hard-code the
    #: strings. Exposed here so both read from one place.
    WAKE_EVENT = WAKE_EVENT
    LIFECYCLE_EVENT = LIFECYCLE_EVENT

    def __init__(
        self,
        name: str = "PyMobile App",
        *,
        bridge: Bridge | None = None,
        base_url: str = "",
        log_level: str = "info",
        auto_render: bool = True,
        storage_path: str | None = None,
        theme: str | Theme | None = None,
        dark_theme: Theme | None = None,
        version: str = "",
        package: str = "",
        log_file: str | None = None,
        transition: str | None = "fade",
        transition_duration_ms: int = 220,
        follow_system_theme: bool = False,
    ) -> None:
        if dark_theme is not None and not isinstance(dark_theme, Theme):
            raise TypeError("dark_theme must be a Theme")
        if dark_theme is not None and not dark_theme.is_dark:
            raise ValueError("dark_theme must be named 'dark' so renderers recognize it")
        if isinstance(theme, Theme) and theme.is_dark and dark_theme is not None:
            raise ValueError("pass a dark theme as either theme or dark_theme, not both")
        if transition not in (None, *SCREEN_TRANSITIONS):
            raise ValueError("transition must be one of: " + ", ".join(SCREEN_TRANSITIONS))
        if (
            isinstance(transition_duration_ms, bool)
            or not isinstance(transition_duration_ms, int)
            or not 0 <= transition_duration_ms <= 2000
        ):
            raise ValueError("transition_duration_ms must be an int from 0 to 2000")
        self.name = name
        #: Switch between the light palette and its dark counterpart when the
        #: system does. On Android that used to be invisible: ``uiMode`` is in
        #: ``configChanges``, so the activity survives the switch and nothing
        #: told Python. Default off keeps the palette the app chose.
        self.follow_system_theme = bool(follow_system_theme)
        self._system_dark: bool | None = None
        self.transition = "none" if transition is None else transition
        self.transition_duration_ms = transition_duration_ms
        self.version = version or "0.1.0"
        self.package = package or _package_from_project() or "org.pymobile.app"
        self.bridge: Bridge = bridge or get_bridge()
        self.events = EventBus()
        #: Thread-safe hand-off for state changes produced by jobs/HTTP/timers.
        self.dispatcher = UiDispatcher()
        self.navigator = Navigator(self, on_change=self._on_screen_change)
        self.notifications = Notifications(self.bridge, channel_name=name)
        #: Share sheet + clipboard (``app.share(...)``, ``app.copy(...)``).
        self.social = Share(self.bridge)
        self.vibration = Vibration(self.bridge)
        self.permissions = PermissionManager(self.bridge)
        self.push_notifications = PushNotifications(self.bridge)
        self.camera = Camera(self.bridge)
        self.location = LocationService(self.bridge)
        self.biometrics = Biometrics(self.bridge)
        self.foreground_service = ForegroundService(self.bridge)
        self.ble = BleManager(self.bridge)
        self.nfc = NfcManager(self.bridge)
        self.maps = Maps(self.bridge)
        self.iap = InAppPurchases(self.bridge)
        self.deep_links = DeepLinks(self.bridge)
        self.contacts = Contacts(self.bridge)
        self.sensors = Sensors(self.bridge)
        self.connectivity = Connectivity(self.bridge)
        self.device_info = DeviceInfo(self.bridge)
        self.calendar = CalendarService(self.bridge)
        self.background_tasks = BackgroundTasks(self.bridge)
        self.app_settings = AppSettings(self.bridge)
        self.http = HttpClient(base_url=base_url, deliver=self._deliver)
        # A script/test that builds its own App(...) without
        # ``storage_path`` must not clobber the real app's data on disk.
        # When pytest (or unittest) is running and the caller did not point at
        # a store explicitly, sandbox the storage under a temp directory and
        # emit a one-time warning so the developer knows where the data went.
        if storage_path is None:
            storage_path = _sandboxed_storage_for_tests(self.package)
        self.storage: Storage = (
            Storage(storage_path)
            if storage_path is not None
            else Storage(_app_store_path(self.package))
        )
        crash_dir = Path(self.storage.path).parent / "crash_queue"
        self.crash_reporter = CrashReporter(
            release=self.version,
            platform_name="android" if current_platform().value == "android" else "python",
            queue_dir=crash_dir,
            default_tags={"app": self.name, "package": self.package},
        )
        self._anr_watchdog: AnrWatchdog | None = None
        self._hot_reload_client: Any = None
        self._light_theme = Theme.light()
        self._dark_theme = dark_theme or Theme.dark()
        self._derive_dark_theme = dark_theme is None
        if isinstance(theme, Theme):
            self._register_theme(theme)
        self._theme = self._resolve_theme(theme)
        self._scheduler = Scheduler()
        self.jobs = JobManager(deliver=self._deliver)
        self._log_level = log_level
        self._log_file = log_file
        self._running = False
        self._ever_started = False
        #: True once stop() ran; stop() releases resources for good, so such an
        #: app cannot be started again (see run()).
        self._stopped = False
        #: Widget state read from the store, waiting for the widgets to exist.
        self._restore_pending: dict[str, Any] = {}
        #: Screen class names matching ``_restore_pending`` stack indices.
        self._restore_screen_types: dict[str, str] = {}
        #: Last reported device orientation (``"portrait"`` or ``"landscape"``).
        self._orientation: str | None = None
        #: True between a ``__lifecycle__``/stop and the next resume: the window
        #: is gone, the interpreter is not.
        self._window_stopped = False
        #: Bumped every time a different screen is shown. Widget ids are
        #: qualified with it on the way out and checked on the way in, so an
        #: event that was queued by the previous screen cannot act on a widget
        #: of the current one.
        self._generation = 0
        #: Metadata for the next native screen swap; consumed by one render only.
        self._pending_navigation: dict[str, Any] | None = None
        self._last_visible_screen: Screen | None = None
        self._last_root_screen: Screen | None = None
        self._last_visible_depth = 0
        self.auto_render = auto_render
        self._render_scheduled = False
        self._render_depth = 0
        self._render_lock = threading.RLock()
        #: True while a frame is being serialised; a re-entrant render() request
        #: is deferred instead of recursing into build() (see render()).
        self._rendering = False
        self._warned_render_loop = False
        #: Widget types already reported as having no native renderer.
        self._warned_unknown_types: set[str] = set()
        self._warned_remote_images: set[str] = set()
        # Screens popped during a UI dispatch land here so their
        # ``_app`` reference can be cleared after the handler returns (see
        # Navigator._discard / Screen.app).
        self._in_ui_dispatch = 0
        self._detach_queue: list[Any] = []
        #: Serialises everything that touches widget state outside the device
        #: UI thread: event handlers, dispatched callbacks and rendering.
        self._ui_lock = threading.RLock()
        #: Thread running the device event loop (None on desktop / previews).
        self._loop_thread: int | None = None
        self._ui_calls: list[Callable[[], None]] = []
        self._ui_calls_lock = threading.Lock()
        self._wake_pending = False
        # Rebuild the visible screen when the language changes: t() is called
        # inside build(), so the old text is already baked into the widgets.
        # Subscribed in run() — an App that never runs has nothing to rebuild,
        # and 50 test apps used to leave 54 listeners on the global catalogue.
        self._unsubscribe_language: Callable[[], None] = _noop
        # A screen that was covered by another one used to keep the tree it
        # built when it was opened, so popping back showed a stale list. The
        # listener is installed for the whole life of the app (not only in
        # run()) so tests that drive the navigator by hand see the same
        # behaviour; stop() clears the bus with everything else.
        self.events.on(DATA_CHANGED, self._on_data_changed, internal=True)
        #: The snackbar on screen, if any (see snackbar()).
        self._snackbar: Snackbar | None = None
        self._snackbar_serial = 0

    @staticmethod
    def current() -> App | None:
        """The application currently running in this process, if any.

        Safe to call from any thread, a ``run_job`` worker included: publishing
        and withdrawing the app are atomic with this read. Read it **once** and
        keep the reference — ``App.current().x`` twice may see the app stop in
        between — and treat ``None`` as "the app is gone"::

            def worker():
                app = App.current()
                if app is None:
                    return
                app.notify("Done")

        An app that is shutting down (its screens' ``on_unmount`` hooks are
        running) is still returned until ``stop()`` has finished; check
        :attr:`running` when that matters. Inside a screen, ``self.app`` is the
        better handle: it does not depend on a process-wide global.
        """
        with _current_lock:
            return _current

    # -- properties --------------------------------------------------------
    @property
    def platform(self) -> str:
        """Name of the runtime platform (``"android"`` or ``"desktop"``)."""
        return str(current_platform())

    @property
    def running(self) -> bool:
        """Whether :meth:`run` has been called and :meth:`stop` has not."""
        return self._running

    @property
    def screen(self) -> Screen | None:
        """The currently visible screen."""
        return self.navigator.current

    @property
    def theme(self) -> Theme:
        """The active application theme."""
        return self._theme

    @property
    def info(self) -> dict[str, str]:
        """Application metadata: name, version, package, platform."""
        return {
            "name": self.name,
            "version": self.version,
            "package": self.package,
            "platform": self.platform,
        }

    @property
    def system_is_dark(self) -> bool | None:
        """The system's light/dark choice, or ``None`` before Android says."""
        return self._system_dark

    @property
    def orientation(self) -> str | None:
        """Last reported window orientation (``"portrait"`` / ``"landscape"``), or ``None``."""
        return self._orientation

    def _apply_system_theme(self, dark: bool) -> None:
        """Follow the system palette, if the app asked to."""
        target = "dark" if dark else "light"
        if self._theme.name == target:
            return
        try:
            self.set_theme(target)
        except (KeyError, ValueError):
            # No counterpart registered: the app's own palette stays.
            _log.debug("no %s palette registered; keeping %s", target, self._theme.name)

    def set_theme(self, theme: str | Theme) -> None:
        """Switch to a registered light/dark palette or install a Theme and redraw.

        A light Theme is retained when switching to dark; unless a dark Theme
        was supplied explicitly, its dark counterpart is derived automatically.
        A Theme named ``dark`` registers an explicit dark counterpart.
        """
        if isinstance(theme, Theme):
            self._register_theme(theme)
        resolved = self._resolve_theme(theme)
        if resolved.name == self._theme.name and resolved._colors == self._theme._colors:
            return
        self._theme = resolved
        self.events.emit("app:theme", source=resolved.name)
        self._refresh_screens()

    def _register_theme(self, theme: Theme) -> None:
        if theme.is_dark:
            self._dark_theme = theme
            self._derive_dark_theme = False
        else:
            self._light_theme = theme
            if self._derive_dark_theme:
                # Preserve the built-in pair only for the built-in light
                # palette, including the absence of extra application colours.
                builtin = Theme.light()
                self._dark_theme = (
                    Theme.dark()
                    if theme.name == builtin.name and theme._colors == builtin._colors
                    else Theme.dark_from(theme)
                )

    def _resolve_theme(self, theme: str | Theme | None) -> Theme:
        """Turn a name/Theme/None into the app's selected palette."""
        if theme is None:
            return self._light_theme
        if isinstance(theme, Theme):
            return theme
        lowered = theme.strip().lower()
        if lowered in ("dark", "dark_mode"):
            return self._dark_theme
        if lowered in ("light", "light_mode", ""):
            return self._light_theme
        raise ValueError(f"unknown theme {theme!r}; use 'light', 'dark' or a Theme object")

    # -- lifecycle ---------------------------------------------------------
    def run(self, screen: Screen | Widget) -> None:
        """Start with a Screen or a retained widget tree as the initial view.

        A widget is wrapped in an ordinary Screen. Its existing instances are
        reused on refresh; use a Screen subclass for custom lifecycle hooks or
        a tree that must be rebuilt from application data.

        On a device this blocks in the UI event loop until the activity is
        destroyed; on a desktop it returns once the first screen is rendered,
        which keeps previews and tests non-blocking.
        """
        global _current
        if self._stopped:
            # stop() shuts the dispatcher, the job manager and the event
            # subscriptions down for good. Running again used to work just
            # enough to look alive: navigation and timers fine, the first
            # run_job() raising "JobManager has been shut down".
            #
            # The same finality now applies to stop() *before* the first run:
            # repeat_job() created a live worker, stop() skipped
            # jobs.shutdown() (it returned early) and the app was neither
            # running nor cleaned up.
            raise PyMobileError(
                "The application has already been stopped",
                hint=(
                    "stop() releases the job manager, the dispatcher and every event "
                    "subscription; create a new App if the application should run again."
                ),
            )
        if isinstance(screen, Widget):
            screen = _WidgetScreen(screen, self.name)
        configure(self._log_level, log_file=self._log_file)
        _log.info("starting %s on %s (bridge=%s)", self.name, self.platform, self.bridge.name)
        self._running = True
        self._ever_started = True
        with _current_lock:
            _current = self
        self._unsubscribe_language()
        unsubscribe = translations.subscribe(_weak_language_listener(self))
        self._unsubscribe_language = unsubscribe
        # An app that is dropped without stop() must not stay subscribed.
        weakref.finalize(self, unsubscribe)
        _plugin_registry.activate_all(self)
        _plugin_registry.on_app_start(self)
        self.events.emit("app:start", source=self.name)
        # Load saved widget state before the first build so a relaunch after
        # process death renders restored values on its very first frame.
        self._load_saved_state()
        root_snapshot = self._restore_pending.get("0")
        if screen._root is None and isinstance(root_snapshot, dict):
            self._restore_pending.pop("0", None)
            self._restore_screen_types.pop("0", None)
            screen._pending_restore = dict(root_snapshot)
        self.navigator.reset(screen)
        # Cover the case where ``screen.root`` was already built before run().
        if self._apply_saved_state():
            self.schedule_render()

        if hasattr(self.bridge, "next_event"):
            self._event_loop()

    # -- window lifecycle --------------------------------------------------
    def save_state(self) -> None:
        """Write the state that must survive the window being destroyed.

        Called automatically when the platform reports that the Activity is
        going away and the app stays in memory; call it in ``Screen.on_stop``
        for the application's own data. Two things happen:

        * every screen on the navigator stack gets ``on_stop()`` once, so a
          screen can pause a timer or stash a draft;
        * the widget state the framework tracks — a field's text, a switch's
          position, a dropdown's choice — is written to the app store under
          ``__ui_state__``, keyed by widget id.

        The write goes through :class:`~pymobile.core.api.storage.Storage`, so
        it is a normal, atomic store write, and it is a no-op when ``storage``
        was never touched and nothing is tracked.
        """
        self._persist_widget_state()
        for screen in self.navigator.stack:
            try:
                screen.on_stop()
            except Exception:
                _log.exception("Screen.on_stop failed for %r", screen)

    def _persist_widget_state(self) -> None:
        """Persist tracked widget state, or clear stale entries when emptied."""
        tracked = self._tracked_widget_state()
        if tracked:
            screen_types = {
                str(index): type(screen).__name__
                for index, screen in enumerate(self.navigator.stack)
                if str(index) in tracked
            }
            try:
                ui_store = self._ui_state_store()
                ui_store.set("state", tracked)
                ui_store.set("screens", screen_types)
            except Exception:  # a full disk must not take the window down
                _log.exception("could not save the widget state")
            return
        # Never create a store file when there is nothing to persist, but do
        # remove a previously saved snapshot if the user cleared all fields.
        if not Path(self.storage.path).exists():
            return
        try:
            ui_store = self._ui_state_store()
            if "state" in ui_store:
                ui_store.delete("state")
            if "screens" in ui_store:
                ui_store.delete("screens")
        except Exception:
            _log.exception("could not clear stale widget state")

    def _ui_state_store(self) -> Storage:
        """A namespaced view of the app store for the framework's own state.

        ``pymobile`` as the namespace keeps ``__ui_state__`` out of the app's
        own keys, so iterating ``app.storage`` never shows framework bookkeeping.
        """
        return Storage(self.storage.path, namespace="pymobile")

    def _tracked_widget_state(self) -> dict[str, Any]:
        """Widget values worth restoring, by the screen that holds them.

        The same snapshot a rebuild uses (:meth:`Screen._snapshot_state`), so
        a field keeps what the user typed across a window being destroyed for
        exactly the reasons it keeps it across ``Screen.rebuild()`` — one code
        path, one set of widget ``capture_state`` implementations.
        """
        state: dict[str, Any] = {}
        for index, screen in enumerate(self.navigator.stack):
            try:
                snapshot = screen._snapshot_state()
            except Exception:  # a screen that never built anything
                continue
            if snapshot:
                state[str(index)] = snapshot
        return state

    def _load_saved_state(self) -> bool:
        """Read saved widget state from disk into ``_restore_pending``."""
        if not Path(self.storage.path).exists():
            return False
        try:
            ui_store = self._ui_state_store()
            stored = ui_store.get("state", None)
            screen_types = ui_store.get("screens", None)
        except Exception:
            _log.exception("could not read the saved widget state")
            return False
        if not isinstance(stored, dict):
            return False
        self._restore_pending = dict(stored)
        self._restore_screen_types = (
            {str(k): str(v) for k, v in screen_types.items()}
            if isinstance(screen_types, dict)
            else {}
        )
        return bool(self._restore_pending)

    def restore_state(self) -> None:
        """Apply what :meth:`save_state` wrote, before the first frame.

        Widgets created with an id the store knows get their value back after
        the screen is built, so a relaunch after the window was destroyed
        shows the half-typed form rather than an empty one.
        """
        if not self._load_saved_state():
            return
        if self._apply_saved_state():
            self.schedule_render()

    def _apply_saved_state(self) -> bool:
        """Apply any pending snapshot entries matching currently stacked screens.

        Entries for deeper stack positions (``index >= len(stack)``) stay
        pending so pushing back into the saved flow after process restoration
        still restores those screens; branching to a different screen class at
        ``index >= 1`` discards stale entries at and above that depth.
        """
        pending = self._restore_pending
        if not pending:
            return False
        applied = False
        for index, screen in enumerate(self.navigator.stack):
            key = str(index)
            if key not in pending:
                continue
            expected_type = self._restore_screen_types.get(key)
            if index >= 1 and expected_type is not None and expected_type != type(screen).__name__:
                # User navigated down a different screen branch: drop stale
                # snapshots at this depth and deeper.
                for stale_key in [k for k in list(pending) if k.isdigit() and int(k) >= index]:
                    pending.pop(stale_key, None)
                    self._restore_screen_types.pop(stale_key, None)
                break
            snapshot = pending.pop(key, None)
            self._restore_screen_types.pop(key, None)
            if not isinstance(snapshot, dict) or not snapshot:
                continue
            try:
                if screen._root is None:
                    merged = dict(screen._pending_restore) if screen._pending_restore else {}
                    merged.update(snapshot)
                    screen._pending_restore = merged
                else:
                    screen._restore_state(snapshot)
                applied = True
            except Exception:
                _log.exception("could not restore the state of %r", screen)
        return applied

    def _lifecycle(self, phase: str) -> None:
        """Handle ``__lifecycle__``: the window left, saved, or resumed."""
        if phase == "save_state":
            # Pre-API-28 onSaveInstanceState runs before onStop: persist
            # tracked widget values without stopping input or duplicating
            # Screen.on_stop().
            self._persist_widget_state()
            return
        if phase in ("stop", "destroy"):
            if self._window_stopped:
                # Duplicate stop (e.g. onStop followed by onDestroy): refresh
                # widget snapshot silently without firing on_stop() twice.
                self._persist_widget_state()
                return
            _log.info("window stopped; saving state (Python keeps running)")
            self.save_state()
            self._window_stopped = True
            return
        if phase == "resume":
            was_stopped = self._window_stopped
            _log.info("window resumed on the live interpreter")
            self._window_stopped = False
            self._apply_saved_state()
            if was_stopped:
                for screen in self.navigator.stack:
                    try:
                        screen.on_start()
                    except Exception:
                        _log.exception("Screen.on_start failed for %r", screen)
            # A visible window needs a frame: the tree may have been patched
            # while nothing was drawn, or a recreated Activity needs its first
            # frame painted.
            current = self.navigator.current
            if current is not None:
                try:
                    current.refresh()
                except Exception:
                    _log.exception("could not redraw after resume")

    def _event_loop(self) -> None:
        """Dispatch UI events until the platform asks us to stop.

        Widgets are looked up by id in the current screen, so a callback always
        acts on the widget the user actually touched.
        """
        next_event = self.bridge.next_event  # type: ignore[attr-defined]
        _log.info("entering the UI event loop")
        self._loop_thread = threading.get_ident()
        try:
            while self._running:
                event = next_event(-1)
                if event is None:
                    break
                widget_id, kind, value = event
                try:
                    if kind == WAKE_EVENT:
                        self._run_ui_calls()
                    elif kind == LIFECYCLE_EVENT:
                        self._lifecycle(value)
                    else:
                        self.handle_ui_event(widget_id, kind, value)
                except Exception:
                    _log.exception("error handling %s on %s", kind, widget_id)
        finally:
            self._loop_thread = None
            # The loop ends when the platform tears the activity down (or a
            # preview window closes). The app then *is* over: leaving
            # ``running`` True kept App.current() pointing at a dead app whose
            # screens were never unmounted and whose subscriptions never
            # released. Desktop bridges without next_event() never reach this
            # method, so previews are unaffected.
            if self._running:
                _log.info("event loop finished; shutting the application down")
                try:
                    self.stop()
                except Exception:
                    _log.exception("cleanup after the event loop failed")
        _log.info("event loop finished")

    # -- running code on the UI thread ------------------------------------
    def _call_on_ui(self, function: Callable[[], None]) -> None:
        """Run ``function`` where the UI state lives, from any thread.

        * device: on the event-loop thread — a background thread wakes the loop
          through the bridge and the call runs between two UI events;
        * Tk preview: on the Tk thread (``bridge.call_soon``);
        * anywhere else (tests, the browser preview, whose HTTP handlers run on
          several threads): right here, under the UI lock that event handlers
          and rendering also hold, so it never interleaves with them.
        """
        if self._loop_thread is not None:
            if threading.get_ident() == self._loop_thread:
                function()
                return
            wake = getattr(self.bridge, "wake", None)
            if callable(wake):
                with self._ui_calls_lock:
                    self._ui_calls.append(function)
                    first = not self._wake_pending
                    self._wake_pending = True
                if first:
                    wake()
                return
        call_soon = getattr(self.bridge, "call_soon", None)
        if callable(call_soon) and call_soon(lambda: self._locked(function)):
            return
        self._locked(function)

    def _locked(self, function: Callable[[], None]) -> None:
        with self._ui_lock:
            function()

    def _run_ui_calls(self) -> None:
        """Run the calls queued by background threads (device event loop)."""
        with self._ui_calls_lock:
            calls = self._ui_calls
            self._ui_calls = []
            self._wake_pending = False
        for call in calls:
            try:
                self._locked(call)
            except Exception:
                _log.exception("error in a call scheduled on the UI thread")

    def handle_ui_event(self, widget_id: str, kind: str, value: str) -> None:
        """Apply one UI interaction and draw a single frame for it.

        Every front end — the device event loop, the Tk window, the browser
        preview — funnels through here, so the batching lives inside rather
        than being something each caller has to remember to wrap.
        """
        # Track UI-event depth so Navigator._discard can defer clearing
        # a popped screen's ``_app`` until the current handler returns. Then
        # code like ``self.app.pop(); self.app.theme`` still works.
        if self._stopped:
            _log.debug("ignoring %s on %s: the application has stopped", kind, widget_id)
            return
        if self._window_stopped and kind not in _BACKGROUND_ALLOWED_EVENTS:
            # The window is gone but the interpreter is not: a tap that arrives
            # behind the stop belongs to whatever the user is looking at now.
            # Dropping it here covers every front end; the device also refuses
            # to queue one, which is the cheaper of the two.
            _log.debug("ignoring %s on %s: the window is stopped", kind, widget_id)
            return
        self._in_ui_dispatch += 1
        try:
            with self._ui_lock, self.batch():
                self._handle_ui_event(widget_id, kind, value)
        finally:
            self._in_ui_dispatch -= 1
            self._flush_detach_queue()

    def _handle_ui_event(self, widget_id: str, kind: str, value: str) -> None:
        """Apply one UI event to the widget it belongs to."""
        resolved = self._resolve_wire_id(widget_id)
        if resolved is None:
            return
        widget_id = resolved
        if kind == "back":
            if self.navigator.depth > 1:
                self.pop()
            else:
                self._finish_or_stop()
            return
        if widget_id == SNACKBAR_ID:
            self._snackbar_event(kind, value)
            return
        if kind == "locale":
            # The system language changed while the app was running (the
            # activity is no longer recreated for it). Apps that follow the
            # device language react with: app.on("app:locale", ...).
            self.events.emit("app:locale", source=value)
            return
        if kind == "orientation":
            # Screen rotated / split-screen changed while the activity survived
            # (orientation|screenSize are in configChanges). Widget state stays
            # intact; apps with orientation-specific layouts listen on
            # "app:orientation".
            orient = str(value).strip().lower()
            if orient in ("portrait", "landscape") and orient != self._orientation:
                self._orientation = orient
                self.events.emit("app:orientation", source=orient)
            return
        if kind == "insets":
            # The keyboard opened or closed (the window handles the system bars
            # itself). Apps that want to react — scroll to the field being
            # typed into, hide a bottom bar — listen on "app:insets".
            try:
                height = int(str(value).strip() or "0")
            except ValueError:
                height = 0
            # ``source`` is typed as str on the bus; the height travels as a
            # string and listeners can int() it, or read ``event.value``.
            self.events.emit("app:insets", source=str(height))
            return
        if kind == "theme":
            # The system switched light/dark. ``uiMode`` is in configChanges, so
            # the activity survives and this event is the only thing that tells
            # Python; an app that picks its palette by hand listens on
            # "app:system-theme", one that set ``follow_system_theme`` switches
            # by itself.
            dark = str(value).strip().lower() == "dark"
            self._system_dark = dark
            if self.follow_system_theme:
                self._apply_system_theme(dark)
            self.events.emit("app:system-theme", source="dark" if dark else "light")
            return
        if kind == "fcm_token":
            token = self.push_notifications._deliver_token(value)
            self.events.emit("push:token", source=token)
            return
        if kind == "fcm_message":
            msg = self.push_notifications._deliver_message(value)
            self.events.emit("push:message", source=msg.message_id or msg.title)
            return
        if kind == "location":
            if value.strip():
                fix = self.location._deliver_update(value)
                self.events.emit("location:update", source=f"{fix.latitude},{fix.longitude}")
            return
        if kind == "ble_scan":
            if value.strip():
                dev = self.ble._deliver_scan_result(value)
                self.events.emit("ble:device", source=dev.address)
            return
        if kind == "nfc_tag":
            if value.strip():
                tag = self.nfc._deliver_tag(value)
                self.events.emit("nfc:tag", source=tag.tag_id)
            return
        if kind == "deep_link":
            if value.strip():
                link = self.deep_links._deliver_link(value)
                self.events.emit("app:deep_link", source=link.url)
            return
        if kind == "sensor":
            if value.strip():
                reading = self.sensors._deliver_reading(value)
                self.events.emit("sensor:reading", source=reading.sensor.value)
            return
        if kind == "connectivity":
            if value.strip():
                status = self.connectivity._deliver_change(value)
                self.events.emit("connectivity:change", source=status.connection_type.value)
            return
        if kind == "background_task":
            if value.strip():
                task_ev = self.background_tasks._deliver_event(value)
                self.events.emit("app:background_task", source=task_ev.task_id)
            return
        if kind == "anr":
            import json as _json

            try:
                data = _json.loads(value) if value.strip() else {}
            except ValueError:
                data = {}
            report = AnrReport(
                duration_ms=int(data.get("duration_ms") or 5000),
                main_thread_stack=[],
                all_threads=[],
                source=str(data.get("source") or "android-looper"),
            )
            self.crash_reporter.capture_anr(report)
            self.events.emit("app:anr", source=str(report.duration_ms))
            return
        if kind == "native_crash":
            import json as _json

            try:
                data = _json.loads(value) if value.strip() else {}
            except ValueError:
                data = {}
            crash_msg = f"{data.get('type', 'NativeCrash')}: {data.get('message', value)}"
            self.crash_reporter.capture_message(
                crash_msg,
                level="fatal",
                tags={"thread": str(data.get("thread") or "main"), "native": "true"},
            )
            self.events.emit("app:native_crash", source=crash_msg)
            return

        screen = self.navigator.current
        if screen is None:
            return
        widget = screen.find(widget_id)
        if widget is None:
            _log.debug("event for unknown widget %r", widget_id)
            return

        _log.debug(
            "ui event %s on %s (type=%s) value=%r", kind, widget_id, type(widget).__name__, value
        )

        if kind in _INTERACTIVE_EVENT_KINDS:
            # A disabled widget does not react — including to an event that was
            # queued while it was still enabled, and to a front end that does
            # not honour `enabled` itself (the browser preview). Programmatic
            # changes (widget.value = ...) stay allowed.
            if not getattr(widget, "enabled", True):
                _log.debug("ignoring %s for the disabled %s", kind, widget_id)
                return
            # Composite widgets (Form, TabView, Card ...) mark themselves with
            # ``_gates_events``: disabling them disables everything inside.
            ancestor = widget.parent
            while ancestor is not None:
                if getattr(ancestor, "_gates_events", False) and not ancestor.enabled:
                    return
                ancestor = ancestor.parent

        # A handler that raises must not take the application down with it, and
        # a malformed value from a front end (Stepper ← "abc") must not either.
        # Event-bus handlers and timer callbacks are already protected this way;
        # widget callbacks now match, so the contract holds everywhere.
        try:
            if kind == "press" and hasattr(widget, "press"):
                widget.press()
            elif kind == "long_press" and hasattr(widget, "long_press"):
                widget.long_press()
            elif kind == "select" and hasattr(widget, "_ui_select"):
                widget._ui_select(value)
            elif kind == "change" and hasattr(widget, "_ui_set_value"):
                widget._ui_set_value(value)
            elif kind == "change" and hasattr(widget, "set_value"):
                widget.set_value(value)
            elif kind == "dismiss" and hasattr(widget, "dismiss"):
                widget.dismiss()
            elif kind == "toggle" and hasattr(widget, "set_checked"):
                widget.set_checked(value == "true")
            elif kind == "increment" and hasattr(widget, "increment"):
                widget.increment()
            elif kind == "decrement" and hasattr(widget, "decrement"):
                widget.decrement()
            elif kind == "submit" and hasattr(widget, "submit"):
                # The keyboard's action key (Enter, "Go", "Done"). TextInput.submit
                # takes no value: the field already holds what was typed.
                widget.submit()
            elif kind == "search" and hasattr(widget, "submit"):
                widget.submit()
            elif kind == "load_more" and hasattr(widget, "_ui_load_more"):
                widget._ui_load_more(value)
            elif kind == "swipe" and hasattr(widget, "_ui_swipe"):
                widget._ui_swipe(value)
            elif kind == "refresh" and hasattr(widget, "_ui_refresh"):
                widget._ui_refresh(value)
        except (TypeError, ValueError) as exc:
            if _raised_by_user_code(exc):
                # A bug in the app's handler, not bad input: it used to be
                # reported as "value '' is not valid for a Button" without a
                # traceback, which sent people looking in the wrong place.
                _log.exception(
                    "the %s handler of %s (%s) raised", kind, widget_id, type(widget).__name__
                )
            else:
                _log.warning(
                    "ignoring %s event for %s: value %r is not valid for a %s (%s)",
                    kind,
                    widget_id,
                    value,
                    type(widget).__name__,
                    exc,
                )
        except Exception:
            _log.exception(
                "the %s handler of %s (%s) raised", kind, widget_id, type(widget).__name__
            )
        self.events.emit(f"ui:{kind}", source=widget_id, value=value)

    def _flush_detach_queue(self) -> None:
        """Null out the ``_app`` reference of screens popped during dispatch.

        Runs at the end of :meth:`handle_ui_event` once the outermost handler
        has returned.
        """
        import contextlib

        if self._in_ui_dispatch:
            return  # a nested dispatch is still running
        while self._detach_queue:
            screen = self._detach_queue.pop()
            with contextlib.suppress(Exception):  # pragma: no cover - defensive
                screen._app = None  # type: ignore[attr-defined]

    def _finish_or_stop(self) -> None:
        """Handle the root hardware-back button.

        On device this asks the platform to finish the Activity — previously
        only the app stopped while the window stayed on screen, which looked
        like a freeze. Preview bridges keep stopping the app as before.
        """
        finish = getattr(self.bridge, "finish_app", None)
        if callable(finish):
            try:
                if finish():
                    return
            except Exception:
                _log.exception("finish_app failed")
        self.stop()

    # -- secrets -----------------------------------------------------------
    def save_secret(self, name: str, value: str) -> bool:
        """Store ``value`` behind the platform keystore (Android) or in memory.

        A ``Storage`` file is plain JSON: an API token written there sits in the
        app's data directory in the clear, inside every backup. This keeps it
        encrypted with a key the Android keystore holds, so only this app on
        this device can read it back.
        """
        if not isinstance(name, str) or not name.strip():
            raise ValueError("secret name must be a non-empty string")
        if not isinstance(value, str):
            raise TypeError("secret value must be a string")
        return bool(self.bridge.store_secret(name, value))

    def load_secret(self, name: str) -> str | None:
        """The secret stored under ``name``, or ``None``."""
        if not isinstance(name, str) or not name.strip():
            raise ValueError("secret name must be a non-empty string")
        return self.bridge.load_secret(name)

    def delete_secret(self, name: str) -> bool:
        """Forget ``name``; ``False`` when it was not there."""
        if not isinstance(name, str) or not name.strip():
            raise ValueError("secret name must be a non-empty string")
        return bool(self.bridge.delete_secret(name))

    def enable_crash_reporting(
        self,
        dsn: str | None = None,
        *,
        environment: str = "production",
        anr_threshold_s: float = 5.0,
        enable_anr_watchdog: bool = True,
        install_excepthook: bool = True,
        transport: TransportFn | None = None,
    ) -> CrashReporter:
        """Configure Sentry-compatible crash reporting and optional ANR watchdog."""
        self.crash_reporter.configure(
            dsn,
            release=f"{self.package}@{self.version}",
            environment=environment,
            transport=transport,
        )
        if install_excepthook:
            self.crash_reporter.install_excepthook()
        if self._anr_watchdog is not None:
            self._anr_watchdog.stop()
            self._anr_watchdog = None
        if enable_anr_watchdog:
            self._anr_watchdog = AnrWatchdog(
                self._call_on_ui,
                threshold_s=anr_threshold_s,
                poll_interval_s=min(0.5, max(0.05, anr_threshold_s / 4.0)),
                reporter=self.crash_reporter,
            )
            self._anr_watchdog.start()
        return self.crash_reporter

    def enable_hot_reload(
        self,
        server_url: str,
        *,
        target_dir: str | Path | None = None,
        poll_interval_s: float = 0.5,
    ) -> Any:
        """Start an on-device hot reload client polling ``server_url``."""
        from .devtools import HotReloadClient

        if self._hot_reload_client is not None:
            self._hot_reload_client.stop()
        dest = Path(target_dir) if target_dir is not None else Path(self.storage.path).parent
        client = HotReloadClient(
            self,
            server_url=server_url,
            target_dir=dest,
            poll_interval_s=poll_interval_s,
        )
        client.start()
        self._hot_reload_client = client
        return client

    def stop(self) -> None:
        """Shut the app down and release subscriptions.

        Pending timers are always cancelled, even when ``run`` was never
        called, so a partially initialised app cannot leak background work.
        """
        global _current
        if self._hot_reload_client is not None:
            self._hot_reload_client.stop()
            self._hot_reload_client = None
        if self._anr_watchdog is not None:
            self._anr_watchdog.stop()
            self._anr_watchdog = None
        self.crash_reporter.uninstall_excepthook()
        self._scheduler.cancel_all()
        if self._snackbar is not None:
            self._snackbar._retire()
            self._snackbar = None
        self.dispatcher.close()
        # Always: an app that never ran can still have started repeating jobs
        # (app.repeat_job() before run()), and those used to survive stop()
        # because the early return below skipped this line.
        self.jobs.shutdown()
        # Idle keep-alive sockets: leaving them open after stop() would keep
        # the process's fds alive and confuse a restart in the same process.
        self.http.close()
        self._release_service_listeners()
        with self._ui_calls_lock:
            self._ui_calls.clear()
            self._wake_pending = False
        self._last_visible_screen = None
        self._last_root_screen = None
        self._last_visible_depth = 0
        self._pending_navigation = None
        self._restore_pending.clear()
        self._restore_screen_types.clear()
        self._window_stopped = True
        self._stopped = True
        try:
            self._unsubscribe_language()
        except Exception:  # a broken listener must not block the teardown
            _log.exception("releasing the language listener failed")
        self._unsubscribe_language = _noop
        if not self._running:
            return
        self._running = False
        try:
            self.navigator.dispose()
        except Exception:
            # Navigator.dispose() isolates per-screen hook failures; this is
            # the last safety net so a user hook can never abort stop().
            _log.exception("a screen hook failed while the app was stopping")
        finally:
            try:
                _plugin_registry.on_app_stop(self)
            finally:
                with _current_lock:
                    if _current is self:
                        _current = None
                try:
                    self.events.emit("app:stop", source=self.name)
                finally:
                    self.events.clear()
                _log.info("stopped %s", self.name)
        # Drop any deferred screen references at shutdown.
        self._in_ui_dispatch = 0
        self._flush_detach_queue()

    def _release_service_listeners(self) -> None:
        """Stop active device-service watchers and drop callback lists."""
        import contextlib

        with contextlib.suppress(Exception):
            if self.location._watchers:
                self.location.stop_watch()
        with contextlib.suppress(Exception):
            if self.sensors._callbacks:
                self.sensors.stop_all()
        with contextlib.suppress(Exception):
            if self.ble._scan_callbacks:
                self.ble.stop_scan()
        with contextlib.suppress(Exception):
            self.connectivity.stop_monitoring()
        with contextlib.suppress(Exception):
            self.deep_links._callbacks.clear()
        with contextlib.suppress(Exception):
            self.nfc.stop_listening()
        with contextlib.suppress(Exception):
            self.background_tasks._callbacks.clear()
        with contextlib.suppress(Exception):
            self.push_notifications._message_callbacks.clear()
            self.push_notifications._token_callbacks.clear()

    # -- ui ----------------------------------------------------------------
    def render(self) -> dict[str, Any] | None:
        """Serialise the visible screen and hand it to the bridge.

        Calling this by hand is no longer required — widgets schedule their own
        redraws — but it stays available for the rare case that needs a frame
        pushed out right now.

        Rendering is not re-entrant. ``render()`` reached *while a frame is
        being built* — a shell that rebuilds itself from ``build()``, or from a
        lifecycle hook running during that frame — records the request and
        returns ``None``; the frame that is already in flight is drawn again
        when it finishes. Without that, ``build()`` ran inside itself until the
        interpreter raised ``RecursionError``.

        The returned frame is exactly what the bridge receives, widget ids
        included: they are qualified with the current frame generation
        (``"3:button-1"``) so that an event coming back from a front end can be
        matched to the screen it was captured on. Use :meth:`Screen.to_dict`
        for the tree with plain ids.
        """
        with self._ui_lock:
            if self._rendering:
                with self._render_lock:
                    self._render_scheduled = True
                _log.debug("render() re-entered while a frame was being built; deferring")
                return None
            self._rendering = True
            try:
                tree = self._render_locked()
                for _ in range(_MAX_DEFERRED_FRAMES):
                    with self._render_lock:
                        if not self._render_scheduled:
                            break
                    tree = self._render_locked()
                else:
                    # Something redraws on every frame: stop, rather than spin.
                    with self._render_lock:
                        self._render_scheduled = False
                    if not self._warned_render_loop:
                        self._warned_render_loop = True
                        _log.warning(
                            "widgets changed on every frame %d times in a row; stopping "
                            "the redraw loop — a callback probably rebuilds the tree "
                            "during build()",
                            _MAX_DEFERRED_FRAMES,
                        )
                return tree
            finally:
                self._rendering = False

    def _resolve_wire_id(self, widget_id: str) -> str | None:
        """Translate a front-end widget id; ``None`` when the event is stale.

        Ids the framework sends out are qualified with the current frame
        generation (``"3:button-1"``). An id that comes back carrying an older
        generation refers to a screen that is no longer displayed — acting on
        it is how a queued tap on the menu's Open button ended up pressing the
        dialog's Delete button, both ``button-1``. An id with no token at all
        (an old front end, a unit test calling ``handle_ui_event`` by hand) is
        trusted as current, which keeps the public API and the test driver
        working as before.
        """
        match = _WIRE_ID.match(widget_id or "")
        if match is None:
            return widget_id
        generation = int(match.group("generation"))
        if generation != self._generation:
            _log.debug(
                "dropping an event for %r: it belongs to frame %d, frame %d is on screen",
                match.group("widget"),
                generation,
                self._generation,
            )
            return None
        return match.group("widget")

    def _qualify_ids(self, node: dict[str, Any]) -> None:
        """Tag every widget id in a serialised frame with its generation (in place)."""
        prefix = f"{self._generation}:"
        stack = [node]
        while stack:
            current = stack.pop()
            identifier = current.get("id")
            if isinstance(identifier, str) and identifier:
                current["id"] = prefix + identifier
            children = current.get("children")
            if isinstance(children, list):
                stack.extend(child for child in children if isinstance(child, dict))

    def _render_locked(self) -> dict[str, Any] | None:
        # Drain updates queued by background work before serialising the tree.
        # Renderer bridges own the final platform-thread hand-off.
        self.dispatcher.drain()
        screen = self.navigator.current
        if screen is None:
            return None
        # Hold the lock for the full serialise-and-render so a second thread
        # observing ``_render_scheduled`` cannot decide to render concurrently.
        # The bridge call itself is fast (JSON serialisation + a function call),
        # so the critical section stays short.
        with self._render_lock:
            self._render_scheduled = False
            tree = screen.to_dict()
            bar = self._snackbar
            if bar is not None and bar.visible:
                tree["snackbar"] = bar.to_dict()
            native_navigation = (
                self._pending_navigation if getattr(self.bridge, "native_widgets", False) else None
            )
            self._check_widget_types(tree)
            # Qualify the ids the front end will echo back (see _resolve_wire_id).
            # Kept out of ``to_dict()``/``app:render``: those report the ids the
            # application wrote.
            self._qualify_ids(tree)
            tree["generation"] = self._generation
            payload = tree
            if getattr(self.bridge, "native_widgets", False):
                # Keep Android-only transport metadata out of screen.to_dict()
                # and app:render while still sending it to the native renderer.
                # The manifest label remains the build-time launcher fallback.
                payload = {**payload, "app_title": self.name}
                if native_navigation is not None:
                    # A marker forces Android to replace the screen even when
                    # the transition itself is explicitly disabled.
                    payload["navigation"] = dict(native_navigation)
            if getattr(self.bridge, "accepts_theme", False):
                # The device renderer paints its own defaults (text, surfaces,
                # selected tabs …) from the palette; theme-aware previews and
                # StubBridge also retain it for consistent PNG rendering.
                payload = {
                    **payload,
                    "theme": {**self._theme.as_dict(), "dark": self._theme.is_dark},
                }
            if getattr(self.bridge, "accepts_chrome", False):
                payload = {
                    **payload,
                    "chrome": {"title": screen.title, "can_go_back": self.navigator.depth > 1},
                }
            self.bridge.render(payload)
            if native_navigation is not None:
                self._pending_navigation = None
        self.events.emit("app:render", source=screen.title, tree=tree)
        return tree

    def _check_widget_types(self, tree: dict[str, Any]) -> None:
        """Warn once about widget types the native renderer cannot draw.

        ``ViewBuilder.java`` has one branch per built-in type; a custom
        ``type_name`` without one becomes an *empty view* on the phone — no
        exception, no placeholder — while the desktop previews print
        ``<BarChart>`` and look fine. The walk runs only for bridges that feed
        that renderer, so a preview never sees the warning, and each type is
        reported once per app rather than once per frame.
        """
        if not getattr(self.bridge, "native_widgets", False):
            return
        # A19: the Android renderer draws local files only. An http(s) or data
        # source is accepted by Image() and drawn by every desktop preview, so
        # the phone showed an empty box and the log line was the only clue.
        for source in _remote_image_sources(tree):
            if source in self._warned_remote_images:
                continue
            self._warned_remote_images.add(source)
            shown = source[:64] + ("…" if len(source) > 64 else "")
            _log.warning(
                "Image(source=%r) cannot be drawn on Android: the device renderer "
                "loads local files only. Download it to the app's files directory "
                "and pass that path, or keep it as a bundled asset.",
                shown,
            )
        for name in sorted(unknown_types(tree, renderer="android")):
            if name in self._warned_unknown_types:
                continue
            self._warned_unknown_types.add(name)
            _log.warning(
                "widget type %r has no branch in the native renderer (ViewBuilder.java): "
                "on the phone it draws as a placeholder, not as your widget. Add the case "
                "there (`pymobile widget-java %s` writes it) and declare it with "
                "register_widget_type(%r) so this warning stops — or compose the widget "
                "from existing ones (Row/Column/ProgressBar).",
                name,
                name,
                name,
            )

    def schedule_render(self) -> None:
        """Request a redraw of the visible screen, coalescing repeats.

        This is what a widget calls when it changes. Inside a
        :meth:`batch` block — and while a UI callback is running — the redraws
        pile up into a single frame, so a handler that updates six labels
        still renders once.
        """
        if not self.auto_render or not self._running or self._window_stopped:
            return
        with self._render_lock:
            if self._render_depth > 0:
                self._render_scheduled = True
                return
            # Re-check inside the lock: another thread may have already
            # started a render, in which case we piggy-back on its scheduled
            # follow-up instead of issuing a second concurrent render.
            if self._render_scheduled:
                return
            self._render_scheduled = True
        # Render is called outside the lock to avoid holding it across the
        # bridge call — but ``_render_scheduled`` is cleared inside ``render``
        # itself, under the same lock, so a concurrent caller will see the
        # in-flight render and queue exactly one follow-up frame.
        self.render()

    @contextmanager
    def batch(self) -> Iterator[None]:
        """Group many widget updates into a single redraw.

        ::

            with app.batch():
                for label, value in zip(labels, values):
                    label.text = value
            # one render happens here

        Nesting is allowed; only the outermost block flushes.
        """
        with self._render_lock:
            self._render_depth += 1
        try:
            yield
        finally:
            with self._render_lock:
                self._render_depth -= 1
                flush = self._render_depth == 0 and self._render_scheduled
            if flush:
                self.render()

    @overload
    def push(self, screen: ScreenT) -> ScreenT: ...

    @overload
    def push(self, screen: type[ScreenT], *args: Any, **kwargs: Any) -> ScreenT: ...

    def push(self, screen: ScreenT | type[ScreenT], *args: Any, **kwargs: Any) -> ScreenT:
        """Navigate to an instance or construct a Screen class with arguments.

        Both ``app.push(Details(item_id=7))`` and
        ``app.push(Details, item_id=7)`` return the pushed Details instance.
        """
        if isinstance(screen, type) and issubclass(screen, Screen):
            screen = screen(*args, **kwargs)
        elif args or kwargs:
            raise TypeError("constructor arguments require a Screen class, not an instance")
        return self.navigator.push(screen)

    def pop(self) -> Screen | None:
        """Go back one screen; ``None`` when already at the root.

        Safe to call multiple times — extra pops on the root return ``None``.
        """
        return self.navigator.pop()

    def replace(self, screen: ScreenT) -> ScreenT:
        """Replace the top screen with ``screen`` (no back to previous).

        Example::

            app.replace(HomeScreen())  # after login, no back to login
        """
        return self.navigator.replace(screen)

    def reset(self, screen: ScreenT) -> ScreenT:
        """Clear stack and start from ``screen`` (e.g. on logout).

        Example::

            app.reset(LoginScreen())
        """
        return self.navigator.reset(screen)

    # -- UI dispatch -------------------------------------------------------
    def dispatch(self, callback: Callable[..., None], *args: Any, **kwargs: Any) -> bool:
        """Hand a state update produced by background work to the UI.

        Use this instead of mutating widgets directly in a job, timer or HTTP
        completion callback::

            app.run_job(load).then(lambda cards: app.dispatch(show, cards))

        ``callback(*args, **kwargs)`` runs on the UI side — on a device, the
        event-loop thread; in the Tk preview, the Tk thread; elsewhere under the
        lock that event handlers and rendering hold — and one frame is drawn
        after it. Returns ``False`` once the app has stopped.
        """
        accepted = self.dispatcher.post(callback, *args, **kwargs)
        if accepted and self._running:
            self._call_on_ui(self._flush_dispatched)
        return accepted

    def _flush_dispatched(self) -> None:
        """Run queued dispatch callbacks (render drains them) and draw a frame."""
        if self.dispatcher.pending:
            self.render()

    # -- timers ------------------------------------------------------------
    def set_interval(
        self,
        interval_ms: int,
        callback: Callable[[], None],
        *,
        drift_correction: bool = True,
        background: bool = False,
    ) -> TimerHandle:
        """Run ``callback`` every ``interval_ms`` until the handle is cancelled.

        The callback runs on the UI side, like a button handler (see
        :meth:`dispatch`), so a clock can update a label directly and one frame
        is drawn per tick. Keep it short; for blocking work — a network poll —
        pass ``background=True`` and hand the result over with
        :meth:`dispatch`. All timers are cancelled automatically by :meth:`stop`.

        Ticks are aligned to a fixed timeline, so the time spent inside the
        callback does not accumulate into a visible lag — a one-second timer
        is still on the second after an hour. Pass ``drift_correction=False``
        to wait a fixed pause between runs instead.
        """
        return self._scheduler.set_interval(
            interval_ms,
            callback if background else self._on_ui(callback),
            drift_correction=drift_correction,
        )

    def set_timeout(
        self, delay_ms: int, callback: Callable[[], None], *, background: bool = False
    ) -> TimerHandle:
        """Run ``callback`` once after ``delay_ms`` milliseconds (UI side, see
        :meth:`set_interval`; ``background=True`` keeps it on the timer thread)."""
        return self._scheduler.set_timeout(
            delay_ms, callback if background else self._on_ui(callback)
        )

    def _deliver(self, callback: Callable[[], None]) -> None:
        """Run a job / HTTP completion callback on the UI side, as one frame."""
        self._on_ui(callback)()

    def _on_ui(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Wrap a timer callback so it runs where UI state lives, as one frame."""
        if not callable(callback):
            raise TypeError(f"callback must be callable, got {type(callback).__name__!r}")

        def run_batched() -> None:
            if self._stopped:
                return
            with self.batch():
                callback()

        def fire() -> None:
            if self._stopped:
                return
            if self._running:
                self._call_on_ui(run_batched)
            else:
                callback()  # not started yet: nothing to protect

        return fire

    # -- background jobs ---------------------------------------------------
    def run_job(self, fn: Callable[[], Any], *, name: str | None = None) -> JobHandle:
        """Run ``fn`` once on a background thread; returns a :class:`JobHandle`.

        The result/error is captured on the handle and delivered to ``then``
        callbacks, so the UI is never blocked and errors do not crash the app.
        """
        return self.jobs.enqueue(fn, name=name)

    def repeat_job(
        self, interval_ms: int, fn: Callable[[], Any], *, name: str | None = None
    ) -> JobHandle:
        """Run ``fn`` every ``interval_ms`` until cancelled; returns a handle."""
        return self.jobs.every(interval_ms, fn, name=name)

    def toast(self, message: str, *, long: bool = False) -> None:
        """Show a short platform message."""
        self.bridge.toast(message, long)

    def snackbar(
        self,
        message: str,
        *,
        action: str | None = None,
        on_action: Callable[[], Any] | None = None,
        duration_ms: int | None = None,
    ) -> Snackbar:
        """Show a message at the bottom of the screen, optionally with one action.

        ::

            app.snackbar("Note deleted", action="Undo", on_action=restore)

        It hides itself after ``duration_ms`` (4 s, or 7 s with an action;
        ``0`` keeps it until :meth:`Snackbar.dismiss` or the action is
        tapped). A new snackbar replaces the one on screen. Tapping the action
        runs ``on_action`` on the UI side, like a button handler, and hides
        the snackbar.

        Unlike :meth:`toast`, a snackbar is drawn by the framework as part of
        the frame, so previews and tests see it: ``app.current_snackbar``.
        """
        if action is not None and not str(action).strip():
            raise ValueError("action must be a non-empty label (or None)")
        if on_action is not None and action is None:
            raise ValueError("on_action needs an action label to tap: action='Undo'")
        if on_action is not None and not callable(on_action):
            raise TypeError("on_action must be callable")
        if duration_ms is None:
            duration_ms = DEFAULT_ACTION_DURATION if action else DEFAULT_DURATION
        if duration_ms < 0:
            raise ValueError("duration_ms must not be negative")
        with self._ui_lock:
            previous = self._snackbar
            if previous is not None:
                previous._retire()
            self._snackbar_serial += 1
            bar = Snackbar(
                self,
                str(message),
                action=None if action is None else str(action),
                on_action=on_action,
                duration_ms=duration_ms,
                token=self._snackbar_serial,
            )
            self._snackbar = bar
            if duration_ms > 0:
                bar._timer = self.set_timeout(duration_ms, bar.dismiss)
        self.schedule_render()
        return bar

    @property
    def current_snackbar(self) -> Snackbar | None:
        """The snackbar on screen, or ``None``."""
        bar = self._snackbar
        return bar if bar is not None and bar.visible else None

    def _snackbar_closed(self, bar: Snackbar) -> None:
        if self._snackbar is bar:
            self._snackbar = None
            self.schedule_render()

    def _snackbar_event(self, kind: str, value: str) -> None:
        """A tap on the action / a swipe-away from a front end."""
        bar = self._snackbar
        if bar is None or not bar.visible:
            return
        if value and value != str(bar.token):
            _log.debug("ignoring %s for an old snackbar (%s)", kind, value)
            return
        try:
            if kind == "press":
                bar.press()
            elif kind == "dismiss":
                bar.dismiss()
        except Exception:
            _log.exception("the snackbar action raised")
        self.events.emit(f"ui:{kind}", source=SNACKBAR_ID, value=value)

    # -- convenience -------------------------------------------------------
    def notify(self, title: str, body: str = "", **kwargs: Any) -> int:
        """Post a local notification; returns its id."""
        return self.notifications.notify(title, body, **kwargs)

    def vibrate(self, milliseconds: int = 100) -> None:
        """Vibrate the device once."""
        self.vibration.vibrate(milliseconds)

    # -- files -------------------------------------------------------------
    def pick_file(self, accept: str = "*/*", *, multiple: bool = False) -> PickedFile | None:
        """Ask the user for a file; ``None`` when they cancel.

        ``accept`` is a MIME type (``"audio/*"``), a comma-separated list, or an
        extension (``".wav"``) for convenience. With ``multiple=True`` the first
        file is returned and :meth:`pick_files` gives the whole selection.
        """
        picked = self.pick_files(accept, multiple=multiple)
        return picked[0] if picked else None

    def pick_files(self, accept: str = "*/*", *, multiple: bool = True) -> list[PickedFile]:
        """Ask the user for files; an empty list when they cancel."""
        filters = pick_filters(accept)
        return self.bridge.pick_file(",".join(filters), multiple=multiple)

    def pick_image(self) -> PickedFile | None:
        """Take a photo or pick a picture; ``None`` when the user cancels."""
        picked = self.bridge.pick_image()
        return picked[0] if picked else None

    def save_file(
        self,
        source: str | Path,
        *,
        suggested_name: str = "",
        mime_type: str = "",
    ) -> str | None:
        """Export a local file via the OS save-document dialog (SAF); returns URI or ``None``."""
        src = Path(source)
        if not str(source).strip():
            raise ValueError("source path must not be empty")
        if not src.is_file():
            raise FileNotFoundError(f"cannot save missing file: {src}")
        return self.bridge.save_file(
            str(src.resolve()),
            suggested_name=suggested_name.strip() or src.name,
            mime_type=mime_type.strip(),
        )

    def pick_directory(self) -> str | None:
        """Ask the user to pick a directory via the OS folder picker (SAF)."""
        return self.bridge.pick_directory()

    # -- clipboard and the share sheet -------------------------------------
    def copy(self, text: str) -> bool:
        """Put ``text`` on the clipboard (what a "Copy" button needs)."""
        return self.social.copy(text)

    def copy_to_clipboard(self, text: str) -> bool:
        """Alias of :meth:`copy`, named after the platform call."""
        return self.social.copy(text)

    def share(self, text: str = "", url: str = "", *, subject: str = "") -> bool:
        """Open the system share sheet with ``text`` and/or a link."""
        return self.social.sheet(text, url, subject=subject)

    def share_file(
        self,
        path: str | Path,
        *,
        mime_type: str = "",
        text: str = "",
        subject: str = "",
    ) -> bool:
        """Share a single local file via the system share sheet."""
        return self.social.file(path, mime_type=mime_type, text=text, subject=subject)

    def share_files(
        self,
        paths: Sequence[str | Path],
        *,
        mime_type: str = "",
        text: str = "",
        subject: str = "",
    ) -> bool:
        """Share multiple local files via the system share sheet."""
        return self.social.files(paths, mime_type=mime_type, text=text, subject=subject)

    def clipboard(self) -> str:
        """What the clipboard currently holds."""
        return self.social.clipboard()

    # -- audio -------------------------------------------------------------
    def audio(
        self,
        source: str | Path,
        *,
        on_tick: Callable[[int], None] | None = None,
        on_end: Callable[[], None] | None = None,
        loop: bool = False,
        volume: float = 1.0,
    ) -> AudioPlayer:
        """A player for ``source``, wired to this app's timers."""
        return AudioPlayer(
            source,
            on_tick=on_tick,
            on_end=on_end,
            loop=loop,
            volume=volume,
            bridge=self.bridge,
            app=self,
        )

    def recorder(self, *, directory: str | Path | None = None) -> AudioRecorder:
        """A microphone recorder; ``stop()`` returns a :class:`PickedFile`."""
        return AudioRecorder(bridge=self.bridge, directory=directory)

    def require_permissions(self, *permissions: str | Permission) -> None:
        """Request permissions and fail loudly if any is denied."""
        self.permissions.require(*permissions)

    def on(
        self,
        event: str,
        handler: Callable[[Any], None],
        *,
        screen: Screen | None = None,
    ) -> Subscription:
        """Subscribe to an application event.

        Pass ``screen=`` to tie the subscription to a screen's lifetime: it is
        cancelled when that screen unmounts, which prevents the handler of a
        popped screen from firing (and from keeping the screen alive). Inside
        a screen, ``self.on(...)`` does the same thing with less typing.
        """
        subscription = self.events.on(event, handler)
        if screen is not None:
            screen._subscriptions.append(subscription)
        return subscription

    def off(self, event: str, handler: Callable[[Any], None] | None = None) -> int:
        """Unsubscribe ``handler`` (or every handler) from an application event.

        Bound methods work: ``app.off("tick", self.on_tick)``. Returns how many
        handlers were removed. To drop one specific subscription, keep the
        :class:`Subscription` from :meth:`on` and call ``cancel()`` on it.
        """
        return self.events.off(event, handler)

    # -- internals ---------------------------------------------------------
    def _on_language_change(self, language: str) -> None:
        if self.navigator.current is None or not self._running:
            return
        self.events.emit("app:language", source=language)
        self._refresh_screens()

    def _refresh_screens(self) -> None:
        if not self._running:
            return
        for screen in self.navigator.stack:
            if self._window_stopped:
                screen.rebuild()
            else:
                screen.refresh()

    # -- data changes ------------------------------------------------------
    def notify_data_changed(
        self, *, rebuild_current: bool = False, source: str | None = None
    ) -> None:
        """Announce that the data screens render has changed.

        Screens **below** the visible one are marked stale: their tree is
        dropped and ``build()`` runs again the next time the screen is shown,
        which is what makes "save in a form, pop back to the list" show the
        new row instead of the tree the list built when it was first opened.

        The visible screen keeps its tree — a detail screen usually emits this
        right before popping itself, and rebuilding it would only draw work
        that is about to be discarded. Pass ``rebuild_current=True`` when the
        screen that changed is the one on display::

            def add_card(self) -> None:
                self.cards.append(Card(...))
                self.app.notify_data_changed(rebuild_current=True)

        Emits :data:`DATA_CHANGED` as well (``source=`` travels with it), so a
        project can listen for the same event::

            app.on("data:changed", lambda event: refresh_cache())

        Inside a screen, ``self.notify_data_changed()`` is the same call.
        """
        self.events.emit(
            DATA_CHANGED,
            source=source,
            rebuild_current=bool(rebuild_current),
        )

    def _on_data_changed(self, event: Event) -> None:
        """Mark every screen below the visible one for a rebuild."""
        current = self.navigator.current
        if current is None:
            return
        rebuild_current = bool(event.get("rebuild_current", False))
        for screen in self.navigator.stack:
            if screen is current:
                if not rebuild_current:
                    continue
                if self._rendering:
                    # Rebuilding the tree a frame is currently serialising
                    # would hand it half a tree; the rebuild happens as the
                    # follow-up frame instead.
                    screen._detach_tree(preserve_state=True)
                    with self._render_lock:
                        self._render_scheduled = True
                    continue
                screen.refresh()
                continue
            # A covered screen has no frame of its own: snapshotting state and
            # dropping the tree is enough — it is rebuilt when shown again.
            screen._detach_tree(preserve_state=True)

    def _on_screen_change(self, screen: Screen | None) -> None:
        """Re-render whenever the navigator changes the visible screen."""
        if screen is None:
            return
        # A different screen is on display: every id rendered before this
        # moment belongs to a retired frame and must not resolve in this one.
        self._generation += 1
        if not self._running:
            if self._ever_started:
                raise PyMobileError(
                    "The application has already been stopped",
                    hint=(
                        "Navigation is not available after app.stop(). Create a new App if "
                        "the application should run again."
                    ),
                )
            raise PyMobileError(
                "Navigation happened before App.run()",
                hint="Call app.run(FirstScreen()) to start the application.",
            )
        depth = self.navigator.depth
        previous = self._last_visible_screen
        stack = self.navigator.stack
        current_root = stack[0] if stack else None
        if previous is not None and previous is not screen:
            self._pending_navigation = {
                "type": self.transition,
                "duration_ms": self.transition_duration_ms,
                "reverse": depth < self._last_visible_depth,
            }
        if self._last_root_screen is not None and current_root is not self._last_root_screen:
            # Replaced or reset the root screen (from any depth): drop stale
            # snapshots left over from a previous session's stack.
            self._restore_pending.clear()
            self._restore_screen_types.clear()
        self._last_visible_screen = screen
        self._last_root_screen = current_root
        self._last_visible_depth = depth
        if self._restore_pending:
            self._apply_saved_state()
        self.events.emit("screen:change", source=screen.title)
        self.render()

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<App {self.name!r} platform={self.platform}>"
