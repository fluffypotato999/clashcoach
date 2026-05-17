const isLocalDev =
  typeof window !== 'undefined' &&
  (window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1');

const rawApiBase = import.meta.env.VITE_API_BASE_URL?.trim();
const API_BASE =
  rawApiBase && rawApiBase.length > 0
    ? rawApiBase
    : isLocalDev
      ? 'http://localhost:8001/api'
      : 'https://api.declaw.fi/api';

const rawAiWorker = import.meta.env.VITE_AI_WORKER_URL?.trim();
const AI_WORKER_URL =
  rawAiWorker && rawAiWorker.length > 0
    ? rawAiWorker
    : isLocalDev
      ? 'http://localhost:8001/api/analyze' // Fallback to backend in local dev
      : 'https://declaw-ai.siddharth-denduluri.workers.dev';

export interface PlayerData {
  name: string;
  tag: string;
  expLevel: number;
  trophies: number;
  bestTrophies: number;
  wins: number;
  losses: number;
  battleCount: number;
  threeCrownWins: number;
  challengeCardsWon: number;
  challengeMaxWins: number;
  tournamentCardsWon: number;
  tournamentBattleCount: number;
  role?: string;
  donations: number;
  donationsReceived: number;
  totalDonations: number;
  warDayWins: number;
  clanWarTrophies: number;
  clan?: { tag: string; name: string; badgeId: number };
  arena?: { id: number; name: string };
  currentDeck: Card[];
  cards: Card[];
  currentFavouriteCard?: Card;
  starPoints: number;
  expPoints: number;
}

export interface Card {
  name: string;
  id: number;
  level: number;
  maxLevel: number;
  count: number;
  iconUrls: { medium: string; evolutionMedium?: string };
  elixirCost?: number;
  rarity?: string;
}

export interface Battle {
  type: string;
  battleTime: string;
  isLadderTournament: boolean;
  arena: { id: number; name: string };
  gameMode: { id: number; name: string } | null;
  deckSelection: string;
  team: BattleParticipant[];
  opponent: BattleParticipant[];
}

export interface BattleParticipant {
  tag: string;
  name: string;
  startingTrophies: number;
  trophyChange?: number;
  crowns: number;
  kingTowerHitPoints: number;
  princessTowersHitPoints: number[];
  cards: Card[];
}

export interface ChestInfo {
  items: { index: number; name: string }[];
}

export interface AIResponse {
  success: boolean;
  result: { response: string };
}

function normalizeTag(tag: string): string {
  tag = tag.trim().toUpperCase();
  if (!tag.startsWith('#')) tag = '#' + tag;
  return tag;
}

function encodeTag(tag: string): string {
  return encodeURIComponent(normalizeTag(tag));
}

export async function fetchPlayer(tag: string): Promise<PlayerData> {
  const res = await fetch(`${API_BASE}/player/${encodeTag(tag)}`);
  if (!res.ok) throw new Error(`Player not found (${res.status})`);
  return res.json();
}

export async function fetchBattleLog(tag: string): Promise<Battle[]> {
  const res = await fetch(`${API_BASE}/player/${encodeTag(tag)}/battles`);
  if (!res.ok) throw new Error(`Failed to fetch battles (${res.status})`);
  return res.json();
}

export async function fetchChests(tag: string): Promise<ChestInfo> {
  const res = await fetch(`${API_BASE}/player/${encodeTag(tag)}/chests`);
  if (!res.ok) throw new Error(`Failed to fetch chests (${res.status})`);
  return res.json();
}

export async function fetchDeepAnalysis(tag: string): Promise<{ analysis: string }> {
  const res = await fetch(`${API_BASE}/analyze/${encodeTag(tag)}`);
  if (!res.ok) throw new Error(`Analysis failed (${res.status})`);
  return res.json();
}

export async function fetchExperimentalDeepAnalysis(
  playerData: Record<string, unknown>,
  battles: Record<string, unknown>[],
): Promise<AIResponse> {
  const prompt = `Provide a detailed strategic coaching analysis for this Clash Royale player.
Include: performance assessment, deck analysis, matchup insights, tilt assessment, and one priority action item.
Be specific with card names and trophy ranges.`;

  const res = await fetch(AI_WORKER_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      prompt,
      playerData: { ...playerData, recent_battles: battles.slice(0, 10) },
      type: 'battle_summary',
    }),
  });
  if (!res.ok) throw new Error(`Experimental analysis failed (${res.status})`);
  return res.json();
}

