import SwiftUI
import UIKit
import UniformTypeIdentifiers

extension Color {
    static let diaryGreen = Color(uiColor: UIColor { traits in
        traits.userInterfaceStyle == .dark
            ? UIColor(red: 0.65, green: 0.87, blue: 0.55, alpha: 1)
            : UIColor(red: 0.06, green: 0.32, blue: 0.26, alpha: 1)
    })
}

private struct EditingWorkout: Identifiable {
    let id = UUID()
    let workout: Workout?
}
private struct SharedFile: Identifiable {
    let id = UUID()
    let url: URL
}

@MainActor
struct ContentView: View {
    @EnvironmentObject private var store: DiaryStore
    @State private var search = ""
    @State private var editing: EditingWorkout?
    @State private var sharing: SharedFile?
    @State private var importing: ImportPreview?
    @State private var showImporter = false
    @State private var deleting: Workout?
    @State private var confirmRestore = false
    @State private var errorMessage: String?

    private var filtered: [Workout] {
        let needle = search.trimmingCharacters(in: .whitespacesAndNewlines)
        return store.workouts.filter {
            needle.isEmpty || [$0.aktivitet, $0.sted, $0.vaer, $0.notat, $0.intensitet]
                .joined(separator: " ").localizedStandardContains(needle)
        }
    }
    private var days: [String] { Array(Set(filtered.map(\.dato))).sorted(by: >) }

    var body: some View {
        NavigationStack {
            List {
                if let problem = store.loadProblem {
                    Section {
                        Label("Dagboka kunne ikke åpnes", systemImage: "exclamationmark.triangle.fill")
                            .foregroundStyle(.orange).font(.headline)
                        Text(problem).font(.callout)
                        Button("Les lagringen på nytt") { store.reload() }
                        if let count = store.backupCount {
                            Button("Gjenopprett forrige versjon (\(count) økter)") { confirmRestore = true }
                        }
                    }
                }
                Section {
                    HStack {
                        Image(systemName: "leaf.fill").font(.largeTitle).foregroundStyle(Color.diaryGreen)
                        VStack(alignment: .leading, spacing: 4) {
                            Text("Din treningsdagbok").font(.headline)
                            Text("\(store.workouts.count) økter · \(Workout.duration(store.workouts.reduce(0) { $0 + $1.tid }))")
                                .font(.subheadline).foregroundStyle(.secondary)
                        }
                    }.padding(.vertical, 5)
                } footer: { Text("Øktene lagres på denne iPhonen.") }

                if filtered.isEmpty && store.canWrite {
                    Section {
                        ContentUnavailableView(search.isEmpty ? "Ingen økter ennå" : "Ingen økter funnet",
                                               systemImage: "figure.hiking",
                                               description: Text(search.isEmpty ? "Trykk på + for å registrere den første økta." : "Prøv et annet søk."))
                    }
                }
                ForEach(days, id: \.self) { day in
                    Section(DiaryDates.display(day)) {
                        ForEach(filtered.filter { $0.dato == day }) { workout in
                            Button { editing = EditingWorkout(workout: workout) } label: {
                                WorkoutRow(workout: workout)
                            }
                            .buttonStyle(.plain)
                            .disabled(!store.canWrite)
                            .swipeActions {
                                Button("Slett fra iPhone", systemImage: "trash", role: .destructive) { deleting = workout }
                                    .disabled(!store.canWrite)
                            }
                        }
                    }
                }
                Section {
                    Button("Del økter", systemImage: "square.and.arrow.up") {
                        do { sharing = SharedFile(url: try store.exportFile()) }
                        catch { errorMessage = error.localizedDescription }
                    }.disabled(!store.canWrite || store.workouts.isEmpty)
                    Button("Importer økter fra fil", systemImage: "square.and.arrow.down") { showImporter = true }
                        .disabled(!store.canWrite)
                } footer: {
                    Text("Del en JSON-fil med alle øktene via KDE Connect eller Lagre i Filer. På PC-en velger du filen i Treningsdagbok. Deling bekrefter ikke at PC-en har importert filen. Du kan dele alle øktene flere ganger; ID-ene følger med.")
                }
            }
            .navigationTitle("Treningsdagbok")
            .searchable(text: $search, prompt: "Sted, aktivitet, vær eller notat")
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Menu {
                        Button("Les lagringen på nytt", systemImage: "arrow.clockwise") { store.reload() }
                        if let count = store.backupCount {
                            Button("Gjenopprett forrige versjon (\(count) økter)", systemImage: "clock.arrow.circlepath") { confirmRestore = true }
                        }
                    } label: { Label("Lagring", systemImage: "ellipsis.circle") }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Ny økt", systemImage: "plus") { editing = EditingWorkout(workout: nil) }
                        .disabled(!store.canWrite)
                }
            }
            .sheet(item: $editing) { item in WorkoutEditor(workout: item.workout).environmentObject(store) }
            .sheet(item: $sharing) { file in
                FileShareSheet(fileURL: file.url) { sharing = nil }.ignoresSafeArea()
            }
            .sheet(item: $importing) { preview in ImportPreviewView(preview: preview).environmentObject(store) }
            .fileImporter(isPresented: $showImporter, allowedContentTypes: [.json], allowsMultipleSelection: false) { result in
                do {
                    guard let url = try result.get().first else { return }
                    importing = try store.previewImport(url: url)
                } catch { errorMessage = error.localizedDescription }
            }
            .alert("Treningsdagbok", isPresented: Binding(get: { errorMessage != nil }, set: { if !$0 { errorMessage = nil } })) {
                Button("OK", role: .cancel) {}
            } message: { Text(errorMessage ?? "") }
            .confirmationDialog("Slett økta fra iPhone?", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }), titleVisibility: .visible) {
                if let workout = deleting {
                    Button("Slett fra iPhone", role: .destructive) {
                        do { try store.delete(id: workout.id) }
                        catch { errorMessage = error.localizedDescription }
                        deleting = nil
                    }
                }
            } message: { Text("Dette sletter bare den lokale økta. Kopier som allerede er delt, beholdes.") }
            .confirmationDialog("Gjenopprett forrige versjon?", isPresented: $confirmRestore, titleVisibility: .visible) {
                Button("Gjenopprett forrige versjon") {
                    do { try store.restoreBackup() }
                    catch { errorMessage = error.localizedDescription }
                }
            } message: { Text("Den forrige lagrede versjonen erstatter dagboka på iPhonen. Filen som ligger her nå, beholdes som en egen kopi før gjenoppretting.") }
        }
    }
}

