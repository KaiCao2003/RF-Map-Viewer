import Foundation

/// Cell coordinates in the 6 × 6 page grid used by the portable .rfmlayout format.
struct FigureFrame: Equatable, Hashable, Sendable, Codable {
    var column: Int
    var row: Int
    var width: Int
    var height: Int

    init(_ column: Int, _ row: Int, _ width: Int, _ height: Int) {
        self.column = column
        self.row = row
        self.width = width
        self.height = height
    }

    init(from decoder: Decoder) throws {
        let values = try decoder.singleValueContainer().decode([Int].self)
        guard values.count == 4 else { throw RFMappingError.invalidData("Each plot frame needs four grid coordinates.") }
        self.init(values[0], values[1], values[2], values[3])
        guard fitsPage else { throw FigureGrid.outsidePage }
    }

    func encode(to encoder: Encoder) throws {
        var values = encoder.singleValueContainer()
        try values.encode([column, row, width, height])
    }

    var fitsPage: Bool {
        (1...6).contains(width) && (1...6).contains(height)
            && (0...(6 - width)).contains(column) && (0...(6 - height)).contains(row)
    }

    var mask: UInt64 {
        let stripe = (UInt64(1) << width) - 1
        return (row..<(row + height)).reduce(0) { $0 | (stripe << ($1 * 6 + column)) }
    }

    func box(in size: CGSize, gap: CGFloat) -> CGRect {
        let x = size.width / 6, y = size.height / 6
        return CGRect(x: x * CGFloat(column) + gap / 2, y: y * CGFloat(row) + gap / 2,
                      width: max(1, x * CGFloat(width) - gap), height: max(1, y * CGFloat(height) - gap))
    }

    func placements() -> [Self] {
        (0...(6 - height)).flatMap { y in
            (0...(6 - width)).map { x in Self(x, y, width, height) }
        }
    }
}

enum FigureGrid {
    static let outsidePage = RFMappingError.invalidData("Plot frames must fit inside the 6 × 6 page grid.")
    static let noRoom = RFMappingError.invalidData("There is no room here. Choose a smaller size or add a page.")
    struct Preset: Identifiable {
        let name: String
        let width: Int
        let height: Int
        var id: String { name }
    }
    static let presets = [
        Preset(name: "Small", width: 2, height: 2), Preset(name: "Wide", width: 4, height: 2),
        Preset(name: "Tall", width: 2, height: 4), Preset(name: "Large", width: 4, height: 4),
        Preset(name: "Full", width: 6, height: 6)
    ]

    /// Movement follows the nearest cell. The resize handle uses the same
    /// available dimensions as the inspector's size picker.
    static func draggedFrame(_ frame: FigureFrame, translation: CGSize, in size: CGSize, resizing: Bool) -> FigureFrame {
        let dx = translation.width * 6 / max(1, size.width)
        let dy = translation.height * 6 / max(1, size.height)
        if resizing {
            func distance(_ option: Preset) -> CGFloat {
                let x = CGFloat(option.width - frame.width) - dx
                let y = CGFloat(option.height - frame.height) - dy
                return x * x + y * y
            }
            guard let best = presets.min(by: { distance($0) < distance($1) }) else { return frame }
            return FigureFrame(min(frame.column, 6 - best.width), min(frame.row, 6 - best.height),
                               best.width, best.height)
        }
        let x = max(0, min(6 - frame.width, frame.column + Int(dx.rounded(.toNearestOrEven))))
        let y = max(0, min(6 - frame.height, frame.row + Int(dy.rounded(.toNearestOrEven))))
        return FigureFrame(x, y, frame.width, frame.height)
    }

