import AppKit
import ImageIO
import SwiftUI
import UniformTypeIdentifiers

private let base = FileManager.default.homeDirectoryForCurrentUser
    .appendingPathComponent("Documents/PhotoRelighting/Depth-Anything-V2")
private let blenderApp = URL(fileURLWithPath: "/Applications/Blender.app")
private let blender = blenderApp.appendingPathComponent("Contents/MacOS/Blender")
private let python = base.appendingPathComponent(".venv/bin/python")
private let model = base.appendingPathComponent("checkpoints/depth_anything_v2_vitb.pth")
private let sources = Bundle.main.resourceURL!

private enum PipelineError: LocalizedError {
    case stage(String, Int32)
    case output
    case space

    var errorDescription: String? {
        switch self {
        case let .stage(stage, status): "\(stage) tamamlanamadı (kod \(status)). Ayrıntılar işlem günlüğünde."
        case .output: "Blender projesi veya önizleme eksik."
        case .space: "Seçilen diskte proje oluşturmak için yeterli boş alan yok."
        }
    }
}

@MainActor
private final class Studio: ObservableObject {
    @Published var photo: URL?
    @Published var thumbnail: NSImage?
    @Published var dimensions: String?
    @Published var job: URL?
    @Published var blend: URL?
    @Published var preview: NSImage?
    @Published var isTargeted = false
    @Published var busy = false
    @Published var quality = "normal"
    @Published var device = "auto"
    @Published var message = ""
    @Published var output = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Pictures/Dreamy Atmosphere")
    private var running: Process?
    private var cancelled = false
    private var renderTimedOut = false

    var missing: [String] {
        let files = FileManager.default
        return [
            (files.isExecutableFile(atPath: blender.path), "Blender"),
            (files.isExecutableFile(atPath: python.path), "Depth Anything Python ortamı"),
            (files.isReadableFile(atPath: model.path), "Depth Anything V2 Base ağırlıkları")
        ].filter { !$0.0 }.map(\.1)
    }

    func select(_ url: URL) {
        guard !busy else { return }
        photo = url
        blend = nil
        job = nil
        preview = nil
        message = ""
        dimensions = nil
        thumbnail = nil
        if let image = CGImageSourceCreateWithURL(url as CFURL, nil) {
            let props = CGImageSourceCopyPropertiesAtIndex(image, 0, nil) as? [CFString: Any]
            if let w = props?[kCGImagePropertyPixelWidth] as? Int,
               let h = props?[kCGImagePropertyPixelHeight] as? Int {
                let orientation = props?[kCGImagePropertyOrientation] as? Int ?? 1
                dimensions = orientation >= 5 ? "\(h) × \(w)" : "\(w) × \(h)"
            }
            let options = [kCGImageSourceCreateThumbnailFromImageAlways: true as Any,
                           kCGImageSourceCreateThumbnailWithTransform: true as Any,
                           kCGImageSourceThumbnailMaxPixelSize: 1300 as Any] as CFDictionary
            if let cg = CGImageSourceCreateThumbnailAtIndex(image, 0, options) {
                thumbnail = NSImage(cgImage: cg, size: .zero)
            }
        }
    }

    func choosePhoto() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.image]
        panel.allowsMultipleSelection = false
        panel.begin { response in
            if response == .OK, let url = panel.url { self.select(url) }
        }
    }

    func chooseOutput() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.begin { response in
            if response == .OK, let url = panel.url { self.output = url }
        }
    }

    func pickProject() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [UTType(filenameExtension: "blend") ?? .data]
        panel.directoryURL = output
        panel.begin { response in
            if response == .OK, let url = panel.url { self.open(url) }
        }
    }

    func create() {
        guard let photo, !busy, missing.isEmpty else { return }
        busy = true
        cancelled = false
        blend = nil
        preview = nil
        Task {
            defer { busy = false; running = nil }
            do {
                let files = FileManager.default
                try files.createDirectory(at: output, withIntermediateDirectories: true)
                let byteCount = try photo.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0
                let free = try output.resourceValues(forKeys: [.volumeAvailableCapacityKey]).volumeAvailableCapacity
                if let free, free < max(64 * 1024 * 1024, byteCount * 3) { throw PipelineError.space }
                let safeName = photo.deletingPathExtension().lastPathComponent.prefix(48)
                let folder = output.appendingPathComponent("\(safeName)-\(UUID().uuidString.prefix(12))")
                try files.createDirectory(at: folder, withIntermediateDirectories: false)
                job = folder
                let log = folder.appendingPathComponent("Process.log")
                message = "Derinlik haritası hesaplanıyor…"
                let environment = ProcessInfo.processInfo.environment.merging(
                    ["PYTHONDONTWRITEBYTECODE": "1", "PYTORCH_ENABLE_MPS_FALLBACK": "1",
                     "PYTHONUNBUFFERED": "1"],
                    uniquingKeysWith: { _, new in new })
                let depthStatus = try await run(python, [
                    sources.appendingPathComponent("depth.py").path, "--source", photo.path,
                    "--job", folder.path, "--installation", base.path,
                    "--input-size", quality == "quick" ? "392" : "518", "--device", device == "cpu" ? "cpu" : "auto"
                ], environment, log)
                try checkCancellation()
                guard depthStatus == 0 else { throw PipelineError.stage("Derinlik", depthStatus) }

                message = "2.5B sahne ve Blender önizlemesi hazırlanıyor…"
                let setup = ["--background", "--factory-startup", "--disable-autoexec",
                             "--python-exit-code", "12", "--python", sources.appendingPathComponent("generate.py").path,
                             "--", "--job", folder.path, "--quality", quality, "--device"]
                let cyclesDevice = device == "cpu" ? "cpu" : "auto"
                renderTimedOut = false
                var status = try await run(blender, setup + [cyclesDevice], environment, log,
                                           deadline: device != "cpu" ? 180 : nil)
                try checkCancellation()
                if device != "cpu", renderTimedOut || (status != 0 && status != 12) {
                    message = "Metal önizlemesi tamamlanamadı. CPU ile yeniden deneniyor…"
                    status = try await run(blender, setup + ["cpu"], environment, log)
                    try checkCancellation()
                }
                guard status == 0 else { throw PipelineError.stage("Blender", status) }
                let project = folder.appendingPathComponent("Dreamy.blend")
                let png = folder.appendingPathComponent("Preview.png")
                guard files.isReadableFile(atPath: project.path),
                      let image = NSImage(contentsOf: png), image.isValid else { throw PipelineError.output }
                preview = image
                blend = project
                message = "Proje hazır."
                let editor = folder.appendingPathComponent("Optik.blend")
                guard files.isReadableFile(atPath: editor.path) else { throw PipelineError.output }
                open(editor)
            } catch is CancellationError {
                message = "İşlem iptal edildi."
            } catch {
                message = error.localizedDescription
            }
        }
    }

    private func checkCancellation() throws {
        if cancelled { throw CancellationError() }
    }

    func cancel() {
        cancelled = true
        running?.terminate()
        message = "İşlem durduruluyor…"
    }

    private func run(_ executable: URL, _ args: [String], _ environment: [String: String],
                     _ log: URL, deadline: Double? = nil) async throws -> Int32 {
        let process = Process()
        process.executableURL = executable
        process.arguments = args
        process.environment = environment
        process.currentDirectoryURL = log.deletingLastPathComponent()
        if !FileManager.default.fileExists(atPath: log.path) { try Data().write(to: log) }
        let handle = try FileHandle(forWritingTo: log)
        try handle.seekToEnd()
        defer { try? handle.close(); running = nil }
        process.standardOutput = handle
        process.standardError = handle
        running = process
        return try await withCheckedThrowingContinuation { continuation in
            process.terminationHandler = { finished in
                continuation.resume(returning: finished.terminationStatus)
            }
            do {
                try process.run()
                if let deadline {
                    Task { @MainActor [weak self, weak process] in
                        try? await Task.sleep(for: .seconds(deadline))
                        guard let self, let process, self.running === process, process.isRunning else { return }
                        self.renderTimedOut = true
                        process.terminate()
                    }
                }
            }
            catch { continuation.resume(throwing: error) }
        }
    }

    func open(_ project: URL, activates: Bool = true, onOpened: (() -> Void)? = nil) {
        let config = NSWorkspace.OpenConfiguration()
        config.createsNewApplicationInstance = true
        config.activates = activates
        config.arguments = ["--factory-startup", "--disable-autoexec", project.path,
                            "--python", sources.appendingPathComponent("open_project.py").path]
        NSWorkspace.shared.openApplication(at: blenderApp, configuration: config) { _, error in
            if let error {
                Task { @MainActor in self.message = "Proje kaydedildi. Blender açılamadı. \(error.localizedDescription)" }
            } else if let onOpened {
                Task { @MainActor in onOpened() }
            }
        }
    }
}

private struct StudioView: View {
    @StateObject private var studio = Studio()

    var body: some View {
        VStack(alignment: .leading, spacing: 20) {
            HStack(alignment: .center) {
                Text("Dreamy Atmosphere").font(.system(size: 29, weight: .semibold, design: .serif))
                Spacer()
                Button("Blender Dosyası Aç…", systemImage: "folder") { studio.pickProject() }
                    .disabled(studio.busy || !studio.missing.isEmpty)
            }

            ZStack {
                RoundedRectangle(cornerRadius: 18).fill(.black.opacity(0.20))
                if let photo = studio.preview ?? studio.thumbnail {
                    Image(nsImage: photo).resizable().scaledToFit()
                        .padding(12).clipShape(RoundedRectangle(cornerRadius: 18))
                } else {
                    VStack(spacing: 13) {
                        Image(systemName: "photo.on.rectangle.angled").font(.system(size: 32, weight: .light))
                        Text("Fotoğrafı buraya sürükle").font(.title3)
                        Button("Fotoğraf Seç…") { studio.choosePhoto() }
                    }.foregroundStyle(.secondary)
                }
            }
            .frame(minHeight: 220, maxHeight: .infinity)
            .overlay(RoundedRectangle(cornerRadius: 18)
                .strokeBorder(studio.isTargeted ? Color.accentColor : Color.secondary.opacity(0.22), lineWidth: studio.isTargeted ? 2 : 1))
            .dropDestination(for: URL.self) { urls, _ in
                guard let url = urls.first, url.isFileURL, !studio.busy else { return false }
                studio.select(url)
                return true
            } isTargeted: { studio.isTargeted = $0 }

            HStack {
                if let photo = studio.photo {
                    VStack(alignment: .leading, spacing: 3) {
                        Text(photo.lastPathComponent).fontWeight(.medium).lineLimit(1)
                        if let dims = studio.dimensions { Text(dims).font(.caption).foregroundStyle(.secondary) }
                    }
                    Button("Değiştir…") { studio.choosePhoto() }.disabled(studio.busy)
                }
                Spacer()
                Picker("Önizleme", selection: $studio.quality) {
                    Text("Hızlı").tag("quick")
                    Text("Normal").tag("normal")
                }.fixedSize().disabled(studio.busy)
                Picker("Aygıt", selection: $studio.device) {
                    Text("Otomatik").tag("auto")
                    Text("Metal (deneysel)").tag("metal")
                    Text("CPU").tag("cpu")
                }.fixedSize().disabled(studio.busy)
            }

            Divider()
            HStack(spacing: 10) {
                Button { studio.chooseOutput() } label: { Image(systemName: "folder.badge.gearshape") }
                    .help("Çıktı klasörünü seç").disabled(studio.busy)
                Text(studio.output.path).lineLimit(1).truncationMode(.middle)
                    .foregroundStyle(.secondary).font(.caption)
                Spacer()
                if let job = studio.job {
                    Button("Dosyalar") { NSWorkspace.shared.activateFileViewerSelecting([job]) }
                    Button("Günlük") { NSWorkspace.shared.open(job.appendingPathComponent("Process.log")) }
                }
            }

            HStack {
                if studio.busy { ProgressView().controlSize(.small) }
                let missing = studio.missing
                Text(missing.isEmpty ? studio.message : "Eksik: " + missing.joined(separator: ", "))
                    .foregroundStyle(.secondary).font(.callout)
                    .textSelection(.enabled)
                Spacer()
                if studio.busy {
                    Button("İptal", role: .cancel) { studio.cancel() }
                } else {
                    if let blend = studio.blend {
                        Button("Compositing’i Aç") {
                            let editor = blend.deletingLastPathComponent().appendingPathComponent("Optik.blend")
                            studio.open(FileManager.default.isReadableFile(atPath: editor.path) ? editor : blend)
                        }
                    }
                    Button("Blender Projesi Oluştur") { studio.create() }
                        .buttonStyle(.borderedProminent)
                        .disabled(studio.photo == nil || !missing.isEmpty)
                }
            }
        }
        .padding(25)
        .frame(minWidth: 720, minHeight: 550)
        .background(.regularMaterial)
    }
}

@main
struct DreamyAtmosphere: App {
    var body: some Scene {
        Window("Dreamy Atmosphere", id: "studio") { StudioView() }
            .defaultSize(width: 850, height: 650)
    }
}
