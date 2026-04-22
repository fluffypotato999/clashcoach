import { useState, useEffect, useCallback, useRef } from 'react';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { SearchBar } from '@/components/SearchBar';
import { PlayerHeader } from '@/components/PlayerHeader';
import { StatsPanel } from '@/components/StatsPanel';
import { BattleLog } from '@/components/BattleLog';
import { AnalysisPanel } from '@/components/AnalysisPanel';
import { AuthButton } from '@/components/AuthButton';
import { TrackedPlayers } from '@/components/TrackedPlayers';
import { AnalysisHistory } from '@/components/AnalysisHistory';
import {
  PlayerHeaderSkeleton,
  StatsPanelSkeleton,
  BattleLogSkeleton,
} from '@/components/LoadingState';
import { fetchPlayer, fetchBattleLog } from '@/lib/api';
import type { PlayerData, Battle } from '@/lib/api';
import { resolvePlayerSide, battleResult } from '@/lib/battles';
import { useAuth } from '@/hooks/useAuth';
import { addTrackedPlayer, savePlayerSnapshot, saveBattles } from '@/lib/database';
import { Crown, BarChart3, Swords, Brain, RefreshCw } from 'lucide-react';
import { WeeklyPlanPanel } from '@/components/WeeklyPlan';
import { CoachChat } from '@/components/CoachChat';
import { UpgradeButton } from '@/components/UpgradeButton';
import { syncPlayer } from '@/lib/api';
import { supabase } from '@/lib/supabase';

const STORAGE_KEY = 'declaw_last_tag';

