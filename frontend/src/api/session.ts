export type Account = { id: number; username: string; role: 'user' | 'admin' };
export type Allowance = { limit: number; used: number; reserved: number; remaining: number };
export type Quota = { date: string; timezone: string; translation: Allowance; asr: Allowance };

export interface AuthTokenResult {
  access_token: string;
  expires_in: number;
  refresh_token?: string;
  refresh_expires_in?: number;
  user?: Account;
}

const ACCESS_KEY = 'slushay.access';
const EXPIRY_KEY = 'slushay.expires';
const REFRESH_KEY = 'slushay.refresh';
const REFRESH_EXPIRY_KEY = 'slushay.refresh_expires';
const ACCOUNT_CACHE_KEY = 'slushay.account';

function safeStorageGet(storage: Storage | undefined, key: string): string | null {
  try {
    return storage?.getItem(key) ?? null;
  } catch {
    return null;
  }
}

function safeStorageSet(storage: Storage | undefined, key: string, value: string): void {
  try {
    storage?.setItem(key, value);
  } catch {
    // ignore quota / private-mode errors
  }
}

function safeStorageRemove(storage: Storage | undefined, key: string): void {
  try {
    storage?.removeItem(key);
  } catch {
    // ignore
  }
}

function readPersisted(key: string): string | null {
  const fromLocal = safeStorageGet(typeof localStorage !== 'undefined' ? localStorage : undefined, key);
  if (fromLocal !== null) return fromLocal;
  const fromSession = safeStorageGet(typeof sessionStorage !== 'undefined' ? sessionStorage : undefined, key);
  if (fromSession !== null) {
    // Seamless one-time migration from legacy sessionStorage
    safeStorageSet(typeof localStorage !== 'undefined' ? localStorage : undefined, key, fromSession);
    safeStorageRemove(typeof sessionStorage !== 'undefined' ? sessionStorage : undefined, key);
  }
  return fromSession;
}

export function getApiBaseUrl(): string {
  const raw = (import.meta.env?.VITE_API_BASE_URL as string | undefined) || '';
  return raw.trim().replace(/\/+$/, '');
}

export function resolveApiUrl(path: string): string {
  if (!path) return path;
  if (/^https?:\/\//i.test(path) || path.startsWith('blob:') || path.startsWith('data:')) {
    return path;
  }
  const base = getApiBaseUrl();
  if (!base) return path;
  return `${base}${path.startsWith('/') ? '' : '/'}${path}`;
}

export let accessToken: string | null = readPersisted(ACCESS_KEY);
export let expiresAt: number = Number(readPersisted(EXPIRY_KEY) || 0);
let refreshToken: string | null = readPersisted(REFRESH_KEY);
let refreshExpiresAt: number = Number(readPersisted(REFRESH_EXPIRY_KEY) || 0);

let leaving = false;
let inflightRefresh: Promise<boolean> | null = null;

export function getAccessToken(): string | null {
  return accessToken;
}

export function getRefreshToken(): string | null {
  return refreshToken;
}

export function hasPersistentSession(): boolean {
  return Boolean(accessToken || refreshToken);
}

export function readCachedAccount(): Account | null {
  const raw = safeStorageGet(typeof localStorage !== 'undefined' ? localStorage : undefined, ACCOUNT_CACHE_KEY);
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Account;
    if (parsed && typeof parsed.id === 'number' && typeof parsed.username === 'string') {
      return parsed;
    }
  } catch {
    // ignore malformed cache
  }
  return null;
}

export function cacheAccount(user: Account): void {
  safeStorageSet(typeof localStorage !== 'undefined' ? localStorage : undefined, ACCOUNT_CACHE_KEY, JSON.stringify(user));
}

function persistTokens(result: AuthTokenResult): void {
  const now = Date.now();
  accessToken = result.access_token;
  expiresAt = now + Math.max(60, Number(result.expires_in || 86400)) * 1000;
  safeStorageSet(typeof localStorage !== 'undefined' ? localStorage : undefined, ACCESS_KEY, accessToken);
  safeStorageSet(typeof localStorage !== 'undefined' ? localStorage : undefined, EXPIRY_KEY, String(expiresAt));
  safeStorageRemove(typeof sessionStorage !== 'undefined' ? sessionStorage : undefined, ACCESS_KEY);
  safeStorageRemove(typeof sessionStorage !== 'undefined' ? sessionStorage : undefined, EXPIRY_KEY);

  if (result.refresh_token) {
    refreshToken = result.refresh_token;
    refreshExpiresAt = now + Math.max(3600, Number(result.refresh_expires_in || 30 * 86400)) * 1000;
    safeStorageSet(typeof localStorage !== 'undefined' ? localStorage : undefined, REFRESH_KEY, refreshToken);
    safeStorageSet(typeof localStorage !== 'undefined' ? localStorage : undefined, REFRESH_EXPIRY_KEY, String(refreshExpiresAt));
  }
  if (result.user) {
    cacheAccount(result.user);
  }
}

