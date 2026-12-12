// Experimental PyMobile iOS: `drawing` dictionaries → SwiftUI `Canvas`.
//
// Icons, charts and `Canvas` widgets do not ship as images. The Python side
// already resolves them into primitives — `{"type": "line" | "rect" |
// "circle" | "polygon" | "sector" | "text", …}` — so one shape renderer covers
// every one of them, and a new chart kind needs no Swift change at all.
//
// Coordinates are in the widget's own pixels, exactly like the Android
// renderer, so the drawing is scaled into whatever box the layout gives it.

import SwiftUI

struct PMDrawing: View {
    let drawing: [String: Any]
    var tint: Color?

    var body: some View {
        Canvas { context, size in
            let sourceWidth = max(PMJSON.double(drawing, "width", default: 1) ?? 1, 1)
            let sourceHeight = max(PMJSON.double(drawing, "height", default: 1) ?? 1, 1)
            let scaleX = size.width / sourceWidth
            let scaleY = size.height / sourceHeight
            // Never stretch a glyph-like drawing: use the smaller uniform scale
            // and centre it, the way the Android canvas keeps its aspect ratio.
            let uniform = min(scaleX, scaleY)
            let offsetX = (size.width - sourceWidth * uniform) / 2
            let offsetY = (size.height - sourceHeight * uniform) / 2

            func point(_ pair: [Any]) -> CGPoint? {
                guard pair.count >= 2 else { return nil }
                let x = (pair[0] as? NSNumber)?.doubleValue ?? 0
                let y = (pair[1] as? NSNumber)?.doubleValue ?? 0
                return CGPoint(x: offsetX + CGFloat(x) * uniform, y: offsetY + CGFloat(y) * uniform)
            }

            let shapes = PMJSON.array(drawing, "shapes")
            for shape in shapes {
                draw(shape: shape, into: &context, point: point, scale: uniform)
            }
        }
        .allowsHitTesting(false)
    }

