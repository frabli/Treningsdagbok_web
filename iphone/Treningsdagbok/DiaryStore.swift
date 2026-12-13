import Foundation
import Combine

struct ImportConflict: Identifiable {
    var id: String { incoming.id }
    let current: Workout
    let incoming: Workout
}

struct BlockedImport: Identifiable {
    var id: String { workout.id }
    let workout: Workout
    let reason: String
}

struct ImportPreview: Identifiable {
    let id = UUID()
    let newRows: [Workout]
    let unchanged: [Workout]
    let conflicts: [ImportConflict]
    let blocked: [BlockedImport]
    let generation: Int
}

@MainActor
final class DiaryStore: ObservableObject {
    @Published private(set) var workouts: [Workout] = []
    @Published private(set) var loadProblem: String?
    @Published private(set) var backupCount: Int?
    @Published private(set) var canWrite = false

    private let directory: URL
    private let dataURL: URL
    private let backupURL: URL
    private var loadedData: Data?
    private var generation = 0

    init(directory: URL? = nil) {
        let folder = directory ?? FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        self.directory = folder
        dataURL = folder.appendingPathComponent("treningsdagbok-iphone.json")
        backupURL = folder.appendingPathComponent("treningsdagbok-forrige.json")
        reload()
    }

    func reload() {
        generation += 1
        canWrite = false
        loadProblem = nil
        backupCount = (try? Data(contentsOf: backupURL)).flatMap { try? DiaryPackage.decode($0).count }
        do {
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
            if !FileManager.default.fileExists(atPath: dataURL.path) {
                guard !FileManager.default.fileExists(atPath: backupURL.path) else {
                    throw DiaryError("Dagbokfilen mangler, men en tidligere versjon finnes. Gjenopprett den hvis du vil bruke den.")
                }
                workouts = []
                loadedData = nil
                canWrite = true
                return
            }
            let bytes = try Data(contentsOf: dataURL)
            let rows = try DiaryPackage.decode(bytes)
            workouts = rows
            loadedData = bytes
            canWrite = true
        } catch {
            // Keep the file untouched and block writes until it can be read or restored.
            loadProblem = "Kunne ikke lese dagboka. Ingen filer er overskrevet. \(error.localizedDescription)"
        }
    }

    private func persist(_ candidate: [Workout]) throws {
        guard canWrite else { throw DiaryError("Dagboka må kunne leses før du kan lagre endringer.") }
        let checked = try Workout.validateAll(candidate)
        let bytes = try DiaryPackage.encode(checked)
        let current = try currentBytes()
        guard current == loadedData else { throw DiaryError("Dagbokfilen er endret utenfor appen. Velg «Les lagringen på nytt» før du fortsetter.") }
        do {
            if let current { try current.write(to: backupURL, options: .atomic) }
            guard try currentBytes() == loadedData else {
                throw DiaryError("Dagbokfilen ble endret under lagring. Velg «Les lagringen på nytt» før du fortsetter.")
            }
            try bytes.write(to: dataURL, options: .atomic)
        } catch {
            throw DiaryError("Kunne ikke lagre. Sjekk ledig plass og prøv igjen. \(error.localizedDescription)")
        }
        // Publish only after the complete new file is on disk.
        workouts = checked
        loadedData = bytes
        generation += 1
        backupCount = (try? Data(contentsOf: backupURL)).flatMap { try? DiaryPackage.decode($0).count }
    }

    private func currentBytes() throws -> Data? {
        guard FileManager.default.fileExists(atPath: dataURL.path) else { return nil }
        return try Data(contentsOf: dataURL)
    }

    func save(_ workout: Workout) throws {
        let checked = try workout.validated()
        var candidate = workouts.filter { $0.id != checked.id }
        candidate.append(checked)
        try persist(candidate)
    }

    func delete(id: String) throws {
        guard workouts.contains(where: { $0.id == id }) else { throw DiaryError("Økta finnes ikke lenger på iPhonen.") }
        try persist(workouts.filter { $0.id != id })
    }

