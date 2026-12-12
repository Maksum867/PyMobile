// Experimental PyMobile iOS: the theme the Python side ships with every frame.
//
// `App.render()` already resolves the palette (`Theme.as_dict()` plus `dark`)
// and the JSON carries it, so the renderer never invents colours — it reads
// the same names the Android renderer reads.

import SwiftUI

struct PyMobileTheme: Equatable {
    var name: String
    var isDark: Bool
    var primary: Color
    var onPrimary: Color
    var accent: Color
    var background: Color
    var surface: Color
    var text: Color
    var textMuted: Color
    var success: Color
    var warning: Color
    var error: Color

    static let light = PyMobileTheme(json: nil)

    init(json: [String: Any]?) {
        let colours = json ?? [:]
        func colour(_ key: String, _ fallback: Color) -> Color {
            guard let raw = colours[key] as? String else { return fallback }
            return PMColor.parse(raw, fallback: fallback)
        }
        isDark = PMJSON.bool(colours, "dark")
        name = isDark ? "dark" : "light"
        primary = colour("PRIMARY", Color(red: 0.247, green: 0.318, blue: 0.709))
        onPrimary = colour("ON_PRIMARY", .white)
        accent = colour("ACCENT", Color(red: 1.0, green: 0.251, blue: 0.506))
        background = colour("BACKGROUND", isDark ? Color(red: 0.07, green: 0.07, blue: 0.07) : .white)
        surface = colour("SURFACE", isDark ? Color(red: 0.12, green: 0.12, blue: 0.12) : Color(white: 0.96))
        text = colour("TEXT", isDark ? Color(white: 0.93) : Color(white: 0.13))
        textMuted = colour("TEXT_MUTED", isDark ? Color(white: 0.62) : Color(white: 0.44))
        success = colour("SUCCESS", Color(red: 0.18, green: 0.49, blue: 0.20))
        warning = colour("WARNING", Color(red: 0.98, green: 0.66, blue: 0.15))
        error = colour("ERROR", Color(red: 0.78, green: 0.16, blue: 0.16))
    }
}

extension View {
    /// One `onChange` spelling for iOS 16 and 17+: the two-parameter closure is
    /// the iOS 17 API, the single-parameter one is what iOS 16 has (and is
    /// deprecated, not removed, on 17).
    @ViewBuilder
    func pmOnChange<V: Equatable>(of value: V, perform action: @escaping (V) -> Void) -> some View {
        if #available(iOS 17, *) {
            self.onChange(of: value) { _, newValue in action(newValue) }
        } else {
            self.onChange(of: value) { newValue in action(newValue) }
        }
    }
}
