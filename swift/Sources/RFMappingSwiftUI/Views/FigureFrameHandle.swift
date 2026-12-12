import SwiftUI

struct FigureFrameHandle: ViewModifier {
    let id: UUID
    let title: String
    let frame: FigureFrame
    let gridSize: CGSize
    @Bindable var workspace: FigureExportWorkspace
    @GestureState private var motion: Motion?

    private struct Motion {
        let translation: CGSize
        let resizing: Bool
    }
    @FocusState private var focused: Bool

    private var selected: Bool { workspace.selectedPlotID == id }

    func body(content: Content) -> some View {
        let original = frame.box(in: gridSize, gap: 8)
        let translation = motion?.translation ?? .zero
        let resizing = motion?.resizing == true
        let size = resizing ? CGSize(width: max(30, original.width + translation.width),
                                     height: max(30, original.height + translation.height)) : original.size
        let offset = resizing ? CGSize.zero : translation
        return ZStack(alignment: .topLeading) {
            // Transform the existing preview while the pointer moves. Commit
            // the snapped frame and reflow the neighbours only on release.
            content
                .scaleEffect(x: size.width / original.width, y: size.height / original.height, anchor: .topLeading)
                .offset(offset)
                .allowsHitTesting(false)
            Color.clear.contentShape(Rectangle())
                .onTapGesture { select() }
                .gesture(drag(resizing: false))
            if selected {
                Rectangle().strokeBorder(Color.accentColor, lineWidth: 2)
                    .frame(width: size.width, height: size.height).offset(offset)
                    .allowsHitTesting(false)
                Image(systemName: "arrow.down.right.and.arrow.up.left")
                    .padding(5).background(.regularMaterial, in: RoundedRectangle(cornerRadius: 3))
                    .contentShape(Rectangle())
                    .gesture(drag(resizing: true))
                    .accessibilityLabel("Resize " + title)
                    .position(x: size.width - 13 + offset.width, y: size.height - 13 + offset.height)
            }
            if let motion {
                let target = FigureGrid.draggedFrame(frame, translation: motion.translation, in: gridSize,
                                                     resizing: motion.resizing).box(in: gridSize, gap: 8)
                Rectangle().strokeBorder(Color.accentColor, style: StrokeStyle(lineWidth: 2, dash: [5, 3]))
                    .frame(width: target.width, height: target.height)
                    .offset(x: target.minX - original.minX, y: target.minY - original.minY)
                    .allowsHitTesting(false)
            }
        }
        .frame(width: original.width, height: original.height, alignment: .topLeading)
        .focusable()
        .focused($focused)
        .focusEffectDisabled()
        .onMoveCommand { direction in
            let dx = direction == .left ? -1 : direction == .right ? 1 : 0
            let dy = direction == .up ? -1 : direction == .down ? 1 : 0
            let translation = CGSize(width: CGFloat(dx) * gridSize.width / 6, height: CGFloat(dy) * gridSize.height / 6)
            workspace.placePlot(id, in: FigureGrid.draggedFrame(frame, translation: translation, in: gridSize, resizing: false))
        }
        // Expose one editable panel instead of relabeling every RF bin as
        // a separate move handle.
        .accessibilityElement(children: .ignore)
        .accessibilityAddTraits(.isButton)
        .accessibilityAction { select() }
        .accessibilityLabel(title)
        .accessibilityValue("Column \(frame.column + 1), row \(frame.row + 1), width \(frame.width), height \(frame.height)")
        .accessibilityHint("Select and move with the arrow keys. Choose Plot size to resize.")
    }

    private func select() {
        workspace.selectedPlotID = id
        focused = true
    }

    private func drag(resizing: Bool) -> some Gesture {
        DragGesture(minimumDistance: 3, coordinateSpace: .named("figurePageGrid"))
            .updating($motion) { value, state, _ in
                state = Motion(translation: value.translation, resizing: resizing)
            }
            .onChanged { _ in if !selected { select() } }
            .onEnded { value in
                let target = FigureGrid.draggedFrame(frame, translation: value.translation, in: gridSize, resizing: resizing)
                if target != frame { workspace.placePlot(id, in: target) }
            }
    }
}