    private func draw(
        shape: [String: Any],
        into context: inout GraphicsContext,
        point: ([Any]) -> CGPoint?,
        scale: CGFloat
    ) {
        let kind = PMJSON.string(shape, "type")
        let colour = (shape["color"] as? String).map { PMColor.parse($0) } ?? tint ?? Color.primary
        let strokeWidth = CGFloat(PMJSON.double(shape, "width", default: 2) ?? 2) * scale
        let filled = PMJSON.bool(shape, "fill", default: true)

        switch kind {
        case "line":
            let points = (shape["points"] as? [Any] ?? []).compactMap { point($0 as? [Any] ?? []) }
            guard points.count >= 2 else { return }
            var path = Path()
            path.move(to: points[0])
            for next in points.dropFirst() { path.addLine(to: next) }
            context.stroke(path, with: .color(colour), lineWidth: max(strokeWidth, 0.5))

        case "path":
            let points = (shape["points"] as? [Any] ?? []).compactMap { point($0 as? [Any] ?? []) }
            guard points.count >= 2 else { return }
            var path = Path()
            path.move(to: points[0])
            for next in points.dropFirst() { path.addLine(to: next) }
            if PMJSON.bool(shape, "closed") {
                path.closeSubpath()
                if filled {
                    context.fill(path, with: .color(colour))
                } else {
                    context.stroke(path, with: .color(colour), lineWidth: max(strokeWidth, 0.5))
                }
            } else {
                context.stroke(path, with: .color(colour), lineWidth: max(strokeWidth, 0.5))
            }

        case "rect":
            let x = CGFloat(PMJSON.double(shape, "x", default: 0) ?? 0) * scale
            let y = CGFloat(PMJSON.double(shape, "y", default: 0) ?? 0) * scale
            let w = CGFloat(PMJSON.double(shape, "w", default: 0) ?? 0) * scale
            let h = CGFloat(PMJSON.double(shape, "h", default: 0) ?? 0) * scale
            let radius = CGFloat(PMJSON.double(shape, "r", default: 0) ?? 0) * scale
            let rect = CGRect(x: x, y: y, width: w, height: h)
            let path = Path(roundedRect: rect, cornerRadius: radius)
            if filled {
                context.fill(path, with: .color(colour))
            } else {
                context.stroke(path, with: .color(colour), lineWidth: max(strokeWidth, 0.5))
            }

        case "circle":
            let cx = CGFloat(PMJSON.double(shape, "x", default: 0) ?? 0) * scale
            let cy = CGFloat(PMJSON.double(shape, "y", default: 0) ?? 0) * scale
            let r = CGFloat(PMJSON.double(shape, "r", default: 0) ?? 0) * scale
            guard r > 0 else { return }
            let rect = CGRect(x: cx - r, y: cy - r, width: r * 2, height: r * 2)
            if filled {
                context.fill(Path(ellipseIn: rect), with: .color(colour))
            } else {
                context.stroke(Path(ellipseIn: rect), with: .color(colour), lineWidth: max(strokeWidth, 0.5))
            }

        case "polygon":
            let points = (shape["points"] as? [Any] ?? []).compactMap { point($0 as? [Any] ?? []) }
            guard points.count >= 3 else { return }
            var path = Path()
            path.move(to: points[0])
            for next in points.dropFirst() { path.addLine(to: next) }
            path.closeSubpath()
            if filled {
                context.fill(path, with: .color(colour))
            } else {
                context.stroke(path, with: .color(colour), lineWidth: max(strokeWidth, 0.5))
            }

        case "sector":
            // Pie-chart wedge: centre, radius and a start/sweep pair in degrees.
            let cx = CGFloat(PMJSON.double(shape, "x", default: 0) ?? 0) * scale
            let cy = CGFloat(PMJSON.double(shape, "y", default: 0) ?? 0) * scale
            let r = CGFloat(PMJSON.double(shape, "r", default: 0) ?? 0) * scale
            let start = Angle(degrees: PMJSON.double(shape, "start", default: 0) ?? 0)
            let sweep = Angle(degrees: PMJSON.double(shape, "sweep", default: 0) ?? 0)
            guard r > 0 else { return }
            var path = Path()
            path.move(to: CGPoint(x: cx, y: cy))
            path.addArc(
                center: CGPoint(x: cx, y: cy),
                radius: r,
                startAngle: start,
                endAngle: start + sweep,
                clockwise: false
            )
            path.closeSubpath()
            context.fill(path, with: .color(colour))

        case "text":
            let text = PMJSON.string(shape, "text")
            guard !text.isEmpty else { return }
            let x = CGFloat(PMJSON.double(shape, "x", default: 0) ?? 0) * scale
            let y = CGFloat(PMJSON.double(shape, "y", default: 0) ?? 0) * scale
            let size = CGFloat(PMJSON.double(shape, "size", default: 12) ?? 12) * scale
            let align = PMJSON.string(shape, "align", default: "start")
            var resolved = context.resolve(Text(text).font(.system(size: max(size, 1))).foregroundColor(colour))
            resolved.shading = .color(colour)
            let anchor: UnitPoint = align == "end" ? .topTrailing : (align == "center" ? .top : .topLeading)
            context.draw(resolved, at: CGPoint(x: x, y: y), anchor: anchor)

        default:
            // Unknown primitive: drawing nothing is better than drawing a
            // misplaced rectangle — the Android renderer skips it too.
            return
        }
    }
}

/// A widget whose drawing fills its own frame; `Icon`, `Chart` and `Canvas`
/// all land here after the Python side has resolved their shapes.
struct PMDrawingWidget: View {
    let node: PyMobileWidgetNode

    private var drawing: [String: Any]? {
        node.props["drawing"] as? [String: Any]
    }

    private var declaredSize: CGSize? {
        guard let drawing else { return nil }
        let w = PMJSON.double(drawing, "width")
        let h = PMJSON.double(drawing, "height")
        guard let w, let h, w > 0, h > 0 else { return nil }
        return CGSize(width: w, height: h)
    }

    var body: some View {
        Group {
            if let drawing {
                PMDrawing(drawing: drawing)
            } else {
                // A widget with no shapes still occupies its place: an empty
                // icon must not collapse the row around it.
                Color.clear
            }
        }
        .frame(
            width: node.style.width ?? declaredSize?.width,
            height: node.style.height ?? declaredSize?.height
        )
    }
}
