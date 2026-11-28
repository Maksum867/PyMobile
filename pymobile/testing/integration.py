"""Android integration testing and real-renderer golden screenshot verification."""

from __future__ import annotations

import io
import json
import subprocess
import time
import urllib.error
import urllib.request
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.app import App
from ..core.bridge import StubBridge, set_bridge
from ..core.ui.screen import Screen
from .png_snapshots import _difference
from .snapshots import UPDATE_ENV, running_in_ci, snapshot_name

__all__ = [
    "AdbDeviceTarget",
    "IntegrationDriver",
    "IntegrationResult",
    "RendererGoldenTester",
    "WidgetMatch",
    "assert_renderer_golden",
]

AdbRunner = Callable[[list[str]], subprocess.CompletedProcess[bytes]]


def _default_adb_runner(cmd: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(cmd, capture_output=True, timeout=30, check=False)


@dataclass(frozen=True, slots=True)
class WidgetMatch:
    """A matched widget in the live rendered tree."""

    wid: str
    widget_type: str
    text: str = ""
    props: dict[str, Any] = field(default_factory=dict)
    bounds: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class IntegrationResult:
    """Summary of an executed Android or in-process integration test scenario."""

    name: str
    passed: bool
    steps: int
    duration_ms: float
    screenshots: tuple[Path, ...] = ()
    error: str = ""


@dataclass(slots=True)
class AdbDeviceTarget:
    """Connection parameters for running integration tests against an Android device."""

    package: str
    activity: str = "org.pymobile.app.MainActivity"
    serial: str | None = None
    adb_path: str = "adb"
    inspector_port: int = 8767
    runner: AdbRunner = _default_adb_runner

    def _adb_cmd(self, *args: str) -> list[str]:
        cmd = [self.adb_path]
        if self.serial:
            cmd.extend(["-s", self.serial])
        cmd.extend(args)
        return cmd

    def is_connected(self) -> bool:
        """Return ``True`` if a target device/emulator is online in ``adb devices``."""
        proc = self.runner(self._adb_cmd("get-state"))
        return proc.returncode == 0 and b"device" in proc.stdout

    def launch_app(self) -> bool:
        """Launch the application's main activity via ``adb shell am start``."""
        component = f"{self.package}/{self.activity}"
        proc = self.runner(self._adb_cmd("shell", "am", "start", "-W", "-n", component))
        return proc.returncode == 0

    def force_stop(self) -> bool:
        """Stop the target application via ``adb shell am force-stop``."""
        proc = self.runner(self._adb_cmd("shell", "am", "force-stop", self.package))
        return proc.returncode == 0

    def tap_xy(self, x: int, y: int) -> bool:
        """Send a hardware touch tap at ``(x, y)`` physical pixels."""
        proc = self.runner(self._adb_cmd("shell", "input", "tap", str(int(x)), str(int(y))))
        return proc.returncode == 0

    def input_text(self, text: str) -> bool:
        """Send text input via ``adb shell input text``."""
        escaped = text.replace(" ", "%s")
        proc = self.runner(self._adb_cmd("shell", "input", "text", escaped))
        return proc.returncode == 0

    def screencap_png(self) -> bytes:
        """Capture a raw PNG screenshot from the Android SurfaceFlinger via ``screencap -p``."""
        proc = self.runner(self._adb_cmd("exec-out", "screencap", "-p"))
        if proc.returncode != 0 or not proc.stdout.startswith(b"\x89PNG"):
            raise RuntimeError(
                f"adb screencap failed (rc={proc.returncode}): "
                f"{proc.stderr.decode('utf-8', 'replace')}"
            )
        return proc.stdout

    def forward_inspector(self) -> bool:
        """Forward local TCP port to the device's on-device test/inspector server."""
        proc = self.runner(
            self._adb_cmd("forward", f"tcp:{self.inspector_port}", f"tcp:{self.inspector_port}")
        )
        return proc.returncode == 0


def _flatten_widgets(tree: dict[str, Any]) -> list[WidgetMatch]:
    from ..core.devtools import inspect_widget_tree

    inspected = inspect_widget_tree(tree)
    matches: list[WidgetMatch] = []

    def _visit(node: dict[str, Any]) -> None:
        props = node.get("props") or {}
        text_val = ""
        for key in ("text", "title", "label", "value", "placeholder"):
            if props.get(key) not in (None, ""):
                text_val = str(props[key])
                break
        matches.append(
            WidgetMatch(
                wid=str(node.get("wid") or ""),
                widget_type=str(node.get("type") or ""),
                text=text_val,
                props=dict(props),
                bounds=dict(node.get("bounds") or {}),
            )
        )
        for child in node.get("children") or []:
            _visit(child)

    _visit(inspected)
    return matches


class IntegrationDriver:
    """High-level integration driver supporting in-process App and real ADB Android devices."""

    def __init__(
        self,
        *,
        app: App | None = None,
        adb_target: AdbDeviceTarget | None = None,
        http_endpoint: str | None = None,
    ) -> None:
        self.app = app
        self.adb_target = adb_target
        self.http_endpoint = http_endpoint.rstrip("/") if http_endpoint else None
        self.steps_executed = 0

    @classmethod
    def for_screen(
        cls,
        screen: Screen,
        *,
        name: str = "IntegrationApp",
        storage_dir: Path | None = None,
    ) -> IntegrationDriver:
        """Boot an isolated :class:`App` on ``StubBridge`` ready for integration testing."""
        bridge = StubBridge(verbose=False)
        set_bridge(bridge)
        storage = str(storage_dir / "store.json") if storage_dir else None
        app = App(name, bridge=bridge, storage_path=storage)
        app.run(screen)
        return cls(app=app)

    def current_tree(self) -> dict[str, Any]:
        """Return the latest rendered widget tree from the app or device endpoint."""
        if self.app is not None:
            tree = getattr(self.app.bridge, "last_tree", None)
            if isinstance(tree, dict):
                return tree
            current = self.app.navigator.current
            if current is not None:
                return dict(current.to_dict())
            return {}
        if self.http_endpoint:
            with urllib.request.urlopen(f"{self.http_endpoint}/inspect", timeout=3.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return dict(data.get("tree") or data)
        raise RuntimeError("No app or http_endpoint configured on IntegrationDriver")

    def find_by_id(self, wid: str) -> WidgetMatch | None:
        """Find a widget by exact or generation-stripped ``wid``."""
        target = wid.strip()
        for item in _flatten_widgets(self.current_tree()):
            bare = (
                item.wid.split(":", 1)[1]
                if ":" in item.wid and item.wid.split(":", 1)[0].isdigit()
                else item.wid
            )
            if item.wid == target or bare == target:
                return item
        return None

    def find_by_text(self, text: str, *, exact: bool = False) -> WidgetMatch | None:
        """Find the first widget whose rendered label/text matches ``text``."""
        for item in _flatten_widgets(self.current_tree()):
            if exact and item.text == text:
                return item
            if not exact and text in item.text:
                return item
        return None

    def find_by_type(self, widget_type: str) -> list[WidgetMatch]:
        """Return all rendered widgets of ``widget_type``."""
        return [w for w in _flatten_widgets(self.current_tree()) if w.widget_type == widget_type]

    def tap(self, target: str | WidgetMatch) -> None:
        """Tap a widget by match, ``wid``, or visible text."""
        match = (
            target
            if isinstance(target, WidgetMatch)
            else (self.find_by_id(target) or self.find_by_text(target, exact=True))
        )
        if match is None:
            raise AssertionError(f"Widget not found for tap: {target!r}")
        self.steps_executed += 1
        if self.app is not None:
            self.app.handle_ui_event(match.wid, "press", "")
            return
        if self.http_endpoint:
            body = json.dumps({"id": match.wid, "kind": "press", "value": ""}).encode("utf-8")
            req = urllib.request.Request(
                f"{self.http_endpoint}/event",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=3.0):
                pass
            return
        if self.adb_target is not None and match.bounds:
            cx = match.bounds["x"] + max(1, match.bounds["width"] // 2)
            cy = match.bounds["y"] + max(1, match.bounds["height"] // 2)
            self.adb_target.tap_xy(cx, cy)

    def enter_text(self, target: str | WidgetMatch, text: str) -> None:
        """Type ``text`` into a text input widget."""
        match = (
            target
            if isinstance(target, WidgetMatch)
            else (self.find_by_id(target) or self.find_by_text(target))
        )
        if match is None:
            raise AssertionError(f"Widget not found for enter_text: {target!r}")
        self.steps_executed += 1
        if self.app is not None:
            self.app.handle_ui_event(match.wid, "change", text)
            return
        if self.http_endpoint:
            body = json.dumps({"id": match.wid, "kind": "change", "value": text}).encode("utf-8")
            req = urllib.request.Request(
                f"{self.http_endpoint}/event",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=3.0):
                pass

    def wait_for(
        self,
        predicate: Callable[[IntegrationDriver], bool],
        *,
        timeout_s: float = 5.0,
        poll_s: float = 0.05,
    ) -> None:
        """Poll until ``predicate(self)`` returns truthy or raise ``TimeoutError``."""
        deadline = time.monotonic() + float(timeout_s)
        while time.monotonic() < deadline:
            if predicate(self):
                return
            time.sleep(poll_s)
        raise TimeoutError(f"Condition not met within {timeout_s}s")

    def pump_and_settle(self) -> dict[str, Any]:
        """Flush pending UI jobs/dispatcher callbacks and return the settled tree."""
        if self.app is not None:
            self.app.dispatcher.drain()
            self.app.render()
        return self.current_tree()

    def capture_renderer_png(
        self,
        *,
        width: int = 360,
        height: int = 640,
        scale: float = 2.0,
    ) -> bytes:
        """Capture PNG bytes from the real device renderer (ADB) or real UI mockup renderer."""
        if self.adb_target is not None:
            return self.adb_target.screencap_png()
        tree = self.current_tree()
        from ..core.ui.mockup import render_mockup

        theme = self.app.theme if self.app is not None else None
        img = render_mockup(tree, width=width, height=height, scale=scale, theme=theme)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    def close(self) -> None:
        """Shut down the underlying test app if owned."""
        if self.app is not None:
            self.app.stop()


def renderer_golden_path(test_file: str | Path, name: str) -> Path:
    """``snapshots/<module>__<name>.renderer.png`` next to the test file."""
    test_path = Path(test_file)
    return test_path.parent / "snapshots" / f"{test_path.stem}__{name}.renderer.png"


def assert_renderer_golden(
    png_or_driver: bytes | Path | IntegrationDriver,
    test_file: str | Path,
    name: str,
    *,
    width: int = 360,
    height: int = 640,
    scale: float = 2.0,
    crop_top_px: int = 0,
    crop_bottom_px: int = 0,
    tolerance: int = 2,
    max_diff_ratio: float = 0.0,
    update: bool = False,
    ci: bool | None = None,
) -> Path:
    """Compare a screenshot from the real renderer against a golden PNG file."""
    from PIL import Image, ImageChops

    if isinstance(png_or_driver, IntegrationDriver):
        png_bytes = png_or_driver.capture_renderer_png(width=width, height=height, scale=scale)
    elif isinstance(png_or_driver, Path):
        png_bytes = png_or_driver.read_bytes()
    else:
        png_bytes = bytes(png_or_driver)

    with Image.open(io.BytesIO(png_bytes)) as raw_img:
        actual = raw_img.convert("RGB")

    if crop_top_px > 0 or crop_bottom_px > 0:
        w, h = actual.size
        top = max(0, int(crop_top_px))
        bottom = max(top + 1, h - max(0, int(crop_bottom_px)))
        actual = actual.crop((0, top, w, bottom))

    path = renderer_golden_path(test_file, snapshot_name(name))
    in_ci = running_in_ci() if ci is None else ci
    if not path.exists() and not update and in_ci:
        raise AssertionError(
            f"Renderer golden {path.name} does not exist, and CI refuses to auto-create it: "
            f"run locally with {UPDATE_ENV}=1"
        )
    if update or not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        actual.save(path)
        if not update:
            warnings.warn(
                f"Renderer golden {path.name} did not exist and has been written",
                UserWarning,
                stacklevel=2,
            )
        return path

    with Image.open(path) as golden:
        expected = golden.convert("RGB")
    differing, total = _difference(expected, actual, tolerance)
    ratio = differing / total if total else 0.0
    if ratio <= max_diff_ratio:
        return path

    new_path = path.with_name(f"{path.stem}.new.png")
    actual.save(new_path)
    diff_path = path.with_name(f"{path.stem}.diff.png")
    if expected.size == actual.size:
        diff_img = ImageChops.difference(expected, actual)
        diff_img.save(diff_path)
    raise AssertionError(
        f"Renderer golden mismatch for {path.name}: {differing}/{total} pixels differ "
        f"({ratio:.4%} > {max_diff_ratio:.4%}). New render saved to {new_path.name}"
    )


class RendererGoldenTester:
    """Reusable helper bound to a test file and optional :class:`IntegrationDriver`."""

    def __init__(
        self,
        test_file: str | Path,
        *,
        driver: IntegrationDriver | None = None,
        update: bool = False,
        tolerance: int = 2,
        max_diff_ratio: float = 0.0,
    ) -> None:
        self.test_file = Path(test_file)
        self.driver = driver
        self.update = update
        self.tolerance = tolerance
        self.max_diff_ratio = max_diff_ratio

    def assert_matches(
        self,
        name: str,
        png_or_driver: bytes | Path | IntegrationDriver | None = None,
        **kwargs: Any,
    ) -> Path:
        source = png_or_driver if png_or_driver is not None else self.driver
        if source is None:
            raise ValueError("Provide png_or_driver or bind a driver to RendererGoldenTester")
        return assert_renderer_golden(
            source,
            self.test_file,
            name,
            update=kwargs.pop("update", self.update),
            tolerance=kwargs.pop("tolerance", self.tolerance),
            max_diff_ratio=kwargs.pop("max_diff_ratio", self.max_diff_ratio),
            **kwargs,
        )
