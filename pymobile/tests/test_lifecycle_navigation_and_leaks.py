"""Regression tests for lifecycle, state restoration, navigation, and leak fixes."""

from __future__ import annotations

import gc
import json
import weakref
from pathlib import Path
from typing import Any

import pytest

from pymobile import (
    App,
    BottomNavigation,
    Button,
    Checkbox,
    Chip,
    ColorPicker,
    Column,
    Computed,
    Countdown,
    DatePicker,
    DateRangePicker,
    Dropdown,
    ExpansionPanel,
    Label,
    MultiSelect,
    PageView,
    Pagination,
    RadioButton,
    RadioGroup,
    RangeSlider,
    RatingBar,
    Screen,
    SearchBar,
    SegmentedButtons,
    SignaturePad,
    Slider,
    Stepper,
    Switch,
    TabView,
    TagInput,
    TextInput,
    TimePicker,
    Value,
    Widget,
)
from pymobile.core.api.ble import BleManager
from pymobile.core.bridge.android import AndroidBridge
from pymobile.core.events import EventBus
from pymobile.core.scheduler import Scheduler
from pymobile.resources import resource_path
from pymobile.testing import StubBridge


class _RecordingBridge(StubBridge):
    def __init__(self) -> None:
        super().__init__(verbose=False)
        self.rendered: list[dict[str, Any]] = []

    def render(self, tree: dict[str, Any]) -> None:
        self.rendered.append(tree)
        super().render(tree)


def _make_app(tmp_path: Path, **kwargs: Any) -> tuple[App, _RecordingBridge]:
    bridge = _RecordingBridge()
    app = App(
        "Hardening",
        bridge=bridge,
        storage_path=tmp_path / "store.json",
        **kwargs,
    )
    return app, bridge


def _find_node(tree: dict[str, Any], suffix: str) -> dict[str, Any] | None:
    wid = str(tree.get("id", ""))
    if wid == suffix or wid.endswith(f":{suffix}"):
        return tree
    for child in tree.get("children", ()):
        if isinstance(child, dict):
            found = _find_node(child, suffix)
            if found is not None:
                return found
    return None


# ---------------------------------------------------------------------------
# 1. Rotation, theme changes, backgrounding, Activity teardown
# ---------------------------------------------------------------------------


def test_orientation_event_deduplicates_and_keeps_state(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path)
    seen: list[str | None] = []
    app.on("app:orientation", lambda ev: seen.append(ev.source))

    class Form(Screen):
        def build(self) -> Widget:
            return Column(TextInput(id="note"), Switch(True, id="flag"))

    try:
        screen = Form()
        app.run(screen)
        assert app.orientation is None
        screen.find("note").set_value("keep me")  # type: ignore[union-attr]
        screen.find("flag").set_checked(False)  # type: ignore[union-attr]

        app.handle_ui_event("", "orientation", "landscape")
        app.handle_ui_event("", "orientation", "landscape")
        screen.refresh()
        app.handle_ui_event("", "orientation", "portrait")

        assert seen == ["landscape", "portrait"]
        assert app.orientation == "portrait"
        assert screen.find("note").value == "keep me"  # type: ignore[union-attr]
        assert screen.find("flag").checked is False  # type: ignore[union-attr]
    finally:
        app.stop()


