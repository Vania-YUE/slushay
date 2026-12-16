import React, { useEffect, useState } from 'react';
import { CheckCircle2, Plus, Trash2, X } from 'lucide-react';
import { api } from '../api/client';
import type { AIProviderItem, DictionarySourceItem, LearningLanguage } from '../types';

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
  const [tab, setTab] = useState<'ai' | 'dict' | 'prefs'>('ai');
  const [dictLang, setDictLang] = useState<LearningLanguage>(activeLanguage);
  const [providers, setProviders] = useState<AIProviderItem[]>([]);
  const [dicts, setDicts] = useState<DictionarySourceItem[]>([]);
  const [testMsg, setTestMsg] = useState('');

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
    const [p, d] = await Promise.all([api.listProviders(), api.listDictionaries(dictLang)]);
    setProviders(p);
    setDicts(d);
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

        <div className="flex border-b px-5 gap-4 text-sm" style={{ borderColor: 'var(--border-subtle)' }}>
          {[
            ['ai', 'AI 翻译接口'],
            ['dict', '专业词典配置'],
            ['prefs', '精听与查词偏好'],
          ].map(([k, label]) => (
            <button
              key={k}
              onClick={() => setTab(k as typeof tab)}
              className="py-2.5 border-b-2 cursor-pointer"
              style={{
                borderColor: tab === k ? 'var(--accent)' : 'transparent',
                color: tab === k ? 'var(--accent)' : 'var(--text-secondary)',
              }}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="p-5 overflow-y-auto flex-1 space-y-5">
          {error&&<p role="alert" style={{color:'var(--danger)'}}>{error}</p>}
          {tab === 'ai' && (
            <>
              <div className="space-y-2">
                {providers.length === 0 ? (
                  <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                    尚未配置 AI Provider。无 API Key 时，本地俄语和西语基础词形分析、离线词表与精听播放均正常可用；配置兼容接口（OpenAI / DeepSeek / Ollama / LM Studio）后可解锁上下文批量翻译与 AI 语法深度解析。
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
                      { label: 'Google Gemini', base: 'https://generativelanguage.googleapis.com/v1beta/openai', m: 'gemini-3-flash-preview' },
                      { label: 'DeepSeek', base: 'https://api.deepseek.com/v1', m: 'deepseek-chat' },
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
              <div className="flex items-center gap-2 text-xs">
                <span style={{ color: 'var(--text-secondary)' }}>词典所属语言:</span>
                {(['ru', 'es'] as const).map((code) => (
                  <button
                    key={code}
                    type="button"
                    onClick={() => setDictLang(code)}
                    className="px-2.5 py-1 rounded border cursor-pointer"
                    style={{
                      borderColor: dictLang === code ? 'var(--accent)' : 'var(--border-subtle)',
                      backgroundColor: dictLang === code ? 'var(--accent-soft)' : 'transparent',
                      color: dictLang === code ? 'var(--accent)' : 'var(--text-secondary)',
                    }}
                  >
                    {code === 'ru' ? '🇷🇺 俄语' : '🇪🇸 西班牙语'}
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
                  placeholder="URL 模板，需包含 {word} 占位符"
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

          {tab === 'prefs' && (
            <div className="space-y-4 text-sm">
              <label className="flex items-center justify-between p-3 rounded border" style={{ borderColor: 'var(--border-subtle)' }}>
                <div>
                  <div className="font-medium">查词时自动暂停视频</div>
                  <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
                    仅当视频原本处于播放中时暂停；关闭查词浮窗后恢复播放。绝不误恢复用户主动暂停的视频。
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
