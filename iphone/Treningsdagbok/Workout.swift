import Foundation

struct DiaryError: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}

enum DiaryDates {
    static var calendar: Calendar {
        var value = Calendar(identifier: .gregorian)
        value.timeZone = TimeZone(secondsFromGMT: 0)!
        value.locale = Locale(identifier: "en_US_POSIX")
        return value
    }

    static func date(_ string: String) -> Date? {
        guard string.range(of: #"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"#, options: .regularExpression) != nil else { return nil }
        let parts = string.split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3, (1900...9998).contains(parts[0]) else { return nil }
        let components = DateComponents(year: parts[0], month: parts[1], day: parts[2], hour: 12)
        guard let result = calendar.date(from: components) else { return nil }
        let actual = calendar.dateComponents([.year, .month, .day], from: result)
        guard actual.year == parts[0], actual.month == parts[1], actual.day == parts[2] else { return nil }
        return result
    }

    static func string(_ date: Date) -> String {
        let parts = calendar.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", parts.year!, parts.month!, parts.day!)
    }

    static var today: String {
        var local = Calendar(identifier: .gregorian)
        local.timeZone = .current
        let parts = local.dateComponents([.year, .month, .day], from: Date())
        return String(format: "%04d-%02d-%02d", parts.year!, parts.month!, parts.day!)
    }

    static func display(_ string: String) -> String {
        guard let day = date(string) else { return string }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "nb_NO")
        formatter.timeZone = calendar.timeZone
        formatter.dateStyle = .long
        return formatter.string(from: day)
    }
}

enum DiaryNumbers {
    static func validate(_ number: Decimal?, name: String, maximum: Int,
                         precision: Int = 0, minimum: Int = 0, positive: Bool = false) throws {
        guard var value = number else { return }
        var rounded = Decimal()
        NSDecimalRound(&rounded, &value, precision, .plain)
        guard !value.isNaN, value >= Decimal(minimum), value <= Decimal(maximum), rounded == value,
              !positive || value > 0 else {
            let decimals = precision == 0 ? "heltall" : "inntil \(precision) desimaler"
            let range = positive ? "større enn 0 og høyst \(maximum)" : "mellom \(minimum) og \(maximum)"
            throw DiaryError("\(name) må være \(range) (\(decimals)), eller stå tomt.")
        }
    }

    static func decimal(_ text: String, name: String, maximum: Int,
                        precision: Int = 0, minimum: Int = 0, positive: Bool = false) throws -> Decimal? {
        let input = text.trimmingCharacters(in: .whitespacesAndNewlines).replacingOccurrences(of: ",", with: ".")
        if input.isEmpty { return nil }
        guard input.count <= 80,
              input.range(of: #"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$"#,
                          options: .regularExpression) != nil,
              let number = Decimal(string: input, locale: Locale(identifier: "en_US_POSIX")) else {
            throw DiaryError("Kontroller \(name.lowercased()). Bruk et tall med punktum eller komma.")
        }
        // Check the original digits too: Decimal has finite precision and must not silently round input.
        let parts = input.lowercased().split(separator: "e", omittingEmptySubsequences: false)
        guard let exponent = parts.count == 2 ? Int(parts[1]) : 0, (-10000...10000).contains(exponent) else {
            throw DiaryError("Kontroller \(name.lowercased()). Tallet er for stort eller for lite.")
        }
        let mantissa = String(parts[0])
        let fractions = mantissa.contains(".") ? mantissa.split(separator: ".", omittingEmptySubsequences: false).last!.count : 0
        let digits = mantissa.filter { $0.isNumber }
        let excess = fractions - exponent - precision
        if excess > 0, !digits.suffix(min(excess, digits.count)).allSatisfy({ $0 == "0" }) {
            throw DiaryError("\(name) kan ha høyst \(precision) desimaler.")
        }
        try validate(number, name: name, maximum: maximum, precision: precision, minimum: minimum, positive: positive)
        return number
    }

