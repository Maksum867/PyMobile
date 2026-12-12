// Experimental PyMobile iOS: the bridge between the renderer's plain JSON
// dictionaries and SwiftUI.
//
// Widget trees arrive as `[String: Any]` from PythonRuntime, so every value is
// optional and of an unknown type: a missing key must never trap. JSON numbers
// come back as `NSNumber`, which bridges to both Double and Bool, so the
// booleans are read through CFBoolean first instead of `as? Bool`.

import SwiftUI

// MARK: - Colours

enum PMColor {
    /// Parse `#RGB`, `#RRGGBB` and Android's `#AARRGGBB` (alpha first).
    ///
    /// The alpha order is the one the Python side already writes for the
    /// Android renderer (`#1F000000` is a 12% black scrim); reading it as
    /// RGBA would turn every translucent surface opaque.
    static func parse(_ raw: Any?, fallback: Color = .clear) -> Color {
        guard let text = raw as? String else { return fallback }
        var digits = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard digits.hasPrefix("#") else { return fallback }
        digits = String(digits.dropFirst())
        guard let value = UInt64(digits, radix: 16) else { return fallback }
        switch digits.count {
        case 3:
            let r = (value >> 8) & 0xF
            let g = (value >> 4) & 0xF
            let b = value & 0xF
            return Color(
                .sRGB,
                red: Double(r * 17) / 255.0,
                green: Double(g * 17) / 255.0,
                blue: Double(b * 17) / 255.0
            )
        case 6:
            return Color(
                .sRGB,
                red: Double((value >> 16) & 0xFF) / 255.0,
                green: Double((value >> 8) & 0xFF) / 255.0,
                blue: Double(value & 0xFF) / 255.0
            )
        case 8:
            return Color(
                .sRGB,
                red: Double((value >> 16) & 0xFF) / 255.0,
                green: Double((value >> 8) & 0xFF) / 255.0,
                blue: Double(value & 0xFF) / 255.0,
                opacity: Double((value >> 24) & 0xFF) / 255.0
            )
        default:
            return fallback
        }
    }
}

// MARK: - JSON helpers

enum PMJSON {
    static func string(_ dict: [String: Any]?, _ key: String, default fallback: String = "") -> String {
        guard let value = dict?[key] else { return fallback }
        if value is NSNull { return fallback }
        if let text = value as? String { return text }
        if let number = value as? NSNumber { return number.stringValue }
        return fallback
    }

    static func double(_ dict: [String: Any]?, _ key: String, default fallback: Double? = nil) -> Double? {
        guard let value = dict?[key] else { return fallback }
        if let number = value as? NSNumber, !isBool(number) { return number.doubleValue }
        if let text = value as? String, let parsed = Double(text) { return parsed }
        return fallback
    }

    static func int(_ dict: [String: Any]?, _ key: String, default fallback: Int? = nil) -> Int? {
        guard let number = double(dict, key) else { return fallback }
        return Int(number.rounded())
    }

    static func bool(_ dict: [String: Any]?, _ key: String, default fallback: Bool = false) -> Bool {
        guard let value = dict?[key] else { return fallback }
        if let number = value as? NSNumber, isBool(number) { return number.boolValue }
        if let text = value as? String {
            switch text.lowercased() {
            case "true", "1", "yes": return true
            case "false", "0", "no", "": return false
            default: return fallback
            }
        }
        return fallback
    }

    static func dict(_ dict: [String: Any]?, _ key: String) -> [String: Any]? {
        dict?[key] as? [String: Any]
    }

    static func array(_ dict: [String: Any]?, _ key: String) -> [[String: Any]] {
        dict?[key] as? [[String: Any]] ?? []
    }

    static func strings(_ dict: [String: Any]?, _ key: String) -> [String] {
        guard let raw = dict?[key] as? [Any] else { return [] }
        return raw.map { item in
            if let text = item as? String { return text }
            if let number = item as? NSNumber { return number.stringValue }
            return ""
        }
    }

    static func numbers(_ dict: [String: Any]?, _ key: String) -> [Double] {
        guard let raw = dict?[key] as? [Any] else { return [] }
        return raw.compactMap { item in
            if let number = item as? NSNumber, !isBool(number) { return number.doubleValue }
            if let text = item as? String { return Double(text) }
            return nil
        }
    }

    /// JSON bools arrive as `NSNumber` too: distinguish them from 0/1 ints.
    static func isBool(_ number: NSNumber) -> Bool {
        CFGetTypeID(number) == CFBooleanGetTypeID()
    }
}

// MARK: - Edges

struct PMEdgeInsets {
    var left: CGFloat = 0
    var top: CGFloat = 0
    var right: CGFloat = 0
    var bottom: CGFloat = 0