def test_theme_change_in_background_applies_without_rendering_until_resume(
    tmp_path: Path,
) -> None:
    app, bridge = _make_app(tmp_path, follow_system_theme=True)
    changes: list[str] = []

    class Form(Screen):
        def build(self) -> Widget:
            return Column(
                TextInput("initial", id="title", on_change=changes.append),
                Switch(True, id="enabled", on_toggle=lambda v: changes.append(str(v))),
            )

    try:
        screen = Form()
        app.run(screen)
        screen.find("title").set_value("")  # type: ignore[union-attr]
        screen.find("enabled").set_checked(False)  # type: ignore[union-attr]
        changes.clear()

        app._lifecycle("stop")
        frames_while_stopped = len(bridge.rendered)

        # System theme changes while the window is stopped.
        app.handle_ui_event("", "theme", "dark")
        assert app.system_is_dark is True
        assert app.theme.name == "dark"
        # No redundant bridge render while the window is stopped.
        assert len(bridge.rendered) == frames_while_stopped

        app._lifecycle("resume")
        assert len(bridge.rendered) > frames_while_stopped
        assert bridge.last_tree is not None and bridge.last_tree["theme"]["dark"] is True
        assert screen.find("title").value == ""  # type: ignore[union-attr]
        assert screen.find("enabled").checked is False  # type: ignore[union-attr]
        # Restoring state across theme switch and resume must not fire callbacks.
        assert changes == []
    finally:
        app.stop()


def test_duplicate_stop_destroy_and_resume_are_idempotent(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path)
    events: list[str] = []

    class Tracked(Screen):
        def build(self) -> Widget:
            return Column(TextInput(id="draft"))

        def on_stop(self) -> None:
            events.append("stop")

        def on_start(self) -> None:
            events.append("start")

    try:
        screen = Tracked()
        app.run(screen)
        screen.find("draft").set_value("v1")  # type: ignore[union-attr]

        app._lifecycle("stop")
        screen.find("draft").set_value("v2")  # type: ignore[union-attr]
        app._lifecycle("destroy")
        app._lifecycle("stop")
        assert events == ["stop"]

        # Duplicate stop/destroy still refreshes the persisted snapshot.
        saved = json.loads((tmp_path / "store.json").read_text(encoding="utf-8"))
        assert saved["pymobile.state"]["0"]["draft"]["value"] == "v2"

        app._lifecycle("resume")
        app._lifecycle("resume")
        assert events == ["stop", "start"]
    finally:
        app.stop()


def test_save_state_phase_persists_without_stopping_input_or_on_stop(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path)
    stops = 0
    taps = 0

    class PreApi28(Screen):
        def build(self) -> Widget:
            return Column(
                TextInput(id="draft"),
                Button("Tap", id="tap", on_press=self._tap),
            )

        def _tap(self) -> None:
            nonlocal taps
            taps += 1

        def on_stop(self) -> None:
            nonlocal stops
            stops += 1

    try:
        screen = PreApi28()
        app.run(screen)
        screen.find("draft").set_value("early")  # type: ignore[union-attr]
        app._lifecycle("save_state")
        assert stops == 0
        saved = json.loads((tmp_path / "store.json").read_text(encoding="utf-8"))
        assert saved["pymobile.state"]["0"]["draft"]["value"] == "early"

        app.handle_ui_event("tap", "press", "")
        assert taps == 1
    finally:
        app.stop()


def test_clearing_edited_field_removes_stale_saved_state(tmp_path: Path) -> None:
    store = tmp_path / "store.json"

    class Note(Screen):
        def build(self) -> Widget:
            return Column(TextInput(id="note"))

    first, _ = _make_app(tmp_path)
    try:
        s1 = Note()
        first.run(s1)
        s1.find("note").set_value("secret draft")  # type: ignore[union-attr]
        first._lifecycle("stop")
        assert "pymobile.state" in json.loads(store.read_text(encoding="utf-8"))

        first._lifecycle("resume")
        s1.find("note").set_value("")  # type: ignore[union-attr]
        first._lifecycle("stop")
        payload = json.loads(store.read_text(encoding="utf-8"))
        assert "pymobile.state" not in payload
    finally:
        first.stop()

    second, _ = _make_app(tmp_path)
    try:
        s2 = Note()
        second.run(s2)
        assert s2.find("note").value == ""  # type: ignore[union-attr]
    finally:
        second.stop()


