// PrismVision — a tiny, dependency-free CLI over Apple's Vision framework.
//
// It is built by apps/macos/build_bundle.py with swiftc and copied to
// Contents/Resources/PrismVision; tools/prism_vision_tools.py executes it with
// an argv list (never a shell) and parses the single JSON object it prints.
//
// Commands:
//   PrismVision ocr --input PATH [--pages 1-3,5] [--box x,y,w,h]...
//                   [--languages ru-RU,en-US] [--fast] [--dpi 200] [--max-pages 50]
//   PrismVision cutout --input PATH --output PATH [--crop-to-subject]
//
// Exit codes: 0 ok, 2 usage, 3 input, 4 unsupported, 5 vision, 6 output, 7 no foreground.
// Every path prints exactly one JSON object on stdout, success or failure.

import Foundation
import Vision
import PDFKit
import ImageIO
import CoreGraphics
import CoreImage
import UniformTypeIdentifiers

// MARK: - Errors and exit codes

enum ExitStatus: Int32 {
    case ok = 0
    case usage = 2
    case input = 3
    case unsupported = 4
    case vision = 5
    case output = 6
    case noForeground = 7
}

struct VisionCLIError: Error {
    let code: String
    let message: String
    let status: ExitStatus
}

func usageError(_ message: String) -> VisionCLIError {
    VisionCLIError(code: "usage", message: message, status: .usage)
}

// MARK: - Output

func emit(_ payload: [String: Any]) {
    var object = payload
    if object["ok"] == nil { object["ok"] = true }
    let data: Data
    do {
        data = try JSONSerialization.data(
            withJSONObject: object,
            options: [.sortedKeys, .withoutEscapingSlashes]
        )
    } catch {
        let fallback = "{\"ok\":false,\"code\":\"internal_error\",\"error\":\"JSON encoding failed\"}"
        FileHandle.standardOutput.write(Data(fallback.utf8))
        FileHandle.standardOutput.write(Data("\n".utf8))
        return
    }
    FileHandle.standardOutput.write(data)
    FileHandle.standardOutput.write(Data("\n".utf8))
}

func emitFailure(_ error: VisionCLIError, command: String?) {
    var payload: [String: Any] = [
        "ok": false,
        "code": error.code,
        "error": error.message,
        "exit_code": Int(error.status.rawValue),
    ]
    if let command { payload["command"] = command }
    emit(payload)
}

// MARK: - Argument parsing

struct ParsedArguments {
    var command: String = ""
    var values: [String: String] = [:]
    var flags: Set<String> = []
    var boxes: [(x: Int, y: Int, width: Int, height: Int)] = []

    func value(_ name: String) -> String? { values[name] }
    func flag(_ name: String) -> Bool { flags.contains(name) }
}

let valueOptions: Set<String> = [
    "input", "output", "pages", "page", "languages", "dpi", "max-pages", "box",
]
let flagOptions: Set<String> = ["fast", "crop-to-subject", "overwrite", "help", "version"]

func parseArguments(_ raw: [String]) throws -> ParsedArguments {
    var parsed = ParsedArguments()
    var index = 0
    if let first = raw.first, !first.hasPrefix("-") {
        parsed.command = first
        index = 1
    }
    while index < raw.count {
        let token = raw[index]
        guard token.hasPrefix("--") else {
            throw usageError("Unexpected argument: \(token)")
        }
        var name = String(token.dropFirst(2))
        var inlineValue: String?
        if let equals = name.firstIndex(of: "=") {
            inlineValue = String(name[name.index(after: equals)...])
            name = String(name[..<equals])
        }
        if name == "help" || name == "version" {
            parsed.flags.insert(name)
            index += 1
            continue
        }
        guard valueOptions.contains(name) || flagOptions.contains(name) else {
            throw usageError("Unknown option: --\(name)")
        }
        if flagOptions.contains(name) {
            if inlineValue != nil { throw usageError("Option --\(name) does not take a value") }
            parsed.flags.insert(name)
            index += 1
            continue
        }
        let value: String
        if let inlineValue {
            value = inlineValue
        } else {
            guard index + 1 < raw.count else {
                throw usageError("Option --\(name) requires a value")
            }
            value = raw[index + 1]
            index += 1
        }
        if name == "box" {
            parsed.boxes.append(try parseBox(value))
        } else if name == "page" {
            // --page N is a friendlier alias for --pages N.
            parsed.values["pages"] = value
        } else {
            parsed.values[name] = value
        }
        index += 1
    }
    return parsed
}

