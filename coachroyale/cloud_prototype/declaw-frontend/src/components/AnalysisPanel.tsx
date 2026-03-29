import { useState, useCallback } from 'react';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { Separator } from '@/components/ui/separator';
import { Brain, Zap, Swords, BarChart3, MessageSquare, RefreshCw } from 'lucide-react';
import {
  fetchQuickAnalysis,
  fetchExperimentalDeepAnalysis,
  fetchDeepAnalysis,
  fetchCustomModelAnalysis,
  syncPlayer,
} from '@/lib/api';
import type { PlayerData, Battle } from '@/lib/api';
import { useAuth } from '@/hooks/useAuth';
import { useSubscription } from '@/hooks/useSubscription';
import { saveAnalysis } from '@/lib/database';
import { canUse, incrementUsage, getRemainingUses } from '@/lib/usage';
import { PlayerAnalyticsPanel } from '@/components/PlayerAnalytics';
import { CoachChat } from '@/components/CoachChat';
import { UpgradeCard } from '@/components/UpgradeButton';
import { ModelConfigPanel } from '@/components/ModelConfigPanel';
import { getModelConfig } from '@/lib/modelConfig';

interface AnalysisPanelProps {
  player: PlayerData;
  battles?: Battle[];
}

type QuickType = 'quick_stats' | 'deck_tips' | 'battle_summary';

const quickOptions: { type: QuickType; label: string; icon: typeof Zap; prompt: string }[] = [
  {
    type: 'quick_stats',
    label: 'Quick Stats',
    icon: BarChart3,
    prompt: 'Analyze this player\'s key statistics and highlight notable achievements or areas for improvement.',
  },
  {
    type: 'deck_tips',
    label: 'Deck Tips',
    icon: Swords,
    prompt: 'Analyze the player\'s current deck and suggest improvements or strategies.',
  },
  {
    type: 'battle_summary',
    label: 'Battle Summary',
    icon: MessageSquare,
    prompt: 'Summarize the player\'s recent battle performance and trends.',
  },
];