def test_events_after_stop_are_ignored_and_system_events_work_while_backgrounded(
    tmp_path: Path,
) -> None:
    app, _ = _make_app(tmp_path)
    seen: list[str] = []

    class Home(Screen):
        def build(self) -> Widget:
            return Button("Go", id="go", on_press=lambda: seen.append("press"))

    app.on("app:deep_link", lambda ev: seen.append(f"link:{ev.source}"))
    app.on("app:locale", lambda ev: seen.append(f"locale:{ev.source}"))
    try:
        app.run(Home())
        app._lifecycle("stop")
        app.handle_ui_event("go", "press", "")
        app.handle_ui_event("", "deep_link", "myapp://open/42")
        app.handle_ui_event("", "locale", "uk-UA")
        assert seen == ["link:myapp://open/42", "locale:uk-UA"]
    finally:
        app.stop()

    # Once App.stop() has run, every event is dropped.
    app.handle_ui_event("go", "press", "")
    app.handle_ui_event("", "deep_link", "myapp://after-stop")
    assert seen == ["link:myapp://open/42", "locale:uk-UA"]


# ---------------------------------------------------------------------------
# 2. Process restoration (first frame, multi-screen stack, branch mismatch)
# ---------------------------------------------------------------------------


def test_first_frame_and_multi_screen_stack_restore_after_process_death(
    tmp_path: Path,
) -> None:
    mounted_value: list[str] = []

    class Home(Screen):
        def build(self) -> Widget:
            return Column(TextInput(id="home_query"))

        def on_mount(self) -> None:
            mounted_value.append(self.find("home_query").value)  # type: ignore[union-attr]

    class Editor(Screen):
        def build(self) -> Widget:
            return Column(TextInput(id="body"), Stepper(1, id="qty"))

    class Other(Screen):
        def build(self) -> Widget:
            return Column(TextInput(id="body"))

    first, _ = _make_app(tmp_path)
    try:
        home = Home()
        first.run(home)
        home.find("home_query").set_value("invoices")  # type: ignore[union-attr]
        editor = first.push(Editor())
        editor.find("body").set_value("unsaved paragraph")  # type: ignore[union-attr]
        editor.find("qty").set_value(5)  # type: ignore[union-attr]
        # Even if covered Home was detached by notify_data_changed(), its state
        # must survive save_state()!
        first.notify_data_changed()
        first._lifecycle("stop")
    finally:
        first.stop()

    # Restart 1: matching stack restores Home on frame #1 and Editor on push.
    mounted_value.clear()
    second, bridge2 = _make_app(tmp_path)
    try:
        revived_home = Home()
        second.run(revived_home)
        assert mounted_value == ["invoices"]
        first_node = _find_node(bridge2.rendered[0], "home_query")
        assert first_node is not None and first_node["props"]["value"] == "invoices"

        revived_editor = second.push(Editor())
        assert revived_editor.find("body").value == "unsaved paragraph"  # type: ignore[union-attr]
        assert revived_editor.find("qty").value == 5  # type: ignore[union-attr]
    finally:
        second.stop()

    # Restart 2: navigating to a *different* screen class at depth 1 drops
    # stale depth-1 snapshots instead of leaking Editor's text into Other.
    third, _ = _make_app(tmp_path)
    try:
        third.run(Home())
        other = third.push(Other())
        assert other.find("body").value == ""  # type: ignore[union-attr]
        third.pop()
        later_editor = third.push(Editor())
        assert later_editor.find("body").value == ""  # type: ignore[union-attr]
    finally:
        third.stop()


