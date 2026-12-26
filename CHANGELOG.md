# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
the project uses [semantic versioning](https://semver.org/).

## [0.17.1] — 2026-12-25

### Added

- **`Bridge.next_event` is declared on the base class** as
  `Callable[[int], tuple[str, str, str] | None]`. A bridge backed by a real
  platform queue (Android, iOS) defines it; a desktop bridge leaves it out, and
  `App.run` enters the UI event loop only when the attribute exists. Declaring
  it once is what let the `# type: ignore[attr-defined]` comments go.
- **`[browser]` and `[qr]` extras:** `pip install -e ".[dev,browser]"` plus
  `python -m playwright install chromium` runs the Chromium integration suites,
  and `[qr]` pulls `segno` for the QR tests. `CONTRIBUTING.md` records both, and
  notes that `xvfb-run -a python -m pytest -q` runs the Tk suites headlessly.
- **CI coverage:** the quality workflow runs the tests under `xvfb-run` with
  `--cov=pymobile --cov-report=term-missing:skip-covered`, adds a
  `ruff format --check` step, and gains a `browser` job for the Chromium suites.

### Changed

- `publish.yml` type-checks the sources with the same command as `quality.yml`
  (`mypy pymobile --exclude "pymobile/tests"`), so a release cannot fail on a
  file a green pull request had just passed.
- **The modules that had grown past 1000 lines are split; no behaviour moved.**
  Each keeps its public API, and every import path that worked in 0.17.0 still
  resolves — the packages re-export the names the tests and the rest of the
  framework import.
  - `core/app.py` (2180 lines) keeps `App.__init__`, `run`/`stop` and the
    platform passthroughs; rendering and UI event handling move to
    `_app_render.py`, threads/timers/jobs to `_app_jobs.py`, persistence, secrets
    and theme to `_app_state.py`, and the module-level helpers to
    `_app_support.py`. `_app_surface.py` declares the instance attributes and the
    cross-mixin methods once, so each part type-checks on its own.
  - `core/ui/components.py` (2121) becomes a package: `basic`, `inputs`,
    `selection`, `indicators`, `_helpers`.
  - `core/ui/web.py` (1910) becomes a package: `server`, `css`, `render`,
    `preview`.
  - `core/ui/patterns.py` (1835) becomes a package: `forms`, `navigation`,
    `data`, `_base`.
  - `core/ui/gui.py` (1710) keeps `GuiPreview`'s lifecycle, patching and
    dispatch; the `_build_*` methods move to `_gui_build.py`, the colour and font
    helpers to `_gui_paint.py`, the constants and layout helpers to
    `_gui_helpers.py`, and `_gui_surface.py` declares the shared surface.
  - `core/net/http.py` (1631) keeps `HttpClient`; `Response` and `HttpFuture`
    move to `_http_future.py`, the security policy, redaction and redirect
    handler to `_http_security.py`, the connection pools, TLS context and body
    encoding to `_http_transport.py`.
  - `core/formatting.py` (1512) keeps the functions and `Localized`; the locale
    tables move to `core/_locale_data.py`.
- `_DESKTOP_ONLY_FRAMEWORK` lists the new Tk modules (`core/ui/_gui_*.py`) and
  the browser preview as a directory (`core/ui/web/`), so none of them reach the
  APK. `test_desktop_tooling_is_not_shipped` matches prefixes instead of exact
  paths — the old `core/ui/web/` entry was compared against full file paths, so
  that assertion could not fail.

### Fixed

- **mypy 2.5.0 reported four `no-any-return` errors.** Released after 0.17.0, it
  narrows a returned `Any` more strictly than 2.4.x: `_alias` in `components.py`
  returned `Any`, which no longer satisfies the declared widget type, so
  `maximum`/`minimum` lost their `float`/`int` through the alias lookup. `_alias`
  is generic over its value type now. mypy 1.x flagged three more sites under the
  same heading — `int()` in `bluetooth.py` and `bytes()` in `preview.py` narrow
  an `Any` explicitly, and the six `@pytest.fixture` decorators in
  `testing/plugin.py` carry `type: ignore[untyped-decorator]` for pytest 9's
  typing under mypy < 2. The root causes are fixed rather than pinning mypy.

## [0.17.0] — 2026-12-12

### Added

- **Experimental iOS backend, now functional:** `SwiftRenderer.swift` has a
  branch for all 46 widget types Python serialises (layout, inputs, indicators,
  media, tables, navigation); `PyMobileStyle.swift` applies the whole `Style`
  vocabulary (padding/margin, fixed and weighted frames, background, gradient,
  border, radius, elevation, opacity, fonts, line height, letter spacing, max
  lines, underline/strikethrough, text transform, alignment);
  `SwiftDrawing.swift` draws the framework's `drawing` primitives through one
  SwiftUI `Canvas`, so icons, charts and `Canvas` need no per-widget Swift code.
- **CPython host for iOS:** `pymobile_ios.c`/`.h` start CPython on a background
  thread (`PyConfig`, PEP 730 layout), run the app's entry point from the
  bundle, and carry UI events between UIKit and the Python event loop through a
  mutex-protected queue. Without `PYMOBILE_HAVE_CPYTHON` the shim compiles in
  stub mode, so the generated project and CI build without a macOS-only
  `Python.xcframework`.
- **`pymobile build --platform ios --ios-check-swift`** type-checks the
  generated package with `swift build` — a real compile check that needs no
  Xcode, simulator or device.
- **`App.LIFECYCLE_EVENT` / `App.WAKE_EVENT`** are public: a front end written
  outside Python had to spell the lifecycle kind itself. The Swift host now
  reads it from a `Lifecycle.swift` generated out of Python.
- **iOS lifecycle mapping:** `background`/`inactive` → `save_state` + `stop`,
  `active` → `resume`, so `Screen.on_stop()` and the tracked widget values work
  as on Android.
- **`ios_python_framework`** in `pymobile.toml` (or `PYMOBILE_IOS_PYTHON_XCFRAMEWORK`,
  or `--ios-python`) selects the CPython xcframework to link.
- `README`: an "iOS (experimental)" section listing what works, what does not,
  and how to link CPython.

### Changed

- The generated iOS package has two targets (`PyMobilePython`, the app). The
  Python bundle moved inside `Sources/` because SwiftPM rejects resources that
  escape a target; `Info.plist` moved to the project root, where Xcode expects
  it. The C target takes the CPython xcframework as a binary dependency instead
  of `.unsafeFlags(["-I", …])`, which SwiftPM rejects for any package that is
  not the root one.

### Fixed

- **`pytest` failed at collection without Pillow.** Eleven test modules imported
  `PIL` at module level; they now `pytest.importorskip` it and the individual
  tests that really draw a PNG carry a `requires_pillow` marker.
- **`publish.yml` type-checked the tests while `quality.yml` excluded them** —
  a release could fail on a file a green pull request had just passed. Both run
  `mypy pymobile --exclude "pymobile/tests"` now.
- **The release audit never ran.** A `tools/release_audit.py` step was guarded by
  `hashFiles()`, and the script was never part of the repository, so the step was
  silently skipped; the script, its step and every mention of it are gone. The
  artifact upload stays.
- **`CFBundleVersion` guidance for iOS:** `version_code` is Apple's build number
  and must grow with every upload; the generator warns while it is still the
  scaffold default of `1`, which is the first upload Apple would reject.
- **Five silent `except Exception: pass` sites** now log at debug with the
  traceback (shutdown state write, unmeasurable WAV, dead preview socket,
  unknown theme colour, missing source line in a build error).
- The README table of contents lists the iOS section; the FAQ no longer claims
  there is no iOS backend two paragraphs after describing it.

## [0.16.1] — 2026-12-05

### Added

- **OS-scheduled background tasks (`BackgroundTasks`):**
  `app.background_tasks` (`pymobile/core/api/background_tasks.py`, top-level
  exports `BackgroundTasks`, `BackgroundTask`, `BackgroundTaskConstraints`,
  `BackgroundTaskEvent`, `MIN_PERIODIC_INTERVAL_S`, added to
  `DEVICE_API_CATALOG`) with `schedule_once()`, `schedule_periodic()`
  (enforcing Android's 900 s / 15 min minimum), `cancel()`, `cancel_all()`,
  `list_scheduled()`, `on_task()`, and `drain_pending()`. Backed on Android by
  `PyMobileBackgroundJobService` (`JobScheduler`, API 24+, zero external
  dependencies) and declared in `AndroidManifest.xml` with
  `android.permission.BIND_JOB_SERVICE` (`exported="false"`).
- **System app settings (`AppSettings`):**
  `app.app_settings` (`pymobile/core/api/app_settings.py`, top-level exports
  `AppSettings`, `SettingsSection`, added to `DEVICE_API_CATALOG`) exposing
  `open()`, `open_notifications()`, `open_location()`, `open_bluetooth()`,
  `open_wifi()`, `open_nfc()`, `open_security()`,
  `open_battery_optimization()`, `open_display()`, `open_sound()`, and
  `notifications_enabled()`. Backed by `AppSettingsService.java`.
- **File sharing & Storage Access Framework (SAF) document APIs:**
  - `Share.file()` / `Share.files()` and `app.share_file()` /
    `app.share_files()` with MIME auto-detection and multi-file sharing via
    `ACTION_SEND` / `ACTION_SEND_MULTIPLE`, `ClipData`, and
    `FLAG_GRANT_READ_URI_PERMISSION`.
  - `app.save_file()` (`ACTION_CREATE_DOCUMENT`) and `app.pick_directory()`
    (`ACTION_OPEN_DOCUMENT_TREE` with persistable URI permission when granted),
    backed by `FileShareService.java`.
  - Pure-framework `PyMobileFileProvider` (`ContentProvider`, declared in
    `AndroidManifest.xml` as `${package}.pymobile.fileprovider`,
    `exported="false"`, `grantUriPermissions="true"`) exposing `cache/` and
    `files/` with canonical path-traversal checks to avoid
    `FileUriExposedException` without AndroidX.
- **Orientation tracking:** `app.orientation` and deduplicated
  `app:orientation` event (`"portrait"` / `"landscape"`).
- **Android 12–14 permissions & proximity sensor:** added `READ_MEDIA_VIDEO`,
  `READ_MEDIA_AUDIO`, `READ_MEDIA_VISUAL_USER_SELECTED`,
  `BLUETOOTH_ADVERTISE`, `RECEIVE_BOOT_COMPLETED`, `SCHEDULE_EXACT_ALARM`, and
  `REQUEST_IGNORE_BATTERY_OPTIMIZATIONS` to `Permission`, plus
  `SensorType.PROXIMITY`.
- **Regression test suites:** `test_lifecycle_navigation_and_leaks.py` (21
  tests) and `test_mobile_apis_complete.py` (10 tests).

### Changed

- **Replaced Android Java service stubs with real SDK implementations** (API
  24–36, compiled into the bundled `classes.dex` and verified with `javac`,
  `d8`, `aapt2 link`, and `dexdump`; on-device physical testing still pending):
  - `CameraService.java`: real `startActivityForResult` capture with
    `MediaStore.EXTRA_OUTPUT` (`PyMobileFileProvider` `content://` URI), JPEG
    quality / dimensions / `saveTo`, thumbnail fallback, and
    `MediaMetadataRetriever` video duration.
  - `BleService.java`: real `BluetoothLeScanner` (`ScanFilter`/`ScanCallback`,
    streaming `"ble_scan"` events) and `BluetoothGatt` (`connectGatt`,
    `discoverServices`, API 33+ and legacy characteristic read/write, Base64).
  - `NfcService.java`: real `NfcAdapter.enableReaderMode()` (NFC A/B/F/V and
    Barcode), UID/tech/NDEF `RTD_TEXT` decoding, `Ndef`/`NdefFormatable` text
    writing, foreground `startListening()`/`stopListening()`, auto-pause in
    `onPause()`, and auto-resume in `onResume()`.
  - `DeviceExtrasService.java`: real `ContactsContract` contacts query,
    `CalendarContract.Instances`/`Events` listing and event insertion,
    continuous `SensorEventListener` streaming (`startSensor`/`stopSensor`),
    `ConnectivityManager.registerDefaultNetworkCallback()` live network
    monitoring (`isActiveNetworkMetered()`), and real
    `PowerManager.isPowerSaveMode()` in `batteryInfo()`.
- **Hardened existing Android services & bridge:**
  - `LocationService.java`: `getCurrent()` performs active live fixes via
    `getCurrentLocation()` (API 30+) / `requestSingleUpdate()` (API 24–29) with
    fresh-cache check (<= 30 s) and provider fallbacks; `isEnabled()` uses
    `isLocationEnabled()` (API 28+); caches `applicationContext` so
    `stopUpdates()` succeeds after Activity teardown.
  - `PyMobileForegroundService.java`: caches `applicationContext` for
    background `update()`/`stop()`, removes notification with
    `STOP_FOREGROUND_REMOVE` in `onDestroy()`, and adds tap-to-open
    `PendingIntent`.
  - `BiometricService.java`: uses `setAllowedAuthenticators` /
    `canAuthenticate(BIOMETRIC_STRONG | BIOMETRIC_WEAK)` on API 30+ and tracks
    `CancellationSignal` with `cancelPending()`.
  - `Connectivity.on_change()` and `NfcManager.on_tag()` automatically start
    and stop native monitoring as listeners attach/detach (and on `app.stop()`).
  - `AndroidBridge._invoke_service_rpc()`: extended interactive RPC timeouts
    (185 s for camera/SAF pickers, 90 s for biometrics/NFC/location fixes).
  - `pymobile/core/net/http.py`: `_ssl_context()` checks `SSL_CERT_FILE` and
    falls back to Android system CA directories
    (`/apex/com.android.conscrypt/cacerts`, `/system/etc/security/cacerts`)
    when `certifi` is absent.
- Rebuilt `pymobile/resources/android/prebuilt/arm64-v8a/classes.dex` and
  updated `classes.sources.json` with all updated framework and service
  classes.

### Fixed

- **Lifecycle, state restoration & window teardown:**
  - `MainActivity.java`: added `onStart()`, `onStop()`, and
    `onSaveInstanceState()` (`"save_state"` flush for pre-API-28 Android);
    resettable `volatile resumedLatch`; `isWindowGone()` guards on
    `renderTree()`, `postPlaceholder()`, and `restoreEditTextFocus()`;
    `syncSystemThemeIfChanged()` on start/resume; `settleActiveTransitions()`
    and `"orientation"` dispatch on rotation/resize; `"deep_link"` forwarding
    in `onNewIntent()`; `scrollSerials.clear()` on screen change; full teardown
    in `onDestroy()` (`ui.removeCallbacksAndMessages(null)`, animation cancel,
    `builder.dispose()`, cancelling pending permissions/pickers/camera/SAF/NFC/
    biometrics, and guarded `stopForRecreate()`).
  - `PythonRuntime.java`: marked `state` as `volatile`.
  - `ViewBuilder.java` / `ViewOverlays.java`: added `dispose()` to dismiss open
    dialogs (`WindowLeaked` prevention), cancel `headerAnimator`, recycle
    `VelocityTracker`, and clear side tables while keeping `ViewBuilder.java`
    within the 1000-line size guard.
  - `App` (`pymobile/core/app.py`): loads saved widget state before the first
    frame and `on_mount()`, restores multi-screen stacks with screen-class
    verification, clears stale saved state when edited fields revert to
    defaults, clears pending deeper snapshots when replacing/resetting the root
    screen from any depth, deduplicates `"stop"`/`"destroy"` and `"resume"`,
    skips bridge renders while stopped, preserves state during
    `notify_data_changed()`, and allows non-interactive system events
    (`theme`, `locale`, `orientation`, `insets`, `deep_link`, `fcm_*`,
    `connectivity`, `background_task`, `anr`, `native_crash`) while blocking
    interactive events in the background and dropping all events after `stop()`.
  - Silent `restore_state()` (no spurious `on_change`/`on_toggle`/`on_select`
    callbacks) and `_initial_*` divergence tracking (persisting cleared
    prefilled fields and `True -> False` toggles) across 25 interactive
    widgets (`TextInput`, `Switch`, `Checkbox`, `Slider`, `RatingBar`,
    `Dropdown`, `Chip`, `Stepper`, `SearchBar`, `RadioButton`, `RadioGroup`,
    `SegmentedButtons`, `RangeSlider`, `PageView`, `BottomNavigation`,
    `DatePicker`, `TimePicker`, `TagInput`, `SignaturePad`, `TabView`,
    `ExpansionPanel`, `MultiSelect`, `DateRangePicker`, `Pagination`,
    `ColorPicker`).
- **Navigation stability (`pymobile/core/ui/screen.py`):** rollback on
  exceptions in `on_hide()`/`on_mount()`, re-entrancy guards so redirects in
  `on_mount()` skip stale `on_show()`, clean detachment and tree snapshot
  preservation when covered screens are rebuilt, and safe re-pushing of popped
  screens.
- **Memory leaks & stale event handlers:**
  - `Scheduler`: immediately removes cancelled timers from `_handles` and
    releases `_timer` references.
  - `EventBus`: skips handlers cancelled mid-dispatch (`cancel()`/`off()`/
    `clear()`) and clears references on `Subscription.cancel()`.
  - `Widget` / `Value` / `Computed` / `RateLimited`: added `__weakref__` slot,
    weakref widget bindings with auto-unsubscribe, cleared `_sources` on
    `Computed._recompute()` plus `Computed.dispose()`, and upstream unsubscribe
    in `RateLimited.cancel()`.
  - `Countdown`: stops timers when detached or unmounted.
  - `AndroidBridge`: drops late RPC replies for expired calls; `JNIBridge` uses
    a live `@property _activity`; `BleManager.stop_scan()` clears scan
    callbacks; `App.stop()` drops late UI callbacks and releases device service
    listeners.
- **DeviceServices / MediaServices Android compatibility:**
  - `DeviceServices.hasPermission()` handles version-gated permissions
    (`POST_NOTIFICATIONS` on API < 33; `BLUETOOTH_SCAN`/`CONNECT`/`ADVERTISE`
    on API < 31).
  - `DeviceServices.copyToClipboard()` and `clipboardText()` dispatch onto the
    main `Looper` to avoid `Looper.prepare()` crashes from the Python thread on
    Android 7–11.
  - `DeviceServices.share()` no longer passes a plain `String` in
    `Intent.EXTRA_STREAM`.
  - `MediaServices.Recorder` uses `new MediaRecorder(context)` on API 31+.
- **Fresh-clone test compatibility:** added `pytest.importorskip("segno")` to
  `test_qr_decodes_with_opencv` so the test suite passes without the optional
  `qr` extra installed.

### Removed

- Removed the standalone tutorial guide and all references to it across the repository.

## [0.16.0] — 2026-11-28

### Added

- **Top-level `Q` export** for `ModelStore` query expressions (`from pymobile import Q`).
- **Native Android wheel bundling & 16 KB ELF compliance:** `pymobile wheels` CLI,
  Android wheel compatibility checks, `wheel_loader` runtime support, and
  `PT_LOAD` 16 KB alignment verification (`elf_load_alignments`).
- **Native Android plugin API:** `NativePlugin`, `pymobile plugin {add,list,check}`,
  manifest XML merging, Java/JAR/`libs` packaging, and `ServiceRpc` JNI reflection
  RPC channel (`__service_call__` / `__service_result__`) for calling Java
  services and plugins without `pyjnius` or recompiling `libpymobile.so`.
- **23 essential mobile APIs (`DEVICE_API_CATALOG`):** Camera, Location, Biometrics,
  Push Notifications (FCM), Foreground Service, BLE, NFC, Maps, In-App Purchases,
  Deep Links, Contacts, Sensors (backed by Android `SensorManager`), Connectivity,
  Device Info, Calendar, plus corresponding Android `Permission` enum members and
  manifest `<intent-filter>` deep link declarations (`deep_link_schemes`).
- **Crash reporting & ANR watchdog:** Sentry-compatible `CrashReporter`,
  `AnrWatchdog`, `Breadcrumb`, `CrashEvent`, `AnrReport`, `App.enable_crash_reporting`,
  and Java `CrashAnrMonitor`.
- **On-device Hot Reload & Interactive Widget Inspector:** `HotReloadServer`,
  `HotReloadClient` (with `.pyc` cache invalidation), `inspect_widget_tree`,
  `pymobile inspect`, `pymobile hot-reload`, and `WebPreview` inspector mode.
- **Integration testing & real-renderer golden tests:** `AdbDeviceTarget`,
  `IntegrationDriver`, `RendererGoldenTester`, and `assert_renderer_golden`.
- **Experimental SwiftUI / CPython iOS backend:** `Platform.IOS`, `IosBridge`,
  `IosBackend`, and `pymobile build --platform ios` (`--xcode-build`).
- **Verified package registry (114 packages):** `pymobile/compiler/package_registry.py`
  and `pymobile registry {list,check,smoke}` with on-device ADB smoke test generation.
- **Starter app templates:** `crud-auth-sync`, `offline-first`, and `data-app`
  added to `pymobile init --template`.
- **LTS policy:** `docs/LTS.md` and updated `.github/FUNDING.yml`.

### Fixed

- Preserve `EditText` / `SearchBar` focus, selection cursor, and soft keyboard
  across partial `ViewGroup` patches and screen rebuilds (`ViewUpdates.java`,
  `MainActivity.java`).
- Replace Java 8 lambdas in `BiometricService.java` with anonymous classes for
  `-bootclasspath android.jar` compatibility.
- Accept optional `timeout_ms` on `BleManager.start_scan(...)`.

## [0.15.1] — 2026-11-21

### Added

- Locale-aware `format_bytes`, `format_relative_time` and `format_list` helpers,
  with matching translation format specifiers.
- `Value.debounce()` and `Value.throttle()` for rate-limited updates.

### Fixed

- Generate adaptive launcher icons from the original image rather than a
  low-resolution icon, and prevent black corners behind transparent artwork.
- Correct the beginner guide example to bind a `Value`, not a `Label`.

## [0.15.0] — 2026-11-14

### Added

- **Google Play is reachable now.** `build --native --bundle` writes an `.aab`
  next to the APK and validates it with bundletool, and the default
  `target_sdk` is 36 — the level Play requires for new apps and updates from
  31 August 2026. Without either, an app built with PyMobile could not be
  uploaded at all.
- **Certificate pinning:** `[network.pins]` in `pymobile.toml` pins a domain to
  the certificates you list, which also stops the app trusting the *device's*
  user-installed roots — the usual way a corporate proxy or a "Wi-Fi inspector"
  app reads HTTPS traffic. Only the domains you name are pinned; everything else
  keeps the system trust store. A malformed pin is refused when the file is
  read, not when the app starts on a phone.
- **Several ABIs in one APK:** `abis = ["arm64-v8a", "x86_64"]` now really
  packages both. Before, only the first was built and the second was silently
  dropped, so the same file could not run on an emulator; the build now says
  what it put in and how much bigger that made it.
- **A beginner page:** `docs/BEGINNER-MISTAKES.md` covers the five mistakes
  everyone makes first and is checked by tests, so a renamed widget breaks CI
  instead of a newcomer's first hour.
- **Android in CI:** every push now builds a signed APK and an `.aab`, validates
  the bundle with bundletool and asserts the manifest declares
  `targetSdkVersion="36"` and `supportsRtl`. A change to the Java renderer, the
  manifest or the resource pipeline used to reach `main` unbuilt.
- **System theme, keyboard and back on device:** the window now reports what
  the system did instead of only what the app asked for. A light/dark switch
  arrives as a `theme` event (`app.on("app:system-theme", …)`, or pass
  `follow_system_theme=True` to `App` to switch palette automatically), the
  keyboard height arrives as `app:insets`, and the startup screen follows the
  system theme instead of flashing white in dark mode.
- **Android bundle:** `build --native --bundle` writes an `.aab` next to the
  APK, which is the only artifact Google Play accepts for new apps and updates.
  The bundle is assembled from the same manifest, `classes.dex`, assets and
  native libraries the APK used (so the two cannot drift), and
  `bundletool validate` plus `build-apks --mode=universal` run on it whenever a
  JDK and `~/.andro/bundletool.jar` (or `PYMOBILE_BUNDLETOOL`) are available —
  the build then names the universal APK to install before uploading. No
  bundletool: the file is still written, and the warning says it was not
  verified instead of failing a release pipeline on a machine without Java.
- **App state across a destroyed window:** the Activity no longer takes the
  interpreter with it. `onDestroy` hands Python a `__lifecycle__`/`stop` event,
  `Screen.on_stop()` runs, the tracked widget state (a field's text, a switch,
  a dropdown) is written to the app store, and the next `onCreate` resumes the
  **same** interpreter with `Screen.on_start()` — every screen, counter, job and
  timer still there. A finished app or a task the system removes still ends
  Python. `App.save_state()` and `App.restore_state()` are public for the
  application's own data.
- **Styling:** `Style` grew from 18 fields to 29. `border=Border(...)` draws one
  to four edges inside the widget, `gradient=Gradient(...)` fills the surface
  with two or more stops in eight directions, and `opacity` fades a widget and
  its children. Typography gained `line_height`, `letter_spacing`,
  `font_family`, `text_transform`, `text_overflow` and `max_lines` (`max_lines`
  implies an ellipsis), plus `underline` and `strikethrough`. Every field is
  rendered by the web preview, the PNG mockup, the Tk GUI and the Java views.
- **State:** `Value` and `Computed` are exported from `pymobile`. A value
  notifies its subscribers only when it actually changes, supports `bind`,
  `bind_get`, `subscribe`, `update`, `toggle` and arithmetic, and a computed
  value recalculates as soon as any source changes. A self-referential computed
  returns its previous value instead of recursing.
- **Text input:** `TextInput(keyboard=..., ime_action=..., on_submit=...)`.
  `keyboard` covers text, email, phone, number, decimal, url, password, search
  and multiline; `ime_action` covers done, go, next, search, send, previous and
  none, and requires `on_submit`. The web preview renders the matching `type`
  and `inputmode` and submits on Enter.
- **Animations:** `visibility_animation` accepts `fade_scale`, `fade`, `scale`
  and `slide`, and screens gained the `fade_through`, `slide_up` and `slide_down`
  transitions.
- **Links:** `Link` accepts only `http`, `https`, `mailto`, `tel` and relative
  paths. Other schemes raise `ValueError`.
- **Previews:** the loopback preview refuses requests whose `Host` header is not
  a loopback name, unless `allow_hosts=(...)` or `--allow-host` names it, and it
  always requires its token when it is bound to `0.0.0.0`.
- **Icons:** `drawing.ICON_NAMES` grew from 22 to 72, and every name has shapes
  and a text-preview glyph.
- **Icons:** an adaptive icon ships next to the square one — a blurred
  background layer, the artwork inside the 66/108 safe zone, a monochrome layer
  Android 13+ tints to the theme, and `mipmap-anydpi-v26/ic_launcher.xml` (plus
  `ic_launcher_round.xml`). Launchers that mask icons used to shrink the square
  into a white tile. The manifest now points at `@mipmap/ic_launcher`; the
  legacy squares answer to the same name, so Android 7 is unchanged.
- **Debugging:** `build --native --debug` marks the APK `android:debuggable`,
  which is what `adb shell run-as`, Layout Inspector and the Android Studio
  debugger refuse to attach without. It is refused together with `--keystore`
  (a debuggable artifact must never be the one a store ships) and is part of
  the cache key, so a debug APK is never reused for a normal build.
- **Contributing:** `docs/CONTRIBUTING.md` opens with "First contribution in ten
  minutes" (checkout, the one command that runs the suite, where a change goes,
  what review looks for), a table of good first tasks and a five-step checklist
  for adding a widget that separates the steps needing no Android tooling from
  the Java one. A `Good first contribution` issue form and the repository's
  contact links were added with it.
- **Test:** `pymobile/tests/test_renderer_parity_between_python_and_java.py`
  compares the capability table, the web and Tk preview tables and
  `ViewBuilder.java`, and checks that every native call the framework makes has
  a Java entry point. A widget type the phone would silently drop now fails CI
  instead of shipping.
- **Docs:** every public function and method has a docstring. The CLI's
  user-error reporting moved to `pymobile/cli_errors.py` and its `build` command
  to `pymobile/cli_build.py`, so `pymobile/cli.py` (844 lines) stays inside the
  1000-line guard its own test suite enforces; `pymobile.cli.cmd_build` and
  `pymobile.cli.BuildPipeline` remain the names to use or replace.

### Changed

- **`--minimal-stdlib` is worth using now:** it drops tkinter, idlelib,
  ensurepip, lib2to3, asyncio, multiprocessing and the rest of the modules a
  phone app cannot need — 709 → 514 packaged files. The default is unchanged, so
  an existing project keeps every import it had; try it, run
  `pymobile check`, and compare `pymobile size`.
- **Android layout:** the manifest sets `supportsRtl`, and every margin is
  applied as start/end, so Arabic and Hebrew screens mirror instead of keeping
  Western spacing.
- **Android target:** the default `target_sdk` is 36 and `setup-sdk` installs
  `platforms;android-36`, because Google Play requires API 36 for new apps and
  updates from 31 August 2026. The toolchain now compiles against that same
  platform (`toolchain.find_toolchain()`), instead of the previous split where
  the manifest declared one level and the classes were built against another.
  A project that keeps `target_sdk = 35` still builds and is still warned about.
- **Supply chain:** every GitHub Action in `.github/workflows/` is pinned to a
  commit SHA with the release in a comment (`# v4.1.7`), and a Dependabot
  configuration updates the pins and the Python dependencies weekly. A tag is a
  moving target; a repository that trusts one hands its token to whoever owns
  the action.
- **Storage:** `Storage(deferred=True)` batches writes — one file write per
  burst instead of one per `set` (1 ms per write on a store with 5000 keys,
  12.9 s for 4000 writes). `save()`, `flush()`, `transaction()` and interpreter
  exit all write immediately; the default still writes on every change.
- **ModelStore:** `find`, `count` and `get_by` filter on stored records with a
  dict, a `Q` expression (`&`, `|`, `~`) or a predicate, with `order_by`,
  `limit` and `offset`. An id index brings 1000 `put` calls from 5.2 s to
  about 1.3 s, and a store that outgrows one JSON array logs a warning.
- **HTTP:** connections are kept alive and pooled per host instead of opening
  a socket (and a TLS handshake) per request; `close()`/`with` release them and
  `App.stop()` closes `app.http`.
- **HTTP:** requests can be gzipped (`compress=True`) and sent as
  `multipart/form-data` (`files=`).
- **Jobs and async HTTP:** one-shot work runs on a bounded worker pool
  (`max_workers`, twice the CPU count by default) instead of a thread per job;
  repeating jobs keep their own thread. Worker threads start on first use.
- **Previews:** the two giant renderers are split by widget family. The browser
  renderer's `_render_html_node` (524 lines, 38 branches) is now a 76-line
  dispatcher over one `_html_*` helper per family (`_html_list`, `_html_flow`,
  `_html_text_field`, ...) chosen through a `_HTML_RENDERERS` table, and the Tk
  renderer's `GuiPreview._build` (547 lines, 34 branches) is a 50-line
  dispatcher over one `_build_*` method per family (`_TK_BUILDERS`). A new
  widget type is one helper plus one table entry, and both previews still draw
  exactly the same markup and widget trees as before.

### Added

- **HTTP:** `stream=True` with `iter_content()` downloads a body in chunks
  without holding it in memory, and still follows redirects.
- **HTTP:** `timeout_budget` bounds a whole call — retries and backoff included
  — where `timeout` bounds one attempt (`timeout=2, retries=3` used to take
  8.4 s).
- **Secrets:** `app.save_secret()`, `app.load_secret()` and
  `app.delete_secret()` keep a value encrypted with an Android keystore key
  (AES-GCM) instead of in the plain JSON store.
- **Links:** `Bridge.open_url()` accepts only `http`, `https`, `mailto` and
  `tel`; other schemes raise `ValueError` instead of reaching `Intent.parseUri`.
- **Logging:** `redact_url()` masks credential query parameters, and the HTTP
  client uses it, so a token in a URL no longer reaches the debug log.

### Fixed

- A back gesture on the root screen did nothing: the callback was registered for
  the whole lifetime of the window, so the system's own "leave the app" never
  ran and the gesture was swallowed. It is registered only while the app has a
  screen to go back to (the frame's `chrome.can_go_back`).
- Images were decoded on the UI thread at full size. A camera JPEG is 12–48 MP,
  which stalled a frame and, past a certain megapixel count, was an
  `OutOfMemoryError` rather than a stutter. Decoding now runs on a worker
  thread with `inSampleSize` computed from the view, applies the EXIF rotation,
  and drops a result that lost the race against a newer source.
- An edge-to-edge window (the default from Android 15) drew content under the
  status and navigation bars and let the keyboard cover the focused field; the
  root container now applies the system-bar, cutout and IME insets, and
  `adjustResize` shrinks the window for the keyboard.
- `Image(source="https://…")` was accepted everywhere and then drawn as an empty
  box on the phone; a native build now warns once per source that the device
  renderer loads local files only.
- Three deprecated Android calls are gone: `setAudioStreamType` →
  `setAudioAttributes`, `scaledDensity` → `density × fontScale`, and the
  legacy `getSystemWindowInset*` reads now sit behind a single helper that uses
  typed insets from API 30.
- The two stores describe their `migrations=` keys in the same words and the
  error messages point at each other. The keys were never actually different —
  both are "the stored version this step upgrades" — but the `ModelStore`
  docstring said the opposite, which is worse than a real mismatch.
- A window destroyed for a reason unrelated to the user leaving — back on the
  root screen then re-open, a configuration change outside `configChanges`, a
  low-memory UI restart — used to restart the app from `main.py` and lose
  everything typed, counted or navigated. The interpreter now stays alive and
  the new window adopts it; input that arrives after the stop is dropped rather
  than handled by an app that has left the screen.
- Credential files stay out of the APK: `.netrc`, `.npmrc`, `.pypirc`,
  `credentials.*`/`secrets.*`, `id_rsa*`, `*.pem`, `*.p12`, `*.pfx`, `*.ovpn`
  and the contents of a `secret/` folder next to `secrets/`. The build lists
  every file it kept out and why, instead of packaging it — the 3.1 audit found
  a plain `secret/notes.txt` inside an APK.
- A response that arrives compressed despite the request is decoded, so
  `response.text` is text rather than gzip bytes.
- A truncated body reads as `NetworkError` ("Could not read") instead of
  leaking `IncompleteRead`.
- `pymobile run` reports a mistake in the app's own code with the file and the
  line (`main.py:6`) and a hint, instead of "unexpected error" and a request to
  re-run with `--verbose`; `pymobile check` prints the same location.
- A `Checkbox` with a label is no longer reported as missing an accessibility
  label, and the text preview shows the label instead of dropping it.
- `SegmentedButtons` accepts the same option shapes as `Dropdown` and
  `RadioButtons`, including a mapping and a list of single-item mappings.
- Widgets created in `build()` keep what the user typed across `Screen.rebuild()`:
  `TextInput`, `Checkbox`, `Switch`, `Slider`, `Dropdown`, `RadioButton` and
  `SegmentedButtons` restore their state by widget id.
- A screen whose `__init__` forgot `super().__init__()` says so, with the three
  lines that fix it, instead of `'Home' object has no attribute '_root'`. An
  ordinary missing attribute on a set-up screen still raises the plain
  `AttributeError('titel')`.
- A non-widget child names the real mistake: `Column(Label("a"), "text")` is a
  `TypeError` about a string inside a `Column`, with the widget to write
  instead, and no longer an `AttributeError` about `_parent` three frames
  later. Nested lists, `None` (usually a conditional expression) and a factory
  passed without parentheses each get their own sentence; a bad list inside a
  list keeps the older `children must be Widget instances` wording.
- `pymobile check` reports a handler written with parentheses
  (`on_press=self.on_tap()`, `on_click=...`) at its file, line and column:
  the call runs once while the tree is built, so the button did nothing when
  tapped and nothing said why. `lambda`, `partial` and plain method references
  are untouched.
- `pymobile doctor` measures free space where the SDK is installed
  (`PYMOBILE_SDK_HOME`, `~/.andro` by default) instead of the project folder,
  so a small home directory is reported before the download fails, and the
  hint names the variable that moves the install.
- A structural build writes `demo-0.1.0-debug.apk` and a native build keeps
  `demo-0.1.0.apk`. They used to share one name, so a quick structural build
  silently left a non-installable file where `pymobile install` looked for the
  APK, and the install failed with a signature error that never named the
  cause.
- A `target_sdk` newer than the platform `setup-sdk` installs (`android-35`)
  now warns during the build: the APK still compiles against 35, so the newer
  APIs are not available and the behaviour switches for it do not apply.

## [0.14.0] — 2026-11-11

### Added

- **Widgets:**
  - `QRCode(text, size=240, ecc="M", dark=..., light=..., quiet_zone=4)` draws a
    QR code from the pure-Python `segno` package. Install it with
    `pip install "pymobile-framework[qr]"` for desktop runs, and list
    `segno` in `pymobile.toml` `dependencies` to bundle it into the APK. The
    module size is a whole number of units so every edge lands on the pixel grid.
  - `TagInput(tags=(), max_tags=None, on_change=...)` is a text field whose
    entries become removable chips. It has `add_tag`, `remove_tag` and `clear_tags`.
  - `Countdown(seconds, on_finish=...)` shows `mm:ss` (or `h:mm:ss`) and counts
    down on a background timer. It has `start`, `stop`, `reset`, `remaining` and
    `running`.
  - `MarkdownText(text, font_size=16)` renders headings, paragraphs, bullet and
    numbered lists and fenced code blocks as native text. Inline styles keep
    their text but not their styling.
  - `SignaturePad(height=200, stroke_color, stroke_width, background, on_change=...)`
    is a touch drawing area with its own Android renderer,
    `SignaturePadRenderer`. It reports strokes as 0..1 coordinates after each
    stroke, and `clear()` erases the drawing.
- **Bluetooth widgets:**
  - `SignalStrength(rssi)` shows four bars and the value in dBm, with `set_rssi`.
  - `BatteryLevel(percent, charging=False)` shows a battery icon and its charge,
    with `set_level`.
  - `Radar(devices, range_m=10.0, size=240)` places devices on rings by estimated
    distance, with `set_devices`. It shows at most 12 devices.
  - `ConnectionStatus(state)` shows a coloured dot and a label for `disconnected`,
    `connecting`, `connected` or `error`, with `set_state`.
  - These widgets draw the values the app passes in. They do not scan for or
    connect to devices.
- **Permissions:** `Permission.BLUETOOTH`, `Permission.BLUETOOTH_ADMIN`,
  `Permission.BLUETOOTH_SCAN` and `Permission.BLUETOOTH_CONNECT`. The scan and
  connect permissions are runtime permissions on Android 12 and newer.
- **Documentation:** a section for each new widget under UI components, a
  Bluetooth permissions section under Permissions, and a Bluetooth limitation.
- **Tests:** 72 checks in `pymobile/tests/test_new_widgets.py` and
  `pymobile/tests/test_bluetooth_widgets.py`. They cover the QR matrix against
  `segno`, decoding with OpenCV when installed, the widget state, the callbacks
  and the permission flags.

### Changed

- The bundled Android `classes.dex` is rebuilt to include `SignaturePadRenderer`.
  `classes.sources.json` records the new source hashes.
- The Android renderer list in the native build includes `SignaturePadRenderer.java`.
- `pymobile` exports the new widgets from the package root.
- The version is in `pyproject.toml`, in `pymobile.__version__` and in the
  documentation.

### Fixed

- README statements that did not match the code or the measured builds. For
  example, `min=` on `ProgressBar`, `ProgressText` and `RatingBar` raises
  `TypeError`, and the APK size figures were measured again.
- Comments in `pymobile/core/config.py` that described the stdlib trimming
  sizes incorrectly.

### Known limitations

- The framework does not scan for or connect to Bluetooth devices yet. Bluetooth
  widgets show values the app provides, and the scanner in the test app is
  simulated.
- `SignaturePad` and the Bluetooth permission flow are tested by code and unit
  checks only. They still need a run on a physical device.
- `QRCode` may draw a few units smaller than the requested `size`.
- `Radar` distances are estimates from RSSI. Walls and bodies change them a lot,
  and the angles of devices carry no meaning.
- `MarkdownText` supports a subset of Markdown: no images, tables, nested lists or
  HTML.

## [0.13.1] — 2026-11-07

### Added

- Optional `GuiPreview(assets=...)` base directory for local Avatar photos;
  CLI GUI/dev previews use the project source directory.
- `JobHandle.wait(..., include_callbacks=True)` to explicitly wait for completion
  callback delivery without changing the default outcome-only wait.
- `Screen.enqueue_job()` binds completion callbacks to the current mount and
  cancels tracked work on unmount; stale callbacks stay suppressed after remount.
- Keyword-only `Checkbox(text=...)` with reactive label updates across previews
  and Android.
- Public root exports for `Bridge` and `StubBridge`, and registration-order
  snapshot iteration, `all()` and `items()` for `PluginRegistry`.

### Fixed

- Render circular Avatar photos with initials fallback on Android/PNG/web/Tk;
  use intrinsic avatar dimensions and wrap-content pill badges rather than
  stretching them across a Column. Keep Unicode-safe native fallback casing
  consistent during patches.
- Apply dynamic theme text/surface colours to native Spinner/AutoComplete
  adapters, shared button styling to pickers/Stepper, light/dark picker dialogs,
  and state-aware tint lists to switches, checks, radios, sliders and progress
  controls.
- Give Tk per-window themes, true Stack overlays with height remeasurement,
  clickable selected Chips/MultiSelect, selected RadioButtons, ProgressText bars
  and complete ListTile text.
- Patch Tk control values and disabled states without callback echoes or loss of
  unrelated input focus. Support progress/identity updates and focused explicit
  text changes; rebuild when styles or unsupported structural properties change
  rather than keeping stale options or handlers.
- Share DataTable column widths across all rows in Android and PNG; remeasure
  updates and rebuild on changed header structure.
- Implement Image `fill` and `none` alongside `contain`/`cover` in Android,
  web and PNG, including bounded clipping of unscaled PNG images.
- Keep Android bottom-navigation labels on one compact ellipsized line; apply
  the same measured single-line layout to PNG tabs.
- Show the active screen title and back-navigation indicator in PNG chrome;
  preserve explicit render_mockup title overrides and stop CLI PNG paths from
  replacing screen titles with the application name.
- Compute a shared WCAG black/white ON_PRIMARY for themes, Android/PNG/web and
  selected TabView/Calendar controls, retaining explicit overrides.
  Badge/text Avatar foreground defaults now follow their background contrast.
- Thin/truncate chart axis labels according to available space, reserve room
  outside signed bar extrema for value annotations, truncate long titles, and
  show an omitted-entry count in overflowing pie legends.
- Resolve web button/navigation colours through theme variables and visibly
  distinguish selected chips and segments. Badge/Avatar default backgrounds now
  follow the mounted App theme while explicit backgrounds remain unchanged.
- Embed bounded local image assets in authenticated web preview responses,
  restricting reads to the configured assets directory.
- Show web dialogs and bottom sheets in a phone-level modal layer, with backdrop
  dismissal, Escape, focus containment/restoration and redraw-safe inputs;
  respect divider tint, thickness and inset in either orientation.
- Add a one-dp ring around ColorPicker swatches without reducing their button
  hit targets, and compact Pagination buttons/centre gap labels.
- Include theme metadata in `StubBridge.last_tree`, use a visible divider in
  dark PNG previews, and honour explicit light/dark SURFACE colours in Android
  and PNG rather than forcing a white light surface.
- Scan local Python modules, not only the entrypoint, for invalid public imports
  during `pymobile check`, excluding generated/test/virtual-environment folders
  and symlinks.
- Preserve Android control fills/strokes and PNG button variants when only
  `Style.corner_radius` is supplied.
- Display translated Android navigation, segment and dropdown labels while
  retaining stable option values for events.
- Share Android Button, Chip, Badge and text Avatar styling between creation and
  updates; keep segment appearance consistent and handle RadioGroup before the
  generic container traversal.
- Fill Canvas polygons and support outlined rectangles across Android, SVG/web,
  Tk and PNG renderers.
- Correct inactive PNG segment fills/heights, chip text contrast and pill shape,
  and single-line input overflow, including after layout shrinkage.
- Overlay web Stack children in a shared grid cell while preserving tap
  attributes.
- Rebuild the bundled Android launcher and source-provenance manifest for these
  Java changes.

## [0.13.0] — 2026-11-05

### Added

- `App.run(widget)` wraps a retained widget tree in a screen; existing Screen
  subclasses remain supported.
- Built-in widgets accept `color` and `font_size` style shortcuts when those
  names are not already component-specific parameters.
- Container constructors accept sequences of children alongside individual
  widgets. `App.push()` can construct a Screen class with supplied arguments.
- `doctor` separates basic desktop-preview and native toolchain checks and
  suggests next steps without running the app or installing tools.
- New projects include an expanded README with preview, configuration and build
  instructions.

### Fixed

- CLI status messages and text previews no longer fail when redirected output
  uses a limited encoding, such as a Windows code page. Unsupported characters
  are escaped instead of being lost.
- `Theme.dark_from()` checks accent contrast against the generated surface and
  can lighten colours all the way to white. The default light muted text and
  dark primary colours have been adjusted for contrast on their surfaces.
- Apps retain their custom light theme when switching between light and dark;
  the dark counterpart is derived or can be supplied as `dark_theme`.
- Automatically flattening nested translation sections now logs at debug level
  rather than producing a warning. Strict `flatten=False` still warns about
  unreachable nested namespaces.

### Documentation

- Clarified that `ProgressText.label` is a prefix and the default format adds
  a percentage automatically.

## [0.12.0] — 2026-11-05

### Added

- **`Banner`** — an inline message with an `info`, `success`, `warning` or
  `error` look, an optional action button and an optional close button.
- **`Pagination`** — previous/next buttons and page numbers with `…` for skipped
  pages; `on_change(page)` reports the page.
- **`TreeView` and `TreeNode`** — a nested list that opens and closes its
  branches; `on_select(node)` reports taps on nodes without children.
- **`ColorPicker`** — a grid of colour swatches with a tick on the chosen one;
  `on_change(color)` reports the choice.

All four are built from existing widgets, so they need no Android-side change.

### Fixed

- **Storage read errors are retryable.** A store that could not be read
  (permissions, I/O) or a corrupt file that could not be moved aside no longer
  stays failed for the rest of the process: the next access tries again. Schema
  and migration failures are still sticky, so data is never served or rewritten
  after a rejected load.
- **Storage fails where it is opened.** `Storage(...)` loads the store in its
  constructor, so a newer schema or a failing migration raises there instead of
  at some later first access.
- **Unknown HTTP options name the real problem.** `get(url, retries=2)` raises a
  `TypeError` that says `retries` is set on `HttpClient(...)`, not per request;
  unknown options are rejected by the verb that received them.
- **`pymobile check` validates the icon.** A missing or unsupported `icon` is
  reported by `check`, with the same rules `build` applies.
- **Starter `form` template** sets `accessibility_label`, so `check-ui` no
  longer warns about it.

### Documentation

- README: environment variables and the SDK lookup order; a troubleshooting table
  for `build`; which HTTP options belong to `HttpClient(...)` and which to a request.

## [0.11.1] — 2026-11-01

### Fixed

- **Storage owners no longer overwrite each other.** Every `Storage` object
  that resolves to the same file now shares one in-process state under one
  lock, and `namespace=` is a view over it. Previously each object kept its
  own snapshot of the whole file, so whichever wrote last silently reverted
  the other namespaces' changes (a cache write could roll back the auth
  token). Within one process the state is shared; writes from another process
  are still detected by file stamp and logged, not merged.
- **A failed Storage load no longer fails open.** A file stamped with a newer
  schema version, a raising migration, or an unparsable body now blocks every
  following `get`/`set`/`update`/`delete`/`save` on that store with the same
  error, instead of quietly serving or rewriting the data it was meant to
  reject after the first exception was caught.
- **A new schema store initialises immediately.** `Storage(…,
  schema_version=…, migrations=…)` on a missing file applies the initial
  migrations *before* the first user write and stamps the version on disk at
  once; previously the stamp landed only at the next launch, and the
  then-due migration could overwrite what the first session had saved.
- **Invalid UTF-8 is quarantined like invalid JSON.** A store file that is not
  valid UTF-8 is moved to `<name>.corrupt-<timestamp>` with its bytes intact
  and the store starts empty, matching the existing parse-corruption
  recovery. A file that merely cannot be *read* (permissions, I/O error)
  remains a hard `ResourceError` and is never replaced by an empty store.
- **`Content-Type` charset parsing.** The `charset` parameter is matched
  case-insensitively (`CHARSET=iso-8859-1` is as valid as `charset=…`),
  tolerates quotes and spaces around `=`, and no longer raises `IndexError`
  out of `Response.text`.
- **Unknown charsets no longer leak `LookupError`.** A response naming a codec
  Python does not have is decoded as UTF-8 with replacement (logged once at
  construction) — live responses and HTTP-cache entries behave the same, and
  `text`/`json()` keep their "never raise on decoding" contract.
- **`Response.url` after a redirect to an error.** A 4xx/5xx at the end of a
  redirect chain reports the URL that actually answered (via
  `HTTPError.geturl()`), not the URL the request started from.
- **Slider maximum is reachable off the step grid.** `Slider(0, maximum=10,
  step=3)` accepts `10`, matching the "both inclusive" docstring,
  `RangeSlider` and the native renderer; interior values still snap to the
  nearest step.
- **DatePicker documentation matches the implementation.** The module
  docstring promised `ValueError` for out-of-range dates, but the behaviour —
  clamping them to `minimum`/`maximum` while malformed dates raise — is the
  intended, tested contract. The docs now say that.
- **SDK installer repairs every launcher.** `setup-sdk` makes all extensionless
  command-line-tools scripts executable — including `avdmanager`, which used
  to keep mode 644 and broke `pymobile emulator create` with "Permission
  denied" — both on a fresh extraction and against an existing cache.
- **Native `wake` event length.** The JNI `wake()` queued `"__wake__"` with a
  hardcoded length of 7 bytes, so the Python event loop's exact
  `kind == "__wake__"` match never fired and `dispatch()`/timer callbacks
  queued from background threads stayed stranded. The length now derives from
  `sizeof`, and both prebuilt bridges were rebuilt (the shipped ARM64 code
  carried the bug, `mov w3, #7`).
- **Prebuilt JNI bridges rebuilt for audio, clipboard, pickers, sharing and
  recording.** The shipped `libpymobile.so` files for arm64-v8a and x86_64
  exposed 15 of the 36 methods `pymobile_jni.c` declares, so `AudioPlayer`,
  `app.pick_file()`/`pick_image()`, `app.copy()`/`app.share()` and
  `AudioRecorder` failed at their constructors on wheel-only builds. Both
  binaries were rebuilt from the current source with NDK r27c and now expose
  all 36 methods, with the 16 KB page alignment kept.

### Changed

- **Audio completion watching.** `on_end` now works without `on_tick` (on the
  native bridge the position watcher *is* the end detector); the player's
  cached `duration` is refreshed while the platform prepares the file instead
  of keeping the first read's zero, which used to swallow the end-of-file
  callback; the watcher survives the `prepareAsync` window instead of stopping
  on the first "not playing" tick; and `on_end` fires exactly once per
  `play()` lifecycle. A source that never becomes playable stops being
  watched after a bounded prepare timeout, so no timer is leaked.

### Added

- **Audit regression tests.** `pymobile/tests/test_launcher_permissions_and_audio.py` pins
  each of the fixes above with a reproducer, and
  `pymobile/tests/test_prebuilt_bridge_api.py` compares the shipped bridge
  binaries against the `module_methods` table of `pymobile_jni.c`, failing CI
  when a prebuilt trails the source — the drift that hid the 21 missing
  native methods.

### Verification and limitations

- The full suite passed locally after these changes: **1,830 passed, 8
  skipped**; `ruff check` and `mypy` (strict) are clean. The rebuilt bridges
  were verified by ELF inspection: correct machine type per ABI, PT_LOAD
  segments aligned to 0x4000, all 36 method names present, and the wake
  length shown as `mov w3, #8` (arm64) where the previous binary had
  `mov w3, #7`. A locally built wheel was unpacked and audited the same way.
- These changes are not yet a published release; the package version remains
  `0.11.0` until a release is prepared. The `0.11.0` wheel already on PyPI
  still carries the Python 3.10 `tomllib` import problem (fixed in the source
  via the `tomli` fallback); publishing `0.11.1` is what closes it for
  wheel-only installs.

## [0.11.0] — 2026-10-31

### Added

- **Starter templates for `pymobile init`.** `-t basic|list|form` creates a
  counter, a list you add and delete rows in, or a text-input form.
  `init --list-templates` prints the choices. In a terminal, `init` without
  `-t` asks which template to use; scripts and CI never get a prompt and use
  `basic`.
- **`pymobile check`.** Validates `main.py` and `pymobile.toml` in one command
  and exits 1 on a problem, printing `file:line` and a hint. `build --native`
  runs the same check before the Android steps; `--no-check` skips it.
- **`pymobile schema`.** Prints the JSON Schema for `pymobile.toml` (`-o PATH`
  writes it to a file). `init` writes `pymobile.schema.json` and a `#:schema`
  line, so editors with TOML schema support check keys and values as you type.
  The schema covers every key of `pymobile.toml`; `main.py` is checked by the
  package's type hints.
- **Tab completion.** `pymobile completion bash|powershell` prints a completion
  script that calls the installed `pymobile`, so commands, options and choices
  stay current after an upgrade.
- **Python-only custom widgets.** `pymobile widget add TYPE --python` writes
  one Python file: a `Canvas` subclass that every renderer already draws. No
  Java renderer or `java/` overlay is needed. It cannot receive taps and its
  props are fixed when it is built; prop names `width`, `height`, `kwargs`,
  `style` and `self` are refused. Native views still need the Java renderer.

### Changed

- `pymobile widget add` without `--python` is unchanged: it still writes the
  Python widget and the Java renderer.
- The `README` documents the commands above in the CLI reference, under
  *Starter templates*, *Check before you build*, *Editor support* and
  *Python-only widgets*.

## [0.10.2] — 2026-10-29

### Added

- **Experimental pure-Python app dependencies (issue #1).** Declare
  `dependencies = ["requests==2.32.5"]` in `[app]` of `pymobile.toml` or use
  `[project].dependencies` in `pyproject.toml`. An explicit app-level list takes
  precedence. Builds install universal wheels and transitive dependencies for
  the embedded Android CPython 3.14, then bundle their modules, metadata and
  package data in the APK. Desktop startup validation uses the same installed
  packages. A project-local `.pymobile/dependencies/` cache avoids repeated
  installs; changed dependency files invalidate the APK build cache. Native
  extensions and platform-specific wheels are not supported.
- **`pymobile deps check`.** Checks whether the declared packages and their
  transitive dependencies can be downloaded as pure-Python universal wheels
  without installing them into the project. A failed resolution can also mean
  an index or network problem, not necessarily a native extension.
- **`pymobile logs`.** Reads recent adb logcat output for the configured app,
  filtering by its process ID; recovers the PID from an Android crash record
  when the app has exited. `--follow` streams a running app's logs, and
  `--device` and `--lines` narrow the selection. Requires a connected Android
  device and an SDK with adb.
- **`pymobile size`.** Reports compressed APK sizes by runtime, framework,
  app, resources and individual third-party distributions (from wheel `RECORD`
  metadata), including ZIP/signing overhead. Accepts an APK path and `--json`.
- **Community policies.** Added `docs/CODE_OF_CONDUCT.md`, `docs/SECURITY.md`
  and `docs/ACCESSIBILITY.md`, linked from the README.

### Changed

- **More actionable `pymobile doctor`.** In addition to existing project and
  toolchain checks, reports pip availability when dependencies are declared
  and available disk space. `--strict` returns a nonzero status when the SDK
  or project prerequisites are missing; the non-strict SDK advisory retains
  its previous behaviour. The project template and README document the new
  dependency and diagnostic commands.

### Verification and limitations

- Added dependency, configuration, cache, startup and diagnostic regression
  tests. The full suite passed locally (1,744 passed, 9 skipped), and a
  structural build with `requests` passed a desktop startup check. Native
  builds, log streaming and app imports on a physical Android device were
  **not** verified here because the Android SDK/device is unavailable.
- These are local, unreleased changes; no version bump or GitHub publication
  is implied. Device execution and native-extension support remain separate
  work.

## [0.10.1] — 2026-10-25

### Added

- **Startup validation for APK builds.** `build --native` runs trusted app
  startup on a desktop `StubBridge` in a child process, with temporary default
  framework storage and a 10-second timeout. A missing active screen, startup
  exception, premature process exit or timeout fails the build before packaging
  or cache reuse. `build --check-startup` enables the same check for structural
  builds; `build_apk(config, native=True)` and
  `BuildPipeline(config, native=True).run()` use the native default too.
- **Explicit startup-check bypass.** `--skip-startup-check` (Python API:
  `check_startup=False`) is available for independently tested Android-only
  startup. It prints an unverified-launch warning; the remaining AST scan is
  advisory, not proof that a screen will open. The check and skip flags are
  mutually exclusive. Executing startup is not a security sandbox or an Android
  device-compatibility test.
- **Theme selection for UI audits.** `check-ui --theme light|dark` rebuilds the
  app in the requested theme before auditing it. Without an override the
  current app theme, including a custom theme, supplies the default background.
- **`PermissionDeniedError`.** A clearer public name for permission denial;
  `PermissionError_` remains an alias of the same class, so existing imports and
  `except PermissionError_` clauses continue to work.
- **Bundled dex provenance.** `python -m pymobile.compiler.rebuild_dex` rebuilds
  the launcher using the SDK/JDK, without an NDK. `--check` verifies the recorded
  source and dex SHA-256 hashes without requiring the SDK. The accompanying
  `classes.sources.json` is included in distributions.

### Changed

- **Returning to a screen refreshes its structure.** `pop()` invalidates the
  revealed screen's cached tree before `on_show()`. The tree is rebuilt on root
  access or rendering, so save-and-back no longer requires
  `notify_data_changed()` merely to update the underlying list. A hook that
  calls `refresh()` does not cause an extra eager rebuild. Keep persistent state
  in the screen/model or explicitly owned widgets, not solely in temporary
  widgets created by `build()`.
- **Focused CLI and renderer modules.** CLI grammar, preview/watch/audit and
  device commands are separated behind compatible entry points. Mockup rendering
  separates colours, fonts, painting, measurement, widgets and window chrome.
  `ViewBuilder` delegates to dedicated container, control, input, list, gesture,
  style, overlay and update collaborators; wrapping layout lives in `FlowViews`.
  Size guards prevent the split files from growing back into the original
  monoliths.
- Newly split desktop-only CLI and mockup modules are excluded from Android
  Python assets. Native builds print a visible `--minimal-stdlib` size advisory
  when the full standard library is included; the compatible full-stdlib
  default is unchanged.

### Fixed

- **Windows dex provenance and startup timeouts.** Java source hashes normalise
  CRLF to LF for both checking and rebuilding; the dex hash stays byte-exact.
  Startup timeout cleanup terminates the Windows process tree (including venv
  redirector children) and reaps the child before removing temporary output.
- **Headless `dev`.** Fall back to text `watch` when Tk imports but cannot open
  a display, not only when Tk is missing. The fallback explains the display
  failure, stops the first GUI app, supplies valid watch defaults and remains
  usable until Ctrl+C. `dev --args` and `--set` use the shared navigation grammar.
- **Renderer IDs in the test driver.** Driver operations accept current
  generation-qualified IDs printed by `tree()` and `preview --ids`, while
  continuing to accept raw IDs. Stale IDs raise `WidgetNotFoundError` instead of
  acting on a similarly named widget on another screen.
- **Contrast on the default surface.** The audit starts with the app theme's
  background and inherits the nearest explicit widget/container background, so
  an explicit low-contrast text colour is no longer silently skipped merely
  because no ancestor declared a background. The audit remains heuristic.
- **Prebuilt renderer freshness.** Rebuilt the bundled `classes.dex` from the
  split Java sources, including `Container` support; removed the old missing-
  `Container` exemption from dex tests. Both source-built and prebuilt native
  packaging paths are covered by SDK-enabled regressions.
- Updated the repository name, lifecycle guidance, CLI reference and contributor
  instructions to match the implementation.

### Compatibility and verification notes

- These changes are not yet a published release; the package version remains
  `0.10.0` until a release is prepared.
- Native builds now execute trusted startup code even on a cache hit. Explicit
  file writes and network calls can still occur despite temporary default
  storage; review startup side effects before building.
- A successful desktop startup check, Java compilation and verified APK signature
  do not prove correct UI behaviour on Android. Device/emulator runtime testing
  and upstream publication remain separate release gates; neither is claimed
  by this changelog.

## [0.10.0] — 2026-10-25

### Added

**Drawing**

- **`Canvas`, `Line`, `Path`, `Shape`, `Rect`, `Circle`, `Polygon`.** Declarative
  vector drawing for the things a layout cannot express: a waveform, a progress
  ring, a sparkline. Elements serialise into the same primitives `Chart` and
  `Icon` already produced, so a drawing renders identically on Android, in the
  browser preview, in the Tk window, in the ASCII picture and in a golden PNG
  snapshot. `opacity` is folded into the alpha channel, so a 50 % stroke is
  really half transparent everywhere. Drawing a 40-sample waveform used to mean
  forty `Container` strips of differing width — one nested layout per sample.

**Files, audio and the system**

- **`app.pick_file(accept=…)`, `app.pick_files()`, `app.pick_image()`.** The
  system picker and the camera. The answer is a `PickedFile(path, name, size,
  mime)` pointing at a copy in the app's own cache, because a `content://` URI
  is unreadable the moment the activity goes away. `accept` takes a MIME type
  (`"audio/*"`), a comma-separated list, or an extension (`".wav"`). A cancelled
  picker returns `None` — never an exception.
- **`AudioPlayer` (`app.audio(...)`).** `play`, `pause`, `seek`, `position`,
  `duration`, `volume`, `loop`, and `on_tick`/`on_end` callbacks. Playback is
  prepared asynchronously and the position is published from the app's own
  timer, so `play()` returns at once and `on_tick` works on every Android
  version instead of only the newest one.
- **`AudioRecorder` (`app.recorder()`).** The microphone. It asks for
  `RECORD_AUDIO` first and raises a `PlatformError` naming the `pymobile.toml`
  line to add, instead of writing a zero-length file; `stop()` returns the same
  `PickedFile` a picker does, so recording and picking need one code path.
- **`app.copy()`, `app.clipboard()`.** The real clipboard. A "Copy" button used
  to show a snackbar saying "copied" without copying anything.
- **`app.share(text=…, url=…)`.** The system share sheet. The link is escaped
  (a space in a URL used to break it), travels as both the body text and the
  link stream — SMS and QR scanners read the body, messengers read the stream —
  and `False` comes back when nothing can share it, so a "Share" button can tell
  the truth.

**API design**

- **`Button(variant=…)`** — `primary`, `tonal`, `outlined`, `text`, `danger`,
  with `ButtonVariant.*` constants. One keyword instead of a `Style(...)` recipe
  per call site, and it means the same thing on Android, in the browser, in the
  mockup picture and in the ASCII picture. A typo names the ones that exist:
  `invalid variant 'primry'; expected one of primary, tonal, outlined, text,
  danger`.
- **Design tokens: `Space.*` and `TextScale.*`.** `Space.xs/sm/md/lg/xl`
  (4/8/12/16/24) and `TextScale.caption/body/title/headline` (12/14/22/28) as
  plain numbers, so `spacing=Space.md` and `font_size=TextScale.title` read as
  intent rather than as magic numbers.
- **`Theme.dark_from(light)`** derives a dark theme from a light one instead of
  two hand-maintained palettes that drift apart.
- **`Storage(path, namespace=…)`, `Storage.mutate(key, fn)`.** Two components
  of one app shared a single flat key space, so `Storage("cache").clear()` wiped
  the other one's data; keys are now scoped and `clear()` only touches its own
  namespace. Every write is atomic.
- **`schema_version` and `migrations` on `Storage`.** An upgrade runs the
  migrations it needs and stamps the file; a file *newer* than the code is left
  untouched and explained instead of being silently wiped.

**Tooling**

- **`pymobile dev`.** A GUI window with the running app that reloads whenever a
  source file changes, with a Tk-less fallback to `pymobile watch` for SSH.
- **`pymobile_png` fixture and `pymobile.testing.assert_png_snapshot`.**
  Golden-image snapshots next to the text ones. The text snapshot catches a
  layout change; this one catches a colour one — a button that turned grey, a
  chip that lost its background. Same file naming, same
  `--pymobile-update-snapshots` flag, same "CI does not invent goldens" rule,
  plus `tolerance`/`max_diff_ratio` for font differences and a `*.diff.png`
  written next to the golden file when a picture changes.
- **WCAG contrast checking in `check-ui`.** Every text widget is measured
  against the background it is actually drawn on (a `Style(color=…)` inside a
  `Card` is checked against the card, not against the screen) and reported when
  below AA: 4.5:1, or 3:1 for large text.

### Changed

- **An unknown keyword argument on a built-in widget is a `TypeError`**
  (`WidgetKeywordError`, also a `PyMobileError`), not a silent extension prop.
  The message names the keyword, lists the ones the widget takes and suggests
  the closest match or the right `Style(...)` attribute — `Label("hi",
  colr="red")` used to render a black label and say nothing. Custom widget
  types, subclasses of built-ins and `set_prop()` keep extension props.
- **`spacing` on `Card`, `Dialog`, `BottomSheet`, `Container` and `Stack`**, so
  a `Column` that existed only to hold a gap is gone. `Container` also gained a
  native Android branch: it used to draw `[Container: no native renderer]` on
  the phone while working in every preview.
- **Tappable containers.** `on_press`/`on_long_press` on `Container`, `Card`,
  `Row`, `Column`, `Stack` and `Dialog`, with `press()`/`long_press()` for tests
  and `Driver.press()`, wired through every front end.
- **`EdgeInsets.only()`**, with `leading`/`trailing`/`start`/`end` aliases and
  `horizontal`/`vertical` groups. `EdgeInsets.top(8)` used to raise
  `'member_descriptor' object is not callable`, because `top` is a dataclass
  field; it now raises a `TypeError` naming `EdgeInsets.only(top=8)`.
- **`Widget(extra={...})`** as the explicit spelling of an extension prop.
- **`output_dir` defaults to `apk/`, not `build/`.** `build/` is in nearly every
  `.gitignore`, so the APK people wanted to install was the one path Git would
  never show them. The new default is written by `pymobile init` too (the
  template, not the dataclass, decided the directory), `apk/**` is in the
  built-in exclude list, and a project that still has an APK in the old
  `build/` gets a warning naming the file instead of a build that looks like it
  produced nothing.
- **One Android SDK resolver.** `pymobile build`, the toolchain probe and the
  device commands each had their own idea of where the SDK was; they now share
  one lookup that honours `PYMOBILE_SDK_HOME` first and agrees with itself.
- **The mockup picture no longer lies about colour.** `Chip` ignored
  `Style(background=…)`, `Button` was painted the same grey whatever its intent,
  and the palette had no `ACCENT`/`SUCCESS`/`WARNING`/`ERROR` at all, so a
  themed chip and a danger button both came out colourless.
- **New native sources are part of the build.** `MediaServices.java` (pickers,
  players behind int handles, recorder) and the clipboard/share additions to
  `DeviceServices.java` are listed in the build's javac sources — a class left
  out of that list compiles fine on its own and is simply missing from the APK.

### Fixed

- **Two projects with a file of the same name no longer hide each other's
  screens.** `discover_screens()` imported project modules by bare name, and
  `sys.modules` caches by name, so the second project's `lazy_screens.py`
  resolved to the first one's module: `pymobile preview --screen ResultScreen`
  reported "no screen called 'ResultScreen'" for a class that plainly exists. A
  module already owned by another file is now imported under a path-derived
  alias.
- **`PickedFile` derives what the path already says.** `name` and `mime` are
  filled in from the path when a caller (or a stub bridge) does not pass them,
  so `PickedFile("/tmp/note.wav").mime` is `audio/x-wav` rather than `""`.
- **`Canvas` is declared for every renderer.** It is in the widget registry with
  the same capabilities as `Chart`, which is what keeps `App` from warning about
  an unknown type and keeps the browser/Tk previews from falling back to the
  `<Canvas>` placeholder.
- **The Android/JNI surface is checked in CI.** No compiler in CI sees
  `pymobile_jni.c`, `MediaServices.java` and `android.py` together (JNI headers
  and `android.jar` are not there), so a Python method with no C wrapper, or a C
  wrapper calling a Java method that does not exist, would only fail on a phone
  — as a silent no-op. A test now parses the three files and fails instead.

### Compatibility

- **Verified on CPython 3.16.0a1**, built from python.org: the full suite passes
  (1673 passed, 8 skipped — the same result as on 3.13), `ruff` and `mypy` are
  clean under it, and `pymobile init`, `preview`, `check-ui` and a structural
  `build` all work. Nothing needed changing for 3.16; the CI matrix now covers
  3.10–3.15, with a separate allowed-to-fail job on the 3.15/3.16 pre-releases
  so the next alpha cannot break the framework silently.
- The *phone* runtime is unchanged: the APK still bundles CPython 3.14, which
  is what the compiled runtime and the prebuilt `classes.dex` are built against.
- No public API was removed in this release.

## [0.9.6] — 2026-10-17

### Added

- **`data:changed` and `App.notify_data_changed()`.** Screens stacked below the
  visible one are rebuilt when the data they render changes, so saving in a
  form and popping back no longer reveals the list as it was when the form was
  opened. `rebuild_current=True` refreshes the visible screen too.
- **`Screen.rebuild()` and `Widget.detach()`.** Rebuild a tree that no frame
  owns (a tab or panel in a shell) and move a single widget deliberately,
  instead of relying on the fact that only `refresh()` used to detach parents.
- **Preview renderers for custom widgets.** `register_preview_renderer(type,
  "ascii" | "web" | "gui", draw)` teaches the desktop previews to draw a custom
  type; without it they show `<BoxBadge>`. `preview_renderer(s)()` and
  `unregister_preview_renderer()` complete the API.
- **`--tab NAME` and the `@Name` route step.** Select a bottom-navigation tab
  by label or value; `BottomNavigation.labels` exposes the visible labels and
  `Driver.tab()` does the same from tests. Tabs needed no id for any of it.
- **Web preview access options.** `--token`, `--no-token`, `--allow-origin`
  (repeatable) and `--embed`, mirrored by `WebPreview(token=…,
  require_token=…, allow_origins=…, frame_options=…)`, make a proxied or
  embedded preview reachable on purpose. Defaults are unchanged: an exposed
  preview still requires its token and refuses foreign origins.
- **`ModelStore.update()` and `ModelStore.edit()`.** The documented way to
  persist a snapshot returned by `get()`/`all()`.

### Changed

- **Nested catalogues are expanded at load time.** A JSON file written as
  sections now yields dotted keys (`{"stats": {"balance": …}}` →
  `"stats.balance"`), with a note naming what was flattened. `flatten=False`
  keeps the strict flat reading.
- **A missing translation renders as `⟦key⟧`** instead of the bare key, so an
  untranslated string is visibly a placeholder. `translations.missing = "key"`
  restores the old output; `"empty"` and a `"{key}"` template also work.
- **`Expanded()` and `Flexible()` accept no child**, becoming a flexible gap.

### Fixed

- **`optimize = true` works off a 3.14 host.** Bytecode is compiled by a
  matching interpreter found as `python3.14` or through `PYMOBILE_PYTHON`;
  the warning that sources are shipped instead now names both.
- **javac failures for a project `java/` overlay** are reported as a framework
  message plus a hint with one diagnostic per line, relative paths and the most
  likely cause, instead of a raw compiler dump.
- **`java/` overlay sources are no longer reported as unpackaged assets.**
- **`EmptyState` and other icon-bearing widgets draw a glyph** (`ⓘ`, `🔍`, …)
  in the ASCII preview instead of `[icon:info]`.
- **`--screen` discovers screens in modules the entry point never imported.**
  Project modules defining a `…Screen` class are imported once before the
  lookup is declared failed; the entry point itself is never re-imported.

## [0.9.5] — 2026-10-10

### Added

- **Typed model persistence.** The optional `ModelStore` adapts dataclasses to
  JSON records in `App.storage`, provides typed CRUD, and supports explicit,
  atomic schema migration steps without adding a database dependency.
- **UI audit command.** `pymobile check-ui` warns about unnamed controls/images,
  explicitly undersized touch targets and likely overflow at a chosen narrow
  screen width. `Widget.accessibility_label` is passed to Android and the web
  preview; images can be marked `decorative=True`.
- **Domain errors on form fields.** `Form.set_errors()` maps keyed errors back
  to matching `FormField`s and rejects unknown names.
- **README API coverage.** Added direct reference notes for `__version__`,
  `default_storage_path()`, `ProjectConfig`/`load_config`, `Scheduler`,
  `PermissionManager`, `HttpFuture`, `Event` and `Response`.

### Changed

- **English-only documentation.** Replaced non-English text in Markdown examples
  and historical notes while retaining the documented locale identifiers.
- **Localized date recipe.** The README now shows `format_date(..., "full")`
  with a weekday in an English locale.
- **Removed the Plant Tracker example project.** The API guidance stays in the
  README; the source distribution no longer includes an `examples/` tree.

### Fixed

- **Strict type-checking failures in the new APIs.** Normalize optional
  serialized `props` and `style` values to mappings in the UI audit and remove
  a redundant `ModelStore` cast. Both modules pass the strict `mypy`
  configuration without suppressing errors or weakening CI checks.

## [0.9.4] — 2026-10-08

### Added

- **Secret files are excluded from APKs by default.** The default exclusion
  list now covers `.env*`, `*.jks`, `*.keystore`, `*.pem`, `*.key`, `id_rsa*`,
  `secrets/**`, `secrets.json`, `credentials*.json`, `.github/**`, `.idea/**`
  and `.vscode/**`. The build pass additionally scans the project tree for
  secret-looking files and emits a loud warning naming each one that would
  still end up in the APK.
- **Value–label pairs for selection widgets.** `Dropdown`, `SegmentedButtons`
  and `BottomNavigation` accept entries as `(value, label)` tuples, giving a
  stable programmatic value together with a localisable display label. This
  fixes a class of bugs where switching the active language rewrote the
  previously selected option and broke `on_select` lookups.
- **Decimal comma in the `number` validator.** The numeric validator (and the
  `min`/`max`/`between` rules) now accept `89,90` the same way as `89.90`,
  matching European/Ukrainian decimal notation common when entering prices.

### Changed

- **Strict type checking in `ProjectConfig`.** Before range/list validation,
  the config is type-checked end to end. A string where a list is expected
  (`permissions`, `exclude`, `abis`, `asset_suffixes`), a string where a
  boolean is expected (`allow_backup`, `optimize`, `strip_debug`, `no_ssl`,
  `minimal_stdlib`, `exclude_only`), a string where an integer is expected
  (`min_sdk`, `version_code`), or a string where a path is expected
  (`source_dir`, `output_dir`) now raises a `ConfigError` naming the field
  and showing the correct TOML syntax (for example,
  `permissions = ["android.permission.INTERNET"]` or `allow_backup = false`
  without quotes). Permissions are normalised at load time
  (`"INTERNET"` → `"android.permission.INTERNET"`), so `info --json` reports
  the same fully-qualified names that end up in the Android manifest.
- **Python syntax is checked before building.** A new `syntax` pipeline stage
  runs `ast.parse()` over every `.py` file being packaged; a syntax error
  fails the build immediately with file name, line number and source excerpt,
  rather than producing an "installable" APK that crashes on launch.
- **Web preview works behind TLS proxies.** The `Origin` check no longer
  hard-requires the `http://` scheme; `https://` is accepted and the
  `X-Forwarded-Host`/`X-Forwarded-Proto` headers are honoured. This restores
  operation over SSH tunnels, Cloudflare Tunnels, corporate portals and
  container setups where a TLS terminator sits in front of the internal HTTP
  server.
- **`Driver.change()` is no longer silent on non-valued widgets.** Calling
  `driver.change("start", "yes")` on a `Button` (or any widget that has no
  value) now raises `PyMobileError` "is a Button, which takes no value; use
  press()" — symmetric to the existing `press()` check that already rejected
  text inputs.
- **README corrections.** The note claiming `run --web` listened on all
  interfaces by default has been corrected: the default is `--host 127.0.0.1`
  (loopback), and `--host 0.0.0.0` is the explicit opt-in for network access.
  The "Known issues" section no longer claims that there are zero open
  problems.

### Fixed

- A string value passed to list-typed configuration fields such as
  `permissions` or `exclude` no longer silently iterates its characters:
  `permissions = "android.permission.INTERNET"` no longer produces a manifest
  of one-letter permissions, and `exclude = "secrets/**"` no longer excludes
  every file in the project because `*` matches any character.
- String booleans such as `allow_backup = "no"` (quoted, which makes them
  truthy strings in TOML) no longer silently enable the feature; they now
  raise a clear error pointing at `false` without quotes.
- Bad scalar types (`min_sdk`, `version_code`, `source_dir`, `output_dir`,
  the `--size` CLI flag) now produce an error naming the offending field
  instead of a raw `TypeError` labelled "unexpected error".
- Syntax-broken Python sources no longer result in a zero-exit APK that
  cannot launch on device; the build stops on the offending file and line.
- Under pytest (or whenever a test runner is detected), `App(...)` without an
  explicit `storage_path` automatically sandboxes persistent storage under
  `$TMPDIR/pymobile-test/` and emits a warning, so tests never clobber real
  app data under `~/.pymobile/`. Runtime apps keep the existing default.
- `self.app` remains valid until the outermost event handler returns, so
  code like `self.app.pop(); do(self.app.theme)` inside a button tap no
  longer raises "screen is no longer on the stack" mid-handler.
- `translations.load(Path(...))` now raises a `TypeError` pointing at
  `load_file()`/`load_dir()` rather than a raw `AttributeError`.
- A translation file whose name does not look like a BCP-47 language tag
  (e.g. `messages.json`, `strings.json`, `i18n.json`) passed to `load_file`
  now emits a warning once, instead of silently registering a catalog under
  that bogus tag and making every `t()` lookup miss.
- JSON translation catalogs saved with a UTF-8 BOM (typical of Windows
  Notepad/PowerShell) are now read transparently via `utf-8-sig`, removing
  the `ValueError: Unexpected UTF-8 BOM`.
- The false-positive warning "files under … were NOT packaged: .tag" no
  longer appears: the source collector and the packaging reporter now share
  one list of directories to always ignore (`.pytest_cache`, `.mypy_cache`,
  `.ruff_cache`, `node_modules`, etc.).
- `zipfile.extractall` in the SDK installer has been replaced with a safe
  helper that rejects entries that escape the extraction root via `..`,
  absolute paths or Windows-style paths, matching the `filter="data"`
  treatment already applied to tar archives.
- Unknown screen names passed to `--navigate "Meniu.start"` now suggest
  "Did you mean the screen 'Menu'?" rather than only suggesting widgets, and
  the hint tail wraps at 80 columns.
- Widget labels for `Dropdown`, `SegmentedButtons` and `BottomNavigation`
  render translated labels (not internal values) consistently across the Tk
  preview, the ASCII mockup, the web preview and the bottom navigation bar.
- Permissions reported by `pymobile info --json` are now normalised the same
  way as the Android manifest list, so both outputs agree.
- **Source distribution (`pip install` from sdist).** Four JNI UTF-8 tests
  always failed with `FileNotFoundError` after a `pip install` from the
  source distribution because two C helper files in `pymobile/tests/jni/`
  (`harness_template.c`, `harness_suffix.c`) were not included by
  `MANIFEST.in`. `MANIFEST.in` now includes those files recursively, plus
  `LICENSE` and `README.md` so the sdist is fully self-contained. All tests
  now pass from a fresh `pip install` of the sdist.

## [0.9.3] — 2026-10-04

### Added

- **Project-local native widgets.** `pymobile widget add TYPE -p title -p value:int`
  scaffolds a registered Python widget and its Java renderer under the project.
  The renderer contract and convention-based registry let applications add
  Android views without editing the installed PyMobile package or the shared
  `ViewBuilder.java`. Native builds compile the project's `java/` overlay and
  verify custom renderers are present in the resulting DEX; a broken overlay
  is a build error rather than a silent fallback.
- **Android UI motion.** `App` supports `fade`, `slide`, `scale` and `none`
  screen transitions with a configurable duration. Widgets can opt in to
  fade/scale visibility animation; `ExpansionPanel` uses it by default. The
  desktop/ASCII mockups continue to show the final state without pretending to
  reproduce native animation.
- **Optional emulator and install workflow.** Running
  `pymobile setup-sdk --with-emulator` installs the x86_64 emulator and system
  image in addition to the minimal SDK; `pymobile emulator start` creates the
  default AVD if needed, and `pymobile install` installs an APK through `adb`.
  The ordinary SDK setup includes platform-tools/`adb` without the
  multi-gigabyte emulator.

### Changed

- **Native Java is rebuilt by default.** A regular native build compiles the
  framework Java sources and any project overlay, so Java-side fixes reach the
  APK without setting an opt-in environment variable. Set
  `PYMOBILE_BUILD_JAVA=0` to select the packaged fallback DEX when there is no
  project overlay. The x86_64 JNI bridge remains prebuilt, so an NDK is not
  required for that ABI; the SDK/JDK are still required for APK compilation.
  Java sources and build mode participate in the build cache fingerprint. If a
  framework Java build fails, the existing packaged-Dex fallback still warns
  and continues; a failed project overlay remains a hard error.
- **More direct widget and validation APIs.** `List` reports an actionable
  error when `item_count` is not an integer and documents the `item_count` plus
  `builder(index)` pattern. `FormField` requires its field name as the first
  positional argument, and `FormField.validate()` / `Form.validate()` return a
  boolean; validation messages remain available via `error` / `errors`. Rules
  with arguments use one-key mappings such as `{"min_length": 3}`; old colon
  syntax now gives a clear migration error.
- **Formatters use `language=` consistently.** The `format_*` helpers accept
  `language=` as their canonical keyword; `locale=` remains a deprecated
  compatibility alias for this release.

### Fixed

- **`App.name` no longer loses to `pymobile.toml` in titles.** Desktop previews
  use the application's name. A literal entry-point call such as
  `App("Notes")` supplies the Android manifest/launcher label, and the running
  activity and Recents task receive the runtime `App.name`. A dynamically
  computed title still uses the project name as the install-time manifest
  fallback, then updates the running task at render time.
- **Device setup and installation paths are more reliable.** SDK setup expands
  `~` in custom install paths; `pymobile install` resolves relative APK paths
  from the current directory or project root and reports `adb` failures;
  emulator listing checks its exit status. The post-build hint now points to
  `pymobile install` instead of requiring a hand-written `adb install` command.
- Android string resources now escape apostrophes as XML entities, and
  one-frame navigation metadata is kept out of ordinary render events and is
  not replayed as an animation after a configuration change.

### Tests

- Added regression coverage for app titles, Android transition/visibility
  metadata, project-local renderer generation/compilation/cache invalidation,
  emulator/install CLI behavior, and the device-free development path.

## [0.9.2] — 2026-10-03

### Fixed

- **Cyrillic names mixed with digits broke the scaffold.** `slugify()` stripped
  everything outside `a-z0-9` first and returned early when anything was left,
  so a non-Latin project name followed by `2` collapsed to `2` before
  transliteration ran. It now transliterates first and strips afterwards, so
  the readable Latin slug is retained.
- **Digit-leading names produced an invalid Android package.** `default_package()`
  used `org.pymobile.2048` for a project named `2048` (and `org.pymobile.123app`
  for `123 App`); the first build after `pymobile init` then died with
  `ConfigError: Invalid package name`, because a package segment must start with
  a letter. A slug that would start with a digit now gets an `app` prefix
  (`2048` → `org.pymobile.app2048`).
- **Cyrillic U+0439 transliterated incorrectly.** NFKD normalization split the
  character into U+0438 plus the combining breve U+0306 before the transliteration
  table could apply the whole-character mapping. Transliteration now processes
  the source character first and produces the expected Latin output.
- **`pymobile init && pymobile build` warned about files `exclude` already
  covered.** `_warn_about_ignored_assets()` never consulted the project's
  `exclude` patterns (only a hard-coded list of directory names) and compared
  suffixes against the files that happened to be packaged instead of the
  allowed set — so a fresh project warned about its own `README.md`, and adding
  `*.md` to `exclude` did not silence it. Excluded files are now skipped through
  the collector's gitignore-style matcher, and the warning is raised only for
  extensions outside `DEFAULT_ASSET_SUFFIXES | asset_suffixes`.
- **APK file names reduced to bare digits.** A non-Latin project name with a
  trailing number could be stripped to `2` under the ASCII filter, producing
  `2-0.1.0.apk`. `apk_name` now falls back to the last package segment whenever
  the sanitized name contains no Latin letter, producing a stable, readable
  file name.
- **The scaffolded `main.py` disagreed with the README quick start.** The
  template's `on_tap` used `self.counter.set_text(...)` while the documentation
  shows `self.counter.text = ...`; the template now uses the property, so the
  first app created with `pymobile init` matches the README line for line.

### Changed

- Markdown files are excluded from the APK by default: `*.md` joined
  `DEFAULT_EXCLUDE` and the scaffolded `pymobile.toml`, so a fresh project builds
  with zero warnings (a README is documentation, not app data).
- The alpha banner in `README.md` now says 0.9.x instead of the stale 0.8.x, and
  the `#WAT-03` row ("`pymobile watch` ignores saves on some tmpfs and overlayfs
  mounts") was removed from Known issues — the watcher already catches those
  saves through content-hash change detection.

### Added

- Regression tests for all of the above: Cyrillic-plus-digit slugs, digit-leading
  packages, digit-residue APK names, warning-free builds of scaffolded projects,
  and `exclude` patterns silencing the "not packaged" warning
  (`test_compiler.py`, `test_config.py`, `test_cache_assets_and_launcher.py`).

## [0.9.1] — 2026-10-03

### Security

- **The web preview trusted the network.** `pymobile run --web` bound `0.0.0.0`
  with no authentication, no route check and no body limit: anyone on the same
  Wi-Fi could read the screen and post events into the running app. It now
  binds `127.0.0.1`; exposure is an explicit `--host` opt-in that also prints a
  warning. Every request needs a per-session token (`?t=…` in the printed URL,
  or the `X-PMB-Token` header), only `/`, `/state` and `/event` are routed,
  `POST /event` requires `application/json` and at most 64 KiB, unknown writes
  answer 403/404/413/415, and the responses carry `X-Frame-Options: DENY`.
- **`X-API-Key` (and every other credential header) was forwarded across
  origins** when a response redirected elsewhere. Credentials are now dropped
  whenever the origin changes, and may only be sent to hosts listed in the new
  `forward_credentials_hosts`; extra header names can be named through
  `credential_headers=`, and a bare string there is a `TypeError` instead of a
  silently misread iterable of characters.
- **Signing passwords no longer appear in the process list.** `apksigner` is
  invoked with `--ks-pass env:…` / `--key-pass env:…` instead of literal
  arguments, and a release keystore without a password is a hard error rather
  than a silent fallback to the debug key.

### Fixed — build and packaging

- **A cache hit could package the wrong build.** The fingerprint did not
  mention the signing identity, so a release build could be handed the APK of
  the debug build it was built over — and the other way round. The fingerprint
  now covers the build mode, the signer (`<keystore>:<alias>:<sha256>`), the
  framework inputs and the configuration digest; the cache entry records the
  mode and signer it belongs to and is only reused when they match the request.
  No password ever reaches the cache file.
- **`BuildResult.native` was `False` for artifacts that came from the cache**,
  so a native build reused from the cache was reported as a structural
  preview. The cache now stores that flag along with the entry.
- **A custom entry point disagreed with the packaged launcher.** `MainActivity`
  and the JNI runner hard-coded `main.py` while the builder packaged whatever
  `entrypoint` said, and `--optimize` (bytecode) made it worse. The single
  source of truth is now `assets/pymobile.properties` (`entrypoint`,
  `entrypoint_type=py|pyc`), which the launcher reads; the JNI runner falls
  back to the `.pyc`, and paths are passed as arguments rather than spliced
  into code. An older launcher dex without those bytes gets a generated shim
  instead of a hard-coded name.
- **The prebuilt bridges were linked for 4 KB pages** (`p_align = 0x1000`),
  which Android 15+ refuses to map. Both `libpymobile.so` were rebuilt with
  `-Wl,-z,max-page-size=16384` (PT_LOAD aligned to `0x4000`); the build checks
  it with `_check_page_alignment()`, and `zipalign` now uses `-p 4 -P 16` on
  build-tools 35+ with an `-f 16384` fallback below that.
- **Reinstalling a new build with the same `versionCode` kept the old Python
  code.** Android will reinstall over an equal version code without touching
  the app's data, so `assets/app/main.py` from the previous build stayed in
  place. `pymobile.properties` now carries `payload=<fingerprint>` and the
  runtime stamps the extracted payload with `<versionCode>-<payload>`, so a
  changed payload is re-extracted even when the version code is not bumped.
- **The bundled launcher icon was not part of the build fingerprint**, so
  replacing it changed nothing in the cache key: a project without its own icon
  could keep an "up to date" APK still carrying the old icon. The default icon
  is now a framework input like the dex and the bridge.
- **Assets could disappear silently.** The packaged extension set is fixed in
  the collector, so an app reading `assets/data.csv` shipped an APK without the
  file and only found out on the device. `asset_suffixes = [".csv", …]` extends
  the set, and the build warns about the extensions it left out.
- **`JAVA_HOME` pointing at a macOS JDK bundle was rejected**, because the JDK
  lives in `Contents/Home`. One `normalise_java_home()` now serves `JAVA_HOME`,
  bundled distributions, the `~/.android` discovery and `which javac`, and
  requires a real `bin/javac`.

### Fixed — application lifecycle and UI

- **An event from the previous screen ran a destructive action on the new
  one.** Each rendered tree now carries the generation of the screen it was
  built from and wire ids are `"<generation>:<id>"`, so late taps are dropped
  instead of being applied to whatever widget now owns that id. The public
  `id` in `Screen.to_dict()` stays unqualified.
- **A `disabled` text field accepted changes.** Both `TextInput` and
  `MultiLineTextInput` (and with them the search field) took text from the
  desktop backend and the web preview while disabled. The gate now lives in
  `_ui_set_value()` and drops interactive events for disabled widgets in the
  dispatcher; assigning `value` from Python still works, which is how a
  program updates a read-only field.
- **A reused plain subtree stopped reacting after `refresh()`**: the rebuilt
  tree linked its own containers but the adopted branch kept its old parents.
  `Screen._adopt()` restores the links from the structure.
- **An exception in a user hook aborted the rest of the cleanup.** A raising
  `on_unmount` left later screens undisposed; `dispose()`/`discard()` now run
  under `try`/`finally` and every screen is processed.
- **Duplicate explicit ids were only caught on the first build.** Adding a
  widget with an id that already exists (from a rebuild, a dialog, a reused
  container) silently produced two owners. `Container.add()` now runs
  `_check_new_ids()` and raises `PyMobileError`, leaving the tree untouched.
- **`activate_all` remembered only the most recently registered app**; it is
  now a `dict[str, WeakSet[App]]`, so plugin hot-reloads reach every live app
  without keeping dead ones alive.
- **`stop()` before the first `run()` skipped `jobs.shutdown()`**, leaving the
  executor's threads behind.
- **Leaving the event loop did not finish the `App`**: `running` stayed `True`,
  so a later `stop()` was a no-op. `App` tracks `_stopped` and always runs
  `stop()` in `finally`.

### Fixed — HTTP, storage and jobs

- **`HttpClient(cache=Storage(...))` built a second `Storage` over the same
  file**, so settings and cache overwrote each other. `HttpCache(storage=…)`
  now reuses the instance, and passing `path` *and* `storage` raises
  `ValueError`.
- **`transaction()` did not roll the disk back** when the body called `save()`:
  the write went out immediately and survived the rollback. Saves inside a
  transaction are deferred to the commit.
- **`Storage.set()` left the value in memory when the disk write failed**,
  serving a value that would vanish on restart; the in-memory copy is now
  rolled back too.
- **A cached response lost its charset**: a `iso-8859-1` page came back as
  UTF-8 garbage. The encoding travels with the cached entry.
- **`cancel()` did not stop a callback that was already queued for delivery**:
  `HttpFuture` and `JobHandle` re-check cancellation when the callback runs.
- **`then()` handled an exception differently before and after completion**
  (raised vs logged). One policy now: the failure is logged and reported
  through the future, never thrown into an unrelated caller.
- **Duplicate named repeating jobs lost their tracking**, so they could not be
  cancelled any more. `JobManager._track()` keeps one live job per name and
  cancels the previous one with a warning.
- **`--no-ssl` broke even offline apps**: `core/net/http.py` imported `ssl` at
  module import, so a build without OpenSSL raised before doing anything.
  The import is lazy, `NetworkError` points at the flag, and the APK ships
  without `libssl`/`libcrypto` while the CA bundle is written to
  `assets/python/etc/ssl/cert.pem` for the parts that do need TLS.

### Fixed — Android runtime and JNI

- **Modified UTF-8 came in as mojibake or crashed.** `GetStringUTFChars`
  returns Modified UTF-8, which is not Unicode and breaks on emoji, Lone
  surrogates and embedded NUL: the Python side saw `UnicodeDecodeError`. The
  bridge now converts UTF-16 ↔ UTF-8 itself (`jstring_to_utf8` /
  `utf8_to_jstring`, invalid sequences become U+FFFD) in both directions, the
  event queue carries byte lengths and `Py_BuildValue("(s#s#s#)")` passes them
  to Python, so a string may contain NUL.
- **A startup error was reported as success.** A failing entry point returned
  0 from the JNI runner, so the process looked healthy and the user saw an
  empty screen with no error. `run_entry_point()` keeps the code of
  `SystemExit`, turns any other exception into exit code 1 with a traceback in
  logcat, and `MainActivity` shows an error placeholder instead of the empty
  first screen.
- **`started = True` survived a failed runtime preparation**, so a retry after
  a failed extraction or import did nothing. `PythonRuntime` is a state
  machine (`IDLE`/`PREPARING`/`RUNNING`/`FAILED`) that can be retried after a
  recoverable failure.
- **`py_next_event` could report "no more events" on a spurious wake**: the
  condition wait was wrapped in `if`, not `while`, so a wake-up without a
  queued event ended the loop. It is a predicate loop now, and `ETIMEDOUT`
  exits cleanly instead of being ignored. (S-1)
- **The native event queue was unbounded.** A busy UI thread could grow the
  queue without limit; `MAX_PENDING_EVENTS` (1024) now drops the oldest event
  and logs it, so the UI thread never blocks on a stuck consumer. (S-2)

### Fixed — documentation

- The README counter example reset its state inside `build()`, which the
  framework itself calls on every refresh — the counter went back to zero.
  State lives in `__init__` and `build()` only reads it.
- The README suggested mutating a `Style` in place, which is a frozen
  dataclass and raises `FrozenInstanceError`; the example now uses
  `dataclasses.replace()`.

### Added

- `asset_suffixes` in `pymobile.toml` — extra file extensions to package, with a warning that names the extensions that were skipped.
- `pymobile run --web --host HOST` — explicit opt-in for exposing the preview
  beyond loopback, with a warning and a session token.
- `WebPreview(host=…, port=…, token=…)`, `HttpClient(credential_headers=…,
  forward_credentials_hosts=…)`, and one `Storage` that an `HttpCache` can
  share instead of keeping a second copy of the same file.
- Regression tests: `pymobile/tests/test_cache_assets_and_launcher.py` (disabled
  inputs, cache identity, build metadata, asset suffixes, launcher and JNI
  sources, shipped artifacts, web-preview security, JDK discovery) and
  `pymobile/tests/test_jni_utf8.py`, a host harness that compiles the real
  bridge and checks emoji, Cyrillic, combining marks and U+0000 both ways.

### Changed

- **The default launcher icon is the PyMobile mark** (an indigo gradient, a
  phone glyph with a `>_` prompt and the wordmark) instead of the stock Android
  robot. It is still only the fallback: `icon = "assets/icon.png"` in
  `pymobile.toml` overrides it, and `pymobile build --icon logo.png` per run.
- `App.stop()` is now idempotent and always runs after the loop;
  `BuildResult.native` describes the artifact rather than the code path;
  `Screen.to_dict()` keeps the public ids it documented.
- The single build cache file stores metadata (mode, signer, icon, payload)
  alongside the fingerprint, so a cached rebuild cannot pick the wrong key or
  the wrong icon.
- `pymobile.properties` inside the APK gained `payload=…` next to
  `entrypoint`, `entrypoint_type` and `optimize`.
- `zipalign` is called with `-P 16` where the build tools understand it and
  with the `16384` alignment argument otherwise; the fallback is silent apart
  from a debug log.
- A release build that names a keystore but no password now raises
  `PyMobileError` instead of quietly signing with the debug key; the
  per-app debug keystore keeps living in
  `~/.pymobile/keystores/<package>-debug.jks` (`PYMOBILE_KEYSTORE_DIR` moves
  it, which is what CI wants).

## [0.9.0] — 2026-10-01

### Added

- **Extended components**: `Card`, `FormField`/`Form`, `TabView` (`Tabs`),
  `ExpansionPanel`/`Accordion`, `EmptyState`, `Skeleton`, `MultiSelect`,
  `Calendar`, `DateRangePicker` and `Carousel` — compositions of existing
  widget types, usable on every renderer without Java changes.
- **Native types** `Icon`, `IconButton`, `FloatingActionButton`, `AutoComplete`,
  `RangeSlider`, `PageView` and the `BarChart` / `LineChart` / `PieChart` family
  (serialised as `Chart`): `AdvancedViews.java` plus branches in `ViewBuilder.java`,
  a rebuilt prebuilt `classes.dex`, and browser, Tk, mockup and text renderers.
- `FormField`/`Form` reuse the existing `Validator` and its message overrides.

### Fixed

- **`RatingBar` on a phone**: with many stars (a 10-star bar) tapping the 8th
  star painted part of the 9th. `android.widget.RatingBar` tiles fixed-size
  star bitmaps while its filled area follows the view's width, so a bar that was
  stretched by a `Column` or wider than the screen drew the two out of step. It
  is now a hand-drawn `StarView` (`AdvancedViews.java`) whose star size, drawing
  and touch handling share one calculation, and it is no longer stretched across
  a `Column`. The same change fixes the old patch path, which detached the
  change listener after the first Python-side update so later taps were lost.
- `RatingBar` in the Tk preview shows empty stars too, is clickable and updates
  in place; the PNG mockup shrinks the stars to fit the width instead of running
  off the screen.

### Changed

- The mockup honours an explicit `min_width` on buttons (it always forced 88 dp).
- Composite widgets that set `_gates_events` block events for descendants while
  they are disabled; ordinary containers behave as before.

P.S. Today is the Python 3.15 release

## [0.8.4] — 2026-09-30

### Fixed

- **`preview --png --theme dark`** now builds the tree *in* that theme:
  `cmd_preview()` calls `App.set_theme()` once the entry point has created the
  app, before `--navigate` and before `bridge.last_tree` is read. Previously the
  theme reached only `render_mockup()`, so a `build()` that follows the
  documented `self.app.theme["SURFACE"]` produced light cards and the mockup
  painted the dark palette over them — white-on-light-grey, unreadable.
- **`WebPreview`** publishes the chrome colours in every `/state` payload and
  the page writes them back as CSS custom properties, so
  `App.set_theme("dark")` recoulours the phone frame and the page background on
  the next poll instead of waiting for a browser reload. The initial page is
  unchanged (the rules read the same variables it defines).
- **`DatePicker.set_value()` and `TimePicker.set_value()`** no longer fire
  `on_change` while a tree is being built — they were the last two components
  missing the `in_build_scope()` guard. `RadioGroup.select()` and
  `BottomNavigation.select()` had the same gap and got the guard too.
- **`pymobile init`** writes a `main.py` that creates its widgets inside
  `build()` (state still lives in `__init__`), matching *Updating the screen*;
  the `optimize` row of the configuration reference no longer claims the
  template ships `optimize = true` when it ships `optimize = false`.

## [0.8.3] — 2026-09-30

### Added

- **`Wrap`** — a flow layout: children side by side at their natural size, a
  new line when the row is full (`spacing`, `run_spacing`, `align`). It exists on
  every renderer — `ViewBuilder.java` (a `FlowLayout` view group) and the
  rebuilt `classes.dex`, the browser and Tk previews, the mockup and the text
  picture — and all of them break lines by one rule
  (`pymobile.core.ui.flow.flow_lines`, mirrored by `ViewBuilder.FlowMath`).
  Closes **#LAY-05**.
- **`SegmentedButtons(wrap=True)`** — flow the options onto several lines instead
  of scrolling them (see *Changed* for the default).
- **`pymobile.testing` and a pytest plugin** — registered by a `pytest11` entry
  point, so the fixtures exist as soon as pymobile is installed:
  `pymobile_session` (app + stub bridge + driver, torn down afterwards),
  `pymobile_app`, `pymobile_bridge`, `pymobile_driver` and `pymobile_snapshot`
  (golden-file checks of a screen's text picture; `--pymobile-update-snapshots`
  or `PYMOBILE_UPDATE_SNAPSHOTS=1` to accept a change; a missing snapshot is a
  failure when `CI` is set). The store lives in `tmp_path`; the bridge and the
  language are restored after every test. `pymobile.testing` itself imports
  without pytest (`app_session`, `Driver`, `SnapshotChecker`).
- **`pymobile.core.driver.Driver`** — operates a running app like a user:
  `open("ResultScreen", score=7)`, `press`, `long_press`, `change` (type, pick,
  set, switch), `back`, `find`, `navigate("Menu.start, Quiz.answer=42,
  Quiz.next")`, `Driver.attach()` for an app that `main()` created. Mistakes are
  `PyMobileError`s with a hint (*Did you mean 'start'?*).
- **`--screen NAME`, `--set NAME=VALUE` (or `--args JSON`) and
  `--navigate "Menu.start, Quiz.next"`** on `pymobile preview`, `run` (text,
  `--gui`, `--web`) and `watch`, so a screen deep in the app can be previewed,
  screenshotted and hot-reloaded without editing `main.py`. `--set` needs no
  quoting, which JSON does in `cmd.exe` and Windows PowerShell. Closes the
  "preview renders only the first screen" gap.
- **`Validator(rules, messages=…)`** and **`DEFAULT_MESSAGES`** — validator
  messages are no longer hard-wired English. A message comes from `messages=`
  (`"required"` or `"email.required"`; a template or a callable), else from the
  translation catalogue under `validation.<rule id>`, else the English default,
  which is unchanged byte for byte. An unknown rule id is an error at
  construction. `RuleMessage` (a `str` that knows its rule) lets the bare rule
  functions keep returning plain strings.
- **`Screen.is_current`** — whether the screen is on display (`app.screen is
  self`, without the private `_app` and without raising). Kept by the navigator,
  so it is also safe to read from a worker thread.
- **`Screen.title_key`** (and `Screen(title_key=…)`) — the title is translated
  from the catalogue before every `build()`, so it follows a language switch.
- **`pymobile widget-java TYPE [-p NAME[:TYPE]]…`** — prints the Python widget
  skeleton, the `case` and `build<Type>()` method for `ViewBuilder.java`, the
  `updateNode` branch and the rebuild command for a custom widget type.
- **`PyMobileDeprecationWarning`**, `pymobile.deprecation.warn_deprecated()` — one
  category and one helper for every deprecation (see *Deprecated*).
- **`WidgetParentError`** — what `Container.add` raises for a widget that already
  has a parent; it is a `PyMobileError` **and** a `ValueError`. Closes **#CNT-02**.
- **`Avatar(..., is_image=False)`** — `is_image` is three-valued (`None` guesses,
  `True`/`False` decide), so a path-shaped string can be initials. Closes
  **#AVT-04**.
- **Versioning and deprecation policy** in the README: what the public API is,
  what each release may contain, the announce → keep (at least one minor
  release) → remove cycle, the list of what is deprecated now.

### Changed

- **`pymobile build --native` stops** when the `classes.dex` it is about to
  package has no branch for a custom widget type the project defines (a class
  deriving from a framework widget with `type_name = "…"`) or registers with
  `register_widget_type("…")`. It asks the dex's string table, so a stale
  prebuilt dex, a forgotten `PYMOBILE_BUILD_JAVA=1` and a typo in the `case`
  label are caught before the APK is signed. A structural `build` still warns;
  a type declared `android=False` only warns. The scan now looks at classes
  (AST) instead of any `type_name = "…"` line, so an unrelated class attribute
  is no longer reported.
- **`SegmentedButtons` scrolls instead of squeezing.** On the device the bar is a
  `HorizontalScrollView` holding natural-width segments (and scrolls to the
  selected one); a five-segment bar of long labels at 360 dp used to wrap a
  translated label into a column of letters. Bars that fit look as before. The
  in-place update now rebuilds the bar when the labels change (a language
  switch used to leave the old labels on the phone). The mockup, browser and
  text previews follow.
- **`Screen.to_dict()` builds the tree before it reads the title**, so the frame
  after a language switch carries the new title.
- The README's *Testing*, *Desktop preview*, *CLI reference*, *Extending* and
  *Input validation* sections describe the above; examples use the canonical
  argument names.

### Deprecated

Removed in **1.0.0**; each warns with `PyMobileDeprecationWarning`, naming the
replacement:

- `max=` on `Slider`, `Stepper`, `ProgressBar`, `ProgressText`, `RatingBar` and
  `min=` on `Slider`, `Stepper` — use `maximum=` / `minimum=`.
- `maxlength=` on `TextInput` — use `max_length=`.
- `on_change=` on `Dropdown`, `SegmentedButtons`, `BottomNavigation` — use
  `on_select=`. (`on_change` stays the canonical name on `TextInput`, `Slider`,
  `Stepper`, `RatingBar` and the pickers: they report a value, not a choice.)

### Fixed

- **The `targetSdk >= 33 without POST_NOTIFICATIONS` build warning no longer fires
  for apps that never notify.** It now runs after the sources are collected and
  only when they post a notification (`app.notify`, `app.notifications.notify`,
  `Notifications(...)`, a syntactic scan that ignores comments, docstrings,
  `tests/` and virtualenvs); the message names the file and line.
- **`App.current()` no longer races.** Publishing the app in `run()`, withdrawing
  it in `stop()` (a check *and* a write) and reading it are one lock, so a
  `stop()` racing another app's `run()` cannot withdraw the newer app, and a
  worker thread reads a consistent value. Closes **#APP-09**.
- **The packaged `classes.dex` was stale.** It had been built before
  `ViewBuilder.buildUnknown`, so the red "no native renderer" placeholder the
  README promised was not on the device. It is rebuilt (JDK 17, build-tools
  35.0.0, through `NativeBackend._compile_java_from_source`, `--min-api 24`).
  It has not been run on a physical device: the Java is compiled against
  `android.jar` 35, and the flow-layout arithmetic was checked on a JVM against
  an independent model.

### Removed

- The Known-issues rows **#AVT-04**, **#APP-09**, **#CNT-02** and **#LAY-05**
  (fixed above); **#WAT-03** stays open.

## [0.8.2] — 2026-09-28

A full-project review found twelve defects; all twelve are fixed here on top of
the three below. Three failures that were quiet by design are now loud, and the
two pieces of behaviour behind them are documented.

### Added

- **`AlertDialog.acknowledge()`** — the public twin of the OK button, on par
  with `ConfirmDialog.confirm()`/`.cancel()`; `dismiss()` stays as an alias.
  `confirm()`, `cancel()` and `acknowledge()` now fire their callback **once per
  showing**: calling one twice, or `confirm()` then `cancel()`, no longer runs
  the handler twice (on a device the button is gone after the first tap).
  `open()` resets the outcome, so the same dialog can be shown again.
- **`ProjectConfig.exclude_only`** and **`pymobile.core.config.DEFAULT_EXCLUDE`**
  — the built-in exclude patterns are now visible and opt-out-able.
- **`Validator.normalize()`** (and the `RuleSet` type alias) — expands
  `{"email": "email"}` into `{"email": ["email"]}` without writing a Validator.
- **`DataTable` rows** are checked in the constructor exactly as `add_row()`
  checks them; `List.item_count` is checked on assignment as well as in the
  constructor.

### Fixed

- **`exclude` no longer drops the built-in patterns.** A project with
  `exclude = ["docs/**"]` used to ship `build/` — including the previous APK —
  and `.git/`, `__pycache__/` and `tests/` into the package. `exclude` now
  **adds** to the defaults; `exclude_only = true` replaces them, and the build
  warns when `output_dir` would ship itself.
- **`None` in a text prop renders as an empty string, not the word "None".**
  `TextInput(None)`, `ListTile(None, subtitle=None)` printed `None` in all four
  previews while the phone showed nothing; they go through
  `pymobile.core.ui.contract.text_value()` now, like `Label` already did.
- **`Switch`/`Checkbox` serialise `checked` as a real boolean.** A `"false"`
  string (a value read back from JSON or the store) was truthy in Python and
  `false` to the device's `optBoolean`, so the preview and the phone disagreed.
  The constructor and the setter now parse `"false"`/`"no"`/`"off"`/`"0"` as
  off and everything else by truthiness.
- **A misspelled keyword argument on a built-in widget is named.** `Label(colr=…)`
  was stored as an extension prop the renderers ignore and rendered without
  colour, silently; `to_dict()` now logs
  `Label has no prop 'colr': it was stored as an extension prop, which the
  renderers ignore. Did you mean 'color'?` once per (class, prop), and a
  misspelled callback (`Button(on_pres=…)`) raises a `TypeError` that points at
  the argument. Extension props on a custom `type_name` are untouched.
- **`App.run()` after `App.stop()` raises instead of half-starting.**
  Restarting a stopped app logged "starting", ran jobs against a dead bridge and
  left the UI frozen; it now raises
  `PyMobileError("The application has already been stopped")` with the fix in
  the hint ("create a new App").
- **`HttpSecurityPolicy(allowed_hosts=["api.example.com:8443"])` matches.**
  The port was stripped from the URL before comparing, so a policy with an
  explicit port blocked every request to its own host. Bare hosts still match
  any port; the default port of the scheme is used when the URL omits one; the
  block message lists what is allowed; `allowed_hosts=[]` now raises
  `ValueError` instead of blocking everything with the same message as a wrong
  host.
- **`Validator({"email": "email"})` validates instead of iterating the string.**
  A bare string, mapping or callable rule was treated as a sequence of rules, so
  `"email"` was checked one character at a time and every value passed. One rule
  and a list of rules now behave the same; anything else raises
  `ValueError("rules for 'email' must be a rule or a sequence of rules, got
  'int'")` at construction.
- **`toggle()` on a disabled `Switch`/`Checkbox` no longer flips it** (and no
  longer fires `on_toggle`): the visual state said "disabled" while the value
  changed anyway.
- **`List.item_count` validates on assignment.** `lst.item_count = -5` was
  accepted and the next `refresh()` emptied the list; a negative value raises
  `ValueError`, a non-int `TypeError`, and shrinking the list drops the extra
  rows on the next `refresh()`.
- **`DataTable(headers, rows)` checks the row length like `add_row()` does.**
  The constructor padded a short row (fine) but silently kept extras in one
  place and rejected them in the other; both raise
  `ValueError("row has 3 cells but the table has 2 column(s)…")` now, short rows
  are padded, and `None` cells become empty strings.
- **`Storage.increment()` keeps a numeric string, and `Storage.update()`
  demands a default for a missing key.** `store.set("n", "5"); increment("n")`
  returned `1` and overwrote the `5`; a numeric string is parsed now, and a
  genuinely non-numeric value is reported with a warning. `update()` on a
  missing key used to hand `None` to the caller's function (which then raised
  `TypeError: unsupported operand type(s) for +: 'NoneType' and 'int'` from
  inside their own lambda); it raises
  `PyMobileError("Storage key 'cart' does not exist", hint="pass default=…")`
  unless `default=` is passed — `default=None` is still valid.

### Changed

- **`flatten_catalogue()` and `flatten=True`** on `Translations.load()`,
  `load_dict()`, `load_file()` and `load_dir()`. The lookup is flat — a dot is
  part of the key — so a catalogue written as sections silently rendered bare
  keys. Loading such a file now warns, naming the nested objects, and the
  opt-in `flatten=True` turns `{"stats": {"balance": …}}` into `"stats.balance"`
  without touching the default behaviour. A nested object whose keys are all
  CLDR quantity names is still read as plural forms.
- **`register_widget_type()` / `unregister_widget_type()` / `declared_types()` /
  `known_types()` / `is_known()` / `unknown_types()`** in
  `pymobile.core.ui.registry`; `register_widget_type`, `unregister_widget_type`
  and `unknown_types` are also exported from `pymobile` itself. A custom `type_name` with no branch in
  `ViewBuilder.java` is drawn as an empty view on the phone, and the registry
  is what makes that visible: `unknown_types(screen.to_dict())` reports the
  types a renderer cannot draw (a test-sized version of the check), and
  declaring a type stops the new warnings.
- **`Bridge.native_widgets`** — `True` on `AndroidBridge` and `JNIBridge`,
  which hand the tree to the Java renderer; previews leave it `False`.

### Fixed

- **A redraw requested while a frame is being built no longer recurses.**
  A shell that called `refresh()` from `build()` (or from a lifecycle hook
  running during the frame) ran `build()` inside itself until the interpreter
  raised `RecursionError`. `App.render()` is now non-re-entrant: the request is
  recorded and one more frame is drawn when the current one finishes (at most
  eight in a row, after which the loop is stopped and reported).
- **A custom widget type is no longer dropped in silence.** `App` logs
  `widget type 'BarChart' has no branch in the native renderer` once per type
  when a frame goes to a native bridge, `BuildPipeline` warns about
  `type_name = "…"` values nothing declares before the APK is written, and
  `ViewBuilder.java` draws a red `[BarChart: no native renderer]` placeholder
  and logs `no native renderer for widget type` instead of an empty view.
- **A `refresh()` that cannot repaint anything now says so.** It used to be a
  no-op for a screen that is not on the navigator stack (a tab embedded in
  another screen's tree); the first one is logged with the fix — rebuild the
  shell that owns the frame.

### Documentation

- README, *Configuration*: `exclude` **adds** to the built-in patterns (listed
  in the table, with `exclude_only` and `DEFAULT_EXCLUDE`) — the old example
  shipped `build/` into the APK.
- README, *Languages*: new subsection **"Keys are flat — a dot is part of the
  key"** — the flat-key rule, the shape that misses, and `flatten=True`.
- README, *Screens and navigation*: new subsection **"Screens as tabs: one
  shell owns the frame"** — only `navigator.current` is rendered, what
  `refresh()`/`self.on()`/`self.app` do for a screen that is not on the stack,
  and the shell-with-tabs pattern that works.
- README, *Extending the framework*: the Java branch requirement is called out
  with the failure it prevents (empty view on the phone, fine in the preview),
  the four checks that make it visible, and the note that the prebuilt
  `classes.dex` has to be rebuilt for a renderer change to reach a phone.
  Also added to *Limitations*.

## [0.8.1] — 2026-09-27

### Added

- **`ConfirmDialog.confirm()` / `.cancel()`** — public test helpers that do
  exactly what the renderer does on a button tap: close the dialog, then fire
  `on_confirm` / `on_cancel` (renamed from the private `_accept` /
  `_decline`). On par with `ListTile.swipe()` and `Snackbar.press()`, so tests
  drive the dialog without a bridge or event loop.

### Changed

- **`Screen.app` is a property, not a `None`-able attribute.** It returns the
  running `App` and, once the screen leaves the stack (`pop()`, `replace()`,
  `reset()`, app shutdown), raises
  `PyMobileError("screen '<title>' is no longer on the stack",
  hint="grab app = self.app before calling pop()")` instead of silently
  returning `None`. `App | None` is gone from the public types: a callback
  that may outlive the screen grabs `app = self.app` before calling `pop()`,
  and a stale callback now fails immediately with an actionable error instead
  of a cryptic `AttributeError` on `None` a few lines later.
- **`on_press` accepts callbacks that return a value** (`Callable[[],
  object]` instead of `Callable[[], None]`) on `Button`, `Chip`,
  `RadioButton`, `Link` and `ListTile`: `Button("Back", on_press=self.app.pop)`
  type-checks as is — no `lambda: self.app.pop()` wrapper.
- **`pymobile init` templates** — the generated README documents
  `pymobile build --native` (real, signed, installable APK; `pymobile
  setup-sdk` first) and marks the plain `build` as a non-installable
  structural check; the generated config adds `docs/**` to `exclude` so
  documentation is never shipped into the APK; the generated `main.py` drops
  the now-dead `if self.app is not None` guards.

### Documentation

- APK signature schemes corrected to `v2+v3`: the toolchain signs with the
  v2+v3 schemes, while the docs described `v1+v2+v3` (README, two places,
  plus the 0.1.0 changelog entry).
- The README navigation example uses `on_press=self.app.pop` instead of
  `on_press=lambda: self.app.pop()`.

## [0.8.0] — 2026-09-26

### Added

- **Typed `find()`.** `screen.find("name", TextInput)` returns
  `TextInput | None` for editors and mypy; `screen.get(id, Cls)` raises
  `WidgetNotFoundError` (a `LookupError`, with a *did you mean* hint) instead
  of returning `None`; `widget.find_all(Cls)`. A widget of another class raises
  `WidgetTypeError` (a `TypeError`). Closes #FND-07.
- **Numbers, dates and money by language:** `format_number`, `format_percent`,
  `format_currency`, `format_date`, `format_time`, `format_datetime` for 16
  languages and their regional variants (grouping, decimal separator, symbol
  placement, month names in the right grammatical case), no dependencies.
  Catalogue placeholders take the same formats: `{sum:currency:UAH}`,
  `{day:date:long}`, `{n:number:2}`, `{p:percent}`, `{t:time}`. Closes #I18-08.
- **List gestures**, built into the renderer (no AndroidX):
  - `ListTile(on_swipe_left=…, on_swipe_right=…)` — drag a row sideways past a
    third of its width (or fling it) and it slides out; `swipe_left_color` /
    `swipe_right_color`; `tile.swipe("left")` in tests.
  - `List(on_refresh=…)` — pull to refresh with a spinner that keeps turning
    while a returned job / HTTP future runs; `refreshing`, `pull_to_refresh()`.
  - `List.scroll_to(index, animated=True)` now really scrolls the enclosing
    `ScrollView` to the row (it only built the rows before).
- **Snackbar:** `app.snackbar("Deleted", action="Undo", on_action=restore)` —
  a bottom bar with one action that hides itself (4 s, 7 s with an action),
  can be swiped away and survives navigation; `app.current_snackbar`.
- **x86_64 emulator builds without the NDK:** the prebuilt JNI bridge ships for
  x86_64 too; `pymobile build --native --abi x86_64` produces
  `my-app-1.0.0-x86_64.apk`.
- **`preview --png` draws a mockup of the screen** as the phone lays it out —
  Material-style buttons, fields, switches, list rows, dialogs, the snackbar,
  theme colours, dp sizes — instead of the rasterised text picture
  (`--text` keeps that). `--size 360x640`, `--theme dark`; `watch --png` too.
  From Python: `render_mockup(tree, "home.png")`.
- The Tk and browser previews show the snackbar, ⟵ / ⟶ swipe buttons on rows,
  a *Pull to refresh* button, and the browser scrolls for `scroll_to()`.

### Changed — behaviour

- **Callbacks run on the UI side.** `set_interval` / `set_timeout` callbacks,
  `app.run_job(...).then(...)` and `app.http.*_async(...).then(...)` now run
  where UI state lives — the event-loop thread on a device, the Tk thread in
  `run --gui`, under the UI lock elsewhere — and draw one frame. They used to
  run on background threads and race with event handling. Blocking timer work:
  `set_interval(..., background=True)`. A standalone `HttpClient()` /
  `JobManager()` keeps the old behaviour. See *Threads and the UI* in the README.
- **`app.dispatch(fn)` runs `fn` on the event-loop thread** on a device (the
  loop is woken through the bridge); it used to run on the calling thread.
- **Validator:** a field without `optional` is validated even when empty —
  `["email"]` rejects `""`, `optional` is no longer a no-op. `required` rejects
  whitespace-only strings; `integer` rejects `"4_2"`; `number` rejects `nan`/`inf`.
  `{"matches": "password"}` fails for an empty confirmation while the password
  is filled.
- **Plurals follow CLDR rules of the catalogue's language** (Polish 21 →
  `many`, Ukrainian 21 → `one`, French 0 → `one`, …) instead of guessing from
  which forms the catalogue contains. `plural_category(n, lang)` is public.
- **Assigning any public widget attribute redraws** (`style`, `placeholder`,
  `Badge.color`, `Avatar.image`, `ProgressText.label`, …), not only
  text/value/checked/visible/enabled. Unchanged values still render nothing.
- **`List` loads more rows on scroll.** It showed `visible_count` rows and
  never more; the renderer now sends `load_more` when the last row becomes
  visible and the next page is appended in place (scroll position kept).
  `loaded`, `has_more`, `load_more()`, `scroll_to()`; the previews show a
  *Load more* button.
- **`RadioGroup` tracks buttons by position:** duplicate labels work;
  `selected_index`, `select_index()`.
- **Android 7.0 (API 24) is the minimum.** The python.org build of CPython
  3.14 that pymobile embeds targets API 24 (`libpython3.14.so` needs
  `preadv`, `pwritev`, `lockf`), so APKs that declared API 21 installed on
  Android 5–6 and died at launch. New projects say `min_sdk = 24`; a
  `min_sdk = 21`–`23` in an existing `pymobile.toml` still builds, but the APK
  declares 24 and the build warns (`ProjectConfig.effective_min_sdk`,
  `RUNTIME_MIN_SDK`). `pymobile info` shows both values.
- New projects start with `optimize = false` (bytecode needs a Python 3.14
  host); the template no longer calls `self.app.render()`.

### Fixed — threads and lifecycle

- An exception in `JobHandle.then(on_success)` was swallowed, set `result` to
  None and skipped `on_error`. It is logged with its traceback and passed to
  `on_error`; the job's result is kept.
- `JobHandle.cancel()` marked a still-running job `done`.
- A `TypeError` raised inside an app's handler was logged as "value '' is not
  valid for a Button" without a traceback.
- `replace()` / `reset()` with a screen whose `build()` fails left an empty
  stack; the new screen is now built before the old one is taken down.
- Every `App()` stayed subscribed to the global `translations` forever.

### Fixed — widgets and API

- `Style(padding=8)` was accepted and crashed later in `to_dict()`
  (`AttributeError: 'int' object has no attribute 'to_list'`). `padding` and
  `margin` take `8` (all sides) or `(left, top, right, bottom)` besides
  `EdgeInsets`; an ambiguous pair, a negative value or another type raises at
  construction with an example of the right spelling.
- `Link(url=...).press()` always crashed (`ModuleNotFoundError`).
- `TextInput(value=..., max_length=n)` kept an over-long initial value.
- Conflicting aliases (`Slider(minimum=0, min=10)`) raise instead of silently
  picking one; `RatingBar.value` is settable.
- Auto-ids of widgets created outside `build()` collided with ids inside it.
- `StubBridge.toast()` / `PlatformBridge.toast()` default to `long=False`;
  `app.toast()` is documented.

### Fixed — events, HTTP, storage, build

- `app.off(event, self.handler)` never removed a bound method; `App.off()`
  added. `Subscription.cancel()` removed other subscriptions of the same
  function too.
- `HttpSecurityPolicy(allowed_hosts=...)` compared host names
  case-sensitively and accepted a bare string.
- A store file named after the package with dots (`com.example.app.json`) was
  ignored; it is adopted when the dashed name is missing. A broken
  `pymobile.toml` that made `App()` fall back to the shared
  `org.pymobile.app` store is now a warning, not a debug message.
- The incremental build ignored the framework: after upgrading pymobile,
  `build --native` answered "up to date" with an APK containing the old
  renderer. The fingerprint now covers the framework version, the dex, the JNI
  bridge and `PYMOBILE_BUILD_JNI`.

### Fixed — JNI bridge

- **`pymobile_jni.c` did not compile** (`event_free` used before its
  definition), so `PYMOBILE_BUILD_JNI=1` always fell back to the prebuilt
  bridge, and the prebuilt `libpymobile.so` predated the 0.7.x lifecycle
  fixes (no `pythonIsInitialized`, stop flag never reset). Fixed and rebuilt.
- `value != ""` compared pointers; a failed `GetStaticMethodID` left a pending
  exception before the next JNI call (undefined behaviour, a CheckJNI abort).
- New `wake()` pushes the dispatch wake-up straight into the event queue;
  older bridges fall back to a marker passed through `Native.render()`.

### Documentation

- New *Threads and the UI* section; `HttpSecurityPolicy`, `app.toast()`,
  Validator empty-value rules, CLDR plurals, `List` paging, `RadioGroup`
  indices, the desktop store file name.
- New sections: typed `find()`, *Numbers, dates and money*, *Swipe and pull
  to refresh*, *Snackbar*, *Running on the emulator (x86_64)*, the PNG mockup.
- Removed the fixed #PLG-12, #FND-07 and #I18-08 from *Known issues*; the FAQ has its heading back;
  the HTTP cache example no longer imports twice.

## [0.7.4] — 2026-09-26

### Security

- **HTTP redirects bypassed `HttpSecurityPolicy`:** only the first URL was
  checked, so `https://allowed/redirect` → `http://localhost/secret` succeeded.
  Every redirect hop is now validated against the policy.
- **HTTP cache leaked responses between accounts:** the key was the URL only.
  It now includes a fingerprint of `Authorization`/`Cookie`/`X-API-Key`, and the
  cache is bounded (`max_entries`, oldest evicted first).
- **Signing passwords on the command line:** `PYMOBILE_KS_PASS` /
  `PYMOBILE_KEY_PASS` are read from the environment and handed to `apksigner`
  as `env:` references, so they no longer appear in `ps`. Passing `--ks-pass`
  still works but prints a warning.
- **`allowBackup` is now `false`** by default (the private store often holds
  tokens). Opt in with `allow_backup = true` in `pymobile.toml`.

### Fixed — Android

- **The prebuilt `classes.dex` was stale since v0.3.0.** It is what ships when
  no JDK is installed, and it lacked 20 of the 37 widget types (Dialog,
  ListTile, BottomNavigation, Slider, DatePicker, Stepper …), so none of the
  renderer fixes of the last releases reached a device. It is rebuilt from the
  current sources and a test now fails when it falls behind. `Native.java`
  gained `vibrate(long)` and the four-argument `notify(...)` overloads the
  prebuilt `libpymobile.so` still calls.
- **Full screen rebuild on every render** when a screen contained a titled
  Dialog, a BottomNavigation or a Dropdown: these (and ListTile, Stepper,
  ProgressText, SegmentedButtons) are now patched in place.
- ListTile updated only its title; Stepper showed "10 10 10" after an update;
  the Switch branch was unreachable (Switch extends Button) so `checked` never
  synced; Date/TimePicker went blank after an update; `Image.source` and
  `bold=False` were ignored; Slider ignored `step`; ProgressText had no label.
- `TextInput.clear()` (any programmatic change) was dropped while the field had
  focus. Text inputs carry a `revision` prop: programmatic changes are applied
  even with focus, echoes of what the user typed are not.
- Theme colours were hard-coded in Java. The device renderer now receives the
  palette (`theme` in the root of the tree) and dark themes paint dark surfaces.
- `Dialog` is a real modal `android.app.Dialog`; back / tap outside calls
  `Dialog.dismiss()` (`ConfirmDialog` → cancel, `AlertDialog` → acknowledge).
- Changing the system language or font size recreated the Activity and
  restarted Python (all in-memory state lost). `configChanges` now includes
  `locale|layoutDirection|fontScale|density|smallestScreenSize`; the screen is
  redrawn and a language change is published as the `app:locale` event.
- Concurrent permission requests shared one latch; each request has its own.
  Back uses `OnBackInvokedCallback` on Android 13+ (predictive back).

### Fixed — build

- **The debug keystore lived in `build/`**, so `pymobile clean`, `build --clean`
  or a fresh CI checkout created a new key and the next APK could not be
  installed over the previous one. The key is kept in
  `~/.pymobile/keystores/<package>-debug.jks` (`PYMOBILE_KEYSTORE_DIR` to
  override); a key found in `build/` is adopted automatically.
- **`build --native --keystore …` produced a debug-signed APK**: the release
  signing options were never passed to the native backend.
- `optimize = true` was silently ignored for native builds. It is honoured when
  the build runs on Python 3.14 (the device's version) and warns otherwise.
- Desktop-only framework files (compiler, CLI, Tk/web previews, watcher, Java
  sources and prebuilt artefacts) are no longer copied into every APK.
- `pymobile/logging.py` shadowed the standard library for scripts started from
  inside the package. It is `pymobile.log` now; `pymobile.logging` remains an
  alias.

### Fixed — storage

- A corrupt store file was silently treated as empty and overwritten on the
  next write (data loss). It is moved aside to `<name>.corrupt-<timestamp>`
  and a warning is logged.
- `transaction()` is all-or-nothing: changes are written once when the outermost
  block ends; if it raises, memory is rolled back and the file is not touched.
- A non-JSON value is rejected before it reaches memory (it used to break every
  later write of any key); `get()` returns a copy, so in-place mutation can no
  longer diverge from the file.
- Writes `fsync` the file and its directory; a warning is logged when another
  process changed the file since it was loaded.
- `App()` uses the `package` from `pymobile.toml`, so desktop projects no longer
  share one store file.

### Fixed — HTTP

- An exception in `HttpFuture.then(on_success)` was swallowed and `get()` then
  raised it instead of returning the response. It is logged with its traceback
  and passed to `on_error`; `get()` returns the response.
- `HttpFuture.then()` documented that callbacks run "on the calling thread";
  they run on the worker thread, and the docstring now says so.

## [0.7.3] — 2026-09-25

### Security

- **XSS in the browser preview (`web.py`):** widget ids and BottomNavigation tab
  labels were interpolated into inline `onclick`/`oninput`/`onchange` handlers
  by string concatenation, so a crafted `Widget(id=...)` could break out of the
  JavaScript string and execute script in the preview (which `run --web` serves
  on `0.0.0.0`, i.e. the whole LAN). Every handler now reads the id from
  `this.dataset.wid`, and the remaining string values are escaped through a
  dedicated `_js_value()` before being embedded in single-quoted JS strings.

### Fixed

- **Android lifecycle — app was dead after Activity recreation:** `PythonRuntime`
  kept a static `started` flag that stayed `true` after the interpreter
  finalised, so a recreated Activity believed Python was "still running" and
  never restarted it — the relaunched app stayed blank. The flag is cleared in
  a `finally` block, and a new JNI probe `pythonIsInitialized()` (backed by
  `Py_IsInitialized()`, with a graceful fallback for older prebuilt bridges)
  detects a still-alive interpreter across recreation.
- **Android lifecycle — dead event-loop / 100% CPU after stop:** the C queue's
  `q_stopped` flag was never reset, so `next_event()` stopped blocking and
  busy-spun forever (or the loop silently died) after `onDestroy()`. The flag
  is now cleared when a fresh interpreter starts its event loop.
- **Android — root "back" button could not close the app:** `App` only called
  `stop()`, which halted the loop while the window stayed on screen (looked
  like a freeze). A new `finish_app()` path (`AndroidBridge` → `Native` →
  `MainActivity.finishApp()` on the UI thread) actually finishes the Activity;
  preview bridges fall back to the old `stop()`.
- **Android — `RadioGroup` lost its selection:** the selected radio button was
  not restored/synchronised from props on the device, so the choice vanished.
  `updateView` now applies `selected` on `RadioButton` and syncs the checked
  child inside `RadioGroup`.
- **Android — `DataTable` edits never reached the screen:** `add_row`/cell edits
  changed the model but the Java table was only ever built fresh. A new
  `updateDataTable` patches headers and cells in place.
- **Android — `Image` with `http(s)`/`data:` sources failed silently:** the
  Python validator accepts them but the device decoded only local files, and a
  failed `decodeFile` returned `null` without a word. Unsupported sources and
  decode failures are now logged with a warning.
- **`EventBus` thread-safety:** `on`/`off`/`off_all`/`emit` previously mutated
  the handler map without a lock, racing when background jobs fired events.
  All operations are now serialised through an internal lock.
- **`JobManager` evicted other jobs:** two jobs under the same `name` share a
  dictionary slot, and the first one completing used to `pop()` that slot —
  dropping the second from accounting. Completion now only clears a slot if it
  still points at the finishing handle.
- **`HttpFuture.cancel()` was misleading:** it suppressed callbacks but the
  request kept running and `get()` still returned the result. Docstrings now
  state exactly that (the network exchange cannot be interrupted portably).
- **`Vibration.pattern()` accepted odd-length arrays:** device and desktop now
  agree — an odd number of values raises `ValueError` with an example
  (`[0, 100, 50, 100]`).
- **`HttpCache` reads raced with `clear()`:** `get()`/`get_stale()` now take the
  same lock as mutations so a concurrent wipe cannot expose a half-cleared
  keyspace (readers were previously lock-free despite the docstring's promise).
- **HTTP client replayed non-idempotent verbs:** `retries` now applies only to
  GET/HEAD/OPTIONS by default; POST/PUT/DELETE are never replayed implicitly
  (a retried POST could perform its side effect twice). Pass `retry_safe=True`
  to opt in.
- **Web preview — images were invisible:** `Image`/`Avatar` are now rendered as
  real `<img>` tags instead of a text placeholder, with an `onerror` fallback
  that swaps in `[image unavailable]`.
- **Web preview — `ScrollView` capped at 60vh:** removed the hard
  `max-height: 60vh` so scroll content uses available space (vertical scrolling
  still works).
- **Dialogs were visible on construction:** `Dialog`/`AlertDialog`/
  `ConfirmDialog`/`BottomSheet` are now hidden by default — a freshly built
  dialog no longer pops up before `open()`; pass `visible=` explicitly to opt
  out.
- **`Scheduler` shadow tick:** a `cancel()` landing between a callback's
  cancellation check and its re-arm used to leave one extra "shadow" tick
  armed. The re-arm now disarms the fresh timer when the handle was cancelled
  in that window.
- **JNI — NULL dereference on OOM:** `queue_push` now checks `strdup` failures
  on the widget-id/type/value strings and drops the event instead of
  dereferencing NULL.
- **JNI — partial stdio redirect + descriptor leak:** `redirect_stdio_to_logcat`
  now reports `pipe()` and `dup2()` failures separately and no longer leaves a
  half-redirected stdio with a stale pipe.
- **JNI — `py_vibrate_pattern` ignored conversion errors:** `PyLong_AsLong`
  results are now checked and return with the Python exception set instead of
  silently garbling the pattern.
- **Packaging:** `.bak` files are excluded from the wheel and from git, and the
  nine stale `*.bak` files (old copies of `app.py`, `widget.py`, `jni.py`,
  `storage.py`, `cache.py`, `pickers.py`, `components.py`, `screen.py`,
  `pymobile_jni.c`) are removed from the repository.
- **CI:** `quality.yml` no longer uploads the `device-smoke` diagnostics that
  nothing generates; `twine check` now runs with `--strict`.

### Changed

- **Build config — honest ABI handling:** `abi` now accepts only the ABIs the
  packaged runtime actually ships (`arm64-v8a`, `x86_64`). A multi-ABI config
  no longer silently ignores the extra architectures — the pipeline emits a
  warning that native builds package only the first requested ABI and asks to
  build one ABI at a time.

## [0.7.2] — 2026-09-21

### Added

- **Widget aliases for common shorthand:** `Slider(min=, max=)`, `Stepper(min=, max=)`, `ProgressBar(max=)`, `RatingBar(max=)`, `ProgressText(max=)`, `TextInput(maxlength=)` now work as aliases for `minimum`/`maximum`/`max_length`. Previously they were silently ignored via `**kwargs` → `Widget` props.
- `Storage.exists(key)` alias for `contains(key)` — more discoverable, documented with examples.
- `EventBus.off(name, handler=None)` now removes all handlers when handler is None and returns count; new `off_all(name)` method.
- `App.off(event, handler=None)` — removes all or specific handlers, returns count.
- `App.replace(screen)` and `App.reset(screen)` shortcuts for `navigator.replace`/`reset`.

### Fixed

- **Style validation:** `Style(font_size="big")` → `TypeError` with hint `Style(font_size=16)`; `Style(color=255)` → `TypeError` with hint `Style(color='#FF0000')`.
- **Layout:** `Column(None, Label("B"))` → `TypeError` with hint about `visible` instead of `AttributeError`.
- **Permissions:** `permissions.has(None)` → `TypeError` with hint instead of `AttributeError`.
- **Components:** `Label.text = None` and `Button.text = None` now convert None → "" (was already in some paths, now consistent).
- **i18n:** Added `Translations.load_dict()` for in-code translations; `load_dict({"en": "not-a-dict"})` now raises `TypeError` with example instead of `ValueError`.
- **Validation:** `Validator({"code": [{"length": 3}]})` — length now accepts int as exact length; `{"matches": "field"}` now does field-to-field comparison via `_MatchesField`.
- **Jobs:** `then(on_error=...)` without `on_success` now works — previously required on_done.
- **Dropdown/SegmentedButtons:** Empty options message now includes example `e.g. options=['Item 1', 'Item 2']`; `set_value("Z")` now shows `available: [...]`.
- **Slider:** `min=100, max=0` now shows values and hint `did you swap them?`; also supports `min`/`max` aliases, previously silently ignored.
- **RadioGroup/SegmentedButtons:** `select("C")` now shows available options.
- **Vibration:** `vibrate(0)` message improved to `milliseconds must be positive, got 0; pass e.g. vibrate(100)`; amplitude 999 and -5 now raise `ValueError`.
- **Scheduler:** `set_interval(0)` message improved to explain `set_timeout` vs interval; `set_timeout("100", ...)` now raises `TypeError` for non-numeric.
- **Lifecycle critical:** `on_show()` was called BEFORE `build()` — now `screen.root` is built before `on_mount`/`on_show`, with rollback if build fails.
- **Lifecycle critical:** `Dropdown.set_value()` during `build()` fired `on_change` callbacks that accessed not-yet-created widgets — now callbacks are suppressed during `build()` via `in_build_scope()` (widget_scope ContextVar). Affects Dropdown, SegmentedButtons, RadioGroup, Slider, Switch, Checkbox, RatingBar, Stepper, TextInput, SearchBar.
- **Navigation:** Push same object message improved with example `SettingsScreen()`; `App.push(None)` now raises `TypeError` with hint instead of `AttributeError`; `Screen.build()` returning None now raises `PyMobileError` with hint instead of `AttributeError`; `pop()` twice on root now documented as safe returning None.
- **HttpClient:** `timeout=-1` and `retries=-1` now raise `ValueError` with clear message; `retries=1.5` float now raises `TypeError`; `base_url` non-string → `TypeError`; `base_url="   "` whitespace-only → `ValueError`; docstring for `get()` now warns about blocking UI thread.
- **Storage:** `del storage["nonexistent"]` now raises `KeyError` with helpful hint (use `delete()` or check `key in storage`) instead of bare `KeyError`; `set()` and `setdefault()` with non-JSON value (e.g. set) now raise `PyMobileError`/`ResourceError` with hint about JSON types instead of raw `TypeError`.
- **Events:** `app.on("event", None)` now raises `TypeError: handler must be callable`; `off()` now supports removing all handlers and returns count.
- **Notifications:** `notify(None, "Body")` now raises `TypeError: title must be a string` instead of `ValueError`; empty title → `ValueError` with example hint; body type also validated; `notification_id` string now raises `TypeError`.
- **Build:** `build --native` without SDK now always hints `pymobile setup-sdk` (ToolchainError already had hint, now cmd_build guarantees it); `build` without `--native` now warns `This is a structural build — not installable on a device. Use --native...`.
- **Permissions:** `request([])` now unpacks list/tuple/set — allows both `request("CAMERA", "LOCATION")` and `request(["CAMERA", "LOCATION"])`.
- **ProgressBar, RatingBar, Stepper, ProgressText, TextInput:** Now support `max`/`min`/`maxlength` aliases.

### Changed

- `Container.add()` now raises `TypeError` for None child with hint about `visible`.
- `EventBus.off()` signature changed from `off(name, handler)` to `off(name, handler=None)` returning int (breaking: previously returned None).
- `Navigator.push()` now validates `isinstance(screen, Screen)` before checking stack.
- `Screen.root` property now validates build() result (None → PyMobileError, non-Widget → PyMobileError).

## [0.7.1] — 2026-09-20

### Fixed

- **`JNIBridge.request_permissions` returned the answer before the user tapped
  anything.** `Activity.requestPermissions()` is asynchronous: the dialog opens
  and the call returns immediately, so a follow-up `checkSelfPermission()`
  always read "not granted" and the rest of the code believed the user had
  refused. The bridge now hands the request to a Java-side callback
  (`onRequestPermissionsResult`) and resolves a `PermissionFuture` from the
  actual answer — the documented "ask, then check" pattern works in
  production, not only against the `StubBridge`.
- **`Image` did not redraw when `source` or `fit` was reassigned.** The fields
  were plain attributes with no `setter`, so assigning `img.source = "…"`
  after construction left the on-screen view on the previous bitmap. They are
  properties now, and the setter invalidates the widget exactly like every
  other reactive attribute, matching the README.
- **`HttpCache.clear()` walked the whole keyspace under the lock.** A cache
  with tens of thousands of entries locked out `get_cached()` for the entire
  iteration, and iterating `self._storage.keys()` while another thread was
  writing could surface a `RuntimeError: dictionary changed size during
  iteration`. The clear now snapshots the keys once and walks the snapshot.
- **`Storage.setdefault()` raced with a concurrent `set()`.** It took the
  internal `RLock`, looked up the key, released the lock and *then* called
  `set()`, so another thread could insert the same key between the check and
  the write — the documented "atomic against jobs, timers and HTTP callbacks"
  contract was not actually atomic. There is now a single locked
  read-modify-write.
- **`Widget.props()` returned the live `_props` dict.** A widget kept its
  reference; the next `setter` mutated the dict the caller had in hand, so a
  test that compared `widget.props() == old_props` could pass on Monday and
  fail on Tuesday after a single render. The method now returns a shallow
  copy, matching what the renderer and the JSON serialiser actually need.
- **`Screen.on_unmount` ran after the subscriptions were already torn down.**
  A handler that tried to remove itself with `screen.off(...)` raised
  `KeyError`, and a handler that published a final event reached zero
  listeners. Subscriptions are detached *after* `on_unmount` returns now, in
  the documented order.
- **`TimePicker.set_value("24:00")` silently rewrote the field to `00:00`.**
  `datetime.time.fromisoformat("24:00")` is an ISO 8601 end-of-day sentinel and
  Python ≤ 3.13 silently turned it into `00:00:00`, so the wall-clock field
  displayed a valid but wrong time. A pre-check rejects any input that starts
  with `"24:"` before parsing (and the post-parse `hour == 24` guard is kept
  as a defence-in-depth fallback for older interpreters). Python 3.14 was
  specifically verified.
- **`Native.dispatchEvent` could dereference a freed `jstring` for a null
  payload.** A bare `"press"` event has no value, so `valueJ` is `NULL` after
  `GetStringUTFChars`. The handler now treats `NULL` as the empty string,
  releases nothing in that branch, and the `jstring` is released in a single
  place — both the previous leak-on-null and the previous
  use-after-free-on-non-null are gone.

## [0.7.0] — 2026-09-20

### Added

- **`BottomNavigation`** — the bottom-tab navigation pattern: a persistent bar
  of equal-width tabs with `value`/`select()`/`on_select`, rendered natively
  (horizontal tab bar), in the browser preview (pinned bottom bar), in the Tk
  window and in the ascii picture.
- **Dialogs and sheets** — `Dialog`, `AlertDialog`, `ConfirmDialog` and
  `BottomSheet`: framed, elevated modal surfaces with `open()`/`close()`
  (`visible`-based, so reactive and free while hidden). Button callbacks fire
  only after the dialog has closed, so handlers never race the overlay.
- **`DatePicker` and `TimePicker`** — ISO-string values with optional
  `minimum`/`maximum` clamping and fail-fast validation; native
  `DatePickerDialog`/`TimePickerDialog` on Android, real `<input type="date">`
  / `<input type="time">` controls in the browser preview.
- **StubBridge call-name reference in the README.** The testing section now
  lists every name recorded in `bridge.calls` (`notify`,
  `cancel_notification`, `vibrate`, `vibrate_pattern`, `cancel_vibration`,
  `toast`, `request_permissions`, `render`), including the gotcha that
  `vibration.preset(...)` records `vibrate_pattern`, not `vibrate`.
- **The README now states which widget attributes are reactive.** `text`,
  `value`, `checked`, `visible` and `enabled` schedule a redraw; `style` is a
  plain attribute, and the documented way to restyle a live widget is a new
  `Style` plus `invalidate()` (or `refresh()` when the tree changed).

### Fixed

- **`run --web` told users to open `http://0.0.0.0:8765`.** `0.0.0.0` is a bind
  address, not a destination: Windows browsers reject it with
  `ERR_ADDRESS_INVALID`, so the banner looked like a broken server. The CLI
  and the server log now print a loopback URL (`browser_url()`) and explain
  that the wildcard bind is what serves containers, SSH tunnels and LAN
  devices.
- **`preview --png` clipped the tail of long lines.** `render_png()` sized the
  canvas from a guessed constant (`scale // 2 + 1` pixels per character) while
  the face itself was loaded at `scale + 2` pixels, whose monospace advance is
  ~0.6 em — so every line past ~45 characters lost its tail (amounts, dates).
  The canvas is now measured with the real glyph advances
  (`font.getlength`), per character and per face.
- **`preview --png` drew tofu boxes for uncovered glyphs without a word.**
  Emoji and symbols missing from the chosen face now fall back, glyph by
  glyph, to a symbol face (Symbola, Segoe UI Symbol, Apple Symbols, Noto Sans
  Symbols 2) when one is installed; whatever remains uncovered is logged once
  with an actionable hint (`PYMOBILE_PREVIEW_FONT`) instead of failing
  silently.
- **A bare argument-rule read "unknown validation rule".**
  `Validator({"name": ["min_length"]})` raised `unknown validation rule:
  'min_length'` although the rule exists — it merely requires an argument.
  The message now says exactly that and shows the one-key mapping spelling
  plus the list of rules that do work bare.

## [0.6.5] — 2026-09-12

### Fixed

- **`get_cached()` sent every query parameter twice.** The URL was built with
  `params` and then `params` was passed to `get()` again, so page 2 arrived as
  `/items?page=2&page=2`. The doubled URL was also the cache key, so a plain
  `get()` with the same params could never reuse what `get_cached()` stored.
- **A dropped connection escaped as a raw `http.client` error.** `_send()`
  caught only `URLError` and `TimeoutError`, so `IncompleteRead`,
  `ConnectionResetError` and `RemoteDisconnected` propagated untouched. Two
  documented behaviours depend on those being `NetworkError`: `retries` never
  retried, and `get_cached()` never fell back to a stale copy, because both
  catch only `NetworkError`. Truncated and malformed replies are now
  `NetworkError` too.
- **Two builds of the same project produced different APKs.** The staging copy
  lives in a fresh `pymobile-build-XXXX` temp directory and its absolute path
  was written into every `.pyc`; the default `TIMESTAMP` invalidation also put
  the copy's mtime in the `.pyc` header, and `shutil.copyfile` stamps the copy
  with the build time. Bytecode is now compiled with `ddir="app"` and
  `UNCHECKED_HASH`, so identical sources give an identical APK byte for byte —
  as the README always claimed.
- **A language or theme change only reached the visible screen.** Screens below
  the top kept the tree they had already built, because `Screen._root` is
  cached and handed back unchanged on `pop()`. Both now rebuild the whole
  stack; only the visible screen re-renders, so the cost is nil.
- **`Screen.refresh()` broke the documented stored-widget pattern.**
  `self.counter = Label("0")` — the pattern the docs recommend, and the reason
  `_name_widgets()` exists — raised `ValueError: widget 'counter' already has a
  parent` on the second `build()`. The discarded tree is now detached first.
- **`Image` rejected Windows paths.** `urlparse(r"C:\photos\me.png")` reports
  the drive letter as a URL scheme, so the most natural form of a local path
  failed with `unsupported image URL scheme: 'c'` before the file was touched.
- **`get_diagnostics()` did not return the documented keys.** The README
  example reads `framework_version` and `log_level`, but the function returned
  `framework` and `level` and never reported the framework version at all. The
  documented keys are present now; the old ones are kept for compatibility.
- **A plugin was activated once per process, not once per app.** `_activated`
  was a set of names that was never reset, so a second `App` in the same
  process — a test, a preview restart — silently got no `activate()` call.
- **Navigating after `app.stop()` blamed `App.run()`.** The error said
  "Navigation happened before App.run()" and told the caller to call `run()`,
  which had already been called. A stopped app now says that it was stopped.
- **`Image` with a missing relative path failed silently.** Absolute paths and
  `file://` URIs raised, but a relative path that exists nowhere — a typo, or a
  packaged asset — produced an empty box and no diagnostic. It is logged once
  per source now.

### Changed

- **`Container.add()` raises `PyMobileError` instead of `ValueError`** when a
  widget already has a parent, so the error can carry an actionable `hint`.
  `PyMobileError` is not a `ValueError`: code that wrapped widget construction
  in `except ValueError` needs `except PyMobileError`.

### Removed

- **`GUIDE.md` and `examples/` left the repository.** The guide had drifted
  behind the API — nothing added after 0.5 (`get_diagnostics`, `HttpCache`,
  `JobHandle`, plugins, `set_theme`) was ever documented there, while the
  README covers all of it. The `device-smoke` app was the fixture for the
  `android-emulator-smoke` CI job, and that job goes with it.

### Repository

- **`MANIFEST.in` is tracked again.** It was listed in `.gitignore` even though
  it ships inside the sdist, so a fresh clone built a different source
  distribution than the published one — without `CHANGELOG.md` and without the
  test suite.

## [0.6.4] — 2026-09-05

### Fixed

- **The package could not be imported on Python 3.10 at all.** `core/config.py`
  imported `tomllib`, which is standard only from 3.11, while the metadata
  advertised `requires-python = ">=3.10"` and a 3.10 classifier. The import now
  falls back to the `tomli` backport, which is declared as a conditional
  dependency for 3.10 only.
- **`.gitignore` swallowed the prebuilt JNI bridge.** A blanket `*.so` rule kept
  `resources/android/prebuilt/arm64-v8a/libpymobile.so` out of git, so a fresh
  clone could not run `pymobile build --native`. The path is now excluded from
  the rule.
- **`pytest` failed at collection on a fresh clone.** A test module imported a
  helper that was not shipped, so collection broke for everyone who cloned the
  repository. The helper and its test are gone.

- **The build mode is part of the cache key.** `pymobile build` followed by
  `pymobile build --native` reported "up to date" and handed back the
  structural package — a 52 KB artifact that cannot be installed on a device,
  presented as a finished APK. The two modes are now cached separately.
- **`storage_path` accepts a directory.** The environment override
  `PYMOBILE_STORAGE_DIR` is a directory, so `App(storage_path=...)` was read as
  one too and failed with a bare `IsADirectoryError` from inside `save()`.
  Directories now get the default filename appended, and the remaining disk
  errors are raised as `ResourceError` with a hint.
- **Desktop stores are per application.** Every project shared
  `~/.pymobile/pymobile_store.json` and overwrote its neighbours' settings; the
  file is now named after the application id. An existing shared store is
  adopted once so no data appears to vanish.
- **`preview --png` renders non-Latin text.** Pillow's ASCII-only default font
  turned Cyrillic and Greek interfaces into rows of boxes; a Unicode TrueType
  face is located on the system instead, overridable with
  `PYMOBILE_PREVIEW_FONT`.
- **One broken widget no longer takes down a desktop render.** Failing widgets
  are replaced by red error text everywhere, as the device renderer already
  did, and exceptions raised by widget callbacks are logged rather than
  propagated out of the event loop.
- **Malformed values from a front end are ignored, not fatal.** A `Stepper`
  receiving `"abc"` logs a warning instead of raising `ValueError` out of
  `handle_ui_event`.
- **Builds no longer embed the wall clock.** Entries added to the native APK
  kept their source mtime, so two identical builds differed; every entry now
  uses the fixed timestamp already used by the structural packager.
- `Dropdown` and `SegmentedButtons` raise `ValueError` when constructed with a
  `value` that is not among the options, instead of silently selecting the
  first one — matching `set_value()` and the rest of the fail-fast API.
- The `pymobile init` template imports `Align` and `Color` from `pymobile`
  rather than the internal `pymobile.core.ui`.

### Added

- `Storage.transaction()`, `Storage.update()`, `Storage.increment()` and
  `Storage.setdefault()` for read-modify-write sequences that must not race
  with jobs, timers or HTTP callbacks.
- `ListTile(on_long_press=...)` — a second per-row action, wired through the
  Android renderer (with haptic feedback), the Tk window and the browser
  preview.

## [0.6.3] — 2026-09-02

### Fixed

- CPython Android runtime archives are now pinned by SHA-256 before extract,
  matching the JDK and SDK command-line tools.
- `notify()` creates the notification channel in Java, so a default
  `pymobile build --native` is enough. `PYMOBILE_BUILD_JNI=1` is no longer
  documented as a requirement for notifications.

### Changed

- Package metadata includes an author email and an Issues URL.

## [0.6.2] — 2026-08-31

### Fixed

- App updates now re-extract Python assets: `PythonRuntime` stamps `.extracted`
  with the installed `versionCode` instead of unpacking only once.
- CI quality gate no longer imports a module that does not exist in the
  repository. `examples/device-smoke` ships in the repo.
- `JobHandle.then(on_success=...)` works (alias of `on_done`).
- `JobHandle.wait(timeout=)` and `HttpFuture.get(timeout=)` raise `TimeoutError`.
- Cancelling a one-shot job skips `fn` if it has not started.
- `Storage.__getitem__` raises `KeyError` for missing keys (matching `del`).
- `ValidationError` subclasses `PyMobileError`; `PermissionError_` is exported.
- `Avatar("MK")` is initials; `image=` is accepted as an alias of `source`.
- `RadioButton.press()` updates the parent `RadioGroup`.
- Web preview renders the 0.6.0 widgets, dark theme chrome, multiline
  `TextInput` as `<textarea>`, and binds `--host 0.0.0.0` by default.
- `pymobile build --no-optimize` exists; `--optimize` no longer blindly
  overwrites `pymobile.toml`.
- `pymobile build --keystore` / `--ks-pass` / `--key-alias` / `--key-pass`
  sign with a release keystore.
- `setup-sdk` downloads command-line tools on macOS (Intel and Apple Silicon)
  and Temurin JDK 17 for Linux/macOS aarch64.
- `slugify` transliterates Cyrillic input instead of collapsing it to the generic `app` slug.
- `doctor` no longer claims "everything looks good" when the Android SDK is
  missing.
- HTTP cache stores bodies as base64; `HttpClient` builds an SSL context with
  certifi; `cache=` accepts a `Storage` for the documented example.
- Default `target_sdk` is 35. Docs name the PyPI package `pymobile-framework`.

### Added

- Trusted Publishing workflow (`.github/workflows/publish.yml`).
- Python 3.14 classifier.

## [0.6.1] 

### Fixed — 2026-08-05

- Prevented deadlocks when a completion callback cancels its own `JobHandle` or
  `HttpFuture`; callbacks now always run after internal locks are released.
- A failed repeating job now completes its handle with the original error.
- `Storage` now rejects non-string keys as its public contract specifies.
- `Image` now accepts validated local `file://` URIs.
- `RatingBar(value=...)` now works as documented.
- `Dropdown` and `SegmentedButtons` accept documented `on_change` as a
  compatibility alias for `on_select`.
- `Validator` now accepts the documented mapping/rule DSL as well as callable
  validators.

### Added

- `App.dispatch(...)` and `UiDispatcher` for explicitly handing background
  results into the next safe UI render.
- Typed serialised UI-tree contract plus a capability registry and parity tests
  for the built-in renderer implementations.
- `HttpSecurityPolicy` with opt-in HTTPS-only and hostname allow-list rules.
- Regression tests for the repaired public contracts.
- A GitHub Actions quality gate and Android API 34 native-APK emulator smoke
  test, with an `examples/device-smoke` fixture.

## [0.6.0] — 2026-08-03

### Added

**UI components**

- `RadioButton` / `RadioGroup` — mutually exclusive selection within a group.
- `SegmentedButtons` — horizontal selection panel (tabs / segmented control).
- `ProgressText` — `ProgressBar` with a text label overlay (e.g. "Downloading 42%").
- `Link` — clickable text that opens a URL in the system browser via the native bridge.
- `DataTable` — simple table with headers and rows.
- `Avatar` — round avatar with initials or an image.
- `Checkbox` — toggle with `on_toggle` callback.
- `Slider` — value slider with `minimum`, `maximum` and `on_change`.
- `RatingBar` — star rating widget.
- `Dropdown` — selection from a list of options.
- `Chip` — compact element for actions, filters or tags.
- `Badge` — small notification counter.
- `Stepper` — increment/decrement numeric value.
- `SearchBar` — text input with search semantics and `on_change`.

**Notifications**

- Fixed notification channel creation: channels are now created reliably on
  all devices. Building with `PYMOBILE_BUILD_JNI=1` ensures the native bridge
  includes the `ensure_channel` entry point.
- Added documentation for the full notification setup: permission declaration,
  runtime request, JNI build flag and device settings check.

## [0.5.1] — 2026-08-02

### Added

**List**

- `List(item_count, builder)` — virtualised list that renders only visible
  rows, so 10 000+ items scroll smoothly.
- `ListTile(title, subtitle, trailing, on_press)` — list row builder.
- Methods: `refresh()`, `scroll_to(index)`. Add/clear are blocked because
  the list is virtualised.

**Plugins**

- `Plugin(name)` base class with `activate(app)`, `on_app_start(app)`,
  `on_app_stop(app)` hooks.
- `PluginRegistry` with `register()`, `activate_all()`, `on_app_start()`,
  `on_app_stop()`.
- Plugins are activated automatically in `App.run()` and stopped in
  `App.stop()`.
- Exported as `Plugin`, `PluginRegistry`, `plugins`.

**Background jobs**

- `JobManager.enqueue(fn)` runs a function once on a background thread;
  `JobManager.every(interval_ms, fn)` repeats until cancelled.
- `JobHandle` with `.then(on_success, on_error)`, `.wait(timeout)`,
  `.cancel()`, `.done`, `.cancelled`, `.result`, `.error`.
- `App.run_job(fn)` and `App.repeat_job(ms, fn)` convenience methods.

**Logger**

- `configure(level, color, log_file=)` — optional file logger with
  timestamps.
- `get_diagnostics()` — returns framework version, platform, Python version,
  log level and active handlers.
- `App(log_file="app.log")` parameter.

**Build**

- NativeBackend accepts `abi=` parameter; hardcoded `arm64-v8a` replaced
  with `self.abi`. Enables `x86_64` builds for emulators and Chromebooks.
- Pipeline passes `config.abis[0]` to the backend.

## [0.5.0] — 2026-08-01

### Added

**Themes**

- `Theme(name, colors)` — semantic colour palette.
- `Theme.light()` and `Theme.dark()` built-in themes.
- `App(theme="light"|"dark"|Theme)` — sets the initial theme.
- `app.set_theme("dark")` — switches at runtime and redraws the visible
  screen (like a language change).
- `app.theme.is_dark`, `app.theme["PRIMARY"]`, `theme.color("TEXT")`.
- Exported as `Theme` from `pymobile` and `pymobile.core.ui`.

**Storage**

- `Storage` — JSON key-value store with atomic writes (temp + rename).
- `App(storage_path=...)` → `app.storage`.
- API: `get`, `set`, `delete`, `contains`, `clear`, `keys`, `items`, `[]`
  operator.
- `default_storage_path()` — Android private files / desktop `~/.pymobile`.
- Override with `PYMOBILE_STORAGE_DIR` environment variable.

**Async HTTP**

- `HttpFuture` — non-blocking HTTP requests.
- `HttpClient.get_async`, `post_async`, `put_async`, `delete_async` — run
  on a daemon thread, UI never blocks.
- `future.then(on_success, on_error)` callbacks.
- `future.get(timeout)` — block until result.
- `future.cancel()` — suppress callbacks.
- `future.done`, `future.cancelled`.
- Exported as `HttpFuture` from `pymobile`.

## [0.4.0] — 2026-07-31

### Added

**Input validation**

- `Validator(fields)` — declarative form/input validation.
- `validate()` returns `dict[str, list[str]]` of errors.
- `validate_or_raise()` raises `ValidationError` on first failure.
- Validators: `required`, `optional`, `email`, `length`, `min_length`,
  `max_length`, `integer`, `number`, `between`, `min`, `max`, `matches`,
  `one_of`, `regex`, `boolean`.
- Pure logic, no UI dependency. Exported as `Validator`, `ValidationError`.

**HTTP cache / offline**

- `HttpCache` — disk-backed cache for GET responses, based on `Storage`.
- `HttpClient(cache=...)` parameter.
- `get_cached(url, ttl=300)` — returns cached response if fresh, stores
  new responses, falls back to stale cache on network failure (offline
  mode).
- `Response.from_cache` flag.

**Snapshot testing**

- `snapshot_path(test_file, name)` — resolves golden file path.
- `assert_snapshot(widget_or_tree, __file__, name=...)` — first run writes
  golden file to `snapshots/`; subsequent runs compare and raise
  `AssertionError` with diff on mismatch.
- `update=True` regenerates the golden file.

**App metadata**

- `App(version=, package=)` parameters.
- `app.info` dict with `name`, `version`, `package`, `platform`.

## [0.3.0] — 2026-07-29

Ten pieces of friction reported from building a real Pomodoro app, addressed
end to end.

### Added

**Layout**

- `Grid(columns=N)` — equal-width cells for cards, galleries and menus.
  Column widths are computed across the whole grid, so two stat cards stay
  aligned whatever they contain; `Row(weight=1)` could never guarantee that.
  Supports `spacing`, `row_spacing` and `column_spacing`.
- `Expanded(child, flex=n)` and `Flexible(child, flex=n)` — Flutter-style
  shares of the free space on the main axis, tight and loose respectively.
- `Divider()` — a hairline between sections, horizontal or vertical, with an
  optional `inset` and `thickness`.
- `SafeArea(content)` — pads content by the real window insets, per edge, so
  it clears the notch, status bar and gesture bar on any device.
- `Row`/`Column` accept `cross_align` (`start`, `center`, `end`, `stretch`),
  so children no longer align differently across the axis by accident.
- `Style` gains `min_width`, `max_width`, `min_height`, `max_height` and
  `aspect_ratio`. Contradictory bounds raise instead of clipping silently.

**Reactivity**

- Widgets redraw themselves. `self.counter.text = "5"` schedules a frame; so
  does `set_text()`, and the same applies to `value`, `checked`, `visible` and
  `enabled`. `app.render()` is no longer something you can forget.
- Redraws are coalesced: a UI callback runs inside an implicit batch, and
  `app.batch()` groups updates explicitly, so six changes still draw once.
  Setting an unchanged value draws nothing.
- `App(auto_render=False)` keeps the old manual behaviour; the first missed
  redraw in that mode logs a warning.

**Events**

- `screen.on(event, handler)` subscribes for the lifetime of the screen and is
  cancelled on unmount — including through `replace()` and `reset()`. Pushing
  a screen twice no longer runs its handler twice or keeps the old instance
  alive. `app.on(..., screen=...)` does the same from outside.

**Developer tooling**

- `pymobile watch` re-renders on every save. Change detection is content-based
  rather than mtime-based, because tmpfs and overlayfs report a coarse
  timestamp and quick saves would be missed. Editing an imported helper counts
  too; a syntax error is reported without ending the session.
- `pymobile run --gui` opens an interactive Tkinter window: buttons run their
  callbacks, switches and fields feed events back through the device code
  path, navigation works and a back button appears when the stack allows it.
  Trees are patched in place, so typing does not lose focus.
- `App.current()` returns the running application.

**Internationalisation**

- `pymobile.core.i18n`: JSON catalogues per language, `{}` interpolation,
  region → language → default fallback, and plural forms with
  `zero`/`one`/`few`/`many`/`other` — Ukrainian's 1 / 2-4 / 5+ pattern works,
  not just English. Missing keys render as the key and are logged once.
- `device_language()` reads the real system locale on Android, honouring
  Android 13 per-app language overrides, and environment variables elsewhere.
- `translations.install_gettext()` for projects with an existing `.mo`
  workflow. Exported as `t`, `translations`, `Translations`.

- `pymobile run --web` serves the interactive preview over HTTP instead of Tk,
  for remote machines, containers and phones on the same network. The page is
  built from the same serialised tree, and widget ids appear as `data-wid`
  attributes for the browser inspector.
- `translations.subscribe()` notifies listeners when the language changes;
  `App` uses it to rebuild the visible screen, so `translations.use("uk")`
  updates the UI immediately.

**Build**

- `pymobile build --minimal-stdlib` drops desktop-only stdlib packages
  (~1.7 MB) and `--no-ssl` drops OpenSSL and the CA bundle (~4.7 MB).
- `--no-ssl` now warns at build time when the sources use `HttpClient`, rather
  than shipping an APK that fails with "No module named *ssl*" on device.

### Fixed

- **APK size: 21.6 MB → 16.6 MB with no flags.** The official CPython Android
  runtime ships each support library twice — `libcrypto.so` and
  `libcrypto_python.so` are byte-identical, as are the ssl and sqlite3 pairs —
  and only the `_python` names appear in the extension modules' `DT_NEEDED`
  entries. The duplicates are no longer packaged. With both new flags the same
  app is 11.7 MB.
- The `config-3.14` stdlib exclude never matched the real directory name
  (`config-3.14-aarch64-linux-android`), so 262 KB of build headers shipped in
  every APK. Excludes now match by prefix.
- `set_interval()` no longer drifts: ticks are scheduled against a fixed
  timeline instead of pausing between runs, so a callback that takes 15 ms no
  longer pushes a 30 ms timer out to 45 ms. Deadlines missed while the device
  slept are skipped rather than fired as a burst.
  `drift_correction=False` restores the old behaviour.
- Widget ids no longer shift when an unrelated widget is added. A widget
  assigned to `self` in `build()` takes the attribute name (`self.counter` →
  `"counter"`); anonymous widgets are numbered per screen and per type.
- Plural lookup preferred `one` over `other` for counts above 1 when both were
  present.
- `Style(margin=...)` was silently ignored on device. `applyStyle()` runs while
  the view is still detached, so `getLayoutParams()` returned `null` and the
  margins were dropped; they are now written where the layout params are
  created. A widget's margin **adds** to its container's `spacing`, which is
  how to give one neighbour a different gap from the rest.
- `Style(width=...)`, `Style(height=...)` and `Style(elevation=...)` were
  documented but never implemented in the renderer. Sizes accept a number in
  dp or the names `"match"`/`"fill"`/`"wrap"`; elevation gets an opaque
  background so the shadow is actually visible.
- `ScrollView` laid its children out itself, ignoring margins and flex shares.
  It now reuses the same sizing rules as `Row`/`Column` and accepts `spacing`.
- A horizontal `ScrollView` was drawn as a vertical stack in both the ASCII
  and the GUI preview.

### Changed

- `Navigator.push`/`replace`/`reset` are generic, so `app.push(Details())`
  keeps its concrete type for type checkers and editors.
- `StubBridge` accepts `language=` and implements `device_language()`.
- The prebuilt `classes.dex` is rebuilt for the new widgets and the
  `deviceLanguage` entry point.

## [0.2.0] — 2026-07-29

### Added

**Timers**

- `app.set_interval(ms, callback)` and `app.set_timeout(ms, callback)` schedule
  work on background threads on every platform, so a clock or poller no longer
  needs `threading` boilerplate. Each returns a `TimerHandle` with `.cancel()`
  and `.cancelled`; all timers are cancelled automatically by `app.stop()`.
- New `pymobile.core.scheduler` module (`Scheduler`, `TimerHandle`), exported
  from the package root.

**Desktop preview**

- `pymobile preview` renders the first screen into a picture on the laptop —
  no emulator. `--png PATH` writes a raster image (needs Pillow), `--ids`
  annotates widgets with their id.
- `pymobile.core.ui.preview.render_ascii()` draws a real 2D layout in text
  (`Row` children sit side by side, `ProgressBar` and `Switch` show their
  state); `render_png()` produces an image. Both accept a live widget or a
  `to_dict` node.
- `StubBridge.last_tree` exposes the most recently rendered tree, which the
  preview command and tests read.

**Ergonomics**

- `Button.set_text()`, mirroring `Label.set_text()`.

### Fixed

- The missing `INTERNET` build warning no longer fires for apps that never use
  the network; the validator now scans the sources for `HttpClient` /
  `app.http` usage first.
- `pymobile.__version__` is now guarded by a test against `pyproject.toml`, so
  the package version cannot silently drift from the distribution version.
- Tests that read source files resolve paths via `__file__` instead of the
  working directory, so the suite passes from any directory (previously 3–9
  failures outside the repository root).

### Changed

- Tests that need the git-ignored `libpymobile.so` prebuilt bridge are now
  skipped, not failed, in a clean source checkout — `pytest` on a fresh clone
  reports green.
- Test count: 316 → 336.

## [0.1.1] — 2026-07-29

### Fixed

- Corrected the project's PyPI badges in the README.

## [0.1.0] — 2026-07-28

First public release.

### Added

**APK build**

- Native backend: `aapt2` → `d8` → `zipalign` → `apksigner`, producing a signed
  (v2+v3) APK that installs on a device.
- Embedded CPython 3.14 for arm64, using the official python.org builds.
- `pymobile setup-sdk` downloads JDK 17 and the Android SDK (~800 MB). The NDK
  is not required: a prebuilt JNI bridge ships with the package.
- Incremental cache — an unchanged rebuild finishes instantly.
- Reproducible output: identical inputs produce a byte-identical APK.

**UI**

- Native renderer: widgets become real Android views.
- Components: `Label`, `Button`, `TextInput`, `Image`, `Switch`, `ProgressBar`,
  `Spacer`.
- Containers: `Column`, `Row`, `ScrollView`, `Stack`.
- Styling: colours, fonts, padding, corner radius.
- Screens with lifecycle hooks and stack navigation; hardware back button.
- In-place view updates that preserve scroll position and keyboard focus.

**Android APIs**

- Local notifications with channels.
- Vibration: one-shot, patterns and six presets.
- Runtime permissions that wait for the user's answer.

**Networking**

- HTTP client on the standard library: GET/POST/PUT/DELETE, JSON, timeouts and
  retries with exponential backoff.
- A root certificate bundle is packaged into the APK, so HTTPS works
  immediately.

**Tooling**

- CLI: `init`, `build`, `run`, `info`, `clean`, `doctor`, `setup-sdk`.
- `python -m pymobile` as a fallback when the scripts directory is not on
  `PATH`.
- Build-time warning for permissions missing from the manifest.
- `StubBridge` for testing applications without an emulator.

**Packaging**

- Modern `pyproject.toml`, typed package (`py.typed`).
- 316 tests; `ruff` and `mypy --strict` report no issues.

### Known limitations

- Only `arm64-v8a` is supported.
- APK size is around 21 MB (interpreter and standard library).
- Minimum supported release is Android 5.0 (API 21).