func parseBox(_ text: String) throws -> (x: Int, y: Int, width: Int, height: Int) {
    let parts = text.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }
    guard parts.count == 4, let x = Int(parts[0]), let y = Int(parts[1]),
          let width = Int(parts[2]), let height = Int(parts[3]),
          x >= 0, y >= 0, width > 0, height > 0 else {
        throw usageError("Box must be x,y,width,height with non-negative origin and positive size: \(text)")
    }
    return (x, y, width, height)
}

func parsePages(_ text: String?, maxPages: Int) throws -> [Int] {
    let trimmed = (text ?? "").trimmingCharacters(in: .whitespaces)
    if trimmed.isEmpty || trimmed.lowercased() == "all" { return [] }
    var pages = Set<Int>()
    for chunk in trimmed.split(separator: ",") {
        let part = chunk.trimmingCharacters(in: .whitespaces)
        if part.isEmpty { continue }
        let bounds = part.split(separator: "-", maxSplits: 1)
        if bounds.count == 2 {
            guard let start = Int(bounds[0]), let end = Int(bounds[1]), start > 0, end >= start else {
                throw usageError("Invalid page range: \(part)")
            }
            guard end - start + 1 <= maxPages else {
                throw usageError("Page range \(part) exceeds the \(maxPages)-page limit")
            }
            for page in start...end { pages.insert(page) }
        } else {
            guard let page = Int(part), page > 0 else {
                throw usageError("Invalid page number: \(part)")
            }
            pages.insert(page)
        }
        if pages.count > maxPages {
            throw usageError("At most \(maxPages) pages can be processed in one call")
        }
    }
    return pages.sorted()
}

// MARK: - Image loading

func inputURL(_ path: String) throws -> URL {
    let expanded = (path as NSString).expandingTildeInPath
    let url = URL(fileURLWithPath: expanded).standardizedFileURL
    var isDirectory: ObjCBool = false
    guard FileManager.default.fileExists(atPath: url.path, isDirectory: &isDirectory) else {
        throw VisionCLIError(code: "input_not_found", message: "File not found: \(url.path)", status: .input)
    }
    if isDirectory.boolValue {
        throw VisionCLIError(code: "input_not_found", message: "Path is a directory: \(url.path)", status: .input)
    }
    guard FileManager.default.isReadableFile(atPath: url.path) else {
        throw VisionCLIError(code: "input_unreadable", message: "File is not readable: \(url.path)", status: .input)
    }
    return url
}

func loadImage(url: URL) throws -> (image: CGImage, orientation: CGImagePropertyOrientation) {
    guard let source = CGImageSourceCreateWithURL(url as CFURL, nil) else {
        throw VisionCLIError(
            code: "unsupported_input",
            message: "Not an image or PDF: \(url.path)",
            status: .unsupported
        )
    }
    guard let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
        throw VisionCLIError(
            code: "input_unreadable",
            message: "The image could not be decoded: \(url.path)",
            status: .input
        )
    }
    var orientation: CGImagePropertyOrientation = .up
    if let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
       let raw = properties[kCGImagePropertyOrientation] as? UInt32,
       let parsed = CGImagePropertyOrientation(rawValue: raw) {
        orientation = parsed
    }
    return (image, orientation)
}

let ciContext = CIContext(options: [.useSoftwareRenderer: false])

/// Apply the EXIF orientation once so every downstream pixel coordinate is
/// top-left and matches what a person sees in Preview.
func normalized(_ image: CGImage, orientation: CGImagePropertyOrientation) -> CGImage {
    guard orientation != .up else { return image }
    let ciImage = CIImage(cgImage: image).oriented(forExifOrientation: Int32(orientation.rawValue))
    guard let output = ciContext.createCGImage(ciImage, from: ciImage.extent) else { return image }
    return output
}

func loadOrientedImage(url: URL) throws -> CGImage {
    let loaded = try loadImage(url: url)
    return normalized(loaded.image, orientation: loaded.orientation)
}

