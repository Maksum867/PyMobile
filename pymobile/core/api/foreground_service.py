"""Android Foreground Service management."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ..bridge import Bridge, get_bridge

__all__ = ["ForegroundService", "ForegroundServiceConfig", "ForegroundServiceType"]


class ForegroundServiceType(str, Enum):
    """Android 10+/14+ ``android:foregroundServiceType`` categories."""

    DATA_SYNC = "dataSync"
    LOCATION = "location"
    MEDIA_PLAYBACK = "mediaPlayback"
    CAMERA = "camera"
    MICROPHONE = "microphone"
    CONNECTED_DEVICE = "connectedDevice"


_VALID_TYPES = frozenset(item.value for item in ForegroundServiceType)


@dataclass(frozen=True, slots=True)
class ForegroundServiceConfig:
    """Configuration for a running Android foreground service notification."""

    title: str
    body: str = ""
    service_type: str = ForegroundServiceType.DATA_SYNC.value
    notification_id: int = 9001
    channel_id: str = "pymobile.foreground"
    channel_name: str = "Background Service"
    icon: str | None = None

    def __post_init__(self) -> None:
        if not self.title.strip():
            raise ValueError("ForegroundServiceConfig.title must not be empty")
        if self.service_type not in _VALID_TYPES:
            raise ValueError(
                f"invalid service_type {self.service_type!r}; "
                f"expected one of {sorted(_VALID_TYPES)}"
            )
        if int(self.notification_id) <= 0:
            raise ValueError(f"notification_id must be positive, got {self.notification_id!r}")


class ForegroundService:
    """Start, update, and stop an ongoing Android Foreground Service."""

    def __init__(self, bridge: Bridge | None = None) -> None:
        self._bridge = bridge or get_bridge()
        self._running: bool = False
        self._config: ForegroundServiceConfig | None = None

    @property
    def running(self) -> bool:
        """Whether the foreground service is currently active."""
        return self._running

    @property
    def current(self) -> ForegroundServiceConfig | None:
        """Active service configuration, or ``None`` when stopped."""
        return self._config

    def start(
        self,
        title: str,
        body: str = "",
        *,
        service_type: str | ForegroundServiceType = ForegroundServiceType.DATA_SYNC,
        notification_id: int = 9001,
        channel_id: str = "pymobile.foreground",
        channel_name: str = "Background Service",
        icon: str | None = None,
    ) -> bool:
        """Start the Android foreground service with an ongoing notification."""
        svc_type = (
            service_type.value
            if isinstance(service_type, ForegroundServiceType)
            else str(service_type)
        )
        cfg = ForegroundServiceConfig(
            title=title,
            body=body,
            service_type=svc_type,
            notification_id=int(notification_id),
            channel_id=channel_id,
            channel_name=channel_name,
            icon=icon,
        )
        ok = bool(
            self._bridge.start_foreground_service(
                title=cfg.title,
                body=cfg.body,
                service_type=cfg.service_type,
                notification_id=cfg.notification_id,
                channel_id=cfg.channel_id,
                channel_name=cfg.channel_name,
                icon=cfg.icon,
            )
        )
        if ok:
            self._running = True
            self._config = cfg
        return ok

    def update(self, title: str, body: str = "") -> bool:
        """Update the ongoing foreground notification text."""
        if not title.strip():
            raise ValueError("title must not be empty")
        if not self._running or self._config is None:
            return False
        ok = bool(self._bridge.update_foreground_service(title=title, body=body))
        if ok:
            self._config = ForegroundServiceConfig(
                title=title,
                body=body,
                service_type=self._config.service_type,
                notification_id=self._config.notification_id,
                channel_id=self._config.channel_id,
                channel_name=self._config.channel_name,
                icon=self._config.icon,
            )
        return ok

    def stop(self) -> bool:
        """Stop the running foreground service and remove its notification."""
        ok = bool(self._bridge.stop_foreground_service())
        self._running = False
        self._config = None
        return ok
