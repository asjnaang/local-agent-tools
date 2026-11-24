import Foundation
import Vision
import ImageIO
import Dispatch

// Raw local evidence adapter. The Python caller owns response bounds and caches.
struct Block: Codable {
    let text: String
    let bounds: [Double]
    let confidence: Float?
}
struct Cell: Codable {
    let text: String
    let bounds: [Double]
    let rowRange: [Int]
    let columnRange: [Int]
}
struct Table: Codable {
    let bounds: [Double]
    let rows: [[Cell]]
}
struct TextList: Codable {
    let bounds: [Double]
    let items: [String]
}
struct Evidence: Codable {
    let engine: String
    let text: String
    let coordinates: String
    let blocks: [Block]
    let tables: [Table]
    let lists: [TextList]
    let elapsed_ms: Double
}
struct Failure: Codable { let error: String }

enum AdapterError: Error, CustomStringConvertible {
    case invalid(String)
    var description: String {
        switch self { case .invalid(let message): return message }
    }
}
func bounds(_ rect: CGRect) -> [Double] {
    [Double(rect.origin.x), Double(rect.origin.y), Double(rect.width), Double(rect.height)]
}
func emit<T: Encodable>(_ value: T, to handle: FileHandle) throws {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
    var data = try encoder.encode(value)
    data.append(10)
    try handle.write(contentsOf: data)
}
func textEvidence(_ url: URL, start: Date) throws -> Evidence {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    request.automaticallyDetectsLanguage = true
    let handler = VNImageRequestHandler(url: url, options: [:])
    try handler.perform([request])
    let blocks = (request.results ?? []).compactMap { observation -> Block? in
        guard let candidate = observation.topCandidates(1).first else { return nil }
        return Block(text: candidate.string, bounds: bounds(observation.boundingBox), confidence: candidate.confidence)
    }
    return Evidence(engine: "apple-vision-text", text: blocks.map(\.text).joined(separator: "\n"), coordinates: "normalized-bottom-left", blocks: blocks, tables: [], lists: [], elapsed_ms: Date().timeIntervalSince(start) * 1000)
}
@available(macOS 26.0, *)
func documentEvidence(_ url: URL, start: Date) async throws -> Evidence {
    var request = RecognizeDocumentsRequest()
    request.textRecognitionOptions.useLanguageCorrection = false
    request.textRecognitionOptions.automaticallyDetectLanguage = true
    request.barcodeDetectionOptions.enabled = false
    let observations = try await request.perform(on: url)
    var blocks: [Block] = []
    var tables: [Table] = []
    var lists: [TextList] = []
    for observation in observations {
        let document = observation.document
        for paragraph in document.paragraphs {
            blocks.append(Block(text: paragraph.transcript, bounds: bounds(paragraph.boundingRegion.boundingBox.cgRect), confidence: nil))
        }
        for table in document.tables {
            let rows = table.rows.map { row in row.map { cell in
                Cell(text: cell.content.text.transcript,
                     bounds: bounds(cell.content.boundingRegion.boundingBox.cgRect),
                     rowRange: [cell.rowRange.lowerBound, cell.rowRange.upperBound],
                     columnRange: [cell.columnRange.lowerBound, cell.columnRange.upperBound])
            }}
            tables.append(Table(bounds: bounds(table.boundingRegion.boundingBox.cgRect), rows: rows))
        }
        for list in document.lists {
            lists.append(TextList(bounds: bounds(list.boundingRegion.boundingBox.cgRect), items: list.items.map { $0.markerString + $0.itemString }))
        }
    }
    return Evidence(engine: "apple-vision-document", text: observations.map { $0.document.text.transcript }.joined(separator: "\n"), coordinates: "normalized-bottom-left", blocks: blocks, tables: tables, lists: lists, elapsed_ms: Date().timeIntervalSince(start) * 1000)
}

let arguments = Array(CommandLine.arguments.dropFirst())
Task {
    do {
        guard arguments.count == 3, arguments[1] == "--mode", ["text", "document"].contains(arguments[2]) else {
            throw AdapterError.invalid("Usage: native-vision IMAGE --mode text|document")
        }
        let url = URL(fileURLWithPath: arguments[0]).standardizedFileURL
        guard FileManager.default.fileExists(atPath: url.path) else {
            throw AdapterError.invalid("Image does not exist: \(url.path)")
        }
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil), CGImageSourceGetCount(source) > 0 else {
            throw AdapterError.invalid("Input must be a supported image; render PDF pages first")
        }
        let start = Date()
        let result: Evidence
        if arguments[2] == "text" {
            result = try textEvidence(url, start: start)
        } else if #available(macOS 26.0, *) {
            result = try await documentEvidence(url, start: start)
        } else {
            throw AdapterError.invalid("Structured document recognition requires macOS 26 or newer")
        }
        try emit(result, to: .standardOutput)
        exit(0)
    } catch {
        try? emit(Failure(error: String(describing: error)), to: .standardError)
        exit(1)
    }
}
dispatchMain()
