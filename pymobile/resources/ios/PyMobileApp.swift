// Experimental PyMobile iOS: the SwiftUI host.
//
// A thin shell around the renderer: start Python once, draw whatever tree it
// sends, and pass touches back. Everything else — navigation, themes, state
// saving — stays in Python, so the two platforms keep one behaviour.

import SwiftUI

@main
struct PyMobileExperimentalApp: App {
    @StateObject private var runtime = PythonRuntime.shared
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            PyMobileRootView(runtime: runtime)
                .onAppear { runtime.startIfNeeded() }
        }
        .onChange(of: scenePhase) { phase in
            runtime.handleScenePhase(phase)
        }
    }
}

struct PyMobileRootView: View {
    @ObservedObject var runtime: PythonRuntime

    var body: some View {
        Group {
            if let failure = runtime.failure {
                PyMobileFailureView(message: failure)
            } else if let root = runtime.rootNode {
                PyMobileScreen(root: root, runtime: runtime)
            } else {
                PyMobileBootView(status: runtime.statusText)
            }
        }
        .preferredColorScheme(runtime.theme.isDark ? .dark : .light)
    }
}

/// The rendered screen plus the app bar the Python side asks for.
private struct PyMobileScreen: View {
    let root: PyMobileWidgetNode
    @ObservedObject var runtime: PythonRuntime

    var body: some View {
        NavigationStack {
            ScrollView {
                PyMobileSwiftRenderer(
                    node: root,
                    theme: runtime.theme,
                    onEvent: { widgetId, kind, value in
                        runtime.sendEvent(widgetId: widgetId, kind: kind, value: value)
                    }
                )
                .padding(16)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .background(runtime.theme.background)
            .navigationTitle(runtime.appTitle)
            .navigationBarTitleDisplayMode(.inline)
        }
    }
}

private struct PyMobileBootView: View {
    let status: String

    var body: some View {
        VStack(spacing: 12) {
            ProgressView()
            Text(status.isEmpty ? "Starting…" : status)
                .font(.footnote)
                .foregroundColor(.secondary)
                .multilineTextAlignment(.center)
        }
        .padding(24)
    }
}

private struct PyMobileFailureView: View {
    let message: String

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Label("PyMobile could not start", systemImage: "exclamationmark.triangle.fill")
                .font(.headline)
                .foregroundColor(.orange)
            Text(message)
                .font(.system(.footnote, design: .monospaced))
                .textSelection(.enabled)
            Text("This is the experimental iOS backend. See the README section "
                 + "\"iOS (experimental)\" for the supported build steps.")
                .font(.caption)
                .foregroundColor(.secondary)
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
