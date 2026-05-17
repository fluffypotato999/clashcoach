import { useState } from 'react';
import { Card, CardContent } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { Brain, Send, Crown } from 'lucide-react';
import { useSubscription } from '@/hooks/useSubscription';
import { UpgradeCard } from '@/components/UpgradeButton';
import { askCoachQuestion } from '@/lib/api';

interface CoachChatProps {
  playerTag: string;
}

interface ChatMessage {
  role: 'user' | 'coach';
  text: string;
}

const exampleQuestions = [
  'What deck changes would help me push past 6000 trophies?',
  'How should I play against Lavaloon matchups?',
];

export function CoachChat({ playerTag }: CoachChatProps) {
  const { isPro } = useSubscription();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);

  async function handleSend() {
    const question = input.trim();
    if (!question || loading) return;

    setInput('');
    setMessages((prev) => [...prev, { role: 'user', text: question }]);
    setLoading(true);

    try {
      const data = await askCoachQuestion(playerTag, question);
      setMessages((prev) => [...prev, { role: 'coach', text: data.answer }]);
    } catch {
      setMessages((prev) => [
        ...prev,
        { role: 'coach', text: 'Sorry, I had trouble answering. Please try again.' },
      ]);
    } finally {
      setLoading(false);
    }
  }

  function handleExampleClick(question: string) {
    if (!isPro || loading) return;
    setInput(question);
  }

  if (!isPro) {
    return (
      <Card className="glass-card border-border/50">
        <CardContent className="p-4">
          <div className="flex items-center gap-2 mb-3">
            <Brain className="h-4 w-4 text-chart-5 opacity-50" />
            <h3 className="text-sm font-semibold text-foreground/50">Ask the Coach</h3>
          </div>

          {/* Example questions as greyed-out placeholders */}
          <div className="space-y-2 mb-4">
            {exampleQuestions.map((q, i) => (
              <div
                key={i}
                className="flex items-start gap-2 rounded-lg bg-secondary/20 border border-border/20 p-2.5 opacity-50"
              >
                <Crown className="h-3.5 w-3.5 text-primary/40 mt-0.5 flex-shrink-0" />
                <p className="text-xs text-muted-foreground italic">&ldquo;{q}&rdquo;</p>
              </div>
            ))}
          </div>

          <UpgradeCard feature="Coach Chat" />
        </CardContent>
      </Card>
    );
  }

  return (
    <Card className="glass-card border-primary/30">
      <CardContent className="p-4">
        <div className="flex items-center gap-2 mb-3">
          <Brain className="h-4 w-4 text-primary" />
          <h3 className="text-sm font-semibold text-foreground">Ask the Coach</h3>
          <span className="inline-flex items-center rounded-md bg-primary/20 px-1.5 py-0.5 text-[10px] font-bold text-primary ring-1 ring-inset ring-primary/30">
            PRO
          </span>
        </div>

        {/* Chat messages */}
        {messages.length > 0 && (
          <div className="space-y-3 mb-4 max-h-80 overflow-y-auto">
            {messages.map((msg, i) => (
              <div
                key={i}
                className={`rounded-lg p-3 text-sm ${
                  msg.role === 'user'
                    ? 'bg-primary/10 border border-primary/20 ml-8'
                    : 'bg-secondary/50 border border-border/30 mr-8'
                }`}
              >
                {msg.role === 'coach' && (
                  <div className="flex items-center gap-1.5 mb-1">
                    <Brain className="h-3 w-3 text-primary" />
                    <span className="text-[10px] font-semibold text-primary">Coach</span>
                  </div>
                )}
                <p className="text-foreground/90 leading-relaxed whitespace-pre-wrap">{msg.text}</p>
              </div>
            ))}
            {loading && (
              <div className="bg-secondary/50 border border-border/30 mr-8 rounded-lg p-3">
                <div className="flex items-center gap-1.5 mb-1">
                  <Brain className="h-3 w-3 text-primary" />
                  <span className="text-[10px] font-semibold text-primary">Coach</span>
                </div>
                <div className="flex items-center gap-1 mt-1">
                  <span
                    className="h-2 w-2 rounded-full bg-primary animate-bounce"
                    style={{ animationDelay: '0ms' }}
                  />
                  <span
                    className="h-2 w-2 rounded-full bg-primary animate-bounce"
                    style={{ animationDelay: '150ms' }}
                  />
                  <span
                    className="h-2 w-2 rounded-full bg-primary animate-bounce"
                    style={{ animationDelay: '300ms' }}
                  />
                </div>
              </div>
            )}
          </div>
        )}

        {/* Example questions */}
        {messages.length === 0 && (
          <div className="space-y-2 mb-4">
            {exampleQuestions.map((q, i) => (
              <button
                key={i}
                onClick={() => handleExampleClick(q)}
                className="flex items-start gap-2 rounded-lg bg-secondary/30 border border-border/30 p-2.5 w-full text-left hover:bg-secondary/50 transition-colors"
              >
                <Crown className="h-3.5 w-3.5 text-primary mt-0.5 flex-shrink-0" />
                <p className="text-xs text-foreground/70">&ldquo;{q}&rdquo;</p>
              </button>
            ))}
          </div>
        )}

        {/* Input */}
        <div className="flex gap-2">
          <Input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') handleSend();
            }}
            placeholder="Ask your coach..."
            className="bg-secondary/30 border-border/40 text-sm"
            disabled={loading}
          />
          <Button
            size="sm"
            onClick={handleSend}
            disabled={loading || !input.trim()}
            className="bg-primary text-primary-foreground px-3 hover:bg-primary/90"
          >
            <Send className="h-4 w-4" />
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
