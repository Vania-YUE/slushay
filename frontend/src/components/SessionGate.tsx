import { useEffect, useState, type FormEvent } from 'react';
import { AudioLines, Eye, EyeOff, ArrowRight, RotateCw, WifiOff } from 'lucide-react';
import { api } from '../api/client';
import {
  ApiError,
  cacheAccount,
  expiresAt,
  getAccessToken,
  getApiBaseUrl,
  getRefreshToken,
  hasPersistentSession,
  hydrateNativeSession,
  preferences,
  readCachedAccount,
  refreshSession,
  setApiBaseUrl,
  signIn,
  signOut,
  type Account,
} from '../api/session';
import { isNativeApp } from '../native/androidBridge';
import { App } from '../App';
import { Brand } from './Brand';
import { StudioTabs } from './Studio';
import './account.css';

function AccessForm() {
  const [register, setRegister] = useState(false);
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const native = isNativeApp();
  const [serverUrl, setServerUrl] = useState(() => getApiBaseUrl());
  const showServerField = native || Boolean(serverUrl);

  function switchMode(next: boolean) {
    if (register === next) return;
    setVisible(false);
    setError('');
    setRegister(next);
  }

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const data = new FormData(e.currentTarget);
    const name = String(data.get('username')).trim();
    const password = String(data.get('password'));
    const invite = String(data.get('invite') || '').trim();
    if (!/^[a-zA-Z0-9_.-]{3,64}$/.test(name)) {
      return setError('用户名需为 3–64 位，可使用字母、数字、点、下划线和短横线');
    }
    if (password.length < 10) return setError('密码至少需要 10 个字符');
    if (showServerField) {
      if (native && !serverUrl.trim()) return setError('请先填写云端服务器地址，例如 https://learn.example.top');
      try {
        setApiBaseUrl(serverUrl);
      } catch (err) {
        return setError(err instanceof Error ? err.message : '服务器地址无效');
      }
    }
    setError('');
    setBusy(true);
    let created = false;
    try {
      if (register) {
        await api.register(name, password, invite || undefined);
        created = true;
      }
      signIn(await api.login(name, password));
    } catch (err) {
      if (created) switchMode(false);
      setError(created ? '注册成功，请重新登录' : err instanceof ApiError ? err.message : '连接失败，请重试');
      setBusy(false);
    }
  }

  return (
    <main className="access dark">
      <div className="access-box">
        <header>
          <Brand/>
        </header>
        <StudioTabs label="账号操作" index={Number(register)}>
          <button disabled={busy} aria-pressed={!register} onClick={() => switchMode(false)}>登录</button>
          <button disabled={busy} aria-pressed={register} onClick={() => switchMode(true)}>注册</button>
        </StudioTabs>
        <form onSubmit={submit} onInput={() => setError('')}>
          {showServerField && (
            <label>云端服务器地址
              <input
                name="server_url"
                type="url"
                value={serverUrl}
                onChange={(e) => setServerUrl(e.target.value)}
                autoCapitalize="none"
                autoComplete="url"
                spellCheck={false}
                placeholder="https://learn.example.top"
              />
            </label>
          )}
          <label>用户名
            <input name="username" required maxLength={64} autoComplete="username" autoCapitalize="none"
              spellCheck={false} placeholder="输入用户名"/>
          </label>
          <div>
            <label htmlFor="password">密码</label>
            <div className="access-password">
              <input key={String(register)} id="password" name="password" type={visible ? 'text' : 'password'}
                required maxLength={256} autoComplete={register ? 'new-password' : 'current-password'}
                placeholder={register ? '至少 10 个字符' : '输入密码'}/>
              <button type="button" aria-label={visible ? '隐藏密码' : '显示密码'} onClick={() => setVisible(v => !v)}>
                {visible ? <EyeOff size={18}/> : <Eye size={18}/>}
              </button>
            </div>
          </div>
          {register && <label>邀请码
            <input name="invite" autoCapitalize="none" autoComplete="off" spellCheck={false} placeholder="开放注册时可留空"/>
          </label>}
          {error && <p role="alert">{error}</p>}
          <button type="submit" className="access-submit" disabled={busy} aria-busy={busy}>
            {register ? '注册并登录' : '登录'}{!busy && <ArrowRight size={17}/>}
          </button>
        </form>
      </div>
    </main>
  );
}

