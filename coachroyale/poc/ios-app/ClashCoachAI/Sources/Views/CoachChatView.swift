import SwiftUI

// ─── Coach Chat View (iPhone + macOS) ─────────────────────────────────────────

struct CoachChatView: View {
    @StateObject private var viewModel = CoachChatViewModel()
    @EnvironmentObject var appState: AppState

    var body: some View {
        VStack(spacing: 0) {
            // Header
            CoachHeader()

            // Messages
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(spacing: 12) {
                        ForEach(viewModel.messages) { message in
                            MessageBubble(message: message)
                                .id(message.id)
                        }

                        if viewModel.isStreaming {
                            StreamingIndicator()
                        }
                    }
                    .padding()
                }
                .onChange(of: viewModel.messages.count) { _, _ in
                    if let last = viewModel.messages.last {
                        withAnimation { proxy.scrollTo(last.id, anchor: .bottom) }
                    }
                }
            }

            // Quick action chips
            QuickActionChips(onSelect: { chip in
                viewModel.sendMessage(chip)
            })

            // Input bar
            ChatInputBar(
                text: $viewModel.inputText,
                isDisabled: viewModel.isStreaming,
                onSend: {
                    viewModel.sendMessage(viewModel.inputText)
                }
            )
        }
        .background(Color("BackgroundPrimary"))
        .navigationTitle("AI Coach")
    }
}

// ─── Message Bubble ────────────────────────────────────────────────────────────

struct MessageBubble: View {
    let message: ChatMessage

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            if message.role == .assistant {
                // AI avatar
                ZStack {
                    Circle()
                        .fill(Color("ClashGold"))
                        .frame(width: 32, height: 32)
                    Text("AI")
                        .font(.caption2.bold())
                        .foregroundStyle(.black)
                }

                VStack(alignment: .leading, spacing: 4) {
                    Text("ClashCoach")
                        .font(.caption2)
                        .foregroundStyle(Color("ClashGold"))

                    Text(message.content)
                        .font(.callout)
                        .foregroundStyle(.primary)
                        .padding(12)
                        .background(Color("BackgroundSecondary"))
                        .clipShape(RoundedRectangle(cornerRadius: 12))
                        .overlay(alignment: .leading) {
                            RoundedRectangle(cornerRadius: 2)
                                .fill(Color("ClashGold"))
                                .frame(width: 3)
                                .offset(x: -1)
                        }
                }
                Spacer()
            } else {
                Spacer()
                Text(message.content)
                    .font(.callout)
                    .foregroundStyle(.black)
                    .padding(12)
                    .background(Color("ClashGold"))
                    .clipShape(RoundedRectangle(cornerRadius: 12))
            }
        }
    }
}

// ─── Quick Action Chips ────────────────────────────────────────────────────────

struct QuickActionChips: View {
    let onSelect: (String) -> Void

    let chips = [
        "What's the meta today?",
        "Fix my deck",
        "Best counter to Golem?",
        "How to improve elixir management?"
    ]

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(chips, id: \.self) { chip in
                    Button(chip) { onSelect(chip) }
                        .font(.caption)
                        .foregroundStyle(Color("ClashGold"))
                        .padding(.horizontal, 12)
                        .padding(.vertical, 6)
                        .background(
                            RoundedRectangle(cornerRadius: 16)
                                .stroke(Color("ClashGold"), lineWidth: 0.5)
                        )
                }
            }
            .padding(.horizontal)
            .padding(.vertical, 8)
        }
        .background(Color("BackgroundPrimary"))
    }
}

// ─── Streaming Indicator ───────────────────────────────────────────────────────

struct StreamingIndicator: View {
    @State private var phase = 0

    var body: some View {
        HStack(spacing: 4) {
            ForEach(0..<3) { i in
                Circle()
                    .fill(Color("ClashGold"))
                    .frame(width: 7, height: 7)
                    .opacity(phase == i ? 1.0 : 0.3)
            }
        }
        .padding(12)
        .background(Color("BackgroundSecondary"))
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .frame(maxWidth: .infinity, alignment: .leading)
        .onAppear {
            withAnimation(.easeInOut(duration: 0.5).repeatForever()) {
                phase = (phase + 1) % 3
            }
        }
    }
}

