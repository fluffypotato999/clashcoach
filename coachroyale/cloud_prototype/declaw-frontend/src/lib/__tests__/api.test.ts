import { describe, it, expect, beforeEach, vi } from 'vitest';
import { fetchPlayer, fetchBattleLog, createCheckout, getSubscriptionStatus } from '../api';

// We need to access normalizeTag and encodeTag which are not exported.
// We test them indirectly through the fetch-based functions, but we can
// also import the module and test the URL construction.

// In jsdom (vitest), window.location.hostname is 'localhost',
// so api.ts resolves to the local dev URL.
const API_BASE = 'http://localhost:8001/api';

// Mock global fetch
const mockFetch = vi.fn();
globalThis.fetch = mockFetch;

function mockOkResponse(data: unknown): Response {
  return {
    ok: true,
    status: 200,
    json: () => Promise.resolve(data),
  } as Response;
}

function mockErrorResponse(status: number): Response {
  return {
    ok: false,
    status,
    json: () => Promise.resolve({}),
  } as Response;
}

describe('api', () => {
  beforeEach(() => {
    mockFetch.mockReset();
  });

  describe('normalizeTag (tested via fetch URL)', () => {
    it('adds # prefix and uppercases via fetchPlayer URL', async () => {
      mockFetch.mockResolvedValueOnce(mockOkResponse({ name: 'Test' }));
      await fetchPlayer('abc');
      const calledUrl = mockFetch.mock.calls[0][0] as string;
      // normalizeTag('abc') => '#ABC', encodeURIComponent('#ABC') => '%23ABC'
      expect(calledUrl).toBe(`${API_BASE}/player/%23ABC`);
    });

    it('handles already-prefixed tags', async () => {
      mockFetch.mockResolvedValueOnce(mockOkResponse({ name: 'Test' }));
      await fetchPlayer('#2PP');
      const calledUrl = mockFetch.mock.calls[0][0] as string;
      expect(calledUrl).toBe(`${API_BASE}/player/%232PP`);
    });

    it('uppercases tags', async () => {
      mockFetch.mockResolvedValueOnce(mockOkResponse({ name: 'Test' }));
      await fetchPlayer('2pp');
      const calledUrl = mockFetch.mock.calls[0][0] as string;
      expect(calledUrl).toBe(`${API_BASE}/player/%232PP`);
    });

    it('URL-encodes the # in the tag', async () => {
      mockFetch.mockResolvedValueOnce(mockOkResponse({ name: 'Test' }));
      await fetchPlayer('GRJCUV');
      const calledUrl = mockFetch.mock.calls[0][0] as string;
      expect(calledUrl).toContain('%23');
      expect(calledUrl).toBe(`${API_BASE}/player/%23GRJCUV`);
    });
  });

  describe('fetchPlayer', () => {
    it('builds correct URL', async () => {
      mockFetch.mockResolvedValueOnce(mockOkResponse({ name: 'Player1' }));
      await fetchPlayer('2PP');
      expect(mockFetch).toHaveBeenCalledWith(`${API_BASE}/player/%232PP`);
    });

    it('returns player data on success', async () => {
      const playerData = { name: 'Player1', tag: '#2PP', trophies: 5000 };
      mockFetch.mockResolvedValueOnce(mockOkResponse(playerData));
      const result = await fetchPlayer('2PP');
      expect(result).toEqual(playerData);
    });

    it('throws on non-ok response', async () => {
      mockFetch.mockResolvedValueOnce(mockErrorResponse(404));
      await expect(fetchPlayer('INVALID')).rejects.toThrow('Player not found (404)');
    });
  });

  describe('fetchBattleLog', () => {
    it('builds correct URL', async () => {
      mockFetch.mockResolvedValueOnce(mockOkResponse([]));
      await fetchBattleLog('2PP');
      expect(mockFetch).toHaveBeenCalledWith(`${API_BASE}/player/%232PP/battles`);
    });

    it('returns battle array on success', async () => {
      const battles = [{ type: 'ladder', battleTime: '2024-01-01' }];
      mockFetch.mockResolvedValueOnce(mockOkResponse(battles));
      const result = await fetchBattleLog('2PP');
      expect(result).toEqual(battles);
    });

    it('throws on non-ok response', async () => {
      mockFetch.mockResolvedValueOnce(mockErrorResponse(500));
      await expect(fetchBattleLog('2PP')).rejects.toThrow('Failed to fetch battles (500)');
    });
  });

  describe('createCheckout', () => {
    it('sends correct body', async () => {
      mockFetch.mockResolvedValueOnce(mockOkResponse({ checkout_url: 'https://pay.example.com' }));
      await createCheckout('user@example.com', 'user-123');
      expect(mockFetch).toHaveBeenCalledWith(`${API_BASE}/payments/checkout`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user_email: 'user@example.com', user_id: 'user-123' }),
      });
    });

    it('returns checkout URL on success', async () => {
      mockFetch.mockResolvedValueOnce(mockOkResponse({ checkout_url: 'https://pay.example.com' }));
      const result = await createCheckout('user@example.com', 'user-123');
      expect(result.checkout_url).toBe('https://pay.example.com');
    });

    it('throws on non-ok response', async () => {
      mockFetch.mockResolvedValueOnce(mockErrorResponse(402));
      await expect(createCheckout('a@b.com', 'x')).rejects.toThrow('Checkout failed (402)');
    });
  });

  describe('getSubscriptionStatus', () => {
    it('builds correct URL', async () => {
      mockFetch.mockResolvedValueOnce(
        mockOkResponse({
          user_id: 'u1',
          tier: 'free',
          limits: { quick_analysis: 5, deep_analysis: 1 },
        }),
      );
      await getSubscriptionStatus('u1');
      expect(mockFetch).toHaveBeenCalledWith(`${API_BASE}/payments/subscription/u1`);
    });

    it('returns subscription data on success', async () => {
      const subData = {
        user_id: 'u1',
        tier: 'pro' as const,
        limits: { quick_analysis: 999, deep_analysis: 999 },
      };
      mockFetch.mockResolvedValueOnce(mockOkResponse(subData));
      const result = await getSubscriptionStatus('u1');
      expect(result.tier).toBe('pro');
      expect(result.limits.quick_analysis).toBe(999);
    });

    it('throws on non-ok response', async () => {
      mockFetch.mockResolvedValueOnce(mockErrorResponse(500));
      await expect(getSubscriptionStatus('u1')).rejects.toThrow('Subscription check failed (500)');
    });
  });
});
