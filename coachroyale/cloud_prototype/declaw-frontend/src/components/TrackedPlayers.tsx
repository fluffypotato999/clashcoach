import { useState, useEffect } from 'react';
import { useAuth } from '@/hooks/useAuth';
import { getTrackedPlayers, removeTrackedPlayer } from '@/lib/database';
import type { TrackedPlayer } from '@/lib/database';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Star, Trash2, Search } from 'lucide-react';

interface Props {
  onSelectPlayer: (tag: string) => void;
}

export function TrackedPlayers({ onSelectPlayer }: Props) {
  const { user } = useAuth();
  const [players, setPlayers] = useState<TrackedPlayer[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!user) {
      setPlayers([]);
      setLoading(false);
      return;
    }
    loadPlayers();
  }, [user]);

  async function loadPlayers() {
    try {
      const data = await getTrackedPlayers();
      setPlayers(data);
    } catch (e) {
      console.error('Failed to load tracked players:', e);
    } finally {
      setLoading(false);
    }
  }

  async function handleRemove(id: string) {
    await removeTrackedPlayer(id);
    setPlayers((prev) => prev.filter((p) => p.id !== id));
  }

  if (!user) return null;
  if (loading) return <div className="text-sm text-muted-foreground">Loading saved players...</div>;
  if (players.length === 0)
    return (
      <div className="text-sm text-muted-foreground">
        No saved players yet. Search for a player and they'll be saved automatically.
      </div>
    );

  return (
    <div className="space-y-2">
      <h3 className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
        Saved Players
      </h3>
      {players.map((p) => (
        <Card
          key={p.id}
          className="p-3 flex items-center justify-between bg-card/50 hover:bg-card transition-colors cursor-pointer group"
          onClick={() => onSelectPlayer(p.player_tag)}
        >
          <div className="flex items-center gap-2 min-w-0">
            {p.is_primary && (
              <Star className="w-3.5 h-3.5 text-primary flex-shrink-0" fill="currentColor" />
            )}
            <div className="min-w-0">
              <div className="text-sm font-medium truncate">{p.player_name || p.player_tag}</div>
              <div className="text-xs text-muted-foreground">{p.player_tag}</div>
            </div>
          </div>
          <div className="flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
            <Button
              variant="ghost"
              size="icon"
              className="h-7 w-7"
              onClick={(e) => {
                e.stopPropagation();
                onSelectPlayer(p.player_tag);
              }}
            >
              <Search className="w-3.5 h-3.5" />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              className="h-7 w-7 text-destructive"
              onClick={(e) => {
                e.stopPropagation();
                handleRemove(p.id);
              }}
            >
              <Trash2 className="w-3.5 h-3.5" />
            </Button>
          </div>
        </Card>
      ))}
    </div>
  );
}
