// Experimental PyMobile SwiftUI host entry point for raw iOS device verification.
import SwiftUI

@main
struct PyMobileExperimentalApp: App {
    @StateObject private var runtime = PythonRuntime.shared

    var body: some Scene {
        WindowGroup {
            PyMobileRootView(runtime: runtime)
                .onAppear {
                    runtime.startIfNeeded()
                }
        }
    }
}

struct PyMobileRootView: View {
    @ObservedObject var runtime: PythonRuntime

    var body: some View {
        Group {
            if let root = runtime.rootNode {
                ScrollView {
                    PyMobileSwiftRenderer(node: root) { widgetId, kind, value in
                        runtime.sendEvent(widgetId: widgetId, kind: kind, value: value)
                    }
                    .padding(16)
                }
            } else {
                VStack(spacing: 12) {
                    ProgressView()
                    Text("Booting experimental CPython iOS runtime...")
                        .font(.footnote)
                        .foregroundColor(.secondary)
                }
            }
        }
    }
}
