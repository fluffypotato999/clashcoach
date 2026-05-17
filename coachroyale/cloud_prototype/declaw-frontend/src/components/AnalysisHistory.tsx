import { useState, useEffect } from 'react';
import { useAuth } from '@/hooks/useAuth';
import { getAnalysisHistory } from '@/lib/database';
import type { AnalysisRecord } from '@/lib/database';
import { Card } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Brain, Zap, Clock } from 'lucide-react';

interface Props {
  playerTag?: string;
}

export function AnalysisHistory({ playerTag }: Props) {
  const { user } = useAuth();
  const [history, setHistory] = useState<AnalysisRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [expanded, setExpanded] = useState<string | null>(null);

  useEffect(() => {
    if (!user) {
      setHistory([]);
      setLoading(false);
      return;
    }
    async function load() {
      try {
        const data = await getAnalysisHistory(playerTag, 10);
        setHistory(data);
      } catch (e) {
        console.error('Failed to load analysis history:', e);
      } finally {
        setLoading(false);
      }
    }
    load();
  }, [user, playerTag]);

  if (!user || loading || history.length === 0) return null;

  function timeAgo(dateStr: string) {
    const diff = Date.now() - new Date(dateStr).getTime();
    const mins = Math.floor(diff / 60000);
    if (mins < 60) return `${mins}m ago`;
    const hours = Math.floor(mins / 60);
    if (hours < 24) return `${hours}h ago`;
    return `${Math.floor(hours / 24)}d ago`;
  }

  const typeLabel: Record<string, string> = {
    quick_stats: 'Quick Stats',
    deck_tips: 'Deck Tips',
    battle_summary: 'Battle Summary',
    deep_analysis: 'Deep Analysis',
  };

  const typeIcon: Record<string, typeof Brain> = {
    quick_stats: Zap,
    deck_tips: Zap,
    battle_summary: Zap,
    deep_analysis: Brain,
  };

  return (
    <div className="space-y-2 mt-4">
      <h3 className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
        Past Analyses
      </h3>
      {history.map((h) => {
        const Icon = typeIcon[h.analysis_type] || Brain;
        return (
          <Card
            key={h.id}
            className="p-3 bg-card/50 cursor-pointer hover:bg-card transition-colors"
            onClick={() => setExpanded(expanded === h.id ? null : h.id)}
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Icon className="w-4 h-4 text-primary" />
                <Badge variant="secondary" className="text-xs">
                  {typeLabel[h.analysis_type] || h.analysis_type}
                </Badge>
                <span className="text-xs text-muted-foreground">{h.player_tag}</span>
              </div>
              <div className="flex items-center gap-1 text-xs text-muted-foreground">
                <Clock className="w-3 h-3" />
                {timeAgo(h.created_at)}
              </div>
            </div>
            {expanded === h.id && (
              <div className="mt-3 text-sm whitespace-pre-wrap border-t border-border pt-3">
                {h.result}
              </div>
            )}
          </Card>
        );
      })}
    </div>
  );
}
