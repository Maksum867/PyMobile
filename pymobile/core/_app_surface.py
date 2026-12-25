"""The instance surface shared by the App mixins.

Declared once so each mixin type-checks against the attributes that
``App.__init__`` creates and against the methods that live in a sibling
mixin.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from .api.app_settings import AppSettings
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
from .api.permissions import PermissionManager
from .api.push import PushNotifications
from .api.sensors import Sensors
from .api.share import Share
from .api.storage import Storage
from .api.vibration import Vibration
from .bridge import Bridge
from .dispatcher import UiDispatcher
from .events import EventBus
from .jobs import JobManager
from .net.http import HttpClient
from .scheduler import Scheduler
from .telemetry import AnrWatchdog, CrashReporter
from .ui.screen import Navigator, Screen
from .ui.snackbar import Snackbar
from .ui.theme import Theme


class _AppSurface:
    """Attributes and cross-mixin methods of the application."""

    name: str
    follow_system_theme: bool
    transition: str
    transition_duration_ms: int
    version: str
    package: str
    bridge: Bridge
    storage: Storage
    events: EventBus
    dispatcher: UiDispatcher
    navigator: Navigator
    notifications: Notifications
    social: Share
    vibration: Vibration
    permissions: PermissionManager
    push_notifications: PushNotifications
    camera: Camera
    location: LocationService
    biometrics: Biometrics
    foreground_service: ForegroundService
    ble: BleManager
    nfc: NfcManager
    maps: Maps
    iap: InAppPurchases
    deep_links: DeepLinks
    contacts: Contacts
    sensors: Sensors
    connectivity: Connectivity
    device_info: DeviceInfo
    calendar: CalendarService
    background_tasks: BackgroundTasks
    app_settings: AppSettings
    http: HttpClient
    crash_reporter: CrashReporter
    jobs: JobManager
    auto_render: bool
    _light_theme: Theme
    _dark_theme: Theme
    _derive_dark_theme: bool
    _theme: Theme
    _system_dark: bool | None
    _scheduler: Scheduler
    _log_level: str
    _log_file: str | None
    _running: bool
    _ever_started: bool
    _stopped: bool
    _window_stopped: bool
    _generation: int
    _last_visible_depth: int
    _render_scheduled: bool
    _render_depth: int
    _render_lock: threading.RLock
    _rendering: bool
    _warned_render_loop: bool
    _in_ui_dispatch: int
    _ui_lock: threading.RLock
    _ui_calls_lock: threading.Lock
    _wake_pending: bool
    _snackbar_serial: int
    _anr_watchdog: AnrWatchdog | None
    _hot_reload_client: Any
    _restore_pending: dict[str, Any]
    _restore_screen_types: dict[str, str]
    _orientation: str | None
    _pending_navigation: dict[str, Any] | None
    _last_visible_screen: Screen | None
    _last_root_screen: Screen | None
    _warned_unknown_types: set[str]
    _warned_remote_images: set[str]
    _detach_queue: list[Any]
    _loop_thread: int | None
    _ui_calls: list[Callable[[], None]]
    _unsubscribe_language: Callable[[], None]
    _snackbar: Snackbar | None

    def _apply_saved_state(self) -> bool:
        raise NotImplementedError

    def _apply_system_theme(self, dark: bool) -> None:
        raise NotImplementedError

    def _finish_or_stop(self) -> None:
        raise NotImplementedError

    def _flush_detach_queue(self) -> None:
        raise NotImplementedError

    def _persist_widget_state(self) -> None:
        raise NotImplementedError

    def _refresh_screens(self) -> None:
        raise NotImplementedError

    def _snackbar_event(self, kind: str, value: str) -> None:
        raise NotImplementedError

    @contextmanager
    def batch(self) -> Iterator[None]:
        raise NotImplementedError

    def handle_ui_event(self, widget_id: str, kind: str, value: str) -> None:
        raise NotImplementedError

    def render(self) -> dict[str, Any] | None:
        raise NotImplementedError

    def save_state(self) -> None:
        raise NotImplementedError

    def schedule_render(self) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError
