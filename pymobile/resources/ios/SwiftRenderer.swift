// Experimental PyMobile iOS: JSON widget tree → SwiftUI.
//
// The Python side is the single source of truth: it resolves themes, layout
// shorthands, charts, icons and drawing primitives before the tree is sent. The
// renderer therefore never guesses — it maps `type` to a SwiftUI view and
// applies `style`. Anything it does not know renders its children, so a new
// Python widget degrades to a container instead of an empty hole.
//
// Every interactive view sends the event kinds the Python event loop already
// understands (`press`, `long_press`, `change`, `toggle`, `select`, `search`,
// `submit`, `swipe`), so no framework change is needed to wire a new control.

import SwiftUI
#if canImport(UIKit)
import UIKit
#endif

struct PyMobileWidgetNode: Identifiable {
    let id: String
    let type: String
    let props: [String: Any]
    let style: PMStyle
    let children: [PyMobileWidgetNode]
    /// `visible` and `enabled` are siblings of `props` in the JSON tree.
    let isVisible: Bool
    let isEnabled: Bool

    init(dict: [String: Any]) {
        self.id = PMJSON.string(dict, "id", default: UUID().uuidString)
        self.type = PMJSON.string(dict, "type", default: "Container")
        self.props = dict["props"] as? [String: Any] ?? [:]
        self.style = PMStyle(json: dict["style"] as? [String: Any])
        self.isVisible = PMJSON.bool(dict, "visible", default: true)
        self.isEnabled = PMJSON.bool(dict, "enabled", default: true)
        let rawChildren = dict["children"] as? [[String: Any]] ?? []
        self.children = rawChildren.map(PyMobileWidgetNode.init)
    }
}

struct PyMobileSwiftRenderer: View {
    let node: PyMobileWidgetNode
    let theme: PyMobileTheme
    let onEvent: (String, String, String) -> Void

    var body: some View {
        if !node.isVisible {
            EmptyView()
        } else {
            styled(content)
        }
    }

    // MARK: - Style application

    @ViewBuilder
    private func styled<V: View>(_ view: V) -> some View {
        let style = node.style
        let shaped = view
            .padding(EdgeInsets(
                top: style.padding.top,
                leading: style.padding.left,
                bottom: style.padding.bottom,
                trailing: style.padding.right
            ))
            .background(surface)
            .clipShape(shape)
            .overlay(borderOverlay)
            .shadow(
                color: Color.black.opacity(shadowOpacity),
                radius: CGFloat(style.elevation ?? 0) / 2,
                y: CGFloat(style.elevation ?? 0) / 3
            )
            .opacity(max(0, min(1, style.opacity)))
            .frameFor(style)

        shaped.padding(EdgeInsets(
            top: style.margin.top,
            leading: style.margin.left,
            bottom: style.margin.bottom,
            trailing: style.margin.right
        ))
    }

    @ViewBuilder
    private var surface: some View {
        if let gradient = node.style.gradient {
            gradient.shader
        } else if let background = node.style.background {
            background
        } else {
            Color.clear
        }
    }

    private var shape: AnyShape {
        let radius = node.style.cornerRadius ?? 0
        return AnyShape(RoundedRectangle(cornerRadius: radius, style: .continuous))
    }

    @ViewBuilder
    private var borderOverlay: some View {
        if node.style.borderWidth > 0 {
            RoundedRectangle(cornerRadius: node.style.cornerRadius ?? 0, style: .continuous)
                .stroke(
                    node.style.borderColor ?? Color.gray.opacity(0.6),
                    lineWidth: node.style.borderWidth
                )
        }
    }

    private var shadowOpacity: Double {
        guard let elevation = node.style.elevation, elevation > 0 else { return 0 }
        return min(0.28, Double(elevation) * 0.06) * (theme.isDark ? 1.6 : 1)
    }

    // MARK: - The view itself