function App() {
  const [player, setPlayer] = useState<PlayerData | null>(null);
  const [battles, setBattles] = useState<Battle[]>([]);
  const [loading, setLoading] = useState(false);
  const [battlesLoading, setBattlesLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [currentTag, setCurrentTag] = useState('');
  const [activeTab, setActiveTab] = useState('stats');

  const [syncing, setSyncing] = useState(false);
  const [upgradeMessage, setUpgradeMessage] = useState<string | null>(null);

  const { user, loading: authLoading } = useAuth();

  /** True after a successful search completed while `user` was still null (Supabase session not restored yet). cr-b7r */
  const missedCloudBackfillRef = useRef(false);

  const savedTag = typeof window !== 'undefined' ? (localStorage.getItem(STORAGE_KEY) ?? '') : '';

  // Auto-save player snapshot to Supabase when player data is loaded
  const persistPlayerSnapshot = useCallback(async (playerData: PlayerData, tag: string) => {
    try {
      await savePlayerSnapshot(tag, {
        trophies: playerData.trophies,
        best_trophies: playerData.bestTrophies,
        wins: playerData.wins,
        losses: playerData.losses,
        battle_count: playerData.battleCount,
        three_crown_wins: playerData.threeCrownWins,
        challenge_max_wins: playerData.challengeMaxWins,
        war_day_wins: playerData.warDayWins,
        donations: playerData.donations,
        arena_name: playerData.arena?.name ?? '',
      });
    } catch (e) {
      console.error('Failed to save player snapshot:', e);
    }
  }, []);

  // Auto-save battles to Supabase. Uses the shared resolvePlayerSide
  // helper so 2v2 / friendly / bot battles (where the queried player
  // can land in battle.opponent[]) persist with the correct
  // result/crowns/trophy_change from the player's POV — see cr-4tk.
  const persistBattles = useCallback(async (tag: string, battleData: Battle[]) => {
    try {
      const records = battleData.flatMap((b) => {
        const sides = resolvePlayerSide(b, tag);
        if (!sides) return [];
        const { player, opponent } = sides;
        return [
          {
            battle_time: b.battleTime,
            battle_type: b.type,
            game_mode: b.gameMode?.name ?? '',
            result: battleResult(sides),
            crowns_earned: player.crowns,
            crowns_lost: opponent.crowns,
            trophy_change: player.trophyChange ?? 0,
            opponent_name: opponent.name,
            deck: player.cards as unknown[],
            opponent_deck: opponent.cards as unknown[],
          },
        ];
      });
      await saveBattles(tag, records);
    } catch (e) {
      console.error('Failed to save battles:', e);
    }
  }, []);

  const handleSyncPlayer = useCallback(async () => {
    if (!currentTag || syncing) return;
    setSyncing(true);
    try {
      await syncPlayer(currentTag);
    } catch {
      // Sync failure is non-blocking
    } finally {
      setSyncing(false);
    }
  }, [currentTag, syncing]);

  const handleSearch = useCallback(
    async (tag: string) => {
      setLoading(true);
      setError(null);
      setPlayer(null);
      setBattles([]);
      setActiveTab('stats');

      const normalizedTag = tag.trim().toUpperCase();
      setCurrentTag(normalizedTag);

      try {
        localStorage.setItem(STORAGE_KEY, normalizedTag);
      } catch {
        // localStorage might be unavailable
      }

      try {
        const playerData = await fetchPlayer(normalizedTag);
        setPlayer(playerData);
        setLoading(false);

        let didCloudPersist = false;

        // Fetch battles in background
        let battleData: Battle[] = [];
        setBattlesLoading(true);
        try {
          battleData = await fetchBattleLog(normalizedTag);
          setBattles(battleData);
        } catch {
          // Battles failing shouldn't block the UI
        } finally {
          setBattlesLoading(false);
        }

        // Auto-save to Supabase when the React `user` was already available
        if (user) {
          didCloudPersist = true;
          addTrackedPlayer(normalizedTag, playerData.name).catch((e) =>
            console.error('Failed to save tracked player:', e),
          );
          persistPlayerSnapshot(playerData, normalizedTag);
          if (battleData.length > 0) {
            persistBattles(normalizedTag, battleData);
          }
        }

        // `user` from the hook can be stale inside this async closure if the
        // Supabase session finishes restoring while we awaited the API.
        const {
          data: { user: liveUser },
        } = await supabase.auth.getUser();
        if (liveUser && !didCloudPersist) {
          didCloudPersist = true;
          addTrackedPlayer(normalizedTag, playerData.name).catch((e) =>
            console.error('Failed to save tracked player:', e),
          );
          persistPlayerSnapshot(playerData, normalizedTag);
          if (battleData.length > 0) {
            persistBattles(normalizedTag, battleData);
          }
        }

        // If still no session after a live read, defer until useAuth hydrates. cr-b7r
        missedCloudBackfillRef.current = !liveUser && !didCloudPersist;
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to load player');
        setLoading(false);
      }
    },
    [user, persistPlayerSnapshot, persistBattles],
  );

  // Check for upgrade success on mount
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get('upgraded') === 'true') {
      setUpgradeMessage('Welcome to Pro! Your subscription is now active.');
      // Clean up URL
      const url = new URL(window.location.href);
      url.searchParams.delete('upgraded');
      window.history.replaceState({}, '', url.pathname + url.search);
      // Auto-dismiss after 5 seconds
      const timer = setTimeout(() => setUpgradeMessage(null), 5000);
      return () => clearTimeout(timer);
    }
  }, []);

  // Auto-load last searched tag on mount
  useEffect(() => {
    if (savedTag) {
      handleSearch(savedTag);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Restored local tag + auto-search can finish before Supabase restores
  // the session, so handleSearch saw user===null and skipped cloud writes.
  // When auth finishes hydrating, replay persistence once. cr-b7r
  useEffect(() => {
    if (authLoading || !user || !player || !currentTag) return;
    if (!missedCloudBackfillRef.current) return;
    missedCloudBackfillRef.current = false;
    const tag = currentTag;
    addTrackedPlayer(tag, player.name).catch((e) =>
      console.error('Failed to save tracked player:', e),
    );
    persistPlayerSnapshot(player, tag);
    if (battles.length > 0) {
      persistBattles(tag, battles);
    }
  }, [authLoading, user, player, currentTag, battles, persistPlayerSnapshot, persistBattles]);

  return (
    <div className="min-h-dvh bg-background">
      {/* Header */}
      <header className="sticky top-0 z-50 bg-background/80 backdrop-blur-xl border-b border-border/50">
        <div className="max-w-lg mx-auto px-4 py-4">
          <div className="flex items-center justify-between mb-4">
            <div className="flex items-center gap-2">
              <Crown className="h-6 w-6 text-primary" />
              <h1 className="text-xl font-bold gold-text">Declaw</h1>
            </div>
            <div className="flex items-center gap-2">
              {player && (
                <button
                  onClick={handleSyncPlayer}
                  disabled={syncing}
                  className="p-1.5 rounded-lg hover:bg-secondary/50 transition-colors disabled:opacity-50"
                  title="Sync latest battles"
                >
                  <RefreshCw
                    className={`h-4 w-4 text-muted-foreground ${syncing ? 'animate-spin' : ''}`}
                  />
                </button>
              )}
              <AuthButton />
            </div>
          </div>
          <SearchBar onSearch={handleSearch} isLoading={loading} initialTag={savedTag} />
        </div>
      </header>

      {/* Main content */}
      <main className="max-w-lg mx-auto px-4 py-4 pb-8">
        {/* Upgrade success message */}
        {upgradeMessage && (
          <div className="mb-4 rounded-xl bg-green-500/10 border border-green-500/30 p-4 text-center">
            <p className="text-green-400 font-medium text-sm">{upgradeMessage}</p>
          </div>
        )}

        {/* Upgrade CTA when player is loaded */}
        {player && !loading && (
          <div className="mb-4">
            <UpgradeButton />
          </div>
        )}

        {/* Tracked Players (only when logged in) */}
        {!player && !loading && !error && (
          <div className="mb-4">
            <TrackedPlayers onSelectPlayer={handleSearch} />
          </div>
        )}

        {/* Error state */}
        {error && (
          <div className="rounded-xl bg-destructive/10 border border-destructive/30 p-4 text-center">
            <p className="text-destructive font-medium text-sm">{error}</p>
            <p className="text-destructive/70 text-xs mt-1">Check the tag and try again</p>
          </div>
        )}

        {/* Loading state */}
        {loading && (
          <div className="space-y-4">
            <PlayerHeaderSkeleton />
            <StatsPanelSkeleton />
          </div>
        )}

        {/* Player data */}
        {player && !loading && (
          <div className="space-y-4">
            <PlayerHeader player={player} />

            <Tabs value={activeTab} onValueChange={setActiveTab} className="w-full">
              <TabsList className="w-full grid grid-cols-4 bg-secondary/50 border border-border/50 h-12">
                <TabsTrigger
                  value="stats"
                  className="data-[state=active]:bg-primary data-[state=active]:text-primary-foreground text-sm font-medium gap-1.5 h-10"
                >
                  <BarChart3 className="h-4 w-4" />
                  Stats
                </TabsTrigger>
                <TabsTrigger
                  value="battles"
                  className="data-[state=active]:bg-primary data-[state=active]:text-primary-foreground text-sm font-medium gap-1.5 h-10"
                >
                  <Swords className="h-4 w-4" />
                  Battles
                </TabsTrigger>
                <TabsTrigger
                  value="analysis"
                  className="data-[state=active]:bg-primary data-[state=active]:text-primary-foreground text-sm font-medium gap-1.5 h-10"
                >
                  <Brain className="h-4 w-4" />
                  Analysis
                </TabsTrigger>
                <TabsTrigger
                  value="coach"
                  className="data-[state=active]:bg-primary data-[state=active]:text-primary-foreground text-sm font-medium gap-1.5 h-10"
                >
                  <Crown className="h-4 w-4" />
                  Coach
                </TabsTrigger>
              </TabsList>

              <TabsContent value="stats" className="mt-4">
                <StatsPanel player={player} />
              </TabsContent>

              <TabsContent value="battles" className="mt-4">
                {battlesLoading ? (
                  <BattleLogSkeleton />
                ) : (
                  <BattleLog battles={battles} playerTag={currentTag} />
                )}
              </TabsContent>

              <TabsContent value="analysis" className="mt-4">
                <AnalysisPanel player={player} battles={battles} />
                <AnalysisHistory playerTag={currentTag} />
              </TabsContent>

              <TabsContent value="coach" className="mt-4 space-y-4">
                <WeeklyPlanPanel playerTag={currentTag} />
                <CoachChat playerTag={currentTag} />
              </TabsContent>
            </Tabs>
          </div>
        )}

        {/* Empty state */}
        {!player && !loading && !error && (
          <div className="text-center py-20">
            <Crown className="h-16 w-16 text-primary/30 mx-auto mb-4" />
            <h2 className="text-lg font-semibold text-foreground/70 mb-2">Search for a Player</h2>
            <p className="text-sm text-muted-foreground max-w-xs mx-auto">
              Enter a Clash Royale player tag above to view detailed stats, battle history, and
              AI-powered analysis.
            </p>
          </div>
        )}
      </main>
    </div>
  );
}

export default App;
