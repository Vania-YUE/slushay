export type Account = { id: number; username: string; role: 'user' | 'admin' };
export type Allowance = { limit: number; used: number; reserved: number; remaining: number };
export type Quota = { date: string; timezone: string; translation: Allowance; asr: Allowance };

const tokenKey = 'slushay.access';
const expiryKey = 'slushay.expires';
export const accessToken = sessionStorage.getItem(tokenKey);
export const expiresAt = Number(sessionStorage.getItem(expiryKey));
let leaving = false;

// A page keeps a single identity, including late keepalive writes during navigation.
export function signOut() {
  if (leaving) return;
  leaving = true;
  sessionStorage.removeItem(tokenKey);
  sessionStorage.removeItem(expiryKey);
  history.replaceState(null, '', location.pathname);
  location.reload();
}

export function signIn(result: { access_token: string; expires_in: number }) {
  sessionStorage.setItem(tokenKey, result.access_token);
  sessionStorage.setItem(expiryKey, String(Date.now() + result.expires_in * 1000));
  location.reload();
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (accessToken) headers.set('Authorization', 'Bearer ' + accessToken);
  if (typeof init?.body === 'string') headers.set('Content-Type', 'application/json');
  const res = await fetch(path, { ...init, headers, mode: 'same-origin', cache: 'no-store' });
  if (!res.ok) {
    if (res.status === 401 && (accessToken || !path.startsWith('/api/auth/'))) signOut();
    const data = await res.json().catch(() => null);
    const detail = data?.detail ?? data?.message;
    const message = typeof detail === 'string' ? detail : res.status === 422 ? '请检查填写的内容' : '请求失败（' + res.status + '）';
    throw new ApiError(res.status, message);
  }
  return res.json() as Promise<T>;
}

// Keep existing local preferences. Hosted accounts never read another account's keys.
let prefix = '';
export const preferences = {
  bind(user: Account) { prefix = accessToken ? 'slushay.' + user.id + '.' : ''; },
  getItem(key: string) { return localStorage.getItem(prefix + key); },
  setItem(key: string, value: string) { localStorage.setItem(prefix + key, value); },
};
