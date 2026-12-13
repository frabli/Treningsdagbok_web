import SwiftUI
import UIKit

private struct WorkoutDraft {
    var day: Date
    var session: Int
    var activity: String
    var place: String
    var duration: String
    var split: Bool
    var zone: Int
    var zoneMinutes: [String]
    var distance: String
    var averagePulse: String
    var maximumPulse: String
    var weight: String
    var form: Int
    var load: String
    var elevation: String
    var weather: String
    var temperature: String
    var note: String

    init(_ workout: Workout?) {
        let value = workout ?? Workout()
        day = DiaryDates.date(value.dato) ?? Date()
        session = value.okt; activity = value.aktivitet; place = value.sted
        duration = workout == nil ? "" : String(value.tid)
        split = value.minutes.filter { $0 > 0 }.count > 1
        zone = value.minutes.firstIndex(where: { $0 > 0 }) ?? 0
        zoneMinutes = value.minutes.map { $0 == 0 ? "" : String($0) }
        distance = DiaryNumbers.text(value.km)
        averagePulse = DiaryNumbers.text(value.snitt); maximumPulse = DiaryNumbers.text(value.topp)
        weight = DiaryNumbers.text(value.vekt); form = value.form ?? 0
        load = DiaryNumbers.text(value.last); elevation = DiaryNumbers.text(value.hoyde)
        weather = value.vaer; temperature = DiaryNumbers.text(value.temperatur); note = value.notat
    }

    func workout(id: String?) throws -> Workout {
        var row = Workout()
        if let id { row.id = id }
        row.dato = DiaryDates.string(day); row.okt = session
        row.aktivitet = activity; row.sted = place; row.vaer = weather; row.notat = note
        let minutes: [Int]
        if split {
            minutes = try zip(zoneMinutes, Workout.zones).map { try DiaryNumbers.minutes($0.0, name: $0.1) }
        } else {
            let total = try DiaryNumbers.minutes(duration, name: "Aktivitetstid")
            minutes = (0..<4).map { $0 == zone ? total : 0 }
        }
        row.lett = minutes[0]; row.moderat = minutes[1]; row.hardt = minutes[2]; row.maks = minutes[3]
        row.km = try DiaryNumbers.decimal(distance, name: "Distanse", maximum: 9999, precision: 3)
        row.snitt = try DiaryNumbers.integer(averagePulse, name: "Snittpuls", maximum: 300, positive: true)
        row.topp = try DiaryNumbers.integer(maximumPulse, name: "Makspuls", maximum: 300, positive: true)
        row.vekt = try DiaryNumbers.decimal(weight, name: "Kroppsvekt", maximum: 700, precision: 2, positive: true)
        row.form = form == 0 ? nil : form
        row.last = try DiaryNumbers.decimal(load, name: "Sekk/pulk", maximum: 1000, precision: 2)
        row.hoyde = try DiaryNumbers.integer(elevation, name: "Høydemeter", maximum: 99999)
        row.temperatur = try DiaryNumbers.decimal(temperature, name: "Temperatur", maximum: 100, precision: 1, minimum: -100)
        return try row.validated()
    }
}

@MainActor
struct WorkoutEditor: View {
    @EnvironmentObject private var store: DiaryStore
    @Environment(\.dismiss) private var dismiss
    let workout: Workout?
    @State private var draft: WorkoutDraft
    @State private var showWeather: Bool
    @State private var showExtras: Bool
    @State private var initialized = false
    @State private var saving = false
    @State private var errorMessage: String?
    @State private var confirmDelete = false

    init(workout: Workout?) {
        self.workout = workout
        _draft = State(initialValue: WorkoutDraft(workout))
        _showWeather = State(initialValue: workout.map { !$0.vaer.isEmpty || $0.temperatur != nil } ?? false)
        _showExtras = State(initialValue: workout.map {
            $0.km != nil || $0.snitt != nil || $0.topp != nil || $0.vekt != nil || $0.form != nil || $0.last != nil || $0.hoyde != nil
        } ?? false)
    }

    private var occupied: Bool {
        store.slotOccupied(date: DiaryDates.string(draft.day), session: draft.session, excludingID: workout?.id)
    }