    @ViewBuilder
    private var content: some View {
        switch node.type {
        // -- layout ---------------------------------------------------------
        case "Column", "Card", "Form", "Accordion", "SafeArea":
            VStack(alignment: alignment, spacing: spacing) { children }

        case "Row":
            HStack(alignment: .center, spacing: spacing) { children }

        case "SegmentedButtons", "RadioGroup", "BottomNavigation":
            if node.children.isEmpty && !PMJSON.strings(node.props, "options").isEmpty {
                PMOptionSelector(node: node, theme: theme, onEvent: onEvent)
            } else {
                HStack(alignment: .center, spacing: spacing) { children }
            }

        case "ScrollView":
            if PMJSON.bool(node.props, "horizontal") {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: spacing) { children }
                }
            } else {
                ScrollView(.vertical, showsIndicators: true) {
                    VStack(alignment: alignment, spacing: spacing) { children }
                }
            }

        case "List":
            ScrollView(.vertical, showsIndicators: true) {
                LazyVStack(alignment: alignment, spacing: spacing) { children }
            }

        case "Stack", "Container", "Carousel":
            ZStack(alignment: alignment) { children }

        case "Dialog":
            VStack(alignment: alignment, spacing: spacing) { children }
                .frame(maxWidth: .infinity)
                .padding(16)
                .background(theme.surface)
                .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                .shadow(color: .black.opacity(0.2), radius: 12, y: 4)

        case "Grid":
            PMGrid(columns: PMJSON.int(node.props, "columns", default: 2) ?? 2,
                   rowSpacing: CGFloat(PMJSON.double(node.props, "row_spacing", default: 0) ?? 0),
                   columnSpacing: CGFloat(PMJSON.double(node.props, "column_spacing", default: 0) ?? 0)) {
                children
            }

        case "Wrap":
            PMWrap(spacing: CGFloat(PMJSON.double(node.props, "spacing", default: 0) ?? 0)) {
                children
            }

        case "Expanded", "Flexible":
            children

        case "Spacer":
            Spacer(minLength: CGFloat(PMJSON.double(node.props, "size", default: 0) ?? 0))

        // -- text & labels ---------------------------------------------------
        case "Label":
            text(PMJSON.string(node.props, "text"))

        case "ProgressText":
            text(PMJSON.string(node.props, "text", default: PMJSON.string(node.props, "label")))

        case "Link":
            Button {
                if node.isEnabled { onEvent(node.id, "press", "") }
            } label: {
                text(PMJSON.string(node.props, "text"))
                    .foregroundColor(theme.primary)
                    .underline()
            }
            .buttonStyle(.plain)
            .disabled(!node.isEnabled)

        case "Button":
            PMButton(node: node, theme: theme, onEvent: onEvent)

