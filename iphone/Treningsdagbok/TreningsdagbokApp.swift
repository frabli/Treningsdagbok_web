import SwiftUI

@main
@MainActor
struct TreningsdagbokApp: App {
    @StateObject private var store = DiaryStore()

    var body: some Scene {
        WindowGroup {
            ContentView()
                .environmentObject(store)
                .tint(.diaryGreen)
                .environment(\.locale, Locale(identifier: "nb_NO"))
        }
    }
}