def test_resetting_root_clears_stale_pending_restore(tmp_path: Path) -> None:
    class Home(Screen):
        def build(self) -> Widget:
            return Column(TextInput(id="q"))

    class Editor(Screen):
        def build(self) -> Widget:
            return Column(TextInput(id="body"))

    class StepTwo(Screen):
        def build(self) -> Widget:
            return Column(TextInput(id="final"))

    class Login(Screen):
        def build(self) -> Widget:
            return Label("login")

    first, _ = _make_app(tmp_path)
    try:
        first.run(Home())
        ed = first.push(Editor())
        ed.find("body").set_value("old session")  # type: ignore[union-attr]
        st = first.push(StepTwo())
        st.find("final").set_value("deep secret")  # type: ignore[union-attr]
        first._lifecycle("stop")
    finally:
        first.stop()

    second, _ = _make_app(tmp_path)
    try:
        second.run(Home())
        # Reset from depth 2 (after restoring Editor, before opening StepTwo).
        second.push(Editor())
        second.navigator.reset(Login())
        ed2 = second.push(Editor())
        st2 = second.push(StepTwo())
        assert ed2.find("body").value == ""  # type: ignore[union-attr]
        assert st2.find("final").value == ""  # type: ignore[union-attr]
    finally:
        second.stop()


# ---------------------------------------------------------------------------
# 3. Widget state coverage + silent restore (no spurious callbacks)
# ---------------------------------------------------------------------------


