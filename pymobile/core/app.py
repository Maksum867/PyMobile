"""The application object.

:class:`App` is the single entry point an application author touches. It wires
together the platform bridge, the feature APIs, the event bus and navigation —
but it owns none of their logic, so each part stays independently testable.
"""

from __future__ import annotations

import threading
import weakref
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from ..errors import PyMobileError
from ..log import configure
from ._app_jobs import _AppJobsMixin
from ._app_render import _AppRenderMixin
from ._app_state import _AppStateMixin
from ._app_support import DATA_CHANGED as DATA_CHANGED
from ._app_support import LIFECYCLE_EVENT as LIFECYCLE_EVENT
from ._app_support import WAKE_EVENT as WAKE_EVENT
from ._app_support import (
    _app_store_path,
    _log,
    _noop,
    _package_from_project,
    _sandboxed_storage_for_tests,
    _weak_language_listener,
    _WidgetScreen,
)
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
from .api.storage import Storage
from .api.vibration import Vibration
from .bridge import Bridge, PickedFile, get_bridge, pick_filters
from .dispatcher import UiDispatcher
from .events import EventBus
from .i18n import translations
from .jobs import JobManager
from .net.http import HttpClient
from .platform import current_platform
from .plugins import plugins as _plugin_registry
from .scheduler import Scheduler
from .telemetry import AnrWatchdog, CrashReporter, TransportFn
from .ui.screen import Navigator, Screen
from .ui.snackbar import DEFAULT_ACTION_DURATION, DEFAULT_DURATION, SNACKBAR_ID, Snackbar
from .ui.theme import Theme
from .ui.widget import Widget

SCREEN_TRANSITIONS = (
    "none",
    "fade",
    "fade_through",
    "slide",
    "slide_up",
    "slide_down",
    "scale",
)


__all__ = ["App"]

#: Screen transitions the Android renderer can play. ``fade`` cross-dissolves,
#: ``fade_through`` fades out then in (Material's change of context), ``slide``
#: moves horizontally, ``slide_up`` rises from the bottom, ``scale`` grows the
#: incoming screen. Anything unknown falls back to a fade on the device.


_current: App | None = None

#: Guards ``_current``. ``run()`` publishes an app, ``stop()`` withdraws it *only
#: if it is still the published one* (a check followed by a write), and worker
#: threads read it: without one lock around all three, a ``stop()`` racing a
#: ``run()`` could withdraw the app that had just been published.


_current_lock = threading.Lock()


class App(_AppRenderMixin, _AppStateMixin, _AppJobsMixin):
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
    def running(self) -> bool:
        """Whether :meth:`run` has been called and :meth:`stop` has not."""
        return self._running

    @property
    def screen(self) -> Screen | None:
        """The currently visible screen."""
        return self.navigator.current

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

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<App {self.name!r} platform={self.platform}>"
