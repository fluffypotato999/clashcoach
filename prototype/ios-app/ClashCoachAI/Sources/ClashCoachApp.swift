import SwiftUI

@main
struct ClashCoachApp: App {
    @StateObject private var appState = AppState()

    var body: some Scene {
        WindowGroup {
            if appState.isAuthenticated {
                MainTabView()
                    .environmentObject(appState)
            } else {
                OnboardingView()
                    .environmentObject(appState)
            }
        }
        #if os(macOS)
        .windowStyle(.titleBar)
        .windowToolbarStyle(.unified)
        #endif
    }
}

@MainActor
final class AppState: ObservableObject {
    @Published var isAuthenticated = false
    @Published var playerTag: String = ""
    @Published var playerTrophies: Int = 0
    @Published var currentDeck: [String] = []
    @Published var subscription: SubscriptionTier = .free

    enum SubscriptionTier { case free, pro, elite }
}