export async function fetchQuickAnalysis(
  prompt: string,
  playerData: Record<string, unknown>,
  type: 'quick_stats' | 'deck_tips' | 'battle_summary',
): Promise<AIResponse> {
  const res = await fetch(AI_WORKER_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ prompt, playerData, type }),
  });
  if (!res.ok) throw new Error(`AI analysis failed (${res.status})`);
  return res.json();
}

// --- POC Feature Types ---

export interface DeckStat {
  deck_hash: string;
  cards: string[];
  games: number;
  wins: number;
  win_rate: number;
  confidence: string;
}

export interface MatchupStat {
  archetype: string;
  games: number;
  wins: number;
  win_rate: number;
  confidence: string;
  trend: string;
}

export interface PlayerState {
  player_tag: string;
  trophies: number;
  total_battles: number;
  battles_analyzed: number;
  win_rate_last_10: number | null;
  win_rate_last_20: number | null;
  win_rate_last_50: number | null;
  win_rate_overall: number;
  trend_direction: 'improving' | 'plateau' | 'declining';
  trend_strength: number;
  trend_confidence: string;
  trophy_delta_7d: number;
  best_deck: DeckStat | null;
  worst_deck: DeckStat | null;
  deck_stability_score: number;
  unique_decks_last_20: number;
  worst_matchups: MatchupStat[];
  best_matchups: MatchupStat[];
  tilt_win_rate: number | null;
  baseline_win_rate: number;
  tilt_impact: number | null;
  tilt_confidence: string;
  best_time_slot: string | null;
  worst_time_slot: string | null;
  time_slot_data: Record<string, { games: number; win_rate: number; confidence: string }>;
  win_rate_variance: number;
  result_volatility: string;
}

export interface WeeklyPlan {
  coaching_summary: string;
  performance_verdict: string;
  confidence: string;
  top_priority: {
    title: string;
    description: string;
    evidence: string;
    expected_impact: string;
  };
  weekly_goals: { goal: string; metric: string; how: string }[];
  drills: { name: string; description: string; sessions_per_day: number }[];
  deck_recommendation: {
    verdict: string;
    reasoning: string;
    suggested_swap: string | null;
  };
  matchup_alerts: { archetype: string; win_rate: number; tip: string }[];
  tilt_note: string | null;
  confidence_builders: string[];
}

export interface CoachingReport {
  matchup_summary: string;
  player_mistakes: string;
  player_corrections: string;
  opponent_mistakes: string;
  how_to_capitalize: string;
  key_tip: string;
  performance_score: number;
  elixir_efficiency_rating: string;
}

export interface MatchupPreview {
  player_win_pct: number;
  win_reasoning: string;
  matchup_label: string;
  single_elixir: string;
  double_elixir: string;
  triple_elixir: string;
}

// --- POC Feature API Functions ---

export async function syncPlayer(tag: string): Promise<{ battles_added: number; player: unknown }> {
  const res = await fetch(`${API_BASE}/player/${encodeTag(tag)}/sync`, { method: 'POST' });
  if (!res.ok) throw new Error(`Sync failed (${res.status})`);
  return res.json();
}

export async function fetchPlayerAnalytics(tag: string): Promise<{ player_state: PlayerState }> {
  const res = await fetch(`${API_BASE}/analyze/${encodeTag(tag)}`);
  if (!res.ok) throw new Error(`Analytics failed (${res.status})`);
  return res.json();
}