// ─── Chat Input Bar ────────────────────────────────────────────────────────────

struct ChatInputBar: View {
    @Binding var text: String
    let isDisabled: Bool
    let onSend: () -> Void

    var body: some View {
        HStack(spacing: 12) {
            TextField("Ask your coach...", text: $text, axis: .vertical)
                .lineLimit(1...4)
                .textFieldStyle(.plain)
                .padding(10)
                .background(Color("BackgroundSecondary"))
                .clipShape(RoundedRectangle(cornerRadius: 20))
                .disabled(isDisabled)

            Button(action: onSend) {
                Image(systemName: "arrow.up.circle.fill")
                    .font(.title2)
                    .foregroundStyle(text.isEmpty || isDisabled ? .gray : Color("ClashGold"))
            }
            .disabled(text.isEmpty || isDisabled)
        }
        .padding(.horizontal)
        .padding(.vertical, 8)
        .background(Color("BackgroundPrimary"))
    }
}

// ─── Coach Header ──────────────────────────────────────────────────────────────

struct CoachHeader: View {
    var body: some View {
        HStack {
            ZStack {
                Circle()
                    .fill(Color("ClashGold"))
                    .frame(width: 36, height: 36)
                Text("AI")
                    .font(.caption.bold())
                    .foregroundStyle(.black)
            }

            VStack(alignment: .leading, spacing: 2) {
                Text("ClashCoach")
                    .font(.headline)
                HStack(spacing: 4) {
                    Circle()
                        .fill(.green)
                        .frame(width: 6, height: 6)
                    Text("Online · claude-sonnet-4-6")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
            Spacer()
        }
        .padding()
        .background(Color("BackgroundSecondary"))
    }
}

// ─── ViewModel ────────────────────────────────────────────────────────────────

struct ChatMessage: Identifiable {
    let id = UUID()
    let role: Role
    var content: String
    let timestamp = Date()

    enum Role { case user, assistant }
}

@MainActor
final class CoachChatViewModel: ObservableObject {
    @Published var messages: [ChatMessage] = [
        ChatMessage(role: .assistant, content: "Hey! I'm your ClashCoach AI. I've analyzed your recent battles and I'm ready to help you climb. What would you like to work on today?")
    ]
    @Published var inputText = ""
    @Published var isStreaming = false

    private let apiBase = "http://localhost:8000"

    func sendMessage(_ text: String) {
        guard !text.trimmingCharacters(in: .whitespaces).isEmpty else { return }

        let userMessage = ChatMessage(role: .user, content: text)
        messages.append(userMessage)
        inputText = ""
        isStreaming = true

        Task {
            await streamCoachResponse(userMessage: text)
        }
    }

    private func streamCoachResponse(userMessage: String) async {
        var assistantMessage = ChatMessage(role: .assistant, content: "")
        messages.append(assistantMessage)
        let messageIndex = messages.count - 1

        // Build history for API
        let history = messages.dropLast(2).map { msg -> [String: String] in
            ["role": msg.role == .user ? "user" : "assistant", "content": msg.content]
        }

        let body: [String: Any] = [
            "message": userMessage,
            "player_tag": "#ZK2026",
            "player_trophies": 7842,
            "current_deck": ["Hog Rider", "Skeletons", "Cannon", "Fireball"],
            "conversation_history": history
        ]

        guard let url = URL(string: "\(apiBase)/coach/chat"),
              let bodyData = try? JSONSerialization.data(withJSONObject: body) else { return }

        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = bodyData

        do {
            let (stream, _) = try await URLSession.shared.bytes(for: request)

            for try await line in stream.lines {
                guard line.hasPrefix("data: ") else { continue }
                let jsonStr = String(line.dropFirst(6))
                guard let data = jsonStr.data(using: .utf8),
                      let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
                else { continue }

                if let type_ = json["type"] as? String {
                    if type_ == "text", let content = json["content"] as? String {
                        messages[messageIndex].content += content
                    } else if type_ == "done" {
                        isStreaming = false
                    }
                }
            }
        } catch {
            messages[messageIndex].content = "Connection error. Make sure the backend is running on localhost:8000."
            isStreaming = false
        }
    }
}
