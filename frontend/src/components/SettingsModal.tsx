import {StudioTabs} from './Studio';
import React, { useEffect, useState } from 'react';
import { CheckCircle2, Plus, Trash2, X } from 'lucide-react';
import { api } from '../api/client';
import type {
  AIProviderItem,
  DictionarySourceItem,
  LearningLanguage,
  YouTubeProxyTestResponse,
  YouTubeSettingsResponse,
} from '../types';

interface SettingsModalProps {
  activeLanguage: LearningLanguage;
  pauseOnLookup: boolean;
  onChangePauseOnLookup: (v: boolean) => void;
  onClose: () => void;
}

export const SettingsModal: React.FC<SettingsModalProps> = ({
  activeLanguage,
  pauseOnLookup,
  onChangePauseOnLookup,
  onClose,
}) => {
  const [tab, setTab] = useState<'ai' | 'dict' | 'sync' | 'prefs'>('ai');
  const [dictLang, setDictLang] = useState<LearningLanguage>(activeLanguage);
  const [providers, setProviders] = useState<AIProviderItem[]>([]);
  const [dicts, setDicts] = useState<DictionarySourceItem[]>([]);
  const [testMsg, setTestMsg] = useState('');

  // Dedicated YouTube proxy & self-healing queue settings
  const [ytSettings, setYtSettings] = useState<YouTubeSettingsResponse | null>(null);
  const [ytProxyInput, setYtProxyInput] = useState('');
  const [autoHealEnabled, setAutoHealEnabled] = useState(true);
  const [ytSaving, setYtSaving] = useState(false);
  const [ytTesting, setYtTesting] = useState(false);
  const [ytTestResult, setYtTestResult] = useState<YouTubeProxyTestResponse | null>(null);
  const [ytNotice, setYtNotice] = useState('');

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
    const [p, d, yt] = await Promise.all([
      api.listProviders(),
      api.listDictionaries(dictLang),
      api.getYouTubeSettings().catch(() => null),
    ]);
    setProviders(p);
    setDicts(d);
    if (yt) {
      setYtSettings(yt);
      setYtProxyInput(yt.youtube_proxy || '');
      setAutoHealEnabled(yt.auto_heal_enabled);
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
          ? '已保存 Slushay 独立字幕代理并即时生效（不影响系统与 Agent 节点）'
          : '已保存设置（当前跟随系统代理）',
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
        ? `已唤醒后台逐词升级队列，共 ${res.queued} 门待补全课程将在后台顺序无损升级`
        : '所有课程都已达到高精度逐词同步，无需补全',
    );
  };

  useEffect(() => {
    load().catch(report);
  }, [dictLang]);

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
          <h3 className="font-medium text-base">系统设置</h3>
          <button aria-label="关闭" onClick={onClose} className="p-1 cursor-pointer" style={{ color: 'var(--text-muted)' }}>
            <X size={18} />
          </button>
        </div>

        <StudioTabs label="设置栏目" index={['ai', 'dict', 'sync', 'prefs'].indexOf(tab)}>

          {[
            ['ai', 'AI 翻译接口'],
            ['dict', '专业词典配置'],
            ['sync', '字幕代理与逐词'],
            ['prefs', '精听与查词偏好'],
          ].map(([k, label]) => (
            <button
              key={k}
              aria-pressed={tab === k} onClick={() => setTab(k as typeof tab)}
              className="cursor-pointer"

            >
              {label}
            </button>
          ))}
        </StudioTabs>

        <div className="p-5 overflow-y-auto flex-1 space-y-5">
          {error&&<p role="alert" style={{color:'var(--danger)'}}>{error}</p>}
          {tab === 'ai' && (
            <>
              <div className="space-y-2">
                {providers.length === 0 ? (
                  <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                    尚未配置 AI Provider。无 API Key 时，本地俄语、英语和西语基础词形分析、离线词表与精听播放均正常可用；配置兼容接口（OpenAI / DeepSeek / Ollama / LM Studio）后可解锁上下文批量翻译与 AI 深度解析。
                  </p>
                ) : (
                  providers.map((p) => (
                    <div
                      key={p.id}
                      className="p-3 rounded border flex items-center justify-between text-sm"
                      style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-page)' }}
                    >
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
                          {p.base_url} · {p.model} · Key: {p.has_api_key ? p.api_key_masked : '未填（本地免 Key）'}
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
                          onClick={async () => {
                            if(confirm("删除此翻译服务及本地密钥？")) await api.deleteProvider(p.id).then(load).catch(report);
                          }}
                          className="p-1 text-red-500 cursor-pointer"
                        >
                          <Trash2 size={14} />
                        </button>
                      </div>
                    </div>
                  ))
                )}
                {testMsg && (
                  <div className="text-xs flex items-center gap-1.5" style={{ color: 'var(--accent)' }}>
                    <CheckCircle2 size={14} />
                    {testMsg}
                  </div>
                )}
              </div>

              <form onSubmit={e=>{setError("");handleAddProvider(e).catch(report)}} className="border-t pt-4 space-y-3" style={{ borderColor: 'var(--border-subtle)' }}>
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <div className="text-sm font-medium">添加自定义 OpenAI-compatible 接口</div>
                  <div className="flex items-center gap-1.5 text-xs flex-wrap">
                    {[
                      { label: 'DeepSeek (推荐)', base: 'https://api.deepseek.com/v1', m: 'deepseek-chat' },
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
                  <input
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="名称（如 DeepSeek / Ollama）"
                    className="px-3 py-1.5 rounded border"
                    style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                  />
                  <input
                    value={model}
                    onChange={(e) => setModel(e.target.value)}
                    placeholder="Model（如 gpt-4o-mini / qwen2.5:7b）"
                    className="px-3 py-1.5 rounded border"
                    style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                  />
                  <input
                    value={baseUrl}
                    onChange={(e) => setBaseUrl(e.target.value)}
                    placeholder="Base URL（如 https://api.openai.com/v1）"
                    className="px-3 py-1.5 rounded border col-span-2"
                    style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                  />
                  <input
                    type="password"
                    value={apiKey}
                    onChange={(e) => setApiKey(e.target.value)}
                    placeholder="API Key（仅存本地 SQLite，不进日志/前端构建）"
                    className="px-3 py-1.5 rounded border"
                    style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                  />
                  <input
                    type="number" title="模型温度（数值越低，输出越稳定）"
                    aria-label="模型温度" step="0.1"
                    min="0"
                    max="1.5"
                    value={temperature}
                    onChange={(e) => setTemperature(Number(e.target.value))}
                    className="px-3 py-1.5 rounded border"
                    style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                  />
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
              <div className="flex items-center gap-2 text-xs flex-wrap">
                <span style={{ color: 'var(--text-secondary)' }}>词典所属语言:</span>
                {(
                  [
                    { code: 'ru', label: '俄语 (RU)' },
                    { code: 'en', label: '英语 (EN)' },
                    { code: 'es', label: '西班牙语 (ES)' },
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
              <div className="space-y-2">
                {dicts.map((d) => (
                  <div
                    key={d.id}
                    className="p-2.5 rounded border flex items-center justify-between text-sm"
                    style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-page)' }}
                  >
                    <div>
                      <div className="font-medium">{d.name}</div>
                      <div className="text-xs font-mono" style={{ color: 'var(--text-muted)' }}>
                        {d.url_template}
                      </div>
                    </div>
                    <button
                      onClick={async () => {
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
                  value={dictName}
                  onChange={(e) => setDictName(e.target.value)}
                  placeholder="词典名称"
                  className="w-40 px-2.5 py-1.5 rounded border"
                  style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                />
                <input
                  value={dictTpl}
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
                className="p-3.5 rounded border space-y-3"
                style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-page)' }}
              >
                <div>
                  <div className="font-medium">Slushay 独立 YouTube 字幕代理（可选）</div>
                  <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
                    仅用于 Slushay 拉取 YouTube 逐词时间轴与字幕，绝不修改系统代理或影响 Agent 专用节点。在代理软件里开一个绑定其他节点的本地端口（如 http://127.0.0.1:7891 或 socks5://127.0.0.1:7891）填在这里即可。留空则跟随系统代理。
                  </div>
                </div>
                <div className="flex gap-2 flex-wrap">
                  <input
                    value={ytProxyInput}
                    onChange={(e) => setYtProxyInput(e.target.value)}
                    placeholder="例如 http://127.0.0.1:7891 或 socks5://127.0.0.1:7891（留空跟随系统）"
                    className="flex-1 min-w-[240px] px-3 py-1.5 rounded border font-mono text-xs"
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
                    {ytSaving ? '保存中…' : '保存并立即生效'}
                  </button>
                </div>

                <label className="flex items-center justify-between pt-2 border-t text-xs" style={{ borderColor: 'var(--border-subtle)' }}>
                  <div>
                    <div className="font-medium text-sm">后台温和自愈升级（自动冲刺 97% 逐词精度）</div>
                    <div className="mt-0.5" style={{ color: 'var(--text-muted)' }}>
                      对当前为段级估算的课程采用极低频单次探针（遇 429 自动长冷却退避，不刷接口）；一旦出口恢复或配置独立代理，自动静默无损升级并写入永久缓存。
                    </div>
                  </div>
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
                      {ytTestResult.ok ? '逐词通道畅通（97% 精确逐词可用）' : `未通过（${ytTestResult.error_code || 'FAIL'}）`} · 出口：{ytTestResult.proxy_used} · {ytTestResult.latency_ms}ms
                    </div>
                    <div className="mt-0.5 opacity-90">{ytTestResult.detail}</div>
                  </div>
                )}
              </form>

              <div
                className="p-3.5 rounded border space-y-2"
                style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-page)' }}
              >
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <div>
                    <div className="font-medium">待升级逐词精度队列</div>
                    <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
                      待升级课程：{ytSettings?.healer.pending_count ?? 0} 门 · 本次运行已自动升级：{ytSettings?.healer.upgraded_count ?? 0} 门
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
                    立即批量升级待补全课程
                  </button>
                </div>
                {ytSettings?.healer.last_message && (
                  <div className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                    最近状态：{ytSettings.healer.last_message}
                  </div>
                )}
                <div className="text-xs" style={{ color: 'var(--text-muted)' }}>
                  提示：即使完全没有第二个代理节点，也可在任意课程的「课程修复 → 用本地音频对齐当前字幕」上传本地 MP3/M4A/MP4，由本机 faster-whisper 100% 离线对齐到 95%–97%+ 逐词高亮（保留原字幕、译文与笔记）。
                </div>
              </div>
            </div>
          )}

          {tab === 'prefs' && (
            <div className="space-y-4 text-sm">
              <label className="flex items-center justify-between p-3 rounded border" style={{ borderColor: 'var(--border-subtle)' }}>
                <div>
                  <div className="font-medium">划选短语时自动暂停视频</div>
                  <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
                    划选短语会暂停正在播放的视频，关闭词卡后恢复。单击单词始终从该词起播。
                  </div>
                </div>
                <input
                  type="checkbox"
                  checked={pauseOnLookup}
                  onChange={(e) => onChangePauseOnLookup(e.target.checked)}
                  className="w-4 h-4 accent-[var(--accent)]"
                />
              </label>
            </div>
          )}
        </div>
      </div>
    </dialog>
  );
};