        case "IconButton":
            Button {
                if node.isEnabled { onEvent(node.id, "press", "") }
            } label: {
                PMDrawingWidget(node: node)
                    .frame(
                        width: node.style.size ?? 24,
                        height: node.style.size ?? 24
                    )
                    .padding(8)
                    .background(Color.white.opacity(0.001))
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(!node.isEnabled)
            .accessibilityLabel(PMJSON.string(node.props, "label"))

        case "Chip":
            PMChip(node: node, theme: theme, onEvent: onEvent)

        case "ListTile":
            PMListTile(node: node, theme: theme, onEvent: onEvent)

        case "DataTable":
            PMDataTable(node: node, theme: theme)

        case "Divider":
            PMDivider(node: node, theme: theme)

        // -- input -----------------------------------------------------------
        case "TextInput", "SearchBar", "AutoComplete":
            PMTextField(node: node, theme: theme, onEvent: onEvent)

        case "Switch":
            // The binding has no local state on purpose: the switch shows what
            // Python says, and a tap asks Python to change it. A control that
            // moved on its own would disagree with the tree after a rejected
            // change (a disabled widget, a validator).
            Toggle(isOn: Binding(
                get: { PMJSON.bool(node.props, "checked") },
                set: { newValue in
                    if node.isEnabled {
                        onEvent(node.id, "toggle", newValue ? "true" : "false")
                    }
                }
            )) { EmptyView() }
            .labelsHidden()
            .disabled(!node.isEnabled)

        case "Checkbox":
            Button {
                if node.isEnabled { onEvent(node.id, "toggle", PMJSON.bool(node.props, "checked") ? "false" : "true") }
            } label: {
                HStack(spacing: 8) {
                    Image(systemName: PMJSON.bool(node.props, "checked") ? "checkmark.square.fill" : "square")
                        .foregroundColor(PMJSON.bool(node.props, "checked") ? theme.primary : theme.textMuted)
                        .font(.system(size: 20))
                    if !PMJSON.string(node.props, "text").isEmpty {
                        Text(PMJSON.string(node.props, "text")).font(node.style.font(15))
                            .foregroundColor(theme.text)
                    }
                }
            }
            .buttonStyle(.plain)
            .disabled(!node.isEnabled)

        case "RadioButton":
            HStack(spacing: 8) {
                Image(systemName: PMJSON.bool(node.props, "selected") ? "largecircle.fill.circle" : "circle")
                    .foregroundColor(PMJSON.bool(node.props, "selected") ? theme.primary : theme.textMuted)
                if !PMJSON.string(node.props, "text").isEmpty {
                    Text(PMJSON.string(node.props, "text")).foregroundColor(theme.text)
                }
            }
            .contentShape(Rectangle())
            .onTapGesture { if node.isEnabled { onEvent(node.id, "press", "") } }

        case "Slider":
            PMSlider(node: node, theme: theme, onEvent: onEvent)

        case "RangeSlider":
            PMRangeSlider(node: node, theme: theme, onEvent: onEvent)

        case "Stepper":
            PMStepper(node: node, theme: theme, onEvent: onEvent)

        case "Dropdown":
            PMDropdown(node: node, theme: theme, onEvent: onEvent)

        case "RatingBar":
            PMRatingBar(node: node, theme: theme, onEvent: onEvent)

        case "DatePicker":
            PMDatePicker(node: node, theme: theme, onEvent: onEvent, mode: .date)

        case "TimePicker":
            PMDatePicker(node: node, theme: theme, onEvent: onEvent, mode: .time)

        case "PageView":
            PMPageView(node: node, theme: theme, onEvent: onEvent)

        case "TabView":
            children

        // -- indicators & media ----------------------------------------------
        case "ProgressBar":
            ProgressView(value: progressValue)
                .tint(theme.primary)
                .frame(height: node.style.height)

        case "Image":
            PMImage(node: node, theme: theme)

        case "Avatar":
            PMAvatar(node: node, theme: theme)

        case "Badge":
            Text(PMJSON.string(node.props, "text"))
                .font(.system(size: 12, weight: .semibold))
                .foregroundColor(PMColor.parse(node.props["color"] as? String, fallback: .white))
                .padding(.horizontal, 6)
                .padding(.vertical, 2)
                .background(PMColor.parse(node.props["background"] as? String, fallback: theme.primary))
                .clipShape(Capsule())
                .frame(minWidth: 20)

        case "Skeleton":
            children

        case "Canvas":
            PMDrawingWidget(node: node)

        case "Chart":
            PMDrawingWidget(node: node)

        case "Icon":
            PMDrawingWidget(node: node)
                .accessibilityLabel(PMJSON.string(node.props, "label"))

        // -- unknown ---------------------------------------------------------
        default:
            // A widget this renderer does not know yet: show its children
            // rather than nothing, and say so once in the log.
            PMUnknownType(type: node.type) { children }
        }
    }

    private var progressValue: Double {
        let value = PMJSON.double(node.props, "value", default: 0) ?? 0
        let maximum = PMJSON.double(node.props, "maximum", default: 100) ?? 100
        guard maximum > 0 else { return 0 }
        return max(0, min(1, value / maximum))
    }

    private var children: some View {
        ForEach(node.children) { child in
            PyMobileSwiftRenderer(node: child, theme: theme, onEvent: onEvent)
        }
    }

    private var spacing: CGFloat {
        CGFloat(PMJSON.double(node.props, "spacing", default: 0) ?? 0)
    }

    private var alignment: HorizontalAlignment {
        switch (PMJSON.string(node.props, "align", default: "start")).lowercased() {
        case "center": return .center
        case "end": return .trailing
        default: return .leading
        }
    }

    private func text(_ value: String) -> some View {
        Text(node.style.transform(value))
            .font(node.style.font())
            .foregroundColor(node.style.foreground ?? theme.text)
            .multilineTextAlignment(node.style.multilineAlignment)
            .lineLimit(node.style.maxLines)
            .truncationMode(node.style.truncation)
            .lineSpacing(node.style.lineHeight ?? 0)
            .kerning(node.style.letterSpacing ?? 0)
            .underline(node.style.underline)
            .strikethrough(node.style.strikethrough)
            .aspectRatio(node.style.aspectRatio, contentMode: .fit)
            .frame(maxWidth: .infinity, alignment: node.style.alignment)
    }
}

