import SwiftUI
import Charts

struct DashboardView: View {
    @EnvironmentObject var appState: AppState
    @StateObject private var viewModel = DashboardViewModel()

    var body: some View {
        ScrollView {
            VStack(spacing: 16) {
                // Profile header
                PlayerHeaderCard(
                    tag: "#ZK2026",
                    trophies: 7842,
                    rank: "Path of Legends"
                )

                // Meta pulse
                MetaPulseCard(
                    score: 72,
                    headline: "⚡ Mid-Ladder Shift",
                    insight: "Hog Rider decks +4.2% win rate this week"
                )

                // Stats row
                HStack(spacing: 12) {
                    StatCard(title: "WIN RATE", value: "63%", delta: "+3.1%", color: .green)
                    StatCard(title: "TODAY", value: "12", subtitle: "8W / 4L", color: .white)
                }

                // Win rate chart
                WinRateChart(dataPoints: viewModel.winRateData)

                // Recent battles
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        Text("RECENT BATTLES")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .kerning(1.2)
                        Spacer()
                        NavigationLink("View all →") { BattlesView() }
                            .font(.caption)
                            .foregroundStyle(Color("ClashGold"))
                    }

                    ForEach(viewModel.recentBattles) { battle in
                        BattleRowCard(battle: battle)
                    }
                }
            }
            .padding()
        }
        .background(Color("BackgroundPrimary"))
        .navigationTitle("Dashboard")
        .task { await viewModel.loadData() }
    }
}

// ─── Win Rate Chart ────────────────────────────────────────────────────────────

struct WinRateChart: View {
    let dataPoints: [WinRatePoint]

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("WIN RATE — 30 DAYS")
                .font(.caption)
                .foregroundStyle(.secondary)
                .kerning(1.2)

            Chart {
                ForEach(dataPoints) { point in
                    LineMark(
                        x: .value("Day", point.day),
                        y: .value("Win Rate", point.winRate)
                    )
                    .foregroundStyle(Color.green)
                    .interpolationMethod(.catmullRom)

                    AreaMark(
                        x: .value("Day", point.day),
                        y: .value("Win Rate", point.winRate)
                    )
                    .foregroundStyle(
                        LinearGradient(colors: [.green.opacity(0.3), .clear], startPoint: .top, endPoint: .bottom)
                    )
                    .interpolationMethod(.catmullRom)
                }
            }
            .chartYAxis {
                AxisMarks(values: [50, 60, 70]) { value in
                    AxisValueLabel { Text("\(value.as(Int.self) ?? 0)%") }
                    AxisGridLine(stroke: StrokeStyle(lineWidth: 0.5, dash: [4]))
                }
            }
            .chartXAxis(.hidden)
            .frame(height: 140)
        }
        .padding()
        .background(Color("BackgroundSecondary"))
        .clipShape(RoundedRectangle(cornerRadius: 12))
    }
}

// ─── Player Header ─────────────────────────────────────────────────────────────

struct PlayerHeaderCard: View {
    let tag: String
    let trophies: Int
    let rank: String

    var body: some View {
        HStack {
            ZStack {
                Circle()
                    .fill(Color("ClashGold"))
                    .frame(width: 44, height: 44)
                Text("ZK")
                    .font(.headline.bold())
                    .foregroundStyle(.black)
            }

            VStack(alignment: .leading, spacing: 2) {
                Text("ZeroKing_CR")
                    .font(.headline)
                Text("\(trophies) trophies · \(rank)")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer()

            Button {
                // Notifications
            } label: {
                Image(systemName: "bell")
                    .foregroundStyle(Color("ClashGold"))
            }
        }
        .padding()
        .background(Color("BackgroundSecondary"))
        .clipShape(RoundedRectangle(cornerRadius: 12))
    }
}

// ─── Meta Pulse Card ───────────────────────────────────────────────────────────

struct MetaPulseCard: View {
    let score: Int
    let headline: String
    let insight: String

    var body: some View {
        HStack {
            VStack(alignment: .leading, spacing: 4) {
                Text("META PULSE")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .kerning(1.2)
                Text(headline)
                    .font(.callout.bold())
                Text(insight)
                    .font(.caption)
                    .foregroundStyle(.green)
            }
            Spacer()
            VStack {
                Text("\(score)")
                    .font(.title.bold())
                    .foregroundStyle(Color("ClashGold"))
                Text("META\nSCORE")
                    .font(.caption2)
                    .foregroundStyle(Color("ClashGold"))
                    .multilineTextAlignment(.center)
            }
            .padding(12)
            .background(Color("ClashGold").opacity(0.15))
            .clipShape(RoundedRectangle(cornerRadius: 10))
        }
        .padding()
        .background(Color("BackgroundSecondary"))
        .clipShape(RoundedRectangle(cornerRadius: 12))
    }
}

// ─── Stat Card ─────────────────────────────────────────────────────────────────

struct StatCard: View {
    let title: String
    let value: String
    var subtitle: String? = nil
    var delta: String? = nil
    let color: Color

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title)
                .font(.caption2)
                .foregroundStyle(.secondary)
                .kerning(1.2)
            Text(value)
                .font(.title.bold())
                .foregroundStyle(color)
            if let delta {
                Text(delta)
                    .font(.caption)
                    .foregroundStyle(.green)
            }
            if let subtitle {
                Text(subtitle)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding()
        .background(Color("BackgroundSecondary"))
        .clipShape(RoundedRectangle(cornerRadius: 12))
    }
}