    static let zero = PMEdgeInsets()

    /// `12`, `[12]`, `[v, h]`, `[top, right, bottom, left]` (CSS order) or a
    /// `{"left": …, "top": …}` mapping, which is what the Python side produces
    /// after `Insets` is normalised.
    init(json: Any?) {
        if let number = json as? NSNumber, !PMJSON.isBool(number) {
            let all = CGFloat(number.doubleValue)
            self.init(all: all)
            return
        }
        if let list = json as? [Any] {
            let values = list.compactMap { ($0 as? NSNumber).map { CGFloat($0.doubleValue) } }
            switch values.count {
            case 1:
                self.init(all: values[0])
            case 2:
                self.init(vertical: values[0], horizontal: values[1])
            case 4:
                self.left = values[3]
                self.top = values[0]
                self.right = values[1]
                self.bottom = values[2]
            default:
                self.init()
            }
            return
        }
        if let map = json as? [String: Any] {
            self.left = CGFloat((map["left"] as? NSNumber)?.doubleValue ?? 0)
            self.top = CGFloat((map["top"] as? NSNumber)?.doubleValue ?? 0)
            self.right = CGFloat((map["right"] as? NSNumber)?.doubleValue ?? 0)
            self.bottom = CGFloat((map["bottom"] as? NSNumber)?.doubleValue ?? 0)
            return
        }
        self.init()
    }

    init(all value: CGFloat) {
        left = value
        top = value
        right = value
        bottom = value
    }

    init(vertical: CGFloat, horizontal: CGFloat) {
        left = horizontal
        top = vertical
        right = horizontal
        bottom = vertical
    }
}

// MARK: - Style

/// The subset of `Style` the renderer can honour, resolved from the widget's
/// `style` dictionary. `nil` everywhere means "inherit", exactly like Python.
struct PMStyle {
    var background: Color?
    var foreground: Color?
    var gradient: PMGradient?
    var padding = PMEdgeInsets.zero
    var margin = PMEdgeInsets.zero
    var width: CGFloat?
    var height: CGFloat?
    var minWidth: CGFloat?
    var maxWidth: CGFloat?
    var minHeight: CGFloat?
    var maxHeight: CGFloat?
    var cornerRadius: CGFloat?
    var elevation: CGFloat?
    var borderWidth: CGFloat = 0
    var borderColor: Color?
    var opacity: Double = 1
    var fontSize: CGFloat?
    var bold = false
    var italic = false
    var fontFamily: String?
    var lineHeight: CGFloat?
    var letterSpacing: CGFloat?
    var maxLines: Int?
    var textAlign: String?
    var size: CGFloat?
    var aspectRatio: CGFloat?
    /// `weight` is Android's `layout_weight`: a child inside a Row/Column that
    /// claims a share of the free space. `> 0` means "grow".
    var weight: CGFloat = 0
    var textOverflow: String?
    var underline = false
    var strikethrough = false
    var textTransform: String?

    init(json: [String: Any]?) {
        guard let json else { return }
        background = (json["background"] as? String).map { PMColor.parse($0) }
        if let fg = json["color"] as? String { foreground = PMColor.parse(fg) }
        gradient = PMGradient(json: json["gradient"])
        padding = PMEdgeInsets(json: json["padding"])
        margin = PMEdgeInsets(json: json["margin"])
        width = PMJSON.double(json, "width")
        height = PMJSON.double(json, "height")
        minWidth = PMJSON.double(json, "min_width")
        maxWidth = PMJSON.double(json, "max_width")
        minHeight = PMJSON.double(json, "min_height")
        maxHeight = PMJSON.double(json, "max_height")
        cornerRadius = PMJSON.double(json, "corner_radius")
        elevation = PMJSON.double(json, "elevation")
        if let border = json["border"] as? [String: Any] {
            borderWidth = CGFloat(PMJSON.double(border, "width", default: 0) ?? 0)
            if let colour = border["color"] as? String { borderColor = PMColor.parse(colour) }
        }
        opacity = PMJSON.double(json, "opacity", default: 1) ?? 1
        fontSize = PMJSON.double(json, "font_size")
        bold = PMJSON.bool(json, "bold")
        italic = PMJSON.bool(json, "italic")
        fontFamily = json["font_family"] as? String
        lineHeight = PMJSON.double(json, "line_height")
        letterSpacing = PMJSON.double(json, "letter_spacing")
        maxLines = PMJSON.int(json, "max_lines")
        textAlign = json["align"] as? String
        // Icon and Avatar pass their edge as `size`.
        size = PMJSON.double(json, "size")
        aspectRatio = PMJSON.double(json, "aspect_ratio")
        weight = CGFloat(PMJSON.double(json, "weight", default: 0) ?? 0)
        textOverflow = json["text_overflow"] as? String
        underline = PMJSON.bool(json, "underline")
        strikethrough = PMJSON.bool(json, "strikethrough")
        textTransform = json["text_transform"] as? String
    }

