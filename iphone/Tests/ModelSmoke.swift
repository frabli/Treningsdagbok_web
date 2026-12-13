import Foundation

@main
@MainActor
struct ModelSmoke {
    static var checks = 0
    static func expect(_ condition: @autoclosure () throws -> Bool, _ message: String) throws {
        guard try condition() else { throw DiaryError("TESTFEIL: \(message)") }
        checks += 1
    }
    static func rejects(_ message: String, _ operation: () throws -> Void) throws {
        do { try operation() } catch { checks += 1; return }
        throw DiaryError("TESTFEIL: \(message) skulle ha blitt avvist.")
    }

    static func main() throws {
        let files = FileManager.default
        let folder = files.temporaryDirectory.appendingPathComponent("treningsdagbok-model-test-\(UUID().uuidString)", isDirectory: true)
        defer { try? files.removeItem(at: folder) }
        let primary = folder.appendingPathComponent("treningsdagbok-iphone.json")
        let backup = folder.appendingPathComponent("treningsdagbok-forrige.json")

        let cold = try DiaryNumbers.decimal("-12,5", name: "Temperatur", maximum: 100, precision: 1, minimum: -100)
        try expect(cold == Decimal(string: "-12.5"), "Komma og negativ temperatur")
        try expect(try DiaryNumbers.decimal("0", name: "Temperatur", maximum: 100, precision: 1, minimum: -100) == 0, "Null grader må beholdes")
        try expect(try DiaryNumbers.decimal(" ", name: "Temperatur", maximum: 100, precision: 1, minimum: -100) == nil, "Tomt tall er nil")
        for (text, precision) in [("12,5", 1), ("12,35", 2), ("12,345", 3)] {
            try expect(try DiaryNumbers.decimal(text, name: "Tall", maximum: 100, precision: precision) != nil, "Tillatt desimalpresisjon")
            try rejects("For mange desimaler") { _ = try DiaryNumbers.decimal(text + "1", name: "Tall", maximum: 100, precision: precision) }
        }
        for text in ["NaN", "101", "-100,1", "0,000000000000000000000000000000000000001"] {
            try rejects("Ugyldig temperatur \(text)") { _ = try DiaryNumbers.decimal(text, name: "Temperatur", maximum: 100, precision: 1, minimum: -100) }
        }
        try expect(try DiaryNumbers.minutes("1:30", name: "Tid") == 90, "Timer:minutter")
        try rejects("Ugyldige minutter") { _ = try DiaryNumbers.minutes("1:60", name: "Tid") }
        try expect(DiaryDates.date("2000-02-29") != nil && DiaryDates.date("1900-01-01") != nil, "Gyldige datoer")
        for date in ["1900-02-29", "2026-02-30", "1899-12-31", "9999-01-01"] {
            try expect(DiaryDates.date(date) == nil, "Ugyldig dato \(date)")
        }

        var first = Workout()
        first.id = "123E4567-E89B-42D3-A456-426614174000"
        first.dato = "2026-12-13"; first.aktivitet = "Svømming"; first.sted = "Basseng"
        first.lett = 30; first.hardt = 15; first.snitt = 135; first.topp = 170
        first.km = Decimal(string: "1.234"); first.vekt = Decimal(string: "72.35")
        first.form = 4; first.hoyde = 0; first.vaer = "Snø & vind"; first.temperatur = 0
        first.notat = "En rolig start\n6 × 50 m"
        first = try first.validated()
        try expect(first.id == first.id.lowercased() && first.tid == 45 && first.intensitet == "Fordelt", "UUID, tid og intensitet")
        let encoded = try DiaryPackage.encode([first])
        try expect(try DiaryPackage.decode(encoded) == [first], "Alle modellfelt overlever JSON-rundtur")
        let object = try JSONSerialization.jsonObject(with: encoded) as! [String: Any]
        let row = (object["rader"] as! [[String: Any]])[0]
        try expect(object["format"] as? String == "treningsdagbok.iphone" && object["versjon"] as? Int == 1, "Filformat og versjon")
        try expect(row["last"] is NSNull && (row["temperatur"] as? NSNumber)?.intValue == 0, "Null og null grader i JSON")
        try expect(row["tid"] == nil && row["intensitet"] == nil, "Avledede felt eksporteres ikke som sannhetskilde")
        var invalid = first; invalid.snitt = 180
        try rejects("Snittpuls over makspuls") { _ = try invalid.validated() }
        invalid = first; invalid.okt = 4
        try rejects("Øktnummer utenfor 1–3") { _ = try invalid.validated() }
        print("PASS modell, datoer, tall og JSON")

        let store = DiaryStore(directory: folder)
        try expect(store.canWrite && store.workouts.isEmpty, "Ny, tom testmappe")
        try store.save(first)
        let versionOne = try Data(contentsOf: primary)
        var second = first; second.id = UUID().uuidString.lowercased(); second.okt = 2
        second.lett = 45; second.hardt = 0
        try expect(second.intensitet == "Lett", "Én intensitet beregnes")
        try store.save(second)
        try expect(try Data(contentsOf: backup) == versionOne, "Forrige lagring beholdes")
        let reopened = DiaryStore(directory: folder)
        try expect(reopened.canWrite && reopened.workouts == store.workouts, "Lagre og åpne igjen")
        let before = try Data(contentsOf: primary), backupBefore = try Data(contentsOf: backup)
        let rowsBefore = store.workouts
        var duplicate = first; duplicate.id = UUID().uuidString.lowercased()
        try rejects("Annen ID på samme datospor") { try store.save(duplicate) }
        var tooLong = duplicate; tooLong.okt = 3; tooLong.lett = 1400; tooLong.hardt = 0
        try rejects("Døgnsum over 24 timer") { try store.save(tooLong) }
        try expect(try Data(contentsOf: primary) == before && store.workouts == rowsBefore, "Avvist batch endrer ikke minne eller disk")
        try expect(try Data(contentsOf: backup) == backupBefore, "Valideringsfeil endrer ikke backup")
        try files.removeItem(at: backup)
        try files.createDirectory(at: backup, withIntermediateDirectories: true)
        try rejects("Backup kan ikke skrives") { var changed = first; changed.notat = "Ikke lagret"; try store.save(changed) }
        try expect(try Data(contentsOf: primary) == before && store.workouts == rowsBefore, "Lagringsfeil publiserer ikke nye økter")
        try files.removeItem(at: backup); try backupBefore.write(to: backup, options: .atomic)
        print("PASS lokal lagring, backup og avvisning uten delvis lagring")

        let incomingFile = folder.appendingPathComponent("import.json")
        var changed = first; changed.notat = "Endret på PC"
        var newRow = second; newRow.id = UUID().uuidString.lowercased(); newRow.dato = "2026-12-14"; newRow.okt = 1
        try DiaryPackage.encode([changed, second, newRow]).write(to: incomingFile, options: .atomic)
        let preview = try store.previewImport(url: incomingFile)
        try expect(preview.newRows.count == 1 && preview.unchanged.count == 1 && preview.conflicts.count == 1, "Import skiller nye, uendrede og konflikter")
        try expect(try Data(contentsOf: primary) == before && store.workouts == rowsBefore, "Forhåndsvisning lagrer ingenting")
        try expect(try store.applyImport(preview, newIDs: [newRow.id], replaceIDs: []) == 1, "Nye økter kan importeres uten å velge konflikt")
        try expect(store.workouts.first(where: { $0.id == first.id }) == first, "Ikke valgt konflikt beholdes")
        try rejects("Gammel forhåndsvisning") { _ = try store.applyImport(preview, newIDs: [], replaceIDs: [first.id]) }
        let refreshed = try store.previewImport(url: incomingFile)
        try expect(try store.applyImport(refreshed, newIDs: [], replaceIDs: [first.id]) == 1, "Eksplisitt valgt konflikt erstattes")
        try expect(store.workouts.first(where: { $0.id == first.id }) == changed, "Valgt versjon lagres")
        let importedBytes = try Data(contentsOf: primary), importedRows = store.workouts
        try DiaryPackage.encode([duplicate]).write(to: incomingFile, options: .atomic)
        let blocked = try store.previewImport(url: incomingFile)
        try expect(blocked.blocked.count == 1 && blocked.newRows.isEmpty, "Annen ID på opptatt øktnummer utelates")
        try rejects("Blokkert ID kan ikke velges") { _ = try store.applyImport(blocked, newIDs: [duplicate.id], replaceIDs: []) }
        var moving = changed; moving.okt = second.okt
        try DiaryPackage.encode([moving]).write(to: incomingFile, options: .atomic)
        let movingPreview = try store.previewImport(url: incomingFile)
        try rejects("Valgt ID-konflikt kan ikke overskrive et annet datospor") {
            _ = try store.applyImport(movingPreview, newIDs: [], replaceIDs: [moving.id])
        }
        try expect(try Data(contentsOf: primary) == importedBytes && store.workouts == importedRows, "Importfeil endrer ingen økter")
        print("PASS importvalg, ID-konflikter og beskyttelse av andre økter")

        let validBackup = try Data(contentsOf: backup), backupRows = try DiaryPackage.decode(validBackup)
        let damaged = Data("{dette er ikke gyldig JSON".utf8)
        try damaged.write(to: primary, options: .atomic)
        let corrupt = DiaryStore(directory: folder)
        try expect(!corrupt.canWrite && corrupt.loadProblem != nil && corrupt.backupCount == backupRows.count, "Korrupt fil blokkerer skriving og finner lesbar backup")
        try rejects("Lagring over korrupt fil") { try corrupt.save(newRow) }
        try expect(try Data(contentsOf: primary) == damaged, "Korrupt original beholdes til eksplisitt gjenoppretting")
        try corrupt.restoreBackup()
        try expect(corrupt.canWrite && corrupt.loadProblem == nil && corrupt.workouts == backupRows, "Eksplisitt gjenoppretting oppdaterer modellen")
        try expect(try Data(contentsOf: primary) == validBackup, "Gjenopprettet fil er den tidligere backupen")
        let archives = try files.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
            .filter { $0.lastPathComponent.hasPrefix("treningsdagbok-for-gjenoppretting-") }
        try expect(archives.count == 1, "Gjenoppretting lager én arkivkopi")
        try expect(try Data(contentsOf: archives[0]) == damaged, "Skadet original arkiveres uendret")
        try expect(DiaryStore(directory: folder).workouts == backupRows, "Gjenopprettet dagbok kan åpnes igjen")
        print("PASS korrupt fil, skriveblokk og trygg gjenoppretting")
        print("ModelSmoke: \(checks) kontroller besto. Bare midlertidige testfiler ble brukt.")
    }
}