    func slotOccupied(date: String, session: Int, excludingID: String? = nil) -> Bool {
        workouts.contains { $0.dato == date && $0.okt == session && $0.id != excludingID }
    }

    func firstAvailableSession(date: String, excludingID: String? = nil) -> Int? {
        (1...3).first { !slotOccupied(date: date, session: $0, excludingID: excludingID) }
    }

    func restoreBackup() throws {
        let bytes = try Data(contentsOf: backupURL)
        let rows = try DiaryPackage.decode(bytes)
        if FileManager.default.fileExists(atPath: dataURL.path) {
            let current = try Data(contentsOf: dataURL)
            let archive = directory.appendingPathComponent("treningsdagbok-for-gjenoppretting-\(UUID().uuidString.lowercased()).json")
            try current.write(to: archive, options: .atomic)
        }
        try bytes.write(to: dataURL, options: .atomic)
        workouts = rows
        loadedData = bytes
        canWrite = true
        loadProblem = nil
        generation += 1
        backupCount = rows.count
    }

    func exportFile() throws -> URL {
        guard canWrite else { throw DiaryError("Dagboka må kunne leses før den kan deles.") }
        let bytes = try DiaryPackage.encode(workouts)
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("Treningsdagbok-deling", isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let name = "treningsdagbok-\(DiaryDates.today)-\(UUID().uuidString.prefix(8).lowercased()).json"
        let url = folder.appendingPathComponent(name)
        try bytes.write(to: url, options: .atomic)
        return url
    }

    func previewImport(url: URL) throws -> ImportPreview {
        guard canWrite else { throw DiaryError("Dagboka må kunne leses før du kan importere økter.") }
        let access = url.startAccessingSecurityScopedResource()
        defer { if access { url.stopAccessingSecurityScopedResource() } }
        let size = try url.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0
        guard size <= 12 * 1024 * 1024 else { throw DiaryError("Filen må være mindre enn 12 MB.") }
        let bytes = try Data(contentsOf: url)
        guard bytes.count <= 12 * 1024 * 1024 else { throw DiaryError("Filen må være mindre enn 12 MB.") }
        let incoming = try DiaryPackage.decode(bytes)
        let existing = Dictionary(uniqueKeysWithValues: workouts.map { ($0.id, $0) })
        var newRows: [Workout] = [], unchanged: [Workout] = [], conflicts: [ImportConflict] = [], blocked: [BlockedImport] = []
        for row in incoming {
            if let current = existing[row.id] {
                if current == row { unchanged.append(row) }
                else { conflicts.append(ImportConflict(current: current, incoming: row)) }
            } else if slotOccupied(date: row.dato, session: row.okt) {
                blocked.append(BlockedImport(workout: row, reason: "En annen økt har allerede øktnummer \(row.okt) på denne datoen."))
            } else {
                newRows.append(row)
            }
        }
        return ImportPreview(newRows: newRows, unchanged: unchanged, conflicts: conflicts, blocked: blocked, generation: generation)
    }

    func applyImport(_ preview: ImportPreview, newIDs: Set<String>, replaceIDs: Set<String>) throws -> Int {
        guard preview.generation == generation else { throw DiaryError("Dagboka er endret. Åpne filen igjen for en ny forhåndsvisning.") }
        guard newIDs.isSubset(of: Set(preview.newRows.map(\.id))),
              replaceIDs.isSubset(of: Set(preview.conflicts.map(\.id))) else { throw DiaryError("Ugyldig importvalg.") }
        let selectedNew = preview.newRows.filter { newIDs.contains($0.id) }
        let replacements = preview.conflicts.filter { replaceIDs.contains($0.id) }.map(\.incoming)
        guard !selectedNew.isEmpty || !replacements.isEmpty else { throw DiaryError("Velg minst én økt å importere.") }
        var rows = workouts.filter { !replaceIDs.contains($0.id) }
        rows.append(contentsOf: selectedNew)
        rows.append(contentsOf: replacements)
        // Validation checks all IDs, date slots and daily totals before writing any row.
        try persist(rows)
        return selectedNew.count + replacements.count
    }
}