    static func integer(_ text: String, name: String, maximum: Int, positive: Bool = false) throws -> Int? {
        guard let value = try decimal(text, name: name, maximum: maximum, positive: positive) else { return nil }
        return NSDecimalNumber(decimal: value).intValue
    }

    static func minutes(_ text: String, name: String) throws -> Int {
        let input = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if input.isEmpty { return 0 }
        if input.range(of: #"^[0-9]{1,2}:[0-5][0-9]$"#, options: .regularExpression) != nil {
            let parts = input.split(separator: ":").compactMap { Int($0) }
            let value = parts[0] * 60 + parts[1]
            guard value <= 1440 else { throw DiaryError("\(name) kan ikke være over 1 440 minutter.") }
            return value
        }
        guard input.range(of: #"^[0-9]+$"#, options: .regularExpression) != nil,
              let value = Int(input), value <= 1440 else {
            throw DiaryError("\(name): bruk hele minutter eller timer:minutter, for eksempel 90 eller 1:30.")
        }
        return value
    }

    static func text(_ number: Decimal?) -> String {
        guard let number else { return "" }
        return NSDecimalNumber(decimal: number).stringValue.replacingOccurrences(of: ".", with: ",")
    }

    static func text(_ number: Int?) -> String { number.map { String($0) } ?? "" }
}

struct Workout: Identifiable, Codable, Equatable {
    static let activities = ["Styrke vekter", "Styrke kroppsvekt", "Terrengløp", "Gateløp",
        "Romaskin", "Padlemaskin", "Stakeergometer", "Kombiøkt", "Padling vann", "Sykkel",
        "Ergometersykkel", "Langrenn", "Tur-ski", "Gange med sekk", "Ekspedisjon", "Svømming"]
    static let zones = ["Lett", "Moderat", "Hardt", "Max/distanse"]
    static let weatherSuggestions = ["Sol", "Skyet", "Regn", "Snø", "Tåke", "Vind", "Innendørs"]

    var id: String = UUID().uuidString.lowercased()
    var dato: String = DiaryDates.today
    var sted: String = ""
    var okt: Int = 1
    var aktivitet: String = "Romaskin"
    var lett: Int = 0
    var moderat: Int = 0
    var hardt: Int = 0
    var maks: Int = 0
    var snitt: Int?
    var topp: Int?
    var km: Decimal?
    var vekt: Decimal?
    var form: Int?
    var last: Decimal?
    var hoyde: Int?
    var vaer: String = ""
    var temperatur: Decimal?
    var notat: String = ""

    var minutes: [Int] { [lett, moderat, hardt, maks] }
    var tid: Int { minutes.reduce(0, +) }
    var intensitet: String {
        let indices = minutes.indices.filter { minutes[$0] > 0 }
        return indices.count == 1 ? Self.zones[indices[0]] : "Fordelt"
    }
    var durationLabel: String { Self.duration(tid) }
    static func duration(_ minutes: Int) -> String {
        let hours = minutes / 60, remainder = minutes % 60
        return hours == 0 ? "\(remainder) min" : remainder == 0 ? "\(hours) t" : "\(hours) t \(remainder) min"
    }
    var conditions: String {
        [vaer, temperatur.map { DiaryNumbers.text($0) + " °C" } ?? ""].filter { !$0.isEmpty }.joined(separator: " · ")
    }
    var symbol: String {
        switch aktivitet {
        case "Svømming": return "figure.pool.swim"
        case "Styrke vekter", "Styrke kroppsvekt": return "dumbbell.fill"
        case "Terrengløp", "Gateløp": return "figure.run"
        case "Sykkel", "Ergometersykkel": return "bicycle"
        case "Langrenn", "Tur-ski", "Stakeergometer": return "figure.skiing.crosscountry"
        case "Gange med sekk", "Ekspedisjon": return "figure.hiking"
        case "Romaskin", "Padlemaskin", "Padling vann": return "figure.rower"
        default: return "figure.mixed.cardio"
        }
    }
    var detailText: String {
        var lines = ["\(DiaryDates.display(dato)) · Økt \(okt)", aktivitet, durationLabel,
                     zip(Self.zones, minutes).filter { $0.1 > 0 }.map { "\($0.0): \($0.1) min" }.joined(separator: ", ")]
        if !sted.isEmpty { lines.append("Sted: \(sted)") }
        if !conditions.isEmpty { lines.append(conditions) }
        if let km { lines.append("Distanse: \(DiaryNumbers.text(km)) km") }
        if let snitt { lines.append("Snittpuls: \(snitt) bpm") }
        if let topp { lines.append("Makspuls: \(topp) bpm") }
        if let vekt { lines.append("Kroppsvekt: \(DiaryNumbers.text(vekt)) kg") }
        if let form { lines.append("Dagsform: \(form) av 5") }
        if let last { lines.append("Sekk/pulk: \(DiaryNumbers.text(last)) kg") }
        if let hoyde { lines.append("Høydemeter: \(hoyde) m") }
        if !notat.isEmpty { lines.append("Notat: \(notat)") }
        return lines.joined(separator: "\n")
    }