function renderMarkdown(text: string): string {
  return text
    .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
    .replace(/\*(.*?)\*/g, '<em>$1</em>')
    .replace(/^### (.*$)/gm, '<h3 class="text-base font-bold text-foreground mt-4 mb-1">$1</h3>')
    .replace(/^## (.*$)/gm, '<h2 class="text-lg font-bold text-foreground mt-4 mb-2">$1</h2>')
    .replace(/^- (.*$)/gm, '<li class="ml-4 list-disc text-sm">$1</li>')
    .replace(/\n\n/g, '<br/><br/>')
    .replace(/\n/g, '<br/>');
}

const FREE_QUICK_LIMIT = 5;
const FREE_DEEP_LIMIT = 1;

export function AnalysisPanel({ player, battles = [] }: AnalysisPanelProps) {
  const [result, setResult] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [activeType, setActiveType] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [syncing, setSyncing] = useState(false);
  const [syncResult, setSyncResult] = useState<string | null>(null);
  const [isExperimental, setIsExperimental] = useState(false);
  const [customConfig, setCustomConfig] = useState(() => getModelConfig());
  const { user } = useAuth();
  const { isPro, limits } = useSubscription();

  const refreshCustomConfig = useCallback(() => {
    setCustomConfig(getModelConfig());
  }, []);

  const quickLimit = isPro ? limits.quick_analysis : FREE_QUICK_LIMIT;
  const deepLimit = isPro ? limits.deep_analysis : FREE_DEEP_LIMIT;

  const [quickRemaining, setQuickRemaining] = useState(() => getRemainingUses('quick_analysis', FREE_QUICK_LIMIT));
  const [deepRemaining, setDeepRemaining] = useState(() => getRemainingUses('deep_analysis', FREE_DEEP_LIMIT));

  async function handleSync() {
    setSyncing(true);
    setSyncResult(null);
    try {
      const data = await syncPlayer(player.tag);
      setSyncResult(`Synced! ${data.battles_added} new battles added.`);
    } catch (err) {
      setSyncResult(err instanceof Error ? err.message : 'Sync failed');
    } finally {
      setSyncing(false);
    }
  }

  async function handleQuickAnalysis(option: typeof quickOptions[0]) {
    if (!isPro && !canUse('quick_analysis', quickLimit)) {
      setError('Daily limit reached. Resets at midnight.');
      return;
    }

    setLoading(true);
    setActiveType(option.type);
    setError(null);
    setResult(null);
    setIsExperimental(false);
    try {
      const data = await fetchQuickAnalysis(
        option.prompt,
        player as unknown as Record<string, unknown>,
        option.type
      );
      const response = data.result.response;
      setResult(response);

      // Track usage after successful call (pro users skip tracking)
      if (!isPro) {
        incrementUsage('quick_analysis');
        setQuickRemaining(getRemainingUses('quick_analysis', quickLimit));
      }

      // Auto-save analysis if logged in
      if (user) {
        saveAnalysis({
          player_tag: player.tag,
          analysis_type: option.type,
          prompt: option.prompt,
          result: response,
          model: 'quick',
        }).catch(e => console.error('Failed to save analysis:', e));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Quick analysis failed');
    } finally {
      setLoading(false);
    }
  }

  async function handleDeepAnalysis() {
    if (!isPro && !canUse('deep_analysis', deepLimit)) {
      setError('Daily limit reached for Deep Analysis. Come back tomorrow!');
      return;
    }
    setLoading(true);
    setActiveType('deep');
    setError(null);
    setResult(null);
    setIsExperimental(true);
    try {
      const data = await fetchExperimentalDeepAnalysis(
        player as unknown as Record<string, unknown>,
        battles as unknown as Record<string, unknown>[]
      );
      const analysis = data.result.response;
      setResult(analysis);
      if (!isPro) {
        incrementUsage('deep_analysis');
        setDeepRemaining(getRemainingUses('deep_analysis', deepLimit));
      }

      // Auto-save analysis if logged in
      if (user) {
        saveAnalysis({
          player_tag: player.tag,
          analysis_type: 'deep_analysis',
          result: analysis,
          model: 'qwen-experimental',
        }).catch(e => console.error('Failed to save analysis:', e));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Experimental deep analysis failed');
    } finally {
      setLoading(false);
    }
  }

  async function handleProDeepAnalysis() {
    setLoading(true);
    setActiveType('pro_deep');
    setError(null);
    setResult(null);
    setIsExperimental(false);
    try {
      const data = await fetchDeepAnalysis(player.tag);
      setResult(data.analysis);

      if (user) {
        saveAnalysis({
          player_tag: player.tag,
          analysis_type: 'deep_analysis',
          result: data.analysis,
          model: 'claude-pro',
        }).catch(e => console.error('Failed to save analysis:', e));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Deep analysis failed');
    } finally {
      setLoading(false);
    }
  }

  async function handleCustomModelAnalysis() {
    if (!customConfig) return;
    setLoading(true);
    setActiveType('custom');
    setError(null);
    setResult(null);
    setIsExperimental(true);
    try {
      const text = await fetchCustomModelAnalysis(
        customConfig,
        player as unknown as Record<string, unknown>,
        battles as unknown as Record<string, unknown>[]
      );
      setResult(text);

      if (user) {
        saveAnalysis({
          player_tag: player.tag,
          analysis_type: 'deep_analysis',
          result: text,
          model: customConfig.model,
        }).catch(e => console.error('Failed to save analysis:', e));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Custom model analysis failed');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-4">
      {/* Sync Button */}
      <Card className="glass-card border-border/50">
        <CardContent className="p-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <RefreshCw className={`h-4 w-4 text-primary ${syncing ? 'animate-spin' : ''}`} />
              <div>
                <h3 className="text-sm font-semibold text-foreground">Sync Data</h3>
                <p className="text-[10px] text-muted-foreground">
                  Pull latest battles from Supercell API
                </p>
              </div>
            </div>
            <Button
              variant="secondary"
              size="sm"
              onClick={handleSync}
              disabled={syncing}
              className="h-8"
            >
              <RefreshCw className={`h-3.5 w-3.5 mr-1.5 ${syncing ? 'animate-spin' : ''}`} />
              {syncing ? 'Syncing...' : 'Sync'}
            </Button>
          </div>
          {syncResult && (
            <p className="text-xs text-muted-foreground mt-2">{syncResult}</p>
          )}
        </CardContent>
      </Card>

      {/* Quick analysis buttons */}
      <Card className="glass-card border-border/50">
        <CardContent className="p-4">
          <div className="flex items-center gap-2 mb-3">
            <Zap className="h-4 w-4 text-primary" />
            <h3 className="text-sm font-semibold text-foreground">Quick Analysis</h3>
            <span className="text-xs text-muted-foreground">
              {isPro ? '(unlimited)' : `(${quickRemaining}/${quickLimit} remaining today)`}
            </span>
          </div>
          <div className="grid grid-cols-3 gap-2">
            {quickOptions.map((option) => {
              const Icon = option.icon;
              return (
                <Button
                  key={option.type}
                  variant="secondary"
                  className={`h-auto py-3 px-2 flex flex-col items-center gap-1.5 text-xs ${
                    activeType === option.type && loading
                      ? 'ring-2 ring-primary/50'
                      : ''
                  }`}
                  onClick={() => handleQuickAnalysis(option)}
                  disabled={loading || (!isPro && quickRemaining <= 0)}
                >
                  <Icon className="h-5 w-5" />
                  <span>{option.label}</span>
                </Button>
              );
            })}
          </div>
        </CardContent>
      </Card>

      {/* Pro Deep Analysis (Claude AI) */}
      {isPro ? (
        <Card className="glass-card border-primary/30">
          <CardContent className="p-4">
            <div className="flex items-center gap-2 mb-3">
              <Brain className="h-4 w-4 text-primary" />
              <h3 className="text-sm font-semibold text-foreground">Deep Analysis</h3>
              <span className="inline-flex items-center rounded-md bg-primary/20 px-1.5 py-0.5 text-[10px] font-bold text-primary ring-1 ring-inset ring-primary/30">
                PRO
              </span>
            </div>
            <Button
              className="w-full h-12 border bg-primary/10 hover:bg-primary/20 text-primary border-primary/30"
              onClick={handleProDeepAnalysis}
              disabled={loading}
            >
              <Brain className="h-5 w-5 mr-2" />
              {loading && activeType === 'pro_deep' ? 'Analyzing...' : 'Run Deep Analysis (Claude AI)'}
            </Button>
            <p className="text-xs text-muted-foreground mt-2">
              Powered by Claude AI &mdash; Unlimited with Pro
            </p>
          </CardContent>
        </Card>
      ) : (
        <UpgradeCard feature="Deep Analysis" />
      )}

      {/* Experimental deep analysis (backend AI worker) */}
      <Card className="glass-card border-amber-500/30">
        <CardContent className="p-4">
          <div className="flex items-center gap-2 mb-3">
            <Brain className="h-4 w-4 text-amber-500" />
            <h3 className="text-sm font-semibold text-foreground">Deep Analysis (Experimental)</h3>
            <span className="inline-flex items-center rounded-md bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-bold text-amber-500 ring-1 ring-inset ring-amber-500/30">
              BETA
            </span>
          </div>
          <Button
            className={`w-full h-12 border ${
              isPro || deepRemaining > 0
                ? 'bg-amber-500/10 hover:bg-amber-500/20 text-amber-500 border-amber-500/30'
                : 'bg-secondary text-muted-foreground border-border/50 cursor-not-allowed'
            }`}
            onClick={handleDeepAnalysis}
            disabled={loading || (!isPro && deepRemaining <= 0)}
          >
            <Brain className="h-5 w-5 mr-2" />
            {loading && activeType === 'deep'
              ? 'Analyzing...'
              : !isPro && deepRemaining <= 0
                ? 'Daily limit reached'
                : 'Run Deep Analysis (Beta)'}
          </Button>
          <p className="text-xs text-muted-foreground mt-2">
            Powered by backend AI worker &mdash; {isPro ? 'unlimited' : `${deepRemaining}/${deepLimit} remaining today`}
          </p>
        </CardContent>
      </Card>

      {/* Custom model config + analysis */}
      <ModelConfigPanel onConfigChange={refreshCustomConfig} />

      {customConfig && (
        <Card className="glass-card border-violet-500/30">
          <CardContent className="p-4">
            <div className="flex items-center gap-2 mb-3">
              <Brain className="h-4 w-4 text-violet-400" />
              <h3 className="text-sm font-semibold text-foreground">Custom Model Analysis</h3>
            </div>
            <p className="text-[11px] text-muted-foreground mb-3 truncate">
              {customConfig.model} &middot; {customConfig.baseUrl}
            </p>
            <Button
              className="w-full h-12 border bg-violet-500/10 hover:bg-violet-500/20 text-violet-400 border-violet-500/30"
              onClick={handleCustomModelAnalysis}
              disabled={loading}
            >
              <Brain className="h-5 w-5 mr-2" />
              {loading && activeType === 'custom' ? 'Analyzing...' : `Run with ${customConfig.model}`}
            </Button>
            <p className="text-xs text-muted-foreground mt-2">
              Calls your endpoint directly from the browser.
            </p>
          </CardContent>
        </Card>
      )}

      {/* Loading state */}
      {loading && (
        <Card className="glass-card border-border/50">
          <CardContent className="p-4 space-y-3">
            <Skeleton className="h-4 w-3/4 bg-secondary" />
            <Skeleton className="h-4 w-full bg-secondary" />
            <Skeleton className="h-4 w-5/6 bg-secondary" />
            <Skeleton className="h-4 w-2/3 bg-secondary" />
            <Skeleton className="h-4 w-full bg-secondary" />
            <Skeleton className="h-4 w-4/5 bg-secondary" />
          </CardContent>
        </Card>
      )}

      {/* Error */}
      {error && (
        <Card className="glass-card border-destructive/50">
          <CardContent className="p-4 text-sm text-destructive">
            {error}
          </CardContent>
        </Card>
      )}

      {/* Result */}
      {result && !loading && (
        <Card className={`glass-card ${isExperimental ? 'border-amber-500/20' : 'border-primary/20'}`}>
          <CardContent className="p-4">
            {isExperimental && (
              <div className="flex items-center gap-1.5 mb-3">
                <span className="inline-flex items-center rounded-md bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-bold text-amber-500 ring-1 ring-inset ring-amber-500/30">
                  {activeType === 'custom' ? 'Custom Model' : 'Experimental'}
                </span>
                <span className="text-[10px] text-muted-foreground">
                  {activeType === 'custom' && customConfig
                    ? `Powered by ${customConfig.model}`
                    : 'Powered by backend AI worker'}
                </span>
              </div>
            )}
            <div
              className="text-sm text-foreground/90 leading-relaxed prose-sm"
              dangerouslySetInnerHTML={{ __html: renderMarkdown(result) }}
            />
          </CardContent>
        </Card>
      )}

      <Separator />

      {/* Full Analytics */}
      <PlayerAnalyticsPanel playerTag={player.tag} />

      <Separator />

      {/* Coach Chat */}
      <CoachChat playerTag={player.tag} />
    </div>
  );
}