// MARK: - Frame

private extension View {
    @ViewBuilder
    func frameFor(_ style: PMStyle) -> some View {
        self.frame(
            minWidth: style.minWidth,
            // A weighted child grows into the free space; a fixed width wins.
            maxWidth: style.width ?? style.maxWidth ?? (style.grows ? .infinity : nil),
            minHeight: style.minHeight,
            maxHeight: style.height ?? style.maxHeight ?? (style.grows ? .infinity : nil)
        )
    }
}

// MARK: - Small building blocks

private struct PMUnknownType<Content: View>: View {
    let type: String
    @ViewBuilder let content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 4) { content }
            .accessibilityLabel(Text("unsupported widget \(type)"))
    }
}

private struct PMButton: View {
    let node: PyMobileWidgetNode
    let theme: PyMobileTheme
    let onEvent: (String, String, String) -> Void

    private var variant: String { PMJSON.string(node.props, "variant", default: "primary") }

    private var background: Color {
        if let own = node.style.background { return own }
        switch variant {
        case "tonal": return theme.primary.opacity(0.16)
        case "outlined", "text": return .clear
        default: return theme.primary
        }
    }

    private var foreground: Color {
        if let own = node.style.foreground { return own }
        switch variant {
        case "tonal": return theme.primary
        case "outlined", "text": return theme.primary
        default: return theme.onPrimary
        }
    }

    var body: some View {
        Button {
            if node.isEnabled { onEvent(node.id, "press", "") }
        } label: {
            Text(PMJSON.string(node.props, "text", default: "Button"))
                .font(node.style.font())
                .foregroundColor(foreground)
                .padding(.horizontal, 16)
                .padding(.vertical, 10)
                .frame(maxWidth: .infinity)
                .background(background)
                .clipShape(RoundedRectangle(cornerRadius: node.style.cornerRadius ?? 8, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: node.style.cornerRadius ?? 8, style: .continuous)
                        .stroke(variant == "outlined" ? theme.primary : .clear, lineWidth: 1)
                )
        }
        .buttonStyle(.plain)
        .disabled(!node.isEnabled)
        .opacity(node.isEnabled ? 1 : 0.5)
    }
}

private struct PMChip: View {
    let node: PyMobileWidgetNode
    let theme: PyMobileTheme
    let onEvent: (String, String, String) -> Void

    var body: some View {
        let selected = PMJSON.bool(node.props, "selected")
        Button {
            if node.isEnabled { onEvent(node.id, "press", "") }
        } label: {
            Text(PMJSON.string(node.props, "text"))
                .font(.system(size: 13))
                .foregroundColor(selected ? theme.onPrimary : theme.text)
                .padding(.horizontal, 12)
                .padding(.vertical, 6)
                .background(selected ? theme.primary : theme.surface)
                .clipShape(Capsule())
                .overlay(Capsule().stroke(theme.textMuted.opacity(0.3), lineWidth: selected ? 0 : 1))
        }
        .buttonStyle(.plain)
        .disabled(!node.isEnabled)
    }
}

private struct PMDivider: View {
    let node: PyMobileWidgetNode
    let theme: PyMobileTheme

    var body: some View {
        let colour = PMColor.parse(node.props["color"] as? String, fallback: theme.textMuted.opacity(0.3))
        if PMJSON.bool(node.props, "vertical") {
            Rectangle()
                .fill(colour)
                .frame(width: CGFloat(PMJSON.double(node.props, "thickness", default: 1) ?? 1))
                .padding(.vertical, CGFloat(PMJSON.double(node.props, "inset", default: 0) ?? 0))
        } else {
            Rectangle()
                .fill(colour)
                .frame(height: CGFloat(PMJSON.double(node.props, "thickness", default: 1) ?? 1))
                .padding(.horizontal, CGFloat(PMJSON.double(node.props, "inset", default: 0) ?? 0))
        }
    }
}