func renderPDFPage(_ page: PDFPage, dpi: Double) throws -> CGImage {
    let bounds = page.bounds(for: .mediaBox)
    guard bounds.width > 0, bounds.height > 0 else {
        throw VisionCLIError(code: "input_unreadable", message: "PDF page has empty bounds", status: .input)
    }
    var scale = max(0.25, min(dpi, 400.0)) / 72.0
    let maxDimension = 6000.0
    scale = min(scale, maxDimension / max(bounds.width, bounds.height))
    let width = max(1, Int((bounds.width * scale).rounded()))
    let height = max(1, Int((bounds.height * scale).rounded()))
    guard let context = CGContext(
        data: nil,
        width: width,
        height: height,
        bitsPerComponent: 8,
        bytesPerRow: 0,
        space: CGColorSpaceCreateDeviceRGB(),
        bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue
    ) else {
        throw VisionCLIError(code: "vision_failed", message: "Cannot allocate a page bitmap", status: .vision)
    }
    context.setFillColor(CGColor(gray: 1.0, alpha: 1.0))
    context.fill(CGRect(x: 0, y: 0, width: width, height: height))
    context.scaleBy(x: scale, y: scale)
    page.draw(with: .mediaBox, to: context)
    guard let image = context.makeImage() else {
        throw VisionCLIError(code: "vision_failed", message: "Cannot render the PDF page", status: .vision)
    }
    return image
}

// MARK: - OCR

func supportedLanguages(level: VNRequestTextRecognitionLevel) -> [String] {
    let probe = VNRecognizeTextRequest()
    probe.recognitionLevel = level
    return (try? probe.supportedRecognitionLanguages()) ?? []
}

func recognize(
    image: CGImage,
    languages: [String],
    fast: Bool,
    region: CGRect?
) throws -> [[String: Any]] {
    let working: CGImage
    if let region {
        guard let cropped = image.cropping(to: region) else {
            throw VisionCLIError(
                code: "box_invalid",
                message: "Box \(Int(region.origin.x)),\(Int(region.origin.y)),\(Int(region.width)),\(Int(region.height)) is outside the page",
                status: .usage
            )
        }
        working = cropped
    } else {
        working = image
    }

    let request = VNRecognizeTextRequest()
    request.recognitionLevel = fast ? .fast : .accurate
    request.usesLanguageCorrection = !fast
    if !languages.isEmpty { request.recognitionLanguages = languages }

    do {
        try VNImageRequestHandler(cgImage: working, options: [:]).perform([request])
    } catch {
        throw VisionCLIError(
            code: "vision_failed",
            message: "Text recognition failed: \(error.localizedDescription)",
            status: .vision
        )
    }

    let width = Double(working.width)
    let height = Double(working.height)
    let offsetX = region?.origin.x ?? 0
    let offsetY = region?.origin.y ?? 0

    let observations = (request.results ?? []).sorted { left, right in
        let dy = abs(left.boundingBox.maxY - right.boundingBox.maxY)
        if dy > 0.01 { return left.boundingBox.maxY > right.boundingBox.maxY }
        return left.boundingBox.minX < right.boundingBox.minX
    }

    var lines: [[String: Any]] = []
    for observation in observations {
        guard let candidate = observation.topCandidates(1).first else { continue }
        let text = candidate.string.trimmingCharacters(in: .whitespacesAndNewlines)
        if text.isEmpty { continue }
        let box = observation.boundingBox
        let x = box.minX * width + offsetX
        let y = (1.0 - box.maxY) * height + offsetY
        let lineWidth = box.width * width
        let lineHeight = box.height * height
        lines.append([
            "text": text,
            "confidence": Double(candidate.confidence),
            "box": [
                "x": Int(x.rounded()),
                "y": Int(y.rounded()),
                "width": Int(lineWidth.rounded()),
                "height": Int(lineHeight.rounded()),
            ],
        ])
    }
    return lines
}

func joinLines(_ lines: [[String: Any]]) -> String {
    lines.compactMap { $0["text"] as? String }.joined(separator: "\n")
}

