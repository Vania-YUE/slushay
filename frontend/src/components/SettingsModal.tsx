import type { Account } from '../api/session';
import { AccountPanel } from './AccountPanel';
import {StudioTabs} from './Studio';
import React, { useEffect, useState } from 'react';
import { CheckCircle2, Compass, Download, ExternalLink, HardDrive, Plus, RefreshCw, Trash2, X } from 'lucide-react';
import { api } from '../api/client';
import type {
  AIProviderItem,
  AppUpdateStatus,
  BilibiliSettingsResponse,
  DictionarySourceItem,
  LearningLanguage,
  LocalDictPackItem,
  SettingsTab,
  SystemReadinessStatus,
  YouTubeProxyTestResponse,
  YouTubeSettingsResponse,
} from '../types';

interface SettingsModalProps {
  initialTab: SettingsTab;
  user: Account;
  activeLanguage: LearningLanguage;
  pauseOnLookup: boolean;
  onChangePauseOnLookup: (v: boolean) => void;
  readingFont: 'serif' | 'sans';
  onChangeReadingFont: (v: 'serif' | 'sans') => void;
  splashEnabled: boolean;
  onChangeSplashEnabled: (v: boolean) => void;
  splashSound: boolean;
  onChangeSplashSound: (v: boolean) => void;
  updateStatus?: AppUpdateStatus | null;
  onUpdateStatusChange?: (next: AppUpdateStatus) => void;
  readiness?: SystemReadinessStatus | null;
  onReadinessChange?: (next: SystemReadinessStatus) => void;
  onStartTour?: () => void;
  onClose: () => void;
}

