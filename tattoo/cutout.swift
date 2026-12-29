// Cut the foreground subject out of a photo using macOS's on-device Vision model.
// usage: swift cutout.swift <in> <out.png>      (needs macOS 14+)
import CoreImage
import Foundation
import Vision

let args = CommandLine.arguments
guard args.count == 3, let image = CIImage(contentsOf: URL(fileURLWithPath: args[1])) else {
    fputs("usage: cutout.swift <in> <out.png>\n", stderr)
    exit(2)
}
let handler = VNImageRequestHandler(ciImage: image)
let request = VNGenerateForegroundInstanceMaskRequest()
try handler.perform([request])
guard let found = request.results?.first else {
    fputs("no foreground subject found\n", stderr)
    exit(1)
}
let buffer = try found.generateMaskedImage(
    ofInstances: found.allInstances, from: handler, croppedToInstancesExtent: false)
try CIContext().writePNGRepresentation(
    of: CIImage(cvPixelBuffer: buffer), to: URL(fileURLWithPath: args[2]),
    format: .RGBA8, colorSpace: CGColorSpace(name: CGColorSpace.sRGB)!)
