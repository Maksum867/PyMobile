"""Contracts of the experimental iOS renderer, checked without a Mac.

CI has no macOS runner, so the Swift sources are never compiled there. A typo
in a `switch` branch, a widget the renderer forgot, or a C function that no
longer matches its header would then only surface on someone's phone. These
tests parse the sources instead — the same approach the Android renderer's
tests use for `ViewBuilder.java` — and hold them to what Python actually sends.

They cannot prove the Swift compiles. They do prove the renderer knows every
widget type, that both halves of the bridge agree on the event vocabulary, and
that the C shim stays in sync with its own header.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

import pymobile
from pymobile import App, Column, Label, Screen, StubBridge
from pymobile.core.bridge import IosBridge
from pymobile.core.bridge.ios import IosNativeModule
from pymobile.core.ui.registry import WIDGET_CAPABILITIES

IOS = Path(__file__).resolve().parents[1] / "resources" / "ios"


def _read(name: str) -> str:
    return (IOS / name).read_text(encoding="utf-8")


def _app_source() -> str:
    """Every Python source that makes up :class:`~pymobile.App`.

    ``App`` is assembled from mixins that live next to ``app.py``, so a contract
    about what ``App`` handles has to read all of them.
    """
    core = Path(pymobile.__file__).resolve().with_name("core")
    parts = [core / "app.py", *sorted(core.glob("_app_*.py"))]
    return "\n".join(path.read_text(encoding="utf-8") for path in parts)


def _rendered_types() -> set[str]:
    """Every widget type Python can put into a tree.

    The registry is the framework's own list (``WIDGET_CAPABILITIES``), so a
    widget added to it fails here until the renderer handles it.
    """
    return {capability.type_name for capability in WIDGET_CAPABILITIES}


def _swift_cases(source: str) -> set[str]:
    """Type names the renderer switches on, quoted literals only.

    A branch may list several names (`case "Column", "Card":`), so every quoted
    literal of the case line counts — reading only the first one is how a
    missing branch stayed invisible here.
    """
    names: set[str] = set()
    for line in source.splitlines():
        stripped = line.strip()
        if not stripped.startswith("case "):
            continue
        names.update(re.findall(r'"([A-Za-z]+)"', stripped.split(":", 1)[0]))
    return names


def _swift_code(path: Path) -> str:
    """Swift source with comment lines removed: prose may name a literal."""
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("//"):
            continue
        lines.append(line)
    return "\n".join(lines)


def _renderer_dispatch() -> str:
    """The `switch node.type` block of the main renderer."""
    source = _read("SwiftRenderer.swift")
    start = source.index("private var content: some View")
    return source[start:]


def test_the_renderer_handles_every_widget_type_the_registry_offers() -> None:
    cases = _swift_cases(_renderer_dispatch())
    known = _rendered_types()
    # `Chart` is one tree type for BarChart/LineChart/PieChart and `Card`,
    # `Form`, `Calendar` … are serialised as Columns by Python, so some names
    # legitimately never appear. What must hold is that every type the tree can
    # actually carry has a branch.
    tree_types = _types_the_tree_can_carry()
    missing = sorted(tree_types - cases)
    assert not missing, (
        "SwiftRenderer.swift has no branch for: "
        + ", ".join(missing)
        + ". Python sends these type names over the bridge."
    )
    # And the registry itself must stay covered by the tree types we model.
    # These names never appear in a tree: Python serialises them as Columns,
    # Rows or Buttons (a Card is a styled Column, a TabView a Column of buttons).
    serialised_away = {"Card", "Form", "Calendar", "TabView", "Accordion", "Container"}
    assert known - tree_types <= serialised_away, (
        "new widget types were added to the registry; teach this test what the "
        "tree carries before assuming the renderer covers them"
    )


def _types_the_tree_can_carry() -> set[str]:
    """The `type` values that actually reach the renderer, by rendering them."""
    from pymobile import (
        AutoComplete,
        Avatar,
        Badge,
        BarChart,
        BottomNavigation,
        Button,
        Canvas,
        Checkbox,
        Chip,
        Column,
        DataTable,
        DatePicker,
        Dialog,
        Divider,
        Dropdown,
        Expanded,
        Flexible,
        Grid,
        Icon,
        IconButton,
        Image,
        Label,
        LineChart,
        Link,
        List,
        ListTile,
        PageView,
        PieChart,
        ProgressBar,
        ProgressText,
        RadioButton,
        RadioGroup,
        RangeSlider,
        RatingBar,
        Row,
        SafeArea,
        ScrollView,
        SearchBar,
        SegmentedButtons,
        Slider,
        Spacer,
        Stack,
        Stepper,
        Switch,
        TextInput,
        TimePicker,
        Wrap,
    )
    from pymobile.core.ui.canvas import Line as CanvasLine

    widgets = [
        Label("x"),
        Button("x"),
        TextInput(),
        Image("a.png"),
        Switch(),
        ProgressBar(value=1),
        Spacer(),
        Column(),
        Row(),
        ScrollView(),
        Stack(),
        Grid(),
        Wrap(),
        Expanded(Label("x")),
        Flexible(Label("x")),
        Divider(),
        SafeArea(),
        Slider(value=1),
        Checkbox(),
        RatingBar(rating=1),
        Dropdown(options=["a"]),
        Chip("c"),
        Badge("1"),
        Stepper(value=1),
        SearchBar(),
        RadioButton(text="r"),
        SegmentedButtons(options=["a"]),
        ProgressText(value=1),
        Link("l", url="https://example.com"),
        DataTable(headers=["a"], rows=[["1"]]),
        Avatar(text="ab"),
        List(item_count=1, builder=lambda index: Label(str(index))),
        ListTile(title="t"),
        BottomNavigation(options=["a"]),
        Dialog(Label("d")),
        DatePicker(),
        TimePicker(),
        Icon("home"),
        IconButton("home"),
        RangeSlider(low=0, high=1),
        PageView(item_count=1, builder=lambda index: Label(str(index))),
        BarChart(data=[1]),
        LineChart(data=[1]),
        PieChart(data=[1]),
        RadioGroup(RadioButton(text="a"), value="a"),
        AutoComplete(options=["a"]),
        Canvas(CanvasLine((0, 0), (10, 10)), width=20, height=20),
    ]

    found: set[str] = set()

    def walk(node: object) -> None:
        payload = node.to_dict()  # type: ignore[attr-defined]
        found.add(str(payload["type"]))
        for child in payload.get("children") or []:
            found.add(str(child["type"]))

    for widget in widgets:
        walk(widget)
    return found


def test_the_bridge_sends_only_events_the_event_loop_understands() -> None:
    """Every event kind a Swift control emits must be handled by App."""
    emitted = set(re.findall(r'onEvent\([^)]*?"([a-z_]+)"', _read("SwiftRenderer.swift")))
    assert emitted, "the renderer emits no events at all"

    handled = set(re.findall(r'kind == "([a-z_]+)"', _app_source()))
    # `long_press`, `press`, … are dispatched in one place; anything the Swift
    # side invents (e.g. "input") would silently do nothing on the phone.
    assert emitted <= handled | {"back"}, (
        "the Swift renderer emits events App does not handle: "
        + ", ".join(sorted(emitted - handled))
    )


def test_the_renderer_reads_the_style_keys_python_writes() -> None:
    from pymobile import Style

    source = _read("PyMobileStyle.swift")
    written = set(Style.__dataclass_fields__)
    read = set(re.findall(r'json\["([a-z_]+)"\]', source)) | set(
        re.findall(r'json, "([a-z_]+)"', source)
    )
    missing = sorted(written - read)
    assert not missing, (
        "PyMobileStyle.swift ignores style fields Python serialises: "
        + ", ".join(missing)
        + ". An ignored field is a preview that disagrees with the phone."
    )


def test_the_drawing_renderer_handles_every_primitive_python_emits() -> None:
    from pymobile.core.ui import canvas as canvas_module

    source = _read("SwiftDrawing.swift")
    kinds = {"line", "path", "rect", "circle", "polygon", "sector", "text"}
    # A Canvas can only draw these; a chart adds `sector` and `text`.
    assert set(canvas_module.SHAPE_KINDS) <= kinds
    for kind in kinds:
        assert f'case "{kind}"' in source, f"SwiftDrawing.swift cannot draw {kind!r}"


def test_the_c_shim_matches_its_header() -> None:
    header = _read("pymobile_ios.h")
    source = _read("pymobile_ios.c")

    declared = set(re.findall(r"\b(pymobile_ios_[a-z_]+)\s*\(", header))
    assert declared, "the header declares nothing"
    defined = set(re.findall(r"^[\w][\w \*]*\b(pymobile_ios_[a-z_]+)\s*\(", source, re.M))
    assert declared <= defined, (
        "the header promises functions the .c does not define: "
        + ", ".join(sorted(declared - defined))
    )
    # The interpreter-facing three exist twice on purpose: once as stubs and
    # once in the CPython branch, so both builds link.
    for guarded in ("pymobile_ios_start", "pymobile_ios_stop", "pymobile_ios_is_running"):
        occurrences = len(re.findall(rf"^[\w][\w \*]*\b{guarded}\s*\(", source, re.M))
        assert occurrences == 2, (
            f"{guarded}() must be defined once in the stub branch and once in the "
            f"CPython branch; found {occurrences}"
        )
    assert "PYMOBILE_HAVE_CPYTHON" in source
    # The two modes are guarded, not duplicated: one #ifndef and one #else.
    assert "#ifndef PYMOBILE_HAVE_CPYTHON" in source


def test_the_bridge_prefers_the_native_module_and_still_works_without_it(
    tmp_path: Path,
) -> None:
    class _FakeNative(IosNativeModule):
        def __init__(self) -> None:
            self.sent: list[str] = []
            self.queued: list[tuple[str, str, str]] = []

        def next_event(self, timeout_ms: int = -1) -> tuple[str, str, str] | None:
            return self.queued.pop(0) if self.queued else None

        def emit_json(self, payload: str) -> None:
            self.sent.append(payload)

    native = _FakeNative()
    bridge = IosBridge(native_module=native)
    assert bridge.is_available() is True

    class Home(Screen):
        title = "Native"

        def build(self) -> Column:
            return Column(Label("hello"))

    app = App("IosNative", bridge=bridge, storage_path=str(tmp_path / "store.json"))
    app.run(Home())
    assert native.sent, "the tree never reached the native renderer"
    assert '"screen": "Native"' in native.sent[-1]

    native.queued.append(("1:label-1", "press", ""))
    assert bridge.next_event() == ("1:label-1", "press", "")
    app.stop()


def test_an_injected_event_source_ends_the_loop_when_it_runs_dry(tmp_path: Path) -> None:
    """`next_event` returning None ends `App._event_loop` — the contract must hold."""
    calls: list[int] = []

    def source(timeout_ms: int) -> tuple[str, str, str] | None:
        calls.append(timeout_ms)
        return None

    bridge = IosBridge(event_source=source)

    class Home(Screen):
        title = "Loop"

        def build(self) -> Column:
            return Column(Label("x"))

    app = App("IosLoop", bridge=bridge, storage_path=str(tmp_path / "s.json"))
    app.run(Home())
    # run() enters the loop because `next_event` exists; the empty source makes
    # it return at once and stop the app, exactly like a device teardown.
    assert calls, "the event loop was never entered"
    assert app.running is False
    app.stop()


def test_clipboard_text_and_picker_metadata_come_from_the_platform() -> None:
    answers = {
        ("IosSystem", "clipboardText"): "pasted",
        ("IosPicker", "pickFile"): [
            {"path": "/tmp/a.png", "name": "a.png", "size": 12, "mime": "image/png"}
        ],
    }

    def invoker(service: str, method: str, args: tuple[object, ...]) -> object:
        return answers.get((service, method))

    bridge = IosBridge(swift_invoker=invoker)
    assert bridge.clipboard_text() == "pasted"
    picked = bridge.pick_file("image/*")
    assert [(item.path, item.name, item.size, item.mime) for item in picked] == [
        ("/tmp/a.png", "a.png", 12, "image/png")
    ]


def test_a_platform_without_an_ios_transport_is_not_available() -> None:
    bridge = IosBridge.__new__(IosBridge)
    # No native module, no hook, no bundle: the framework must fall back rather
    # than pretend an iPhone is attached.
    bridge._native = None  # type: ignore[attr-defined]
    bridge._swift_invoker = None  # type: ignore[attr-defined]
    assert bridge.is_available() is False


@pytest.mark.parametrize(
    "name", ["PyMobileTheme.swift", "PyMobileStyle.swift", "SwiftDrawing.swift"]
)
def test_the_renderer_is_split_into_compilable_units(name: str) -> None:
    source = _read(name)
    assert source.startswith("//"), "each file starts with a comment saying what it is"
    assert "import SwiftUI" in source
    # No placeholder markers: a stub that compiles is still a lie on the phone.
    assert "TODO" not in source
    assert "fatalError(" not in source


def test_missing_python_framework_is_reported_not_hidden(tmp_path: Path) -> None:
    from pymobile.compiler.backends import IosBackend
    from pymobile.core.config import ProjectConfig

    project = tmp_path / "app"
    project.mkdir()
    (project / "main.py").write_text("print('hi')\n", encoding="utf-8")
    config = ProjectConfig(name="NoPy", package="com.example.nopy", root=project)
    result = IosBackend().generate_project(config)
    assert result.python_framework is None
    assert any("stub mode" in warning for warning in result.warnings)
    # The C shim is generated either way, so the project builds without CPython.
    assert (result.project_dir / "Sources" / "PyMobilePython" / "pymobile_ios.c").is_file()
    assert (
        result.project_dir / "Sources" / "PyMobilePython" / "include" / "pymobile_ios.h"
    ).is_file()


def test_a_supplied_framework_is_copied_into_the_project(tmp_path: Path) -> None:
    from pymobile.compiler.backends import IosBackend
    from pymobile.core.config import ProjectConfig

    framework = tmp_path / "Python.xcframework"
    (framework / "ios-arm64").mkdir(parents=True)
    (framework / "Info.plist").write_text("<plist/>", encoding="utf-8")

    project = tmp_path / "app2"
    project.mkdir()
    (project / "main.py").write_text("print('hi')\n", encoding="utf-8")
    config = ProjectConfig(
        name="WithPy",
        package="com.example.withpy",
        root=project,
        ios_python_framework=str(framework),
    )
    result = IosBackend().generate_project(config)
    assert result.python_framework is not None
    assert (result.project_dir / "Python.xcframework" / "Info.plist").is_file()
    assert not any("stub mode" in warning for warning in result.warnings)


def test_the_native_module_is_absent_on_a_desktop() -> None:
    # The desktop test run has no `_pymobile_ios`: `find()` must say so instead
    # of raising, or importing the bridge would break every non-iOS platform.
    assert IosNativeModule.find() is None


def test_stub_bridge_ignores_ios() -> None:
    bridge = StubBridge()
    assert bridge.name != "ios"


def test_the_ios_bridge_still_carries_the_experimental_flag() -> None:
    """The improvement must not quietly turn into a supported platform."""
    bridge = IosBridge()
    assert bridge.experimental is True
    assert bridge.native_widgets is False
    source = _read("PyMobileApp.swift")
    assert "Experimental" in source or "experimental" in source


def test_the_python_bundle_lives_inside_the_swift_target(tmp_path: Path) -> None:
    """SwiftPM rejects `.copy()` paths that escape a target: keep it inside."""
    from pymobile.compiler.backends import IosBackend
    from pymobile.core.config import ProjectConfig

    project = tmp_path / "app3"
    project.mkdir()
    (project / "main.py").write_text("print('hi')\n", encoding="utf-8")
    config = ProjectConfig(name="Layout", package="com.example.layout", root=project)
    result = IosBackend().generate_project(config)

    manifest = result.package_swift_path.read_text(encoding="utf-8")
    assert '.copy("Resources/AppBundle")' in manifest
    assert ".." not in manifest, "a resource path outside the target breaks swift build"
    # The bundle sits under Sources/, where the manifest looks for it.
    assert result.bundle_dir == result.project_dir / "Sources" / "Resources" / "AppBundle"
    assert (result.bundle_dir / "app" / "main.py").is_file()
    # Info.plist is an Xcode input, not a SwiftPM resource: keep it at the root.
    assert result.plist_path == result.project_dir / "Info.plist"


def test_missing_cpython_is_reported_once(tmp_path: Path) -> None:
    from pymobile.compiler.backends import IosBackend
    from pymobile.core.config import ProjectConfig

    project = tmp_path / "app4"
    project.mkdir()
    (project / "main.py").write_text("print('hi')\n", encoding="utf-8")
    config = ProjectConfig(name="Once", package="com.example.once", root=project)
    result = IosBackend().build(config)
    stub_warnings = [warning for warning in result.warnings if "stub mode" in warning]
    assert len(stub_warnings) == 1, "one problem, one message"


def test_the_lifecycle_kind_comes_from_the_framework(tmp_path: Path) -> None:
    """The Swift host must not type `"__lifecycle__"` itself."""
    from pymobile import App
    from pymobile.compiler.backends import IosBackend
    from pymobile.core.config import ProjectConfig

    project = tmp_path / "app5"
    project.mkdir()
    (project / "main.py").write_text("print('hi')\n", encoding="utf-8")
    config = ProjectConfig(name="Life", package="com.example.life", root=project)
    result = IosBackend().generate_project(config)

    generated = (result.project_dir / "Sources" / "Lifecycle.swift").read_text(encoding="utf-8")
    assert App.LIFECYCLE_EVENT in generated
    # And nothing hard-codes it a second time.
    host = _swift_code(result.project_dir / "Sources" / "PythonRuntime.swift")
    assert '"__lifecycle__"' not in host, "the host hard-codes the lifecycle kind"
    assert "PyMobileLifecycle.eventKind" in host


def test_the_scene_phase_maps_onto_the_events_the_loop_knows() -> None:
    """Every lifecycle value iOS sends must be one `App._lifecycle` handles."""
    host = _read("PythonRuntime.swift")
    sent = set(re.findall(r'sendLifecycle\("([a-z_]+)"\)', host))
    assert sent == {"save_state", "stop", "resume"}
    source = _app_source()
    for phase in sent:
        assert f'"{phase}"' in source, f"App._lifecycle does not handle {phase!r}"


def test_the_swift_manifest_avoids_unsafe_flags() -> None:
    """An unsafe flag makes the package unusable as a dependency."""
    template = _read("Package.swift.template")
    for line in template.splitlines():
        stripped = line.strip()
        if stripped.startswith("//"):
            continue
        assert "unsafeFlags" not in stripped, (
            "SwiftPM rejects .unsafeFlags in any package that is not the root one"
        )


def test_a_default_version_code_is_called_out(tmp_path: Path) -> None:
    """CFBundleVersion must grow; a scaffold default of 1 is a rejected upload."""
    from pymobile.compiler.backends import IosBackend
    from pymobile.core.config import ProjectConfig

    project = tmp_path / "app6"
    project.mkdir()
    (project / "main.py").write_text("print('hi')\n", encoding="utf-8")

    default = IosBackend().generate_project(
        ProjectConfig(name="V1", package="com.example.v1", root=project)
    )
    assert any("version_code" in warning for warning in default.warnings)

    bumped = IosBackend().generate_project(
        ProjectConfig(name="V2", package="com.example.v2", root=project, version_code=7)
    )
    assert not any("version_code" in warning for warning in bumped.warnings)


def test_swift_build_is_offered_but_never_required(tmp_path: Path) -> None:
    """ "The type-check runs only when asked, and passes when no toolchain exists."""
    from pymobile.compiler.backends import IosBackend
    from pymobile.core.config import ProjectConfig

    project = tmp_path / "app7"
    project.mkdir()
    (project / "main.py").write_text("print('hi')\n", encoding="utf-8")
    config = ProjectConfig(name="NoSwift", package="com.example.noswift", root=project)
    result = IosBackend().build(config)
    assert result.project_dir.is_dir()
    # No Swift toolchain here: the check must report "nothing to check", not fail.
    if shutil.which("swift") is None:
        assert IosBackend().check_swift(result.project_dir) is None
