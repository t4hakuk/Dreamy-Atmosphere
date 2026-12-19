import AppKit
import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

private let space = CGColorSpace(name: CGColorSpace.sRGB)!
private let canvas: CGFloat = 1024

private func color(_ hex: UInt32, alpha: CGFloat = 1) -> CGColor {
    CGColor(srgbRed: CGFloat((hex >> 16) & 255) / 255,
            green: CGFloat((hex >> 8) & 255) / 255,
            blue: CGFloat(hex & 255) / 255, alpha: alpha)
}

private func glow(_ context: CGContext, x: CGFloat, y: CGFloat, radius: CGFloat,
                  hue: UInt32, opacity: CGFloat) {
    let colors = [color(hue, alpha: opacity), color(hue, alpha: opacity * 0.34),
                  color(hue, alpha: 0)]
    let gradient = CGGradient(colorsSpace: space, colors: colors as CFArray,
                              locations: [0, 0.45, 1])!
    let center = CGPoint(x: x, y: y)
    context.drawRadialGradient(gradient, startCenter: center, startRadius: 0,
                               endCenter: center, endRadius: radius, options: [])
}

private func icon(size: Int) -> CGImage {
    let c = CGContext(data: nil, width: size, height: size, bitsPerComponent: 8,
                      bytesPerRow: 0, space: space,
                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    c.scaleBy(x: CGFloat(size) / canvas, y: CGFloat(size) / canvas)
    let tile = CGRect(x: 63, y: 63, width: 898, height: 898)
    let plate = CGPath(roundedRect: tile, cornerWidth: 205, cornerHeight: 205,
                       transform: nil)
    c.setShadow(offset: CGSize(width: 0, height: -13), blur: 36,
                color: color(0x070B16, alpha: 0.38))
    c.addPath(plate)
    c.setFillColor(color(0x161325))
    c.fillPath()
    c.setShadow(offset: .zero, blur: 0, color: nil)
    c.addPath(plate)
    c.clip()
    let background = CGGradient(colorsSpace: space,
                                colors: [color(0x102031), color(0x231833),
                                         color(0x10111E)] as CFArray,
                                locations: [0, 0.43, 1])!
    c.drawLinearGradient(background, start: CGPoint(x: 185, y: 885),
                         end: CGPoint(x: 820, y: 140),
                         options: [.drawsBeforeStartLocation, .drawsAfterEndLocation])
    glow(c, x: 665, y: 687, radius: 342, hue: 0x946BE0, opacity: 0.52)
    glow(c, x: 323, y: 325, radius: 276, hue: 0x28B9CB, opacity: 0.43)

    let lens = CGRect(x: 233, y: 233, width: 558, height: 558)
    c.setFillColor(color(0x0C1325, alpha: 0.45))
    c.fillEllipse(in: lens)
    c.setLineWidth(12)
    c.setStrokeColor(color(0xA19EBB, alpha: 0.56))
    c.strokeEllipse(in: lens)
    c.setLineWidth(7)
    c.setStrokeColor(color(0xD2C3F4, alpha: 0.25))
    c.strokeEllipse(in: lens.insetBy(dx: 32, dy: 32))
    glow(c, x: 565, y: 549, radius: 220, hue: 0xAD90F4, opacity: 0.77)
    glow(c, x: 573, y: 557, radius: 111, hue: 0x94DEFA, opacity: 0.75)

    c.setLineCap(.round)
    c.setLineWidth(20)
    c.setStrokeColor(color(0x91DDE7, alpha: 0.9))
    c.addArc(center: CGPoint(x: 512, y: 512), radius: 279,
             startAngle: 3.35, endAngle: 4.63, clockwise: false)
    c.strokePath()
    c.setLineWidth(16)
    c.setStrokeColor(color(0xD5B5FA, alpha: 0.88))
    c.addArc(center: CGPoint(x: 512, y: 512), radius: 279,
             startAngle: 0.21, endAngle: 1.58, clockwise: false)
    c.strokePath()

    let flare = CGMutablePath()
    flare.move(to: CGPoint(x: 576, y: 666))
    flare.addQuadCurve(to: CGPoint(x: 679, y: 558), control: CGPoint(x: 591, y: 574))
    flare.addQuadCurve(to: CGPoint(x: 576, y: 448), control: CGPoint(x: 590, y: 542))
    flare.addQuadCurve(to: CGPoint(x: 472, y: 558), control: CGPoint(x: 562, y: 542))
    flare.addQuadCurve(to: CGPoint(x: 576, y: 666), control: CGPoint(x: 562, y: 573))
    flare.closeSubpath()
    c.setFillColor(color(0xF8FAFF))
    c.addPath(flare)
    c.fillPath()

    c.addPath(plate)
    c.setLineWidth(5)
    c.setStrokeColor(color(0xC9C5FA, alpha: 0.28))
    c.strokePath()
    return c.makeImage()!
}

private func bigEndian(_ number: Int) -> Data {
    var value = UInt32(number).bigEndian
    return withUnsafeBytes(of: &value) { Data($0) }
}

private func chunk(_ type: String, bytes: Data) -> Data {
    Data(type.utf8) + bigEndian(bytes.count + 8) + bytes
}

// ICNS stores PNG representations for these standard and Retina icon sizes.
let representations = [
    ("icp4", 16), ("icp5", 32), ("icp6", 64), ("ic07", 128), ("ic08", 256),
    ("ic09", 512), ("ic10", 1024), ("ic11", 32), ("ic12", 64),
    ("ic13", 256), ("ic14", 512),
]
var payload = Data()
var pngBySize: [Int: Data] = [:]
for (type, size) in representations {
    if pngBySize[size] == nil {
        let png = NSMutableData()
        let destination = CGImageDestinationCreateWithData(png, UTType.png.identifier as CFString, 1, nil)!
        CGImageDestinationAddImage(destination, icon(size: size), nil)
        guard CGImageDestinationFinalize(destination) else { fatalError("Could not encode icon") }
        pngBySize[size] = png as Data
    }
    payload.append(chunk(type, bytes: pngBySize[size]!))
}
try chunk("icns", bytes: payload).write(to: URL(fileURLWithPath: CommandLine.arguments[1]),
                                        options: .atomic)
