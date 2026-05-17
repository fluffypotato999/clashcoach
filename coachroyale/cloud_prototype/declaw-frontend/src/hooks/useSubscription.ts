import { useState, useEffect, useCallback, useRef } from 'react';
import { useAuth } from '@/hooks/useAuth';
import { getSubscriptionStatus, createCheckout } from '@/lib/api';

interface BackendResult {
  tier: 'free' | 'pro';
  limits: { quick_analysis: number; deep_analysis: number };
  fetched: true;
}

const FREE_LIMITS = { quick_analysis: 5, deep_analysis: 1 };
const PRO_LIMITS = { quick_analysis: 999, deep_analysis: 999 };

export function useSubscription() {
  const { user, profile } = useAuth();
  const [backendResult, setBackendResult] = useState<BackendResult | null>(null);
  const fetchedForRef = useRef<string | null>(null);

  useEffect(() => {
    if (!user) {
      fetchedForRef.current = null;
      return;
    }

    if (profile?.subscription_tier === 'pro') return;
    if (fetchedForRef.current === user.id) return;
    fetchedForRef.current = user.id;

    let cancelled = false;

    getSubscriptionStatus(user.id)
      .then((data) => {
        if (!cancelled) {
          setBackendResult({ tier: data.tier, limits: data.limits, fetched: true });
        }
      })
      .catch(() => {
        if (!cancelled) {
          setBackendResult({ tier: 'free', limits: FREE_LIMITS, fetched: true });
        }
      });

    return () => {
      cancelled = true;
    };
  }, [user, profile]);

  // Derive all state synchronously from props + backend result
  let tier: 'free' | 'pro' = 'free';
  let limits = FREE_LIMITS;
  let loading = false;

  if (!user) {
    tier = 'free';
    limits = FREE_LIMITS;
  } else if (profile?.subscription_tier === 'pro') {
    tier = 'pro';
    limits = PRO_LIMITS;
  } else if (backendResult) {
    tier = backendResult.tier;
    limits = backendResult.limits;
  } else {
    // Backend hasn't responded yet
    loading = true;
  }

  const isPro = tier === 'pro';

  const upgrade = useCallback(async () => {
    if (!user?.email || !user?.id) return;
    try {
      const { checkout_url } = await createCheckout(user.email, user.id);
      window.location.href = checkout_url;
    } catch (e) {
      console.error('Failed to create checkout:', e);
    }
  }, [user]);

  return { tier, isPro, loading, limits, upgrade };
}
