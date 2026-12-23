import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  clearTokens,
  getAccessToken,
  getRefreshToken,
  refreshSession,
  request,
  resetSessionForTests,
  resolveApiUrl,
} from '../session';

function createMemoryStorage(): Storage {
  const store = new Map<string, string>();
  return {
    get length() {
      return store.size;
    },
    clear: () => store.clear(),
    getItem: (k: string) => (store.has(k) ? store.get(k)! : null),
    key: (i: number) => [...store.keys()][i] ?? null,
    removeItem: (k: string) => {
      store.delete(k);
    },
    setItem: (k: string, v: string) => {
      store.set(k, String(v));
    },
  };
}

describe('persistent session and silent refresh', () => {
  beforeEach(() => {
    vi.stubGlobal('localStorage', createMemoryStorage());
    vi.stubGlobal('sessionStorage', createMemoryStorage());
    clearTokens();
    resetSessionForTests();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('migrates legacy sessionStorage access token into localStorage', () => {
    sessionStorage.setItem('slushay.access', 'legacy-jwt');
    sessionStorage.setItem('slushay.expires', String(Date.now() + 600_000));
    resetSessionForTests();
    expect(getAccessToken()).toBe('legacy-jwt');
    expect(localStorage.getItem('slushay.access')).toBe('legacy-jwt');
    expect(sessionStorage.getItem('slushay.access')).toBeNull();
  });

  it('rotates tokens silently on 401 and retries original request', async () => {
    localStorage.setItem('slushay.access', 'expired-jwt');
    localStorage.setItem('slushay.expires', String(Date.now() + 300_000));
    localStorage.setItem('slushay.refresh', 'rt-initial-token-123456');
    localStorage.setItem('slushay.refresh_expires', String(Date.now() + 86_400_000));
    resetSessionForTests();

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith('/api/auth/refresh')) {
        return new Response(
          JSON.stringify({
            access_token: 'fresh-jwt',
            expires_in: 86400,
            refresh_token: 'rt-rotated-token-654321',
            refresh_expires_in: 2592000,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      const authHeader = new Headers(init?.headers).get('Authorization');
      if (authHeader === 'Bearer expired-jwt') {
        return new Response(JSON.stringify({ detail: 'expired' }), { status: 401 });
      }
      if (authHeader === 'Bearer fresh-jwt') {
        return new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(null, { status: 500 });
    });
    vi.stubGlobal('fetch', fetchMock);

    const res = await request<{ ok: boolean }>('/api/videos');
    expect(res.ok).toBe(true);
    expect(getAccessToken()).toBe('fresh-jwt');
    expect(getRefreshToken()).toBe('rt-rotated-token-654321');
    expect(localStorage.getItem('slushay.refresh')).toBe('rt-rotated-token-654321');
  });

  it('deduplicates concurrent refreshSession calls (single-flight)', async () => {
    localStorage.setItem('slushay.refresh', 'rt-concurrent-123456');
    localStorage.setItem('slushay.refresh_expires', String(Date.now() + 86_400_000));
    resetSessionForTests();

    let calls = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        calls += 1;
        return new Response(
          JSON.stringify({
            access_token: 'jwt-single-flight',
            expires_in: 3600,
            refresh_token: 'rt-single-flight-new',
            refresh_expires_in: 2592000,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }),
    );

    const [a, b] = await Promise.all([refreshSession(), refreshSession()]);
    expect(a).toBe(true);
    expect(b).toBe(true);
    expect(calls).toBe(1);
    expect(getAccessToken()).toBe('jwt-single-flight');
  });

  it('leaves absolute URLs untouched in resolveApiUrl', () => {
    expect(resolveApiUrl('https://r2.example.com/a.mp4?sig=1')).toBe('https://r2.example.com/a.mp4?sig=1');
    expect(resolveApiUrl('blob:http://localhost/123')).toBe('blob:http://localhost/123');
  });
});