private struct WorkoutRow: View {
    let workout: Workout
    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: workout.symbol).font(.title2).foregroundStyle(Color.diaryGreen)
                .frame(width: 38, height: 42)
                .background(Color.diaryGreen.opacity(0.09), in: RoundedRectangle(cornerRadius: 12))
            VStack(alignment: .leading, spacing: 4) {
                Text(workout.aktivitet).font(.headline)
                Text("Økt \(workout.okt) · \(workout.durationLabel) · \(workout.intensitet)")
                    .font(.subheadline).foregroundStyle(.secondary)
                if !workout.sted.isEmpty { Text(workout.sted).font(.subheadline).foregroundStyle(.secondary) }
                if !workout.conditions.isEmpty { Text(workout.conditions).font(.caption).foregroundStyle(.secondary) }
                if let distance = workout.km { Text(DiaryNumbers.text(distance) + " km").font(.caption).foregroundStyle(.secondary) }
                if !workout.notat.isEmpty { Text(workout.notat).font(.caption).foregroundStyle(.secondary).lineLimit(2) }
            }
            Spacer(minLength: 0)
        }.padding(.vertical, 5)
    }
}

@MainActor
private struct ImportPreviewView: View {
    @EnvironmentObject private var store: DiaryStore
    @Environment(\.dismiss) private var dismiss
    let preview: ImportPreview
    @State private var newIDs: Set<String>
    @State private var replacements: Set<String> = []
    @State private var errorMessage: String?