    /// `true` when the style draws a surface of its own.
    var hasSurface: Bool {
        background != nil || gradient != nil || borderWidth > 0 || cornerRadius != nil || elevation != nil
    }

    /// `"fill"`/`"match"` mean "as wide as the parent", which SwiftUI spells
    /// `maxWidth: .infinity`; a number is a fixed length; `"wrap"` is natural.
    static func axis(_ value: Any?) -> PMLength {
        guard let value else { return .natural }
        if let text = value as? String {
            switch text.lowercased() {
            case "fill", "match", "match_parent": return .fill
            case "wrap", "wrap_content": return .natural
            default: return .natural
            }
        }
        if let number = value as? NSNumber, !PMJSON.isBool(number) {
            return .fixed(CGFloat(number.doubleValue))
        }
        return .natural
    }

    enum PMLength {
        case natural
        case fill
        case fixed(CGFloat)
    }

    var widthLength: PMLength { width.map { .fixed($0) } ?? .natural }
    var heightLength: PMLength { height.map { .fixed($0) } ?? .natural }

    // -- text ---------------------------------------------------------------

    func font(_ defaultSize: CGFloat = 15) -> Font {
        let size = fontSize ?? defaultSize
        var font: Font
        if let family = fontFamily, !family.isEmpty {
            let name = String(family.split(separator: ",").first ?? "").trimmingCharacters(in: .whitespaces)
            switch name.lowercased() {
            case "monospace", "mono": font = .system(size: size, design: .monospaced)
            case "serif": font = .system(size: size, design: .serif)
            default: font = .custom(name, size: size)
            }
        } else {
            font = .system(size: size)
        }
        if bold { font = font.bold() }
        if italic { font = font.italic() }
        return font
    }

    /// `uppercase`/`lowercase`/`capitalize`, applied before the text is built
    /// so the pattern is one place instead of every widget.
    func transform(_ value: String) -> String {
        switch (textTransform ?? "").lowercased() {
        case "uppercase": return value.uppercased()
        case "lowercase": return value.lowercased()
        case "capitalize": return value.capitalized
        default: return value
        }
    }

    var alignment: Alignment {
        switch (textAlign ?? "").lowercased() {
        case "center": return .center
        case "end", "right": return .trailing
        default: return .leading
        }
    }

    var multilineAlignment: TextAlignment {
        switch (textAlign ?? "").lowercased() {
        case "center": return .center
        case "end", "right": return .trailing
        default: return .leading
        }
    }

    /// SwiftUI has no "clip without a mark": both Python values cut the line at
    /// the same place, and `ellipsis` is the one it can spell.
    var truncation: Text.TruncationMode {
        .tail
    }

    /// A weighted child fills the free space along its parent's axis.
    var grows: Bool { weight > 0 }
}

struct PMGradient {
    struct Stop {
        let location: Double
        let colour: Color
    }

    var stops: [Stop] = []
    var direction: String = "to_bottom"

    init?(json: Any?) {
        guard let json = json as? [String: Any] else { return nil }
        let raw = json["stops"] as? [Any] ?? []
        stops = raw.compactMap { entry in
            guard let pair = entry as? [Any], pair.count == 2 else { return nil }
            let location = (pair[0] as? NSNumber)?.doubleValue ?? 0
            guard let colour = pair[1] as? String else { return nil }
            return Stop(location: location, colour: PMColor.parse(colour))
        }
        if stops.count < 2 { return nil }
        direction = (json["direction"] as? String) ?? "to_bottom"
    }

    var startPoint: UnitPoint {
        switch direction {
        case "to_right": return .leading
        case "to_left": return .trailing
        case "to_top": return .bottom
        case "to_bottom_right": return .topLeading
        case "to_top_right": return .bottomLeading
        case "to_bottom_left": return .topTrailing
        case "to_top_left": return .bottomTrailing
        default: return .top
        }
    }

    var endPoint: UnitPoint {
        switch direction {
        case "to_right": return .trailing
        case "to_left": return .leading
        case "to_top": return .top
        case "to_bottom_right": return .bottomTrailing
        case "to_top_right": return .topTrailing
        case "to_bottom_left": return .bottomLeading
        case "to_top_left": return .topLeading
        default: return .bottom
        }
    }

    var shader: LinearGradient {
        LinearGradient(
            gradient: Gradient(stops: stops.map { .init(color: $0.colour, location: $0.location) }),
            startPoint: startPoint,
            endPoint: endPoint
        )
    }
}
