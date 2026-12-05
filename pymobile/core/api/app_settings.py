"""Open Android system settings screens for the running app."""

from __future__ import annotations

from enum import Enum

from ..bridge import Bridge, get_bridge

__all__ = ["AppSettings", "SettingsSection"]


class SettingsSection(str, Enum):
    """Supported system settings destinations."""

    APP = "app"
    NOTIFICATIONS = "notifications"
    LOCATION = "location"
    BLUETOOTH = "bluetooth"
    WIFI = "wifi"
    NFC = "nfc"
    SECURITY = "security"
    BATTERY_OPTIMIZATION = "battery_optimization"
    DISPLAY = "display"
    SOUND = "sound"


class AppSettings:
    """Open OS settings screens (app details, permissions, notifications, radios)."""

    __slots__ = ("_bridge",)

    def __init__(self, bridge: Bridge | None = None) -> None:
        self._bridge = bridge or get_bridge()

    def open(self, section: str | SettingsSection = SettingsSection.APP) -> bool:
        """Open a specific system settings section (defaults to app details)."""
        resolved = (
            section
            if isinstance(section, SettingsSection)
            else SettingsSection(str(section).strip().lower())
        )
        return bool(self._bridge.open_app_settings(resolved.value))

    def open_notifications(self) -> bool:
        """Open the app's system notification settings screen."""
        return self.open(SettingsSection.NOTIFICATIONS)

    def open_location(self) -> bool:
        """Open the device location services settings screen."""
        return self.open(SettingsSection.LOCATION)

    def open_bluetooth(self) -> bool:
        """Open the device Bluetooth settings screen."""
        return self.open(SettingsSection.BLUETOOTH)

    def open_wifi(self) -> bool:
        """Open the device Wi-Fi settings screen."""
        return self.open(SettingsSection.WIFI)

    def open_nfc(self) -> bool:
        """Open the device NFC settings screen."""
        return self.open(SettingsSection.NFC)

    def open_security(self) -> bool:
        """Open the device security & biometrics settings screen."""
        return self.open(SettingsSection.SECURITY)

    def open_battery_optimization(self) -> bool:
        """Open the battery-optimisation exemption settings screen."""
        return self.open(SettingsSection.BATTERY_OPTIMIZATION)

    def open_display(self) -> bool:
        """Open the device display settings screen."""
        return self.open(SettingsSection.DISPLAY)

    def open_sound(self) -> bool:
        """Open the device sound & volume settings screen."""
        return self.open(SettingsSection.SOUND)

    def notifications_enabled(self) -> bool:
        """Whether notifications are enabled for this app at the OS level."""
        return bool(self._bridge.notifications_enabled())
