"""Bluetooth Low Energy (BLE) scanning, connection, and GATT characteristic access."""

from __future__ import annotations

import contextlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ...errors import PermissionError_
from ...log import get_logger
from ..bridge import Bridge, get_bridge
from .permissions import Permission, PermissionManager

__all__ = ["BleCharacteristic", "BleDevice", "BleManager", "BleService"]

_log = get_logger("ble")


@dataclass(frozen=True, slots=True)
class BleDevice:
    """A discovered Bluetooth Low Energy peripheral."""

    address: str
    name: str = ""
    rssi: int = 0
    service_uuids: tuple[str, ...] = ()

    @classmethod
    def from_payload(cls, payload: dict[str, Any] | str) -> BleDevice:
        raw = json.loads(payload) if isinstance(payload, str) else dict(payload)
        uuids = raw.get("service_uuids") or ()
        return cls(
            address=str(raw["address"]),
            name=str(raw.get("name") or ""),
            rssi=int(raw.get("rssi") or 0),
            service_uuids=tuple(str(u) for u in uuids),
        )


@dataclass(frozen=True, slots=True)
class BleCharacteristic:
    """A GATT characteristic on a connected BLE device."""

    uuid: str
    properties: tuple[str, ...] = ()
    value: bytes = b""


@dataclass(frozen=True, slots=True)
class BleService:
    """A GATT service discovered on a BLE peripheral."""

    uuid: str
    characteristics: tuple[BleCharacteristic, ...] = field(default_factory=tuple)


class BleManager:
    """Scan, connect, and exchange GATT data with Bluetooth Low Energy devices."""

    def __init__(self, bridge: Bridge | None = None) -> None:
        self._bridge = bridge or get_bridge()
        self._permissions = PermissionManager(self._bridge)
        self._scan_callbacks: list[Callable[[BleDevice], Any]] = []
        self._connected: set[str] = set()

    def is_available(self) -> bool:
        """Whether Bluetooth LE hardware is enabled on the device."""
        return bool(self._bridge.ble_available())

    def _ensure_scan_permission(self) -> None:
        if not self._permissions.has(Permission.BLUETOOTH_SCAN):
            granted = self._permissions.request(Permission.BLUETOOTH_SCAN)
            if not granted.get(Permission.BLUETOOTH_SCAN.value, False):
                raise PermissionError_(
                    Permission.BLUETOOTH_SCAN.value,
                    hint="Declare BLUETOOTH_SCAN in pymobile.toml permissions.",
                )

    def _ensure_connect_permission(self) -> None:
        if not self._permissions.has(Permission.BLUETOOTH_CONNECT):
            granted = self._permissions.request(Permission.BLUETOOTH_CONNECT)
            if not granted.get(Permission.BLUETOOTH_CONNECT.value, False):
                raise PermissionError_(
                    Permission.BLUETOOTH_CONNECT.value,
                    hint="Declare BLUETOOTH_CONNECT in pymobile.toml permissions.",
                )

    def start_scan(
        self,
        callback: Callable[[BleDevice], Any] | None = None,
        *,
        service_uuids: tuple[str, ...] = (),
        timeout_ms: int | None = None,
        request_permission: bool = True,
    ) -> list[BleDevice]:
        """Start scanning for nearby BLE peripherals and return immediate matches."""
        if request_permission:
            self._ensure_scan_permission()
        if callback is not None:
            if not callable(callback):
                raise TypeError("BLE scan callback must be callable")
            self._scan_callbacks.append(callback)
        raw = self._bridge.ble_start_scan(service_uuids=list(service_uuids))
        devices = [BleDevice.from_payload(item) for item in raw]
        for dev in devices:
            for cb in list(self._scan_callbacks):
                with contextlib.suppress(Exception):
                    cb(dev)
        return devices

    def stop_scan(self) -> bool:
        """Stop an active BLE discovery scan and release scan callbacks."""
        self._scan_callbacks.clear()
        return bool(self._bridge.ble_stop_scan())

    def connect(self, address: str, *, request_permission: bool = True) -> bool:
        """Connect to a BLE peripheral by MAC/UUID address."""
        if not address.strip():
            raise ValueError("BLE device address must not be empty")
        if request_permission:
            self._ensure_connect_permission()
        ok = bool(self._bridge.ble_connect(address))
        if ok:
            self._connected.add(address)
        return ok

    def disconnect(self, address: str) -> bool:
        """Disconnect from a connected BLE peripheral."""
        ok = bool(self._bridge.ble_disconnect(address))
        self._connected.discard(address)
        return ok

    def read_characteristic(self, address: str, service_uuid: str, char_uuid: str) -> bytes:
        """Read bytes from a GATT characteristic."""
        if not address.strip() or not service_uuid.strip() or not char_uuid.strip():
            raise ValueError("address, service_uuid, and char_uuid must not be empty")
        return bytes(self._bridge.ble_read(address, service_uuid, char_uuid))

    def write_characteristic(
        self,
        address: str,
        service_uuid: str,
        char_uuid: str,
        data: bytes,
        *,
        with_response: bool = True,
    ) -> bool:
        """Write bytes to a GATT characteristic."""
        if not address.strip() or not service_uuid.strip() or not char_uuid.strip():
            raise ValueError("address, service_uuid, and char_uuid must not be empty")
        return bool(
            self._bridge.ble_write(
                address,
                service_uuid,
                char_uuid,
                bytes(data),
                with_response=bool(with_response),
            )
        )

    def _deliver_scan_result(self, payload: dict[str, Any] | str) -> BleDevice:
        device = payload if isinstance(payload, BleDevice) else BleDevice.from_payload(payload)
        for cb in list(self._scan_callbacks):
            try:
                cb(device)
            except Exception:
                _log.exception("BLE scan callback failed")
        return device