private struct PMDataTable: View {
    let node: PyMobileWidgetNode
    let theme: PyMobileTheme

    var body: some View {
        let headers = PMJSON.strings(node.props, "headers")
        let rows = node.props["rows"] as? [Any] ?? []
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                ForEach(Array(headers.enumerated()), id: \.offset) { _, header in
                    Text(header)
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundColor(theme.text)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            .padding(.vertical, 8)
            Divider()
            ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                let cells = (row as? [Any] ?? []).map { cell -> String in
                    if let text = cell as? String { return text }
                    if let number = cell as? NSNumber { return number.stringValue }
                    return ""
                }
                HStack {
                    ForEach(Array(cells.enumerated()), id: \.offset) { _, cell in
                        Text(cell)
                            .font(.system(size: 13))
                            .foregroundColor(theme.text)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
                .padding(.vertical, 6)
                Divider()
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

private struct PMListTile: View {
    let node: PyMobileWidgetNode
    let theme: PyMobileTheme
    let onEvent: (String, String, String) -> Void

    var body: some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text(PMJSON.string(node.props, "title"))
                    .font(.system(size: 16))
                    .foregroundColor(theme.text)
                let subtitle = PMJSON.string(node.props, "subtitle")
                if !subtitle.isEmpty {
                    Text(subtitle)
                        .font(.system(size: 13))
                        .foregroundColor(theme.textMuted)
                }
            }
            Spacer()
            let trailing = PMJSON.string(node.props, "trailing")
            if !trailing.isEmpty {
                Text(trailing).foregroundColor(theme.textMuted)
            }
        }
        .padding(.vertical, 10)
        .contentShape(Rectangle())
        .onTapGesture { if node.isEnabled { onEvent(node.id, "press", "") } }
        .onLongPressGesture { if node.isEnabled { onEvent(node.id, "long_press", "") } }
    }
}

// MARK: - Input widgets

private struct PMTextField: View {
    let node: PyMobileWidgetNode
    let theme: PyMobileTheme
    let onEvent: (String, String, String) -> Void

    @State private var text: String = ""

    private var isPassword: Bool { PMJSON.bool(node.props, "password") }
    private var isMultiline: Bool { PMJSON.bool(node.props, "multiline") }

    var body: some View {
        let placeholder = PMJSON.string(node.props, "placeholder")
        Group {
            if isMultiline {
                TextEditor(text: $text)
                    .frame(minHeight: 80)
            } else if isPassword {
                SecureField(placeholder, text: $text)
            } else {
                TextField(placeholder, text: $text)
            }
        }
        .textFieldStyle(.roundedBorder)
        .autocorrectionDisabled()
        .textInputAutocapitalization(.never)
        .disabled(!node.isEnabled)
        .onAppear { text = PMJSON.string(node.props, "value") }
        // The Python side bumps `revision` when it replaces the value itself;
        // adopting it keeps the field from overwriting programmatic updates
        // with a stale local copy.
        .pmOnChange(of: PMJSON.int(node.props, "revision", default: 0) ?? 0) { _ in
            text = PMJSON.string(node.props, "value")
        }
        .pmOnChange(of: text) { newValue in
            if node.isEnabled { onEvent(node.id, "change", newValue) }
        }
        .onSubmit { if node.isEnabled { onEvent(node.id, "submit", "") } }
    }
}

private struct PMSlider: View {
    let node: PyMobileWidgetNode
    let theme: PyMobileTheme
    let onEvent: (String, String, String) -> Void

    @State private var value: Double = 0

    var body: some View {
        let minimum = PMJSON.double(node.props, "minimum", default: 0) ?? 0
        let maximum = PMJSON.double(node.props, "maximum", default: 1) ?? 1
        Slider(value: $value, in: minimum...max(maximum, minimum + 0.0001))
            .tint(theme.primary)
            .disabled(!node.isEnabled)
            .onAppear { value = PMJSON.double(node.props, "value", default: minimum) ?? minimum }
            .pmOnChange(of: value) { newValue in
                // `change` is what the Python event loop forwards to
                // `_ui_set_value`, so the callback sees a string like the
                // Android renderer sends.
                if node.isEnabled { onEvent(node.id, "change", String(newValue)) }
            }
            .pmOnChange(of: PMJSON.double(node.props, "value", default: minimum) ?? minimum) { newValue in
                value = newValue
            }
    }
}

private struct PMRangeSlider: View {
    let node: PyMobileWidgetNode
    let theme: PyMobileTheme
    let onEvent: (String, String, String) -> Void

    @State private var low: Double = 0
    @State private var high: Double = 1

    var body: some View {
        let minimum = PMJSON.double(node.props, "minimum", default: 0) ?? 0
        let maximum = PMJSON.double(node.props, "maximum", default: 100) ?? 100
        VStack(alignment: .leading, spacing: 4) {
            let label = PMJSON.string(node.props, "label")
            if !label.isEmpty {
                Text(label).font(.system(size: 13)).foregroundColor(theme.textMuted)
            }
            Slider(value: $low, in: minimum...max(maximum, minimum + 0.0001)) { editing in
                if !editing && node.isEnabled { onEvent(node.id, "change", "\(low),\(high)") }
            }
            Slider(value: $high, in: minimum...max(maximum, minimum + 0.0001))
        }
        .disabled(!node.isEnabled)
        .onAppear {
            low = PMJSON.double(node.props, "low", default: minimum) ?? minimum
            high = PMJSON.double(node.props, "high", default: maximum) ?? maximum
        }
    }
}

private struct PMStepper: View {
    let node: PyMobileWidgetNode
    let theme: PyMobileTheme
    let onEvent: (String, String, String) -> Void

    var body: some View {
        HStack(spacing: 12) {
            Button {
                if node.isEnabled { onEvent(node.id, "decrement", "") }
            } label: {
                Image(systemName: "minus.circle").font(.system(size: 22))
            }
            .disabled(!node.isEnabled)
            Text("\(PMJSON.int(node.props, "value", default: 0) ?? 0)")
                .font(.system(size: 16, design: .monospaced))
                .frame(minWidth: 40)
            Button {
                if node.isEnabled { onEvent(node.id, "increment", "") }
            } label: {
                Image(systemName: "plus.circle").font(.system(size: 22))
            }
            .disabled(!node.isEnabled)
        }
        .buttonStyle(.plain)
        .foregroundColor(theme.primary)
    }
}

private struct PMDropdown: View {
    let node: PyMobileWidgetNode
    let theme: PyMobileTheme
    let onEvent: (String, String, String) -> Void

    var body: some View {
        let options = PMJSON.strings(node.props, "options")
        let labels = PMJSON.strings(node.props, "labels")
        let shown = labels.count == options.count ? labels : options
        let current = PMJSON.string(node.props, "value")
        Menu {
            ForEach(Array(options.enumerated()), id: \.offset) { index, option in
                Button(shown[index]) {
                    if node.isEnabled { onEvent(node.id, "select", option) }
                }
            }
        } label: {
            HStack {
                Text(current.isEmpty ? (shown.first ?? "Select") : current)
                    .foregroundColor(theme.text)
                Spacer()
                Image(systemName: "chevron.down").foregroundColor(theme.textMuted)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            .background(theme.surface)
            .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
        }
        .disabled(!node.isEnabled)
    }
}

private struct PMRatingBar: View {
    let node: PyMobileWidgetNode
    let theme: PyMobileTheme
    let onEvent: (String, String, String) -> Void

    var body: some View {
        let maxStars = PMJSON.int(node.props, "maximum", default: 5) ?? 5
        let rating = PMJSON.double(node.props, "rating", default: 0) ?? 0
        HStack(spacing: 4) {
            ForEach(0..<maxStars, id: \.self) { index in
                Button {
                    if node.isEnabled { onEvent(node.id, "change", String(index + 1)) }
                } label: {
                    Image(systemName: Double(index) < rating ? "star.fill" : "star")
                        .foregroundColor(theme.primary)
                }
                .buttonStyle(.plain)
            }
        }
        .disabled(!node.isEnabled)
    }
}

private struct PMDatePicker: View {
    enum Mode { case date, time }

    let node: PyMobileWidgetNode
    let theme: PyMobileTheme
    let onEvent: (String, String, String) -> Void
    let mode: Mode

    @State private var date = Date()

    private static let dateFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.dateFormat = "yyyy-MM-dd"
        formatter.locale = Locale(identifier: "en_US_POSIX")
        return formatter
    }()

    private static let timeFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.dateFormat = "HH:mm"
        formatter.locale = Locale(identifier: "en_US_POSIX")
        return formatter
    }()

    var body: some View {
        Group {
            if mode == .date {
                DatePicker("", selection: $date, displayedComponents: .date)
            } else {
                DatePicker("", selection: $date, displayedComponents: .hourAndMinute)
            }
        }
        .labelsHidden()
        .disabled(!node.isEnabled)
        .onAppear(perform: adopt)
        .pmOnChange(of: date) { newValue in
            guard node.isEnabled else { return }
            let formatter = mode == .date ? Self.dateFormatter : Self.timeFormatter
            onEvent(node.id, "change", formatter.string(from: newValue))
        }
    }

    private func adopt() {
        let formatter = mode == .date ? Self.dateFormatter : Self.timeFormatter
        if let parsed = formatter.date(from: PMJSON.string(node.props, "value")) {
            date = parsed
        }
    }
}

private struct PMPageView: View {
    let node: PyMobileWidgetNode
    let theme: PyMobileTheme
    let onEvent: (String, String, String) -> Void

