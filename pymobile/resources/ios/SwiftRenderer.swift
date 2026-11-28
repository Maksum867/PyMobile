// Experimental SwiftUI JSON-to-View renderer for PyMobile widget trees.
import SwiftUI

struct PyMobileWidgetNode: Identifiable {
    let id: String
    let type: String
    let props: [String: Any]
    let style: [String: Any]
    let children: [PyMobileWidgetNode]

    init(dict: [String: Any]) {
        self.id = dict["id"] as? String ?? UUID().uuidString
        self.type = dict["type"] as? String ?? "Container"
        self.props = dict["props"] as? [String: Any] ?? [:]
        self.style = dict["style"] as? [String: Any] ?? [:]
        let rawChildren = dict["children"] as? [[String: Any]] ?? []
        self.children = rawChildren.map(PyMobileWidgetNode.init)
    }
}

struct PyMobileSwiftRenderer: View {
    let node: PyMobileWidgetNode
    let onEvent: (String, String, String) -> Void

    var body: some View {
        switch node.type {
        case "Column", "SafeArea":
            VStack(alignment: .leading, spacing: spacingValue) {
                ForEach(node.children) { child in
                    PyMobileSwiftRenderer(node: child, onEvent: onEvent)
                }
            }
        case "Row":
            HStack(spacing: spacingValue) {
                ForEach(node.children) { child in
                    PyMobileSwiftRenderer(node: child, onEvent: onEvent)
                }
            }
        case "Label":
            Text(node.props["text"] as? String ?? "")
                .frame(maxWidth: .infinity, alignment: .leading)
        case "Button":
            Button(node.props["text"] as? String ?? "Button") {
                onEvent(node.id, "press", "")
            }
            .buttonStyle(.borderedProminent)
        case "TextInput", "SearchBar":
            PyMobileTextFieldView(
                initialValue: node.props["value"] as? String ?? "",
                placeholder: node.props["placeholder"] as? String ?? ""
            ) { updated in
                onEvent(node.id, "change", updated)
            }
        case "Switch", "Checkbox":
            PyMobileToggleView(
                label: node.props["label"] as? String ?? "",
                initialValue: node.props["checked"] as? Bool ?? false
            ) { checked in
                onEvent(node.id, "toggle", checked ? "true" : "false")
            }
        case "Divider":
            Divider()
        case "Spacer":
            Spacer()
        case "List", "ScrollView":
            VStack(alignment: .leading, spacing: 8) {
                ForEach(node.children) { child in
                    PyMobileSwiftRenderer(node: child, onEvent: onEvent)
                }
            }
        default:
            VStack(alignment: .leading, spacing: 8) {
                ForEach(node.children) { child in
                    PyMobileSwiftRenderer(node: child, onEvent: onEvent)
                }
            }
        }
    }

    private var spacingValue: CGFloat {
        if let spacing = node.props["spacing"] as? Double {
            return CGFloat(spacing)
        }
        return 8
    }
}

private struct PyMobileTextFieldView: View {
    @State private var text: String
    let placeholder: String
    let onChange: (String) -> Void

    init(initialValue: String, placeholder: String, onChange: @escaping (String) -> Void) {
        _text = State(initialValue: initialValue)
        self.placeholder = placeholder
        self.onChange = onChange
    }

    var body: some View {
        TextField(placeholder, text: $text)
            .textFieldStyle(.roundedBorder)
            .onChange(of: text) { newValue in
                onChange(newValue)
            }
    }
}

private struct PyMobileToggleView: View {
    let label: String
    @State private var isOn: Bool
    let onToggle: (Bool) -> Void

    init(label: String, initialValue: Bool, onToggle: @escaping (Bool) -> Void) {
        self.label = label
        _isOn = State(initialValue: initialValue)
        self.onToggle = onToggle
    }

    var body: some View {
        Toggle(label, isOn: $isOn)
            .onChange(of: isOn) { newValue in
                onToggle(newValue)
            }
    }
}
