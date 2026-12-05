"""Feature APIs: notifications, vibration, permissions, storage, and hardware/OS services."""

from __future__ import annotations

from .app_settings import AppSettings, SettingsSection
from .audio import AudioPlayer, AudioRecorder
from .background_tasks import (
    MIN_PERIODIC_INTERVAL_S,
    BackgroundTask,
    BackgroundTaskConstraints,
    BackgroundTaskEvent,
    BackgroundTasks,
)
from .biometrics import BiometricResult, Biometrics, BiometricStatus
from .ble import BleCharacteristic, BleDevice, BleManager, BleService
from .calendar import CalendarEvent, CalendarService
from .camera import Camera, PhotoResult, VideoResult
from .connectivity import ConnectionType, Connectivity, NetworkStatus
from .contacts import ContactEntry, Contacts
from .deep_links import DeepLink, DeepLinks
from .device_info import BatteryInfo, DeviceDetails, DeviceInfo
from .foreground_service import ForegroundService, ForegroundServiceConfig, ForegroundServiceType
from .iap import IapProduct, IapPurchase, InAppPurchases, ProductType
from .location import LocationFix, LocationService
from .maps import MapCoordinate, MapMarker, MapRoute, Maps
from .nfc import NdefRecord, NfcManager, NfcTag
from .notifications import Notifications
from .permissions import Permission, PermissionManager
from .push import PushMessage, PushNotifications
from .sensors import SensorReading, Sensors, SensorType
from .share import Share, looks_like_url
from .storage import Storage, default_storage_path
from .typed_storage import ModelMigration, ModelStore, Q
from .vibration import Vibration

DEVICE_API_CATALOG: dict[str, str] = {
    "storage": "Storage",
    "typed_storage": "ModelStore",
    "permissions": "PermissionManager",
    "notifications": "Notifications",
    "vibration": "Vibration",
    "share": "Share",
    "audio_player": "AudioPlayer",
    "audio_recorder": "AudioRecorder",
    "push_notifications": "PushNotifications",
    "camera": "Camera",
    "location": "LocationService",
    "biometrics": "Biometrics",
    "foreground_service": "ForegroundService",
    "ble": "BleManager",
    "nfc": "NfcManager",
    "maps": "Maps",
    "iap": "InAppPurchases",
    "deep_links": "DeepLinks",
    "contacts": "Contacts",
    "sensors": "Sensors",
    "connectivity": "Connectivity",
    "device_info": "DeviceInfo",
    "calendar": "CalendarService",
    "background_tasks": "BackgroundTasks",
    "app_settings": "AppSettings",
}

__all__ = [
    "MIN_PERIODIC_INTERVAL_S",
    "AppSettings",
    "AudioPlayer",
    "AudioRecorder",
    "BackgroundTask",
    "BackgroundTaskConstraints",
    "BackgroundTaskEvent",
    "BackgroundTasks",
    "BatteryInfo",
    "BiometricResult",
    "BiometricStatus",
    "Biometrics",
    "BleCharacteristic",
    "BleDevice",
    "BleManager",
    "BleService",
    "CalendarEvent",
    "CalendarService",
    "Camera",
    "ConnectionType",
    "Connectivity",
    "ContactEntry",
    "Contacts",
    "DEVICE_API_CATALOG",
    "DeepLink",
    "DeepLinks",
    "DeviceDetails",
    "DeviceInfo",
    "ForegroundService",
    "ForegroundServiceConfig",
    "ForegroundServiceType",
    "IapProduct",
    "IapPurchase",
    "InAppPurchases",
    "LocationFix",
    "LocationService",
    "MapCoordinate",
    "MapMarker",
    "MapRoute",
    "Maps",
    "ModelMigration",
    "ModelStore",
    "NdefRecord",
    "NetworkStatus",
    "NfcManager",
    "NfcTag",
    "Notifications",
    "Permission",
    "PermissionManager",
    "PhotoResult",
    "ProductType",
    "PushMessage",
    "PushNotifications",
    "Q",
    "SensorReading",
    "SensorType",
    "Sensors",
    "SettingsSection",
    "Share",
    "Storage",
    "Vibration",
    "VideoResult",
    "default_storage_path",
    "looks_like_url",
]