    func validated() throws -> Workout {
        var row = self
        guard let uuid = UUID(uuidString: id), id.count == 36 else { throw DiaryError("Økta har en ugyldig ID.") }
        row.id = uuid.uuidString.lowercased()
        guard DiaryDates.date(dato) != nil else { throw DiaryError("Kontroller datoen (år 1900–9998).") }
        guard Self.activities.contains(aktivitet) else { throw DiaryError("Velg en bevegelsesform.") }
        guard (1...3).contains(okt) else { throw DiaryError("Øktnummer må være 1, 2 eller 3.") }
        guard minutes.allSatisfy({ (0...1440).contains($0) }), (1...1440).contains(tid) else {
            throw DiaryError("Aktivitetstiden må være mellom 1 og 1 440 minutter.")
        }
        func trimmed(_ value: String, maximum: Int, name: String) throws -> String {
            let result = value.trimmingCharacters(in: .whitespacesAndNewlines)
            guard result.unicodeScalars.count <= maximum, !result.contains("\0") else {
                throw DiaryError("\(name) kan ha høyst \(maximum) tegn og kan ikke inneholde nulltegn.")
            }
            return result
        }
        row.sted = try trimmed(sted, maximum: 120, name: "Sted")
        row.vaer = try trimmed(vaer, maximum: 120, name: "Vær")
        row.notat = try trimmed(notat, maximum: 2000, name: "Notat")
        for (value, name, maximum, positive) in [(snitt, "Snittpuls", 300, true), (topp, "Makspuls", 300, true),
                (form, "Dagsform", 5, true), (hoyde, "Høydemeter", 99999, false)] {
            try DiaryNumbers.validate(value.map { Decimal($0) }, name: name, maximum: maximum, positive: positive)
        }
        try DiaryNumbers.validate(km, name: "Distanse", maximum: 9999, precision: 3)
        try DiaryNumbers.validate(vekt, name: "Kroppsvekt", maximum: 700, precision: 2, positive: true)
        try DiaryNumbers.validate(last, name: "Sekk/pulk", maximum: 1000, precision: 2)
        try DiaryNumbers.validate(temperatur, name: "Temperatur", maximum: 100, precision: 1, minimum: -100)
        if let snitt, let topp, snitt > topp { throw DiaryError("Snittpulsen kan ikke være høyere enn makspulsen.") }
        return row
    }

    static func validateAll(_ rows: [Workout]) throws -> [Workout] {
        var ids = Set<String>(), slots = Set<String>(), totals: [String: Int] = [:]
        let checked = try rows.map { try $0.validated() }
        for row in checked {
            guard ids.insert(row.id).inserted else { throw DiaryError("To økter har samme ID.") }
            guard slots.insert("\(row.dato)/\(row.okt)").inserted else {
                throw DiaryError("Økt \(row.okt) er allerede registrert \(row.dato). Velg et annet øktnummer.")
            }
            totals[row.dato, default: 0] += row.tid
            guard totals[row.dato, default: 0] <= 1440 else { throw DiaryError("Øktene \(row.dato) er til sammen lengre enn ett døgn.") }
        }
        return checked.sorted { $0.dato == $1.dato ? $0.okt < $1.okt : $0.dato > $1.dato }
    }