// ─── Battle Row Card ───────────────────────────────────────────────────────────

struct BattleRowCard: View {
    let battle: BattleSummary

    var body: some View {
        HStack {
            RoundedRectangle(cornerRadius: 3)
                .fill(battle.isVictory ? Color.green : Color.red)
                .frame(width: 4, height: 52)

            VStack(alignment: .leading, spacing: 2) {
                Text(battle.isVictory ? "VICTORY" : "DEFEAT")
                    .font(.caption.bold())
                    .foregroundStyle(battle.isVictory ? .green : .red)
                Text(battle.deckName)
                    .font(.callout)
                Text("vs \(battle.opponentDeck)")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }

            Spacer()

            VStack(alignment: .trailing, spacing: 4) {
                Text(battle.trophyChange > 0 ? "+\(battle.trophyChange)" : "\(battle.trophyChange)")
                    .font(.callout.bold())
                    .foregroundStyle(battle.isVictory ? .green : .red)

                Button("AI Analyze") { }
                    .font(.caption)
                    .foregroundStyle(Color("ClashGold"))
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color("ClashGold"), lineWidth: 0.5))
            }
        }
        .padding(12)
        .background(Color("BackgroundSecondary"))
        .clipShape(RoundedRectangle(cornerRadius: 10))
    }
}

// ─── Models + ViewModel ───────────────────────────────────────────────────────

struct WinRatePoint: Identifiable {
    let id = UUID()
    let day: Int
    let winRate: Double
}

struct BattleSummary: Identifiable {
    let id = UUID()
    let deckName: String
    let opponentDeck: String
    let isVictory: Bool
    let trophyChange: Int
}

@MainActor
final class DashboardViewModel: ObservableObject {
    @Published var winRateData: [WinRatePoint] = []
    @Published var recentBattles: [BattleSummary] = []

    func loadData() async {
        // Simulate data — replace with real API calls
        winRateData = (0..<30).map { day in
            WinRatePoint(day: day, winRate: Double.random(in: 55...68))
        }

        recentBattles = [
            BattleSummary(deckName: "Hog 2.6", opponentDeck: "Golem Night Witch", isVictory: true, trophyChange: 30),
            BattleSummary(deckName: "Hog 2.6", opponentDeck: "Lava Hound", isVictory: false, trophyChange: -18),
            BattleSummary(deckName: "Hog 2.6", opponentDeck: "Miner Wall Breakers", isVictory: true, trophyChange: 28),
        ]
    }
}

// Placeholder views for other tabs
struct BattlesView: View {
    var body: some View {
        Text("Battles — coming soon")
            .foregroundStyle(.secondary)
            .navigationTitle("My Battles")
    }
}

struct MetaTrendsView: View {
    var body: some View {
        Text("Meta Trends — coming soon")
            .foregroundStyle(.secondary)
            .navigationTitle("Meta Trends")
    }
}

struct DeckLabView: View {
    var body: some View {
        Text("Deck Lab — coming soon")
            .foregroundStyle(.secondary)
            .navigationTitle("Deck Lab")
    }
}

struct ProfileView: View {
    var body: some View {
        Text("Profile — coming soon")
            .foregroundStyle(.secondary)
            .navigationTitle("Profile")
    }
}

struct OnboardingView: View {
    @EnvironmentObject var appState: AppState

    var body: some View {
        VStack(spacing: 24) {
            ZStack {
                Circle()
                    .fill(Color("ClashGold"))
                    .frame(width: 80, height: 80)
                Text("CC")
                    .font(.largeTitle.bold())
                    .foregroundStyle(.black)
            }
            Text("ClashCoach AI")
                .font(.largeTitle.bold())
            Text("AI-powered Clash Royale coaching")
                .foregroundStyle(.secondary)
            Button("Sign In with Apple") {
                appState.isAuthenticated = true
            }
            .padding()
            .background(Color("ClashGold"))
            .foregroundStyle(.black)
            .clipShape(RoundedRectangle(cornerRadius: 12))
        }
        .padding()
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color("BackgroundPrimary"))
    }
}
