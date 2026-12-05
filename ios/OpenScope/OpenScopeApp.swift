import SwiftUI

@main
struct OpenScopeApp: App {
    @StateObject private var model = AppModel()

    var body: some Scene {
        WindowGroup {
            RootView()
                .environmentObject(model)
                .preferredColorScheme(.dark)
                .tint(Color.mint)
                .task { await model.restoreSession() }
        }
    }
}

