import CoreGraphics
import Foundation

/// Find non-white marks in top-left image coordinates, including ticks, text
/// and legends. Use the same box for a cropped raster or a vector PDF page.
enum FigureTrim {
    static func bounds(of image: CGImage) throws -> CGRect {
        let width = image.width, height = image.height
        let canvas = CGRect(x: 0, y: 0, width: width, height: height)
        guard let buffer = CGContext(data: nil, width: width, height: height,
                                     bitsPerComponent: 8, bytesPerRow: 0,
                                     space: CGColorSpaceCreateDeviceRGB(),
                                     bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue),
              let pixels = buffer.data else {
            throw FigureExportRendererError.couldNotCreateRenderer("Could not measure the plot margins.")
        }
        buffer.setFillColor(CGColor(gray: 1, alpha: 1))
        buffer.fill(canvas)
        buffer.draw(image, in: canvas)
        var left = width, right = -1, top = height, bottom = -1
        for y in 0..<height {
            let row = pixels.advanced(by: y * buffer.bytesPerRow).assumingMemoryBound(to: UInt32.self)
            var first = 0
            while first < width && row[first] == .max { first += 1 }
            if first == width { continue }
            var last = width - 1
            while last > first && row[last] == .max { last -= 1 }
            left = min(left, first)
            right = max(right, last)
            top = min(top, y)
            bottom = y
        }
        guard right >= left else { return canvas }
        let padding = max(8, (CGFloat(min(width, height)) * 0.01).rounded(.toNearestOrEven))
        return CGRect(x: left, y: top, width: right - left + 1, height: bottom - top + 1)
            .insetBy(dx: -padding, dy: -padding).intersection(canvas)
    }
}