    /// Older Swift export requests can contain more panels than the editable layout format.
    static func panelBoxes(_ frames: [FigureFrame], count: Int, in size: CGSize) -> [CGRect] {
        if frames.count == count { return frames.map { $0.box(in: size, gap: 8) } }
        let columns = max(1, Int(ceil(sqrt(Double(count)))))
        let rows = max(1, (count + columns - 1) / columns)
        let width = max(1, (size.width - CGFloat(columns - 1) * 8) / CGFloat(columns))
        let height = max(1, (size.height - CGFloat(rows - 1) * 8) / CGFloat(rows))
        return (0..<count).map { i in
            CGRect(x: CGFloat(i % columns) * (width + 8), y: CGFloat(i / columns) * (height + 8), width: width, height: height)
        }
    }

    static func automatic(_ count: Int) -> [FigureFrame] {
        guard (1...9).contains(count) else { return [] }
        let columns = count == 1 ? 1 : ([2, 4].contains(count) ? 2 : 3)
        let rows = (count + columns - 1) / columns
        return (0..<count).map { FigureFrame(($0 % columns) * (6 / columns), ($0 / columns) * (6 / rows), 6 / columns, 6 / rows) }
    }

    static func validate(_ frames: [FigureFrame]) throws {
        guard frames.count <= 9 else { throw RFMappingError.invalidData("A page supports up to nine plots.") }
        var occupied: UInt64 = 0
        for frame in frames {
            guard frame.fitsPage else { throw outsidePage }
            guard frame.mask & occupied == 0 else { throw RFMappingError.invalidData("Plot frames must not overlap.") }
            occupied |= frame.mask
        }
    }

    static func adding(to frames: [FigureFrame]) throws -> [FigureFrame] {
        try validate(frames)
        guard frames.count < 9 else { throw noRoom }
        let occupied = frames.reduce(UInt64(0)) { $0 | $1.mask }
        if let next = FigureFrame(0, 0, 2, 2).placements().first(where: { $0.mask & occupied == 0 }) {
            return frames + [next]
        }
        return automatic(frames.count + 1)
    }

    /// Anchor the edited plot, retain untouched neighbours, then try the closest
    /// vacant cells. Backtrack on the fixed grid if greedy placement fragments it.
    static func placing(_ target: FigureFrame, at index: Int, in frames: [FigureFrame]) throws -> [FigureFrame] {
        try validate(frames)
        guard target.fitsPage, frames.indices.contains(index) else { throw outsidePage }
        let others = frames.indices.filter { $0 != index }
        guard others.reduce(target.width * target.height, { $0 + frames[$1].width * frames[$1].height }) <= 36 else {
            throw noRoom
        }
        var result = frames
        result[index] = target
        let choices = frames.map { frame in
            frame.placements().sorted {
                func rank(_ candidate: FigureFrame) -> (Int, Int, Int) {
                    (abs(frame.row - candidate.row) + abs(frame.column - candidate.column), candidate.row, candidate.column)
                }
                return rank($0) < rank($1)
            }
        }
        let displaced = others.filter { frames[$0].mask & target.mask != 0 }
        var occupied = others.filter { !displaced.contains($0) }.reduce(target.mask) { $0 | frames[$1].mask }
        for position in displaced {
            guard let nearest = choices[position].first(where: { $0.mask & occupied == 0 }) else { break }
            result[position] = nearest
            occupied |= nearest.mask
        }
        if (try? validate(result)) != nil { return result }

        struct Packing: Hashable {
            let occupied: UInt64
            let remainingSizes: [Int]
        }
        var failed = Set<Packing>()
        func pack(_ remaining: [Int], _ used: UInt64) -> Bool {
            guard !remaining.isEmpty else { return true }
            let key = Packing(occupied: used, remainingSizes: remaining.map { frames[$0].width * 7 + frames[$0].height }.sorted())
            guard !failed.contains(key) else { return false }
            let free = remaining.map { position in choices[position].filter { $0.mask & used == 0 } }
            let next = remaining.indices.min { free[$0].count < free[$1].count }!
            let position = remaining[next], rest = remaining.filter { $0 != position }
            for frame in free[next] {
                result[position] = frame
                if pack(rest, used | frame.mask) { return true }
            }
            failed.insert(key)
            return false
        }
        guard pack(others, target.mask) else { throw noRoom }
        return result
    }
}
