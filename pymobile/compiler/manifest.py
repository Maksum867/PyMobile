"""AndroidManifest.xml generation.

Built with :mod:`xml.etree` rather than string templates: escaping is handled
for us and the result is guaranteed to be well-formed XML.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import TYPE_CHECKING
from xml.dom import minidom

from ..core.api.permissions import normalize
from ..core.config import ProjectConfig

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .native_plugins import PluginManifestAdditions

__all__ = ["build_manifest", "ManifestBuilder"]

ANDROID_NS = "http://schemas.android.com/apk/res/android"

_ORIENTATION_MAP = {
    "portrait": "portrait",
    "landscape": "landscape",
    "sensor": "sensor",
    "user": "user",
}


class ManifestBuilder:
    """Turns a :class:`~pymobile.core.config.ProjectConfig` into a manifest."""

    def __init__(
        self,
        config: ProjectConfig,
        *,
        activity: str = "org.kivy.android.PythonActivity",
        app_name: str | None = None,
        debuggable: bool = False,
        plugin_manifest: PluginManifestAdditions | None = None,
        enable_fcm: bool = False,
    ):
        self.config = config
        self.activity = activity
        self.app_name = app_name if app_name is not None else config.name
        #: ``android:debuggable="true"``. Off unless the build asked for it: a
        #: debuggable APK lets any holder of the (public, well-known) debug
        #: certificate attach a debugger and run ``adb shell`` as the app.
        self.debuggable = debuggable
        self.plugin_manifest = plugin_manifest
        self.enable_fcm = enable_fcm

    def _attr(self, element: ET.Element, name: str, value: str) -> None:
        """Set an ``android:`` namespaced attribute."""
        element.set(f"{{{ANDROID_NS}}}{name}", value)

    def _clone_namespaced(self, element: ET.Element) -> ET.Element:
        """Clone an XML element ensuring ``android:`` attributes use the XML namespace."""
        clone = ET.Element(element.tag, {})
        for key, value in element.attrib.items():
            if key.startswith("android:"):
                clone.set(f"{{{ANDROID_NS}}}{key[len('android:') :]}", value)
            else:
                clone.set(key, value)
        clone.text = element.text
        clone.tail = element.tail
        for child in element:
            clone.append(self._clone_namespaced(child))
        return clone

    def build_tree(self) -> ET.Element:
        """Construct the manifest element tree."""
        config = self.config
        # register_namespace makes ElementTree emit the xmlns:android
        # declaration itself; setting it manually would duplicate the attribute.
        ET.register_namespace("android", ANDROID_NS)
        manifest = ET.Element("manifest")
        manifest.set("package", config.package)
        self._attr(manifest, "versionCode", str(config.version_code))
        self._attr(manifest, "versionName", config.version)

        uses_sdk = ET.SubElement(manifest, "uses-sdk")
        self._attr(uses_sdk, "minSdkVersion", str(config.effective_min_sdk))
        self._attr(uses_sdk, "targetSdkVersion", str(config.target_sdk))

        merged_permissions = {normalize(p) for p in config.permissions}
        if self.plugin_manifest is not None:
            merged_permissions.update(normalize(p) for p in self.plugin_manifest.permissions)
        for permission in sorted(merged_permissions):
            node = ET.SubElement(manifest, "uses-permission")
            self._attr(node, "name", permission)

        # Optional hardware features declared by plugins or camera permission.
        declared_features: list[tuple[str, str]] = []
        if self.plugin_manifest is not None:
            for feat in self.plugin_manifest.features:
                declared_features.append((feat["name"], feat.get("required", "true")))
        if "android.permission.CAMERA" in merged_permissions and not any(
            name == "android.hardware.camera" for name, _ in declared_features
        ):
            declared_features.append(("android.hardware.camera", "false"))
        for feat_name, required in declared_features:
            feat_node = ET.SubElement(manifest, "uses-feature")
            self._attr(feat_node, "name", feat_name)
            self._attr(feat_node, "required", required)

        if self.plugin_manifest is not None:
            for query_node in self.plugin_manifest.queries:
                manifest.append(self._clone_namespaced(query_node))

        application = ET.SubElement(manifest, "application")
        self._attr(application, "label", self.app_name)
        # The adaptive icon file name. Android prefers `@mipmap/ic_launcher`
        # whenever it is present (mipmap-anydpi-v26), and falls back to the
        # legacy `icon.png` squares on Android 7 only through the same name —
        # so the packaged legacy squares are written as `ic_launcher.png` too.
        self._attr(application, "icon", "@mipmap/ic_launcher")
        self._attr(application, "roundIcon", "@mipmap/ic_launcher_round")
        # Backups copy the private store (tokens, personal data) off the
        # device; opt in with `allow_backup = true`.
        self._attr(application, "allowBackup", "true" if config.allow_backup else "false")
        self._attr(application, "hardwareAccelerated", "true")
        # Back gestures arrive through OnBackInvokedCallback (API 33+);
        # onBackPressed() is deprecated and ignored with predictive back.
        self._attr(application, "enableOnBackInvokedCallback", "true")
        # Without this the framework never mirrors the layout for Arabic or
        # Hebrew, however the margins are expressed (they are start/end now).
        self._attr(application, "supportsRtl", "true")
        # `adb shell run-as`, Layout Inspector and the Android Studio debugger
        # all refuse to attach to a non-debuggable app — including one signed
        # with the debug certificate, which is what a plain `build --native`
        # produces. Opt in with `build --native --debug`.
        if self.debuggable:
            self._attr(application, "debuggable", "true")

        # -- certificate pinning (S7) --------------------------------------
        # Android honours <network-security-config> only through a meta-data
        # reference; the file itself is a resource, written by the native
        # backend. Only the domains listed are pinned, everything else keeps
        # the system trust store.
        if config.network_pins:
            meta = ET.SubElement(application, "meta-data")
            self._attr(meta, "name", "android.security.networkSecurityConfig")
            self._attr(meta, "resource", "@xml/network_security_config")

        activity = ET.SubElement(application, "activity")
        self._attr(activity, "name", self.activity)
        self._attr(activity, "label", self.app_name)
        self._attr(activity, "exported", "true")
        self._attr(activity, "launchMode", "singleTask")
        self._attr(activity, "screenOrientation", _ORIENTATION_MAP[config.orientation])
        # Every change listed here is handled by MainActivity instead of the
        # activity being destroyed and recreated — recreation used to restart
        # the embedded Python interpreter and lose all in-memory app state
        # when the user changed the system language or the font size.
        self._attr(
            activity,
            "configChanges",
            "keyboard|keyboardHidden|orientation|screenSize|smallestScreenSize|"
            "screenLayout|uiMode|locale|layoutDirection|fontScale|density",
        )

        intent_filter = ET.SubElement(activity, "intent-filter")
        action = ET.SubElement(intent_filter, "action")
        self._attr(action, "name", "android.intent.action.MAIN")
        category = ET.SubElement(intent_filter, "category")
        self._attr(category, "name", "android.intent.category.LAUNCHER")

        for raw_scheme in getattr(config, "deep_link_schemes", ()):
            entry = str(raw_scheme).strip()
            if not entry:
                continue
            dl_filter = ET.SubElement(activity, "intent-filter")
            if entry.startswith(("http://", "https://")):
                self._attr(dl_filter, "autoVerify", "true")
                scheme, rest = entry.split("://", 1)
                host = rest.split("/", 1)[0]
                path_prefix = "/" + rest.split("/", 1)[1] if "/" in rest else ""
            else:
                scheme = entry.rstrip(":/")
                host = ""
                path_prefix = ""
            dl_action = ET.SubElement(dl_filter, "action")
            self._attr(dl_action, "name", "android.intent.action.VIEW")
            dl_default = ET.SubElement(dl_filter, "category")
            self._attr(dl_default, "name", "android.intent.category.DEFAULT")
            dl_browsable = ET.SubElement(dl_filter, "category")
            self._attr(dl_browsable, "name", "android.intent.category.BROWSABLE")
            dl_data = ET.SubElement(dl_filter, "data")
            self._attr(dl_data, "scheme", scheme)
            if host:
                self._attr(dl_data, "host", host)
            if path_prefix:
                self._attr(dl_data, "pathPrefix", path_prefix)

        # Built-in pure-framework FileProvider for camera capture outputs and
        # safe content:// file sharing without AndroidX dependencies.
        file_provider = ET.SubElement(application, "provider")
        self._attr(file_provider, "name", "org.pymobile.app.services.PyMobileFileProvider")
        self._attr(file_provider, "authorities", f"{config.package}.pymobile.fileprovider")
        self._attr(file_provider, "exported", "false")
        self._attr(file_provider, "grantUriPermissions", "true")

        # Built-in JobScheduler service backing BackgroundTasks (API 24+).
        bg_service = ET.SubElement(application, "service")
        self._attr(bg_service, "name", "org.pymobile.app.services.PyMobileBackgroundJobService")
        self._attr(bg_service, "permission", "android.permission.BIND_JOB_SERVICE")
        self._attr(bg_service, "exported", "false")

        # Built-in ForegroundService declaration when foreground service permissions are present.
        fg_types = self._foreground_service_types(merged_permissions)
        if fg_types or "android.permission.FOREGROUND_SERVICE" in merged_permissions:
            fg_service = ET.SubElement(application, "service")
            self._attr(fg_service, "name", "org.pymobile.app.services.PyMobileForegroundService")
            self._attr(fg_service, "exported", "false")
            if fg_types:
                self._attr(fg_service, "foregroundServiceType", "|".join(fg_types))

        # Built-in FCM messaging service when google-services.json exists or enable_fcm=True.
        if self.enable_fcm or (config.root / "google-services.json").is_file():
            fcm_service = ET.SubElement(application, "service")
            self._attr(fcm_service, "name", "org.pymobile.app.services.PyMobileMessagingService")
            self._attr(fcm_service, "exported", "false")
            fcm_filter = ET.SubElement(fcm_service, "intent-filter")
            fcm_action = ET.SubElement(fcm_filter, "action")
            self._attr(fcm_action, "name", "com.google.firebase.MESSAGING_EVENT")

        if self.plugin_manifest is not None:
            for element in self.plugin_manifest.application_elements:
                application.append(self._clone_namespaced(element))

        return manifest

    @staticmethod
    def _foreground_service_types(permissions: set[str]) -> list[str]:
        mapping = {
            "android.permission.FOREGROUND_SERVICE_DATA_SYNC": "dataSync",
            "android.permission.FOREGROUND_SERVICE_LOCATION": "location",
            "android.permission.FOREGROUND_SERVICE_MEDIA_PLAYBACK": "mediaPlayback",
            "android.permission.FOREGROUND_SERVICE_CAMERA": "camera",
            "android.permission.FOREGROUND_SERVICE_MICROPHONE": "microphone",
            "android.permission.FOREGROUND_SERVICE_CONNECTED_DEVICE": "connectedDevice",
        }
        return [value for perm, value in sorted(mapping.items()) if perm in permissions]

    def to_xml(self, *, pretty: bool = True) -> str:
        """Render the manifest as an XML document."""
        raw = ET.tostring(self.build_tree(), encoding="unicode")
        if not pretty:
            return f'<?xml version="1.0" encoding="utf-8"?>\n{raw}'
        parsed = minidom.parseString(raw)
        pretty_xml = parsed.toprettyxml(indent="    ")
        lines = [line for line in pretty_xml.splitlines() if line.strip()]
        return "\n".join(lines) + "\n"


def _xml_escape(text: str) -> str:
    """Escape a value for an XML text node or attribute."""
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def network_security_config(pins: dict[str, list[str]]) -> str:
    """The ``res/xml/network_security_config.xml`` for a pinned build (S7).

    Each listed domain trusts *only* the given certificates. ``cleartextTraffic``
    stays denied, exactly as it is without a config, so this cannot accidentally
    re-enable plain HTTP.
    """
    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        "<network-security-config>",
        '    <base-config cleartextTrafficPermitted="false" />',
    ]
    for domain in sorted(pins):
        lines.append('    <domain-config cleartextTrafficPermitted="false">')
        lines.append(f'        <domain includeSubdomains="true">{_xml_escape(domain)}</domain>')
        lines.append("        <pin-set>")
        for pin in pins[domain]:
            digest = pin[len("sha256/") :] if pin.startswith("sha256/") else pin
            lines.append(f'            <pin digest="SHA-256">{_xml_escape(digest)}</pin>')
        lines.append("        </pin-set>")
        lines.append("    </domain-config>")
    lines.append("</network-security-config>")
    return "\n".join(lines) + "\n"


def build_manifest(
    config: ProjectConfig,
    *,
    pretty: bool = True,
    activity: str = "org.kivy.android.PythonActivity",
    app_name: str | None = None,
    debuggable: bool = False,
    plugin_manifest: PluginManifestAdditions | None = None,
    enable_fcm: bool = False,
) -> str:
    """Convenience wrapper around :class:`ManifestBuilder`.

    ``activity`` selects the launcher class; the native backend passes its own.
    ``debuggable`` adds ``android:debuggable="true"`` for a ``--debug`` build.
    """
    return ManifestBuilder(
        config,
        activity=activity,
        app_name=app_name,
        debuggable=debuggable,
        plugin_manifest=plugin_manifest,
        enable_fcm=enable_fcm,
    ).to_xml(pretty=pretty)
