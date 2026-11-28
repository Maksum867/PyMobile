"""Device camera photo and video capture."""

from __future__ import annotations

from dataclasses import dataclass

from ...errors import PermissionError_
from ..bridge import Bridge, get_bridge
from .permissions import Permission, PermissionManager

__all__ = ["Camera", "PhotoResult", "VideoResult"]

_FACINGS = frozenset({"back", "front"})
_FLASH_MODES = frozenset({"auto", "on", "off"})
_VIDEO_QUALITIES = frozenset({"low", "medium", "high"})


@dataclass(frozen=True, slots=True)
class PhotoResult:
    """Metadata for a photo captured by :class:`Camera`."""

    path: str
    width: int = 0
    height: int = 0
    mime: str = "image/jpeg"


@dataclass(frozen=True, slots=True)
class VideoResult:
    """Metadata for a video recorded by :class:`Camera`."""

    path: str
    duration_ms: int = 0
    mime: str = "video/mp4"


class Camera:
    """Capture photos and videos using the Android camera hardware."""

    def __init__(self, bridge: Bridge | None = None) -> None:
        self._bridge = bridge or get_bridge()
        self._permissions = PermissionManager(self._bridge)

    def is_available(self) -> bool:
        """Whether camera hardware is available on the device."""
        return bool(self._bridge.camera_available())

    def take_photo(
        self,
        *,
        facing: str = "back",
        flash: str = "auto",
        quality: int = 90,
        save_to: str = "",
        request_permission: bool = True,
    ) -> PhotoResult | None:
        """Capture a still photograph; returns ``None`` if canceled or unavailable."""
        if facing not in _FACINGS:
            raise ValueError(f"facing must be 'back' or 'front', got {facing!r}")
        if flash not in _FLASH_MODES:
            raise ValueError(f"flash must be 'auto', 'on' or 'off', got {flash!r}")
        if not 1 <= int(quality) <= 100:
            raise ValueError(f"quality must be 1..100, got {quality!r}")

        if request_permission and not self._permissions.has(Permission.CAMERA):
            result = self._permissions.request(Permission.CAMERA)
            if not result.get(Permission.CAMERA.value, False):
                raise PermissionError_(
                    Permission.CAMERA.value,
                    hint="Declare CAMERA in pymobile.toml permissions and grant access.",
                )

        raw = self._bridge.capture_photo(
            facing=facing,
            flash=flash,
            quality=int(quality),
            save_to=save_to,
        )
        if not raw or not raw.get("path"):
            return None
        return PhotoResult(
            path=str(raw["path"]),
            width=int(raw.get("width") or 0),
            height=int(raw.get("height") or 0),
            mime=str(raw.get("mime") or "image/jpeg"),
        )

    def record_video(
        self,
        *,
        facing: str = "back",
        max_duration_s: int = 0,
        quality: str = "high",
        request_permission: bool = True,
    ) -> VideoResult | None:
        """Record a video clip; returns ``None`` if canceled or unavailable."""
        if facing not in _FACINGS:
            raise ValueError(f"facing must be 'back' or 'front', got {facing!r}")
        if quality not in _VIDEO_QUALITIES:
            raise ValueError(f"quality must be 'low', 'medium' or 'high', got {quality!r}")
        if int(max_duration_s) < 0:
            raise ValueError(f"max_duration_s must be >= 0, got {max_duration_s!r}")

        if request_permission and not self._permissions.has(Permission.CAMERA):
            result = self._permissions.request(Permission.CAMERA)
            if not result.get(Permission.CAMERA.value, False):
                raise PermissionError_(
                    Permission.CAMERA.value,
                    hint="Declare CAMERA in pymobile.toml permissions and grant access.",
                )

        raw = self._bridge.capture_video(
            facing=facing,
            max_duration_s=int(max_duration_s),
            quality=quality,
        )
        if not raw or not raw.get("path"):
            return None
        return VideoResult(
            path=str(raw["path"]),
            duration_ms=int(raw.get("duration_ms") or 0),
            mime=str(raw.get("mime") or "video/mp4"),
        )
