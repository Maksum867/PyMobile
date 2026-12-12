"""Tests for Android integration_test runner and real-renderer golden screenshots."""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

import pytest

pytest.importorskip("PIL", reason="Pillow is not installed")
from PIL import Image, ImageDraw

from pymobile import Button, Column, Label, Screen, TextInput
from pymobile.testing import (
    AdbDeviceTarget,
    IntegrationDriver,
    RendererGoldenTester,
    assert_renderer_golden,
)


class _CounterFlowScreen(Screen):
    title = "Counter Integration"

    def __init__(self) -> None:
        super().__init__()
        self.count = 0
        self.note = ""

    def build(self) -> Column:
        return Column(
            Label(f"Count: {self.count}", id="count-label"),
            TextInput(
                value=self.note, placeholder="Enter note", id="note-input", on_change=self._on_note
            ),
            Button("Add One", id="add-btn", on_press=self._on_add),
            spacing=12,
        )

    def _on_note(self, text: str) -> None:
        self.note = text

    def _on_add(self) -> None:
        self.count += 1
        self.refresh()


def _make_png(
    color: tuple[int, int, int], *, width: int = 120, height: int = 200, bar: bool = False
) -> bytes:
    img = Image.new("RGB", (width, height), color)
    if bar:
        draw = ImageDraw.Draw(img)
        draw.rectangle([0, 0, width, 23], fill=(255, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_integration_driver_finds_widgets_enters_text_taps_and_waits(tmp_path: Path) -> None:
    driver = IntegrationDriver.for_screen(_CounterFlowScreen(), storage_dir=tmp_path)
    try:
        assert driver.find_by_id("count-label") is not None
        assert driver.find_by_text("Add One") is not None
        assert len(driver.find_by_type("Button")) == 1

        driver.enter_text("note-input", "hello device")
        driver.tap("Add One")
        driver.wait_for(lambda d: d.find_by_text("Count: 1") is not None)
        tree = driver.pump_and_settle()
        assert tree is not None
        assert driver.steps_executed == 2
    finally:
        driver.close()


def test_adb_device_target_launches_taps_and_captures_real_screencap_png() -> None:
    commands: list[list[str]] = []
    png = _make_png((20, 120, 220))

    def _fake_adb(cmd: list[str]) -> subprocess.CompletedProcess[bytes]:
        commands.append(cmd)
        if "get-state" in cmd:
            return subprocess.CompletedProcess(cmd, 0, b"device\n", b"")
        if "screencap" in cmd:
            return subprocess.CompletedProcess(cmd, 0, png, b"")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    target = AdbDeviceTarget(
        package="com.example.demo",
        serial="emulator-5554",
        adb_path="adb",
        runner=_fake_adb,
    )
    assert target.is_connected() is True
    assert target.launch_app() is True
    assert target.tap_xy(100, 250) is True
    assert target.screencap_png().startswith(b"\x89PNG")
    assert ["adb", "-s", "emulator-5554", "exec-out", "screencap", "-p"] in commands


def test_renderer_golden_creates_matches_and_reports_pixel_diffs(tmp_path: Path) -> None:
    fake_test_file = tmp_path / "test_screen_golden.py"
    driver = IntegrationDriver.for_screen(_CounterFlowScreen(), storage_dir=tmp_path)
    try:
        tester = RendererGoldenTester(fake_test_file, driver=driver)
        with pytest.warns(UserWarning, match="did not exist"):
            golden_path = tester.assert_matches("initial", ci=False)
        assert golden_path.is_file()

        # Matching screenshot passes with zero warnings
        tester.assert_matches("initial", ci=True)

        # Mutate screen -> renderer output differs -> AssertionError + diff PNG
        driver.tap("add-btn")
        with pytest.raises(AssertionError, match="Renderer golden mismatch"):
            tester.assert_matches("initial", ci=True)
        assert golden_path.with_name(f"{golden_path.stem}.diff.png").is_file()
        assert golden_path.with_name(f"{golden_path.stem}.new.png").is_file()
    finally:
        driver.close()


def test_assert_renderer_golden_crops_changing_status_bar_and_enforces_ci_guard(
    tmp_path: Path,
) -> None:
    fake_test_file = tmp_path / "test_adb_golden.py"
    baseline = _make_png((30, 40, 50), bar=False)
    changed_status_bar = _make_png((30, 40, 50), bar=True)

    with pytest.raises(AssertionError, match="CI refuses to auto-create"):
        assert_renderer_golden(baseline, fake_test_file, "home", ci=True)

    assert_renderer_golden(baseline, fake_test_file, "home", crop_top_px=24, update=True)
    # Top 24px changed from dark to bright red, but cropping ignores status bar clock/icons.
    assert_renderer_golden(
        changed_status_bar,
        fake_test_file,
        "home",
        crop_top_px=24,
        ci=True,
    )