    @State private var index = 0

    var body: some View {
        let count = max(PMJSON.int(node.props, "item_count", default: node.children.count) ?? node.children.count, 1)
        VStack(spacing: 6) {
            TabView(selection: $index) {
                ForEach(Array(node.children.enumerated()), id: \.offset) { position, child in
                    PyMobileSwiftRenderer(node: child, theme: theme, onEvent: onEvent)
                        .tag(position)
                }
            }
            .tabViewStyle(.page(indexDisplayMode: count > 1 ? .always : .never))
            .frame(height: node.style.height ?? 220)
            .pmOnChange(of: index) { newValue in
                if node.isEnabled { onEvent(node.id, "select", String(newValue)) }
            }
            if count > 1 {
                HStack(spacing: 6) {
                    ForEach(0..<count, id: \.self) { dot in
                        Circle()
                            .fill(dot == index ? theme.primary : theme.textMuted.opacity(0.35))
                            .frame(width: 7, height: 7)
                    }
                }
            }
        }
    }
}

// MARK: - Grid, Wrap and option rows

/// `Grid` places its children in equal columns. SwiftUI's `LazyVGrid` needs a
/// `GridItem` list and the child count is known, so the row math stays here.
private struct PMGrid<Content: View>: View {
    let columns: Int
    let rowSpacing: CGFloat
    let columnSpacing: CGFloat
    @ViewBuilder let content: Content

