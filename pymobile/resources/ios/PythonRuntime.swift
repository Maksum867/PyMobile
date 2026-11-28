// Experimental CPython iOS (PEP 730 Python.xcframework) host bridge.
import Foundation
import Combine

final class PythonRuntime: ObservableObject {
    static let shared = PythonRuntime()

    @Published var rootNode: PyMobileWidgetNode?
    private var started = false
    private var pendingEvents: [(String, String, String)] = []
    private let lock = NSLock()

    private init() {}

    func startIfNeeded() {
        lock.lock()
        guard !started else {
            lock.unlock()
            return
        }
        started = true
        lock.unlock()

        // Experimental hook: locate bundled Python sources under Bundle.main.resourceURL/AppBundle
        // and initialize CPython when Python.xcframework is linked in Xcode.
        if let bundleURL = Bundle.main.resourceURL?.appendingPathComponent("AppBundle") {
            setenv("PYMOBILE_IOS_BUNDLE", bundleURL.path, 1)
        }
    }

    func updateTree(jsonString: String) {
        guard let data = jsonString.data(using: .utf8),
              let raw = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return
        }
        let target = (raw["root"] as? [String: Any]) ?? raw
        let node = PyMobileWidgetNode(dict: target)
        DispatchQueue.main.async {
            self.rootNode = node
        }
    }

    func sendEvent(widgetId: String, kind: String, value: String) {
        lock.lock()
        pendingEvents.append((widgetId, kind, value))
        lock.unlock()
    }

    func popEvent() -> (String, String, String)? {
        lock.lock()
        defer { lock.unlock() }
        return pendingEvents.isEmpty ? nil : pendingEvents.removeFirst()
    }
}