def test_all_interactive_widgets_survive_rebuild_and_process_restore_silently(
    tmp_path: Path,
) -> None:
    fired: list[str] = []

    class KitchenSink(Screen):
        def build(self) -> Widget:
            return Column(
                TextInput("prefilled", id="ti", on_change=lambda v: fired.append(f"ti:{v}")),
                Switch(True, id="sw", on_toggle=lambda v: fired.append(f"sw:{v}")),
                Checkbox(True, id="cb", on_toggle=lambda v: fired.append(f"cb:{v}")),
                Slider(10, minimum=0, maximum=100, id="sl", on_change=lambda v: fired.append("sl")),
                RatingBar(1, id="rb", on_change=lambda v: fired.append("rb")),
                Dropdown(["a", "b"], id="dd", on_select=lambda v: fired.append("dd")),
                Chip("Tag", id="ch"),
                Stepper(2, id="st", on_change=lambda v: fired.append("st")),
                SearchBar("", id="sb", on_change=lambda v: fired.append("sb")),
                RadioGroup(
                    RadioButton("One", selected=True, id="r1"),
                    RadioButton("Two", id="r2"),
                    id="rg",
                    on_select=lambda v: fired.append("rg"),
                ),
                SegmentedButtons(["x", "y"], id="seg", on_select=lambda v: fired.append("seg")),
                RangeSlider(10, 90, id="rs", on_change=lambda v: fired.append("rs")),
                PageView(Label("p0"), Label("p1"), id="pv", on_select=lambda v: fired.append("pv")),
                BottomNavigation(["h", "s"], id="bn", on_select=lambda v: fired.append("bn")),
                DatePicker("2026-01-01", id="dp", on_change=lambda v: fired.append("dp")),
                TimePicker("08:00", id="tp", on_change=lambda v: fired.append("tp")),
                TagInput(["alpha"], id="tags", on_change=lambda v: fired.append("tags")),
                SignaturePad(id="sig", on_change=lambda v: fired.append("sig")),
                TabView(
                    {"t1": Label("1"), "t2": Label("2")},
                    id="tv",
                    on_select=lambda v: fired.append("tv"),
                ),
                ExpansionPanel(
                    "Details",
                    Label("body"),
                    id="ep",
                    on_toggle=lambda v: fired.append("ep"),
                ),
                MultiSelect(["k1", "k2"], id="cg", on_change=lambda v: fired.append("cg")),
                DateRangePicker(id="drp", on_change=lambda v: fired.append("drp")),
                Pagination(total_pages=5, id="pg", on_change=lambda v: fired.append("pg")),
                ColorPicker(
                    ["#112233", "#445566"],
                    id="cp",
                    on_change=lambda v: fired.append("cp"),
                ),
            )

    def _assert_restored(scr: Screen) -> None:
        assert scr.find("ti").value == ""  # type: ignore[union-attr]
        assert scr.find("sw").checked is False  # type: ignore[union-attr]
        assert scr.find("cb").checked is False  # type: ignore[union-attr]
        assert scr.find("sl").value == 75.0  # type: ignore[union-attr]
        assert scr.find("rb").rating == 4.5  # type: ignore[union-attr]
        assert scr.find("dd").value == "b"  # type: ignore[union-attr]
        assert scr.find("ch").selected is True  # type: ignore[union-attr]
        assert scr.find("st").value == 9  # type: ignore[union-attr]
        assert scr.find("sb").value == "kyiv"  # type: ignore[union-attr]
        assert scr.find("rg").value == "Two"  # type: ignore[union-attr]
        assert scr.find("r1").selected is False  # type: ignore[union-attr]
        assert scr.find("r2").selected is True  # type: ignore[union-attr]
        assert scr.find("seg").value == "y"  # type: ignore[union-attr]
        assert scr.find("rs").value == (25.0, 60.0)  # type: ignore[union-attr]
        assert scr.find("pv").value == 1  # type: ignore[union-attr]
        assert scr.find("bn").value == "s"  # type: ignore[union-attr]
        assert scr.find("dp").value == "2026-12-05"  # type: ignore[union-attr]
        assert scr.find("tp").value == "19:45"  # type: ignore[union-attr]
        assert scr.find("tags").tags == ("alpha", "beta")  # type: ignore[union-attr]
        assert scr.find("sig").strokes == [[(0.1, 0.2), (0.8, 0.9)]]  # type: ignore[union-attr]
        assert scr.find("tv").value == "t2"  # type: ignore[union-attr]
        assert scr.find("ep").expanded is True  # type: ignore[union-attr]
        assert scr.find("cg").value == ("k2",)  # type: ignore[union-attr]
        assert scr.find("drp").value == ("2026-12-01", "2026-12-05")  # type: ignore[union-attr]
        assert scr.find("pg").current == 4  # type: ignore[union-attr]
        assert scr.find("cp").value == "#445566"  # type: ignore[union-attr]

    app1, _ = _make_app(tmp_path)
    try:
        s1 = KitchenSink()
        app1.run(s1)
        # Untouched widgets should write nothing to disk.
        app1._lifecycle("stop")
        assert not (tmp_path / "store.json").exists()
        app1._lifecycle("resume")

        s1.find("ti").set_value("")  # type: ignore[union-attr]
        s1.find("sw").set_checked(False)  # type: ignore[union-attr]
        s1.find("cb").set_checked(False)  # type: ignore[union-attr]
        s1.find("sl").set_value(75)  # type: ignore[union-attr]
        s1.find("rb").set_value(4.5)  # type: ignore[union-attr]
        s1.find("dd").select("b")  # type: ignore[union-attr]
        s1.find("ch").set_selected(True)  # type: ignore[union-attr]
        s1.find("st").set_value(9)  # type: ignore[union-attr]
        s1.find("sb").set_value("kyiv")  # type: ignore[union-attr]
        s1.find("rg").select("Two")  # type: ignore[union-attr]
        s1.find("seg").select("y")  # type: ignore[union-attr]
        s1.find("rs").set_value((25, 60))  # type: ignore[union-attr]
        s1.find("pv").select(1)  # type: ignore[union-attr]
        s1.find("bn").select("s")  # type: ignore[union-attr]
        s1.find("dp").set_value("2026-12-05")  # type: ignore[union-attr]
        s1.find("tp").set_value("19:45")  # type: ignore[union-attr]
        s1.find("tags").add_tag("beta")  # type: ignore[union-attr]
        s1.find("sig")._ui_set_value("[[[0.1, 0.2], [0.8, 0.9]]]")  # type: ignore[union-attr]
        s1.find("tv").select("t2")  # type: ignore[union-attr]
        s1.find("ep").set_expanded(True)  # type: ignore[union-attr]
        s1.find("cg").set_value(["k2"])  # type: ignore[union-attr]
        s1.find("drp").set_value(("2026-12-01", "2026-12-05"))  # type: ignore[union-attr]
        s1.find("pg").select(4)  # type: ignore[union-attr]
        s1.find("cp").select("#445566")  # type: ignore[union-attr]

        fired.clear()
        s1.refresh()
        assert fired == []
        _assert_restored(s1)

        app1._lifecycle("stop")
    finally:
        app1.stop()

    app2, _ = _make_app(tmp_path)
    try:
        fired.clear()
        s2 = KitchenSink()
        app2.run(s2)
        assert fired == []
        _assert_restored(s2)
    finally:
        app2.stop()


