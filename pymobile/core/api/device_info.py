"""Device hardware, OS metadata, and battery state."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..bridge import Bridge, get_bridge

__all__ = ["BatteryInfo", "DeviceDetails", "DeviceInfo"]


@dataclass(frozen=True, slots=True)
class DeviceDetails:
    """Static hardware and operating system properties."""

    platform: str
    model: str = ""
    manufacturer: str = ""
    os_version: str = ""
    sdk_int: int = 0
    is_physical_device: bool = True

    @classmethod
    def from_payload(cls, raw: dict[str, Any]) -> DeviceDetails:
        return cls(
            platform=str(raw.get("platform") or ""),
            model=str(raw.get("model") or ""),
            manufacturer=str(raw.get("manufacturer") or ""),
            os_version=str(raw.get("os_version") or ""),
            sdk_int=int(raw.get("sdk_int") or 0),
            is_physical_device=bool(raw.get("is_physical_device", True)),
        )


@dataclass(frozen=True, slots=True)
class BatteryInfo:
    """Current device battery level and power state."""

    level: int
    charging: bool = False
    power_save_mode: bool = False

    @classmethod
    def from_payload(cls, raw: dict[str, Any]) -> BatteryInfo:
        return cls(
            level=max(0, min(100, int(raw.get("level", 100)))),
            charging=bool(raw.get("charging", False)),
            power_save_mode=bool(raw.get("power_save_mode", False)),
        )


class DeviceInfo:
    """Read device model, OS version, and battery status."""

    def __init__(self, bridge: Bridge | None = None) -> None:
        self._bridge = bridge or get_bridge()

    def details(self) -> DeviceDetails:
        """Return hardware and OS details for the current device."""
        return DeviceDetails.from_payload(self._bridge.device_info())

    def battery(self) -> BatteryInfo:
        """Return battery charge percentage and charging state."""
        return BatteryInfo.from_payload(self._bridge.battery_info())
