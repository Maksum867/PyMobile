<div align="center">

# PyMobile

**Build real Android apps in pure Python.**

Write a declarative UI, run one command, install the APK on your phone.

[![PyPI](https://img.shields.io/pypi/v/pymobile-framework.svg)](https://pypi.org/project/pymobile-framework/)
[![Python](https://img.shields.io/pypi/pyversions/pymobile-framework.svg)](https://pypi.org/project/pymobile-framework/)
[![Status](https://img.shields.io/badge/status-alpha-orange.svg)](https://github.com/Maksum867/PyMobile/issues)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](https://github.com/Maksum867/PyMobile/blob/main/LICENSE)

<p align="center">
  <img src="https://raw.githubusercontent.com/Maksum867/PyMobile/899da04b7a0b2424fa9352149f38a72b16c8c496/docs/assets/demo.gif"
       alt="PyMobile demo: from pip install to a native Android app" width="800">
</p>

</div>

> ### ⚠️ Alpha software — known bugs, actively being fixed
>
> PyMobile is at **0.16.x** and is still in alpha. It builds and signs real,
> installable APKs today, but the API can change between minor releases and
> there are known bugs. I am actively working on them: fixes ship in
> every release — see the
> [changelog](https://github.com/Maksum867/PyMobile/blob/main/CHANGELOG.md)
> for what has already landed and
> [Issues](https://github.com/Maksum867/PyMobile/issues) for what is still
> open.
>
> Good fit for personal apps, internal tools, prototypes and learning. If you
> depend on it, pin an exact version (`pymobile-framework==0.17.1`) and read the
> changelog before upgrading. What may change, and how much notice you get, is
> written down in the
> [versioning and deprecation policy](#versioning-and-deprecation-policy). Bug
> reports are genuinely welcome.

---

```python
from pymobile import App, Button, Column, Label, Screen, Widget


class Home(Screen):
    title = "Hello"

    def __init__(self) -> None:
        super().__init__()
        self.taps = 0

    def build(self) -> Widget:
        self.counter = Label("Taps: 0")
        return Column(
            Label("Hello, Android!"),
            self.counter,
            Button("Tap me", on_press=self.on_tap),
            spacing=12,
        )

    def on_tap(self) -> None:
        self.taps += 1
        self.counter.text = f"Taps: {self.taps}"      # the screen redraws itself


App("Demo").run(Home())
```

```bash
pip install pymobile-framework
pymobile setup-sdk           # once per machine
pymobile init demo           # creates the project folder ./demo
cd demo                      # replace demo/main.py with the code above
pymobile build --native      # → apk/demo-0.1.0.apk
```

That APK is signed, installable and runs a real CPython interpreter on the
device. No Java authoring, Gradle or Android Studio; the SDK setup downloads
the JDK for you.

---

## Table of contents

- [Why PyMobile](#why-pymobile)
- [Build diagnostics and APK size](#build-diagnostics-and-apk-size)
- [Third-party Python packages (experimental)](#third-party-python-packages-experimental)
- [Installation](#installation)
- [Your first app](#your-first-app)
- [How it works](#how-it-works)
- [UI components](#ui-components)
- [Layout](#layout)
- [UI accessibility and layout audit](#ui-accessibility-and-layout-audit)
- [Styling](#styling)
- [Screens and navigation](#screens-and-navigation)
- [Updating the screen](#updating-the-screen)
- [Threads and the UI](#threads-and-the-ui)
- [Themes](#themes)
- [Storage](#storage)
- [Typed model storage](#typed-model-storage)
- [Background jobs](#background-jobs)
- [HTTP cache and offline mode](#http-cache-and-offline-mode)
- [Async HTTP](#async-http)
- [Input validation](#input-validation)
- [Plugins](#plugins)
- [Reacting to events](#reacting-to-events)
- [Notifications](#notifications)
- [Vibration](#vibration)
- [Files, audio, the clipboard and sharing](#files-audio-the-clipboard-and-sharing)
- [Permissions](#permissions)
- [HTTP requests](#http-requests)
- [Secrets](#secrets)
- [Languages](#languages)
- [Events](#events)
- [Timers](#timers)
- [Configuration reference](#configuration-reference)
- [Building an APK](#building-an-apk)
- [Application icon](#application-icon)
- [Installing on a phone](#installing-on-a-phone)
- [Debugging](#debugging)
- [Testing your app](#testing-your-app)
- [Error handling](#error-handling)
- [Desktop preview](#desktop-preview)
- [CLI reference](#cli-reference)
- [Extending the framework](#extending-the-framework)
- [iOS (experimental)](#ios-experimental)
- [Limitations](#limitations)
- [Known issues](#known-issues)
- [Versioning and deprecation policy](#versioning-and-deprecation-policy)
- [FAQ](#faq)
- [Contributing](#contributing)
- [Documentation](#documentation)
- [License](#license)

---

## Why PyMobile

| | |
| --- | --- |
| **Real APKs** | Signed with v2+v3 schemes, containing `classes.dex`, `resources.arsc` and an embedded CPython 3.14 for ARM64. |
| **Native views** | Widgets become genuine `TextView`, `Button`, `EditText`, `Switch`, `ProgressBar` and `LinearLayout` instances — not a web view or a custom canvas. |
| **Fast** | A clean native build takes about 6–9 seconds on a 2-vCPU machine. An unchanged rebuild is instant. |
| **Small setup** | ~800 MB of tooling, downloaded automatically. The NDK is not required. |
| **Testable** | Your whole app runs and is unit-testable on a desktop, with no emulator. |
| **Optional app dependencies** | Pure-Python PyPI wheels can be declared and bundled into the APK; the framework itself needs only the standard library on device. |

Verified on a physical device running Android 14.

### What is new in 0.17.1

- **No behaviour change — the modules that had grown past 1000 lines are split.**
  `core/app.py` (2180 lines), `core/ui/components.py` (2121), `core/ui/web.py`
  (1910), `core/ui/patterns.py` (1835), `core/ui/gui.py` (1710),
  `core/net/http.py` (1631) and `core/formatting.py` (1512) each keep their
  public API and move the rest into sibling modules: `App` and `GuiPreview` are
  assembled from mixins, the widget and browser-preview renderers become
  packages. Every import path that worked in 0.17.0 still works, and the APK
  still ships the same runtime files — the desktop-only Tk modules stay out.
- **`mypy` 2.5.0 is clean.** Four `no-any-return` errors appeared in
  `components.py` after the 0.17.0 release, when the type checker narrowed a
  returned `Any` more strictly; `_alias` is now generic and the two affected
  conversions are explicit.
- **`Bridge.next_event` is part of the base class**, so a custom bridge no
  longer needs a `type: ignore` to reach it, and `App.run` still enters the UI
  event loop only when the attribute exists.
- **The test suites are runnable headlessly:** `xvfb-run -a python -m pytest -q`
  for the Tk previews, and `pip install -e ".[dev,browser]"` followed by
  `python -m playwright install chromium` for the Chromium integration suites.

### What was new in 0.17.0

- **The experimental iOS backend now runs the app:** every widget type the tree
  carries has a SwiftUI branch (was 13 of 46), the whole `Style` vocabulary is
  applied, and icons, charts and `Canvas` are drawn from the framework's own
  drawing primitives. `pymobile_ios.c` embeds CPython on a background thread
  with an event queue between UIKit and the Python event loop; without a
  `Python.xcframework` it compiles in stub mode and says what is missing.
  SwiftUI scene phases are mapped onto `App`'s `save_state`/`stop`/`resume`, and
  `--ios-check-swift` type-checks the generated package with `swift build`.
- **The test suite runs without Pillow:** eleven modules imported `PIL` at
  module level, so `pytest` failed at collection for anyone who installed the
  framework with a plain `pip install -e .`. They now skip, like the `segno` and
  `numpy` tests already did.
- **CI and release parity:** the publish workflow type-checked the tests while
  the Quality workflow excluded them; both run the same command now.
  `CFBundleVersion` (the project's `version_code`) is documented as Apple's
  build number and the generator warns while it is still the scaffold default.

### What was new in 0.16.1

- **Lifecycle, state & navigation hardening:** automatic first-frame and multi-screen stack state restoration (with screen-class checking), silent `restore_state()` without spurious callbacks across 25 interactive widgets (preserving cleared prefilled fields and `True -> False` toggles), `app.orientation` / `app:orientation`, pre-API-28 `save_state`, idempotent `stop`/`destroy`/`resume`, background system-event filtering, `Navigator` rollback/re-entrancy guards, and `ViewOverlays.dispose()` teardown on Android (`MainActivity.onStart`/`onStop`/`onSaveInstanceState`/`onDestroy`).
- **Memory-leak & stale-handler fixes:** immediate `Scheduler` handle cleanup, mid-dispatch `EventBus` cancellation, weakref `Value`/`Computed` widget bindings, `Computed._sources` reset + `dispose()`, `RateLimited.cancel()` unsubscribe, `Countdown` auto-stop on unmount, expired RPC cleanup in `AndroidBridge`, and full listener release in `App.stop()`.
- **New mobile APIs:** `BackgroundTasks` (`app.background_tasks`, Android `JobScheduler` via `PyMobileBackgroundJobService`), `AppSettings` (`app.app_settings`, opening OS settings screens and checking `notifications_enabled()`), file sharing (`app.share_file()`, `app.share_files()` via pure-framework `PyMobileFileProvider`), SAF document export/folder pick (`app.save_file()`, `app.pick_directory()`), `SensorType.PROXIMITY`, and Android 12–14 `Permission` entries.
- **Real Android Java service implementations:** replaced stubs in `CameraService` (`startActivityForResult` + `PyMobileFileProvider`), `BleService` (`BluetoothLeScanner` + `BluetoothGatt`), `NfcService` (`NfcAdapter.enableReaderMode` read/write), and `DeviceExtrasService` (`ContactsContract`, `CalendarContract`, continuous `SensorEventListener`, `registerDefaultNetworkCallback`, `PowerManager.isPowerSaveMode`); hardened `LocationService`, `PyMobileForegroundService`, `BiometricService`, main-`Looper` clipboard calls, and API-gated permission checks. Rebuilt bundled `classes.dex` (compiled and verified with Android SDK 36 / `aapt2` / `dexdump`; on-device hardware testing pending).

---

## Build diagnostics and APK size

```bash
pymobile doctor             # project, entry point, pip, free space and Android SDK
pymobile doctor --strict    # exit nonzero when native tooling is missing
pymobile deps check         # check pure-Python wheels, without installing them
pymobile logs               # recent logs/traceback for this app on a connected device
pymobile logs --follow      # stream logs for the currently running app
pymobile logs --device SERIAL --lines 200
pymobile size               # compressed APK size by runtime, framework, app, dependencies
pymobile size path/to/app.apk --json
```

`deps check` needs access to the configured Python package index; a failure may
mean no compatible wheel **or** a network/index error, not necessarily a native
extension. It does not run app code or guarantee that a package works on a
physical device. `logs` requires Android SDK platform-tools (`adb`), a connected
and authorized device, and a recent app process or crash record in logcat. It
filters by the app's process ID rather than mixing logs from other apps. APK
sizes use ZIP-compressed entry sizes; the residual includes signing and archive
overhead. Dependencies are attributed using their wheel `RECORD` metadata.

---

## Third-party Python packages (experimental)

Declare pure-Python distributions in `pymobile.toml`:

```toml
[app]
name = "My App"
package = "com.example.myapp"
dependencies = ["requests==2.32.5"]
```

Alternatively use `[project].dependencies` in `pyproject.toml` (also when
`pymobile.toml` is present). An explicit `dependencies = []` in the app config
disables that fallback. Build normally with `pymobile build --native`; PyMobile
installs universal wheels and transitive dependencies into `.pymobile/dependencies/`
and packages their Python files, metadata, and data assets directly under the
app root. The startup check imports from the same dependency directory.

Only pure-Python universal wheels are supported: packages requiring native
extensions (for example NumPy) cannot run with a host binary on Android.
Dependencies come from PyPI via pip and need network access on the first build;
pin versions for reproducibility. A cached install is reused until the declared
requirements change; remove `.pymobile/dependencies/` to refresh unpinned
packages. For HTTPS with `requests`, keep `android.permission.INTERNET` and do
not use `--no-ssl`. This has been verified by a structural build and desktop
startup smoke check, **not** yet by running the APK on an Android device.

---

## Installation

**Requirements:** Python 3.10+, about 1 GB of free disk space, an Android 7.0+
(API 24) device.

The framework itself runs on CPython 3.10 and newer, including the 3.16
pre-releases. Verified by hand against **3.16.0a1**, built from python.org: the
whole suite passes (2189 passed and 36 skipped on a machine without a display or
the Android SDK; 2214 passed and 11 skipped with a virtual display), `ruff` and `mypy`
are clean, and `pymobile init` / `preview` / `check-ui` / `build` work under it. CI runs
a separate, allowed-to-fail job on the 3.15 pre-release. There is no CI job for 3.16
yet; 3.16.0a1 was checked by hand. (The *phone* runtime is a fixed 3.14 build
bundled by the compiler — that is the interpreter inside the APK, not the one
you run the framework with.)

```bash
pip install pymobile-framework
```

Optional extras: `[qr]` adds `segno` for QR codes, `[icons]` adds Pillow for
image icons, and `[dev]` adds the test and lint tools. For example,
`pip install "pymobile-framework[qr]"`.

> The distribution is named **`pymobile-framework`** because `pymobile` on PyPI belongs
> to an unrelated 2014 project. The import name and the CLI command are still
> `pymobile`. The GitHub repository is `Maksum867/PyMobile`.

Then install the Android toolchain, once per machine:

```bash
pymobile setup-sdk
```

This downloads JDK 17 and the Android SDK (~800 MB) into `~/.andro`, including
`adb` for connected-device installs. The NDK is **not** downloaded: a prebuilt
native bridge (about 45 KB) ships inside the package. It is byte-identical for every
application, so there is nothing to compile. If you want to rebuild it from C
source anyway:

```bash
pymobile setup-sdk --with-ndk    # adds ~2 GB
```

Already have Android Studio? Point PyMobile at your existing SDK instead:

```bash
export ANDROID_HOME=~/Android/Sdk          # macOS/Linux
$env:ANDROID_HOME = "C:\...\Android\Sdk"   # Windows PowerShell
```

You need `build-tools;35.0.0` and `platforms;android-35`.

### Environment variables

PyMobile looks for the Android SDK in this order: the `--sdk PATH` option, the
toolchain installed by `pymobile setup-sdk` (`$PYMOBILE_SDK_HOME/sdk`),
`ANDROID_HOME`, `ANDROID_SDK_ROOT`, `PYMOBILE_SDK_HOME` itself if it contains an
SDK, and finally `~/.andro/sdk`, `~/Android/Sdk`, `~/Library/Android/sdk` and
`/usr/lib/android-sdk`. `pymobile doctor` shows the SDK it found.

| Variable | Used for | Set it when |
| --- | --- | --- |
| `ANDROID_HOME` | Android SDK root (build-tools, platforms, `adb`) | You have your own SDK, for example from Android Studio |
| `ANDROID_SDK_ROOT` | Same as `ANDROID_HOME`, read only when that is unset | Your tools already use this name |
| `JAVA_HOME` | JDK 17 or newer for the build tools. PyMobile does not check the version yet, so an older JDK found on `PATH` is used without a warning | You use your own JDK. `setup-sdk` installs one, but see [Troubleshooting](#troubleshooting-the-build) if the build cannot find it |
| `PYMOBILE_SDK_HOME` | Where `setup-sdk` installs the toolchain (default `~/.andro`). The JDK installed there is found only through `JAVA_HOME` | You want the install somewhere else |
| `PYMOBILE_KEYSTORE_DIR` | Folder for the per-app debug keystores (default `~/.pymobile/keystores`) | You share the debug key between machines or CI runs |
| `PYMOBILE_KS_PASS`, `PYMOBILE_KEY_PASS` | Passwords for a release keystore | You make release builds. Passing them on the command line (`--ks-pass`) still works but prints a warning |
| `PYMOBILE_CACHE` | Folder for the downloaded CPython runtime (default `~/.cache/pymobile/runtimes`) | You want the cache on another disk, or in a CI cache directory |
| `PYMOBILE_BUILD_JAVA` | Set to `0` to use the prebuilt framework `classes.dex` instead of compiling the framework's Java sources. Ignored when the project has its own `java/` renderers | You do not change the framework's Java code and want to skip compiling it |
| `PYMOBILE_FORCE_PLATFORM` | Overrides platform detection: `android` or `desktop` | You test the Android code path on a desktop |

### If the `pymobile` command is not found

Common on Windows when pip's scripts directory is not on `PATH`. This form
always works:

```bash
python -m pymobile build --native
```

Verify everything with:

```bash
pymobile doctor
```

`doctor` separates basic desktop-preview checks from native APK toolchain
checks and suggests next steps. It does not run the app, check every dependency
or build an APK; use `pymobile check` and test the actual app as well.
`doctor --strict` returns a nonzero status when native tooling is missing or
the basic checks report a problem. No tools are downloaded by `doctor`.

---

## Your first app

```bash
pymobile init myapp --name "My App" -p com.example.myapp
cd myapp
pymobile run                # preview on your machine
pymobile build --native     # produce the APK
```

`init` generates:

```
myapp/
├── main.py           # your application
├── pymobile.toml     # configuration
├── pymobile.schema.json  # editor schema for pymobile.toml
├── README.md
├── .gitignore
└── assets/           # images, fonts, data files
```

For a simple retained widget tree, you can start without a screen subclass:

```python
from pymobile import App, Column, Label

App("My App").run(Column([Label("Hello, Android!", font_size=24)]))
```

`run(widget)` wraps the widget in a regular screen. Its widget instances are
reused across refreshes: changing a widget's properties still redraws it, but
expressions used to construct the tree are not rerun. Use a `Screen` subclass
when you need lifecycle hooks or to rebuild the tree from changing data.

The equivalent screen-based form remains available:

```python
from pymobile import App, Column, Label, Screen, Widget


class Home(Screen):
    def build(self) -> Widget:
        return Column(Label("Hello, Android!"))


App("My App").run(Home())
```

`App.name` is the UI title: desktop run/GUI/web previews use it instead of the
`name` in `pymobile.toml`. For a native APK, a literal entry-point call such as
`App("Notes")` also becomes the Android manifest/launcher label at build time;
the running activity and Recents task receive the actual `App.name` on the first
render. Android fixes the launcher label in the APK, so when the name is computed
dynamically the manifest falls back to `pymobile.toml` while the running task
uses the runtime value.

---

## How it works

Three ideas explain everything else.

**1. Widgets are descriptions, not views.** `Label("Hello")` draws nothing. It
is a node in a tree that serialises to JSON. A Java renderer converts that tree
into real Android views and patches them in place on every update.

**2. Everything platform-specific goes through a bridge.**

```
Your Python code
       ↓
    Bridge ──┬── AndroidBridge   on device, through JNI
             └── StubBridge      on desktop, records every call
```

**3. Therefore your app runs anywhere.** On a laptop the stub bridge logs what
would have happened; on a phone the same code vibrates and posts notifications.
You never write `if android:` — the framework picks the implementation.

```python
app = App("Demo")
print(app.platform)      # 'desktop' or 'android'
print(app.bridge.name)   # 'stub' or 'android'
```

**The build pipeline** runs individually timed stages (`pymobile build --native -v` prints them).
`dependencies` runs only when you declare third-party packages:

```
validate → collect → syntax → [dependencies] → startup → compile → icons
        → toolchain → runtime → jni → dex → resources → assets → sign → verify
```

---

## UI components

30+ components. All of them accept `id`, `style`, `visible` and `enabled`.

### Label

Static or updatable text.

```python
label = Label("Heading", style=Style(font_size=24, bold=True))
label.set_text("New text")
```

On built-in widgets that do not already define those component-specific
parameters, `font_size` and `color` can also be passed directly:

```python
Label("Heading", font_size=24, color="#333333")
Label("Heading", style=Style(bold=True), font_size=24)
```

These are shortcuts for the corresponding `Style` fields and use the same
validation. If the same field is set directly and in `style`, a `ValueError`
prevents an accidental override. Component-specific arguments such as
`Icon(color=...)` retain their original meaning. Custom widget subclasses
retain their extension-property behaviour; use `style=Style(...)` for them.

### Button

```python
Button("Save", on_press=self.save)
Button("Unavailable", on_press=self.save, enabled=False)   # taps ignored
```

`variant=` picks the intent without a `Style(...)` recipe per call site:

```python
Button("Save",  variant=ButtonVariant.PRIMARY)    # the default: filled, white label
Button("Later", variant="tonal")                  # tinted background, primary label
Button("Details", variant="outlined")             # border, transparent inside
Button("Skip", variant="text")                    # just the label
Button("Delete", variant="danger")                # red, white label
```

The five variants mean the same thing on Android, in the browser preview, in
the mockup picture and in the ASCII picture. A typo lists the ones that exist:
`invalid variant 'primry'; expected one of primary, tonal, outlined, text,
danger`.

### TextInput

```python
TextInput(
    placeholder="Your name",
    max_length=50,             # extra characters are trimmed automatically
    on_change=lambda value: print(value),
)

TextInput(password=True)       # masked
TextInput(multiline=True)      # multi-line
```

`on_change` fires only on a genuine change — writing the same value again does
nothing. While the field has focus the framework never overwrites its contents,
so the keyboard stays open and the caret does not jump.

Methods: `set_value(text)`, `clear()`.

> `maxlength=` (the HTML spelling) still works but is **deprecated** in favour
> of `max_length=`; see [Versioning and deprecation policy](#versioning-and-deprecation-policy).

### Switch

```python
switch = Switch(checked=True, on_toggle=lambda state: print(state))
switch.toggle()            # returns the new state
switch.set_checked(False)
```

### Checkbox

```python
checkbox = Checkbox(checked=False, on_toggle=lambda state: print(state))
checkbox.toggle()
checkbox.set_checked(True)
```

### RadioButton / RadioGroup

```python
group = RadioGroup(
    RadioButton("Option A"),
    RadioButton("Option B"),
    on_select=lambda value: print(f"Selected: {value}"),
)
group.value              # "Option A" / None — the selected button's text
group.selected_index     # 0 / None — position, works with duplicate labels
group.select("Option B") # by text (the first button with that text)
group.select_index(1)    # by position
```

Buttons are tracked by position, so two options may share a label
(`"Other"`, `"Other"`) and a label may be changed at run time.

### SegmentedButtons

Horizontal selection panel (tabs or segmented control).

```python
segmented = SegmentedButtons(
    ["Today", "Week", "Month"],
    on_select=lambda value: print(value),
)
```

**Long labels.** Every segment is as wide as its text. When they do not fit —
five translated labels on a 360 dp phone — the bar **scrolls sideways** (the
selected segment is scrolled into view) instead of squeezing a word into a
column of letters. Pass `wrap=True` when every option should stay visible: the
segments then flow onto further lines.

```python
SegmentedButtons(["Geography", "History", "Math", "Biology", "Chemistry"])            # scrolls
SegmentedButtons(["Geography", "History", "Math", "Biology", "Chemistry"], wrap=True)  # flows
```

For anything other than a selection — tags, filter chips, quick replies — use
[`Wrap`](#wrap).

### Slider

```python
slider = Slider(value=50, minimum=0, maximum=100,
                on_change=lambda v: print(v))
```

`max=` still works as a **deprecated** alias of `maximum=` on `Slider`, `Stepper`,
`ProgressBar`, `ProgressText` and `RatingBar`, and `min=` as an alias of `minimum=` on
`Slider` and `Stepper`. They warn and are removed in 1.0. `min=` on the other three
raises `TypeError`.

With `step=`, interior values snap to the nearest step, while both endpoints
stay reachable even when `maximum` is not on the grid:
`Slider(0, minimum=0, maximum=10, step=3)` can hold `10`, not just `9` —
the same rule `RangeSlider` and the native renderer follow.

### ProgressBar

```python
bar = ProgressBar(40, maximum=100)
bar.set_value(150)         # clamped to maximum
bar.fraction               # 0.0 … 1.0

ProgressBar(indeterminate=True)    # spinner
```

### ProgressText

ProgressBar with a text label overlay. `label` is a prefix, not the complete
text: the default format automatically adds the current percentage.

```python
ProgressText(42, maximum=100, label="Downloading")  # "Downloading 42%"
ProgressText(42, maximum=100, label="")             # "42%"
ProgressText(42, maximum=100, label="42%")          # "42% 42%" (duplicated)
ProgressText(42, maximum=100, label="Done", format="{value}/{maximum}")
```

Use `format` to change the generated part. Available fields are `value`,
`maximum`, `percent` and `fraction`; a nonempty `label` remains a prefix.

### RatingBar

```python
rating = RatingBar(value=3, maximum=5,
                   on_change=lambda v: print(v))
```

### Dropdown

```python
dropdown = Dropdown(
    options=["Red", "Green", "Blue"],
    on_select=lambda value: print(value),
)
```

Widgets that *choose one of several options* (`Dropdown`, `SegmentedButtons`,
`BottomNavigation`, `RadioGroup`) report it with `on_select`; widgets that hold
a *value* (`TextInput`, `Slider`, `Stepper`, `RatingBar`) use `on_change`. The
old `on_change=` is a **deprecated** alias of `on_select=` on `Dropdown`,
`SegmentedButtons` and `BottomNavigation`. `RadioGroup` never accepted `on_change=`:
it raises `TypeError`.

### SearchBar

```python
search = SearchBar(
    placeholder="Search...",
    on_change=lambda query: filter_items(query),
)
```

### Chip / Badge

```python
Chip("Python", on_press=lambda: print("clicked"))
Badge("3")       # notification badge
```

### Stepper

```python
stepper = Stepper(value=1, minimum=0, maximum=10,
                  on_change=lambda v: print(v))
```

### Link

Clickable text that opens a URL in the system browser.

```python
Link("Visit example.com", url="https://example.com")
```

### DataTable

Simple table with headers and rows.

```python
DataTable(
    headers=["Name", "Age", "City"],
    rows=[
        ["Alice", "30", "Kyiv"],
        ["Bob", "25", "Lviv"],
    ],
)
```

### Avatar

Round avatar with initials or an image.

```python
Avatar("MK")                           # initials
Avatar("MK", image="assets/photo.png") # image, showing "MK" until it loads
```

The positional argument is *either* initials *or* an image source, and `Avatar`
guesses: a URL, a path separator or an image extension means "image",
everything else is initials. State the reading outright whenever the guess
would be wrong:

```python
Avatar(text="A/B")                    # initials, whatever they look like
Avatar(image="photo")                 # an image, whatever the path looks like
Avatar("A/B", is_image=False)         # the positional is initials, not a path
Avatar("photo", is_image=True)        # the positional is an image source
Avatar("A/B", image="me.png", is_image=False)   # a photo with the initials "A/B"
```

`is_image` is three-valued: `None` (the default) guesses, `True` and `False`
decide.

### Image

```python
Image("assets/logo.png", fit="cover")   # contain | cover | fill | none
```

Paths are relative to your project directory.

### Canvas, Line, Path, Shape

Vector drawing, for the things a layout cannot express: a waveform, a progress
ring, a signature, a sparkline. Elements are plain data, so a drawing renders
identically on the phone, in the browser preview, in the desktop window and in
a golden PNG snapshot — and it can be snapshotted like any other widget.

```python
Canvas(
    Rect(0, 0, 210, 80, color="#F5F5F5"),
    *[Line((4 + i * 5, 40), (4 + i * 5, 40 - value * 30), width=2) for i, value in enumerate(samples)],
    Line((4, 40), (204, 40), color="#B0BEC5", width=1),
    width=210,
    height=80,
)
```

`Rect`, `Circle`, `Line`, `Path(points, closed=True)`, `Polygon` and
`Shape("rect" | "circle" | "polygon" | "text", …)` cover the primitives;
`color`, `width`, `opacity` and `fill` are understood by all of them. Colours
default to the theme's text colour and `opacity` is folded into the alpha
channel, so a 50 % stroke is 50 % transparent everywhere. Coordinates are in the
canvas' own logical box (``width`` × ``height``), which every renderer scales to
fit. Before this, a waveform meant forty `Container` strips of differing width —
one nested layout per sample.

### List / ListTile

A list that builds its rows lazily, a page at a time, so 10 000 items cost only
what the user actually scrolls through.

```python
List(
    item_count=10000,
    builder=lambda index: ListTile(
        title=f"Item {index}",
        subtitle=f"Description {index}",
        on_press=lambda: print(f"tapped {index}"),
        on_long_press=lambda: delete(index),   # touch and hold
    ),
)
```

The first `visible_count` rows (default 20) are built up front. When the last
built row scrolls into view, the next page is appended in place — the scroll
position is kept. The Tk and browser previews show a *Load more (N of M)*
button instead. Rows stay built once loaded: this is incremental loading, not
view recycling, so keep rows light.

```python
items = List(item_count=10000, builder=row, visible_count=30)
items.loaded        # 30 rows built so far
items.has_more      # True
items.load_more()   # append the next page yourself (returns rows added)
items.scroll_to(250)            # build rows up to 250 and scroll to it
items.item_count = 12000; items.refresh()   # data changed
```

`scroll_to(index, animated=True)` really scrolls: the enclosing `ScrollView`
brings row `index` to the top, smoothly unless `animated=False`. Calling it
again with the same index scrolls again (the user may have scrolled away).
The browser preview scrolls the row into view.

`on_long_press` gives a row a second action — delete, archive, rename —
without a permanent button on every row. The device vibrates on the hold; the
Tk and browser previews map it to a right click.

#### Swipe and pull to refresh

```python
def build(self):
    return ScrollView(
        List(
            len(self.mails),
            builder=lambda i: ListTile(
                self.mails[i].subject,
                on_swipe_left=lambda: self.delete(i),     # red, like a bin
                on_swipe_right=lambda: self.archive(i),   # green
            ),
            on_refresh=self.reload,
        )
    )

def reload(self):
    return self.app.run_job(fetch_mail).then(self.show)   # spins until done
```

- **Swipe.** Dragging a row sideways tints it (`swipe_left_color` /
  `swipe_right_color`, red and green by default). Let go past a third of the
  width — or fling it — and the row slides out and the handler runs; a short
  drag springs back. Only the directions that have a handler move. In tests,
  `tile.swipe("left")` does what the gesture does.
- **Pull to refresh.** Pulling down a list that is scrolled to the top shows
  a spinner and calls `on_refresh`. If it returns something with `then()` (a
  `run_job` handle, an `app.http` future), the spinner keeps turning until
  that finishes, successfully or not; otherwise it stops when the handler
  returns (a cancelled job never finishes: set `refreshing = False` then).
  Set `items.refreshing = True/False` to drive the spinner yourself;
  `items.pull_to_refresh()` simulates the gesture.
- The Tk and browser previews have no finger: a swipe becomes ⟵ / ⟶ buttons
  next to the row and the pull a *↻ Pull to refresh* button.

Both gestures are implemented in the renderer itself — no AndroidX, nothing
extra in the APK.

### BottomNavigation

The app's primary navigation — a persistent bar of equal-width tabs
(Android's bottom-navigation pattern). Unlike `SegmentedButtons` (a content
filter), renderers pin it: bottom bar in the browser preview, tab row in the
Tk window, horizontal tab bar on the device.

```python
tabs = BottomNavigation(
    ["Home", "Stats", "Settings"],
    value="Home",
    on_select=self.show_tab,      # fires only on a real change
)
tabs.select("Stats")              # programmatic switch redraws the bar
```

### Dialog, AlertDialog, ConfirmDialog, BottomSheet

Modal surfaces drawn as a framed, elevated card (a `LabelFrame` in Tk, a
bordered `<section>` in the browser, a card with elevation on Android).
`open()`/`close()` flip `visible`, so a closed dialog costs nothing::

```python
self.ask = ConfirmDialog(
    "Delete entry?", "This cannot be undone.",
    on_confirm=self.delete, confirm_text="Delete",
)
...
self.ask.open()                   # shown = True, the screen redraws
```

Whichever button the user taps closes the dialog **first** and only then
fires `on_confirm`/`on_cancel`/`on_acknowledge`, so a handler never runs
while the dialog still covers the screen. `AlertDialog` is a message plus one
button; `BottomSheet(title=...)` anchors the same surface to the bottom edge
with rounded top corners.

### Snackbar

A message at the bottom of the screen with an optional action — the classic
*"Note deleted · UNDO"*:

```python
def delete(self, index):
    note = self.notes.pop(index)
    self.refresh()
    self.app.snackbar(
        "Note deleted",
        action="Undo",
        on_action=lambda: self.restore(index, note),
    )
```

It hides itself after 4 s (7 s when it has an action; `duration_ms=0` keeps it
until tapped or `dismiss()`ed), can be swiped away, and a new snackbar
replaces the one on screen. It stays up across `push`/`pop`. `app.snackbar()`
returns the `Snackbar`; `app.current_snackbar` is the one on screen (or
`None`), so tests can check it and call `.press()` / `.dismiss()`. Unlike
`toast()` it is drawn by the framework, so the previews and the PNG mockup
show it too.

### DatePicker / TimePicker

ISO-string values (`"2026-09-19"`, `"14:30"`) that serialise to JSON untouched.
The browser preview renders real `<input type="date">` / `<input type="time">`
controls, the device opens the native `DatePickerDialog` / `TimePickerDialog`.
Out-of-range values clamp to `minimum`/`maximum`; malformed ones raise
`ValueError` immediately.

```python
DatePicker(value="2026-09-19", minimum="2026-01-01",
           on_change=lambda iso: print(iso))
TimePicker(value="14:30", on_change=self.on_time)
```

### Cards, forms, tabs and other extended components

These components are exported from `pymobile` like the basic ones. Cards, forms,
tabs, accordions, states, multi-select, calendars and the carousel are *compositions*
of existing widget types (`Column`, `Row`, `Grid`, `Wrap`, `Button`, `Label`, `Chip`),
so they need no new Java. `Icon`, `IconButton`, `AutoComplete`, `RangeSlider`,
`PageView` and the charts are native types and live in `ViewBuilder.java` /
`AdvancedViews.java` (the bundled `classes.dex` already contains them).

```python
Card(Label("Body"), title="Profile", actions=[Button("Edit")])

Form(
    FormField("email", "Email", required=True, rules=["email"]),
    FormField("password", "Password", password=True, rules=[{"min_length": 8}]),
    on_submit=lambda values: print(values),
    messages={"required": "This field is required"},   # same keys as Validator(messages=)
)                                                       # call form.submit() from a Button

TabView({"home": HomeView(), "stats": lambda: StatsView()}, labels={"home": "Home"})
ExpansionPanel("Details", Label("…")); Accordion(panel_a, panel_b)   # one open at a time
MultiSelect({"a": "Alpha", "b": "Beta"}, ["a"], maximum_selected=2)
AutoComplete(["Kyiv", "Lviv"], threshold=2, on_select=print)
RangeSlider(20, 70, minimum=0, maximum=100, step=5, on_change=print)   # value == (low, high)
IconButton("add", label="Add item", on_press=self.add)    # label is required for TalkBack
PageView(page_a, page_b)   # or PageView(item_count=100, builder=make_page)
Carousel(page_a, page_b)   # PageView + buttons + "1 / 2" indicator
Calendar("2026-10-01"); DateRangePicker(on_change=print)   # ISO dates
BarChart({"Jan": 4, "Feb": -2}); LineChart([1, 3, 2]); PieChart({"A": 3, "B": 1})
EmptyState("Nothing here", action_label="Add", on_action=self.add); Skeleton(3)
```

`FormField`'s first positional argument is its required field key; the second is
the display label. Both `field.validate()` and `form.validate()` return a
boolean; read `field.error` or `form.errors` for messages.

Things worth knowing:

- Keep stateful ones (`Form`, `TabView`, `PageView`, `MultiSelect`, `Calendar` …) in
  `__init__` or on `self`, not created fresh inside `build()`, when their state must
  survive `Screen.refresh()`. They repair their own parent links after a refresh.
- Disabling a `Form`, `TabView`, `Card`… (`enabled=False`) blocks events for every
  widget inside it, not only for the container.
- `TabView` is not a nested `Screen`: the owning screen renders the active content.
  A builder (`lambda: …`) creates fresh content on selection; keep the data outside.
- `Icon` names are in `pymobile.ICON_NAMES`; they are drawn as vectors, not emoji.
  `IconButton` must be at least 48 dp and have a non-empty `label`.
- `RangeSlider` snaps to `step` from `minimum`; the phone commits the value when the
  finger is lifted. `PageView` renders only the selected page.
- Charts are read-only, equally spaced, and support signed values. `PieChart` rejects
  negative values. Large inputs are labelled sparsely instead of crowding the axis.
- Remote suggestions for `AutoComplete`: run the request in a job and call
  `set_options(...)`; debouncing belongs to the application.

### Banner

A message that stays on the screen until the user acts on it or closes it.
`kind` picks the colours and icon: `info`, `success`, `warning` or `error`.

```python
Banner("Your email is not verified yet.", kind="warning",
       action_label="Resend", on_action=self.resend_email, dismissible=True)
Banner("Saved to your drafts.", kind="success")
```

`dismissible=True` adds a close button, and `on_dismiss` runs each time it is
used. `banner.dismiss()` hides the banner from code, `banner.show()` brings it
back, and `banner.dismissed` says whether it is hidden. Use `Snackbar` for a message that disappears by itself.

### Pagination

Previous and next buttons with page numbers. Pages start at 1, and `…` marks
skipped pages.

```python
Pagination(total_pages=12, current=1, on_change=self.load_page)
```

`siblings` sets how many pages show on each side of the current one (default 1).
`on_change(page)` runs when the page changes, from a tap or from `select(page)`.
`select` raises `ValueError` for a page outside `1..total_pages`. The arrows
are disabled at the first and last page. `total_pages` is fixed when the widget
is created: build a new `Pagination` when the number of pages changes.

### TreeView

A nested list. Build it from `TreeNode` objects:

```python
from pymobile import TreeNode, TreeView

TreeView(
    TreeNode("Documents", TreeNode("Reports"), TreeNode("Photos"), expanded=True),
    TreeNode("Downloads"),
    on_select=lambda node: print(node.label),
)
```

Tapping a node with children opens or closes it. `on_select(node)` runs only for
nodes without children. `node.expanded` tells whether a node is open, and
`expanded=True` opens it at the start.

### ColorPicker

A grid of colour swatches. The chosen one shows a tick.

```python
ColorPicker(["#E53935", "#1E88E5", "#43A047"], value="#1E88E5",
            on_change=self.set_color)
```

Each colour must be `#RRGGBB`, and the colours must be different. `on_change`
and `value` return the colour in upper case; `value` is `None` until something
is chosen. Each swatch is at least 48 dp, the touch-target size, and the tick
is drawn in black or white, whichever has more contrast with the swatch.

### Spacer

```python
Spacer(16)     # 16 dp of empty space
```

### Divider

```python
Divider()                       # hairline between sections
Divider(inset=16, thickness=2)
```

### QRCode

A QR code for a piece of text, drawn as dark squares on a light background.
It is a `Canvas`, so it renders the same on the phone, in the browser preview
and in the desktop window.

```python
QRCode("https://github.com/Maksum867/PyMobile", size=240, ecc="M")
```

- `text` must be a non-empty string. Make a new `QRCode` when the text changes:
  a canvas cannot be redrawn in place. Use `Screen.refresh()` only for widgets
  you can rebuild without losing state, and push a new screen otherwise.
- `ecc` is the error-correction level: `"L"`, `"M"` (default), `"Q"` or `"H"`.
  A higher level survives more damage and holds less text. If the text does not
  fit, the widget raises `ValueError` with the level in the message.
- `size` is the largest side in logical units. The module (one dark square) is a
  whole number of units, so the drawn code can be a few units smaller. The real
  size is the widget's `width` and `height`, and `module_size` gives one module.
- `dark` and `light` are `#RRGGBB` or `#AARRGGBB`. `quiet_zone` is the blank
  border in modules, 4 by default, which scanners need.

The matrix comes from the pure-Python [`segno`](https://pypi.org/project/segno/)
package. Install it for desktop runs with `pip install "pymobile-framework[qr]"`. For the
phone, list it in `pymobile.toml` so it is bundled into the APK:

```toml
[app]
dependencies = ["segno==1.6.6"]
```

Without `segno`, creating a `QRCode` raises a `PyMobileError` that says how to
install it.

### TagInput

A text field whose entries become removable tags. The user types a tag, presses
**Add** and taps a tag to remove it. Duplicates and blank tags are ignored.

```python
self.tags = TagInput(["python"], max_tags=6, on_change=self.on_tags_changed)

def on_tags_changed(self, tags: list[str]) -> None:
    self.summary.text = ", ".join(tags) or "No tags"
```

- `tags` (constructor argument and property) is a sequence of strings. Spaces
  inside a tag are collapsed, so `"b   c"` becomes `"b c"`.
- `max_tags` caps the number of tags. Adding past the cap is ignored.
- `on_change` receives the full list after each add, remove or clear. Tags passed
  to the constructor do not trigger it.
- From code: `add_tag(text)` and `remove_tag(text)` return `True` when the list
  changed, and `clear_tags()` removes everything. `tags` returns a tuple.

`TagInput` is built from a `TextInput`, a `Button` and `Chip`s, so it needs no
Java code.

### Countdown

Shows the time left as `mm:ss`, or `h:mm:ss` from one hour up. It counts down on
a background timer and updates on the UI thread.

```python
self.timer = Countdown(90, on_finish=self.on_time_up)

def on_start(self) -> None:
    self.timer.start()

def on_time_up(self) -> None:
    self.app.vibrate(200)
```

- `seconds` must be positive. The widget starts at that value.
- `start()` begins or resumes the count. It needs the widget to be on a screen,
  so call it from a handler, not from `build()`. Calling it when the countdown
  is already running does nothing.
- `stop()` pauses, keeping the time left. `reset()` stops and returns to the full
  time.
- `remaining` gives the seconds left and `running` tells whether it is counting.
- `on_finish` runs once, when the time reaches zero, on the UI thread.

A countdown keeps running while another screen covers its own. Call `stop()` in
`on_hide` if the timer should pause when the user leaves the screen.

### MarkdownText

Renders a small subset of Markdown as native text. It is useful for release
notes, help text and descriptions that you keep as strings.

```python
MarkdownText("""
# Release notes

Version **0.14** adds five widgets. See [the docs](https://example.com).

- Works offline
- Pure Python for QR codes

1. Build with `pymobile build --native`
2. Install the APK
""", font_size=15)
```

Supported:

- `#`, `##` and `###` headings, shown larger and bold.
- Paragraphs. Consecutive lines join into one paragraph.
- `-`, `*` or `+` bullet lists and `1.` numbered lists.
- Fenced code blocks between ```` ``` ```` lines, shown in a smaller size.

Inline `**bold**`, `__bold__`, `` `code` `` and `[links](url)` keep their text
but not their styling, because one `Label` has one style. The link target is not
opened. Images, tables, nested lists and HTML are not supported; the text is
shown as written. `font_size` sets the body size, and headings grow from it.

### SignaturePad

A box where the user draws with a finger, for signatures and simple sketches.
Unlike the other widgets it has its own Android renderer, which receives touch
events, so it works on the phone only. The desktop previews show a placeholder.

```python
self.pad = SignaturePad(height=200, on_change=self.on_strokes)

def on_strokes(self, strokes: list) -> None:
    self.status.text = f"{len(strokes)} stroke(s)"

def on_clear(self) -> None:
    self.pad.clear()
```

- Strokes are reported with **0..1 coordinates** relative to the pad, so the
  same data works at any size. `strokes` returns a copy: a list of strokes,
  each a list of `(x, y)` points.
- `on_change` runs when the user lifts the finger, with all strokes so far. It
  does not run for `clear()`, so update your own state there.
- `clear()` erases the drawing from Python. `is_empty` tells whether anything is
  drawn.
- `height` is in dp. `stroke_color` and `background` are `#RRGGBB` or
  `#AARRGGBB`. `stroke_width` is in dp and must be positive.

To keep the signature, save the strokes on the Python side as well (for example,
in a `Storage` value), because the pad does not restore them after a restart.


### Bluetooth widgets

Four widgets show Bluetooth data the app already has: signal strength, battery
level, a proximity radar and connection status. They do not scan or connect by
themselves. Read your device data, then pass the numbers in with the widget's
`set_*` method, which redraws the widget in place.

```python
self.signal = SignalStrength(-67)
self.battery = BatteryLevel(72, charging=True)
self.radar = Radar([("Sensor", -55), ("Lamp", -80)], range_m=10)
self.link = ConnectionStatus("connecting")

def on_reading(self, rssi: int) -> None:
    self.signal.set_rssi(rssi)

def on_connected(self) -> None:
    self.link.set_state("connected")
```

- **`SignalStrength(rssi=None)`**: four bars and the value in dBm. Stronger
  signals are closer to zero: four bars from `-60` dBm up, three from `-70`,
  two from `-80`, one from `-90`, and none below that. `None` shows "No signal". Valid values are integers from `-127` to
  `20`. `set_rssi(rssi)` updates it.
- **`BatteryLevel(percent=None, charging=False)`**: a battery icon with the
  charge from `0` to `100`. The fill is amber below 50 % and red below 20 %.
  `None` shows "--". `set_level(percent, charging=False)` updates it.
- **`Radar(devices=(), range_m=10.0, size=240)`**: the phone is in the centre,
  and each device is a dot on a ring at its estimated distance. `devices` is a
  list of `(name, rssi)` pairs, at most 12. `set_devices(devices)` updates it.
  RSSI gives distance but not direction, so devices are spread around the
  circle strongest first, and their angles mean nothing. Distances are rough:
  the model assumes a transmit power of -59 dBm at 1 m and a path-loss
  exponent of 2. Walls and bodies change the result a lot.
- **`ConnectionStatus(state="disconnected")`**: a coloured dot and a word. The
  states are `"disconnected"`, `"connecting"`, `"connected"` and `"error"`, and
  `set_state(state)` changes it. It is a row, so it fits in any layout.

Each widget checks its input when it is built and when you call a `set_*`
method, and raises `ValueError` for a value out of range.

These widgets are built from a `Canvas`, a `Row` and a `Label`, so they need no
Java code and render the same on the phone and in the desktop preview.

---

## Layout

Containers, freely nestable.

```python
Column(a, b, c, spacing=12)                # vertical stack
Row(a, b, spacing=8, align=Align.CENTER)   # horizontal stack
Grid(a, b, c, d, columns=2, spacing=12)    # equal-width cells
Wrap(a, b, c, d, spacing=8)                # side by side, a new line when full
ScrollView(content, spacing=8)             # scrollable region
Stack(background, foreground)              # layered, last on top
SafeArea(content)                          # clears the notch and status bar
```

Containers also accept sequences of widgets, including alongside individual
children; a list is expanded one level in order:

```python
Column([Label(name) for name in names], spacing=12)
Row(Label("Names"), [Label(name) for name in names])
```

The existing `Column(*widgets)` form remains supported. Every child still needs
to be a widget and a widget cannot be attached to multiple parents. Components
with specialized constructors, such as `Form`, may have their own input rules.

### Grid

The container for cards, galleries and menus. Every cell in a column gets the
same width, so two stat cards stay aligned even when one holds `5` and the
other `2 h 45 m` — which is exactly what `Row(weight=1)` cannot guarantee.

```python
Grid(
    card("Completed", "12"),  card("Focus time", "5 h"),
    card("Breaks", "4"),      card("Average", "25 m"),
    columns=2,
    spacing=12,                       # or row_spacing= / column_spacing=
)
```

Rows fill left to right; the last row may be partially filled.

### Wrap

A flow layout: children sit side by side at their natural size, and a new line
starts when the next one does not fit. It is the container for things whose
number and width are not known in advance — tags, filter chips, quick-reply
buttons, translated labels — where a `Row` would push the last one off the
screen and a `Grid` would give every cell the width of the widest.

```python
Wrap(*[Chip(tag) for tag in tags], spacing=8, run_spacing=4)
Wrap(a, b, c, align="center")     # each line centred (start | center | end)
```

`spacing` is the gap between children on a line, `run_spacing` the gap between
lines (it defaults to `spacing`). A child wider than the container gets a line
of its own; hidden children take no room. The Android renderer, the desktop
preview and the mockup break lines by the same rule.

### Expanded and Flexible

Share out the space left over on the main axis.

```python
Row(
    Expanded(Button("Start")),            # half
    Expanded(Button("Reset"), flex=2),    # twice as wide
    spacing=8,
)
```

`Expanded` makes the child fill its share, `Flexible` lets it stay smaller.
With no child they are a flexible gap, which is the concise way to push a
trailing widget to the far edge:

```python
Row(Label("Title"), Expanded(), IconButton("menu"))   # ⋯ … fills the middle
```

### Divider

```python
Column(
    header,
    Divider(),                                   # hairline
    Divider(inset=16, thickness=2),              # inset, thicker
    Divider(vertical=True),                      # inside a Row
    body,
)
```

### SafeArea

```python
def build(self) -> Widget:
    return SafeArea(Column(...))                 # all edges
    return SafeArea(content, top=False)          # header bleeds upwards
```

Padding comes from the real window insets, so it is right on every device
instead of a hard-coded guess.

### Alignment

`align` positions children along the container's own axis; `cross_align`
positions them across it.

```python
Row(a, b, align=Align.SPACE_BETWEEN, cross_align=Align.CENTER)
Column(a, b, cross_align=Align.STRETCH)
```

Options: `Align.START`, `Align.CENTER`, `Align.END`, `Align.SPACE_BETWEEN`,
and `Align.STRETCH` for `cross_align`.

---

## UI accessibility and layout audit

Give controls an explicit screen-reader name when their displayed text is not
enough. `FormField` automatically uses its visible label for the contained
`TextInput`; other widgets accept `accessibility_label=`. Mark an image as
decorative when it carries no information:

```python
TextInput(accessibility_label="Plant name")
Switch(accessibility_label="Watering reminder")
Image("assets/leaf.png", accessibility_label="New leaf on a fern")
Image("assets/flourish.png", decorative=True)
```

The name is passed to Android as the content description and is retained by
the browser preview as an ARIA label/alternative text. Check the currently
rendered screen with:

```bash
python -m pymobile check-ui --width 320
python -m pymobile check-ui --screen Settings --width 320 --strict
python -m pymobile check-ui --theme dark --strict
python -m pymobile check-ui --theme light --json
```

The command warns about unnamed interactive controls and images, explicitly
undersized control widths/heights (the default target is 48 dp), fixed widths wider
than their parent, and `Row` contents that appear too wide for the chosen
screen. It also checks **explicit text colours** against WCAG AA: the nearest
explicit widget/container background is inherited, falling back to
`app.theme.color("BACKGROUND")` when no background is declared. This includes
custom app themes. `--theme light|dark` switches the app theme and rebuilds the
screen before auditing it. An unspecified foreground colour is not guessed.

Ratios below 4.5:1 — 3:1 for text the heuristic treats as large (≥18 dp, or bold
≥14 dp) — are reported with the ratio and the two colours:

```text
contrast: text #2A2233 on #191322 is 1.19:1, below WCAG AA 4.5:1
```

`--json` prints machine-readable results; `--strict` returns exit code 1 when
any warning is found. This is a lightweight static audit, not a full
Android layout or TalkBack simulator: unspecified native control sizes, font
scaling, localization and device-specific behavior still need a real-device
check.

---

## Styling

```python
Style(
    font_size=18,
    bold=True,
    italic=False,
    color=Color.PRIMARY,
    background=Color.SURFACE,
    padding=EdgeInsets.all(16),
    margin=EdgeInsets.symmetric(horizontal=8, vertical=4),
    corner_radius=8,
    elevation=2,
    align=Align.CENTER,
)
```

`padding` and `margin` also take shorthands: `padding=16` is
`EdgeInsets.all(16)` and `padding=(16, 8, 16, 8)` is left, top, right, bottom
(the `EdgeInsets` order). A pair such as `(8, 16)` raises a `TypeError` —
CSS and `EdgeInsets.symmetric` read it in opposite orders, so write
`EdgeInsets.symmetric(horizontal=16, vertical=8)` instead.

### Borders, gradients and opacity

```python
Style(
    border=Border(width=2, color="#C62828", sides="bottom"),   # a rule under a row
    gradient=Gradient("#3F51B5", "#1A237E", direction="to_bottom_right"),
    opacity=0.6,                                              # 0 invisible, 1 opaque
    corner_radius=12,
)
```

`Border` draws **inside** the widget's box, the way Android's
`GradientDrawable.setStroke` does, so adding one never shifts a layout.
`Border(color="#E0E0E0")` is a hairline; `sides="top right"` restricts the
stroke to a subset. `Border(width=0)` removes it.

`Gradient` takes a start and an end colour, an optional middle one
(`Gradient("#FFFFFF", "#3F51B5", "#E8EAF6")`), or the full control of
`stops=((0.0, "#FFFFFF"), (0.6, "#E8EAF6"), (1.0, "#3F51B5"))`. Stops must
reach 0 and 1 — a ramp that stops halfway is stretched, which hides the
mistake. `direction` is one of `to_bottom` (the default, and what Android draws
when told nothing), `to_top`, `to_left`, `to_right`, `to_bottom_right`,
`to_top_right`, `to_bottom_left`, `to_top_left`. When a style carries both a
`background` and a `gradient`, the gradient is what is drawn; the flat colour
is the fallback for renderers that cannot draw a ramp.

`opacity` dims the widget **and its children**, like `View.setAlpha()` on the
device. `0` on a screen-sized container means "no background of my own", so a
themed parent shows through.

### Typography

```python
Style(
    font_size=TextScale.body,
    font_family="Georgia, serif",   # or "serif", "monospace", "DejaVu Sans"
    line_height=6,                  # extra dp between lines, not a multiplier
    letter_spacing=0.5,             # extra dp between letters (may be negative)
    text_transform="uppercase",     # or "lowercase", "capitalize"
    max_lines=2,                    # implies text_overflow="ellipsis"
    text_overflow="ellipsis",       # or "clip"
    underline=False,
    strikethrough=False,
)
```

`line_height` is **dp, not a multiplier**: every other number in a `Style` is
dp, and a value of `1.4` read as a multiplier would be 1.4 dp. `font_family`
takes a font name or a comma-separated list; the phone uses the first name the
device actually has and falls back to its default face, the PNG mockup resolves
the same list against the fonts installed, and the desktop window checks Tk's
family list before using it. `text_transform` is applied when the text is drawn,
so the widget's `text` stays exactly what the app set.

### Spacing between specific neighbours

`spacing` on a container applies the same gap everywhere. When one gap must
differ, add a `margin` to the individual widget — the two are **added**, not
replaced:

```python
Column(
    header,
    Label("close to the header"),
    Label("pushed further down", style=Style(margin=EdgeInsets(top=24))),
    spacing=8,          # this one sits 8 + 24 dp below its neighbour
)
```

### Size constraints

```python
Style(min_width=120, max_width=200)     # a card that cannot collapse or sprawl
Style(aspect_ratio=16 / 9)              # keep a shape whatever the width
Style(min_height=44)                    # a comfortable tap target
Style(weight=1)                         # share of a Row/Column (see Expanded)
Style(width=120, height=48)             # a fixed size in dp
Style(width="match")                    # fill the parent ("wrap" also works)
Style(elevation=4)                      # a drop shadow (Android 5+)
```

Contradictory bounds raise immediately — `Style(min_width=200, max_width=120)`
is a `ValueError`, not a widget that silently clips to nothing on device.

Built-in colours: `PRIMARY`, `ACCENT`, `BACKGROUND`, `SURFACE`, `TEXT`,
`TEXT_MUTED`, `SUCCESS`, `WARNING`, `ERROR`, `TRANSPARENT`. Custom colours use
`#RGB`, `#RRGGBB` or `#AARRGGBB`.

Styles are immutable, so a base style is safe to share:

```python
BASE = Style(font_size=16, color=Color.TEXT)

Label("Normal", style=BASE)
Label("Error", style=BASE.merge(color=Color.ERROR, bold=True))
```

Invalid values fail fast: `Style(color="red")` raises `ValueError`.

`EdgeInsets` helpers: `EdgeInsets.all(8)`,
`EdgeInsets.symmetric(horizontal=8, vertical=4)`,
`EdgeInsets(left, top, right, bottom)`.

---

## Screens and navigation

A screen builds a widget tree and receives lifecycle callbacks.

```python
class Settings(Screen):
    title = "Settings"

    def build(self) -> Widget:
        return Column(
            Label("Second screen"),
            Button("Back", on_press=self.app.pop),
        )

    def on_mount(self):   ...   # once, when pushed onto the stack
    def on_show(self):    ...   # every time it becomes visible
    def on_hide(self):    ...   # when another screen covers it
    def on_unmount(self): ...   # once, when popped
```

Navigation is a stack:

```python
app.push(Settings())            # on_hide(current) → on_mount → on_show
app.pop()                       # on_hide → on_unmount → on_show(previous)
app.pop()                       # safe to call multiple times, returns None on root

app.replace(HomeScreen())       # after login, no back to login (App shortcut)
app.reset(LoginScreen())        # on logout, clear stack (App shortcut)

app.navigator.replace(Other())  # swap the top screen (via navigator)
app.navigator.reset(Home())     # clear the stack, start fresh
app.navigator.depth             # how many screens are stacked
app.screen                      # the visible screen
```

As an alternative to constructing the instance yourself, `app.push(Settings)`
constructs and pushes `Settings()`. Constructor arguments can be passed too:
`app.push(DetailsScreen, item_id=7)`. Both forms return the pushed screen;
constructor arguments cannot be supplied with an already-created instance.

Android screen swaps fade by default. Choose `transition="fade"`, `"slide"`,
`"scale"` or `"none"` and tune `transition_duration_ms` on `App`; a back/pop
reverses a slide. `Widget(animate_visibility=True)` opts a widget into a fade/
scale when its `visible` state changes; `ExpansionPanel` uses this by default.

On the first push, `build()` runs **before** `on_mount()`/`on_show()`. When
`pop()` reveals an existing screen, its cached tree is invalidated before
`on_show()`; accessing `self.root` or `self.get(...)` in the hook builds the
fresh tree, otherwise rendering builds it afterwards. Use those lookups, rather
than references to retired widgets, when a hook needs the rebuilt contents.
`push(None)` and `build()` returning `None` raise clear
`TypeError`/`PyMobileError` instead of raw `AttributeError`.

Returning from a form therefore reflects model/storage changes without an
extra notification. Keep persistent state in screen/model attributes or widgets
created once in `__init__()` and reused by `build()`. A newly constructed input
inside each `build()` does not automatically retain its old draft text. See
[Data changed on another screen](#data-changed-on-another-screen).

The root screen is never popped — `pop()` returns `None` instead of leaving a
blank window. The hardware back button is wired up automatically.

> Do not push the same screen **object** twice; that raises `PyMobileError`.
> Create a new instance each time: `app.push(Settings())`.

### Is this screen on display?

`screen.is_current` is `True` while the screen is on top of the stack — from just
before `on_show` until just before `on_hide` — and `False` when another screen
covers it, after it was popped, or before it was pushed. It never raises and
can be read from any thread, so a callback that may outlive the screen (a
timer, a job result) can simply ask, without touching the private `_app`:

```python
def on_rows(self, rows):
    if self.is_current:               # same as `self.app.screen is self`, but never raises
        self.table.rows = rows
```

Not to be confused with `screen.mounted`, which stays `True` for a screen that
is on the stack but covered.

### Titles that follow the language

`title` is a plain class attribute — fixed when the class is defined, long before
a catalogue is loaded or the language changes. Name a catalogue key instead:

```python
class Settings(Screen):
    title = "Settings"                  # shown when the key is missing
    title_key = "settings.title"        # translated before every build()
```

The key is looked up again each time the screen's tree is built, and switching
the language rebuilds every screen on the stack, so titles (the action bar, the
mockup, `to_dict()`) always match the current language. `Screen("Fallback",
title_key="settings.title")` works too. A title that depends on data can be
assigned inside `build()`: `self.title = t("user.title", name=self.user)`.
A key the catalogue lacks leaves the fallback title and is logged once, like any
missing translation.

Find a widget anywhere in the current screen:

```python
self.find("counter").set_text("5")     # matches Label(..., id="counter")
```

Pass the class to get a typed result — editors and mypy then know it is a
`TextInput`, and a wrong guess fails right there instead of three calls later:

```python
name = self.find("name", TextInput)    # TextInput | None
name = self.get("name", TextInput)     # TextInput, or WidgetNotFoundError
labels = self.root.find_all(Label)     # list[Label]
```

`find()` returns `None` for a missing id; `get()` raises
`WidgetNotFoundError` (a `LookupError`) with a *did you mean* hint. Both raise
`WidgetTypeError` (a `TypeError`) when the widget is of another class.

### Screens as tabs: one shell owns the frame

**Only the screen the navigator shows is rendered.** `app.render()` — and every
automatic redraw behind it — serialises `navigator.current` and nothing else.
That single fact explains most of the surprises a tabbed app runs into:

| Call | On a screen the navigator owns | On a screen built *inside* another screen (a tab) |
| --- | --- | --- |
| `self.refresh()` | rebuilds the tree; the frame is drawn when that screen is current | rebuilds the tree; nothing displays it — logged once, with a pointer here |
| `self.on("event", …)` | works (the screen has a running app) | `PyMobileError` — see below |
| `self.app` | works | `PyMobileError` — a screen that was never pushed has no app |

Such a nested `Screen` is a *data holder*: `on_mount`/`on_show` never run for
it, `self.on()` cannot subscribe (a `PyMobileError` tells you so — subscribe
from `on_mount()` of a screen that actually gets pushed, or use a plain object),
and a `refresh()` on it repaints nothing. A screen stacked *below* the current
one is different: it keeps its rebuilt tree and shows it the next time it
becomes current, which is exactly what a language change relies on.

The pattern that works: a shell screen owns the frame, and the tabs are plain
objects that hold data and build widgets.

```python
class Shell(Screen):
    """The only screen that renders: BottomNavigation + the active tab."""

    def __init__(self) -> None:
        super().__init__()
        # Tabs are created out here, not in build(): refresh() runs build()
        # again, and a tab recreated there would forget the data it holds.
        self.tabs = [HomeTab(self), StatsTab(self)]
        self.active = self.tabs[0]

    def build(self) -> Widget:
        return Column(
            self.active.build(),                  # rebuilt by refresh(), below
            BottomNavigation(
                ["Home", "Stats"],
                value=self.active.title,
                on_select=self.show_tab,
            ),
        )

    def show_tab(self, name: str) -> None:
        self.active = next(tab for tab in self.tabs if tab.title == name)
        self.notify_data_changed()

    def notify_data_changed(self) -> None:
        """The single render point: every tab calls this, never self.refresh()."""
        self.refresh()


class HomeTab:
    """Data and widgets — not a Screen, so it cannot render by accident."""

    title = "Home"

    def __init__(self, shell: Shell) -> None:
        self.shell = shell
        self.items: list[str] = []

    def build(self) -> Widget:
        return Column(Label(f"{len(self.items)} items"), Button("Reload", on_press=self.reload))

    def reload(self) -> None:
        self.items = fetch_items()
        self.shell.notify_data_changed()          # the shell repaints
```

Two traps the pattern avoids: calling `self.refresh()` on a tab and waiting for
a frame that never comes, and *rebuilding during a frame* — a `refresh()` from
inside `build()` used to recurse until `RecursionError`. The framework now
defers a redraw requested while a frame is being built (and reports a tree that
redraws on every frame instead of spinning forever); the shell above is still
the right structure, because it keeps one place that decides what is on screen.

---

## Updating the screen

Change a widget and the screen redraws itself. There is no `render()` to
forget.

```python
class Home(Screen):
    def __init__(self) -> None:
        super().__init__()
        self.taps = 0                          # state belongs to the screen,
                                               # not to the frame being built

    def build(self) -> Widget:
        self.counter = Label(f"Taps: {self.taps}")   # id becomes "counter"
        return Column(self.counter, Button("Tap", on_press=self.on_tap))

    def on_tap(self) -> None:
        self.taps += 1
        self.counter.text = f"Taps: {self.taps}"    # that is the whole update
```

`build()` runs again on every `refresh()` (and on a theme or language change),
so anything assigned there is reset. Keep the state in `__init__` or in a model
object and let `build()` read it — a theme switch must not zero the counter.

`self.counter.text = ...` and `self.counter.set_text(...)` do the same thing.
Every public attribute works this way — `text`, `value`, `checked`, `visible`,
`enabled`, and also `style`, `placeholder`, `Badge.color`, `Avatar.image`,
`ProgressText.label` and the rest: assigning a *different* value schedules a
redraw.

```python
label.style = Style(color=Color.ERROR, bold=True)   # redraws by itself
```

`Style` is frozen: `label.style.bold = True` raises `FrozenInstanceError`, and
even for a mutable object the in-place change would be invisible — the widget
compares the old value with the new one. Build a changed copy and assign it:

```python
from dataclasses import replace

label.style = replace(label.style, bold=True)       # redraws by itself
```

When the tree itself changed (rows added or removed), call `self.refresh()`.

Redraws are coalesced, so a handler that updates six widgets still produces a
single frame. Assigning a value that has not changed renders nothing at all,
and mutating a widget on a screen that is not visible is free.

Group updates explicitly when you build them in a loop:

```python
with app.batch():
    for label, value in zip(self.labels, values):
        label.text = value
# one render happens here
```

| Method | When to use |
| --- | --- |
| *(nothing)* | a property changed — handled for you |
| `self.refresh()` | the tree itself changed (rows added or removed) |
| `self.rebuild()` | rebuild a tree that no frame owns (a tab, a panel) |
| `app.notify_data_changed()` | explicitly invalidate covered screens and emit `data:changed`; optional for a simple save-and-pop |
| `app.render()` | you want a frame pushed out right now |

`self.refresh()` repaints a screen the navigator owns; a screen embedded in
another screen's tree is rebuilt by the screen that builds it — see
[Screens as tabs](#screens-as-tabs-one-shell-owns-the-frame). Such a screen can
call `self.rebuild()` to re-run its `build()` without asking for a frame.

### Data changed on another screen

`pop()` automatically invalidates the screen it reveals. For the usual
list → form → save → back flow, save the data and pop; the list's next
`build()` reads the updated model/storage:

```python
class NewCard(Screen):
    def save(self) -> None:
        self.store.put(self.card)
        self.app.pop()                  # the list below rebuilds automatically
```

`app.notify_data_changed()` is still useful when other code subscribes to the
public `data:changed` event or you want to invalidate covered screens without
immediately navigating back. `self.notify_data_changed()` is the same call
from inside a screen. The visible screen keeps its tree by default; pass
`rebuild_current=True` when it is the one that must rebuild. Calling this before
`pop()` remains supported, but is not required just to refresh the revealed
screen.

```python
def on_data_loaded(self) -> None:
    self.items = fetch_items()
    self.refresh()          # the number of rows changed
```

`App("Demo", auto_render=False)` restores the old manual behaviour; in that
mode the first missed redraw logs a warning rather than leaving you guessing.

### Observable state: `Value` and `Computed`

A screen that keeps its state in fields rebuilds itself for every change. A
`Value` holds the state and tells whoever is interested, so one label updates
without a `refresh()`:

```python
from pymobile import Computed, Value

class Counter(Screen):
    def __init__(self) -> None:
        super().__init__()
        self.taps = Value(0)
        self.label = Label("0")
        self.taps.bind(self.label, "text", transform=lambda n: f"Taps: {n}")

    def build(self) -> Widget:
        return Column(self.label, Button("+1", on_press=self.increment))

    def increment(self) -> None:
        self.taps.value += 1          # the label redraws itself
```

`Value` is a box around a value: `.value` reads and writes, `+= 1` works,
`bind(widget, "text")` pushes every change into a widget, and `subscribe(fn)`
calls `fn(value)` on each one. Assigning the value it already holds notifies
nobody. `bind_get(widget, "value")` is the other direction — a field the user
types into becomes the value, so a `TextInput` can drive a query without a
callback of its own.

`Computed(lambda: ...)` derives a value from others and recomputes whenever
one of them changes; reading a `Value` inside the function is what links them.
`Computed.map(fn)` is a second derived value, and `.bind()` writes either kind
into a widget.

A field that changes often — a search box — should not ask for work on every
keystroke. `debounce` waits for the typing to stop; `throttle` publishes at
most once per interval and reports the first change immediately:

```python
self.query = Value("")
self.query.debounce(300).subscribe(self.search)     # one request, after the pause
self.zoom.throttle(100).bind(self.label, "text", transform=str)
```

The limited value starts out holding the source's current content and follows
it from then on; the timers come from the application, so `app.stop()` clears
them. Without a running application the limit does not hide changes — the
value follows immediately, which keeps a unit test and a script working.

---

## Threads and the UI

Widgets are not thread-safe; the UI state belongs to one place. Everything the
framework calls *for you* runs there:

| Callback | Runs on |
| --- | --- |
| button / input handlers, `on_mount`, `on_show`, … | the UI side |
| `app.set_interval` / `app.set_timeout` | the UI side (one frame per tick) |
| `app.run_job(...).then(...)` | the UI side |
| `app.http.get_async(...).then(...)` | the UI side |
| `app.dispatch(fn, *args)` | the UI side |
| the function passed to `run_job` / `repeat_job` | a worker thread |
| `set_interval(..., background=True)` | the timer thread |
| a standalone `HttpClient().get_async(...).then(...)` | the request thread |

"The UI side" is the event-loop thread on a device and the Tk thread in
`run --gui`; in tests and the browser preview it is whichever thread calls, but
under the lock that event handlers and rendering hold, so the calls never
interleave. So a job callback can simply update a widget:

```python
app.run_job(load_cards).then(lambda cards: self.show(cards))   # safe
```

From code that runs on your own thread — a `threading.Thread`, a `run_job`
body, a `background=True` timer, a plain `HttpClient` — hand the update over:

```python
def worker() -> None:
    data = slow_query()
    app.dispatch(self.show, data)    # show(data) runs on the UI side, one frame
```

`dispatch` returns `False` once the app has stopped. Keep UI-side callbacks
short: a timer that blocks for a second freezes the screen for a second —
put blocking work in `run_job` or a `background=True` timer.

`app.toast("Saved")` / `app.toast("Sync failed", long=True)` shows a short
platform message (on the desktop it is printed / shown in the preview). For a
message with an *Undo* button use [`app.snackbar()`](#snackbar).

---

## Themes

Light and dark themes with semantic colour palette.

```python
App("My App", theme="dark")          # or "light" (default)
App("My App", theme=Theme.dark())    # custom Theme object

app.set_theme("dark")                # switch at runtime — screen redraws
app.theme.is_dark                    # True / False
app.theme["PRIMARY"]                 # resolved colour
```

Built-in themes: `Theme.light()` and `Theme.dark()`. Custom themes use
`Theme(name, colors)` with your own palette. When the app starts with a custom
light theme, it retains that theme and derives a dark counterpart automatically:

```python
mocha = Theme("mocha", {"PRIMARY": "#6D5340", "BACKGROUND": "#F2ECE7"})
app = App("My App", theme=mocha)
app.set_theme("dark")   # derived from mocha
app.set_theme("light")  # restores mocha
```

`preview --theme light|dark` and `check-ui --theme light|dark` select the same
app palettes. An app using only built-in themes keeps the built-in light/dark
pair. To provide a hand-tuned dark counterpart instead, pass
`dark_theme=Theme("dark", {...})` to `App` alongside the light theme. A dark
counterpart must be named `dark` so renderers recognize it. Passing a `Theme`
to `set_theme` registers it as light or, if named `dark`, as the explicit dark
counterpart. An explicitly supplied dark counterpart is retained when the light
theme changes.

`Theme.dark_from(light)` can also be called directly. It makes near-black tints
from the light background and lightens the standard accent colours until each
reaches at least 4.5:1 against the generated surface, using opaque RGB values:

```python
dark = Theme.dark_from(mocha)
```

Application-defined nonstandard colour names are retained unchanged; review
them for dark-mode contrast. This is a starting palette, not an accessibility
guarantee for arbitrary foreground/background combinations, custom colours,
transparency or widgets. Audit and manually test the actual screens in both
themes.

There are two small sets of design tokens as well, plain numbers so they read as
intent instead of as magic values:

```python
Card(child, spacing=Space.md)                  # Space.xs/sm/md/lg/xl = 4/8/12/16/24
Label("Total", style=Style(font_size=TextScale.title))   # caption/body/title/headline = 12/14/22/28
```

The active theme is available everywhere via `app.theme`. `Color.PRIMARY` is a
fixed hex constant (`#3F51B5`); for the live theme use `app.theme["PRIMARY"]`
(or `app.theme.color("BACKGROUND")`).

---

## Storage

Key-value JSON storage with atomic writes.

```python
app.storage["token"] = "abc123"      # set
token = app.storage["token"]         # get
del app.storage["token"]             # delete (KeyError with hint if missing)

app.storage.get("token", default="") # with default
app.storage.contains("token")        # explicit check
app.storage.exists("token")          # alias, more discoverable
"token" in app.storage               # also works
app.storage.keys()                   # all keys
app.storage.clear()                  # wipe everything
```

**Namespaces.** Two components of one app used to share a single flat key space,
so a "clear cache" button wiped the login token as well. Scope a store and
`clear()` only touches its own keys:

```python
tokens = Storage("state.json", namespace="auth")
cache  = Storage("state.json", namespace="cache")
cache["page"] = 2
cache.clear()                        # the auth keys are untouched
```

Owners of one file **share a single state inside the process**: writes through
one object are visible to the other immediately, and clearing the cache can
never roll back a key another namespace just saved. Between *processes*
nothing is merged — a foreign write is detected by file stamp and logged.

**Corruption is moved aside, not overwritten.** A store file that cannot be
parsed — or is not valid UTF-8 — is renamed to `<file>.corrupt-<timestamp>`
with its bytes intact and a warning is logged before the store starts empty.
A file that merely cannot be *read* (permissions, I/O error) raises
`ResourceError` instead: starting fresh there would destroy the user's data
on the next write.

`Storage.mutate(key, fn)` updates a value in place, so read-modify-write does
not race with another thread doing the same:

```python
app.storage.mutate("visits", lambda count: count + 1, default=0)   # 1, then 2
app.storage.increment("visits")                                    # the same, spelled out
```

**Schema versions.** A store that grows fields needs an upgrade path, and doing
it by hand means a try/except around every read:

```python
Storage(
    "profile.json",
    schema_version=2,
    migrations={
         1: lambda data: {**data, "units": "metric"},   # a step is keyed by the
        2: lambda data: {**data, "theme": "dark"},     # version it *reaches*
    },
)
```

Opening a file stamped with an older version runs the migrations it needs and
stamps the new number; a file *newer* than the code is left untouched and raises
a `PyMobileError` naming the version, because guessing at a future format is how
data gets destroyed. A store that does not exist yet applies the initial
migrations and stamps the version *before* your first write, so a restart never
replays them over data you have since saved. A load or migration that fails
blocks every later operation on that store with the same error instead of
serving or rewriting the data it rejected.

**Batching writes.** Every `set` rewrites the whole JSON file — about 1 ms on a
store with 5000 keys, so 4000 writes cost 12.9 s. A store created with
`deferred=True` marks the state dirty and writes once, 50 ms later:

```python
store = Storage("cache.json", deferred=True)
for row in rows:
    store.set(row["id"], row)      # one file write, not one per row
store.flush()                      # ... or save(), or leave the app: both write
```

`save()`, `flush()` and a `transaction()` block always write immediately, the
pending write is also flushed when the interpreter exits, and the default
(`deferred=False`) keeps the old behaviour of writing on every change.

Data persists across app restarts. On Android it uses the app's private files
directory; on desktop `~/.pymobile/<package>.json` with the dots replaced by
dashes (`com.example.notes` → `com-example-notes.json`), so two projects open
side by side never overwrite each other's data. A file named with the dots
(`com.example.notes.json`, e.g. restored by hand) is adopted automatically the
first time the dashed one is missing. Override the directory for every app
with `PYMOBILE_STORAGE_DIR`.

`default_storage_path(filename=...)` returns the default store-file location as
a `Path`; it honors `PYMOBILE_STORAGE_DIR` and uses `pymobile_store.json` by
default. Use it when you need to inspect or pass the framework's standard
location without opening the store:

```python
from pymobile import default_storage_path

path = default_storage_path()
cache_path = default_storage_path("cache.json")
```

```python
App("My App", storage_path="/custom/dir")         # a directory
App("My App", storage_path="/custom/store.json")  # or an explicit file
```

### Atomic sequences

Every single operation is atomic. A read-modify-write **sequence** you write
by hand is not — two jobs incrementing the same counter can lose an update.
Use these instead:

```python
app.storage.increment("taps")                       # atomic +1
app.storage.update("cart", lambda items: [*items, new], default=[])
app.storage.setdefault("device_id", make_id())

with app.storage.transaction() as store:            # multi-step
    balance = store.get("balance", 0)
    store["balance"] = balance - price
    store["history"] = [*store.get("history", []), price]
```

---

## Typed model storage

`ModelStore` is an **optional adapter** over the existing `App.storage`, not a
new database. It converts dataclass instances to JSON records and offers typed
CRUD while leaving the simple key/value API unchanged:

```python
from dataclasses import dataclass
from pymobile import ModelStore

@dataclass
class Task:
    id: str
    title: str
    done: bool = False

tasks = ModelStore(app.storage, Task, key="tasks", schema_version=1)
tasks.put(Task(id="task-1", title="Review the report"))  # insert or replace by id
all_tasks = tasks.all()                                     # list[Task]
first_task = tasks.get("task-1")                            # Task | None
tasks.delete("task-1")
```

`get()` and `all()` return **detached snapshots**: the dataclass is rebuilt from
the stored JSON on every read, so changing a field of the returned object
changes nothing until it is written back:

```python
task = tasks.get("task-1")       # a copy
task.done = True                 # the store still has done = False
tasks.update(task)               # put() under the name the situation suggests
tasks.edit("task-1", done=False) # load, change, persist in one call
```

The value at `key` is stored as an envelope containing `schema_version` and
`records`. Dataclass fields must be JSON-compatible by default; provide both
`to_record=` and `from_record=` for dates, nested value objects or custom
encodings. Migrations are explicit one-version steps that run atomically and
are saved the first time the model store is read or written:

```python
def migrate_v1(records):
    return [{**row, "priority": "normal"} for row in records]

tasks = ModelStore(
    app.storage, Task, key="tasks", schema_version=2,
    migrations={1: migrate_v1},       # schema 1 records → schema 2 records
)
```

Missing migration steps, malformed records and data written by a newer app
raise `ModelStoreError` rather than erasing the stored value. Keep each migration
with the model version that introduces it, and test upgrades from stored data.

**Finding records.** `all()` and `get()` are not the only readers: `find`,
`count` and `get_by` filter on the stored records and decode only the page they
return.

```python
from pymobile import Q

tasks.find({"done": False})                                  # every field must match
tasks.find(Q("done", "==", False) & Q("priority", ">=", 2))  # and / or / ~
tasks.find({"done": False}, order_by="priority", limit=20, offset=40)
tasks.find(lambda task: task.priority == 3)                  # a predicate on the model
tasks.count({"done": True})                                  # no decoding at all
tasks.get_by(title="Ship it")                                # first match or None
```

`Q` compares one field with `==`, `!=`, `<`, `<=`, `>`, `>=`, `in`, `not in`,
`contains`, `startswith` or `endswith`. Writes keep an id index, so 1000 `put`
calls take about 1.3 s instead of 5.2 s; a store that outgrows a single JSON
array (about a megabyte) logs a warning suggesting `sqlite3`.

---

## Background jobs

Run work off the UI thread without blocking the screen.

```python
handle = app.run_job(lambda: fetch_heavy_data())
handle.then(on_success=lambda data: self.show(data),
            on_error=lambda err: self.show_error(err))
handle.wait(timeout=10)   # block until done (rare)
handle.cancel()

# Repeating job
handle = app.repeat_job(5000, lambda: poll_server())
handle.cancel()            # stop when done
```

`JobHandle` exposes `.done`, `.cancelled`, `.result`, `.error`.

Jobs run on a small pool of worker threads — twice the CPU count by default,
never one thread per job: 500 queued jobs used to mean 500 threads. Set the
limit with `JobManager(max_workers=4)`, or read it back as
`app.jobs.max_workers`. A repeating job keeps its own thread, so a slow interval
never parks a worker.

`then()` callbacks run on the UI side (see
[Threads and the UI](#threads-and-the-ui)). If `on_success` raises, the
error is logged with its traceback and passed to `on_error`; the job's own
`result` is kept.

**Cancelling is a request, not an interruption.** `cancel()` stops the
callbacks (`on_success`, `then`) and marks the handle, but the function itself
runs to its last line — Python has no way to stop a thread mid-call, and
`JobHandle.cancel()` deliberately does not pretend otherwise. Two consequences
worth designing around:

- a job that writes must check for cancellation at a safe point of its own
  (`if handle.cancelled: return`) instead of assuming the write never happens;
- a cancelled job still holds its worker until it returns, so a job that can
  block for minutes belongs on its own thread (`app.jobs.submit(..., repeating=True)`
  is the wrong tool — use a dedicated `threading.Thread` the app stops itself).

A screen that navigates away while a job runs keeps the job; if its
`on_success` touches widgets that no longer exist, guard it with
`if self.is_current:`.

### OS-scheduled background tasks

For work that should be scheduled with the operating system across app pauses
(backed on Android by `JobScheduler` via `PyMobileBackgroundJobService`, API
24+, with no external Gradle dependencies), use `app.background_tasks`:

```python
from pymobile import BackgroundTaskConstraints, MIN_PERIODIC_INTERVAL_S

constraints = BackgroundTaskConstraints(
    requires_network=True,
    requires_charging=True,
    persisted=True,  # add RECEIVE_BOOT_COMPLETED to permissions
)
app.background_tasks.schedule_once(
    "upload-logs",
    delay_s=60,
    constraints=constraints,
    payload={"batch": 1},
)
app.background_tasks.schedule_periodic(
    "sync-feed",
    MIN_PERIODIC_INTERVAL_S,  # Android minimum is 900 s (15 min)
)
app.background_tasks.on_task(lambda ev: print(ev.task_id, ev.payload))
app.background_tasks.drain_pending()  # events recorded while Python was stopped
app.background_tasks.list_scheduled()
app.background_tasks.cancel("upload-logs")
app.background_tasks.cancel_all()
```

---

## HTTP cache and offline mode

Disk-backed cache for GET requests.

```python
from pymobile import HttpCache, HttpClient

client = HttpClient(
    base_url="https://api.example.com",
    cache=HttpCache(),          # or HttpCache("http-cache.json")
)

# Cached request — returns instantly from cache if fresh
response = client.get_cached("/items", ttl=300)   # 5 minutes

# If network fails, stale cache is returned (offline mode)
# response.from_cache tells you if the data came from cache
```

---

## Async HTTP

Non-blocking requests that don't freeze the UI.

```python
future = client.get_async("/items")
future.then(
    on_success=lambda r: self.update_list(r.json()),
    on_error=lambda err: self.show_error(err),
)

future.done       # True when finished
future.cancel()   # suppress callbacks
result = future.get(timeout=10)   # block if needed
```

Methods: `get_async`, `post_async`, `put_async`, `delete_async`. Each returns
an `HttpFuture` for that in-flight request; use `.done`, `.cancel()`, `.get()`
or `.then(...)` to observe it. `get()` returns a `Response` or raises the
request error.

---

## Input validation

Pure logic, no UI dependency.

```python
from pymobile import Validator

v = Validator({
    "email":    ["required", "email"],
    "name":     ["required", {"min_length": 2}, {"max_length": 50}],
    "age":      ["optional", "integer", {"between": [1, 120]}],
})

errors = v.validate({"email": "bad", "name": ""})
# {"email": "must be a valid email address", "name": "is required"}

v.validate_or_raise({"email": "bad"})   # raises ValidationError
```

Empty values — `None`, `""`, whitespace only, an empty list — follow three
rules:

* `required` reports `"is required"` (whitespace does not count as a value);
* `optional` lets the field stay empty; its other rules run only when it is
  filled — except `matches`, which still fails while the other field is
  filled, so a password with an empty confirmation is rejected;
* a field with neither is validated as is: `["email"]` rejects `""`.

`integer` accepts plain digits with an optional sign (not `"4_2"`), and
`number` rejects `"nan"` and `"inf"`.

### Mapping domain errors to form fields

Keep field-level rules in the UI, and let the domain/service layer return
field-keyed errors for rules the form cannot know about (for example, a
unique username or an API rejection). `Form.set_errors()` places each
message beside the `FormField` with the same name:

```python
from pymobile import Form, FormField, ValidationError

form = Form(
    FormField("email", label="Email", required=True, rules=["email"]),
    FormField("username", label="Username", required=True, rules=[{"min_length": 3}]),
)

# The form has already passed its local rules. The account service can still
# reject a value for a domain reason and report the field that owns the error.
try:
    account_service.save(form.values)
except ValidationError as error:
    form.set_errors(error.errors)  # {"username": "That name is already taken."}
```

`set_errors()` replaces the form's current error mapping, marks invalid fields
touched and clears messages for fields not in the new mapping. A typo or a
server error keyed to a field that is not in the form raises `ValueError`
instead of disappearing silently. Pass `{}` to clear all mapped errors. Keep
persistence and domain validation in a repository or service, then pass its
field-keyed errors back to the form.

Validators come in two forms:

* **bare strings** — `required`, `optional`, `email`, `integer`, `number`,
  `boolean`. Use them as-is: `["required", "email"]`.
* **rules with an argument** — `length`, `min_length`, `max_length`,
  `between`, `min`, `max`, `matches`, `one_of`, `regex`. These always need a
  value, so write them as a one-key mapping: `{"min_length": 2}`,
  `{"between": [1, 120]}`. A bare `"min_length"` is an error — there is no
  sensible default length.

### Translating the messages

The built-in messages are English, but they are not hard-wired. Every rule has
a stable **id** and an English default (`DEFAULT_MESSAGES` in
`pymobile.core.validation`); a message is taken from the first of these that
has it:

1. `Validator(..., messages={...})` — for one validator. The key is a rule id
   (`"required"`) or `"field.rule"` for a single field (`"email.required"`); the
   value is a `str.format` template, or a callable that receives the rule's
   parameters as keyword arguments (handy for plural forms). The callable must accept
   every parameter the rule passes, even ones it does not use: `min_length` also passes
   `maximum=None`, so write `lambda minimum, **_: …`.
2. the translation catalogue, under `validation.<rule id>` — **one** translation
   for every validator in the app, looked up when the message is produced, so a
   language switch at run time is followed.
3. the English default.

```python
Validator(
    {"email": ["required", "email"], "name": ["required", {"min_length": 2}]},
    messages={
        "required": "This field is required",
        "email.email": "Enter a valid email address",  # only the email field
        "min_length": "Use at least {minimum} characters",
    },
)

# or once, for the whole app — the same ids, prefixed with "validation.":
translations.load({
    "validation.required": "This field is required",
    "validation.email": "Enter a valid email address",
    "validation.min_length": "Use at least {minimum} characters",
}, language="en")
```

| Rule id | Default text | Placeholders |
| --- | --- | --- |
| `required` | `is required` | |
| `email` | `must be a valid email address` | |
| `min_length` / `max_length` | `must be at least {minimum} characters` / `must be at most {maximum} characters` | `minimum`, `maximum` |
| `integer` / `number` / `boolean` | `must be an integer` / `a number` / `a boolean` | |
| `between` / `min` / `max` | `must be between {low} and {high}` | `low`, `high` |
| `matches` | `does not match` (the `{"matches": "field"}` form: `does not match {field!r}`) | `field` |
| `one_of` | `must be one of: {choices}` | `choices` |
| `regex` | `must match {pattern!r}` | `pattern` |

`matches_field` (the field form of `matches`) and `length` (both ends of a
length rule) are also ids: an override for `matches` or `length` covers them
unless the more specific id is overridden too. An id that does not exist —
`messages={"requird": …}` — is an error at construction, not a message that
silently never shows. The bare rule functions (`required("")`) return the same
translated text, and a rule you write yourself keeps its own message.

---

## Plugins

Extend the app without touching its code.

```python
from pymobile import Plugin, plugins

class AnalyticsPlugin(Plugin):
    name = "analytics"

    def activate(self, app):
        app.on("screen:change", self.track)

    def track(self, event):
        print(f"screen: {event.source}")

plugins.register(AnalyticsPlugin())
# Activated automatically in App.run()
```

Hooks: `activate(app)`, `on_app_start(app)`, `on_app_stop(app)`.

---

## Reacting to events

Subscribe from a screen and the handler is removed when the screen goes away:

```python
class TimerScreen(Screen):
    def on_mount(self) -> None:
        self.on("pomodoro:tick", self.on_tick)   # cancelled on unmount

    def on_tick(self, event) -> None:
        self.clock.text = event.get("remaining")
```

With `app.on()` the handler of a popped screen stays subscribed: it keeps
firing, keeps the screen alive, and runs twice as soon as the screen is pushed
again. `self.on()` avoids that. To bind a handler registered elsewhere, pass
the screen: `app.on("tick", handler, screen=self)`.

---

## Notifications

```python
app.notify("Done", "File saved")               # returns a notification id
app.notify("Syncing", "In progress…", ongoing=True)   # cannot be swiped away
app.notifications.cancel(notification_id)
```

The notification channel is created automatically. On Android 13+ you need the
`POST_NOTIFICATIONS` permission — see below.

### Requirements for notifications to work

1. **Declare the permission in `pymobile.toml`:**

```toml
permissions = [
    "android.permission.INTERNET",
    "android.permission.POST_NOTIFICATIONS",
]
```

2. **Request the permission at runtime** (after the screen is visible):

```python
from pymobile import Permission

results = self.app.permissions.request(Permission.POST_NOTIFICATIONS)
if results.get(Permission.POST_NOTIFICATIONS.value, False):
    self.app.notify("Title", "Body")
```

3. **Check device settings** — ensure notifications are enabled for the app:
   *Settings → Apps → Your App → Notifications*.

`pymobile build` reminds you of step 1 only when it is needed: if the project
targets Android 13+ (the default), does not declare `POST_NOTIFICATIONS`, **and**
its code posts a notification (`app.notify(...)`, `app.notifications.notify(...)`,
`Notifications(...)`), the build prints
`targetSdk >= 33 without POST_NOTIFICATIONS: notifications stay hidden` with the
file and line of the call. An app that never notifies gets no warning. The scan
covers the files that ship in the APK (`exclude`, `tests/` and virtualenvs are
skipped) and ignores comments and docstrings.

A default `pymobile build --native` is enough. `DeviceServices.notify()`
creates the notification channel on every post, so you do not need to rebuild
the JNI bridge with `PYMOBILE_BUILD_JNI=1`. That flag is only for changing
the C source (see [Contributing](#contributing)).

### Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Permission dialog doesn't show | Missing from `pymobile.toml` | Add `POST_NOTIFICATIONS` to `permissions` |
| `notify()` returns ID but nothing shows | System notifications disabled | Enable in device Settings → Apps → Notifications |
| `SecurityException` in logcat | Permission not granted | Request permission at runtime |

---

## Vibration

```python
app.vibrate(100)                               # one shot, milliseconds
app.vibration.preset("success")
app.vibration.pattern([0, 100, 50, 100])       # [wait, buzz, wait, buzz]
app.vibration.cancel()
```

Presets: `tick`, `click`, `double`, `success`, `error`, `heartbeat`.

Pulses shorter than about 50 ms cannot be felt on most hardware, so short
values are stretched automatically and waveforms are sent with explicit
amplitudes — several devices silently ignore the default.

---

## Files, audio, the clipboard and sharing

Six things every phone app can do and the framework could not: choose a file,
play a sound, record one, copy to the clipboard, share a link, and draw.

### Picking a file

```python
file = app.pick_file("audio/*")          # PickedFile or None
if file is not None:
    print(file.path, file.name, file.size, file.mime)

picked = app.pick_files(".wav,.mp3")     # several at once
photo = app.pick_image()                 # camera or gallery

# Save / export via Android Storage Access Framework (returns URI or None)
saved_uri = app.save_file("report.csv", suggested_name="report.csv", mime_type="text/csv")
folder_uri = app.pick_directory()
```

`accept` takes a MIME type (`"audio/*"`), a comma-separated list, or an
extension (`".wav"`) that is translated for you. The result is a
`PickedFile(path, name, size, mime)` pointing at a copy in the app's own cache:
a `content://` URI stops being readable the moment the activity goes away, and a
plain path behaves like a packaged asset. The call blocks until the user
answers, the same way a permission dialog already did, so app code stays top to
bottom. A cancelled picker returns `None` — never an exception.

Reading and saving is ordinary Python:

```python
from pathlib import Path

seconds = len(Path(file.path).read_bytes()) / 16000   # a rough WAV estimate
```

### Playing audio

```python
player = app.audio("assets/beep.wav", on_end=lambda: print("done"), volume=0.8)
player.play()                 # returns at once — the UI keeps running
player.pause()                # keeps the position
player.seek(12_000)           # milliseconds
player.position, player.duration
player.volume = 0.3
player.release()
```

`play()` never blocks: Android's `MediaPlayer` is prepared asynchronously and
the position is published from the app's own timer, so `on_tick(position_ms)`
works on every Android version and a metronome can follow it. `loop=True`,
`mute()`/`unmute()` and `app.audio(...)` (which wires the player to the app's
timers) are there too. A `https://` source streams.

`on_end` does not need `on_tick`: the player watches the position for you
while the platform is still preparing the file (refreshing `duration` as soon
as it is known) and reports the end exactly once per `play()` — a pause, a
stop or a release never fake it, and a replay reports the next real end.

### Recording

```python
recorder = app.recorder()
recorder.start()              # asks for RECORD_AUDIO first
...
take = recorder.stop()        # a PickedFile: same shape as a picked one
recorder.cancel()             # throw the take away
```

A denied microphone raises a `PlatformError` that says which line of
`pymobile.toml` to add, instead of writing a zero-length file.

### Clipboard and the share sheet

```python
app.copy("https://example.com/room/42")   # True when it stuck
app.clipboard()
app.share(url="https://example.com/a b")  # the space is escaped for you
app.share("Look at this", "https://example.com", subject="Room")
app.share_file("report.pdf", text="See attached", subject="Invoice")
app.share_files(["report.pdf", "photo.jpg"], text="Bundle")
```

`share()` opens the system sheet for plain text and URLs (combining text and
escaped URL inside `EXTRA_TEXT` so SMS, browsers, and messengers all handle it
cleanly). `share_file()` and `share_files()` share local files through the
built-in `PyMobileFileProvider` using temporary `content://` read permissions
(`FLAG_GRANT_READ_URI_PERMISSION`, avoiding `FileUriExposedException` on
Android 7+). Clipboard reads and writes are dispatched on Android's main
`Looper`, and share calls return `False` when the platform has no target — so a
"Share" button can tell the truth instead of silently doing nothing.

## Permissions

```python
from pymobile import Permission

app.permissions.has(Permission.CAMERA)              # bool
app.permissions.request(Permission.CAMERA)          # {'android.permission.CAMERA': True}
app.permissions.missing([Permission.CAMERA, "VIBRATE"])
app.require_permissions(Permission.CAMERA)          # raises PermissionDeniedError if denied
```

Catch denials with `from pymobile import PermissionDeniedError`.
`PermissionError_` remains a compatible alias of the same exception class;
existing imports and exception handlers do not need to change immediately.

Three spellings are accepted: `"CAMERA"`, `"android.permission.CAMERA"` and
`Permission.CAMERA`.

`app.permissions` is the app-owned `PermissionManager` connected to the active
platform bridge. Use it for permission checks and runtime requests rather than
creating a second manager with a different bridge. On Android, version-gated
permissions (`POST_NOTIFICATIONS` on API < 33; `BLUETOOTH_SCAN`,
`BLUETOOTH_CONNECT`, and `BLUETOOTH_ADVERTISE` on API < 31) are evaluated using
the rules of the device's API level rather than always reporting denied.

When a user permanently denies a permission or disables notifications, send
them straight to the relevant system screen with `app.app_settings`:

```python
app.app_settings.open()                       # app details & permissions
app.app_settings.open_notifications()         # notification channels
app.app_settings.open_location()              # GPS / location toggle
app.app_settings.open_bluetooth()
app.app_settings.open_wifi()
app.app_settings.open_nfc()
app.app_settings.open_battery_optimization()
enabled = app.app_settings.notifications_enabled()
```

### Three rules that save hours

**1. Declare every permission in `pymobile.toml`.** Android denies an
undeclared permission *silently* — no dialog appears at all. The compiler warns
you when code requests something the manifest lacks:

```
! requested in code but not declared in pymobile.toml: android.permission.CAMERA
  — Android will deny them without showing a dialog
```

**2. Ask after the first screen is visible.** A request issued before the
window exists is dropped by the system. Put it in `on_show()`, not before
`app.run()`:

```python
def on_show(self) -> None:
    if self.visits == 1:
        self.app.permissions.request(Permission.CAMERA)
```

**3. Two refusals disable the dialog forever.** Android then returns an instant
denial. PyMobile detects this and opens the app's settings page with an
explanation, instead of failing mutely.

---

### Bluetooth

Bluetooth needs permissions that depend on the Android version. Android 12 and
newer ask at runtime for `BLUETOOTH_SCAN` and `BLUETOOTH_CONNECT`. Older
versions grant `BLUETOOTH` and `BLUETOOTH_ADMIN` when the app is installed, and
scanning on them also needs `ACCESS_FINE_LOCATION`.

Declare all of them in `pymobile.toml`:

```toml
permissions = [
    "android.permission.BLUETOOTH",
    "android.permission.BLUETOOTH_ADMIN",
    "android.permission.BLUETOOTH_SCAN",
    "android.permission.BLUETOOTH_CONNECT",
    "android.permission.ACCESS_FINE_LOCATION",
]
```

Then request the runtime ones before you use Bluetooth:

```python
from pymobile import Permission

results = self.app.permissions.request(
    Permission.BLUETOOTH_SCAN, Permission.BLUETOOTH_CONNECT
)
if not all(results.values()):
    self.app.toast("Bluetooth permission is needed")
```

`BLUETOOTH_SCAN` and `BLUETOOTH_CONNECT` are runtime permissions, so the
system asks the user. The build warns when the code uses a `Permission.X` that
is not declared in `pymobile.toml`.

## HTTP requests

A client built on the standard library — no third-party dependency, so nothing
extra lands in the APK.

```python
from pymobile import HttpClient

client = HttpClient(
    base_url="https://api.example.com",
    headers={"Authorization": "Bearer ..."},
    timeout=10,
    retries=2,           # exponential backoff
)

client.get("/items", params={"page": 2})
client.post("/items", json={"name": "Widget"})
client.put("/items/1", json={"name": "Updated"})
client.delete("/items/1")
```

`retries`, `backoff`, `cache`, `security`, `user_agent`, `base_url`,
`timeout_budget`, `max_redirects` and `max_workers` are set once on
`HttpClient(...)`. A request accepts `json`, `data`, `files`, `compress`,
`headers`, `timeout`, `retry_safe` and `stream`; `get` also takes `params`. Passing a client option to a verb, as in
`client.get("/items", retries=2)`, raises a `TypeError` that says where the
option belongs.

`retries` applies only to GET, HEAD and OPTIONS. POST, PUT and DELETE are not
retried automatically, because a retry could repeat a side effect. Pass
`retry_safe=True` on one request to opt in.

`timeout` bounds **one attempt**; `timeout_budget` bounds the **whole call**,
retries and backoff included. `timeout=2, retries=3` used to take 8.4 s to
give up:

```python
client = HttpClient(timeout=2, retries=3, timeout_budget=5)   # five seconds, at most
```

**Connections are reused.** One socket (and one TLS handshake) serves every
request to the same host until the server or the client closes it; `close()`
drops the idle sockets and `with HttpClient() as client:` does it for you.
`App.stop()` closes `app.http`.

**Compressed bodies are decoded.** The client asks for `gzip, deflate` and
unpacks the body when a server compresses anyway, so `response.text` is text —
a hand-set `Accept-Encoding: identity` no longer means raw gzip bytes.

**Uploads.** `files=` builds a `multipart/form-data` body — the boundary, the
CRLFs and the terminating part are handled once, correctly:

```python
client.post("/upload",
            data={"title": "Holiday"},
            files={"photo": ("p.jpg", b"...", "image/jpeg")})   # or a Path
client.post("/events", json=big_payload, compress=True)          # gzip the request
```

**Downloads.** `stream=True` returns as soon as the headers arrive and leaves
the body on the socket; `iter_content()` reads it in chunks and releases the
connection, so a 30 MB file is not held in memory three times over:

```python
with client.get("/big.zip", stream=True) as response:
    for chunk in response.iter_content(64 * 1024):
        handle.write(chunk)
```

**Secrets.** A URL logged at debug level no longer carries its token:
`access_token`, `token`, `api_key`, `secret`, `password`, `sig` and friends are
masked as `***` (`redact_url()`), because a debug log ends up in logcat.

Synchronous verbs return a `Response`; `HttpFuture.get()` returns the same
object for an asynchronous request:

```python
response = client.get("/items")

response.status      # 200
response.ok          # True for 2xx
response.json()      # parsed JSON
response.text        # decoded text
response.content     # raw bytes
response.headers     # lowercase keys
response.elapsed     # seconds
```

`response.text` decodes with the `charset` from `Content-Type` (the parameter
is matched case-insensitively); an unknown or invalid charset falls back to
UTF-8 with replacement instead of raising. After a redirect chain,
`response.url` is the URL that actually answered — including for 4xx/5xx.

**Error statuses are returned, not raised** — they are valid HTTP responses:

```python
response = client.get("/missing")
if not response.ok:
    print(response.status)        # 404

response.raise_for_status()       # raises NetworkError for 4xx/5xx
```

Retries cover connection failures and 408/425/429/5xx.

HTTPS works out of the box: a bundle of root certificates is packaged into the
APK, because Android provides no certificate file where OpenSSL looks for one.

For production, restrict where the client may go:

```python
from pymobile import HttpClient, HttpSecurityPolicy

client = HttpClient(
    base_url="https://api.example.com",
    security=HttpSecurityPolicy(
        require_https=True,                        # plain http:// is refused
        allowed_hosts={"api.example.com", "cdn.example.com"},
    ),
)
```

A blocked URL raises `NetworkError` before anything is sent. The policy is
checked again on every redirect, so a server cannot bounce a request to
another host or downgrade it to HTTP, and `Authorization`/`Cookie` headers are
dropped when a redirect leaves the original origin. Host names are compared
case-insensitively. The default policy allows everything, for local
development.

Remember to list `android.permission.INTERNET` in your config.

---

## Secrets

An API token written to `Storage` sits in a plain JSON file inside the app's
data directory, and inside every backup of it. `app.save_secret()` keeps it
encrypted with a key the Android keystore holds, so only this app on this
device can read it back:

```python
app.save_secret("api_token", token)     # True when stored
token = app.load_secret("api_token")    # None when absent
app.delete_secret("api_token")
```

On Android the value is sealed with AES-GCM; the key never leaves the keystore.
The desktop stub keeps secrets in memory for the run, which is the honest answer
to "there is no keystore here", and a bridge with no support raises
`NotImplementedError` instead of writing the secret in the clear.

A secret read after a reinstall or a restored backup comes back as `None` — the
old key is gone — and the app asks the user to sign in again.

---

## Languages

The device language plus a small catalogue, which is usually all a mobile app
needs. `gettext` and `.mo` files keep working — the standard library is
packaged in full.

```python
from pymobile import t, translations, device_language

translations.load_dir("locales")          # locales/en.json and other catalogue files
translations.use(device_language(default="en"))

Label(t("greeting", name="Alex"))         # "Hello, Alex!"
```

```json
{
  "greeting": "Hello, {name}!",
  "items": {
    "one":   "{count} item",
    "other": "{count} items"
  }
}
```

```python
t("items", count=1)     # 1 item
t("items", count=3)     # 3 items
t("items", count=5)     # 5 items
```

The plural form is chosen by the CLDR rule of the catalogue's *language* —
Ukrainian and Russian (`one`/`few`/`many`), Polish (21 → `many`: *21 plików*),
Czech, Slovak, the Baltic and South Slavic languages, Romanian, Slovenian,
Arabic, Hebrew, Irish, Welsh, French/Portuguese (0 and 1 → `one`), languages
without plurals (Chinese, Japanese, Korean, …), and the English rule for the
rest. A form missing from the catalogue falls back to `other`, then `many`.
An explicit `zero` form is used for 0 in any language.
`plural_category(21, "pl")` returns the category directly. Lookup falls back from `pt-br` to `pt` and
then to the default language. A missing key renders as a visible marker —
`⟦stats.unknown⟧` — rather than as the bare key, so an untranslated string reads
as a placeholder instead of a typo in the screen (it is also logged once).
`translations.missing = "key"` restores the old bare-key output, `"empty"`
hides it, and any string with `{key}` is used as the template.

### Keys are flat — a dot is part of the key

A catalogue is **one level** of `"key": "text"` pairs, so the key a dotted
lookup needs is the whole dotted name. A file written with sections is expanded
at load time, which makes both spellings work:

```
{ "stats": { "balance": "Balance" } }    → key "stats.balance" (expanded on load)
{ "stats.balance": "Balance" }           → the same key, written flat
```

Both `t("stats.balance")` calls find `Balance`. The automatic expansion is
reported at debug level, not as a warning. Pass `flatten=False` (or
`load_file(..., flatten=False)`) to keep the strict flat reading instead;
nested namespaces then remain unreachable and produce a warning. Explicit
`flatten=True` is equivalent to the default:

```python
translations.load_dir("locales", flatten=True)      # {"stats": {"balance": …}} → "stats.balance"
```

```python
from pymobile import flatten_catalogue              # or expand one mapping yourself

translations.load(flatten_catalogue({"stats": {"balance": "Balance"}}), language="en")
```

The one nested shape that is never expanded is a plural form map, whose keys are
all CLDR quantity names (`zero`/`one`/`two`/`few`/`many`/`other`):

```json
{ "items": { "one": "{count} item", "other": "{count} items" } }
```

Any other nested object is a namespace, so `flatten_catalogue()` turns it into
dotted keys — name a section after its content, not after a quantity.

Switching language redraws whatever is on screen — `translations.use("en-GB")` is
enough, because `t()` runs inside `build()` and the screen is rebuilt for you.

`device_language()` reads the real system setting on Android — including
Android 13 per-app language overrides — and the usual environment variables on
a desktop. Force one during development with `PYMOBILE_LANGUAGE=en-GB`.

Already using xgettext? `translations.install_gettext("app", "locale")` reads
your compiled `.mo` catalogues instead.

### Numbers, dates and money

Formatting follows the language too — no Babel, no ICU, nothing to install:

```python
from datetime import date, time
from pymobile import format_number, format_percent, format_currency, format_date

format_number(1234567.891, 2)                 # 1,234,567.89
format_percent(0.256)                         # 26%
format_currency(1250, "USD")                 # $1,250.00
format_currency(9.5, "EUR", language="en-GB") # €9.50
format_date(date(2026, 10, 1), "long")        # October 1, 2026
format_date(date(2026, 10, 10), "full", language="en-GB")  # Saturday 10 October 2026
format_date(day, pattern="d MMMM")            # custom month-and-day pattern
format_time(time(14, 5))                      # 2:05 PM
```

The language is the active catalogue's (`translations.use(...)`) unless you
pass `language=`. Built in: English (US, GB, AU, CA, IE), Ukrainian, Russian,
Polish, Czech, German (DE, AT, CH), French (FR, CA, CH), Spanish (ES, MX, US),
Italian, Portuguese (BR, PT), Dutch, Romanian and Turkish; other languages use
English formats. Numbers are rounded half-to-even from their decimal value,
so `0.1 + 0.2` prints as `0.3`.

Inside a catalogue the same formats are placeholder specifiers, so the
translator decides the wording and the code passes raw values:

```json
{ "total": "Total: {sum:currency:USD}, due {day:date:long}" }
```

```python
t("total", sum=1250, day=date(2026, 10, 1))   # Total: $1,250.00, due October 1, 2026
```

Three more helpers cover the strings a phone app writes almost as often —
a file size, "5 minutes ago", and a list of names:

```python
from datetime import datetime, timedelta
from pymobile import format_bytes, format_list, format_relative_time

format_bytes(1536)                     # "1.5 KB"      Ukrainian: "1,5 KB-units"
format_bytes(1024, binary=True)        # "1.0 KiB"     IEC units, 1024 per step
format_relative_time(datetime.now() - timedelta(minutes=5), language="uk")
                                       # "5 minutes ago", in Ukrainian
format_relative_time(datetime.now() + timedelta(minutes=3), language="uk")
                                       # "in 3 minutes", in Ukrainian
format_list(["Kyiv", "Lviv", "Odesa"], language="uk")   # joined with the Ukrainian "and"
format_list(["a", "b", "c"])           # "a, b, and c"
```

The examples above are the English output; the same calls with
`language="uk"` spell the units, the plural forms and the conjunction in
Ukrainian (the "ago"/"in" words included), and every other language in the
table does the same for itself.

`format_relative_time` takes a `datetime`, an ISO-8601 string or a number of
seconds, and reads "ago" for the past and "in …" for the future; the unit and
its plural form follow the language (Ukrainian distinguishes 1 / 2 / 5 of an
hour). `format_bytes` shows the amount in the unit that keeps it under a
thousand, `binary=True` switches to the IEC names, and `format_list` joins
with the language's own conjunction. All three are locale-aware: the
separator, the unit names and the conjunction come from the language, not
from a setting you have to pass.

Specifiers: `number`, `number:2`, `percent`, `percent:1`, `currency:EUR`,
`date`, `date:long` (`short`/`medium`/`long`/`full`), `time`, `time:medium`,
`datetime`, `bytes`, `relative`, `list`. Anything else is Python's own format
spec (`{x:.2f}`). A value that does not fit its specifier is logged and the
text is shown unformatted rather than crashing the screen.

---

## Events

A synchronous event bus decouples UI from application logic. Each callback
receives an immutable `Event` with a `name`, optional `source`, and `get(key,
default)` method for its payload. `app.on()` returns a subscription handle that
can be cancelled individually.

```python
# framework events
app.on("app:start",           lambda e: ...)
app.on("app:stop",            lambda e: ...)
app.on("app:render",          lambda e: ...)
app.on("app:locale",          lambda e: ...)   # system language changed; e.source = "uk-UA"
app.on("app:orientation",     lambda e: ...)   # "portrait" or "landscape"
app.on("app:deep_link",       lambda e: ...)   # incoming URI on launch / onNewIntent
app.on("app:background_task", lambda e: ...)   # JobScheduler task fired; e.source = task_id
app.on("connectivity:change", lambda e: ...)   # live network transport transition
app.on("sensor:reading",      lambda e: ...)   # continuous hardware sensor sample
app.on("ble:device",          lambda e: ...)   # BLE scan discovery
app.on("nfc:tag",             lambda e: ...)   # NFC tag discovered in reader mode
app.on("screen:change",       lambda e: print(e.source))

# your own events
app.events.emit("cart:updated", source="CartScreen", count=3)
app.on("cart:updated", lambda e: print(e.get("count")))

subscription = app.on("x", handler)
subscription.cancel()          # removes THIS subscription only

# remove handlers
app.off("cart:updated")                 # removes all, returns count
app.off("cart:updated", handler)        # every registration of handler
app.off("cart:updated", self.on_cart)   # bound methods work too
app.events.off_all("cart:updated")      # same as off(name), via EventBus
```

`app.on("event", None)` raises `TypeError` immediately instead of failing
silently later. Handlers are compared with `==`, so `off()` recognises a bound
method even though `self.on_cart` is a new object each time. If the same
function is subscribed twice (two screens), each `Subscription.cancel()` removes
only its own registration. Inside a screen, `self.on(...)` is cancelled for you
when the screen unmounts.

An exception inside one handler is logged and never prevents the others from
running.

---

## Timers

Schedule work without importing `threading`. Callbacks run on the UI side,
like a button handler, so a tick can update widgets directly and draws one
frame; the same code runs on desktop and device. For blocking work — a network
poll — pass `background=True` and hand results over with `app.dispatch()`
(see [Threads and the UI](#threads-and-the-ui)).

```python
# every second — drive a clock, poll a sensor, tick a game
ticker = app.set_interval(1000, self.on_tick)

# once, after a delay — dismiss a splash, auto-save
app.set_timeout(250, splash.dismiss)

# stop early
ticker.cancel()
```

Every call returns a `TimerHandle` with `.cancel()` and `.cancelled`. An
exception inside a callback is logged and does **not** stop a repeating
timer. All timers are cancelled automatically when the app stops, but you
should still cancel a repeating timer in `on_unmount()` so a popped screen
does not keep ticking:

```python
def on_unmount(self) -> None:
    self.ticker.cancel()
```

`Scheduler` is the lower-level service behind these methods. App code should
normally use `app.set_interval()` and `app.set_timeout()` so timer callbacks
follow the app's event-loop and lifecycle rules.

### Intervals do not drift

Ticks are scheduled against a fixed timeline — tick *n* is due at
`start + n × interval` — so the time your callback spends working is not added
to the next wait. A one-second timer is still on the second an hour later,
which matters for clocks, metronomes and games.

```python
app.set_interval(1000, self.tick)                          # aligned (default)
app.set_interval(1000, self.poll, drift_correction=False)  # fixed pause between runs
```

Deadlines missed while the device was asleep are skipped rather than fired as
a burst, so a metronome stays in phase instead of stuttering to catch up. Use
`drift_correction=False` for a poller that must not overlap itself.

---

## Configuration reference

Everything lives in `pymobile.toml` (or a `[tool.pymobile]` table inside
`pyproject.toml`).

```toml
[app]
# --- identity ---
name = "My App"                 # shown under the launcher icon
package = "com.example.myapp"   # reverse-DNS, lowercase segments
version = "1.0.0"
version_code = 1                # integer; must increase for each Play upload

# --- entry point ---
entrypoint = "main.py"
source_dir = "."

# --- Android platform ---
min_sdk = 24                    # Android 7.0 — the lowest CPython 3.14 runs on
target_sdk = 35                 # Android 15
orientation = "portrait"        # portrait | landscape | sensor | user

# Every permission requested at runtime must be listed here.
permissions = [
    "android.permission.INTERNET",
    "android.permission.VIBRATE",
    "android.permission.POST_NOTIFICATIONS",
]

# --- resources ---
icon = "assets/icon.png"        # optional; default icon used otherwise
allow_backup = false            # keep the private store out of cloud/adb backups

# --- build ---
abis = ["arm64-v8a"]
output_dir = "apk"                # not "build": that name is in most .gitignore files
optimize = false                # ship bytecode instead of sources (needs Python 3.14 on the
                                # build host, or PYMOBILE_PYTHON pointing at it)
strip_debug = true              # -OO: drop docstrings and asserts
exclude = ["docs/**", "secrets/**"]   # added to the built-in defaults
exclude_only = false                    # true = use exclude as written
```

| Key | Default | Meaning |
| --- | --- | --- |
| `name` | `PyMobile App` | display name |
| `package` | `org.pymobile.app` | unique application id |
| `version` | `0.1.0` | user-visible version |
| `version_code` | `1` | internal build number |
| `entrypoint` | `main.py` | module to execute |
| `source_dir` | `.` | root of your sources |
| `min_sdk` | `24` | oldest supported Android; lower values are raised to 24 with a warning |
| `target_sdk` | `35` | Android version you target |
| `orientation` | `portrait` | screen orientation |
| `permissions` | `["…INTERNET"]` | manifest permissions |
| `icon` | *(none)* | path to a square PNG |
| `allow_backup` | `false` | let Android back up the app's private data |
| `abis` | `["arm64-v8a"]` | architectures |
| `output_dir` | `apk` | where the APK is written (used to be `build`; the build warns when an older APK is still sitting there) |
| `optimize` | `false` | package `.pyc` when enabled; for `--native` the bytecode must match the device's Python 3.14 — the build uses the running interpreter when it is 3.14, or a `python3.14`/`PYMOBILE_PYTHON` interpreter when the host differs, and only falls back to sources with a warning when neither exists (which is why the `init` template ships `optimize = false`) |
| `strip_debug` | `true` | compile with `-OO` |
| `exclude` | *(none)* | glob patterns to skip, **added to** the built-in list below |
| `exclude_only` | `false` | `true` = `exclude` replaces the built-in list (advanced; the build then warns if `output_dir` would ship itself) |
| `asset_suffixes` | `[]` | extra file extensions to package, for example `[".csv", ".db"]`; the defaults cover `.py`, `.json`, `.txt`, `.toml`, images and fonts |
| `dependencies` | `[]` | pure-Python PyPI packages bundled into the APK; see [Third-party Python packages](#third-party-python-packages-experimental) |
| `minimal_stdlib` | `false` | drop desktop-only stdlib packages (`pydoc`, `unittest`, `venv`, `pdb`, `xmlrpc`); saves about 0.5 MB |
| `no_ssl` | `false` | leave OpenSSL, `ssl.py` and the CA bundle out; saves about 4.4 MB, **and HTTPS stops working** |

Every value is validated **before** the build starts, and each error carries a
fix:

```
✗ Invalid package name 'Bad_Package'
  hint: Use reverse-DNS with lowercase segments, e.g. com.example.myapp
```

`exclude` **adds** to the built-in patterns: writing `exclude = ["docs/**"]`
never drops the `build/**` rule, so the output directory (and the previous APK
inside it) is not packaged. The default `apk/` is excluded for the same reason. `exclude_only = true` turns that off and the build
then warns when it can see that `output_dir` would ship itself. The defaults are
exported as `pymobile.core.config.DEFAULT_EXCLUDE`. The 38 built-in patterns are:

- caches and build output: `**/__pycache__/**`, `**/*.pyc`, `**/*.pyo`, `build/**`, `dist/**`, `apk/**`, `.venv/**`, `venv/**`
- tests: `**/tests/**`, `tests/**`, `**/test_*.py`
- version control and editor folders: `.git/**`, `.github/**`, `.idea/**`, `.vscode/**`
- documentation: `*.md`, so a `README.md` in the project is not packaged
- secret-like files: `.env`, `.env.*`, `*.jks`, `*.keystore`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.ovpn`, `id_rsa`, `id_rsa.*`, `secrets/**`, `secret/**`, `secrets.json`, `secrets.*.json`, `credentials.json`, `credentials.*.json`, `.aws/**`, `.ssh/**`, `token.json`, `tokens.json`, `auth.json`

Two of those rules are backed by code, not only by the list above: a file that
looks like a credential (`.netrc`, `.npmrc`, `.pypirc`, `.git-credentials`,
`known_hosts`, `local.properties`, `id_rsa*`, `credentials.*`, `secrets.*`, any
`*.pem`/`*.key`/`*.p12`/`*.pfx`/`*.ovpn`) is skipped even if a project's own
`exclude` would have let it through, and the build lists what it kept out:
`! kept out of the APK as credentials: .netrc`. An APK is a public ZIP archive
— anything inside can be extracted, so a secret belongs in
`app.save_secret()`, not in the project folder.

If your app really needs one of these files, set `exclude_only = true` and write the patterns you want yourself.

Inspect the resolved configuration with `pymobile info` or
`pymobile info --json`. In Python, `load_config()` reads the configuration from
the current project directory and returns a validated `ProjectConfig`. Pass a
TOML file or a directory to `load_config(path)` when loading another project:

```python
from pymobile import ProjectConfig, load_config

config: ProjectConfig = load_config()
print(config.name, config.package, config.effective_min_sdk)
```

---

## First fifteen minutes

```bash
pip install pymobile
python -m pymobile init --name Counter my-counter
cd my-counter && python -m pymobile run
```

A window opens with the app that is now in `main.py`. No SDK, no device, no
Java. When you want an APK:

```bash
python -m pymobile setup-sdk && python -m pymobile build --native
```

- **[The five mistakes everyone makes](docs/BEGINNER-MISTAKES.md)** —
  `super().__init__()`, `on_press=self.save()`, a missing `refresh()`, a string
  where a widget belongs, an API key in the APK.

## Building an APK

### Startup validation

Native builds execute **trusted app startup code** on the desktop stub in a
child process by default, before packaging or reusing a cached APK. A missing
screen, startup exception, or 10-second timeout fails the build. Structural
builds can opt in with `--check-startup`.

The framework's default storage is temporary, but this is **not a security
sandbox**: explicit file writes and network calls still happen. For Android-only
startup, prefer a desktop guard. After independent device testing you can
explicitly bypass the check with `--skip-startup-check`; the build prints an
unverified-launch warning and performs only the advisory AST scan. Passing and
bypassing the desktop check are not substitutes for Android-device testing.

| Build mode / flag | Startup behaviour |
| --- | --- |
| `build --native` | validate startup by default, including before a cache hit |
| `build` | structural packaging only; do not execute startup by default |
| `build --check-startup` | also validate a structural build |
| `build --native --skip-startup-check` | explicit bypass with an unverified-launch warning |

The check and skip flags cannot be combined. The Python APIs follow the same
native default: `build_apk(config, native=True)` and
`BuildPipeline(config, native=True).run()`. `check_startup=True/False` explicitly
overrides it; `None` uses the build-mode default. A failed check stops with a
message such as `Startup check failed: The app rendered nothing.` and exit code
1 rather than a success message for a non-starting APK.

### What the phone tells your app

Three system events reach Python while the app is running. All three are
dropped into `App.handle_ui_event`, so they work the same on every front end
that sends them, and both can be ignored.

| Event | Sent when | Payload |
| --- | --- | --- |
| `app:system-theme` | the system switches light/dark (`uiMode` is in `configChanges`, so the activity survives and this is the only notification) | `"dark"` or `"light"` |
| `app:insets` | the keyboard opens or closes | the covered height in px, as a string |
| `app:locale` | the system language changes | BCP-47 tag |

```python
app = App("Photos", follow_system_theme=True)   # palette follows the system
app.on("app:insets", lambda event: self.scroll_to_field(int(event.source)))
```

Android specifics: the root container applies the system-bar, display-cutout
and IME insets itself, so content never sits under a bar or under the keyboard
(`SafeArea` is still there for the screens that want the space back). The
manifest sets `supportsRtl` and margins are start/end, so Arabic and Hebrew
mirror. Images are decoded on a worker thread, scaled to the view and rotated by
their EXIF orientation — a 48 MP camera photo no longer freezes a frame or
exhausts the heap.

### Certificate pinning

```toml
# pymobile.toml
[network.pins]
"api.example.com" = ["sha256/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="]
```

A pinned domain trusts **only** the listed certificates — the device's
user-installed roots stop being accepted for it, which is what a corporate proxy,
a "Wi-Fi inspector" app or a malware profile relies on to read HTTPS traffic.
Domains you do not list keep the system trust store, and cleartext stays denied.

A pin is the base64 SHA-256 of the certificate's SubjectPublicKeyInfo. Print one
from the live server (and pin **two**, a current and a backup key, or a routine
certificate rotation locks every installed app out):

```bash
openssl s_client -connect api.example.com:443 -servername api.example.com </dev/null   | openssl x509 -pubkey -noout   | openssl pkey -pubin -outform der   | openssl dgst -sha256 -binary | openssl enc -base64
```

### State across a destroyed window

Android destroys an Activity for reasons that have nothing to do with the user
leaving the app: back on the root screen then re-open, a configuration change
that is not in `configChanges`, a low-memory UI restart. PyMobile keeps the
interpreter alive through that and hands the next window the same app:

```python
class Draft(Screen):
    def __init__(self):
        super().__init__()
        self.body = TextInput(id="body")     # text survives on its own

    def on_stop(self) -> None:
        self.app.save_state()                # framework state + on_stop hooks

    def on_start(self) -> None:
        self.app.restore_state()             # after a restart in a new process
```

`on_stop` runs once per stop cycle when the window enters the background
(`onStop`, with an early `"save_state"` flush during `onSaveInstanceState` for
Android 7–8), and `on_start` runs when a window resumes the screen. While the
window is stopped, interactive widget events are suppressed, redundant bridge
renders are skipped, and non-interactive system events (`theme`, `locale`,
`orientation`, `deep_link`, `connectivity`, `background_task`, push messages)
still update app state.

Modified widget state across 25 interactive widgets (text inputs, switches,
checkboxes, sliders, pickers, tags, signatures, tabs, etc. — including cleared
prefilled fields and `True -> False` toggles) is saved under `pymobile.state`
and `pymobile.screens` in `app.storage`, keyed by stack index and widget id. On
process restart, saved state is applied before the first rendered frame and
`on_mount()`, deeper stack screens restore when re-pushed with a matching
screen class (and stale entries are dropped on class mismatch or root `reset()`),
and restoration is silent so `on_change` / `on_toggle` / `on_select` callbacks
do not fire spuriously. Clearing edited fields back to their defaults removes
the stale entry. Nothing here is a substitute for `Storage` — it covers what
the window itself held, not your domain data.

### Build commands

```bash
pymobile build --native                    # incremental
pymobile build --native --clean            # ignore the cache
pymobile build --native -v                 # per-stage timings
pymobile build --native --icon logo.png    # override the icon
pymobile build --native --output dist      # different directory
pymobile build --native --no-optimize      # ship .py for debugging
pymobile build --native --minimal-stdlib   # drop desktop-only stdlib
pymobile build --check-startup             # also validate a structural build
pymobile build --native --no-ssl           # drop OpenSSL (no HTTPS)
pymobile build --native --abi x86_64       # for the emulator
pymobile build --native                   # honours abis = [...] in the config
```

`abis = ["arm64-v8a", "x86_64"]` puts both architectures in one APK: it installs
everywhere, and it is the size of both together. `--abi` still builds one, which
is what you want for a device you know.

`--debug` marks the native APK `android:debuggable`, so `adb shell run-as`,
Layout Inspector and the Android Studio debugger can attach to it; it is
refused together with `--keystore`, and it changes the artifact name's mode, so
a debug APK is never reused for a release build.

```bash
pymobile build --native --bundle            # APK + the .aab Google Play needs
```

`--bundle` writes `apk/my-app-1.0.0.aab` beside the APK from the same manifest,
dex, assets and native libraries, then checks it with bundletool: `validate`
reads the whole bundle, and `build-apks --mode=universal` produces
`my-app-1.0.0-universal.apks`, an APK you can install to see exactly what a Play
install would deliver. Both steps need a JDK and `bundletool-all.jar`
(download it from [google/bundletool](https://github.com/google/bundletool/releases)
into `~/.andro/bundletool.jar`, or set `PYMOBILE_BUNDLETOOL`). Without them the
`.aab` is still written and the build says it was **not** verified — never
upload that one blind.

Uploading: Play requires `targetSdkVersion` 36 for new apps and updates from
31 August 2026, which is also PyMobile's default, and `setup-sdk` installs
`platforms;android-36` so the classes are compiled against the level the
manifest declares.

> Without `--native` you get a lightweight structural package used for quick
> checks. **It does not install on a device.** It is written to
> `apk/my-app-1.0.0-debug.apk`, so it never overwrites — and is never mistaken
> for — the installable `apk/my-app-1.0.0.apk` of a native build.

After startup validation, a build with unchanged inputs can reuse its APK:

```
✓ up to date: my-app-1.0.0.apk (16.4 MB)
```

The cache tracks application sources, configuration, icons, project-local Java
and packaged framework inputs. The native startup check still executes before
cache reuse; a cached APK cannot turn an invalid startup into a successful build.
Native builds that include the full stdlib print a size advisory recommending
`--minimal-stdlib`. The default is unchanged so desktop-only imports are not
silently removed from existing apps; test any reduced build against your app.

**Inside the APK:**

```
AndroidManifest.xml          generated from your config
classes.dex                  launcher activity and the view renderer
resources.arsc               compiled resources
lib/arm64-v8a/*.so           CPython, OpenSSL, SQLite, the JNI bridge
assets/app/                  your code and the pymobile package
assets/python/               standard library and CA certificates
res/mipmap-*/icon.png        icons, five densities
META-INF/                    signature (v2+v3)
```

Builds are reproducible: identical inputs produce an identical APK payload.
Every zip entry carries a fixed timestamp, so the archive does not change with
the clock; the signature block itself (`META-INF/*.RSA`) is produced by
`apksigner` and is the one part that may differ between two runs. The structural
package is written to a temporary path and moved into place, so an interrupted
structural build never leaves a corrupt file. A native build signs the APK in place in
`apk/`, so a build killed during signing can leave a truncated APK there. Run the build
again: it replaces the file.

### Running on the emulator (x86_64)

The Android Studio emulator runs x86_64 system images, and an arm64 APK
does not start there. Build an x86_64 one — the prebuilt bridge ships for
both architectures, so still no NDK:

```bash
pymobile build --native --abi x86_64       # → apk/my-app-1.0.0-x86_64.apk by default
pymobile install --abi x86_64              # uses adb; auto-selects the only connected device
```

`--abi` overrides `abis` from `pymobile.toml` for one build. The emulator APK
gets an `-x86_64` suffix so it never overwrites the phone build. `--clean` deletes the APKs of both ABIs from the
output directory. The minimal
SDK install includes `adb` but not a virtual device. To use PyMobile's optional
emulator instead of Android Studio, install its multi-GB image (still no NDK),
then start the default AVD:

```bash
pymobile setup-sdk --with-emulator
# Terminal 1 — leave this running; it creates the default AVD on first start.
pymobile emulator start
# Terminal 2 — after Android finishes booting:
pymobile install --abi x86_64
```

`pymobile emulator create --name NAME` and `pymobile emulator list` manage
additional AVDs; pass `--sdk PATH` to select a non-default SDK (it overrides
`ANDROID_HOME`). A phone with USB debugging enabled works too. Use
`pymobile install --device SERIAL` when multiple devices are connected, and
`adb logcat -s pymobile python` to inspect app output. The emulator requires
hardware virtualization (KVM on Linux); it is optional and can need several
additional GB of storage.

### Signing

Android installs an update only if it is signed with the same key as the
installed app.

**Debug builds** are signed with a per-app key created on the first build in
`~/.pymobile/keystores/<package>-debug.jks` — outside `build/`, so
`pymobile clean` and `build --clean` keep the signature. Set
`PYMOBILE_KEYSTORE_DIR` to share the key between machines or CI runs (store it
as a CI secret). An app built by pymobile ≤ 0.7.3 kept its key in
`build/pymobile-debug.jks`. That key is adopted automatically only when
`output_dir = "build"`. With the default `apk` the old key is ignored, a new key is
created, and the new APK cannot update the installed one. To keep updating such an app,
copy `build/pymobile-debug.jks` to `<keystore folder>/<package>-debug.jks`, where the
keystore folder is `~/.pymobile/keystores` or `PYMOBILE_KEYSTORE_DIR`.

**Release builds** use your own keystore. Pass the passwords through the
environment, not the command line (arguments end up in shell history and
`ps`):

```bash
export PYMOBILE_KS_PASS='…'          # keystore password
export PYMOBILE_KEY_PASS='…'         # key password (defaults to the keystore's)
pymobile build --native --keystore release.jks --key-alias upload
```

`--ks-pass` / `--key-pass` still work but print a warning. Keep the keystore
and its passwords backed up: without them you cannot publish updates.

`apksigner` also writes `<name>.apk.idsig` (the v4 signature) next to each APK. Distribute
only the `.apk`.

### Size

A hello-world APK is **16.4 MB** in 0.15.0, down from 21.6 MB in 0.2.0 and 16.6 MB in 0.3.0. The official
CPython Android runtime ships every support library twice — `libcrypto.so`
and `libcrypto_python.so` are byte-identical, and only the `_python` names are
actually linked — so 5 MB of each APK was the same three libraries repeated.
That is fixed for every build; no flag needed.

Two opt-in flags trim further:

| Flag | Saves | Cost |
| --- | --- | --- |
| `--minimal-stdlib` | ~0.5 MB | no `pydoc`, `unittest`, `venv`, `pdb`, `xmlrpc` on device |
| `--no-ssl` | ~4.4 MB | no HTTPS at all — `HttpClient` over TLS stops working |

With both, the same app is **11.4 MB**. `--no-ssl` only makes sense for an app
that talks to nothing, or over plain HTTP on a local network.

```
21.6 MB   0.2.0
16.6 MB   0.3.0                              duplicate libraries removed
11.7 MB   0.3.0 --minimal-stdlib --no-ssl
```

### Troubleshooting the build

| What you see | Cause | Fix |
| --- | --- | --- |
| `Icon not found: assets/nope.png` | `icon` in `pymobile.toml` points at a missing file. Paths are relative to the project folder | Correct the path. `pymobile check` now reports the same error before you build |
| `main.py:53:29: error: syntax error: expected ':'` | Python syntax error at file, line and column | Fix the line shown. `pymobile check` reports it without building |
| `pymobile.toml:20: unknown configuration key 'min_sdkk'` with a "did you mean" hint | Misspelled key | Use the suggested key. `pymobile check` shows the line and the hint; `build` only names the key |
| `start.py: entry point not found` | The entry point in `pymobile.toml` does not exist in the project | Add the file or correct the entry point |
| `pymobile: command not found` | pip's scripts folder is not on `PATH` | Run `python -m pymobile build --native` |
| The Android SDK or JDK is not found | No SDK or JDK where PyMobile looks | Run `pymobile setup-sdk`, or set `ANDROID_HOME` and `JAVA_HOME` (see [Environment variables](#environment-variables)), then run `pymobile doctor` |
| `No Java Development Kit found` although `PYMOBILE_SDK_HOME` is set and `setup-sdk` reported success | `setup-sdk` installs the JDK into `PYMOBILE_SDK_HOME`, but the build looks for a JDK only in `JAVA_HOME`, `~/.andro`, `<sdk>/../jbr` and on `PATH` | Point `JAVA_HOME` at the installed JDK, for example `JAVA_HOME=$PYMOBILE_SDK_HOME/jdk-17.0.13+11`, then run the build again |
| An installed app refuses the new APK because the signatures differ | The new build uses a different key than the installed app | Use the same keystore, or uninstall the old app first, which deletes its data. See [Signing](#signing) |

---

## Application icon

```toml
icon = "assets/icon.png"
```

Provide a square PNG, JPG or WebP — 512×512 works best. It is resized into all
five densities (48, 72, 96, 144 and 192 px), which needs Pillow. Install the `icons`
extra:

```bash
pip install "pymobile-framework[icons]"
```

Without Pillow a PNG icon is copied unscaled and the build still succeeds, but a JPG
or WebP icon fails the build with `aapt2 compile failed … file does not start with PNG
signature`. With no icon configured, a bundled default is used, so a build never fails
over a missing asset:

<p align="center">
  <img src="docs/assets/icon.png" alt="The bundled PyMobile launcher icon" width="128">
</p>

(The PyMobile mark is also the icon of anything built with
`pymobile init` before you replace it — `icon = "assets/icon.png"` is all it
takes.)

---

## Installing on a phone

Work from your PyMobile project directory. A real phone needs a **native** APK;
`pymobile build` without `--native` produces a structural package that cannot
be installed. Install the Android toolchain first if needed, then build:

```bash
pymobile doctor --strict
pymobile build --native
pymobile info                   # shows the resolved output directory
```

If the toolchain is missing, `pymobile setup-sdk` downloads it. The default
output directory is `apk/`; `output_dir` in `pymobile.toml` can change it.
The build output prints the APK path. Builds execute trusted app startup code;
the startup check is not a security sandbox or a device test.

### Connect over USB

1. On the Android device, enable Developer options and USB debugging. The
   settings path varies by manufacturer; consult the device's instructions.
2. Connect a data-capable USB cable. Unlock the device and accept the debugging
   authorization prompt after checking that the computer is trusted.
3. Run `pymobile install`. It finds `adb` in the configured SDK or on PATH and
   selects the device automatically when exactly one authorized device is
   connected. The tool installs the configured APK, not a structural package.
4. If several devices are connected, use `pymobile install --device SERIAL`.
   Obtain the serial from the tool's message or from `adb devices` when `adb`
   is on PATH. Keep device identifiers out of public reports if they are private.
5. Open the app on the phone and exercise its important screens. A successful
   install alone does not prove that the app works correctly on the device.

Alternatively, copy the native APK to a device and open it there. Android may
ask you to allow installation from that source; do this only for an APK you
trust and review your device's security settings afterwards.

### Common installation problems

| Problem | What to try |
| --- | --- |
| No device detected | Unlock the phone, check the data cable and USB debugging, accept the authorization prompt, and reconnect. Some Windows devices need the manufacturer's USB driver. |
| Device is `unauthorized` | Unlock it and accept the USB debugging prompt; reconnect if the prompt does not appear. `adb devices` shows authorization status when `adb` is on PATH. |
| More than one device | Use `pymobile install --device SERIAL` to select the intended authorized device. |
| APK not found | Run `pymobile build --native`, check `pymobile info` for the output directory, or pass the APK path to `pymobile install`. |
| Wrong CPU architecture | Choose the ABI matching the target. For an x86_64 emulator, use `pymobile build --native --abi x86_64` followed by `pymobile install --abi x86_64`. |
| Signatures do not match | An update must use the installed app's signing key. Use the matching keystore; uninstalling the existing app removes its local data. See [Signing](#signing). |
| App opens and immediately closes | Run `pymobile logs` for the configured app, review its sanitized traceback and test startup again. |

---

## Debugging

Read the installed framework version with `pymobile.__version__`; include it in
bug reports and compatibility diagnostics:

```python
import pymobile

print(pymobile.__version__)
```

For a connected phone or emulator, PyMobile can show logs scoped to the
configured app. Use a device serial when more than one device is connected:

```bash
pymobile logs                   # recent app logs, including tracebacks
pymobile logs --follow          # stream while the app is running
pymobile logs --device SERIAL   # choose a device
```

If the app cannot be found or there are no matching logs, the command reports
that rather than showing unrelated apps' output. You can also inspect logcat
directly when `adb` is on PATH:

```bash
adb logcat -s pymobile pymobile.stdout pymobile.stderr
```

Logs may contain paths, account information or tokens. Remove sensitive data
before attaching them to an issue; never share signing keys or credentials.

| Tag | Contents |
| --- | --- |
| `pymobile` | framework and renderer messages |
| `pymobile.stdout` | your `print()` output |
| `pymobile.stderr` | exceptions and tracebacks |

If a single widget fails to render, it is replaced by red text naming the
error while the rest of the screen keeps working — on the device and in every
desktop preview alike. The same applies to a callback that raises: the failure
is logged with its traceback and the app stays alive, so one bad handler cannot
close the window.

### Diagnostics

```python
from pymobile import get_diagnostics

info = get_diagnostics()
# {"framework_version": "0.17.1", "platform": "android",
#  "python": "3.14.0", "log_level": "debug", "handlers": [...]}
```

### File logging

```python
App("My App", log_level="debug", log_file="app.log")
```

---

## Testing your app

`pip install pymobile-framework` ships a pytest plugin, so a test of your app
needs no scaffolding: an app on a recording stub bridge, storage in a temporary
folder, a driver that walks the screens like a user, and screenshot-style
snapshots of a screen's text picture. The fixtures are there as soon as
pymobile is installed (with pytest 7 or newer) — no `conftest.py`, nothing to
import:

| Fixture | What you get |
| --- | --- |
| `pymobile_session` | app + stub bridge + driver, set up and torn down for you: `.start(screen)`, `.app`, `.bridge`, `.driver`, `.screen` |
| `pymobile_app` | the `App` (created, not running — `app.run(FirstScreen())`) |
| `pymobile_bridge` | the recording `StubBridge`: `calls_named(...)`, `notifications`, `last_tree` |
| `pymobile_driver` | a `Driver`: `open`, `press`, `change`, `back`, `navigate`, `find` |
| `pymobile_snapshot` | compares the current screen's text picture with a golden file |
| `pymobile_png` | compares the current screen's mockup **picture** with a golden PNG — catches colour changes the text picture cannot |

```python
def test_the_quiz_flow(pymobile_session):
    session = pymobile_session
    session.start(Menu())
    session.driver.navigate("Menu.start, Quiz.answer=42, Quiz.next")   # press, type, press
    assert session.driver.find("score").text == "42/10"


def test_the_menu_looks_right(pymobile_session, pymobile_snapshot):
    pymobile_session.start(Menu())
    pymobile_snapshot()            # snapshots/test_menu__test_the_menu_looks_right.txt


def test_the_menu_keeps_its_colours(pymobile_session, pymobile_png):
    pymobile_session.start(Menu())
    pymobile_png()                 # snapshots/test_menu__test_the_menu_keeps_its_colours.png


def test_open_a_screen_directly(pymobile_session):
    pymobile_session.start(Menu())
    pymobile_session.driver.open("ResultScreen", score=7)     # by name, with arguments
    assert pymobile_session.screen.score == 7
```

**Navigation in tests.** `driver.press(id)`, `driver.change(id, value)` (types
into a `TextInput`, picks a `Dropdown` option, sets a `Slider`, flips a `Switch`
with `True`/`False`), `driver.back()` and `driver.navigate("Menu.start, Quiz.next")`
all go through the same path as a real tap, so callbacks, navigation and
redraws run exactly as on the phone. A step is `[Screen.]widget[=value]`; the
`Screen.` prefix asserts where the step is taken, so a route that drifted fails
at the step that matters. A wrong widget id names the closest ones
(`Did you mean 'start'?`), and pressing a disabled widget or a `Label` is an
error, as it would be for a finger. If your code builds its own `App` (a
`main()`), call it and then `Driver.attach()`.

**Renderer IDs.** `driver.tree()` and `pymobile preview --ids` expose qualified
IDs such as `1:save`. `driver.find("1:save")` and `driver.press("1:save")`
accept the current generation's ID; raw IDs such as `"save"` remain supported.
Use the prefix actually returned by the tree/preview rather than hard-coding
`1`. After navigation, re-read the tree: an ID from a retired screen generation
raises `WidgetNotFoundError`, even when the new screen also has a widget named
`save`.

**Snapshots.** `pymobile_snapshot()` renders the screen with `render_ascii` and
compares it with `snapshots/<test module>__<test name>.txt` next to the test
(`pymobile_snapshot(widget, "name")` picks the file; a second unnamed check in
one test gets `_2`). A missing file is written and the test passes with a
warning — unless the `CI` environment variable is set, where a snapshot nobody
committed is a failure. A changed screen fails with a diff; accept it with
`pytest --pymobile-update-snapshots` (or `PYMOBILE_UPDATE_SNAPSHOTS=1`) and
commit the file.

`pymobile_png(...)` is the same workflow for the *picture*: the screen is drawn
with the mockup renderer and compared byte-for-byte with a golden PNG, so a
button that quietly turned grey or a chip that lost its background fails —
changes the text picture cannot see. It takes the same name, the same
`--pymobile-update-snapshots` flag and the same CI rule, plus two escape hatches
for a font that renders one pixel differently elsewhere: `tolerance=8` (per
channel) and `max_diff_ratio=0.001`. A difference writes `<name>.diff.png` and
`<name>.new.png` next to the golden file. It needs Pillow
(`pip install 'pymobile-framework[icons]'`), and lives in `pymobile.testing`
(`assert_png_snapshot`) for use without pytest.

**Isolation.** After every test the app is stopped, the process-wide bridge is
reset and the language the test switched to is undone; the store lives in
`tmp_path`. The plugin is active automatically; turn it off with
`pytest -p no:pymobile.testing.plugin`. Everything behind the fixtures is
importable without pytest (`from pymobile.testing import app_session, Driver`)
for other runners.

### Without the fixtures

`StubBridge` records every platform call, so no emulator is needed and tests
run in milliseconds.

```python
from pymobile import App, Button, Column, Label, Screen, Widget
from pymobile.core.bridge import StubBridge


class ProfileScreen(Screen):
    def build(self) -> Widget:
        # Save explicit references to widgets for direct test access
        self.status_label = Label("Offline")
        self.login_btn = Button("Log In", on_press=self.on_login)
        return Column(self.status_label, self.login_btn)

    def on_login(self) -> None:
        self.status_label.text = "Online"
        self.app.notify("Welcome", "You have logged in successfully")


def test_login_updates_ui_and_notifies():
    bridge = StubBridge(verbose=False)
    app = App("Test", bridge=bridge)
    screen = ProfileScreen()
    app.run(screen)

    # Trigger action directly on the widget reference
    screen.login_btn.press()

    # Verify UI state change
    assert screen.status_label.text == "Online"

    # Verify platform notification was sent via StubBridge
    assert bridge.calls_named("notify")
    spec = list(bridge.notifications.values())[0]
    assert spec.title == "Welcome"


def test_permission_denial_is_handled():
    denying = StubBridge(grant_permissions=False, verbose=False)
    app = App("Test", bridge=denying)
    assert app.permissions.request("CAMERA") == {"android.permission.CAMERA": False}
```

Useful members: `calls`, `calls_named(name)`, `notifications`, `granted`,
`reset()`, and the `grant_permissions=False` constructor flag.

Every platform call is recorded in `bridge.calls` under one of these names,
so assertions never guess:

| Recorded name | Written by |
| --- | --- |
| `notify` | `app.notify(...)` |
| `cancel_notification` | `app.notifications.cancel(...)` |
| `vibrate` | `app.vibrate(...)` |
| `vibrate_pattern` | `app.vibration.pattern(...)` — and every `preset(...)`, presets being patterns |
| `cancel_vibration` | `app.vibration.cancel()` |
| `toast` | `bridge.toast(...)` |
| `request_permissions` | `app.permissions.request(...)` |
| `render` | every frame pushed to the platform |

Note the fourth row: a haptic assertion is
`bridge.calls_named("vibrate_pattern")`, **not** `"vibrate"` — `preset("success")`
plays a pattern.

---

## Error handling

Every exception derives from `PyMobileError` and carries a `message` and an
actionable `hint`.

```python
from pymobile.errors import PyMobileError, NetworkError, ConfigError

try:
    response = client.get("/items")
except NetworkError as error:
    print(error.message)   # what happened
    print(error.hint)      # how to fix it
except PyMobileError:
    ...                    # catch anything from the framework
```

| Exception | Raised when |
| --- | --- |
| `ConfigError` | configuration missing or invalid |
| `NetworkError` | request failed, host unreachable, invalid JSON |
| `PermissionDeniedError` | the user declined a permission (`PermissionError_` remains a compatible alias) |
| `ResourceError` | an icon or template could not be read |
| `BridgeError` | a call into Android failed |
| `PlatformError` | feature unavailable on this platform |

The CLI prints only the message and hint. Add `-v` for a full traceback.

---

## Desktop preview

For interactive, device-free testing use `pymobile run --gui` (Tk window) or
`pymobile run --web` (local browser). `pymobile preview` renders a screen into
a picture right on your laptop — no emulator, no phone. It runs your entry point
with the stub bridge and draws the resulting widget tree:

```bash
pymobile preview            # text picture in the terminal
pymobile preview --ids      # annotate each widget with its id
pymobile preview --png ui.png   # a mockup of the screen as the phone draws it (needs Pillow)
pymobile preview --png ui.png --size 360x640 --theme dark
pymobile preview --png ui.png --text    # the text picture as an image (the pre-0.8 output)
```

`--theme dark` switches the application itself (`App.set_theme("dark")`) before
the tree is built, so a `build()` that reads `self.app.theme["SURFACE"]` lays
out and paints in that palette — the mockup is never asked to draw a light tree
with dark colours. Desktop previews show the final state; screen and visibility
motion runs in the Android renderer, not in the ASCII/PNG mockup.

### A screen other than the first

By default the picture is the screen `App.run()` starts with. To see a screen
deeper in the app without editing `main.py`:

```bash
pymobile preview --screen ResultScreen                          # a Screen subclass of the project
pymobile preview --screen ResultScreen --set score=7 --set total=10   # constructor arguments
pymobile preview --screen ResultScreen --args '{"score": 7}'    # the same, as JSON (bash, zsh)
pymobile preview --navigate "Menu.start"                        # press the way there
pymobile preview --navigate "Menu.start, Quiz.answer=42, Quiz.next" --png result.png
pymobile preview --tab Stats                                    # pick a bottom-navigation tab
pymobile preview --navigate "@Stats"                            # the same, as a route step
```

`--screen NAME` pushes that screen on top of the first one (the class name, or
`module.Class` when two screens share a name). The name is looked up among the
classes the entry point imported; when it is missing, every project module that
defines a `…Screen` class is imported and the lookup is retried, so a screen in
a lazily imported module is found too. `--set NAME=VALUE`, repeatable,
passes one constructor argument: the value is read as JSON when it parses (`7`,
`true`, `[1, 2]`) and is plain text otherwise (`--set player=Anna`). It needs no
quoting, so it works in every shell — unlike `--args`, whose JSON needs its
double quotes to arrive intact: fine in bash and zsh, but `cmd.exe` and Windows
PowerShell 5.1 strip them. `--args` takes a JSON object for keyword arguments or
a list for positional ones, and a `--set` overrides the same name.

`--navigate` walks a route like a user: each step is `[Screen.]widget` (press it),
`[Screen.]widget=value` (type into a `TextInput`, pick a `Dropdown` option, set a
`Slider`, flip a `Switch` with `true`/`false`) or `<back>`. The optional
`Screen.` prefix asserts where the step is taken. `@Stats` selects a tab in
the screen's bottom navigation by its label or value — tabs are built inline and
have no id a route could name, so `--tab Stats` exists as the short spelling.
The steps are echoed (`Menu.start → Quiz`), and a mistake names what is
available —
`no screen called 'Resulz'. Did you mean 'Result'?`,
`no widget with id 'strt'. Did you mean 'start'?`. Both flags work with `--png`,
`--ids`, `--text`, and on `pymobile run` (including `--gui` and `--web`, which
then open on that screen) and `pymobile watch`, where every reload lands on the
screen you are working on. The same engine backs the test fixtures — see
[Testing your app](#testing-your-app).

`--png` draws a **mockup**: the tree is laid out with the rules of the
Android renderer (columns stretch their children, rows wrap them,
`Expanded` shares the free space, `Stack` overlays, `Grid` has equal columns,
`Wrap` starts a new line when the row is full, a `SegmentedButtons` bar that
does not fit is cut at the edge because it scrolls)
and painted with Material-style widgets in your theme's colours — raised grey
buttons, underlined text fields, switches, list rows, dialogs over a dimmed
screen and the snackbar — under a status bar and an action bar with the app
name. Sizes are in dp, so spacing and proportions match the device.

It is an approximation, not a screenshot: the phone uses Roboto while the
mockup uses the sans-serif face your machine has, and system colours (the
action bar, the tint of switches) vary between Android versions and vendors —
the mockup uses your `PRIMARY` colour for them. By default the picture is 360
dp wide and as tall as the content, so a long scrolling screen is shown whole;
`--size 360x640` shows exactly the first screenful. From Python:

```python
from pymobile.core.ui.preview import render_mockup
render_mockup(bridge.last_tree, "home.png", theme="dark", height=640)
image = render_mockup(screen.root)       # without a path: a PIL.Image
```

The text PNG (`--text`) uses the first Unicode TrueType face it finds on the system, so
Cyrillic, Greek and accented text render as text rather than boxes. Point
`PYMOBILE_PREVIEW_FONT` at a `.ttf` to choose your own (and `PYMOBILE_PREVIEW_FONT_BOLD` at its bold variant). The canvas is measured
with the real glyph advances of that face, so long lines are never clipped.
Glyphs the chosen face lacks (emoji on a bare Linux container, for instance)
are patched in from a symbol face such as Symbola or Segoe UI Symbol when one
is installed; anything still uncovered is logged once with a hint instead of
failing silently.

The text picture shows the real layout — `Row` children sit side by side,
`ProgressBar` is drawn as a filled bar, `Switch` shows its state:

```text
┌──────────────────────────────┐
│ Pomodoro Focus               │
├──────────────────────────────┤
🎯 Focus
25:00
[░░░░░░░░░░░░░░░░] 0%
(Start)  (Reset)
Vibrate when done  [●] on
└──────────────────────────────┘
```

The same renderer is importable, so tests and notebooks can snapshot a
screen too:

```python
from pymobile.core.ui.preview import render_ascii
print(render_ascii(app.screen.build(), title="Home"))
```

### An interactive window

`pymobile run --gui` opens a real window instead of printing once. Buttons run
their callbacks, switches and text fields feed events back through the same
path the phone uses, and navigation works — a back button appears as soon as
the stack is deeper than one screen. Toasts and vibration show up in the
status strip.

```bash
pymobile run --gui
```

It uses the standard-library Tkinter interface; some Linux distributions need
the optional `python3-tk` OS package. An available Tk import does not imply an
available display. If `run --gui` cannot open a window it reports an actionable
error; use `preview`, `watch` or `run --web` on a headless machine.
Trees are patched into the existing widgets when the structure has not
changed, so typing in a field does not lose focus.

### In a browser

`pymobile run --web` serves the same interactive preview over HTTP, which is
what you want on a remote machine, in a container, or when Tk is unavailable:

```bash
pymobile run --web                 # banner prints http://127.0.0.1:8765;
                                   # default --host 127.0.0.1 is loopback only
pymobile run --web --port 9000
pymobile run --web --host 0.0.0.0  # listen on all interfaces (containers, SSH)
```

An exposed preview requires the session token printed in the URL, and a request
that states a foreign `Origin` is refused — a page on another site must not
drive the app. Behind a proxy, a tunnel or a portal that embeds the preview in
an iframe, opt out explicitly:

```bash
pymobile run --web --host 0.0.0.0 --allow-origin "https://portal.example" --embed
pymobile run --web --host 0.0.0.0 --no-token        # the gateway authenticates
pymobile run --web --host 0.0.0.0 --token "$SECRET" # a token the proxy knows
```

`--allow-origin` is repeatable (`'*'` trusts every origin), `--embed` drops
`X-Frame-Options`, and `--no-token` serves without a session. Each one weakens
a protection, so none is enabled by default; use them only behind something that
authenticates callers.

The page is plain HTML built from the same serialised tree the phone receives,
so it cannot drift from the real renderer. Buttons, switches and text fields
post back to the app, and the page polls for updates, so a timer tick appears
on its own. Widget ids are carried into `data-wid` attributes, so the browser
inspector tells you exactly which widget a node is.

### Hot reload

`pymobile dev` is the loop most people want: it opens a real window with the
running app and reloads it whenever a source file changes, so you edit in your
editor and look at the result — no `Ctrl+C`, no re-run.

```bash
pymobile dev                    # GUI window + reload on save
pymobile dev --screen Settings  # start on another screen
pymobile dev --screen Result --set score=7  # constructor arguments, like `preview`
```

It needs Tk and a usable display. If Tk is missing **or Tk imports but opening
the window fails**, `dev` explains the problem and falls back to text `watch`.
The fallback keeps the selected screen/constructor arguments and valid watch
defaults; Ctrl+C stops it normally over SSH. This automatic fallback belongs
to `dev`, not `run --gui`.

`pymobile watch` re-renders every time you save:

```bash
pymobile watch                  # text picture on every save
pymobile watch --png ui.png     # write a mockup instead (--text for the text picture)
pymobile watch --interval 0.1   # poll faster
```

Editing an imported helper module counts too, not just `main.py`. A syntax
error prints the exception and keeps watching, so a half-typed line does not
end the session.

```text
• watching /home/me/pomodoro — press Ctrl+C to stop
✓ rendered in 12 ms

• changed: main.py
✓ rendered in 11 ms
```

---

## CLI reference

| Command | Description |
| --- | --- |
| `pymobile init [dir]` | create a project (`-n` name, `-p` package, `-t basic\|list\|form\|crud-auth-sync\|offline-first\|data-app`, `-f` force, `--list-templates`) |
| `pymobile check` | check `main.py` and `pymobile.toml` before a build; prints `file:line` for each problem |
| `pymobile schema` | print the JSON Schema for `pymobile.toml` (`-o PATH` writes it to a file) |
| `pymobile completion bash\|powershell` | print a tab-completion script for your shell |
| `pymobile setup-sdk` | install the Android toolchain (`--with-ndk`, `--with-emulator`, `--path`) |
| `pymobile emulator start` | launch/create the optional local x86_64 AVD (`create`, `list`, `--sdk`) |
| `pymobile build --native` | run `check`, validate startup and build a signed APK (`--minimal-stdlib`, `--no-ssl`, `--abi x86_64`, `--no-check`; explicit `--skip-startup-check` bypass) |
| `pymobile build --check-startup` | also validate startup when producing a structural, non-installable package |
| `pymobile install [APK]` | install an APK using `adb` (`--abi`, `--device`, `--sdk`) |
| `pymobile run` | run the app on your machine (`--gui` window, `--web` browser) |
| `pymobile dev` | GUI with live reload; text-watch fallback when Tk/display is unavailable (`--screen`, `--args`, `--set`, `--ids`, `--interval`) |
| `pymobile watch` | re-render on every save (`--png`, `--text`, `--ids`, `--interval`) |
| `pymobile preview` | draw a screen as a picture (`--png`, `--size`, `--theme`, `--text`, `--ids`) |
| `pymobile check-ui` | static accessibility/layout/contrast audit (`--width`, `--min-touch-target`, `--theme`, `--strict`, `--json`) |
| `pymobile widget add TYPE` | scaffold a project-local Python widget and auto-compiled Java renderer (`-p title -p value:int`); `--python` writes a Python-only widget that draws with `Canvas` |
| `pymobile widget-java TYPE` | print the shared `ViewBuilder.java` branch guide (`-p title -p value:int`, `--out FILE`; framework contributors) |
| `pymobile wheels` | inspect, validate, and bundle native Android wheels with 16 KB ELF alignment checks |
| `pymobile plugin` | scaffold, list, and validate native Android plugins (`add`, `list`, `check`) |
| `pymobile registry` | inspect and smoke-test the verified package registry (`list`, `check`, `smoke`) |
| `pymobile hot-reload` | stream live Python edits to a running app on device |
| `pymobile inspect` | inspect the live widget tree of a running app |
| `pymobile info` | show the resolved configuration (`--json`) |
| `pymobile doctor` | check environment and project health |
| `pymobile clean` | remove build artifacts |

`run`, `dev`, `watch`, `preview` and `check-ui` also take `--screen NAME`
(with `--set NAME=VALUE` or `--args JSON`) and `--navigate "Menu.start, Quiz.next"` to open on a screen other
than the first —
see [Desktop preview](#desktop-preview).

Global flags `-v` (verbose) and `-c PATH` (project directory) work both before
and after the sub-command.

### Starter templates

`pymobile init` offers six starter apps. Pick one with `-t`, or choose
interactively when you run `init` in a terminal:

```bash
pymobile init myapp -t list          # add and delete rows
pymobile init myapp --list-templates # print the choices and exit
```

| Template | What it shows |
| --- | --- |
| `basic` (default) | a counter with a button, and a button that shows a notification |
| `list` | a `List` you add rows to and delete them from |
| `form` | a `TextInput` and a save button |
| `crud-auth-sync` | authenticated CRUD flow with background sync |
| `offline-first` | local-first persistence with connectivity-aware sync |
| `data-app` | tabular/analytics views backed by typed `ModelStore` queries |

Without a terminal (CI, scripts) `init` never prompts; it uses `basic` unless
you pass `-t`.

### Check before you build

```bash
pymobile check
```

`check` validates `main.py` and `pymobile.toml` in one command and exits with
1 when it finds a problem. Each problem is printed with its file and line:

```
pymobile.toml:52: error: unknown configuration key 'bogus'
  hint: valid keys: abis, allow_backup, ...
```

`pymobile build --native` runs the same check first and stops before the slow
Android steps. Pass `--no-check` to skip it.

### Editor support: schema and tab completion

`init` writes `pymobile.schema.json` and adds a `#:schema` line to the top of
`pymobile.toml`. Editors that understand that comment (VS Code with the Even Better TOML
extension) then check keys and values as you type. Regenerate the file
after an upgrade with `pymobile schema -o pymobile.schema.json`. The schema covers
the whole `pymobile.toml`; `main.py` is checked by the Python type hints of the
`pymobile` package and `py.typed` instead.

Tab completion covers commands, options and their choices:

```bash
# bash: add to ~/.bashrc
eval "$(pymobile completion bash)"
```

```powershell
# PowerShell: add to $PROFILE
pymobile completion powershell | Out-String | Invoke-Expression
```

The completion script calls the installed `pymobile`, so it stays correct after
an upgrade.

---

## Extending the framework

The quickest route for a project-local widget is the scaffold command:

```bash
pymobile widget add BarChart -p title -p value:int -p values:list
```

It creates `widgets/bar_chart.py` (a ready-to-import, registered Python widget)
and `java/org/pymobile/app/widgets/BarChartRenderer.java` (a starter Android
renderer). Use it from Python with `from widgets.bar_chart import BarChart`.
The Java starter displays its props in a labelled `TextView`; replace its TODO
with the actual Android view and implement its `update()` method if needed.

### Python-only widgets

If the widget only draws shapes or text, you do not need Java. Add `--python`:

```bash
pymobile widget add Gauge --python -p title -p value:int
```

This creates `widgets/gauge.py` only. The class is a `Canvas` subclass, so every
renderer (phone, browser, desktop window, snapshots) already draws it, and the
build compiles no extra Java. Edit `_shapes()` to change the drawing; the
constructor arguments are its props:

```python
from widgets.gauge import Gauge

Gauge("Steps", 7)   # use it in build() like any other widget
```

A Python-only widget is fixed when it is built: create a new one in `build()` to
show new data. It cannot receive taps (`on_press`); use a `Button` next to it for
that. Prop names `width`, `height`, `kwargs`, `style` and `self` are refused
because they are the `Canvas` arguments. Use the Java renderer only for a native
Android view such as a map or a camera preview.

Project Java files are compiled automatically into the APK as a local `java/`
overlay. A normal `pymobile build --native` compiles the framework and overlay
Java sources, fingerprints project Java for caching, and verifies the renderer
class made it into `classes.dex` — without editing the installed PyMobile
package or setting a Java-build environment switch. A broken overlay is a
build error, never a silent fallback to an older dex. The renderer implements
`WidgetRenderer` and is loaded by its class name convention
(`org.pymobile.app.widgets.<Type>Renderer`).

For full control, implement `Widget` yourself and register the type; or use
`pymobile widget-java TYPE` to print the older in-framework `ViewBuilder.java`
branch guide. Building a widget *into* the framework touches five places (the
widget, the capability table, the web and Tk previews, the ASCII/PNG previews
and the Java renderer); [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md#adding-a-widget-the-whole-list)
lists them one by one, and
`pymobile/tests/test_renderer_parity_between_python_and_java.py` fails, naming
the missing piece, when one is skipped. `pymobile widget add` is the recommended project-local path; the
branch guide is for framework contributors who intentionally change the shared
renderer.

Native builds check the dex for the custom widget renderer before signing, so a
stale prebuilt dex or a typo cannot silently leave a blank Android widget.
`unknown_types(screen.to_dict())` can assert that a screen contains no unknown
types in a device-free test. If the widget needs no new native behavior, compose
it from existing widgets (for example, `Row`, `ProgressBar` and `Expanded`) and
skip the Java renderer entirely. For a preview-only type, declare
`register_widget_type("BarChart", android=False, web=True)`; the desktop/browser
can draw it, but it is not rendered on Android.

A declared type still shows up as `<BarChart>` in the ASCII, browser and Tk
previews until you register a drawer for it — no more `if app.platform ==
"android"` branches in application code:

```python
from pymobile import register_preview_renderer

register_preview_renderer("BarChart", "ascii", lambda node: ["[bar chart]"])
register_preview_renderer("BarChart", "web", lambda node: '<div class="chart"></div>')

def draw_tk(preview, parent, node, background):     # preview.tk is tkinter
    preview.tk.Label(parent, text="bar chart").pack()

register_preview_renderer("BarChart", "gui", draw_tk)
```

The function receives the serialised node (`type`, `id`, `props`, `style`,
`children`) and returns lines of text, HTML markup or nothing (for Tk).

`Wrap` is an example of a framework-level widget: `class Wrap(Container)` in
`layout.py`, a `WidgetCapability` row in `registry.py`, support in the four
renderers (the Android `ViewBuilder` facade and its collaborators, `web.py`,
`gui.py`, `preview.py`/`mockup.py`), and tests for all of them.

**A new Android API** — add a method to `Bridge`, implement it in
`AndroidBridge` and `StubBridge`, wrap it in a small class under `core/api/`.

**A new build stage** — write a method and add one line to
`BuildPipeline.run()`; timing and logging come for free.

**A new platform** — implement `Bridge` once; nothing else changes.

---

## iOS (experimental)

`pymobile build --platform ios` generates a SwiftPM project that runs the same
Python app on iOS: CPython on a background thread, a SwiftUI renderer drawing
the widget tree Python sends. It is **experimental** — for verification on a
simulator or a registered device, not for the App Store — but it is no longer a
scaffold: every widget type the framework serialises has a SwiftUI branch.

```bash
pymobile build --platform ios                    # generate the project
pymobile build --platform ios --ios-check-swift  # … and type-check it (needs `swift`, no Xcode)
pymobile build --platform ios --xcode-build      # … and compile it (macOS + Xcode)
pymobile build --platform ios --ios-python /path/to/Python.xcframework
```

The generated project has two targets:

| Target | What it is |
|---|---|
| `Sources/PyMobilePython` | `pymobile_ios.c`, the C shim: starts CPython, runs the entry point, carries events |
| `Sources` | the SwiftUI host, the renderer, the style/theme/drawing modules |

### What works

- **Every widget type the tree carries** — layout (`Column`, `Row`, `Grid`,
  `Wrap`, `ScrollView`, `Stack`, `List`, `Dialog`), text and buttons, inputs
  (`TextInput`, `SearchBar`, `Switch`, `Checkbox`, `Slider`, `RangeSlider`,
  `Stepper`, `Dropdown`, `RatingBar`, `DatePicker`, `TimePicker`), indicators
  (`ProgressBar`, `ProgressText`, `Badge`, `Skeleton`), media (`Image`, `Avatar`),
  navigation (`SegmentedButtons`, `BottomNavigation`, `RadioGroup`, `PageView`,
  `Link`) and data (`DataTable`, `ListTile`, `Chip`).
- **Icons, charts and `Canvas`** — the Python side resolves them into drawing
  primitives and one SwiftUI `Canvas` draws `line`, `path`, `rect`, `circle`,
  `polygon`, `sector` and `text`. A new chart kind needs no Swift change.
- **Styles** — padding, margin, fixed and weighted sizes, background, gradient,
  border, corner radius, elevation, opacity, font size/family/weight/italic,
  line height, letter spacing, max lines, underline, strikethrough, alignment.
- **The event loop** — a control reports `press`, `toggle`, `change`, `select`,
  `submit` or `swipe`, and `App` handles it exactly as on Android.
- **Platform services** through `IosBridge`: clipboard (read and write), share,
  URL opening, file picking with real metadata, haptics, notifications,
  permissions, Keychain secrets, device/battery/network info, biometrics.

`pymobile/tests/test_ios_renderer_contracts.py` holds the renderer to Python's
own widget registry, so a widget added to the framework fails a test instead of
silently disappearing on the phone.

### What does not work yet

- **App Store packaging** — no icons, launch screen, signing assets or archive
  step; an `.ipa` is not produced.
- **Native plugins, hot reload, crash reporting/ANR, the wheel registry** — all
  Android-only. `IosBridge.native_widgets` stays `false` so the framework does
  not promise them.
- **A live compile in CI** — the Swift sources are checked by parsing contracts,
  not by compiling: GitHub Actions has no macOS runner for this project. On a Mac
  run `--ios-check-swift` (a `swift build`, no simulator needed) before trusting
  a renderer change.
- **Lifecycle completeness** — `background`/`inactive` and `active` are mapped
  onto `App`'s `save_state`/`stop`/`resume` events, so `Screen.on_stop()` and the
  tracked widget values behave as on Android. iOS memory warnings and
  `applicationWillTerminate` are not forwarded yet.
- **App Store build numbers** — `CFBundleVersion` is the project's
  `version_code`, which Apple requires to grow with every upload; the build
  warns while it is still the scaffold default of `1`.

### Linking CPython

The C shim compiles in two modes. Without `PYMOBILE_HAVE_CPYTHON` it is a stub:
the project builds, launches on a simulator and shows what is missing. To get a
working interpreter, give the backend Apple's CPython build (PEP 730):

```toml
# pymobile.toml
[app]
ios_python_framework = "/path/to/Python.xcframework"
```

or `PYMOBILE_IOS_PYTHON_XCFRAMEWORK=/path/to/Python.xcframework`, or
`--ios-python` for one run. The framework is copied into the project and linked
by `Package.swift`.

## Limitations

- **Two Android ABIs: arm64-v8a (phones) and x86_64 (the emulator)**, one per APK —
  `pymobile build --native --abi x86_64`. 32-bit Android devices are not supported.
  There is an **experimental iOS backend** (`pymobile build --platform ios`) that
  renders every widget type Python sends, but it is not App Store ready and the
  Android-only features (native plugins, hot reload, crash reporting, the wheel
  registry) are absent there. See [iOS (experimental)](#ios-experimental).
- **APK size is about 16 MB** (11.4 MB with `--minimal-stdlib --no-ssl`),
  dominated by the interpreter and standard library.
- **Android 7.0 (API 24) minimum.** The python.org build of CPython 3.14
  requires it (earlier pymobile releases declared API 21, but the app could
  not start there). A `min_sdk = 21` left in an older `pymobile.toml` still
  builds: the APK declares 24 and the build prints a warning.
- A new custom `type_name` needs an Android renderer. Prefer `pymobile widget
  add TYPE` for a project-local renderer compiled with your app, or `widget add
  TYPE --python` when the widget only draws with `Canvas`. A built-in
  framework widget needs dispatch/capability support and a rebuilt bundled dex.
  Without renderer support a widget is a placeholder on the phone; native build
  checks fail rather than silently accepting missing support. See
  [Extending the framework](#extending-the-framework).
- Desktop startup validation is not Android execution. Android-only startup can
  need a guard or an explicit, warned bypass; successful validation and APK
  signing do not replace installing and exercising the app on Android.
- **Bluetooth:** `BleManager` (`pymobile.core.api.ble`) implements Android BLE
  scanning (`BluetoothLeScanner`) and GATT client operations (`connect`,
  `disconnect`, `read_characteristic`, `write_characteristic` across API 24–36)
  in `BleService.java`. Device-specific GATT profiles and characteristic
  notification subscriptions (`setCharacteristicNotification`) are not built in
  yet, and real-device validation of the updated Java services is still pending.
- Translation catalogues are flat: `"stats.balance"` is one key. Nested JSON sections
  are expanded into such keys automatically; `flatten=False` turns that off (see
  [Languages](#languages)).

---

## Known issues

Current known limitations are tracked in
[CHANGELOG.md](https://github.com/Maksum867/PyMobile/blob/main/CHANGELOG.md)
and on [GitHub Issues](https://github.com/Maksum867/PyMobile/issues). If you
hit something new, report it there with a reproducer (`main.py` +
`pymobile.toml`) and the device or platform. Bug reports with a regression
test land faster.

---

## Versioning and deprecation policy

PyMobile follows [Semantic Versioning 2.0.0](https://semver.org/):
`MAJOR.MINOR.PATCH`. This page is the promise; the
[changelog](https://github.com/Maksum867/PyMobile/blob/main/CHANGELOG.md) is
where each release keeps it.

### What the public API is

Everything this policy protects:

- every name importable from `pymobile` (`pymobile.__all__`) and from `pymobile.testing`;
- the modules and functions this README documents by path
  (`pymobile.core.ui.preview.render_ascii`, `pymobile.core.bridge.StubBridge`,
  `pymobile.core.validation` …);
- the `pymobile` command — sub-commands, flags and exit codes;
- the keys of `pymobile.toml`;
- the serialised widget tree a renderer receives: `type`, `id`, `props`, `style`,
  `children`, and the type names and props of the built-in widgets;
- the Python versions in the package classifiers (dropping one is a minor-release
  change, announced in the changelog).

Not covered: names that start with an underscore; anything the README does not
document; how a preview *looks* (pixels, fonts, the text picture's exact layout);
log and warning wording; build timings; the internals of `classes.dex` and
`libpymobile.so` (only their protocol with Python is API).

### What each release may contain

| Release | Contains |
| --- | --- |
| **PATCH** (`0.9.1`) | Bug fixes only. No API change, no new deprecation. |
| **MINOR** (`0.10.0`) | New features that keep old code working, and **new deprecations**. Before 1.0 a minor release may also make a breaking change — it is listed under *Changed* or *Removed* in the changelog. |
| **MAJOR** (`2.0.0`) | Removal of what was deprecated, and other incompatible changes. |

Until **1.0**, PyMobile is alpha (see the note at the top): the API can change
between minor releases. What does not change is *how* things go away — see the
next section. From 1.0 on, an incompatible change to the public API happens only
in a major release.

### The deprecation cycle

Nothing in the public API is removed without going through three steps:

1. **Announce.** A minor release adds the replacement and marks the old spelling
   deprecated. Using it emits a `PyMobileDeprecationWarning` that names the
   replacement and the release that will remove it; the changelog lists it under
   *Deprecated*; the documentation stops recommending it.
2. **Keep.** The deprecated spelling keeps working, unchanged, for **at least one
   full minor release after the one that announced it**: deprecated in `0.9`, it
   still works — and warns — in `0.10`.
3. **Remove.** Only after that, in the release the warning named. From 1.0 on,
   removals happen only in a major release, so a deprecation announced in `1.3`
   is removed in `2.0` at the earliest.

The one exception is a security or data-loss bug, which may change behaviour at
once; the changelog says so under *Security*.

### Seeing the warnings

`PyMobileDeprecationWarning` is a `DeprecationWarning`: Python shows it for code
you run yourself (a `main.py` run as a script — the message carries the file and
line of *your* call) and pytest lists it in its warnings summary. To find every
use before an upgrade, or to keep them out for good, turn it into an error in CI:

```bash
pytest -W error::pymobile.deprecation.PyMobileDeprecationWarning
```

```toml
# pyproject.toml
[tool.pytest.ini_options]
filterwarnings = ["error::pymobile.deprecation.PyMobileDeprecationWarning"]
```

### Deprecated now

| Deprecated | Use instead | Since | Removed in |
| --- | --- | --- | --- |
| `max=` on `Slider`, `Stepper`, `ProgressBar`, `ProgressText`, `RatingBar`; `min=` on `Slider`, `Stepper` | `maximum=`, `minimum=` | 0.9.0 | 1.0.0 |
| `maxlength=` on `TextInput` | `max_length=` | 0.9.0 | 1.0.0 |
| `on_change=` on `Dropdown`, `SegmentedButtons`, `BottomNavigation` | `on_select=` | 0.9.0 | 1.0.0 |

Two spellings of one argument are permanent the day the API is frozen, which is
why these are retired *before* 1.0 and why new API gets one name only. The
alternative spellings that remain — `Storage.exists()` next to `contains()`,
`RatingBar(value=…)` next to `rating`, `then(on_success=…)` next to `on_done` —
are documented and are **not** deprecated.

### Pinning

- Before 1.0: `pymobile-framework~=0.9.0` accepts patch releases only; move to
  the next minor when you have read its changelog.
- From 1.0: `pymobile-framework>=1,<2` is safe.

---

## FAQ

**Why doesn't my UI update?**
It should: assigning to a widget property redraws the screen by itself. If the
*structure* changed — rows added or removed — call `self.refresh()` to rebuild
through `build()`; a tab or panel that no frame owns uses `self.rebuild()`. If
a form saves and calls `pop()`, the revealed screen rebuilds automatically.
`app.notify_data_changed()` remains available for explicit invalidation and the
`data:changed` event, but is not required for that save-and-back flow. Preserve
input state in screen/model attributes or explicitly owned widgets, rather than
only in widgets recreated inside `build()`.
See [Updating the screen](#updating-the-screen).

**Why does `pymobile run` show no window?**
By default it runs your logic through the stub bridge without native views,
which is what makes apps testable without an emulator. Use `pymobile run --gui`
for a real, clickable window, `pymobile preview` for a text picture, or
`pymobile watch` to re-render on every save.
See [Desktop preview](#desktop-preview).

**Why doesn't a 404 raise an exception?**
Because it is a valid HTTP response. Use `response.ok` or
`response.raise_for_status()`.

**Why is no permission dialog shown?**
Either the permission is missing from `pymobile.toml`, or you have already
denied it twice and Android has blocked further prompts. See
[Permissions](#permissions).

**Why don't notifications appear on the device?**
Two things must both be true: (1) `POST_NOTIFICATIONS` is in `pymobile.toml`,
and (2) the permission is requested at runtime after the screen is visible.
The default APK already creates the notification channel. Also check that
notifications are enabled in *Settings → Apps → Your App → Notifications*.
See [Notifications](#notifications).

**Why doesn't my button respond?**
Check `enabled` — a disabled button ignores taps.

**Why does `push()` raise an error?**
The same screen object cannot be pushed twice. Create a new instance.

**Where did my `print()` output go?**
To logcat: `adb logcat -s pymobile.stdout`.

**How do I make the APK smaller?**
Build with `--minimal-stdlib --no-ssl` if the app allows it, trim files with
`exclude`, and list a single ABI. `optimize = true` (bytecode instead of
sources) also helps, but only takes effect when the build runs on Python 3.14 —
the device's version; elsewhere it is skipped with a warning, which is why new
projects start with `optimize = false`.

**Can I keep the config in `pyproject.toml`?**
Yes, under `[tool.pymobile]`. If both files exist, `pymobile.toml` wins.

**Do I need Android Studio?**
No. `pymobile setup-sdk` downloads only the command-line tools it needs.

**What is the difference between `pymobile run` and `pymobile build --native`?**
`run` previews the app on your computer and is meant for development.
`build --native` produces an installable APK. A build without `--native` is a
lightweight structural package for quick checks and **does not install on a
device**. See [Build commands](#build-commands).

**`pymobile` is not found. What now?**
Use `python -m pymobile` instead, which always works. On Windows this usually
means pip's Scripts directory is not on `PATH`. See
[If the `pymobile` command is not found](#if-the-pymobile-command-is-not-found).

**Which Android devices are supported?**
Android 7.0 (API 24) or newer, on 64-bit ARM phones (`arm64-v8a`). 32-bit
devices are not supported. An experimental iOS backend exists but ships nothing
to the App Store; see [iOS (experimental)](#ios-experimental).

**Can I build for the iPhone?**
Partly: `pymobile build --platform ios` generates a SwiftUI + CPython project
that renders the same widget tree, on a simulator or a device. It needs macOS,
Xcode and a CPython `Python.xcframework`; without the framework it builds in
stub mode and says so at launch. See [iOS (experimental)](#ios-experimental).

**How do I test on the emulator?**
Build for the emulator's architecture with `pymobile build --native --abi x86_64`,
then follow [Running on the emulator](#running-on-the-emulator-x86_64).

**My build fails. Where do I start?**
Run `pymobile doctor`. It reports missing SDK components, project problems and
available disk space. Add `--strict` to get a nonzero exit code when a
prerequisite is missing, which is useful in scripts.

**How do I see what my app prints or logs on the phone?**
`print()` goes to logcat. For a shorter view, use `pymobile logs` (filtered to
your app's process) or `pymobile logs --follow` to stream it while the app runs.
Requires a connected device and `adb`.

**Why does my app freeze while it downloads or loads data?**
Work on the UI thread blocks rendering. Move slow work to `app.run_job(...)` or
to `app.http.get_async(...)`, and update the screen from the `.then(...)`
callback. See [Threads and the UI](#threads-and-the-ui).

**I update the UI from my own thread and nothing happens. Why?**
Widgets are not thread-safe. Hand the update to the UI with `app.dispatch(fn, *args)`
from your thread. See [Threads and the UI](#threads-and-the-ui).

**Can I use `requests`, NumPy or other third-party packages?**
Pure-Python packages can be declared in `pymobile.toml` under `[app]
dependencies`, as an experimental feature. Packages with native extensions
(for example NumPy) cannot run on Android. See
[Third-party Python packages](#third-party-python-packages-experimental).

**Why is my APK so big?**
The base APK is about 16 MB, mostly the Python interpreter and standard library.
Use `pymobile size <file.apk>` to see where the size goes. The
[Size](#size) section lists the options to reduce it.

**Do I need Python 3.14 on my computer?**
No. The framework runs on Python 3.10 and newer. Python 3.14 is the version
bundled inside the APK, and it is not the one you use to run the framework.

---

## Contributing

```bash
git clone https://github.com/Maksum867/PyMobile.git
cd PyMobile
pip install -e ".[dev]"

pytest                  # unit tests
ruff check pymobile     # linting
mypy pymobile           # strict type checking
```

### Internal module map

| Area | Implementation |
| --- | --- |
| CLI | `cli.py` facade/shared helpers; `cli_parser.py` grammar; `cli_build.py` build; `cli_preview.py` preview/dev/watch/audit; `cli_device.py` adb/emulator/install; `cli_errors.py` user-code error locations |
| Mockup | `mockup.py` facade; `_mockup_colors`, `_mockup_fonts`, `_mockup_paint`, `_mockup_layout`, `_mockup_widgets`, `_mockup_chrome`; typed `_mockup_context` contract |
| Android renderer | `ViewBuilder.java` facade/state owner; `ViewContainers`, `ViewControls`, `ViewInputs`, `ViewLists`, `ViewGestures`, `ViewStyles`, `ViewOverlays` (incl. `dispose()`), `ViewUpdates`; `FlowViews` wrapping layout |
| Android services | `resources/android/services/*.java` (`org.pymobile.app.services.*`): `PyMobileFileProvider`, `FileShareService`, `PyMobileBackgroundJobService`, `AppSettingsService`, `CameraService`, `LocationService`, `BiometricService`, `PyMobileForegroundService`, `BleService`, `NfcService`, `DeviceExtrasService`, `DeepLinkService`, `MapsService`, `PushMessagingService`, `IapService`, `CrashAnrMonitor`, `ServiceBridge` |

Keep implementations in the appropriate module rather than regrowing the
facades. Regression tests cap these split files at 1000 lines and check
source/prebuilt renderer consistency.

### Rebuild Java/dex and verify native packaging

The bundled Java launcher needs the SDK build-tools and JDK, **not an NDK**:

```bash
python -m pymobile.compiler.rebuild_dex          # rebuild the bundled classes.dex
python -m pymobile.compiler.rebuild_dex --check  # verify recorded source/dex hashes
```

The second command needs no SDK. It checks the SHA-256 manifest
`classes.sources.json`, not Android runtime behaviour or cryptographic
publisher authenticity. Commit the Java changes, rebuilt dex and updated
manifest together. Java source hashing normalises CRLF to LF, so Windows Git
checkout conversion does not invalidate provenance; dex hashing remains
byte-exact. Quality and publishing workflows run the provenance check.

With the SDK/JDK available, also exercise source-built and prebuilt APKs,
cache reuse and v2/v3 signatures (POSIX shell):

```bash
PYMOBILE_NATIVE_TESTS=1 python -m pytest pymobile/tests/test_native_build_gates.py
```

For an actual release, follow [maintenance/release gates](https://github.com/Maksum867/PyMobile/blob/main/docs/CONTRIBUTING.md),
including an Android install/runtime test. A successful compile, signature or
SDK-free test suite must not be reported as a passed device test.

### Rebuild the JNI bridge

This separate step requires `pymobile setup-sdk --with-ndk`:

```bash
# macOS / Linux
PYMOBILE_BUILD_JNI=1 pymobile build --native --clean
```

```powershell
# Windows PowerShell
$env:JAVA_HOME = "C:\Users\You\.andro\jdk-17.0.13+11"
$env:PYMOBILE_BUILD_JNI = "1"
pymobile build --native --clean
```

When `pymobile_jni.c` changes, the prebuilt bridges must be rebuilt and
committed together with it:
`pytest pymobile/tests/test_prebuilt_bridge_api.py` compares the method tables
of the shipped binaries against the C source and fails when a prebuilt trails
it (the drift that once left audio, clipboard, pickers, sharing and recording
out of the wheel).

A change that removes or renames public API goes through the
[deprecation cycle](#the-deprecation-cycle): keep the old spelling, call
`pymobile.deprecation.warn_deprecated(...)`, add a test with
`pytest.warns(PyMobileDeprecationWarning)` and a *Deprecated* changelog entry
(the suite treats every other `DeprecationWarning` as an error, so the framework
itself cannot keep using an old spelling by accident).

Issues and pull requests are welcome.

---

## Documentation

- **[CHANGELOG.md](https://github.com/Maksum867/PyMobile/blob/main/CHANGELOG.md)** — release history
- **[Versioning and deprecation policy](#versioning-and-deprecation-policy)** — what may change, and how much notice you get
- **[Maintenance and release gates](https://github.com/Maksum867/PyMobile/blob/main/docs/CONTRIBUTING.md)** — validation and maintainer handover
- **[Code of Conduct](https://github.com/Maksum867/PyMobile/blob/main/docs/CODE_OF_CONDUCT.md)** — expectations for project participation and reporting concerns
- **[Security Policy](https://github.com/Maksum867/PyMobile/blob/main/docs/SECURITY.md)** — supported versions and private vulnerability reporting
- **[Accessibility](https://github.com/Maksum867/PyMobile/blob/main/docs/ACCESSIBILITY.md)** — accessibility goals, current tools and how to report barriers

## License

MIT — see [LICENSE](https://github.com/Maksum867/PyMobile/blob/main/LICENSE).