    init(preview: ImportPreview) {
        self.preview = preview
        _newIDs = State(initialValue: Set(preview.newRows.map(\.id)))
    }
    private var selectedCount: Int { newIDs.count + replacements.count }
    private func selected(_ id: String, in set: Binding<Set<String>>) -> Binding<Bool> {
        Binding(get: { set.wrappedValue.contains(id) }, set: { checked in
            if checked { set.wrappedValue.insert(id) } else { set.wrappedValue.remove(id) }
        })
    }
    var body: some View {
        NavigationStack {
            List {
                Section {
                    Text("\(preview.newRows.count) nye · \(preview.unchanged.count) uendrede · \(preview.conflicts.count) endrede · \(preview.blocked.count) utelatt")
                    Text("Velg hvilke økter som skal lagres. Endrede økter med samme ID erstattes bare når du huker dem av.")
                        .font(.callout).foregroundStyle(.secondary)
                }
                if !preview.newRows.isEmpty {
                    Section("Nye økter") {
                        ForEach(preview.newRows) { workout in
                            Toggle(isOn: selected(workout.id, in: $newIDs)) { WorkoutRow(workout: workout) }
                        }
                    }
                }
                if !preview.conflicts.isEmpty {
                    Section("Samme økt har endringer") {
                        ForEach(preview.conflicts) { conflict in
                            VStack(alignment: .leading, spacing: 8) {
                                Text("\(DiaryDates.display(conflict.incoming.dato)) · Økt \(conflict.incoming.okt)").font(.headline)
                                Toggle("Bruk mottatt versjon", isOn: selected(conflict.id, in: $replacements))
                                DisclosureGroup("Sammenlign feltene") {
                                    VStack(alignment: .leading, spacing: 10) {
                                        Text("På iPhonen").font(.headline)
                                        Text(conflict.current.detailText)
                                        Divider()
                                        Text("Fra filen").font(.headline)
                                        Text(conflict.incoming.detailText)
                                    }.font(.callout).frame(maxWidth: .infinity, alignment: .leading)
                                }
                            }.padding(.vertical, 4)
                        }
                    }
                }
                if !preview.unchanged.isEmpty {
                    Section {
                        DisclosureGroup("\(preview.unchanged.count) uendrede økter beholdes") {
                            ForEach(preview.unchanged) { WorkoutRow(workout: $0) }
                        }
                    }
                }
                if !preview.blocked.isEmpty {
                    Section {
                        ForEach(preview.blocked) { item in
                            VStack(alignment: .leading) {
                                WorkoutRow(workout: item.workout)
                                Text("\(DiaryDates.display(item.workout.dato)): \(item.reason)")
                                    .font(.footnote).foregroundStyle(.secondary)
                            }
                        }
                    } header: { Text("Utelatt: øktnummer er i bruk") }
                    footer: { Text("En annen ID overskrives aldri. Flytt den lokale økta til et ledig øktnummer hvis begge skal beholdes, og åpne importfilen igjen.") }
                }
            }
            .navigationTitle("Kontroller import")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Avbryt") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Importer \(selectedCount)") {
                        do { _ = try store.applyImport(preview, newIDs: newIDs, replaceIDs: replacements); dismiss() }
                        catch { errorMessage = error.localizedDescription }
                    }.disabled(selectedCount == 0 || !store.canWrite)
                }
            }
            .alert("Kunne ikke importere", isPresented: Binding(get: { errorMessage != nil }, set: { if !$0 { errorMessage = nil } })) {
                Button("OK", role: .cancel) {}
            } message: { Text(errorMessage ?? "") }
        }
    }
}

// A real file attachment, anchored to a visible view when the share sheet is a popover on iPad.
private struct FileShareSheet: UIViewControllerRepresentable {
    let fileURL: URL
    let onFinish: () -> Void
    func makeUIViewController(context: Context) -> ShareContainerController {
        let controller = ShareContainerController()
        controller.fileURL = fileURL
        controller.onFinish = onFinish
        return controller
    }
    func updateUIViewController(_ controller: ShareContainerController, context: Context) {}
}

private final class ShareContainerController: UIViewController {
    var fileURL: URL?
    var onFinish: (() -> Void)?
    private var presentedShare = false
    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        guard !presentedShare else { return }
        presentedShare = true
        guard let fileURL else { onFinish?(); return }
        let activity = UIActivityViewController(activityItems: [fileURL], applicationActivities: nil)
        if let popover = activity.popoverPresentationController {
            popover.sourceView = view
            popover.sourceRect = CGRect(x: view.bounds.midX, y: view.bounds.midY, width: 1, height: 1)
            popover.permittedArrowDirections = []
        }
        activity.completionWithItemsHandler = { [weak self] _, _, _, _ in
            DispatchQueue.main.async { self?.onFinish?() }
        }
        present(activity, animated: true)
    }
}