# ---------------------------------------------------------------------------
# 4. Stable navigation & lifecycle safety
# ---------------------------------------------------------------------------


def test_pop_preserves_state_of_widgets_created_inside_build(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path)

    class Home(Screen):
        def build(self) -> Widget:
            return Column(SearchBar(id="filter"), Switch(True, id="active"))

    class Details(Screen):
        def build(self) -> Widget:
            return Label("details")

    try:
        home = Home()
        app.run(home)
        home.find("filter").set_value("urgent")  # type: ignore[union-attr]
        home.find("active").set_checked(False)  # type: ignore[union-attr]
        app.push(Details())
        app.pop()
        assert home.find("filter").value == "urgent"  # type: ignore[union-attr]
        assert home.find("active").checked is False  # type: ignore[union-attr]
    finally:
        app.stop()


def test_redirect_inside_on_mount_and_on_show_skips_stale_hooks(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path)
    trace: list[str] = []

    class Login(Screen):
        def build(self) -> Widget:
            return Label("login")

        def on_show(self) -> None:
            trace.append("login:show")

    class Protected(Screen):
        def build(self) -> Widget:
            return Label("secret")

        def on_mount(self) -> None:
            trace.append("protected:mount")
            self.app.replace(Login())

        def on_show(self) -> None:
            trace.append("protected:show")

    class Home(Screen):
        def build(self) -> Widget:
            return Label("home")

    try:
        app.run(Home())
        app.push(Protected())
        assert isinstance(app.screen, Login)
        assert app.navigator.depth == 2
        assert trace == ["protected:mount", "login:show"]
    finally:
        app.stop()


def test_push_rolls_back_state_when_on_hide_or_on_mount_raises(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path)
    bus_before = 0

    class Root(Screen):
        fail_hide = False

        def build(self) -> Widget:
            return Label("root")

        def on_hide(self) -> None:
            if self.fail_hide:
                raise RuntimeError("hide boom")

    class BadMount(Screen):
        def build(self) -> Widget:
            return Label("bad")

        def on_mount(self) -> None:
            self.on("custom", lambda _e: None)
            raise RuntimeError("mount boom")

    try:
        root = Root()
        app.run(root)
        bus_before = len(app.events)

        root.fail_hide = True
        with pytest.raises(RuntimeError, match="hide boom"):
            app.push(BadMount())
        assert app.screen is root
        assert root.is_current is True
        assert app.navigator.depth == 1

        root.fail_hide = False
        bad = BadMount()
        with pytest.raises(RuntimeError, match="mount boom"):
            app.push(bad)
        assert app.screen is root
        assert root.is_current is True
        assert app.navigator.depth == 1
        assert bad.mounted is False
        assert bad._root is None
        assert len(app.events) == bus_before
    finally:
        app.stop()


def test_popped_screen_detaches_tree_stops_countdown_and_can_be_repushed(
    tmp_path: Path,
) -> None:
    app, _ = _make_app(tmp_path)

    class Home(Screen):
        def build(self) -> Widget:
            return Label("home")

    class TimerScreen(Screen):
        def build(self) -> Widget:
            self.cd = Countdown(30, id="cd")
            return self.cd

    try:
        app.run(Home())
        ts = app.push(TimerScreen())
        cd = ts.cd
        cd.start()
        assert cd.running is True

        app.pop()
        assert cd.running is False
        assert ts._root is None

        # Re-pushing a detached screen resets _detached and mounts cleanly.
        app.push(ts)
        assert ts.is_current is True
        assert ts.app is app
    finally:
        app.stop()