export function clearTokens(): void {
  accessToken = null;
  expiresAt = 0;
  refreshToken = null;
  refreshExpiresAt = 0;
  for (const key of [ACCESS_KEY, EXPIRY_KEY, REFRESH_KEY, REFRESH_EXPIRY_KEY, ACCOUNT_CACHE_KEY]) {
    safeStorageRemove(typeof localStorage !== 'undefined' ? localStorage : undefined, key);
    safeStorageRemove(typeof sessionStorage !== 'undefined' ? sessionStorage : undefined, key);
  }
}

export function resetSessionForTests(): void {
  leaving = false;
  inflightRefresh = null;
  accessToken = readPersisted(ACCESS_KEY);
  expiresAt = Number(readPersisted(EXPIRY_KEY) || 0);
  refreshToken = readPersisted(REFRESH_KEY);
  refreshExpiresAt = Number(readPersisted(REFRESH_EXPIRY_KEY) || 0);
}

// Single-flight silent refresh using the 30-day rolling refresh token.
export async function refreshSession(): Promise<boolean> {
  if (!refreshToken) return false;
  if (refreshExpiresAt && Date.now() >= refreshExpiresAt) {
    return false;
  }
  if (inflightRefresh) return inflightRefresh;

  const tokenToSend = refreshToken;
  inflightRefresh = (async () => {
    try {
      const url = resolveApiUrl('/api/auth/refresh');
      const isCrossOrigin = Boolean(getApiBaseUrl());
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: tokenToSend }),
        mode: isCrossOrigin ? 'cors' : 'same-origin',
        cache: 'no-store',
      });
      if (!res.ok) {
        return false;
      }
      const data = (await res.json()) as AuthTokenResult;
      if (!data?.access_token) return false;
      persistTokens(data);
      return true;
    } catch {
      return false;
    } finally {
      inflightRefresh = null;
    }
  })();

  return inflightRefresh;
}

// A page keeps a single identity, including late keepalive writes during navigation.
export function signOut(allDevices = false) {
  if (leaving) return;
  leaving = true;
  const rt = refreshToken;
  const at = accessToken;
  clearTokens();

  if (rt || at) {
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (at) headers.Authorization = 'Bearer ' + at;
    const isCrossOrigin = Boolean(getApiBaseUrl());
    void fetch(resolveApiUrl('/api/auth/logout'), {
      method: 'POST',
      headers,
      body: JSON.stringify({ refresh_token: rt || null, all_devices: allDevices }),
      mode: isCrossOrigin ? 'cors' : 'same-origin',
      keepalive: true,
    }).catch(() => {});
  }

  if (typeof window !== 'undefined' && typeof location !== 'undefined') {
    history.replaceState(null, '', location.pathname);
    location.reload();
  }
}

export function signIn(result: AuthTokenResult) {
  persistTokens(result);
  if (typeof window !== 'undefined' && typeof location !== 'undefined') {
    location.reload();
  }
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const isAuthEndpoint = path.startsWith('/api/auth/');

  // Proactively refresh if access token is within 2 minutes of expiry and we hold a refresh token
  if (!isAuthEndpoint && accessToken && refreshToken && expiresAt && Date.now() >= expiresAt - 120_000) {
    await refreshSession();
  }

  const doFetch = async (): Promise<Response> => {
    const headers = new Headers(init?.headers);
    if (accessToken) headers.set('Authorization', 'Bearer ' + accessToken);
    if (typeof init?.body === 'string') headers.set('Content-Type', 'application/json');
    const url = resolveApiUrl(path);
    const isCrossOrigin = Boolean(getApiBaseUrl());
    return fetch(url, {
      ...init,
      headers,
      mode: isCrossOrigin ? 'cors' : 'same-origin',
      cache: 'no-store',
    });
  };

  let res = await doFetch();

  // Silent 401 retry after rotating the refresh token once
  if (res.status === 401 && refreshToken && !path.startsWith('/api/auth/refresh') && !path.startsWith('/api/auth/login') && !path.startsWith('/api/auth/register')) {
    const refreshed = await refreshSession();
    if (refreshed) {
      res = await doFetch();
    }
  }

  if (!res.ok) {
    if (res.status === 401 && (accessToken || refreshToken || !isAuthEndpoint)) {
      if (path !== '/api/auth/me') {
        signOut();
      } else {
        clearTokens();
      }
    }
    const data = await res.json().catch(() => null);
    const detail = data?.detail ?? data?.message;
    const message =
      typeof detail === 'string'
        ? detail
        : res.status === 422
          ? '请检查填写的内容'
          : '请求失败（' + res.status + '）';
    throw new ApiError(res.status, message);
  }
  return res.json() as Promise<T>;
}

// Keep existing local preferences. Hosted accounts never read another account's keys.
let prefix = '';
export const preferences = {
  bind(user: Account) {
    prefix = hasPersistentSession() ? 'slushay.' + user.id + '.' : '';
  },
  getItem(key: string) {
    return safeStorageGet(typeof localStorage !== 'undefined' ? localStorage : undefined, prefix + key);
  },
  setItem(key: string, value: string) {
    safeStorageSet(typeof localStorage !== 'undefined' ? localStorage : undefined, prefix + key, value);
  },
};