    private var items: [GridItem] {
        Array(repeating: GridItem(.flexible(), spacing: columnSpacing), count: max(columns, 1))
    }

    var body: some View {
        LazyVGrid(columns: items, alignment: .leading, spacing: rowSpacing) { content }
    }
}

/// `Wrap` breaks a row when it runs out of width. SwiftUI has no flow layout
/// before iOS 16's `Layout`, so this measures each child with `ViewThatFits`
/// fallback: a `HStack` inside a horizontal `ScrollView` is the honest
/// approximation, and it never clips a child.
private struct PMWrap<Content: View>: View {
    let spacing: CGFloat
    @ViewBuilder let content: Content

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(alignment: .top, spacing: spacing) { content }
        }
    }
}

/// A row of exclusive options (`SegmentedButtons`, `RadioGroup`,
/// `BottomNavigation`). Python sends `options` + `value`; a tap reports
/// `select`, which the event loop routes to `_ui_select`.
private struct PMOptionSelector: View {
    let node: PyMobileWidgetNode
    let theme: PyMobileTheme
    let onEvent: (String, String, String) -> Void

    var body: some View {
        let options = PMJSON.strings(node.props, "options")
        let labels = PMJSON.strings(node.props, "labels")
        let shown = labels.count == options.count ? labels : options
        let current = PMJSON.string(node.props, "value")
        let stacked = node.type == "BottomNavigation"

        Group {
            if stacked {
                HStack(spacing: 0) {
                    ForEach(Array(options.enumerated()), id: \.offset) { index, option in
                        tab(option: option, label: shown[index], selected: option == current)
                    }
                }
                .padding(.vertical, 6)
                .background(theme.surface)
            } else {
                HStack(spacing: 0) {
                    ForEach(Array(options.enumerated()), id: \.offset) { index, option in
                        segment(option: option, label: shown[index], selected: option == current,
                                first: index == 0, last: index == options.count - 1)
                    }
                }
                .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
            }
        }
        .disabled(!node.isEnabled)
    }