# ---------------------------------------------------------------------------
# 5. Memory leaks & stale event handlers
# ---------------------------------------------------------------------------


def test_scheduler_forgets_cancelled_timers_and_releases_references() -> None:
    scheduler = Scheduler()
    try:
        h1 = scheduler.set_timeout(60_000, lambda: None)
        h2 = scheduler.set_interval(60_000, lambda: None, drift_correction=False)
        h3 = scheduler.set_interval(60_000, lambda: None, drift_correction=True)
        assert len(scheduler._handles) == 3

        h1.cancel()
        h2.cancel()
        h3.cancel()
        assert len(scheduler._handles) == 0
        assert h1._timer is None and h2._timer is None and h3._timer is None
    finally:
        scheduler.cancel_all()


def test_event_bus_skips_mid_dispatch_cancellations_and_releases_refs() -> None:
    bus = EventBus()
    calls: list[str] = []

    class Holder:
        def handle(self, _ev: Any) -> None:
            calls.append("second")

    holder = Holder()
    holder_ref = weakref.ref(holder)
    sub_b: list[Any] = []
    bus.on("go", lambda _ev: (calls.append("first"), sub_b[0].cancel()))
    sub_b.append(bus.on("go", holder.handle))
    bus.emit("go")
    assert calls == ["first"]

    # Subscription.cancel() drops references to bus and handler.
    assert sub_b[0]._bus is None
    assert sub_b[0]._handler is None
    del holder
    gc.collect()
    assert holder_ref() is None

    # off() and clear() mid-dispatch also stop remaining handlers from firing.
    bus_off = EventBus()
    seen_off: list[str] = []

    def second(_ev: Any) -> None:
        seen_off.append("second")

    bus_off.on("ev", lambda _ev: (seen_off.append("first"), bus_off.off("ev", second)))
    bus_off.on("ev", second)
    bus_off.emit("ev")
    assert seen_off == ["first"]

    bus_clear = EventBus()
    seen_clear: list[str] = []
    bus_clear.on("ev", lambda _ev: (seen_clear.append("first"), bus_clear.clear()))
    bus_clear.on("ev", lambda _ev: seen_clear.append("second"))
    bus_clear.emit("ev")
    assert seen_clear == ["first"]


def test_value_and_computed_bindings_do_not_leak_retired_widgets() -> None:
    counter = Value(1)
    doubled = Computed(lambda: counter.value * 2)

    lbl1 = Label("0")
    lbl2 = Label("0")
    ref1 = weakref.ref(lbl1)
    ref2 = weakref.ref(lbl2)

    counter.bind(lbl1, "text", transform=str)
    doubled.bind(lbl2, "text", transform=str)
    assert lbl1.text == "1"
    assert lbl2.text == "2"

    del lbl1, lbl2
    gc.collect()
    assert ref1() is None
    assert ref2() is None
    assert len(counter._dependents) == 1  # only `doubled` remains
    assert len(doubled._dependents) == 0


def test_computed_clears_sources_and_rate_limited_cancel_unsubscribes() -> None:
    flag = Value(True)
    left = Value(10)
    right = Value(20)
    derived = Computed(lambda: left.value if flag.value else right.value)

    for i in range(50):
        left.value = i
    assert len(derived._sources) == 2  # flag + left (no duplicate accumulation)

    flag.value = False
    assert len(derived._sources) == 2  # flag + right
    assert derived.value == 20
    assert len(left._dependents) == 0  # detached unused branch

    derived.dispose()
    assert len(flag._dependents) == 0
    assert len(right._dependents) == 0

    src = Value("a")
    debounced = src.debounce(50)
    assert len(src._dependents) == 1
    debounced.cancel()
    assert len(src._dependents) == 0
    src.value = "b"
    assert debounced.value == "a"