export const SettingsModal: React.FC<SettingsModalProps> = ({
  initialTab,
  user,
  activeLanguage,
  pauseOnLookup,
  onChangePauseOnLookup,
  readingFont,
  onChangeReadingFont,
  splashEnabled,
  onChangeSplashEnabled,
  splashSound,
  onChangeSplashSound,
  updateStatus,
  onUpdateStatusChange,
  readiness,
  onReadinessChange,
  onStartTour,
  onClose,
}) => {
  const admin = user.role === 'admin';
  const tabs = [
    ['account', '账号与额度', '账号'],
    ['ai', 'AI 翻译接口', 'AI 翻译'],
    ['dict', '专业词典配置', '词典'],
    ['sync', '字幕代理与逐词', '字幕'],
    ['prefs', '精听与查词偏好', '偏好'],
  ].filter(([key]) => admin || key !== 'sync');
  const [tab, setTab] = useState<string>(initialTab);
  const [dictLang, setDictLang] = useState<LearningLanguage>(activeLanguage);
  const [providers, setProviders] = useState<AIProviderItem[]>([]);
  const [dicts, setDicts] = useState<DictionarySourceItem[]>([]);
  const [localPacks, setLocalPacks] = useState<LocalDictPackItem[]>([]);
  const [testMsg, setTestMsg] = useState('');

  // Dedicated YouTube proxy & self-healing queue settings
  const [ytSettings, setYtSettings] = useState<YouTubeSettingsResponse | null>(null);
  const [ytProxyInput, setYtProxyInput] = useState('');
  const [autoHealEnabled, setAutoHealEnabled] = useState(true);
  const [ytSaving, setYtSaving] = useState(false);
  const [ytTesting, setYtTesting] = useState(false);
  const [ytTestResult, setYtTestResult] = useState<YouTubeProxyTestResponse | null>(null);
  const [ytNotice, setYtNotice] = useState('');
  const [biliSettings, setBiliSettings] = useState<BilibiliSettingsResponse | null>(null);
  const [biliSessdataInput, setBiliSessdataInput] = useState('');
  const [biliSaving, setBiliSaving] = useState(false);
  const [biliNotice, setBiliNotice] = useState('');
  const [checkingUpdate, setCheckingUpdate] = useState(false);
  const [updateHint, setUpdateHint] = useState('');
  const [freeTranslateBusy, setFreeTranslateBusy] = useState(false);

  const handleToggleFreeTranslate = async (enabled: boolean) => {
    setError('');
    setFreeTranslateBusy(true);
    try {
      const next = await api.setFreeTranslateEnabled(enabled);
      onReadinessChange?.(next);
    } catch (err) {
      report(err);
    } finally {
      setFreeTranslateBusy(false);
    }
  };

  // New provider form
  const [name, setName] = useState('OpenAI Compatible');
  const [baseUrl, setBaseUrl] = useState('https://api.openai.com/v1');
  const [apiKey, setApiKey] = useState('');
  const [model, setModel] = useState('gpt-4o-mini');
  const [temperature, setTemperature] = useState(0.2);

  // New dictionary form
  const [dictName, setDictName] = useState('');
  const [dictTpl, setDictTpl] = useState('');

  const [error,setError] = useState('');
  const report = (e:unknown) => setError(e instanceof Error ? e.message : '操作失败，请检查网络');
  const load = async () => {
    const [p, d, packs, yt, bili] = await Promise.all([
      api.listProviders(),
      api.listDictionaries(dictLang),
      tab === 'dict' ? api.listLocalDictPacks(dictLang).catch(() => []) : Promise.resolve(null),
      admin && tab === 'sync' ? api.getYouTubeSettings().catch(() => null) : null,
      admin && tab === 'sync' ? api.getBilibiliSettings().catch(() => null) : null,
    ]);
    setProviders(p.filter(provider => provider.service !== 'asr'));
    setDicts(d);
    if (packs) setLocalPacks(packs);
    if (yt) {
      setYtSettings(yt);
      setYtProxyInput(yt.youtube_proxy || '');
      setAutoHealEnabled(yt.auto_heal_enabled);
    }
    if (bili) {
      setBiliSettings(bili);
    }
  };

  const handleSaveBilibiliSessdata = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = biliSessdataInput.trim();
    if (!trimmed) return;
    setError('');
    setBiliNotice('');
    setBiliSaving(true);
    try {
      const saved = await api.updateBilibiliSettings({ sessdata: trimmed });
      setBiliSettings(saved);
      setBiliSessdataInput('');
      setBiliNotice(saved.configured ? `B 站 SESSDATA 已保存（${saved.masked}）` : '已更新');
      if (onReadinessChange) {
        api.getSystemReadiness().then(onReadinessChange).catch(() => {});
      }
    } finally {
      setBiliSaving(false);
    }
  };

  const handleClearBilibiliSessdata = async () => {
    setError('');
    setBiliNotice('');
    setBiliSaving(true);
    try {
      const saved = await api.updateBilibiliSettings({ sessdata: '' });
      setBiliSettings(saved);
      setBiliSessdataInput('');
      setBiliNotice(saved.using_env_fallback ? '已清空页面设置（当前回落使用环境变量）' : '已清空 B 站 SESSDATA');
      if (onReadinessChange) {
        api.getSystemReadiness().then(onReadinessChange).catch(() => {});
      }
    } finally {
      setBiliSaving(false);
    }
  };

  const handleCheckUpdate = async () => {
    setError('');
    setUpdateHint('');
    setCheckingUpdate(true);
    try {
      const next = await api.getAppUpdate(true);
      onUpdateStatusChange?.(next);
      if (!next.checked) {
        setUpdateHint('暂时无法连接 GitHub 检查更新，请稍后重试');
      } else if (next.update_available) {
        if (next.ignored) {
          setUpdateHint(`发现新版本 v${next.latest_version}（当前已忽略）`);
        } else {
          setUpdateHint(`发现新版本 v${next.latest_version}，可直接在右下角点击「现在更新」`);
        }
      } else {
        setUpdateHint(`已是最新版本 v${next.current_version}`);
      }
    } catch (err) {
      report(err);
    } finally {
      setCheckingUpdate(false);
    }
  };

  const handleUnignoreAndNotify = async () => {
    setError('');
    setCheckingUpdate(true);
    try {
      const next = await api.ignoreAppUpdate('');
      onUpdateStatusChange?.(next);
      setUpdateHint(`已恢复 v${next.latest_version} 更新提醒`);
    } catch (err) {
      report(err);
    } finally {
      setCheckingUpdate(false);
    }
  };

  const handleSaveYouTubeSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setYtNotice('');
    setYtSaving(true);
    try {
      const saved = await api.updateYouTubeSettings({
        youtube_proxy: ytProxyInput.trim(),
        auto_heal_enabled: autoHealEnabled,
      });
      setYtSettings(saved);
      setYtProxyInput(saved.youtube_proxy || '');
      setAutoHealEnabled(saved.auto_heal_enabled);
      setYtNotice(
        saved.youtube_proxy
          ? '字幕代理已生效'
          : '已跟随系统代理',
      );
    } finally {
      setYtSaving(false);
    }
  };

  const handleTestYouTubeProxy = async () => {
    setError('');
    setYtNotice('');
    setYtTestResult(null);
    setYtTesting(true);
    try {
      const res = await api.testYouTubeProxy({ youtube_proxy: ytProxyInput.trim() });
      setYtTestResult(res);
    } finally {
      setYtTesting(false);
    }
  };

  const handleBatchAlign = async () => {
    setError('');
    setYtNotice('');
    const res = await api.batchAlignWords();
    setYtSettings((prev) => (prev ? { ...prev, healer: res.healer } : prev));
    setYtNotice(
      res.queued > 0
        ? `已加入升级队列 · ${res.queued} 门`
        : '所有课程都已达到高精度逐词同步，无需补全',
    );
  };

  useEffect(() => {
    setError('');
    if (tab === 'ai' || tab === 'dict' || tab === 'sync') load().catch(report);
  }, [dictLang, tab]);

  const anyPackBusy = localPacks.some((p) => p.state === 'downloading' || p.state === 'indexing');
  useEffect(() => {
    if (tab !== 'dict' || !anyPackBusy) return;
    const id = window.setInterval(() => {
      api.listLocalDictPacks(dictLang).then(setLocalPacks).catch(() => {});
    }, 900);
    return () => window.clearInterval(id);
  }, [tab, dictLang, anyPackBusy]);

  const handleDownloadPack = async (packId: string) => {
    setError('');
    const updated = await api.downloadLocalDictPack(packId);
    setLocalPacks((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
  };

  const handleTogglePack = async (pack: LocalDictPackItem) => {
    setError('');
    const updated = await api.toggleLocalDictPack(pack.id, !pack.enabled);
    setLocalPacks((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
  };

  const handleDeletePack = async (pack: LocalDictPackItem) => {
    if (!confirm(`确定删除本地词典「${pack.name}」以释放磁盘空间？`)) return;
    setError('');
    const updated = await api.deleteLocalDictPack(pack.id);
    setLocalPacks((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
  };

  const handleAddProvider = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !baseUrl.trim() || !model.trim()) return;
    await api.createProvider({
      name,
      base_url: baseUrl,
      api_key: apiKey,
      model,
      temperature,
      is_default: providers.length === 0,
    });
    setApiKey('');
    await load();
  };

  const handleTest = async (id: number) => {
    setTestMsg('正在测试连接...');
    const res = await api.testProvider(id);
    setTestMsg(res.ok ? '连接成功！' : `连接失败：${res.error}`);
  };

  const handleAddDict = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!dictName.trim() || !dictTpl.includes('{word}') || !/^https?:\/\//i.test(dictTpl.trim())) return setError('请填写词典名称和包含 {word} 的 HTTP(S) 查询网址');
    await api.createDictionary({
      name: dictName.trim(),
      url_template: dictTpl.trim(),
      language_code: dictLang,
    });
    setDictName('');
    setDictTpl('');
    await load();
  };

  return (
    <dialog ref={node=>{if(node && !node.open) node.showModal()}} onCancel={onClose} aria-modal="true" aria-label="设置" className="fixed inset-0 z-50 bg-black/45 flex items-center justify-center p-4">
      <div
        className="w-full max-w-3xl max-h-[85vh] flex flex-col rounded-lg border shadow-lg overflow-hidden"
        style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
      >
        <div className="px-5 py-3.5 border-b flex items-center justify-between" style={{ borderColor: 'var(--border-subtle)' }}>
          <h3 className="font-medium text-base">设置</h3>
          <button aria-label="关闭" onClick={onClose} className="p-1 cursor-pointer" style={{ color: 'var(--text-muted)' }}>
            <X size={18} />
          </button>
        </div>

        <StudioTabs label="设置栏目" index={tabs.findIndex(([key]) => key === tab)}>
          {tabs.map(([key, label, short]) => (
            <button key={key} aria-label={label} aria-pressed={tab === key} onClick={() => setTab(key)}>
              {short}
            </button>
          ))}
        </StudioTabs>

        <div className="p-5 overflow-y-auto flex-1 space-y-5">
          {error&&<p role="alert" style={{color:'var(--danger)'}}>{error}</p>}
          {tab === 'account' && <AccountPanel user={user}/>}
          {tab === 'ai' && (
            <>
              <div
                className="rounded-md border px-3 py-2.5 flex items-center justify-between gap-3 flex-wrap text-sm"
                style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-page)' }}
              >
                <div className="min-w-0 flex-1">
                  <div className="font-medium">内置免费翻译兜底（免 API Key）</div>
                  <div className="text-xs mt-0.5" style={{ color: 'var(--text-secondary)' }}>
                    未配置付费 AI Key 时，整句翻译与点词释义自动走内置免费翻译引擎（builtin_gtx）；配置自己的模型后将优先使用 AI 翻译。
                  </div>
                </div>
                <button
                  type="button"
                  disabled={freeTranslateBusy}
                  aria-pressed={readiness?.translation.builtin_free_enabled ?? true}
                  onClick={() => void handleToggleFreeTranslate(!(readiness?.translation.builtin_free_enabled ?? true))}
                  className="px-2.5 py-1 rounded border text-xs cursor-pointer shrink-0 disabled:opacity-50"
                  style={{
                    borderColor: (readiness?.translation.builtin_free_enabled ?? true) ? 'var(--accent)' : 'var(--border-subtle)',
                    backgroundColor: (readiness?.translation.builtin_free_enabled ?? true) ? 'var(--accent-soft)' : 'transparent',
                    color: (readiness?.translation.builtin_free_enabled ?? true) ? 'var(--accent)' : 'var(--text-muted)',
                  }}
                >
                  {(readiness?.translation.builtin_free_enabled ?? true) ? '已启用' : '已关闭 · 点击启用'}
                </button>
              </div>
              {providers.length > 0 && <div className="space-y-2">
                {providers.map((p) => (
                    <div
                      key={p.id}
                      className="flex items-center justify-between gap-2 py-2 text-sm flex-wrap break-all">
                      <div>
                        <div className="font-medium flex items-center gap-2">
                          {p.name}
                          {p.is_default ? (
                            <span className="text-[11px] px-1.5 py-0.5 rounded" style={{ backgroundColor: 'var(--accent-soft)', color: 'var(--accent)' }}>
                              默认
                            </span>
                          ) : null}
                        </div>
                        <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
                          {p.base_url} · {p.model} · Key: {p.has_api_key ? p.api_key_masked : '未配置'}
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        {!p.is_default && <button className="text-xs" onClick={()=>api.updateProvider(p.id,{is_default:true}).then(load).catch(report)}>设为默认</button>}
                        <button
                          onClick={() => handleTest(p.id).catch(report)}
                          className="px-2.5 py-1 rounded border text-xs cursor-pointer"
                          style={{ borderColor: 'var(--border-subtle)' }}
                        >
                          测试连接
                        </button>
                        <button
                          aria-label={`删除翻译接口 ${p.name}`} onClick={async () => {
                            if(confirm("删除此翻译服务及本地密钥？")) await api.deleteProvider(p.id).then(load).catch(report);
                          }}
                          className="p-1 text-red-500 cursor-pointer"
                        >
                          <Trash2 size={14} />
                        </button>
                      </div>
                    </div>
                  ))}
                {testMsg && (
                  <div className="text-xs flex items-center gap-1.5" style={{ color: 'var(--accent)' }}>
                    <CheckCircle2 size={14} />
                    {testMsg}
                  </div>
                )}
              </div>}

              <form onSubmit={e=>{setError("");handleAddProvider(e).catch(report)}} className="space-y-3">
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <div className="text-sm font-medium">添加翻译接口</div>
                  <div className="flex items-center gap-1.5 text-xs flex-wrap">
                    {[
                      { label: 'DeepL Free', base: 'https://api-free.deepl.com/v2/translate', m: 'deepl-v2' },
                      { label: 'DeepSeek', base: 'https://api.deepseek.com/v1', m: 'deepseek-chat' },
                      { label: '通义千问 Qwen', base: 'https://dashscope.aliyuncs.com/compatible-mode/v1', m: 'qwen-plus' },
                      { label: '智谱 GLM-4-Flash', base: 'https://open.bigmodel.cn/api/paas/v4', m: 'glm-4-flash' },
                      { label: 'Google Gemini', base: 'https://generativelanguage.googleapis.com/v1beta/openai', m: 'gemini-3-flash-preview' },
                      { label: 'OpenAI', base: 'https://api.openai.com/v1', m: 'gpt-4o-mini' },
                      { label: 'Ollama 本地', base: 'http://127.0.0.1:11434/v1', m: 'qwen2.5:7b' },
                    ].map((preset) => (
                      <button
                        key={preset.label}
                        type="button"
                        onClick={() => {
                          setName(preset.label);
                          setBaseUrl(preset.base);
                          setModel(preset.m);
                        }}
                        className="px-2 py-0.5 rounded border cursor-pointer hover:opacity-85"
                        style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}
                      >
                        {preset.label}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-3 text-sm">
                  <label className="grid gap-1">接口名称
                    <input
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      placeholder="DeepSeek"
                      className="w-full px-3 py-1.5 rounded border"
                      style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                    />
                  </label>
                  <label className="grid gap-1">模型
                    <input
                      value={model}
                      onChange={(e) => setModel(e.target.value)}
                      placeholder="deepseek-chat"
                      className="w-full px-3 py-1.5 rounded border"
                      style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                    />
                  </label>
                  <label className="grid gap-1 col-span-2">接口地址
                    <input
                      value={baseUrl}
                      onChange={(e) => setBaseUrl(e.target.value)}
                      placeholder="https://api.openai.com/v1"
                      className="w-full px-3 py-1.5 rounded border"
                      style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                    />
                  </label>
                  <label className="grid gap-1">API Key
                    <input
                      type="password"
                      value={apiKey}
                      onChange={(e) => setApiKey(e.target.value)}
                      placeholder="保存到服务器数据库"
                      className="w-full px-3 py-1.5 rounded border"
                      style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                    />
                  </label>
                  <label className="grid gap-1">模型温度
                    <input
                      type="number" title="模型温度（数值越低，输出越稳定）"
                      aria-label="模型温度" step="0.1"
                      min="0"
                      max="1.5"
                      value={temperature}
                      onChange={(e) => setTemperature(Number(e.target.value))}
                      className="w-full px-3 py-1.5 rounded border"
                      style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                    />
                  </label>
                </div>
                <button
                  type="submit"
                  className="px-3.5 py-1.5 rounded text-sm text-white flex items-center gap-1 cursor-pointer"
                  style={{ backgroundColor: 'var(--accent)' }}
                >
                  <Plus size={14} />
                  保存翻译接口
                </button>
              </form>
            </>
          )}

          {tab === 'dict' && (
            <>
              <div className="flex items-center gap-2 text-sm" role="group" aria-label="词典语言">
                {(
                  [
                    { code: 'ru', label: '俄语' },
                    { code: 'en', label: '英语' },
                    { code: 'es', label: '西班牙语' },
                  ] as const
                ).map(({ code, label }) => (
                  <button
                    key={code}
                    type="button"
                    aria-pressed={dictLang === code}
                    onClick={() => setDictLang(code)}
                    className="px-2.5 py-1 rounded border cursor-pointer"
                    style={{
                      borderColor: dictLang === code ? 'var(--accent)' : 'var(--border-subtle)',
                      backgroundColor: dictLang === code ? 'var(--accent-soft)' : 'transparent',
                      color: dictLang === code ? 'var(--accent)' : 'var(--text-secondary)',
                    }}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <div className="space-y-2.5" aria-label="本地离线词典包">
                <div className="flex items-center justify-between gap-2">
                  <div className="text-sm font-medium flex items-center gap-1.5">
                    <HardDrive size={15} style={{ color: 'var(--accent)' }} />
                    本地离线词典（按需下载，点词秒开）
                  </div>
                  <span className="text-xs" style={{ color: 'var(--text-muted)' }}>
                    DeepL 为云端引擎，可在「AI 翻译接口」一键接入 Free API
                  </span>
                </div>
                {localPacks.map((pack) => {
                  const busy = pack.state === 'downloading' || pack.state === 'indexing';
                  return (
                    <div
                      key={pack.id}
                      className="rounded-md border px-3 py-2.5 space-y-1.5 text-sm"
                      style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-page)' }}
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="font-medium">{pack.name}</span>
                            <span
                              className="text-[11px] px-1.5 py-0.5 rounded"
                              style={{ backgroundColor: 'var(--accent-soft)', color: 'var(--accent)' }}
                            >
                              {pack.direction}
                            </span>
                            {pack.builtin && pack.installed && (
                              <span
                                className="text-[11px] px-1.5 py-0.5 rounded border"
                                style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}
                              >
                                内置
                              </span>
                            )}
                            <span className="text-xs" style={{ color: 'var(--text-muted)' }}>
                              {pack.installed
                                ? `${pack.entry_count.toLocaleString()} 词条 · ${pack.disk_size_mb} MB`
                                : `约 ${pack.approx_size_mb} MB`}
                            </span>
                          </div>
                          <div className="text-xs mt-0.5" style={{ color: 'var(--text-secondary)' }}>
                            {pack.description}
                          </div>
                        </div>
                        <div className="flex items-center gap-1.5 shrink-0 text-xs">
                          {pack.installed && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => handleTogglePack(pack).catch(report)}
                              className="px-2 py-1 rounded border cursor-pointer"
                              style={{
                                borderColor: pack.enabled ? 'var(--accent)' : 'var(--border-subtle)',
                                color: pack.enabled ? 'var(--accent)' : 'var(--text-muted)',
                              }}
                            >
                              {pack.enabled ? '已启用' : '已停用'}
                            </button>
                          )}
                          {!pack.builtin && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => handleDownloadPack(pack.id).catch(report)}
                              className="px-2.5 py-1 rounded flex items-center gap-1 cursor-pointer disabled:opacity-50"
                              style={
                                pack.installed
                                  ? { border: '1px solid var(--border-subtle)', color: 'var(--text-secondary)' }
                                  : { backgroundColor: 'var(--accent)', color: 'var(--on-accent)' }
                              }
                            >
                              {pack.installed ? <RefreshCw size={12} /> : <Download size={12} />}
                              {busy ? `${pack.progress}%` : pack.installed ? '更新' : '下载安装'}
                            </button>
                          )}
                          {!pack.builtin && pack.installed && (
                            <button
                              type="button"
                              disabled={busy}
                              aria-label={`删除本地词典 ${pack.name}`}
                              onClick={() => handleDeletePack(pack).catch(report)}
                              className="p-1 text-red-500 cursor-pointer disabled:opacity-40"
                            >
                              <Trash2 size={14} />
                            </button>
                          )}
                        </div>
                      </div>
                      {busy && (
                        <div className="space-y-1">
                          <div className="h-1.5 rounded-full overflow-hidden" style={{ backgroundColor: 'var(--border-subtle)' }}>
                            <div
                              className="h-full transition-all"
                              style={{ width: `${Math.max(4, pack.progress)}%`, backgroundColor: 'var(--accent)' }}
                            />
                          </div>
                          <div className="text-xs" style={{ color: 'var(--text-muted)' }}>{pack.message}</div>
                        </div>
                      )}
                      {pack.state === 'not_installed' && pack.message && (
                        <div className="text-xs" style={{ color: 'var(--text-muted)' }}>{pack.message}</div>
                      )}
                      {pack.state === 'error' && pack.message && (
                        <div className="text-xs text-red-500" role="alert">{pack.message}</div>
                      )}
                    </div>
                  );
                })}
              </div>

              <div className="border-t pt-3 space-y-2" style={{ borderColor: 'var(--border-subtle)' }}>
                <div className="text-sm font-medium">在线词典外链</div>
                {dicts.map((d) => (
                  <div
                    key={d.id}
                    className="flex items-start justify-between gap-2">
                    <details className="min-w-0 flex-1">
                      <summary>{d.name}</summary>
                      <div className="text-xs font-mono" style={{ color: 'var(--text-muted)' }}>
                        {d.url_template}
                      </div>
                    </details>
                    <button
                      aria-label={`删除词典 ${d.name}`} onClick={async () => {
                        if(confirm("删除该词典链接？")) await api.deleteDictionary(d.id).then(load).catch(report);
                      }}
                      className="p-1 text-red-500 cursor-pointer"
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                ))}
              </div>
              <form onSubmit={e=>{setError("");handleAddDict(e).catch(report)}} className="border-t pt-4 flex gap-2 text-sm" style={{ borderColor: 'var(--border-subtle)' }}>
                <input
                  aria-label="词典名称" value={dictName}
                  onChange={(e) => setDictName(e.target.value)}
                  placeholder="词典名称"
                  className="w-40 px-2.5 py-1.5 rounded border"
                  style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                />
                <input
                  aria-label="词典网址模板" value={dictTpl}
                  onChange={(e) => setDictTpl(e.target.value)}
                  placeholder={
                    dictLang === 'en'
                      ? '例如 https://dictionary.cambridge.org/dictionary/english/{word}'
                      : 'URL 模板，需包含 {word} 占位符'
                  }
                  className="flex-1 px-2.5 py-1.5 rounded border"
                  style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                />
                <button
                  type="submit"
                  className="px-3 py-1.5 rounded text-white cursor-pointer"
                  style={{ backgroundColor: 'var(--accent)' }}
                >
                  添加
                </button>
              </form>
            </>
          )}

          {tab === 'sync' && (
            <div className="space-y-4 text-sm">
              <form
                onSubmit={(e) => {
                  handleSaveYouTubeSettings(e).catch(report);
                }}
                className="space-y-3"
              >
                <label className="font-medium" htmlFor="subtitle-proxy">YouTube 字幕代理</label>
                <div className="flex gap-2 flex-wrap items-center">
                  <input id="subtitle-proxy"
                    value={ytProxyInput}
                    onChange={(e) => setYtProxyInput(e.target.value)}
                    placeholder="HTTP 或 SOCKS5，留空跟随系统"
                    className="flex-1 basis-64 px-3 py-1.5 rounded border font-mono text-xs"
                    style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
                  />
                  <button
                    type="button"
                    disabled={ytTesting}
                    onClick={() => handleTestYouTubeProxy().catch(report)}
                    className="px-3 py-1.5 rounded border text-xs cursor-pointer disabled:opacity-50"
                    style={{ borderColor: 'var(--border-subtle)' }}
                  >
                    {ytTesting ? '实测中…' : '测试字幕代理'}
                  </button>
                  <button
                    type="submit"
                    disabled={ytSaving}
                    className="px-3.5 py-1.5 rounded text-xs text-white cursor-pointer disabled:opacity-50"
                    style={{ backgroundColor: 'var(--accent)' }}
                  >
                    {ytSaving ? '保存中…' : '保存'}
                  </button>
                </div>

                <label className="flex items-center justify-between pt-2 border-t text-xs" style={{ borderColor: 'var(--border-subtle)' }}>
                  <span className="font-medium text-sm">自动升级逐词时间轴</span>
                  <input
                    type="checkbox"
                    checked={autoHealEnabled}
                    onChange={(e) => setAutoHealEnabled(e.target.checked)}
                    className="w-4 h-4 accent-[var(--accent)]"
                  />
                </label>

                {ytNotice && (
                  <div className="text-xs flex items-center gap-1.5" style={{ color: 'var(--accent)' }}>
                    <CheckCircle2 size={14} />
                    {ytNotice}
                  </div>
                )}
                {ytTestResult && (
                  <div
                    className="p-2.5 rounded border text-xs"
                    style={{
                      borderColor: ytTestResult.ok ? 'var(--accent)' : 'var(--danger)',
                      color: ytTestResult.ok ? 'var(--accent)' : 'var(--danger)',
                      backgroundColor: 'var(--bg-panel)',
                    }}
                  >
                    <div className="font-medium">
                      {ytTestResult.ok ? '连接成功' : `未通过（${ytTestResult.error_code || 'FAIL'}）`} · 出口：{ytTestResult.proxy_used} · {ytTestResult.latency_ms}ms
                    </div>
                    <div className="mt-0.5 opacity-90">{ytTestResult.detail}</div>
                  </div>
                )}
              </form>

              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <div>
                    <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
                      待升级 {ytSettings?.healer.pending_count ?? 0} 门 · 本次已升级 {ytSettings?.healer.upgraded_count ?? 0} 门
                      {ytSettings?.healer.cooldown_remaining_sec
                        ? ` · 429 冷却剩余 ${Math.ceil(ytSettings.healer.cooldown_remaining_sec / 60)} 分钟`
                        : ''}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleBatchAlign().catch(report)}
                    className="px-3 py-1.5 rounded border text-xs cursor-pointer"
                    style={{ borderColor: 'var(--accent)', color: 'var(--accent)' }}
                  >
                    批量升级
                  </button>
                </div>
                {ytSettings?.healer.last_message && (
                  <div className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                    {ytSettings.healer.last_message}
                  </div>
                )}
              </div>

              <form
                onSubmit={(e) => {
                  handleSaveBilibiliSessdata(e).catch(report);
                }}
                className="space-y-2.5 pt-4 border-t"
                style={{ borderColor: 'var(--border-subtle)' }}
              >
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <label className="font-medium" htmlFor="bilibili-sessdata">
                    B 站登录凭据（SESSDATA）
                  </label>
                  <div className="flex items-center gap-2">
                    <a
                      href="https://www.bilibili.com/"
                      target="_blank"
                      rel="noreferrer"
                      className="text-xs underline inline-flex items-center gap-1"
                      style={{ color: 'var(--accent)' }}
                    >
                      打开 B 站获取 <ExternalLink size={11} />
                    </a>
                    <span
                      className="text-[11px] px-2 py-0.5 rounded"
                      style={{
                        backgroundColor: biliSettings?.configured ? 'var(--accent-soft)' : 'var(--bg-subtle)',
                        color: biliSettings?.configured ? 'var(--accent)' : 'var(--text-muted)',
                      }}
                    >
                      {biliSettings?.saved_in_db
                        ? `已配置 ${biliSettings.masked}`
                        : biliSettings?.using_env_fallback
                          ? `环境变量生效 ${biliSettings.masked}`
                          : '未配置'}
                    </span>
                  </div>
                </div>
                <ol
                  className="text-xs rounded border px-3 py-2 space-y-1 list-decimal list-inside m-0"
                  style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-panel)', color: 'var(--text-secondary)' }}
                >
                  <li>点击上方「打开 B 站获取」并登录自己的 B 站账号</li>
                  <li>按 <kbd className="px-1 py-0.5 rounded border text-[11px]">F12</kbd> → 顶部选 <strong>应用 / Application</strong> → 左侧 <strong>Cookie</strong> → 点 <code>https://www.bilibili.com</code></li>
                  <li>找到 <code>SESSDATA</code> 双击复制值，粘贴到下方点「保存」即可</li>
                </ol>
                <div className="flex gap-2 flex-wrap items-center">
                  <input
                    id="bilibili-sessdata"
                    type="password"
                    autoComplete="off"
                    value={biliSessdataInput}
                    onChange={(e) => setBiliSessdataInput(e.target.value)}
                    placeholder={
                      biliSettings?.configured
                        ? `已保存 (${biliSettings.masked})，输入新值可替换`
                        : '粘贴 B 站浏览器 Cookie 中的 SESSDATA 值'
                    }
                    className="flex-1 basis-64 px-3 py-1.5 rounded border font-mono text-xs"
                    style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
                  />
                  <button
                    type="submit"
                    disabled={biliSaving || !biliSessdataInput.trim()}
                    className="px-3.5 py-1.5 rounded text-xs text-white cursor-pointer disabled:opacity-50"
                    style={{ backgroundColor: 'var(--accent)' }}
                  >
                    {biliSaving ? '保存中…' : '保存'}
                  </button>
                  {biliSettings?.saved_in_db && (
                    <button
                      type="button"
                      disabled={biliSaving}
                      onClick={() => handleClearBilibiliSessdata().catch(report)}
                      className="px-3 py-1.5 rounded border text-xs cursor-pointer disabled:opacity-50"
                      style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}
                    >
                      清空
                    </button>
                  )}
                </div>
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                  仅发往 bilibili.com 用于获取需登录的 CC 字幕或缓解 412 风控拦截，服务端不回显明文。
                </p>
                {biliNotice && (
                  <div className="text-xs flex items-center gap-1.5" style={{ color: 'var(--accent)' }}>
                    <CheckCircle2 size={14} />
                    {biliNotice}
                  </div>
                )}
              </form>
            </div>
          )}

          {tab === 'prefs' && (
            <div className="space-y-4 text-sm">
              <div className="flex items-center justify-between gap-3">
                <span>精读正文字体</span>
                <div role="group" aria-label="精读正文字体" className="inline-flex rounded-lg p-0.5" style={{ backgroundColor: 'var(--bg-subtle)' }}>
                  <button
                    type="button"
                    aria-pressed={readingFont === 'serif'}
                    onClick={() => onChangeReadingFont('serif')}
                    className="px-2.5 py-1 text-xs rounded-md cursor-pointer"
                    style={{
                      fontFamily: 'var(--font-editorial)',
                      backgroundColor: readingFont === 'serif' ? 'var(--bg-panel)' : 'transparent',
                      color: readingFont === 'serif' ? 'var(--accent)' : 'var(--text-secondary)',
                      fontWeight: readingFont === 'serif' ? 600 : 400,
                      boxShadow: readingFont === 'serif' ? 'var(--lift)' : 'none',
                    }}
                  >
                    书房衬线
                  </button>
                  <button
                    type="button"
                    aria-pressed={readingFont === 'sans'}
                    onClick={() => onChangeReadingFont('sans')}
                    className="px-2.5 py-1 text-xs rounded-md cursor-pointer"
                    style={{
                      backgroundColor: readingFont === 'sans' ? 'var(--bg-panel)' : 'transparent',
                      color: readingFont === 'sans' ? 'var(--accent)' : 'var(--text-secondary)',
                      fontWeight: readingFont === 'sans' ? 600 : 400,
                      boxShadow: readingFont === 'sans' ? 'var(--lift)' : 'none',
                    }}
                  >
                    简洁无衬线
                  </button>
                </div>
              </div>
              <label className="flex items-center justify-between pt-3 border-t" style={{ borderColor: 'var(--border-subtle)' }}>
                划选短语时暂停，关闭词卡后继续
                <input
                  type="checkbox"
                  checked={pauseOnLookup}
                  onChange={(e) => onChangePauseOnLookup(e.target.checked)}
                  className="w-4 h-4 accent-[var(--accent)]"
                />
              </label>
              <label className="flex items-center justify-between pt-3 border-t" style={{ borderColor: 'var(--border-subtle)' }}>
                进入视频时播放俄国文学像素开屏
                <input
                  type="checkbox"
                  checked={splashEnabled}
                  onChange={(e) => onChangeSplashEnabled(e.target.checked)}
                  className="w-4 h-4 accent-[var(--accent)]"
                />
              </label>
              <label
                className="flex items-center justify-between"
                style={{ opacity: splashEnabled ? 1 : 0.55 }}
              >
                开屏 8-bit 提示音效
                <input
                  type="checkbox"
                  checked={splashSound}
                  disabled={!splashEnabled}
                  onChange={(e) => onChangeSplashSound(e.target.checked)}
                  className="w-4 h-4 accent-[var(--accent)]"
                />
              </label>
              {onStartTour && (
                <div className="flex items-center justify-between gap-2 pt-3 border-t" style={{ borderColor: 'var(--border-subtle)' }}>
                  <span>新手指引 · 核心功能导览</span>
                  <button
                    type="button"
                    onClick={() => {
                      onClose();
                      onStartTour();
                    }}
                    className="px-3 py-1.5 rounded border text-xs flex items-center gap-1.5 cursor-pointer"
                    style={{ borderColor: 'var(--border-subtle)', color: 'var(--accent)' }}
                  >
                    <Compass size={13} />
                    重新查看新手引导
                  </button>
                </div>
              )}
              {admin && (
                <div className="pt-3 border-t space-y-2" style={{ borderColor: 'var(--border-subtle)' }}>
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <div>
                      <div className="font-medium">应用版本与更新</div>
                      <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
                        当前 v{updateStatus?.current_version || '1.0.5'}
                        {updateStatus?.ignored && updateStatus.update_available
                          ? ` · 已忽略 v${updateStatus.latest_version}`
                          : ''}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      {updateStatus?.ignored && updateStatus.update_available && (
                        <button
                          type="button"
                          disabled={checkingUpdate}
                          onClick={() => void handleUnignoreAndNotify()}
                          className="px-3 py-1.5 rounded border text-xs cursor-pointer disabled:opacity-50"
                          style={{ borderColor: 'var(--border-subtle)' }}
                        >
                          恢复提醒
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={checkingUpdate}
                        onClick={() => void handleCheckUpdate()}
                        className="px-3 py-1.5 rounded border text-xs cursor-pointer disabled:opacity-50"
                        style={{ borderColor: 'var(--border-subtle)' }}
                      >
                        {checkingUpdate ? '检查中…' : '检查更新'}
                      </button>
                    </div>
                  </div>
                  {updateHint && (
                    <div className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                      {updateHint}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </dialog>
  );
};