func runOCR(_ arguments: ParsedArguments) throws -> [String: Any] {
    guard let input = arguments.value("input"), !input.isEmpty else {
        throw usageError("ocr requires --input PATH")
    }
    let url = try inputURL(input)
    let maxPages = max(1, min(Int(arguments.value("max-pages") ?? "50") ?? 50, 200))
    let dpi = max(72.0, min(Double(arguments.value("dpi") ?? "200") ?? 200.0, 400.0))
    let languages = (arguments.value("languages") ?? "ru-RU,en-US")
        .split(separator: ",")
        .map { $0.trimmingCharacters(in: .whitespaces) }
        .filter { !$0.isEmpty }
    let fast = arguments.flag("fast")
    let level: VNRequestTextRecognitionLevel = fast ? .fast : .accurate
    let supported = supportedLanguages(level: level)
    let unsupported = languages.filter { language in
        !supported.contains { $0.caseInsensitiveCompare(language) == .orderedSame }
    }
    if !unsupported.isEmpty {
        throw VisionCLIError(
            code: "unsupported_language",
            message: "Unsupported languages: \(unsupported.joined(separator: ", ")). Supported: \(supported.joined(separator: ", "))",
            status: .unsupported
        )
    }

    let isPDF = url.pathExtension.lowercased() == "pdf"
    var totalPages = 1
    var pagesTruncated = false
    var document: PDFDocument?
    var pageNumbers: [Int] = []
    var singleImage: CGImage?

    if isPDF {
        guard let pdf = PDFDocument(url: url) else {
            throw VisionCLIError(
                code: "input_unreadable",
                message: "The PDF could not be opened: \(url.path)",
                status: .input
            )
        }
        document = pdf
        totalPages = pdf.pageCount
        guard totalPages > 0 else {
            throw VisionCLIError(code: "input_unreadable", message: "The PDF has no pages", status: .input)
        }
        let requested = try parsePages(arguments.value("pages"), maxPages: maxPages)
        pagesTruncated = requested.isEmpty && totalPages > maxPages
        pageNumbers = requested.isEmpty ? Array(1...min(totalPages, maxPages)) : requested
        if pageNumbers.count > maxPages {
            throw usageError("At most \(maxPages) pages can be processed in one call")
        }
    } else {
        singleImage = try loadOrientedImage(url: url)
        pageNumbers = [1]
    }

    var pageResults: [[String: Any]] = []
    var chunks: [String] = []

    for number in pageNumbers {
        // One page in memory at a time: 50 rasterised A4 pages at 200 DPI would
        // otherwise hold roughly a gigabyte of bitmaps.
        let image: CGImage
        if isPDF {
            guard number <= totalPages else {
                throw VisionCLIError(
                    code: "page_invalid",
                    message: "Page \(number) is outside the document (\(totalPages) pages)",
                    status: .usage
                )
            }
            guard let pdf = document, let page = pdf.page(at: number - 1) else {
                throw VisionCLIError(code: "input_unreadable", message: "Page \(number) is missing", status: .input)
            }
            image = try renderPDFPage(page, dpi: dpi)
        } else {
            guard let loaded = singleImage else {
                throw VisionCLIError(code: "input_unreadable", message: "The image could not be decoded", status: .input)
            }
            image = loaded
        }

        let width = image.width
        let height = image.height
        var pageText: String
        var allLines: [[String: Any]] = []
        var regions: [[String: Any]] = []

        if arguments.boxes.isEmpty {
            let lines = try recognize(image: image, languages: languages, fast: fast, region: nil)
            allLines = lines
            pageText = joinLines(lines)
        } else {
            var regionTexts: [String] = []
            let pageRect = CGRect(x: 0, y: 0, width: width, height: height)
            for box in arguments.boxes {
                let requested = CGRect(x: box.x, y: box.y, width: box.width, height: box.height)
                    .intersection(pageRect)
                guard !requested.isNull, requested.width >= 1, requested.height >= 1 else {
                    throw VisionCLIError(
                        code: "box_invalid",
                        message: "Box \(box.x),\(box.y),\(box.width),\(box.height) is outside the \(width)x\(height) page",
                        status: .usage
                    )
                }
                // Vision needs surrounding pixels to segment a line: a crop cut
                // exactly at the glyph bounds often returns nothing.  Recognise
                // a padded crop, then keep only lines centred in the requested
                // box so neighbours do not leak into the answer.
                let padX = max(8.0, requested.width * 0.1)
                let padY = max(12.0, requested.height * 0.75)
                let crop = requested.insetBy(dx: -padX, dy: -padY).intersection(pageRect)
                let recognised = try recognize(image: image, languages: languages, fast: fast, region: crop)
                let lines = recognised.filter { line in
                    guard let lineBox = line["box"] as? [String: Int],
                          let x = lineBox["x"], let y = lineBox["y"],
                          let lineWidth = lineBox["width"], let lineHeight = lineBox["height"] else {
                        return false
                    }
                    let center = CGPoint(x: Double(x) + Double(lineWidth) / 2.0,
                                         y: Double(y) + Double(lineHeight) / 2.0)
                    return requested.contains(center)
                }
                allLines.append(contentsOf: lines)
                regionTexts.append(joinLines(lines))
                regions.append([
                    "box": [
                        "x": Int(requested.origin.x),
                        "y": Int(requested.origin.y),
                        "width": Int(requested.width),
                        "height": Int(requested.height),
                    ],
                    "text": joinLines(lines),
                    "lines": lines,
                ])
            }
            pageText = regionTexts.joined(separator: "\n\n")
        }

        chunks.append(pageText)
        var pagePayload: [String: Any] = [
            "page": number,
            "width": width,
            "height": height,
            "text": pageText,
            "lines": allLines,
        ]
        if !regions.isEmpty { pagePayload["regions"] = regions }
        pageResults.append(pagePayload)
    }

    return [
        "command": "ocr",
        "input": url.path,
        "kind": isPDF ? "pdf" : "image",
        "page_count": totalPages,
        "pages_processed": pageResults.count,
        "pages_truncated": pagesTruncated,
        "dpi": Int(dpi.rounded()),
        "languages": languages,
        "pages": pageResults,
        "text": chunks.joined(separator: "\n\n"),
    ]
}

