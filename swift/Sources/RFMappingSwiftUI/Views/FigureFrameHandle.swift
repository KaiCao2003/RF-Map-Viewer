import SwiftUI

struct FigureFrameHandle: View {
    let id: UUID
    let title: String
    let frame: FigureFrame
    let gridSize: CGSize
    @Bindable var workspace: FigureExportWorkspace
    @State private var proposed: FigureFrame?
    @FocusState private var focused: Bool

    private var selected: Bool { workspace.selectedPlotID == id }

    var body: some View {
        ZStack(alignment: .bottomTrailing) {
            Color.clear
                .contentShape(Rectangle())
                .onTapGesture { select() }
                .gesture(drag(resizing: false))
            if selected {
                Rectangle().strokeBorder(Color.accentColor, lineWidth: 2).allowsHitTesting(false)
                Image(systemName: "arrow.down.right.and.arrow.up.left")
                    .padding(5).background(.regularMaterial, in: RoundedRectangle(cornerRadius: 3))
                    .contentShape(Rectangle())
                    .gesture(drag(resizing: true))
                    .accessibilityLabel("Resize " + title)
            }
            if let proposed {
                let target = proposed.box(in: gridSize, gap: 8)
                let original = frame.box(in: gridSize, gap: 8)
                Rectangle().strokeBorder(Color.accentColor, style: StrokeStyle(lineWidth: 2, dash: [5, 3]))
                    .frame(width: target.width, height: target.height)
                    .offset(x: target.maxX - original.maxX, y: target.maxY - original.maxY)
                    .allowsHitTesting(false)
            }
        }
        .focusable()
        .focused($focused)
        .focusEffectDisabled()
        .onMoveCommand { direction in
            let dx = direction == .left ? -1 : direction == .right ? 1 : 0
            let dy = direction == .up ? -1 : direction == .down ? 1 : 0
            workspace.placePlot(id, in: target(dx: dx, dy: dy, resizing: false))
        }
        .accessibilityLabel(title)
        .accessibilityValue("Column \(frame.column + 1), row \(frame.row + 1), width \(frame.width), height \(frame.height)")
    }

    private func select() {
        workspace.selectedPlotID = id
        focused = true
    }

    private func target(dx: Int, dy: Int, resizing: Bool) -> FigureFrame {
        if resizing {
            return FigureFrame(frame.column, frame.row, min(6 - frame.column, max(1, frame.width + dx)),
                               min(6 - frame.row, max(1, frame.height + dy)))
        }
        return FigureFrame(max(0, min(6 - frame.width, frame.column + dx)), max(0, min(6 - frame.height, frame.row + dy)),
                           frame.width, frame.height)
    }

    private func drag(resizing: Bool) -> some Gesture {
        DragGesture(minimumDistance: 2)
            .onChanged { value in
                if !selected { select() }
                proposed = target(dx: Int((value.translation.width * 6 / max(1, gridSize.width)).rounded()),
                                  dy: Int((value.translation.height * 6 / max(1, gridSize.height)).rounded()), resizing: resizing)
            }
            .onEnded { _ in
                if let proposed, proposed != frame { workspace.placePlot(id, in: proposed) }
                proposed = nil
            }
    }
}
