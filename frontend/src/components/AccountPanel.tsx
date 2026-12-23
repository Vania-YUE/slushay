import { useEffect, useState } from 'react';
import { ArrowDownToLine, LogOut, RefreshCw, AudioLines, Languages } from 'lucide-react';
import { api } from '../api/client';
import { hasPersistentSession, signOut, type Account, type Quota } from '../api/session';
import { useInstallPrompt } from '../pwa';

function duration(seconds: number) {
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return [minutes ? minutes + ' 分' : '', rest || !minutes ? rest + ' 秒' : ''].filter(Boolean).join(' ');
}

export function AccountPanel({ user }: { user: Account }) {
  const install = useInstallPrompt();
  const [data, setData] = useState<Quota>();
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState(false);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const reload = () => setRefresh(n => n + 1);
    setBusy(true);
    setError(false);
    api.quota(controller.signal).then(setData).catch(() => {
      if (!controller.signal.aborted) setError(true);
    }).finally(() => {
      if (!controller.signal.aborted) setBusy(false);
    });
    window.addEventListener('focus', reload);
    return () => {
      window.removeEventListener('focus', reload);
      controller.abort();
    };
  }, [refresh]);

  const standalone = window.matchMedia('(display-mode: standalone)').matches;
  const ios = /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  return (
    <section className="account" aria-label="账号与额度">
      <div className="account-user">
        <span className="account-avatar" aria-hidden="true">{user.username[0].toUpperCase()}</span>
        <strong>{user.username}</strong>
        <span className="account-role">{!hasPersistentSession() ? '本机免登录' : user.role === 'admin' ? '管理员' : '个人账号'}</span>
        {hasPersistentSession() && (
          <button onClick={() => signOut(false)}><LogOut size={16}/>退出登录</button>
        )}
      </div>
      <div className="quota-heading">
        <h4>今日剩余 · 站长额度</h4>
        <button aria-label="刷新额度" disabled={busy} onClick={() => setRefresh(n => n + 1)}><RefreshCw size={15}/></button>
      </div>
      {error ? <p role="alert">额度读取失败，请重试</p> : !data ? <p role="status">正在获取额度…</p> :
        <div className="quota-grid">
          {(['translation', 'asr'] as const).map(key => {
            const { remaining, limit, reserved } = data[key];
            const ai = key === 'translation';
            const label = ai ? 'AI 精翻' : '云端转写';
            const format = ai ? (n: number) => n.toLocaleString('zh-CN') : duration;
            return (
              <section className="quota-item" key={key}>
                <h5>{ai ? <Languages size={17}/> : <AudioLines size={17}/>}{label}</h5>
                <div className="quota-value">
                  <strong>{format(remaining)}</strong>
                  <span>/ {format(limit)}{ai ? ' Token' : ''}</span>
                </div>
                <progress aria-label={label + '剩余额度'} max={limit || 1} value={remaining}/>
                {(!remaining || reserved > 0) && <div className="quota-detail">
                  {!limit ? '未开放' : reserved > 0 ? '预占 ' + format(reserved) : '今日已用完'}
                </div>}
              </section>
            );
          })}
        </div>}
      {!standalone && install && <button className="account-install" onClick={install}><ArrowDownToLine size={16}/>安装 Слушай</button>}
      {!standalone && ios && !install && <details><summary>添加到主屏幕</summary>在浏览器的分享菜单中选择「添加到主屏幕」。</details>}
    </section>
  );
}
