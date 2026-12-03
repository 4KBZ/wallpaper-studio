#!/usr/bin/env swift
// Pack 5 native 4K frames (01_dawn.jpg .. 05_midnight.jpg) into a macOS Solar Dynamic Wallpaper (.heic)
// with apple_desktop:solar 22-anchor metadata (ap: { l: 1, d: 4 }) and verify with CGImageSource.

import Foundation
import ImageIO
import UniformTypeIdentifiers

guard CommandLine.arguments.count >= 3 else {
    fputs("Usage: swift build_dynamic_heic.swift <frames_dir> <output_heic_path>\n", stderr)
    exit(2)
}

let framesDir = URL(fileURLWithPath: CommandLine.arguments[1])
let outputURL = URL(fileURLWithPath: CommandLine.arguments[2])

let frameNames = [
    "01_dawn.jpg",
    "02_midday.jpg",
    "03_sunset.jpg",
    "04_bluehour.jpg",
    "05_midnight.jpg",
]

var cgImages: [CGImage] = []
for name in frameNames {
    let url = framesDir.appendingPathComponent(name)
    guard let src = CGImageSourceCreateWithURL(url as CFURL, nil),
          let img = CGImageSourceCreateImageAtIndex(src, 0, nil) else {
        fputs("ERROR: Failed to load frame \(url.path)\n", stderr)
        exit(1)
    }
    cgImages.append(img)
}

// 22 solar altitude/azimuth anchors across seasons mapping to 5 stages:
// 0 = Dawn, 1 = Midday, 2 = Sunset, 3 = Blue Hour, 4 = Midnight
let solarInfo: [[String: Any]] = [
    // Dawn (0)
    ["i": 0, "a": 2.0, "z": 68.0],
    ["i": 0, "a": 6.0, "z": 85.0],
    ["i": 0, "a": 10.0, "z": 102.0],
    ["i": 0, "a": 5.0, "z": 118.0],
    // Midday (1)
    ["i": 1, "a": 22.0, "z": 125.0],
    ["i": 1, "a": 38.0, "z": 148.0],
    ["i": 1, "a": 55.0, "z": 175.0],
    ["i": 1, "a": 68.0, "z": 180.0],
    ["i": 1, "a": 48.0, "z": 212.0],
    ["i": 1, "a": 28.0, "z": 238.0],
    // Sunset (2)
    ["i": 2, "a": 12.0, "z": 252.0],
    ["i": 2, "a": 7.0, "z": 268.0],
    ["i": 2, "a": 3.0, "z": 282.0],
    ["i": 2, "a": 0.5, "z": 295.0],
    // Blue Hour (3)
    ["i": 3, "a": -3.0, "z": 298.0],
    ["i": 3, "a": -6.0, "z": 310.0],
    ["i": 3, "a": -9.0, "z": 325.0],
    ["i": 3, "a": -6.0, "z": 52.0],
    // Midnight (4)
    ["i": 4, "a": -16.0, "z": 345.0],
    ["i": 4, "a": -28.0, "z": 0.0],
    ["i": 4, "a": -35.0, "z": 15.0],
    ["i": 4, "a": -18.0, "z": 38.0],
]

let solarDict: [String: Any] = [
    "ap": ["l": 1, "d": 4],
    "si": solarInfo,
]

let plistData = try PropertyListSerialization.data(
    fromPropertyList: solarDict,
    format: .binary,
    options: 0
)
let base64Solar = plistData.base64EncodedString()

let metadata = CGImageMetadataCreateMutable()
let nsOK = CGImageMetadataRegisterNamespaceForPrefix(
    metadata,
    "http://ns.apple.com/namespace/1.0/" as CFString,
    "apple_desktop" as CFString,
    nil
)
guard nsOK else {
    fputs("ERROR: Failed to register apple_desktop XMP namespace\n", stderr)
    exit(1)
}

guard let tag = CGImageMetadataTagCreate(
    "http://ns.apple.com/namespace/1.0/" as CFString,
    "apple_desktop" as CFString,
    "solar" as CFString,
    .string,
    base64Solar as CFString
) else {
    fputs("ERROR: Failed to create apple_desktop:solar tag\n", stderr)
    exit(1)
}

guard CGImageMetadataSetTagWithPath(metadata, nil, "apple_desktop:solar" as CFString, tag) else {
    fputs("ERROR: Failed to set apple_desktop:solar tag\n", stderr)
    exit(1)
}

try FileManager.default.createDirectory(
    at: outputURL.deletingLastPathComponent(),
    withIntermediateDirectories: true
)
if FileManager.default.fileExists(atPath: outputURL.path) {
    try FileManager.default.removeItem(at: outputURL)
}

let heicType = UTType.heic.identifier as CFString
guard let dest = CGImageDestinationCreateWithURL(outputURL as CFURL, heicType, cgImages.count, nil) else {
    fputs("ERROR: Failed to create HEIC destination at \(outputURL.path)\n", stderr)
    exit(1)
}

let frameOptions: CFDictionary = [
    kCGImageDestinationLossyCompressionQuality: 0.90
] as CFDictionary

for (index, image) in cgImages.enumerated() {
    if index == 0 {
        CGImageDestinationAddImageAndMetadata(dest, image, metadata, frameOptions)
    } else {
        CGImageDestinationAddImage(dest, image, frameOptions)
    }
}

guard CGImageDestinationFinalize(dest) else {
    fputs("ERROR: Failed to finalize HEIC output\n", stderr)
    exit(1)
}

// Verify written HEIC with CGImageSource
guard let verifySrc = CGImageSourceCreateWithURL(outputURL as CFURL, nil) else {
    fputs("ERROR: Verification failed — cannot open output HEIC\n", stderr)
    exit(1)
}
let count = CGImageSourceGetCount(verifySrc)
let props = CGImageSourceCopyPropertiesAtIndex(verifySrc, 0, nil) as? [CFString: Any]
let width = props?[kCGImagePropertyPixelWidth] as? Int ?? 0
let height = props?[kCGImagePropertyPixelHeight] as? Int ?? 0
guard count == 5,
      let verifyMeta = CGImageSourceCopyMetadataAtIndex(verifySrc, 0, nil),
      CGImageMetadataCopyTagWithPath(verifyMeta, nil, "apple_desktop:solar" as CFString) != nil else {
    fputs("ERROR: Verification failed (count=\(count), missing apple_desktop:solar)\n", stderr)
    exit(1)
}

let attrs = try FileManager.default.attributesOfItem(atPath: outputURL.path)
let bytes = attrs[.size] as? Int64 ?? 0
print(String(format: "[OK] Built %@ (%d frames, %dx%d, %.2f MB, apple_desktop:solar verified)", outputURL.lastPathComponent, count, width, height, Double(bytes) / 1024.0 / 1024.0))
