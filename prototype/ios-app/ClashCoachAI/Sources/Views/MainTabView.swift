import SwiftUI

struct MainTabView: View {
    @EnvironmentObject var appState: AppState

    var body: some View {
        #if os(macOS)
        MacSidebarLayout()
        #else
        iPhoneTabLayout()
        #endif
    }
}

// ─── iOS Tab Bar ───────────────────────────────────────────────────────────────

struct iPhoneTabLayout: View {
    @State private var selectedTab = 0

    var body: some View {
        TabView(selection: $selectedTab) {
            DashboardView()
                .tabItem { Label("Home", systemImage: "square.grid.2x2") }
                .tag(0)

            BattlesView()
                .tabItem { Label("Battles", systemImage: "shield.lefthalf.filled") }
                .tag(1)

            CoachChatView()
                .tabItem { Label("Coach", systemImage: "bubble.left.and.bubble.right") }
                .tag(2)

            MetaTrendsView()
                .tabItem { Label("Trends", systemImage: "chart.line.uptrend.xyaxis") }
                .tag(3)

            DeckLabView()
                .tabItem { Label("Decks", systemImage: "rectangle.stack") }
                .tag(4)
        }
        .accentColor(Color("ClashGold"))
    }
}

// ─── macOS Sidebar ─────────────────────────────────────────────────────────────

struct MacSidebarLayout: View {
    @State private var selectedSection: NavSection = .dashboard

    enum NavSection: String, CaseIterable, Identifiable {
        case dashboard = "Dashboard"
        case battles = "My Battles"
        case coach = "AI Coach"
        case trends = "Meta Trends"
        case deckLab = "Deck Lab"
        case profile = "Profile"

        var id: String { rawValue }

        var icon: String {
            switch self {
            case .dashboard: return "square.grid.2x2"
            case .battles: return "shield.lefthalf.filled"
            case .coach: return "bubble.left.and.bubble.right"
            case .trends: return "chart.line.uptrend.xyaxis"
            case .deckLab: return "rectangle.stack"
            case .profile: return "person.circle"
            }
        }
    }

    var body: some View {
        NavigationSplitView {
            List(NavSection.allCases, selection: $selectedSection) { section in
                Label(section.rawValue, systemImage: section.icon)
                    .tag(section)
            }
            .listStyle(.sidebar)
            .navigationTitle("ClashCoach AI")
        } detail: {
            switch selectedSection {
            case .dashboard: DashboardView()
            case .battles: BattlesView()
            case .coach: CoachChatView()
            case .trends: MetaTrendsView()
            case .deckLab: DeckLabView()
            case .profile: ProfileView()
            }
        }
    }
}
