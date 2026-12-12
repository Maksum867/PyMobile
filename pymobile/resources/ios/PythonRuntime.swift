// Experimental PyMobile iOS: the CPython host the SwiftUI app talks to.
//
// CPython runs on its own thread (it must: UIKit owns the main one, and the
// Python event loop blocks waiting for touches). This class owns the bridge
// between the two worlds:
//
//   Python → SwiftUI : `pymobile_ios_set_tree_callback` → `updateTree(_:)`
//   SwiftUI → Python : `sendEvent(_:_:_:)` → `pymobile_ios_push_event`
//
// Both directions only touch `@Published` state on the main queue, which is
// what SwiftUI requires.

import Combine
import Foundation
import SwiftUI
#if canImport(UIKit)
import UIKit
#endif

final class PythonRuntime: ObservableObject {
    static let shared = PythonRuntime()

    @Published private(set) var rootNode: PyMobileWidgetNode?
    @Published private(set) var theme = PyMobileTheme.light
    @Published private(set) var isRunning = false
    @Published private(set) var statusText = "Booting experimental CPython iOS runtime…"
    @Published private(set) var failure: String?
    @Published private(set) var appTitle = ""

    private var started = false

    private init() {}

    // MARK: - Lifecycle

    /// Start CPython once. `bundleDir` is the `AppBundle` directory the build
    /// step copied next to the Python sources.
    func startIfNeeded() {
        guard !started else { return }
        started = true

        guard let resources = Bundle.main.resourceURL else {
            failure = "the app bundle has no resource directory"
            return
        }
        let bundleDir = resources.appendingPathComponent("AppBundle")
        let appDir = bundleDir.appendingPathComponent("app")

        guard FileManager.default.fileExists(atPath: appDir.path) else {
            failure = "no Python sources at \(appDir.path): rebuild with `pymobile build --platform ios`"
            return
        }

        pymobile_ios_set_tree_callback { payload in
            guard let payload, let data = String(cString: payload).data(using: .utf8) else { return }
            PythonRuntime.shared.updateTree(data)
        }
        pymobile_ios_set_error_callback { message in
            let text = message.map { String(cString: $0) } ?? "unknown error"
            DispatchQueue.main.async {
                PythonRuntime.shared.failure = text
                PythonRuntime.shared.statusText = "Python stopped"
            }
        }

        var error: UnsafeMutablePointer<CChar>?
        let rc = pymobile_ios_start(
            bundleDir.appendingPathComponent("stdlib").path,
            appDir.path,
            "main.py",
            &error
        )
        if rc != 0 {
            let message = error.map { String(cString: $0) } ?? "could not start CPython"
            if let error { pymobile_ios_free_string(error) }
            failure = message
            statusText = "Python is not running"
            return
        }
        statusText = "Starting Python…"
        // The interpreter reports readiness with its first frame, which is a
        // better signal than a timer: `App.run()` renders before it blocks.
    }

    func stop() {
        pymobile_ios_stop()
        DispatchQueue.main.async { self.isRunning = false }
    }

    /// Bridge SwiftUI's scene phases onto the events `App` already handles.
    ///
    /// The interpreter is *not* stopped when the app goes to the background:
    /// CPython has no supported suspend on iOS, and killing it would throw away
    /// the app's in-memory state. Instead the framework is told what happened,
    /// exactly as Android tells it, so `App.save_state()`, `Screen.on_stop()`
    /// and the tracked widget values behave the same on both platforms:
    ///
    ///   background / inactive → ``__lifecycle__``/``save_state`` + ``stop``
    ///   active                → ``__lifecycle__``/``resume``
    ///
    /// `SNACKBAR_ID` is not involved; the lifecycle value travels in the event's
    /// value slot, which is what `App._lifecycle` reads.
    func handleScenePhase(_ phase: ScenePhase) {
        switch phase {
        case .background, .inactive:
            // `save_state` first: it persists widget values without running
            // `on_stop()` twice, which is what iOS's own snapshot needs.
            sendLifecycle("save_state")
            sendLifecycle("stop")
        case .active:
            sendLifecycle("resume")
        @unknown default:
            break
        }
    }

    /// The lifecycle kind, as the framework names it (``App.LIFECYCLE_EVENT``).
    ///
    /// Hard-coding `"__lifecycle__"` here would mean two sources of truth for a
    /// string that decides whether the app saves its state. The app target
    /// writes the constant into `Lifecycle.swift` at build time from Python, so
    /// this file never guesses.
    private var lifecycleKind: String {
        PyMobileLifecycle.eventKind
    }

    private func sendLifecycle(_ value: String) {
        // The widget id is unused for lifecycle events; `App._event_loop` reads
        // the kind and the value.
        sendEvent(widgetId: "", kind: lifecycleKind, value: value)
    }

    // MARK: - Python → SwiftUI

    /// One frame from Python: `{screen, type, id, props, children, theme, chrome}`.
    func updateTree(_ data: Data) {
        guard
            let raw = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
        else { return }

        let node = PyMobileWidgetNode(dict: raw)
        let theme = PyMobileTheme(json: raw["theme"] as? [String: Any])
        var title = ""
        if let chrome = raw["chrome"] as? [String: Any] {
            title = chrome["title"] as? String ?? ""
        }

        DispatchQueue.main.async {
            self.rootNode = node
            self.theme = theme
            self.appTitle = title
            self.isRunning = true
            self.statusText = ""
        }
    }

    // MARK: - SwiftUI → Python

    func sendEvent(widgetId: String, kind: String, value: String) {
        pymobile_ios_push_event(widgetId, kind, value)
    }
}
