/// Match the generator's NumPy default_rng(0) stream across units. Even a
/// short train consumes draws, which affects the next train's 500 snippets.
struct WaveformSampleSelection {
    static let limit = 500
    private var state: UInt128 = 35399562948360463058890781895381311971
    private var pending: UInt32?

    private mutating func next64() -> UInt64 {
        // PCG XSL RR 128/64 with the seed-zero stream increment.
        state = state &* 47026247687942121848144207491837523525 &+ 87136372517582989555478159403783844777
        let mixed = UInt64(truncatingIfNeeded: (state >> 64) ^ state)
        let rotation = Int(state >> 122)
        return (mixed >> rotation) | (mixed << (64 - rotation))
    }

    private mutating func next32() -> UInt32 {
        if let pending {
            self.pending = nil
            return pending
        }
        let bits = next64()
        pending = UInt32(bits >> 32)
        return UInt32(truncatingIfNeeded: bits)
    }

    private mutating func index(through last: Int) -> Int {
        if last == 0 { return 0 }
        let size = UInt64(last) + 1
        // Multiply-high with rejection keeps the discrete draw unbiased.
        if last < UInt32.max {
            let threshold = (UInt64(1) << 32) % size
            while true {
                let product = UInt64(next32()) * size
                if product & 0xffff_ffff >= threshold { return Int(product >> 32) }
            }
        }
        if last == UInt32.max { return Int(next32()) }
        let threshold = (0 &- size) % size
        while true {
            let product = next64().multipliedFullWidth(by: size)
            if product.low >= threshold { return Int(product.high) }
        }
    }

    mutating func choose(from valid: [Int]) -> [Int] {
        let n = valid.count
        let count = min(n, Self.limit)
        // NumPy switches to a partial Fisher-Yates shuffle for these sizes.
        // The sparse swaps avoid allocating an array the length of the train.
        if n > 10_000, count > n / 50 {
            var swaps: [Int: Int] = [:]
            var result: [Int] = []
            for i in stride(from: n - 1, through: n - count, by: -1) {
                let j = index(through: i)
                result.append(valid[swaps[j] ?? j])
                swaps[j] = swaps[i] ?? i
            }
            return result.sorted()
        }
        var indices = Set<Int>()
        for i in (n - count)..<n {
            if !indices.insert(index(through: i)).inserted { indices.insert(i) }
        }
        // choice shuffles its selected indices before returning them. The
        // generator sorts the times, so only the consumed draws matter here.
        for i in stride(from: count - 1, through: 1, by: -1) { _ = index(through: i) }
        return indices.map { valid[$0] }.sorted()
    }
}