// MARK: - Foreground cutout

@available(macOS 14.0, *)
func runCutout(_ arguments: ParsedArguments) throws -> [String: Any] {
    guard let input = arguments.value("input"), !input.isEmpty else {
        throw usageError("cutout requires --input PATH")
    }
    guard let output = arguments.value("output"), !output.isEmpty else {
        throw usageError("cutout requires --output PATH")
    }
    let inputURLValue = try inputURL(input)
    let outputURLValue = URL(fileURLWithPath: (output as NSString).expandingTildeInPath).standardizedFileURL

    if FileManager.default.fileExists(atPath: outputURLValue.path) && !arguments.flag("overwrite") {
        throw VisionCLIError(
            code: "output_exists",
            message: "Output already exists (pass --overwrite to replace it): \(outputURLValue.path)",
            status: .output
        )
    }
    let parent = outputURLValue.deletingLastPathComponent()
    var isDirectory: ObjCBool = false
    guard FileManager.default.fileExists(atPath: parent.path, isDirectory: &isDirectory), isDirectory.boolValue else {
        throw VisionCLIError(
            code: "output_parent_missing",
            message: "Output folder does not exist: \(parent.path)",
            status: .output
        )
    }

    let image = try loadOrientedImage(url: inputURLValue)
    let handler = VNImageRequestHandler(cgImage: image, options: [:])
    let request = VNGenerateForegroundInstanceMaskRequest()
    do {
        try handler.perform([request])
    } catch {
        throw VisionCLIError(
            code: "vision_failed",
            message: "Foreground detection failed: \(error.localizedDescription)",
            status: .vision
        )
    }
    guard let observation = request.results?.first else {
        throw VisionCLIError(
            code: "no_foreground",
            message: "Vision returned no foreground observation for this image",
            status: .noForeground
        )
    }
    let instances = observation.allInstances
    guard !instances.isEmpty else {
        throw VisionCLIError(
            code: "no_foreground",
            message: "No foreground subject was found in the image",
            status: .noForeground
        )
    }

    let pixelBuffer: CVPixelBuffer
    do {
        pixelBuffer = try observation.generateMaskedImage(
            ofInstances: instances,
            from: handler,
            croppedToInstancesExtent: arguments.flag("crop-to-subject")
        )
    } catch {
        throw VisionCLIError(
            code: "vision_failed",
            message: "Cannot build the masked image: \(error.localizedDescription)",
            status: .vision
        )
    }

    let ciImage = CIImage(cvPixelBuffer: pixelBuffer)
    guard let masked = ciContext.createCGImage(ciImage, from: ciImage.extent) else {
        throw VisionCLIError(code: "vision_failed", message: "Cannot rasterize the masked image", status: .vision)
    }
    guard let destination = CGImageDestinationCreateWithURL(
        outputURLValue as CFURL,
        UTType.png.identifier as CFString,
        1,
        nil
    ) else {
        throw VisionCLIError(code: "write_failed", message: "Cannot create the PNG: \(outputURLValue.path)", status: .output)
    }
    CGImageDestinationAddImage(destination, masked, nil)
    guard CGImageDestinationFinalize(destination) else {
        throw VisionCLIError(code: "write_failed", message: "Cannot write the PNG: \(outputURLValue.path)", status: .output)
    }

    // Coverage is counted from the actual alpha channel, so the Python side can
    // verify a non-empty subject without decoding the PNG itself.
    var coverage = 0.0
    CVPixelBufferLockBaseAddress(pixelBuffer, .readOnly)
    if let base = CVPixelBufferGetBaseAddress(pixelBuffer) {
        let width = CVPixelBufferGetWidth(pixelBuffer)
        let height = CVPixelBufferGetHeight(pixelBuffer)
        let bytesPerRow = CVPixelBufferGetBytesPerRow(pixelBuffer)
        let format = CVPixelBufferGetPixelFormatType(pixelBuffer)
        if format == kCVPixelFormatType_32BGRA || format == kCVPixelFormatType_32ARGB {
            let alphaOffset = format == kCVPixelFormatType_32BGRA ? 3 : 0
            var visible = 0
            let pixels = width * height
            let pointer = base.assumingMemoryBound(to: UInt8.self)
            for row in 0..<height {
                let rowStart = pointer.advanced(by: row * bytesPerRow)
                for column in 0..<width where rowStart[column * 4 + alphaOffset] > 0 {
                    visible += 1
                }
            }
            if pixels > 0 { coverage = Double(visible) / Double(pixels) }
        }
    }
    CVPixelBufferUnlockBaseAddress(pixelBuffer, .readOnly)

    let attributes = (try? FileManager.default.attributesOfItem(atPath: outputURLValue.path)) ?? [:]
    let bytes = (attributes[.size] as? NSNumber)?.intValue ?? 0
    return [
        "command": "cutout",
        "input": inputURLValue.path,
        "output": outputURLValue.path,
        "width": masked.width,
        "height": masked.height,
        "bytes": bytes,
        "instances": instances.count,
        "subject_coverage": (coverage * 10000).rounded() / 10000,
        "cropped_to_subject": arguments.flag("crop-to-subject"),
    ]
}

