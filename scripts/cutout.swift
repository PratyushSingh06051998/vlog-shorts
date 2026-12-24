import Vision
import CoreImage
import Foundation
// cutout <in.png> <out.png>: keeps the people / main objects of a picture, everything else transparent (runs on this Mac)
let a = CommandLine.arguments
let url = URL(fileURLWithPath: a[1])
let r = VNGenerateForegroundInstanceMaskRequest()
let h = VNImageRequestHandler(url: url)
do {
  try h.perform([r])
  guard let o = r.results?.first else { print("nothing found"); exit(2) }
  let b = try o.generateMaskedImage(ofInstances: o.allInstances, from: h, croppedToInstancesExtent: false)
  let ci = CIImage(cvPixelBuffer: b)
  try CIContext().writePNGRepresentation(of: ci, to: URL(fileURLWithPath: a[2]), format: .RGBA8, colorSpace: CGColorSpace(name: CGColorSpace.sRGB)!)
  print("instances", o.allInstances.count, ci.extent.size)
} catch { print("failed: \(error)"); exit(1) }