def test_stop_drops_late_callbacks_and_releases_service_listeners(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path)
    late_ran = False

    def late() -> None:
        nonlocal late_ran
        late_ran = True

    class Home(Screen):
        def build(self) -> Widget:
            return Label("home")

    app.run(Home())
    app.location.watch(lambda _fix: None, request_permission=False)
    app.connectivity.on_change(lambda _st: None)
    app.deep_links.on_link(lambda _ln: None)
    app.nfc.on_tag(lambda _t: None)
    app.push_notifications.on_message(lambda _m: None)
    app.push_notifications.on_token_refresh(lambda _tok: None)
    app.ble.start_scan(lambda _dev: None, request_permission=False)
    wrapped = app._on_ui(late)

    app.stop()
    wrapped()
    app._deliver(late)

    assert late_ran is False
    assert app._last_visible_screen is None
    assert app._ui_calls == []
    assert not app.location._watchers
    assert not app.ble._scan_callbacks
    assert not app.connectivity._callbacks
    assert not app.deep_links._callbacks
    assert not app.nfc._callbacks
    assert not app.push_notifications._message_callbacks
    assert not app.push_notifications._token_callbacks


def test_ble_stop_scan_clears_callbacks() -> None:
    ble = BleManager(StubBridge(verbose=False))
    ble.start_scan(lambda _d: None)
    assert len(ble._scan_callbacks) == 1
    ble.stop_scan()
    assert ble._scan_callbacks == []


def test_android_bridge_drops_late_rpc_result_for_expired_call() -> None:
    bridge = AndroidBridge.with_native(object())
    bridge._record_service_result("__svc_999", json.dumps({"ok": True, "value": "stale"}))
    assert bridge._service_results == {}


# ---------------------------------------------------------------------------
# 6. Android Java lifecycle & leak contract assertions
# ---------------------------------------------------------------------------


def test_android_java_lifecycle_and_cleanup_contracts() -> None:
    activity = resource_path("android", "java", "MainActivity.java").read_text(encoding="utf-8")
    for snippet in (
        "protected void onStart()",
        "protected void onStop()",
        "protected void onSaveInstanceState(Bundle outState)",
        'Native.dispatchEvent("", "__lifecycle__", "save_state")',
        'Native.dispatchEvent("", "__lifecycle__", "resume")',
        'Native.dispatchEvent("", "orientation"',
        'Native.dispatchEvent("", "deep_link"',
        "settleActiveTransitions()",
        "syncSystemThemeIfChanged()",
        "ui.removeCallbacksAndMessages(null)",
        "builder.dispose()",
        "cancelPendingPermissions()",
        "MediaServices.cancelPendingPicks()",
        "builder.scrollSerials.clear()",
        "private static volatile CountDownLatch resumedLatch",
        "isWindowGone()",
    ):
        assert snippet in activity, f"missing in MainActivity.java: {snippet}"

    runtime = resource_path("android", "java", "PythonRuntime.java").read_text(encoding="utf-8")
    assert "private static volatile State state" in runtime

    builder = resource_path("android", "java", "ViewBuilder.java").read_text(encoding="utf-8")
    assert "void dispose()" in builder

    overlays = resource_path("android", "java", "ViewOverlays.java").read_text(encoding="utf-8")
    assert "void dispose()" in overlays
    assert "host.window.dismiss()" in overlays
    assert "state.headerAnimator.cancel()" in overlays
    assert "state.velocity.recycle()" in overlays

    media = resource_path("android", "java", "MediaServices.java").read_text(encoding="utf-8")
    assert "static void cancelPendingPicks()" in media

    location = resource_path("android", "services", "LocationService.java").read_text(
        encoding="utf-8"
    )
    assert "getApplicationContext()" in location
    assert "private static Context appContext;" in location
