"""CLI grammar, independent of command execution and platform services."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping

from . import __version__
from .compiler.scaffold import TEMPLATES
from .core.config import CONFIG_FILENAME


def build_parser(
    commands: Mapping[str, Callable[[argparse.Namespace], int]],
    *,
    positive_int: Callable[[str], int],
    default_avd: str,
) -> argparse.ArgumentParser:
    """Construct the argument parser.

    ``--verbose`` and ``--config`` are attached both globally and to every
    sub-command, so ``pymobile -v build`` and ``pymobile build -v`` both work —
    users should not have to remember where a flag belongs.
    """
    # SUPPRESS keeps unset flags out of the namespace, so a sub-command does
    # not silently reset a value given before the sub-command name.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        default=argparse.SUPPRESS,
        help="show detailed output",
    )
    common.add_argument(
        "-c",
        "--config",
        metavar="PATH",
        default=argparse.SUPPRESS,
        help=f"path to {CONFIG_FILENAME} or a project directory",
    )

    # Which screen to show: shared by run, watch and preview.
    where = argparse.ArgumentParser(add_help=False)
    where.add_argument(
        "--screen",
        metavar="NAME",
        help="show this screen (a Screen subclass of the project) instead of the first one",
    )
    where.add_argument(
        "--args",
        dest="screen_args",
        metavar="JSON",
        help=(
            "with --screen: constructor arguments as JSON — an object is keywords "
            "('{\"score\": 7}'), a list is positional ('[7, 10]'). cmd.exe and Windows "
            "PowerShell eat the quotes inside JSON: use --set there"
        ),
    )
    where.add_argument(
        "--set",
        dest="screen_set",
        metavar="NAME=VALUE",
        action="append",
        help=(
            "with --screen: one constructor argument, e.g. --set score=7 --set player=Anna "
            "(repeatable; the value is JSON if it parses — 7, true, [1, 2] — else plain text; "
            "needs no quoting in any shell)"
        ),
    )
    where.add_argument(
        "--navigate",
        metavar="STEPS",
        help=(
            'press your way to a screen: "Menu.start, Quiz.next" takes the step '
            "[Screen.]widget in order; widget=value types a value, <back> goes back, "
            "@Stats picks a bottom-navigation tab"
        ),
    )
    where.add_argument(
        "--tab",
        metavar="NAME",
        help=(
            "pick this bottom-navigation tab after opening the screen, by label or "
            "value (the short spelling of the route step '@NAME')"
        ),
    )

    parser = argparse.ArgumentParser(
        prog="pymobile",
        description="Build Android applications with Python.",
        epilog="Docs: https://github.com/Maksum867/PyMobile",
        parents=[common],
    )
    parser.add_argument("--version", action="version", version=f"pymobile {__version__}")

    sub = parser.add_subparsers(dest="command", metavar="<command>")

    init = sub.add_parser("init", help="create a new project", parents=[common])
    init.add_argument("directory", nargs="?", default=".", help="target directory")
    init.add_argument("-n", "--name", help="application name")
    init.add_argument("-p", "--package", help="package id, e.g. com.example.app")
    init.add_argument("-f", "--force", action="store_true", help="write into a non-empty directory")
    init.add_argument(
        "--list-templates",
        action="store_true",
        help="list the starter templates and exit",
    )
    init.add_argument(
        "-t",
        "--template",
        choices=tuple(TEMPLATES),
        default=None,  # asked interactively, "basic" otherwise
        help="starter app: basic, list, form, crud-auth-sync, offline-first, or data-app",
    )
    init.set_defaults(func=commands["init"])

    build = sub.add_parser("build", help="compile the project into an APK", parents=[common])
    build.add_argument("-o", "--output", help="output directory")
    build.add_argument(
        "--no-check",
        action="store_true",
        help="skip the pre-build project check (see `pymobile check`)",
    )
    build.add_argument("-i", "--icon", help="path to a custom launcher icon")
    build.add_argument(
        "--native",
        action="store_true",
        help=(
            "build a real, signed, installable APK (needs the Android SDK; NDK only to rebuild JNI)"
        ),
    )
    startup = build.add_mutually_exclusive_group()
    startup.add_argument(
        "--check-startup",
        action="store_true",
        default=None,
        help="execute trusted app startup on a desktop stub (default for --native); "
        "10s timeout, not a security sandbox",
    )
    startup.add_argument(
        "--skip-startup-check",
        dest="check_startup",
        action="store_false",
        default=None,
        help="explicitly bypass the native startup check for Android-only startup; "
        "prints an unverified-launch warning",
    )
    build.add_argument(
        "--bundle",
        action="store_true",
        help="also write the .aab Google Play requires (implies --native); verified "
        "with bundletool when a JDK and bundletool.jar are available",
    )
    build.add_argument(
        "--debug",
        action="store_true",
        help="mark a native APK debuggable (adb run-as, Layout Inspector, Android Studio "
        "debugger); never combine it with a release keystore",
    )
    build.add_argument("--clean", action="store_true", help="rebuild from scratch")
    build.add_argument("--no-cache", action="store_true", help="ignore the incremental cache")
    build.add_argument("--optimize", action="store_true", help="ship bytecode instead of sources")
    build.add_argument(
        "--no-optimize",
        action="store_true",
        help="ship .py sources even if pymobile.toml has optimize = true",
    )
    build.add_argument("--keystore", metavar="PATH", help="release keystore for --native signing")
    build.add_argument(
        "--ks-pass",
        metavar="PASS",
        help="keystore password; prefer the PYMOBILE_KS_PASS environment variable",
    )
    build.add_argument("--key-alias", metavar="ALIAS", help="key alias inside the keystore")
    build.add_argument(
        "--key-pass",
        metavar="PASS",
        help="key password (defaults to the keystore password; or PYMOBILE_KEY_PASS)",
    )
    build.add_argument(
        "--minimal-stdlib",
        action="store_true",
        help="drop desktop-only stdlib packages (pydoc, unittest, venv, ...): ~1.7 MB",
    )
    build.add_argument(
        "--no-ssl",
        action="store_true",
        help="omit OpenSSL and the CA bundle: ~4 MB smaller, but no HTTPS",
    )
    build.add_argument(
        "--abi",
        choices=("arm64-v8a", "x86_64"),
        help=(
            "CPU architecture of the APK: arm64-v8a (phones, the default) or "
            "x86_64 (the Android Studio emulator); overrides `abis` in pymobile.toml"
        ),
    )
    build.add_argument(
        "--platform",
        choices=("android", "ios"),
        default="android",
        help="target platform: android (default) or ios (experimental Swift/CPython scaffolding)",
    )
    build.add_argument(
        "--xcode-build",
        action="store_true",
        help="with --platform ios: invoke xcodebuild after generating the Swift/CPython project",
    )
    build.add_argument(
        "--ios-check-swift",
        action="store_true",
        help=(
            "with --platform ios: type-check the generated Swift package with "
            "`swift build` (needs a Swift toolchain, no Xcode or simulator)"
        ),
    )
    build.add_argument(
        "--ios-python",
        metavar="XCFRAMEWORK",
        default=None,
        help=(
            "with --platform ios: path to CPython's Python.xcframework to link "
            "(default: ios_python_framework in pymobile.toml or "
            "PYMOBILE_IOS_PYTHON_XCFRAMEWORK); without it the project builds in stub mode"
        ),
    )
    build.set_defaults(func=commands["build"])

    run = sub.add_parser("run", help="preview the app on this machine", parents=[common, where])
    run.add_argument(
        "--gui",
        action="store_true",
        help="open a clickable window instead of printing to the console",
    )
    run.add_argument(
        "--web",
        action="store_true",
        help="serve a clickable preview in the browser (works over SSH)",
    )
    run.add_argument("--port", type=int, default=8765, help="port for --web (default: 8765)")
    run.add_argument(
        "--host",
        default="127.0.0.1",
        help=(
            "interface for --web (default: 127.0.0.1, this machine only). Any "
            "other value exposes the preview to the network and requires its "
            "session token"
        ),
    )
    run.add_argument(
        "--token",
        metavar="VALUE",
        help=(
            "with --web: use this session token instead of a generated one — the "
            "value a proxy or an embedding page already knows"
        ),
    )
    run.add_argument(
        "--no-token",
        action="store_true",
        help=(
            "with --web: serve without a session token. Anyone who can reach the "
            "port can drive the app — only behind a proxy that authenticates callers"
        ),
    )
    run.add_argument(
        "--allow-origin",
        metavar="ORIGIN",
        action="append",
        default=[],
        help=(
            "with --web: accept requests whose Origin is this URL (repeatable; "
            "'*' accepts every origin). Needed when a portal embeds the preview "
            "or a proxy rewrites the origin"
        ),
    )
    run.add_argument(
        "--allow-host",
        metavar="HOST",
        action="append",
        default=[],
        help=(
            "with --web: also accept this Host name on a preview without a "
            "token (repeatable). Only a reverse proxy needs it: by default a "
            "local preview answers to localhost, 127.0.0.1 and [::1] only, "
            "which is what blocks DNS-rebinding pages"
        ),
    )
    run.add_argument(
        "--embed",
        action="store_true",
        help=(
            "with --web: omit X-Frame-Options so the page can live in an iframe "
            "(combine with --allow-origin for a portal on another host)"
        ),
    )
    run.set_defaults(func=commands["run"])

    dev = sub.add_parser(
        "dev",
        help="interactive window with live reload (run --gui + watch in one)",
        parents=[common, where],
    )
    dev.add_argument(
        "--interval",
        type=float,
        default=0.5,
        help="seconds between source scans (default: 0.5)",
    )
    dev.add_argument("--ids", action="store_true", help="annotate widgets with their id")
    dev.set_defaults(func=commands["dev"], png=None, text=False)

    watch = sub.add_parser(
        "watch",
        help="re-render automatically when a source file changes",
        parents=[common, where],
    )
    watch.add_argument(
        "--png", metavar="PATH", help="write a mockup of the screen as a PNG on every reload"
    )
    watch.add_argument(
        "--text", action="store_true", help="with --png: write the text picture instead"
    )
    watch.add_argument("--ids", action="store_true", help="annotate widgets with their id")
    watch.add_argument(
        "--interval",
        type=float,
        default=0.2,
        metavar="SECONDS",
        help="how often to poll for changes (default: 0.2)",
    )
    watch.set_defaults(func=commands["watch"])

    preview = sub.add_parser(
        "preview",
        help="draw a screen (the first, or --screen / --navigate) as a desktop picture",
        parents=[common, where],
    )
    preview.add_argument(
        "--png",
        metavar="PATH",
        help="save a mockup of the screen as the phone draws it (needs Pillow)",
    )
    preview.add_argument(
        "--text",
        action="store_true",
        help="with --png: save the text picture instead of the mockup (the pre-0.8 output)",
    )
    preview.add_argument(
        "--theme",
        choices=("light", "dark"),
        help="with --png: build the tree and draw it in this theme instead of the app's",
    )
    preview.add_argument(
        "--size",
        metavar="WxH",
        help=(
            "with --png: screen size in dp, e.g. 360x640 "
            "(default: 360 wide, as tall as the content)"
        ),
    )
    preview.add_argument("--ids", action="store_true", help="annotate widgets with their id")
    preview.set_defaults(func=commands["preview"])

    check_ui = sub.add_parser(
        "check-ui",
        help="warn about accessibility gaps and likely narrow-screen overflow",
        parents=[common, where],
    )
    check_ui.add_argument(
        "--width",
        type=positive_int,
        default=320,
        metavar="DP",
        help="narrow screen width to check (default: 320 dp)",
    )
    check_ui.add_argument(
        "--min-touch-target",
        type=positive_int,
        default=48,
        metavar="DP",
        help="minimum explicit control width/height to accept (default: 48 dp)",
    )
    check_ui.add_argument(
        "--strict",
        action="store_true",
        help="return exit code 1 when advisory warnings are found",
    )
    check_ui.add_argument("--json", action="store_true", help="print machine-readable warnings")
    check_ui.add_argument("--theme", choices=["light", "dark"], help="audit using this theme")
    check_ui.set_defaults(func=commands["check_ui"])

    info = sub.add_parser("info", help="show the resolved configuration", parents=[common])
    info.add_argument("--json", action="store_true", help="machine-readable output")
    info.set_defaults(func=commands["info"])

    clean = sub.add_parser("clean", help="remove build artifacts", parents=[common])
    clean.set_defaults(func=commands["clean"])

    widget_group = sub.add_parser("widget", help="create project-local custom widgets")
    widget_actions = widget_group.add_subparsers(dest="widget_action", required=True)
    widget_add = widget_actions.add_parser(
        "add",
        help="generate a Python widget and a project-local Android renderer (--python: no Java)",
        parents=[common],
    )
    widget_add.add_argument("type_name", metavar="TYPE", help="custom type name, e.g. BarChart")
    widget_add.add_argument(
        "--python",
        dest="python_only",
        action="store_true",
        help="Python only: draw with Canvas, no Java renderer or java/ overlay needed",
    )
    widget_add.add_argument(
        "-p",
        "--prop",
        action="append",
        default=[],
        metavar="NAME[:TYPE]",
        help="widget prop; TYPE is str (default), int, float, bool or list; repeat as needed",
    )
    widget_add.set_defaults(func=commands["widget_add"])

    widget = sub.add_parser(
        "widget-java",
        help="print the ViewBuilder.java branch for a custom widget type",
        parents=[common],
    )
    widget.add_argument("type_name", metavar="TYPE", help="the widget's type_name, e.g. BarChart")
    widget.add_argument(
        "-p",
        "--prop",
        action="append",
        default=[],
        metavar="NAME[:TYPE]",
        help=(
            "a prop the Python widget sends; TYPE is str (default), int, float, bool or "
            "list. Repeat for several: -p title -p value:int"
        ),
    )
    widget.add_argument("-o", "--out", metavar="FILE", help="write the guide to FILE, not stdout")
    widget.set_defaults(func=commands["widget_java"])

    setup = sub.add_parser(
        "setup-sdk", help="download the Android SDK/NDK for native builds", parents=[common]
    )
    setup.add_argument("--path", help="install directory (default: ~/.andro)")
    setup.add_argument(
        "--with-ndk",
        action="store_true",
        help="also download the NDK (~2 GB), only needed to rebuild the native bridge",
    )
    setup.add_argument(
        "--with-emulator",
        action="store_true",
        help="also download the x86_64 emulator and API 35 image (several extra GB; no NDK)",
    )
    setup.set_defaults(func=commands["setup_sdk"])

    install = sub.add_parser(
        "install",
        help="install a built APK on a connected Android device/emulator",
        parents=[common],
    )
    install.add_argument(
        "apk",
        nargs="?",
        help="APK path (default: this project's configured build output)",
    )
    install.add_argument(
        "--abi",
        choices=("arm64-v8a", "x86_64"),
        help="choose the matching configured APK",
    )
    install.add_argument(
        "--device",
        metavar="SERIAL",
        help="adb device serial (auto-picks if exactly one is connected)",
    )
    install.add_argument(
        "--sdk",
        metavar="PATH",
        help="Android SDK root (otherwise ANDROID_HOME / ~/.andro/sdk)",
    )
    install.set_defaults(func=commands["install"])

    emulator = sub.add_parser(
        "emulator",
        help="manage a local Android emulator (optional multi-GB download)",
    )
    emulator_actions = emulator.add_subparsers(dest="emulator_action", required=True)
    emulator_create = emulator_actions.add_parser(
        "create", help="create the default x86_64 virtual device"
    )
    emulator_create.add_argument(
        "--name",
        default=default_avd,
        help=f"AVD name (default: {default_avd})",
    )
    emulator_create.add_argument("--sdk", metavar="PATH", help="Android SDK root")
    emulator_create.set_defaults(func=commands["emulator"])
    emulator_list = emulator_actions.add_parser(
        "list", help="list existing Android virtual devices"
    )
    emulator_list.add_argument("--sdk", metavar="PATH", help="Android SDK root")
    emulator_list.set_defaults(func=commands["emulator"])
    emulator_start = emulator_actions.add_parser(
        "start", help="start a virtual device; creates it if missing"
    )
    emulator_start.add_argument(
        "--name",
        default=default_avd,
        help=f"AVD name (default: {default_avd})",
    )
    emulator_start.add_argument("--sdk", metavar="PATH", help="Android SDK root")
    emulator_start.add_argument(
        "--no-window",
        action="store_true",
        help="run headless (useful on CI with acceleration)",
    )
    emulator_start.add_argument("--no-audio", action="store_true", help="disable audio output")
    emulator_start.set_defaults(func=commands["emulator"])

    doctor = sub.add_parser("doctor", help="check the environment", parents=[common])
    doctor.add_argument(
        "--strict", action="store_true", help="fail if native build prerequisites are missing"
    )
    doctor.set_defaults(func=commands["doctor"])
    schema = sub.add_parser(
        "schema",
        help="print or write the JSON Schema for pymobile.toml",
        parents=[common],
    )
    schema.add_argument("-o", "--output", metavar="PATH", help="write to PATH instead of stdout")
    schema.set_defaults(func=commands["schema"])
    completion = sub.add_parser(
        "completion",
        help="print the tab-completion script for a shell",
        parents=[common],
    )
    completion.add_argument("shell", choices=("bash", "powershell"))
    completion.set_defaults(func=commands["completion"])
    complete = sub.add_parser("_complete", help=argparse.SUPPRESS)
    complete.add_argument("line", nargs="?", default="")
    complete.set_defaults(func=commands["_complete"])
    check = sub.add_parser(
        "check",
        help="check the project for mistakes that would stop a build",
        parents=[common],
    )
    check.set_defaults(func=commands["check"])

    deps = sub.add_parser("deps", help="check third-party app packages", parents=[common])
    deps_actions = deps.add_subparsers(dest="deps_action", required=True)
    deps_check = deps_actions.add_parser(
        "check",
        help="check universal wheels for Android Python without installing",
        parents=[common],
    )
    deps_check.set_defaults(func=commands["deps_check"])

    wheels = sub.add_parser("wheels", help="manage Android native wheels", parents=[common])
    wheels_actions = wheels.add_subparsers(dest="wheels_action", required=True)
    wheels_add = wheels_actions.add_parser(
        "add",
        help="add Android native or universal wheels (numpy, Pillow, cryptography, orjson)",
        parents=[common],
    )
    wheels_add.add_argument("wheels", nargs="+", help="package names or .whl paths")
    wheels_add.add_argument("--abi", choices=("arm64-v8a", "x86_64"), help="target single ABI")
    wheels_add.add_argument("--index-url", help="custom PyPI / Android wheel index URL")
    wheels_add.add_argument(
        "--find-links", action="append", default=[], help="local directory or HTML wheelhouse"
    )
    wheels_add.add_argument(
        "--no-deps", action="store_true", help="skip resolving transitive dependencies"
    )
    wheels_add.set_defaults(func=commands["wheels_add"])
    wheels_list = wheels_actions.add_parser(
        "list", help="list configured Android wheels", parents=[common]
    )
    wheels_list.set_defaults(func=commands["wheels_list"])
    wheels_check = wheels_actions.add_parser(
        "check", help="validate configured Android wheels and 16 KB alignment", parents=[common]
    )
    wheels_check.set_defaults(func=commands["wheels_check"])
    wheels_remove = wheels_actions.add_parser(
        "remove", help="remove a wheel from pymobile.toml", parents=[common]
    )
    wheels_remove.add_argument("target", help="distribution name or .whl path")
    wheels_remove.set_defaults(func=commands["wheels_remove"])

    plugin = sub.add_parser("plugin", help="manage native Android plugins", parents=[common])
    plugin_actions = plugin.add_subparsers(dest="plugin_action", required=True)
    plugin_add = plugin_actions.add_parser(
        "add",
        help="scaffold a native plugin or register an existing plugin directory / .aar",
        parents=[common],
    )
    plugin_add.add_argument("target", help="plugin name, directory path, or .aar file")
    plugin_add.add_argument("--package", help="Java package name when scaffolding a new plugin")
    plugin_add.set_defaults(func=commands["plugin_add"])
    plugin_list = plugin_actions.add_parser(
        "list", help="list configured native plugins", parents=[common]
    )
    plugin_list.set_defaults(func=commands["plugin_list"])
    plugin_check = plugin_actions.add_parser(
        "check", help="validate native plugin manifests, AARs, and .so alignment", parents=[common]
    )
    plugin_check.set_defaults(func=commands["plugin_check"])

    registry = sub.add_parser(
        "registry",
        help="inspect the verified Android package registry (100+ pure-Python & wheel packages)",
        parents=[common],
    )
    reg_actions = registry.add_subparsers(dest="registry_action", required=True)
    reg_list = reg_actions.add_parser("list", help="list verified packages", parents=[common])
    reg_list.add_argument("--kind", choices=("pure-python", "native-wheel"), help="filter by kind")
    reg_list.add_argument("--category", help="filter by category")
    reg_list.add_argument("--json", action="store_true", help="emit JSON catalog")
    reg_list.set_defaults(func=commands["registry_list"])

    reg_check = reg_actions.add_parser(
        "check", help="check project dependencies and wheels against registry", parents=[common]
    )
    reg_check.add_argument("--json", action="store_true", help="emit JSON report")
    reg_check.set_defaults(func=commands["registry_check"])

    reg_smoke = reg_actions.add_parser(
        "smoke", help="generate a device smoke-test script for packages", parents=[common]
    )
    reg_smoke.add_argument("packages", nargs="*", help="optional package names (defaults to all)")
    reg_smoke.add_argument("-o", "--output", metavar="PATH", help="write script to PATH")
    reg_smoke.set_defaults(func=commands["registry_smoke"])

    logs = sub.add_parser(
        "logs", help="show app Python tracebacks from adb logcat", parents=[common]
    )
    logs.add_argument("--device", metavar="SERIAL", help="adb device serial")
    logs.add_argument("--follow", action="store_true", help="stream logs for a running app")
    logs.add_argument(
        "--lines", type=positive_int, default=100, help="maximum matching lines (default: 100)"
    )
    logs.set_defaults(func=commands["logs"])

    size = sub.add_parser("size", help="explain APK size by component", parents=[common])
    size.add_argument("apk", nargs="?", help="APK path (defaults to configured output)")
    size.add_argument("--json", action="store_true", help="machine-readable report")
    size.set_defaults(func=commands["size"])

    inspect_cmd = sub.add_parser(
        "inspect",
        help="inspect the rendered widget tree (ids, props, styles, bounds)",
        parents=[common, where],
    )
    inspect_cmd.add_argument("--wid", help="focus on a specific widget id")
    inspect_cmd.add_argument("--size", metavar="WxH", help="screen size in dp (default: 360x640)")
    inspect_cmd.add_argument("--json", action="store_true", help="emit JSON tree")
    inspect_cmd.set_defaults(func=commands["inspect"])

    hot_reload = sub.add_parser(
        "hot-reload",
        help="run the on-device hot reload delta server",
        parents=[common],
    )
    hot_reload.add_argument("--host", default="127.0.0.1", help="bind host (default: 127.0.0.1)")
    hot_reload.add_argument("--port", type=int, default=8766, help="listen port (default: 8766)")
    hot_reload.add_argument(
        "--interval", type=float, default=0.4, help="file scan interval in seconds"
    )
    hot_reload.add_argument(
        "--adb-reverse", action="store_true", help="run adb reverse tcp:<port> for USB device"
    )
    hot_reload.add_argument("--device", metavar="SERIAL", help="adb device serial")
    hot_reload.add_argument(
        "--once", action="store_true", help="start, bind port, and exit immediately (for checks)"
    )
    hot_reload.set_defaults(func=commands["hot_reload"])

    return parser