// MARK: - Entry point

let rawArguments = Array(CommandLine.arguments.dropFirst())
var commandForError: String?

func printHelp() {
    let help = """
    PrismVision — Apple Vision helper for Prism Agent

    USAGE
      PrismVision ocr --input PATH [options]
      PrismVision cutout --input PATH --output PATH [options]

    OCR OPTIONS
      --pages SPEC       1-based pages for PDFs: "1-3,5" (default: all)
      --box x,y,w,h      Restrict recognition to a pixel box (repeatable)
      --languages LIST   Comma-separated, default ru-RU,en-US
      --fast             Use the fast (less accurate) recognition level
      --dpi N            PDF rasterization DPI, 72-400 (default 200)
      --max-pages N      Hard cap per call (default 50)

    CUTOUT OPTIONS
      --output PATH      Destination PNG with transparency (required)
      --crop-to-subject  Crop the result to the subject bounds
      --overwrite        Replace an existing output file
    """
    print(help)
}

do {
    let arguments = try parseArguments(rawArguments)
    commandForError = arguments.command.isEmpty ? nil : arguments.command

    if arguments.flag("version") {
        print("PrismVision 1.0")
        exit(ExitStatus.ok.rawValue)
    }
    if arguments.flag("help") || arguments.command.isEmpty || arguments.command == "help" {
        printHelp()
        exit(arguments.command.isEmpty && !arguments.flag("help") ? ExitStatus.usage.rawValue : ExitStatus.ok.rawValue)
    }

    switch arguments.command {
    case "ocr":
        emit(try runOCR(arguments))
        exit(ExitStatus.ok.rawValue)
    case "cutout":
        if #available(macOS 14.0, *) {
            emit(try runCutout(arguments))
            exit(ExitStatus.ok.rawValue)
        } else {
            throw VisionCLIError(
                code: "unsupported_os",
                message: "Background removal needs macOS 14 or newer",
                status: .unsupported
            )
        }
    default:
        throw usageError("Unknown command: \(arguments.command)")
    }
} catch let error as VisionCLIError {
    emitFailure(error, command: commandForError)
    exit(error.status.rawValue)
} catch {
    emitFailure(
        VisionCLIError(code: "internal_error", message: String(describing: error), status: .vision),
        command: commandForError
    )
    exit(ExitStatus.vision.rawValue)
}