function OfflineGate({ onRetry }: { onRetry: () => void }) {
  const [serverUrl, setServerUrl] = useState(() => getApiBaseUrl());
  const [error, setError] = useState('');
  const online = navigator.onLine;

  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError('');
    try {
      setApiBaseUrl(serverUrl);
      onRetry();
    } catch (err) {
      setError(err instanceof Error ? err.message : '服务器地址无效');
    }
  }

  return (
    <main className="access dark">
      <div className="access-box">
        <div className="access-offline">
          <WifiOff size={32}/>
          <h1>{online ? '暂时无法连接 Слушай' : '当前处于离线状态'}</h1>
        </div>
        {online ? (
          <form onSubmit={submit} onInput={() => setError('')} style={{ marginTop: 18 }}>
            <label>云端服务器地址（直连同源可留空）
              <input
                name="server_url"
                type="url"
                value={serverUrl}
                onChange={(e) => setServerUrl(e.target.value)}
                autoCapitalize="none"
                autoComplete="url"
                spellCheck={false}
                placeholder="https://xxx.trycloudflare.com"
              />
            </label>
            {error && <p role="alert">{error}</p>}
            <button type="submit" className="access-submit"><RotateCw size={16}/>重新连接</button>
          </form>
        ) : (
          <div className="access-offline" style={{ marginTop: 14 }}>
            <button className="access-submit" onClick={onRetry}><RotateCw size={16}/>重新连接</button>
          </div>
        )}
      </div>
    </main>
  );
}

export function SessionGate() {
  const [state, setState] = useState<Account | 'checking' | 'offline' | 'login'>('checking');
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setState('checking');
    const timeout = window.setTimeout(() => {
      controller.abort();
      setState('offline');
    }, 12000);
    hydrateNativeSession().then(() => {
      if (isNativeApp() && !getApiBaseUrl()) {
        setState('login');
        return;
      }
      return api.me(controller.signal).then(user => {
        if (controller.signal.aborted) return;
        if (!user?.id || !user.username) throw new Error('Invalid user');
        cacheAccount(user);
        preferences.bind(user);
        setState(user);
      }).catch(err => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError && err.status === 401) {
          setState('login');
          return;
        }
        // Allow offline access to cached lessons & corpus when the user already has a valid local identity
        const cached = readCachedAccount();
        if (cached && (!navigator.onLine || hasPersistentSession())) {
          preferences.bind(cached);
          setState(cached);
          return;
        }
        setState('offline');
      });
    }).finally(() => clearTimeout(timeout));
    return () => {
      clearTimeout(timeout);
      controller.abort();
    };
  }, [retry]);

  useEffect(() => {
    if (state !== 'offline') return;
    const reconnect = () => setRetry(v => v + 1);
    window.addEventListener('online', reconnect);
    return () => window.removeEventListener('online', reconnect);
  }, [state]);

  useEffect(() => {
    if (!getAccessToken() || !expiresAt) return;
    const ensureFresh = async () => {
      const currentExpiry = expiresAt;
      if (!currentExpiry || Date.now() < currentExpiry - 120_000) return;
      if (getRefreshToken()) {
        const ok = await refreshSession();
        if (!ok && navigator.onLine) signOut();
      } else if (Date.now() >= currentExpiry) {
        signOut();
      }
    };
    const delay = Math.max(5_000, expiresAt - Date.now() - 120_000);
    const timer = window.setTimeout(() => { void ensureFresh(); }, delay);
    const onVisible = () => {
      if (document.visibilityState === 'visible') void ensureFresh();
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [state]);

  if (state === 'login') return <AccessForm/>;
  if (state === 'checking') return <main className="access dark" aria-label="正在连接"><AudioLines size={36}/></main>;
  if (state === 'offline') return <OfflineGate onRetry={() => setRetry(v => v + 1)}/>;
  return <App user={state}/>;
}