    private var splitTotal: String {
        do {
            let values = try zip(draft.zoneMinutes, Workout.zones).map { try DiaryNumbers.minutes($0.0, name: $0.1) }
            return Workout.duration(values.reduce(0, +))
        } catch { return "Kontroller minuttene" }
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("Økta") {
                    DatePicker("Dato", selection: $draft.day,
                               in: DiaryDates.date("1900-01-01")!...DiaryDates.date("9998-12-31")!,
                               displayedComponents: .date)
                        .environment(\.timeZone, DiaryDates.calendar.timeZone)
                        .environment(\.calendar, DiaryDates.calendar)
                    Picker("Øktnummer", selection: $draft.session) {
                        ForEach(1...3, id: \.self) { Text("Økt \($0)").tag($0) }
                    }.pickerStyle(.segmented)
                    if occupied {
                        Label("Øktnummeret er i bruk denne dagen. Velg et annet nummer eller en annen dato.", systemImage: "exclamationmark.circle")
                            .font(.footnote).foregroundStyle(.orange)
                    }
                    Picker("Bevegelsesform", selection: $draft.activity) {
                        ForEach(Workout.activities, id: \.self) { Text($0).tag($0) }
                    }
                    TextField("Sted (valgfritt)", text: $draft.place)
                        .textInputAutocapitalization(.sentences)
                }

                Section("Tid og intensitet") {
                    Toggle("Fordel tiden på intensiteter", isOn: $draft.split)
                        .onChange(of: draft.split) { _, split in
                            if split {
                                let previous = try? draft.zoneMinutes.map { try DiaryNumbers.minutes($0, name: "Tid") }
                                let total = try? DiaryNumbers.minutes(draft.duration, name: "Aktivitetstid")
                                if total == nil || previous?.reduce(0, +) != total {
                                    draft.zoneMinutes = (0..<4).map { $0 == draft.zone ? draft.duration : "" }
                                }
                            } else if let values = try? draft.zoneMinutes.map({ try DiaryNumbers.minutes($0, name: "Tid") }) {
                                draft.duration = String(values.reduce(0, +))
                                draft.zone = values.indices.max(by: { values[$0] < values[$1] }) ?? 0
                            }
                        }
                    if draft.split {
                        ForEach(0..<4, id: \.self) { index in
                            numberField(Workout.zones[index] + " (min)", text: $draft.zoneMinutes[index], keyboard: .numbersAndPunctuation)
                        }
                        LabeledContent("Aktivitetstid", value: splitTotal)
                    } else {
                        numberField("Aktivitetstid", text: $draft.duration, placeholder: "45 eller 1:30", keyboard: .numbersAndPunctuation)
                        Picker("Intensitet", selection: $draft.zone) {
                            ForEach(0..<4, id: \.self) { Text(Workout.zones[$0]).tag($0) }
                        }
                    }
                }

                Section {
                    DisclosureGroup("Vær og temperatur (valgfritt)", isExpanded: $showWeather) {
                        TextField("Vær", text: $draft.weather)
                        Menu("Værforslag") {
                            ForEach(Workout.weatherSuggestions, id: \.self) { weather in
                                Button(weather) { draft.weather = weather }
                            }
                        }
                        numberField("Temperatur (°C)", text: $draft.temperature, placeholder: "F.eks. -2,5", keyboard: .numbersAndPunctuation)
                    }
                }

                Section {
                    DisclosureGroup("Flere opplysninger (valgfritt)", isExpanded: $showExtras) {
                        numberField("Distanse (km)", text: $draft.distance)
                        numberField("Snittpuls (bpm)", text: $draft.averagePulse, keyboard: .numberPad)
                        numberField("Makspuls (bpm)", text: $draft.maximumPulse, keyboard: .numberPad)
                        numberField("Kroppsvekt (kg)", text: $draft.weight)
                        Picker("Dagsform", selection: $draft.form) {
                            Text("Ikke angitt").tag(0)
                            Text("1 · Dårlig").tag(1); Text("2 · Under middels").tag(2)
                            Text("3 · Middels").tag(3); Text("4 · God").tag(4); Text("5 · Svært god").tag(5)
                        }
                        numberField(draft.activity == "Gange med sekk" ? "Sekkvekt (kg)" : "Sekk/pulk (kg)", text: $draft.load)
                        numberField("Høydemeter (m)", text: $draft.elevation, keyboard: .numberPad)
                    }
                }

                Section("Notat (valgfritt)") {
                    TextEditor(text: $draft.note).frame(minHeight: 90).accessibilityLabel("Notat")
                }
                if workout != nil {
                    Section {
                        Button("Slett fra iPhone", role: .destructive) { confirmDelete = true }
                    } footer: {
                        Text("Sletting her påvirker ikke økter som allerede er delt med PC-en.")
                    }
                }
            }
            .navigationTitle(workout == nil ? "Ny økt" : "Rediger økt")
            .navigationBarTitleDisplayMode(.inline)
            .disabled(saving)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Avbryt") { dismiss() }.disabled(saving) }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Lagre") { save() }.fontWeight(.semibold).disabled(saving || occupied || !store.canWrite)
                }
                ToolbarItemGroup(placement: .keyboard) {
                    Spacer()
                    Button("Ferdig") { UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil) }
                }
            }
            .onAppear {
                guard !initialized else { return }
                initialized = true
                if workout == nil {
                    draft.session = store.firstAvailableSession(date: DiaryDates.string(draft.day)) ?? 1
                    draft.activity = store.workouts.first?.aktivitet ?? "Romaskin"
                }
            }
            .onChange(of: draft.day) { _, _ in
                if occupied { draft.session = store.firstAvailableSession(date: DiaryDates.string(draft.day), excludingID: workout?.id) ?? draft.session }
            }
            .alert("Kunne ikke lagre", isPresented: Binding(get: { errorMessage != nil }, set: { if !$0 { errorMessage = nil } })) {
                Button("OK", role: .cancel) {}
            } message: { Text(errorMessage ?? "") }
            .confirmationDialog("Slett økta fra iPhone?", isPresented: $confirmDelete, titleVisibility: .visible) {
                Button("Slett fra iPhone", role: .destructive) {
                    guard let workout else { return }
                    do { try store.delete(id: workout.id); dismiss() }
                    catch { errorMessage = error.localizedDescription }
                }
            } message: { Text("Økta slettes bare fra denne iPhonen. Kopier som er delt tidligere, beholdes.") }
        }
        .interactiveDismissDisabled(saving)
    }

    private func numberField(_ title: String, text: Binding<String>, placeholder: String = "Valgfritt",
                             keyboard: UIKeyboardType = .decimalPad) -> some View {
        HStack {
            Text(title)
            Spacer(minLength: 12)
            TextField(placeholder, text: text)
                .keyboardType(keyboard).multilineTextAlignment(.trailing)
                .frame(maxWidth: 160).accessibilityLabel(title)
        }
    }

    private func save() {
        saving = true
        defer { saving = false }
        do { try store.save(draft.workout(id: workout?.id)); dismiss() }
        catch { errorMessage = error.localizedDescription }
    }
}
