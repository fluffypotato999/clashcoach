import { useState } from 'react';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Separator } from '@/components/ui/separator';
import { Skeleton } from '@/components/ui/skeleton';
import {
  TrendingUp,
  TrendingDown,
  Minus,
  Target,
  Shield,
  Clock,
  Swords,
  BarChart3,
  Zap,
} from 'lucide-react';
import { fetchPlayerAnalytics } from '@/lib/api';
import type { PlayerState, DeckStat, MatchupStat } from '@/lib/api';

interface PlayerAnalyticsProps {
  playerTag: string;
}

function TrendIcon({ direction }: { direction: string }) {
  if (direction === 'improving') return <TrendingUp className="h-4 w-4 text-green-400" />;
  if (direction === 'declining') return <TrendingDown className="h-4 w-4 text-red-400" />;
  return <Minus className="h-4 w-4 text-yellow-400" />;
}

function WinRateBar({ label, value }: { label: string; value: number | null }) {
  if (value === null) return null;
  const pct = Math.round(value * 100);
  const color =
    pct >= 55 ? 'bg-green-500' : pct >= 45 ? 'bg-yellow-500' : 'bg-red-500';
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-xs">
        <span className="text-muted-foreground">{label}</span>
        <span className="font-semibold text-foreground">{pct}%</span>
      </div>
      <div className="h-2 rounded-full bg-secondary/60 overflow-hidden">
        <div className={`h-full rounded-full ${color} transition-all`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

function DeckDisplay({ deck, label, labelColor }: { deck: DeckStat; label: string; labelColor: string }) {
  return (
    <div className="rounded-lg bg-secondary/30 p-3">
      <div className="flex items-center justify-between mb-2">
        <span className={`text-xs font-semibold ${labelColor}`}>{label}</span>
        <div className="flex items-center gap-2">
          <span className="text-xs text-muted-foreground">{deck.games} games</span>
          <Badge
            className={
              deck.win_rate >= 0.55
                ? 'bg-green-500/20 text-green-400 border-green-500/30'
                : deck.win_rate < 0.45
                  ? 'bg-red-500/20 text-red-400 border-red-500/30'
                  : 'bg-yellow-500/20 text-yellow-400 border-yellow-500/30'
            }
          >
            {Math.round(deck.win_rate * 100)}%
          </Badge>
        </div>
      </div>
      <div className="flex flex-wrap gap-1">
        {deck.cards.map((card, i) => (
          <Badge key={i} variant="secondary" className="text-[10px] px-1.5 py-0.5">
            {card}
          </Badge>
        ))}
      </div>
      <p className="text-[10px] text-muted-foreground mt-1">
        Confidence: {deck.confidence}
      </p>
    </div>
  );
}

function MatchupRow({ m }: { m: MatchupStat }) {
  const pct = Math.round(m.win_rate * 100);
  return (
    <div className="flex items-center justify-between py-1.5">
      <div className="flex-1 min-w-0">
        <p className="text-xs font-medium text-foreground truncate">{m.archetype}</p>
        <p className="text-[10px] text-muted-foreground">
          {m.games} games &middot; {m.confidence}
        </p>
      </div>
      <div className="flex items-center gap-2 flex-shrink-0">
        <span
          className={`text-xs font-bold ${
            pct >= 55 ? 'text-green-400' : pct < 45 ? 'text-red-400' : 'text-yellow-400'
          }`}
        >
          {pct}%
        </span>
        <span className="text-[10px] text-muted-foreground">{m.trend}</span>
      </div>
    </div>
  );
}

export function PlayerAnalyticsPanel({ playerTag }: PlayerAnalyticsProps) {
  const [state, setState] = useState<PlayerState | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function loadAnalytics() {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchPlayerAnalytics(playerTag);
      setState(data.player_state);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load analytics');
    } finally {
      setLoading(false);
    }
  }

  if (!state && !loading && !error) {
    return (
      <Card className="glass-card border-border/50">
        <CardContent className="p-4 text-center">
          <BarChart3 className="h-10 w-10 text-primary/40 mx-auto mb-3" />
          <h3 className="text-sm font-semibold text-foreground mb-1">Full Analytics</h3>
          <p className="text-xs text-muted-foreground mb-4">
            Deep dive into win rates, matchups, tilt analysis, and time-of-day patterns.
          </p>
          <Button
            onClick={loadAnalytics}
            className="bg-primary hover:bg-primary/80 text-primary-foreground"
          >
            <BarChart3 className="h-4 w-4 mr-2" />
            Load Analytics
          </Button>
        </CardContent>
      </Card>
    );
  }

  if (loading) {
    return (
      <Card className="glass-card border-border/50">
        <CardContent className="p-4 space-y-3">
          <Skeleton className="h-5 w-1/3 bg-secondary" />
          <Skeleton className="h-3 w-full bg-secondary" />
          <Skeleton className="h-3 w-full bg-secondary" />
          <Skeleton className="h-3 w-full bg-secondary" />
          <Skeleton className="h-16 w-full bg-secondary" />
        </CardContent>
      </Card>
    );
  }

  if (error) {
    return (
      <Card className="glass-card border-destructive/50">
        <CardContent className="p-4 text-center">
          <p className="text-sm text-destructive mb-2">{error}</p>
          <Button variant="secondary" size="sm" onClick={loadAnalytics}>
            Retry
          </Button>
        </CardContent>
      </Card>
    );
  }

  if (!state) return null;

  const overallPct = Math.round(state.win_rate_overall * 100);

  return (
    <div className="space-y-3">
      {/* Win Rate Trend */}
      <Card className="glass-card border-border/50">
        <CardContent className="p-4">
          <div className="flex items-center justify-between mb-3">
            <div className="flex items-center gap-2">
              <Target className="h-4 w-4 text-primary" />
              <h3 className="text-sm font-semibold text-foreground">Win Rate Trend</h3>
            </div>
            <div className="flex items-center gap-1.5">
              <TrendIcon direction={state.trend_direction} />
              <span className="text-xs font-medium text-foreground capitalize">
                {state.trend_direction}
              </span>
              <Badge variant="secondary" className="text-[10px] ml-1">
                {Math.round(state.trend_strength * 100)}% strength
              </Badge>
            </div>
          </div>
          <div className="space-y-2">
            <WinRateBar label="Last 10" value={state.win_rate_last_10} />
            <WinRateBar label="Last 20" value={state.win_rate_last_20} />
            <WinRateBar label="Last 50" value={state.win_rate_last_50} />
            <WinRateBar label="Overall" value={state.win_rate_overall} />
          </div>
          <Separator className="my-3" />
          <div className="flex items-center justify-between">
            <div className="text-center flex-1">
              <p className="text-lg font-bold text-foreground">{overallPct}%</p>
              <p className="text-[10px] text-muted-foreground">Win Rate</p>
            </div>
            <div className="text-center flex-1">
              <p className="text-lg font-bold text-foreground">{state.battles_analyzed}</p>
              <p className="text-[10px] text-muted-foreground">Analyzed</p>
            </div>
            <div className="text-center flex-1">
              <Badge
                className={
                  state.trophy_delta_7d > 0
                    ? 'bg-green-500/20 text-green-400 border-green-500/30'
                    : state.trophy_delta_7d < 0
                      ? 'bg-red-500/20 text-red-400 border-red-500/30'
                      : 'bg-secondary text-muted-foreground'
                }
              >
                {state.trophy_delta_7d > 0 ? '+' : ''}
                {state.trophy_delta_7d}
              </Badge>
              <p className="text-[10px] text-muted-foreground mt-1">7d Trophies</p>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Best / Worst Deck */}
      <Card className="glass-card border-border/50">
        <CardContent className="p-4">
          <div className="flex items-center gap-2 mb-3">
            <Shield className="h-4 w-4 text-blue-400" />
            <h3 className="text-sm font-semibold text-foreground">Deck Performance</h3>
            <Badge variant="secondary" className="text-[10px] ml-auto">
              Stability: {Math.round(state.deck_stability_score * 100)}%
            </Badge>
          </div>
          <p className="text-[10px] text-muted-foreground mb-2">
            {state.unique_decks_last_20} unique decks in last 20 games
          </p>
          <div className="space-y-2">
            {state.best_deck && (
              <DeckDisplay deck={state.best_deck} label="Best Deck" labelColor="text-green-400" />
            )}
            {state.worst_deck && (
              <DeckDisplay deck={state.worst_deck} label="Worst Deck" labelColor="text-red-400" />
            )}
            {!state.best_deck && !state.worst_deck && (
              <p className="text-xs text-muted-foreground text-center py-2">
                Not enough data for deck analysis
              </p>
            )}
          </div>
        </CardContent>
      </Card>

      {/* Matchup Table */}
      {(state.best_matchups.length > 0 || state.worst_matchups.length > 0) && (
        <Card className="glass-card border-border/50">
          <CardContent className="p-4">
            <div className="flex items-center gap-2 mb-3">
              <Swords className="h-4 w-4 text-primary" />
              <h3 className="text-sm font-semibold text-foreground">Matchups</h3>
            </div>
            {state.best_matchups.length > 0 && (
              <>
                <p className="text-[10px] font-semibold text-green-400 uppercase tracking-wide mb-1">
                  Best Matchups
                </p>
                {state.best_matchups.map((m, i) => (
                  <MatchupRow key={`best-${i}`} m={m} />
                ))}
              </>
            )}
            {state.best_matchups.length > 0 && state.worst_matchups.length > 0 && (
              <Separator className="my-2" />
            )}
            {state.worst_matchups.length > 0 && (
              <>
                <p className="text-[10px] font-semibold text-red-400 uppercase tracking-wide mb-1">
                  Worst Matchups
                </p>
                {state.worst_matchups.map((m, i) => (
                  <MatchupRow key={`worst-${i}`} m={m} />
                ))}
              </>
            )}
          </CardContent>
        </Card>
      )}

      {/* Tilt Analysis */}
      <Card className="glass-card border-border/50">
        <CardContent className="p-4">
          <div className="flex items-center gap-2 mb-3">
            <Zap className="h-4 w-4 text-yellow-400" />
            <h3 className="text-sm font-semibold text-foreground">Tilt Analysis</h3>
          </div>
          <div className="grid grid-cols-3 gap-3 text-center">
            <div>
              <p className="text-base font-bold text-foreground">
                {state.tilt_win_rate !== null ? `${Math.round(state.tilt_win_rate * 100)}%` : '--'}
              </p>
              <p className="text-[10px] text-muted-foreground">Tilt Win Rate</p>
            </div>
            <div>
              <p className="text-base font-bold text-foreground">
                {Math.round(state.baseline_win_rate * 100)}%
              </p>
              <p className="text-[10px] text-muted-foreground">Baseline</p>
            </div>
            <div>
              <p
                className={`text-base font-bold ${
                  state.tilt_impact !== null && state.tilt_impact < 0
                    ? 'text-red-400'
                    : 'text-foreground'
                }`}
              >
                {state.tilt_impact !== null
                  ? `${state.tilt_impact > 0 ? '+' : ''}${Math.round(state.tilt_impact * 100)}%`
                  : '--'}
              </p>
              <p className="text-[10px] text-muted-foreground">Impact</p>
            </div>
          </div>
          <p className="text-[10px] text-muted-foreground text-center mt-2">
            Confidence: {state.tilt_confidence}
          </p>
        </CardContent>
      </Card>

      {/* Time of Day */}
      {Object.keys(state.time_slot_data).length > 0 && (
        <Card className="glass-card border-border/50">
          <CardContent className="p-4">
            <div className="flex items-center gap-2 mb-3">
              <Clock className="h-4 w-4 text-purple-400" />
              <h3 className="text-sm font-semibold text-foreground">Time of Day</h3>
            </div>
            {state.best_time_slot && (
              <p className="text-xs text-green-400 mb-1">
                Best: {state.best_time_slot}
              </p>
            )}
            {state.worst_time_slot && (
              <p className="text-xs text-red-400 mb-2">
                Worst: {state.worst_time_slot}
              </p>
            )}
            <div className="grid grid-cols-2 gap-2">
              {Object.entries(state.time_slot_data).map(([slot, data]) => {
                const pct = Math.round(data.win_rate * 100);
                return (
                  <div key={slot} className="rounded-lg bg-secondary/30 p-2 text-center">
                    <p className="text-[10px] text-muted-foreground capitalize">{slot}</p>
                    <p
                      className={`text-sm font-bold ${
                        pct >= 55 ? 'text-green-400' : pct < 45 ? 'text-red-400' : 'text-yellow-400'
                      }`}
                    >
                      {pct}%
                    </p>
                    <p className="text-[10px] text-muted-foreground">{data.games} games</p>
                  </div>
                );
              })}
            </div>
          </CardContent>
        </Card>
      )}

      {/* Volatility */}
      <Card className="glass-card border-border/50">
        <CardContent className="p-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <BarChart3 className="h-4 w-4 text-muted-foreground" />
              <span className="text-xs text-muted-foreground">Result Volatility</span>
            </div>
            <Badge
              className={
                state.result_volatility === 'high'
                  ? 'bg-red-500/20 text-red-400 border-red-500/30'
                  : state.result_volatility === 'low'
                    ? 'bg-green-500/20 text-green-400 border-green-500/30'
                    : 'bg-yellow-500/20 text-yellow-400 border-yellow-500/30'
              }
            >
              {state.result_volatility}
            </Badge>
          </div>
          <p className="text-[10px] text-muted-foreground mt-1">
            Variance: {(state.win_rate_variance * 100).toFixed(1)}%
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