export async function fetchWeeklyPlan(
  tag: string,
  forceRegenerate = false,
): Promise<{ plan: WeeklyPlan; from_cache: boolean }> {
  const url = `${API_BASE}/coach/weekly-plan/${encodeTag(tag)}${forceRegenerate ? '?force_regenerate=true' : ''}`;
  const res = await fetch(url, { method: 'POST' });
  if (!res.ok) throw new Error(`Weekly plan failed (${res.status})`);
  return res.json();
}

const COACH_QUESTION_TIMEOUT_MS = 5 * 60 * 1000; // 5 minutes

export async function askCoachQuestion(tag: string, question: string): Promise<{ answer: string }> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), COACH_QUESTION_TIMEOUT_MS);
  try {
    const res = await fetch(
      `${API_BASE}/coach/question/${encodeTag(tag)}?question=${encodeURIComponent(question)}`,
      { method: 'POST', signal: controller.signal },
    );
    if (!res.ok) throw new Error(`Coach question failed (${res.status})`);
    return res.json();
  } finally {
    clearTimeout(timer);
  }
}

// --- Custom model (OpenAI-compatible) API ---

/** System prompt sent to the user-configured model for coaching analysis. */
const CUSTOM_MODEL_SYSTEM_PROMPT =
  'You are ClashCoach AI, an elite Clash Royale coach. ' +
  'Analyze the provided player data and recent battles. ' +
  'Give a concise coaching report covering: win-rate trend, ' +
  'deck strengths and weaknesses, matchup problems, tilt risk, ' +
  'and one clear priority action item. Be specific with card names.';

/**
 * Runs a coaching analysis using the user-configured OpenAI-compatible
 * endpoint. The API call is made directly from the browser — the key
 * never touches the ClashCoach backend.
 *
 * @param config - User-supplied endpoint, API key, and model name.
 * @param playerData - Raw player profile object.
 * @param battles - Recent battle objects (up to 20 used).
 * @returns The model's coaching response text.
 * @throws Error with a descriptive message on non-2xx status.
 */
export async function fetchCustomModelAnalysis(
  config: { baseUrl: string; apiKey: string; model: string },
  playerData: Record<string, unknown>,
  battles: Record<string, unknown>[],
): Promise<string> {
  const userPrompt =
    `Analyze this Clash Royale player and provide a coaching report.\n\n` +
    `PLAYER DATA:\n${JSON.stringify(playerData, null, 2)}\n\n` +
    `RECENT BATTLES (last ${Math.min(battles.length, 20)}):\n` +
    `${JSON.stringify(battles.slice(0, 20), null, 2)}`;

  const url = `${config.baseUrl.replace(/\/$/, '')}/chat/completions`;
  const res = await fetch(url, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${config.apiKey}`,
    },
    body: JSON.stringify({
      model: config.model,
      messages: [
        { role: 'system', content: CUSTOM_MODEL_SYSTEM_PROMPT },
        { role: 'user', content: userPrompt },
      ],
      max_tokens: 1200,
      temperature: 0.7,
    }),
  });

  if (!res.ok) {
    const body = await res.text().catch(() => '');
    throw new Error(`Model API error ${res.status}${body ? `: ${body}` : ''}`);
  }

  const data = (await res.json()) as {
    choices?: { message?: { content?: string } }[];
  };
  return data.choices?.[0]?.message?.content ?? 'No response from model.';
}

// Payment API functions
export async function createCheckout(
  userEmail: string,
  userId: string,
): Promise<{ checkout_url: string }> {
  const res = await fetch(`${API_BASE}/payments/checkout`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ user_email: userEmail, user_id: userId }),
  });
  if (!res.ok) throw new Error(`Checkout failed (${res.status})`);
  return res.json();
}

export async function getSubscriptionStatus(userId: string): Promise<{
  user_id: string;
  tier: 'free' | 'pro';
  limits: { quick_analysis: number; deep_analysis: number };
}> {
  const res = await fetch(`${API_BASE}/payments/subscription/${userId}`);
  if (!res.ok) throw new Error(`Subscription check failed (${res.status})`);
  return res.json();
}
