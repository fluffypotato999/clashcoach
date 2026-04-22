import { supabase } from './supabase';

// Types matching our schema
export interface Profile {
  id: string;
  username: string | null;
  display_name: string | null;
  avatar_url: string | null;
  primary_player_tag: string | null;
  subscription_tier: 'free' | 'pro';
  subscription_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface TrackedPlayer {
  id: string;
  user_id: string;
  player_tag: string;
  player_name: string | null;
  is_primary: boolean;
  nickname: string | null;
  added_at: string;
  last_synced_at: string | null;
}

export interface PlayerSnapshot {
  id: string;
  player_tag: string;
  snapshot_date: string;
  trophies: number;
  best_trophies: number;
  wins: number;
  losses: number;
  battle_count: number;
  three_crown_wins: number;
  challenge_max_wins: number;
  war_day_wins: number;
  donations: number;
  arena_name: string;
}

export interface BattleRecord {
  id: string;
  player_tag: string;
  battle_time: string;
  battle_type: string;
  game_mode: string;
  result: 'victory' | 'defeat' | 'draw';
  crowns_earned: number;
  crowns_lost: number;
  trophy_change: number;
  opponent_name: string;
  deck: unknown[];
  opponent_deck: unknown[];
}

export interface FavoriteDeck {
  id: string;
  name: string | null;
  cards: unknown[];
  avg_elixir_cost: number;
  source: 'manual' | 'battle' | 'pro_copy';
  notes: string | null;
  created_at: string;
}

export interface DeckStat {
  id: string;
  player_tag: string;
  deck_hash: string;
  cards: unknown[];
  game_mode: string;
  wins: number;
  losses: number;
  draws: number;
  total_crowns: number;
  total_trophy_change: number;
  last_used_at: string;
}

export interface AnalysisRecord {
  id: string;
  player_tag: string;
  analysis_type: string;
  prompt: string | null;
  result: string;
  model: string | null;
  created_at: string;
}

// Profile functions
export async function getProfile() {
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (!user) return null;
  const { data } = await supabase.from('profiles').select('*').eq('id', user.id).single();
  return data as Profile | null;
}

export async function updateProfile(updates: Partial<Profile>) {
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (!user) throw new Error('Not authenticated');
  const { data, error } = await supabase
    .from('profiles')
    .update(updates)
    .eq('id', user.id)
    .select()
    .single();
  if (error) throw error;
  return data as Profile;
}

// Tracked Players
export async function getTrackedPlayers() {
  const { data, error } = await supabase
    .from('tracked_players')
    .select('*')
    .order('added_at', { ascending: false });
  if (error) throw error;
  return data as TrackedPlayer[];
}

export async function addTrackedPlayer(playerTag: string, playerName: string, isPrimary = false) {
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (!user) throw new Error('Not authenticated');
  const { data, error } = await supabase
    .from('tracked_players')
    .upsert(
      {
        user_id: user.id,
        player_tag: playerTag,
        player_name: playerName,
        is_primary: isPrimary,
        last_synced_at: new Date().toISOString(),
      },
      { onConflict: 'user_id,player_tag' },
    )
    .select()
    .single();
  if (error) throw error;
  return data as TrackedPlayer;
}

export async function removeTrackedPlayer(id: string) {
  const { error } = await supabase.from('tracked_players').delete().eq('id', id);
  if (error) throw error;
}

// Player Snapshots
export async function savePlayerSnapshot(
  playerTag: string,
  stats: Omit<PlayerSnapshot, 'id' | 'player_tag' | 'snapshot_date'>,
) {
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (!user) throw new Error('Not authenticated');
  const { data, error } = await supabase
    .from('player_snapshots')
    .upsert(
      {
        user_id: user.id,
        player_tag: playerTag,
        snapshot_date: new Date().toISOString().split('T')[0],
        ...stats,
      },
      { onConflict: 'user_id,player_tag,snapshot_date' },
    )
    .select()
    .single();
  if (error) throw error;
  return data;
}

export async function getPlayerSnapshots(playerTag: string, days = 30) {
  const since = new Date();
  since.setDate(since.getDate() - days);
  const { data, error } = await supabase
    .from('player_snapshots')
    .select('*')
    .eq('player_tag', playerTag)
    .gte('snapshot_date', since.toISOString().split('T')[0])
    .order('snapshot_date', { ascending: true });
  if (error) throw error;
  return data as PlayerSnapshot[];
}

// Battles
export async function saveBattles(
  playerTag: string,
  battles: Omit<BattleRecord, 'id' | 'player_tag'>[],
) {
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (!user) throw new Error('Not authenticated');
  const records = battles.map((b) => ({ ...b, user_id: user.id, player_tag: playerTag }));
  const { error } = await supabase
    .from('battles')
    .upsert(records, { onConflict: 'user_id,player_tag,battle_time' });
  if (error) throw error;
}

export async function getBattleHistory(playerTag: string, limit = 100) {
  const { data, error } = await supabase
    .from('battles')
    .select('*')
    .eq('player_tag', playerTag)
    .order('battle_time', { ascending: false })
    .limit(limit);
  if (error) throw error;
  return data as BattleRecord[];
}

// Favorite Decks
export async function getFavoriteDecks() {
  const { data, error } = await supabase
    .from('favorite_decks')
    .select('*')
    .order('created_at', { ascending: false });
  if (error) throw error;
  return data as FavoriteDeck[];
}

export async function saveFavoriteDeck(deck: {
  name?: string;
  cards: unknown[];
  avg_elixir_cost: number;
  source?: string;
  notes?: string;
}) {
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (!user) throw new Error('Not authenticated');
  const { data, error } = await supabase
    .from('favorite_decks')
    .insert({ ...deck, user_id: user.id })
    .select()
    .single();
  if (error) throw error;
  return data as FavoriteDeck;
}

export async function removeFavoriteDeck(id: string) {
  const { error } = await supabase.from('favorite_decks').delete().eq('id', id);
  if (error) throw error;
}

// Deck Stats
export async function getDeckStats(playerTag: string) {
  const { data, error } = await supabase
    .from('deck_stats')
    .select('*')
    .eq('player_tag', playerTag)
    .order('last_used_at', { ascending: false });
  if (error) throw error;
  return data as DeckStat[];
}

// Analysis History
export async function saveAnalysis(record: {
  player_tag: string;
  analysis_type: string;
  prompt?: string;
  result: string;
  model?: string;
}) {
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (!user) throw new Error('Not authenticated');
  const { data, error } = await supabase
    .from('analysis_history')
    .insert({ ...record, user_id: user.id })
    .select()
    .single();
  if (error) throw error;
  return data as AnalysisRecord;
}

export async function getAnalysisHistory(playerTag?: string, limit = 20) {
  let query = supabase
    .from('analysis_history')
    .select('*')
    .order('created_at', { ascending: false })
    .limit(limit);
  if (playerTag) query = query.eq('player_tag', playerTag);
  const { data, error } = await query;
  if (error) throw error;
  return data as AnalysisRecord[];
}