    private func segment(option: String, label: String, selected: Bool, first: Bool, last: Bool) -> some View {
        Button {
            if node.isEnabled { onEvent(node.id, "select", option) }
        } label: {
            Text(label)
                .font(.system(size: 13, weight: selected ? .semibold : .regular))
                .foregroundColor(selected ? theme.onPrimary : theme.text)
                .frame(maxWidth: .infinity)
                .padding(.vertical, 8)
                .background(selected ? theme.primary : theme.surface)
                .overlay(Rectangle().stroke(theme.textMuted.opacity(0.25), lineWidth: 0.5))
        }
        .buttonStyle(.plain)
    }

    private func tab(option: String, label: String, selected: Bool) -> some View {
        Button {
            if node.isEnabled { onEvent(node.id, "select", option) }
        } label: {
            VStack(spacing: 2) {
                Text(label)
                    .font(.system(size: 12, weight: selected ? .semibold : .regular))
                    .foregroundColor(selected ? theme.primary : theme.textMuted)
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 4)
        }
        .buttonStyle(.plain)
    }
}

// MARK: - Media

private struct PMImage: View {
    let node: PyMobileWidgetNode
    let theme: PyMobileTheme

    var body: some View {
        let source = PMJSON.string(node.props, "source")
        Group {
            if let local = PMLocalAsset.image(named: source) {
                local.resizable().aspectRatio(contentMode: fitMode)
            } else if let url = URL(string: source), url.scheme == "http" || url.scheme == "https" {
                AsyncImage(url: url) { phase in
                    switch phase {
                    case .success(let image): image.resizable().aspectRatio(contentMode: fitMode)
                    case .failure: placeholder
                    default: ProgressView()
                    }
                }
            } else {
                placeholder
            }
        }
        .frame(
            width: node.style.width,
            height: node.style.height
        )
    }

    private var fitMode: ContentMode {
        PMJSON.string(node.props, "fit", default: "contain") == "cover" ? .fill : .fit
    }

    private var placeholder: some View {
        ZStack {
            theme.surface
            Image(systemName: "photo").foregroundColor(theme.textMuted)
        }
    }
}

private struct PMAvatar: View {
    let node: PyMobileWidgetNode
    let theme: PyMobileTheme

    var body: some View {
        let size = CGFloat(PMJSON.double(node.props, "size", default: 48) ?? 48)
        let source = PMJSON.string(node.props, "source")
        Group {
            if !source.isEmpty, let local = PMLocalAsset.image(named: source) {
                local.resizable().aspectRatio(contentMode: .fill)
            } else {
                ZStack {
                    PMColor.parse(node.props["background"] as? String, fallback: theme.primary)
                    Text(PMJSON.string(node.props, "text"))
                        .font(.system(size: size * 0.4, weight: .semibold))
                        .foregroundColor(PMColor.parse(node.props["color"] as? String, fallback: .white))
                }
            }
        }
        .frame(width: size, height: size)
        .clipShape(Circle())
    }
}

/// Resources are copied into `AppBundle` next to the Python sources, so an
/// image path from the app is resolved there first.
enum PMLocalAsset {
    static func image(named path: String) -> Image? {
        guard !path.isEmpty else { return nil }
        let candidates = [
            Bundle.main.resourceURL?.appendingPathComponent("AppBundle").appendingPathComponent(path),
            Bundle.main.bundleURL.appendingPathComponent(path),
        ].compactMap { $0 }
        for candidate in candidates where FileManager.default.fileExists(atPath: candidate.path) {
            if let data = try? Data(contentsOf: candidate), let ui = UIImage(data: data) {
                return Image(uiImage: ui)
            }
        }
        return nil
    }
}