    enum CodingKeys: String, CodingKey {
        case id, dato, sted, okt, aktivitet, lett, moderat, hardt, maks, snitt, topp, km, vekt, form, last, hoyde, vaer, temperatur, notat
    }
    init() {}
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        dato = try c.decode(String.self, forKey: .dato)
        aktivitet = try c.decode(String.self, forKey: .aktivitet)
        okt = try c.decode(Int.self, forKey: .okt)
        sted = try c.decodeIfPresent(String.self, forKey: .sted) ?? ""
        notat = try c.decodeIfPresent(String.self, forKey: .notat) ?? ""
        vaer = try c.decodeIfPresent(String.self, forKey: .vaer) ?? ""
        lett = try c.decodeIfPresent(Int.self, forKey: .lett) ?? 0
        moderat = try c.decodeIfPresent(Int.self, forKey: .moderat) ?? 0
        hardt = try c.decodeIfPresent(Int.self, forKey: .hardt) ?? 0
        maks = try c.decodeIfPresent(Int.self, forKey: .maks) ?? 0
        snitt = try c.decodeIfPresent(Int.self, forKey: .snitt)
        topp = try c.decodeIfPresent(Int.self, forKey: .topp)
        km = try c.decodeIfPresent(Decimal.self, forKey: .km)
        vekt = try c.decodeIfPresent(Decimal.self, forKey: .vekt)
        form = try c.decodeIfPresent(Int.self, forKey: .form)
        last = try c.decodeIfPresent(Decimal.self, forKey: .last)
        hoyde = try c.decodeIfPresent(Int.self, forKey: .hoyde)
        temperatur = try c.decodeIfPresent(Decimal.self, forKey: .temperatur)
    }
    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(id, forKey: .id); try c.encode(dato, forKey: .dato); try c.encode(sted, forKey: .sted)
        try c.encode(okt, forKey: .okt); try c.encode(aktivitet, forKey: .aktivitet)
        try c.encode(lett, forKey: .lett); try c.encode(moderat, forKey: .moderat)
        try c.encode(hardt, forKey: .hardt); try c.encode(maks, forKey: .maks)
        try c.encode(snitt, forKey: .snitt); try c.encode(topp, forKey: .topp)
        try c.encode(km, forKey: .km); try c.encode(vekt, forKey: .vekt)
        try c.encode(form, forKey: .form); try c.encode(last, forKey: .last); try c.encode(hoyde, forKey: .hoyde)
        try c.encode(vaer, forKey: .vaer); try c.encode(temperatur, forKey: .temperatur); try c.encode(notat, forKey: .notat)
    }
}

struct DiaryPackage: Codable {
    static let formatName = "treningsdagbok.iphone"
    let format: String
    let versjon: Int
    let rader: [Workout]
    init(rows: [Workout]) { format = Self.formatName; versjon = 1; rader = rows }
    enum CodingKeys: String, CodingKey { case format, versjon, rader }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        format = try c.decode(String.self, forKey: .format)
        versjon = try c.decode(Int.self, forKey: .versjon)
        guard format == Self.formatName, versjon == 1 else { throw DiaryError("Dette er ikke en støttet Treningsdagbok-fil (versjon 1).") }
        rader = try c.decode([Workout].self, forKey: .rader)
    }
    static func decode(_ data: Data) throws -> [Workout] {
        let package = try JSONDecoder().decode(Self.self, from: data)
        return try Workout.validateAll(package.rader)
    }
    static func encode(_ rows: [Workout]) throws -> Data {
        let checked = try Workout.validateAll(rows)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        return try encoder.encode(Self(rows: checked))
    }
}
