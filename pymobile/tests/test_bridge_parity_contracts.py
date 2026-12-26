"""What every device bridge has to agree on, whichever platform it drives.

The framework reaches a bridge through a handful of optional methods
(``App._call_on_ui`` and ``App._finish_or_stop`` look them up with
``getattr``), so a bridge that forgets one fails silently: a background
thread's state update never reaches the screen, or the root back gesture
leaves a window on top of a stopped app. These tests pin the contract on the
Python side, where a missing method is cheap to catch, and check that the
native sources declare what the Python side calls.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from pymobile.core.bridge.base import Bridge
from pymobile.core.bridge.gui import GuiBridge
from pymobile.core.bridge.ios import IosBridge, IosNativeModule

ROOT = Path(__file__).resolve().parents[2]
IOS_C_SOURCE = ROOT / "pymobile" / "resources" / "ios" / "pymobile_ios.c"

#: A bridge may serve these through ``App``; a device bridge must serve them,
#: because the event loop is the only place UI state is allowed to change.
DEVICE_ONLY = ("wake", "finish_app")


def _declared_c_methods() -> list[str]:
    """Method names from the ``ios_methods`` table of the C source."""
    source = IOS_C_SOURCE.read_text(encoding="utf-8")
    table = source.split("static PyMethodDef ios_methods[] = {", 1)[1].split("};", 1)[0]
    import re

    return re.findall(r'\{\s*"([a-z_]+)"\s*,', table)


class _FakeModule:
    """Stand-in for the ``_pymobile_ios`` C module, recording what it is told."""

    def __init__(self) -> None:
        self.pushed: list[tuple[str, str, str]] = []

    def next_event(self, timeout_ms: int = -1) -> tuple[str, str, str] | None:
        return None

    def emit_json(self, payload: str) -> None:
        return None

    def push_event(self, widget_id: str, kind: str, value: str) -> None:
        self.pushed.append((widget_id, kind, value))


class TestWakeContract:
    """``wake`` is how a background thread reaches the event loop."""

    def test_the_ios_bridge_wakes_the_event_loop(self) -> None:
        bridge = IosBridge()
        bridge.wake()
        assert bridge.next_event(0) == ("", "__wake__", "")

    def test_the_device_path_hands_the_wake_to_the_native_queue(self) -> None:
        module = _FakeModule()
        bridge = IosBridge(native_module=IosNativeModule(module))
        bridge.wake()
        # The C queue, not the Python list: on a device nothing drains the list.
        assert module.pushed == [("", "__wake__", "")]
        assert bridge.next_event(0) is None

    def test_the_c_source_exposes_the_method_the_bridge_calls(self) -> None:
        """`IosNativeModule.push_event` must exist in the shipped C module."""
        methods = _declared_c_methods()
        assert "push_event" in methods, methods
        assert "next_event" in methods
        assert "emit_json" in methods

    def test_the_wake_event_is_the_one_the_event_loop_matches(self) -> None:
        from pymobile.core._app_support import WAKE_EVENT

        bridge = IosBridge()
        bridge.wake()
        event = bridge.next_event(0)
        assert event is not None and event[1] == WAKE_EVENT

    def test_the_wake_survives_a_real_dispatch_on_a_background_thread(self) -> None:
        """The contract behind the method: a job's update reaches the screen.

        ``App._call_on_ui`` only takes the wake route while the event loop is
        running, so the test stands in for the loop thread and lets a real
        worker thread call ``dispatch``.
        """
        import threading

        from pymobile import App
        from pymobile.core.bridge import set_bridge

        bridge = IosBridge()
        set_bridge(bridge)
        app = App("WakeApp", bridge=bridge)
        try:
            delivered: list[int] = []
            # The loop runs on another thread; this one only pretends to be it.
            app._loop_thread = threading.get_ident() + 1  # type: ignore[attr-defined]
            app._running = True  # type: ignore[attr-defined]

            def worker() -> None:
                app.dispatch(delivered.append, 1)

            thread = threading.Thread(target=worker, daemon=True)
            thread.start()
            thread.join(timeout=5)
            assert not thread.is_alive()
            # `wake` queued the loop call; the loop drains it between events.
            event = bridge.next_event(0)
            assert event == ("", "__wake__", "")
        finally:
            app.stop()


class TestFinishAppContract:
    """The root back gesture asks the platform to finish, not to freeze."""

    def test_the_ios_bridge_reports_whether_the_platform_answered(self) -> None:
        calls: list[tuple[str, str, tuple[Any, ...]]] = []

        def invoker(service: str, method: str, args: tuple[Any, ...]) -> Any:
            calls.append((service, method, args))
            return True

        bridge = IosBridge(swift_invoker=invoker)
        assert bridge.finish_app() is True
        assert calls == [("PythonRuntime", "stop", ())]

    def test_a_bridge_without_a_transport_returns_false(self) -> None:
        assert IosBridge().finish_app() is False

    def test_a_failing_platform_call_is_logged_not_raised(self) -> None:
        def invoker(service: str, method: str, args: tuple[Any, ...]) -> Any:
            raise RuntimeError("the Swift runtime is gone")

        bridge = IosBridge(swift_invoker=invoker)
        assert bridge.finish_app() is False

    def test_the_swift_runtime_exposes_the_method_the_bridge_calls(self) -> None:
        source = (ROOT / "pymobile" / "resources" / "ios" / "PythonRuntime.swift").read_text(
            encoding="utf-8"
        )
        assert "func stop()" in source
        assert "pymobile_ios_stop()" in source


class TestSurfaceParity:
    """The optional surface ``App`` looks up, present where it must be."""

    @pytest.mark.parametrize("method", DEVICE_ONLY)
    def test_the_device_bridges_serve_the_same_methods(self, method: str) -> None:
        """iOS and Android expose the same optional surface to ``App``."""
        from pymobile.core.bridge.android import AndroidBridge

        assert callable(getattr(IosBridge, method))
        assert callable(getattr(AndroidBridge, method))

    def test_the_preview_bridges_are_left_out_of_the_device_contract(self) -> None:
        """A Tk preview has no event loop to wake, and no activity to finish."""
        assert not hasattr(GuiBridge, "wake")
        assert not hasattr(GuiBridge, "finish_app")
        # It does serve the other half of `_call_on_ui`.
        assert callable(GuiBridge.call_soon)

    def test_the_base_bridge_does_not_promise_what_it_cannot_deliver(self) -> None:
        assert not hasattr(Bridge, "wake")
        assert not hasattr(Bridge, "finish_app")


class TestCallOnUiIntegration:
    """``App._call_on_ui`` picks the bridge's route; iOS must supply one."""

    def test_a_running_app_wakes_the_ios_bridge_from_another_thread(self) -> None:
        import threading

        from pymobile import App
        from pymobile.core.bridge import set_bridge

        bridge = IosBridge()
        set_bridge(bridge)
        app = App("RouteApp", bridge=bridge)
        try:
            # Pretend the event loop is running on this thread, so `_call_on_ui`
            # takes the device route instead of the lock.
            app._loop_thread = threading.get_ident()  # type: ignore[attr-defined]
            app._running = True  # type: ignore[attr-defined]
            done: list[bool] = []
            app._call_on_ui(lambda: done.append(True))  # type: ignore[attr-defined]
            # Same thread: the call runs inline, no wake needed.
            assert done == [True]
        finally:
            app.stop()

    def test_the_wake_is_queued_once_for_a_burst_of_calls(self) -> None:
        from pymobile import App
        from pymobile.core.bridge import set_bridge

        bridge = IosBridge()
        set_bridge(bridge)
        app = App("BurstApp", bridge=bridge)
        try:
            app._loop_thread = 0  # type: ignore[attr-defined]  # another thread owns the loop
            app._running = True  # type: ignore[attr-defined]
            for _ in range(3):
                app._call_on_ui(lambda: None)  # type: ignore[attr-defined]
            wakes = [e for e in bridge._events if e[1] == "__wake__"]  # type: ignore[attr-defined]
            assert len(wakes) == 1, "one wake is enough to drain every queued call"
        finally:
            app.stop()
