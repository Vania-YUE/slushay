import { hasPersistentSession, type Account } from '../api/session';
import { AccountPanel } from './AccountPanel';
import { BilibiliLoginPanel } from './BilibiliLoginPanel';
import {StudioTabs} from './Studio';
import { formatUpdateSize } from './UpdateBanner';
import React, { useEffect, useRef, useState } from 'react';
import { CheckCircle2, Compass, Download, ExternalLink, HardDrive, Plus, RefreshCw, ShieldCheck, Trash2, Upload, X } from 'lucide-react';
import { api } from '../api/client';
import { getCurrentThemeId, setTelemetryEnabledCache } from '../utils/telemetry';
import type {
  AIProviderItem,
  AppUpdateStatus,
  AsrCapabilitiesResponse,
  AsrCleanedModel,
  AsrModelSize,
  AsrProviderMode,
  BilibiliSettingsResponse,
  DictionarySourceItem,
  LearningLanguage,
  LocalDictPackItem,
  LocalStorageInfo,
  SettingsTab,
  SystemReadinessStatus,
  TelemetryStatus,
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
  telemetryStatus?: TelemetryStatus | null;
  onTelemetryStatusChange?: (next: TelemetryStatus) => void;
  readiness?: SystemReadinessStatus | null;
  onReadinessChange?: (next: SystemReadinessStatus) => void;
  onStartTour?: () => void;
  onRepair?: () => void;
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
  telemetryStatus: telemetryStatusProp,
  onTelemetryStatusChange,
  readiness,
  onReadinessChange,
  onStartTour,
  onRepair,
  onClose,
}) => {
  const admin = user.role === 'admin';
  const localMode = !hasPersistentSession();
  const tabs = [
    ['account', localMode ? '本地运行' : '账号与额度', localMode ? '本地' : '账号'],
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
  const [asrSettings, setAsrSettings] = useState<AsrCapabilitiesResponse | null>(null);
  const [asrProviders, setAsrProviders] = useState<AIProviderItem[]>([]);
  const [asrBusy, setAsrBusy] = useState(false);
  const [asrNotice, setAsrNotice] = useState('');
  const [asrTestMsg, setAsrTestMsg] = useState('');
  const [asrName, setAsrName] = useState('Groq Whisper');
  const [asrBaseUrl, setAsrBaseUrl] = useState('https://api.groq.com/openai/v1');
  const [asrModelName, setAsrModelName] = useState('whisper-large-v3-turbo');
  const [asrApiKey, setAsrApiKey] = useState('');
  const [checkingUpdate, setCheckingUpdate] = useState(false);
  const [importingPatch, setImportingPatch] = useState(false);
  const [restartingUpdate, setRestartingUpdate] = useState(false);
  const [updateHint, setUpdateHint] = useState('');
  const [storageInfo, setStorageInfo] = useState<LocalStorageInfo | null>(null);
  const [snapshotBusy, setSnapshotBusy] = useState(false);
  const [snapshotHint, setSnapshotHint] = useState('');
  const [mergingPath, setMergingPath] = useState<string | null>(null);
  const [telemetryState, setTelemetryState] = useState<TelemetryStatus | null>(telemetryStatusProp ?? null);
  const [telemetryBusy, setTelemetryBusy] = useState(false);
  const [telemetryFlushBusy, setTelemetryFlushBusy] = useState(false);
  const [telemetryHint, setTelemetryHint] = useState('');
  const [showTelemetryPreview, setShowTelemetryPreview] = useState(false);
  const patchInputRef = useRef<HTMLInputElement | null>(null);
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
    const [p, d, packs, yt, bili, asr] = await Promise.all([
      api.listProviders(),
      api.listDictionaries(dictLang),
      tab === 'dict' ? api.listLocalDictPacks(dictLang).catch(() => []) : Promise.resolve(null),
      admin && tab === 'sync' ? api.getYouTubeSettings().catch(() => null) : null,
      admin && tab === 'sync' ? api.getBilibiliSettings().catch(() => null) : null,
      admin && tab === 'sync' ? api.getAsrSettings().catch(() => null) : null,
    ]);
    setProviders(p.filter(provider => provider.service !== 'asr'));
    setAsrProviders(p.filter(provider => provider.service === 'asr'));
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
    if (asr) {
      setAsrSettings(asr);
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
        setUpdateHint(
          next.install_mode === 'windows_installer'
            ? '暂时无法连接 GitHub，可点击「导入离线补丁」导入 .zip 增量更新包'
            : '暂时无法连接 GitHub 检查更新，请稍后重试',
        );
      } else if (next.update_available) {
        const patchSize = next.update_kind === 'patch' ? formatUpdateSize(next.asset_size) : '';
        const patchSuffix = patchSize ? `（增量更新 ${patchSize}）` : '';
        if (next.ignored) {
          setUpdateHint(`发现新版本 v${next.latest_version}${patchSuffix}（当前已忽略）`);
        } else if (!next.can_auto_update && next.message) {
          setUpdateHint(next.message);
        } else {
          setUpdateHint(`发现新版本 v${next.latest_version}${patchSuffix}，可直接在顶部点击「现在更新」`);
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

  const handleImportLocalPatch = async (file: File) => {
    setError('');
    setUpdateHint('');
    setImportingPatch(true);
    try {
      const next = await api.importLocalPatchUpdate(file);
      onUpdateStatusChange?.(next);
      setUpdateHint(
        next.message || `离线增量包 v${next.target_version || next.latest_version} 校验通过，点击「立即重启」即可完成更新。`,
      );
    } catch (err) {
      report(err);
    } finally {
      setImportingPatch(false);
      if (patchInputRef.current) patchInputRef.current.value = '';
    }
  };

  const handleRestartReadyUpdate = async () => {
    setError('');
    setRestartingUpdate(true);
    try {
      const next = await api.applyAppUpdate(true);
      onUpdateStatusChange?.(next);
      onClose();
    } catch (err) {
      report(err);
    } finally {
      setRestartingUpdate(false);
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

  const handleCreateSnapshot = async () => {
    setError('');
    setSnapshotHint('');
    setSnapshotBusy(true);
    try {
      const res = await api.createSnapshot();
      setSnapshotHint(`已保存快照：${res.filename}（${(res.size_bytes / 1024 / 1024).toFixed(2)} MB）`);
      api.getStorageInfo().then(setStorageInfo).catch(() => {});
    } catch (err) {
      report(err);
    } finally {
      setSnapshotBusy(false);
    }
  };

  const handleMergeAlternate = async (sourcePath: string) => {
    setError('');
    setSnapshotHint('');
    setMergingPath(sourcePath);
    try {
      const res = await api.mergeLocalDb(sourcePath);
      setSnapshotHint(`已安全合并 ${res.imported_videos} 个视频、${res.imported_corpus} 条语料`);
      api.getStorageInfo().then(setStorageInfo).catch(() => {});
    } catch (err) {
      report(err);
    } finally {
      setMergingPath(null);
    }
  };

  const handleToggleTelemetry = async (enabled: boolean) => {
    setError('');
    setTelemetryHint('');
    setTelemetryBusy(true);
    try {
      const next = await api.setTelemetryConsent({
        consent: enabled ? 'accepted' : 'declined',
        language: activeLanguage,
        theme: getCurrentThemeId(),
      });
      setTelemetryState(next);
      setTelemetryEnabledCache(next.enabled);
      onTelemetryStatusChange?.(next);
      setTelemetryHint(enabled ? '已开启匿名使用数据分享，感谢支持！' : '已关闭分享并清空本地待发计数');
    } catch (err) {
      report(err);
    } finally {
      setTelemetryBusy(false);
    }
  };

  const handleFlushTelemetry = async () => {
    setError('');
    setTelemetryHint('');
    setTelemetryFlushBusy(true);
    try {
      const res = await api.flushTelemetry();
      setTelemetryState(res.status);
      onTelemetryStatusChange?.(res.status);
      if (res.sent) {
        setTelemetryHint('已成功发送本次匿名聚合数据');
      } else if (res.reason === 'endpoint_not_configured') {
        setTelemetryHint('当前尚未配置中转服务地址（SLUSHAY_TELEMETRY_URL），暂未发送');
      } else {
        setTelemetryHint(`本次未发送（${res.reason}），不影响本地使用`);
      }
    } catch (err) {
      report(err);
    } finally {
      setTelemetryFlushBusy(false);
    }
  };

  useEffect(() => {
    if (telemetryStatusProp) setTelemetryState(telemetryStatusProp);
  }, [telemetryStatusProp]);

  useEffect(() => {
    setError('');
    if (tab === 'ai' || tab === 'dict' || tab === 'sync') load().catch(report);
    if (tab === 'prefs' && admin) {
      api.getStorageInfo().then(setStorageInfo).catch(() => {});
      api.getTelemetryStatus().then((st) => {
        setTelemetryState(st);
        onTelemetryStatusChange?.(st);
      }).catch(() => {});
    }
  }, [dictLang, tab, admin]);

  const anyPackBusy = localPacks.some((p) => p.state === 'downloading' || p.state === 'indexing');
  useEffect(() => {
    if (tab !== 'dict' || !anyPackBusy) return;
    const id = window.setInterval(() => {
      api.listLocalDictPacks(dictLang).then(setLocalPacks).catch(() => {});
    }, 900);
    return () => window.clearInterval(id);
  }, [tab, dictLang, anyPackBusy]);

  const anyAsrModelBusy = Boolean(asrSettings?.models?.some((m) => m.state === 'downloading'));
  useEffect(() => {
    if (tab !== 'sync' || !anyAsrModelBusy) return;
    const id = window.setInterval(() => {
      api.getAsrSettings().then(setAsrSettings).catch(() => {});
    }, 900);
    return () => window.clearInterval(id);
  }, [tab, anyAsrModelBusy]);

  const formatCleanedNote = (cleaned?: AsrCleanedModel[]) => {
    if (!cleaned || !cleaned.length) return '';
    const names = cleaned.map((c) => c.id).join('、');
    const totalMb = cleaned.reduce((acc, c) => acc + (c.freed_mb || 0), 0);
    return totalMb > 0
      ? `（已自动清理旧模型 ${names}，释放 ${totalMb.toFixed(1)} MB）`
      : `（已自动清理旧模型 ${names}）`;
  };

  const handleSelectAsrModel = async (size: AsrModelSize) => {
    setError('');
    setAsrNotice('');
    setAsrBusy(true);
    try {
      const next = await api.updateAsrSettings({ model_size: size });
      setAsrSettings(next);
      setAsrNotice(`已将默认语音转写模型切换为 ${size}${formatCleanedNote(next.cleaned_models)}`);
    } finally {
      setAsrBusy(false);
    }
  };

  const handleDownloadAsrModel = async (size: AsrModelSize) => {
    setError('');
    setAsrNotice('');
    setAsrBusy(true);
    try {
      const item = await api.downloadAsrModel(size, true);
      const next = await api.getAsrSettings();
      setAsrSettings(next);
      setAsrNotice(`已开始下载 ${size} 模型，完成后将自动启用${formatCleanedNote(item.cleaned_models)}`);
    } finally {
      setAsrBusy(false);
    }
  };

  const handleCancelAsrModelDownload = async (size: AsrModelSize) => {
    setError('');
    setAsrNotice('');
    setAsrBusy(true);
    try {
      await api.cancelAsrModelDownload(size);
      const next = await api.getAsrSettings();
      setAsrSettings(next);
      setAsrNotice(`已取消下载 ${size} 模型`);
    } finally {
      setAsrBusy(false);
    }
  };

  const handleToggleAutoCleanupModels = async (enabled: boolean) => {
    setError('');
    setAsrNotice('');
    setAsrBusy(true);
    try {
      const next = await api.updateAsrSettings({ auto_cleanup_old_models: enabled });
      setAsrSettings(next);
      setAsrNotice(enabled ? '已开启切换/下载模型时自动清理旧模型文件' : '已关闭自动清理，将保留多个离线模型');
    } finally {
      setAsrBusy(false);
    }
  };

  const handleDeleteAsrModel = async (size: AsrModelSize) => {
    if (!confirm(`删除本地语音模型 ${size}？（可随时重新下载）`)) return;
    setError('');
    setAsrNotice('');
    setAsrBusy(true);
    try {
      await api.deleteAsrModel(size);
      const next = await api.getAsrSettings();
      setAsrSettings(next);
      setAsrNotice(`已删除本地模型 ${size}`);
    } finally {
      setAsrBusy(false);
    }
  };

  const handleChangeAsrProviderMode = async (mode: AsrProviderMode) => {
    setError('');
    setAsrNotice('');
    setAsrBusy(true);
    try {
      const next = await api.updateAsrSettings({ provider_mode: mode });
      setAsrSettings(next);
      setAsrNotice(
        mode === 'cloud'
          ? '已切换为优先仅使用云端转写接口'
          : mode === 'local'
            ? '已切换为仅使用本地离线模型'
            : '已切换为自动模式（有云端接口时优先云端，否则回退本地）',
      );
    } finally {
      setAsrBusy(false);
    }
  };

  const handleAddAsrProvider = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!asrName.trim() || !asrBaseUrl.trim() || !asrModelName.trim()) {
      setError('请完整填写接口名称、接口地址与模型名称');
      return;
    }
    setError('');
    setAsrNotice('');
    setAsrTestMsg('');
    setAsrBusy(true);
    try {
      await api.createProvider({
        name: asrName.trim(),
        base_url: asrBaseUrl.trim(),
        api_key: asrApiKey.trim(),
        model: asrModelName.trim(),
        service: 'asr',
        is_default: true,
      });
      setAsrApiKey('');
      await load();
      setAsrNotice('已保存云端转写接口');
    } finally {
      setAsrBusy(false);
    }
  };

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
          <button type="button" disabled={!onRepair} onClick={onRepair}
            title={onRepair ? '检查并修复当前课程的字幕和播放' : '请先打开要修复的课程'}
            className="ml-auto mr-3 text-sm cursor-pointer disabled:opacity-50 disabled:cursor-default"
            style={{ color: 'var(--accent)' }}>一键修复</button>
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
                    本地离线词典
                  </div>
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
              <div className="space-y-2.5 pb-4 border-b" style={{ borderColor: 'var(--border-subtle)' }}>
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <span className="font-medium">语音识别模型（离线高精度转写）</span>
                  {asrSettings && (
                    <span
                      className="text-[11px] px-2 py-0.5 rounded font-mono"
                      style={{ backgroundColor: 'var(--bg-subtle)', color: 'var(--text-secondary)' }}
                    >
                      {asrSettings.device === 'cuda'
                        ? `CUDA · ${asrSettings.compute_type}`
                        : `CPU ${asrSettings.cpu_count}核 · ${asrSettings.compute_type}`}
                    </span>
                  )}
                </div>
                <p className="text-xs leading-relaxed" style={{ color: 'var(--text-muted)' }}>
                  当视频无平台字幕（例如 B 站硬字幕视频）时，本地会自动用语音模型转写。内置 <code className="font-mono">base</code> 体积小但俄语等屈折语易出错，推荐按需下载 <code className="font-mono">small</code> 或 <code className="font-mono">large-v3-turbo</code>。
                </p>

                {(asrSettings?.cloud_configured || asrProviders.length > 0) && (
                  <div className="flex items-center justify-between gap-2 flex-wrap text-xs">
                    <span style={{ color: 'var(--text-secondary)' }}>转写引擎模式</span>
                    <div role="group" aria-label="转写引擎模式" className="inline-flex rounded-lg p-0.5" style={{ backgroundColor: 'var(--bg-subtle)' }}>
                      {(
                        [
                          { id: 'auto', label: '自动' },
                          { id: 'local', label: '仅本地' },
                          { id: 'cloud', label: '仅云端' },
                        ] as const
                      ).map((opt) => {
                        const active = (asrSettings?.provider_mode || 'auto') === opt.id;
                        return (
                          <button
                            key={opt.id}
                            type="button"
                            disabled={asrBusy}
                            aria-pressed={active}
                            onClick={() => handleChangeAsrProviderMode(opt.id).catch(report)}
                            className="px-2.5 py-1 rounded-md cursor-pointer disabled:opacity-50"
                            style={{
                              backgroundColor: active ? 'var(--bg-panel)' : 'transparent',
                              color: active ? 'var(--accent)' : 'var(--text-secondary)',
                              fontWeight: active ? 600 : 400,
                              boxShadow: active ? 'var(--lift)' : 'none',
                            }}
                          >
                            {opt.label}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}

                <div className="space-y-1.5">
                  {(asrSettings?.models || []).map((m) => (
                    <div
                      key={m.id}
                      className="p-2.5 rounded-lg border flex items-center justify-between gap-3"
                      style={{
                        borderColor: m.active ? 'var(--accent)' : 'var(--border-subtle)',
                        backgroundColor: m.active ? 'var(--accent-soft)' : 'var(--bg-page)',
                      }}
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="font-medium text-xs">{m.label}</span>
                          <span className="text-[11px] font-mono" style={{ color: 'var(--text-muted)' }}>
                            {m.installed && m.disk_size_mb > 0 ? `${m.disk_size_mb} MB` : `约 ${m.approx_size_mb} MB`}
                          </span>
                          {m.builtin && (
                            <span className="text-[10px] px-1.5 py-0.5 rounded" style={{ backgroundColor: 'var(--bg-subtle)', color: 'var(--text-muted)' }}>
                              内置
                            </span>
                          )}
                        </div>
                        <div className="text-[11px] mt-0.5" style={{ color: 'var(--text-secondary)' }}>
                          {m.recommended_for}
                        </div>
                        {m.state === 'downloading' && (
                          <div className="mt-1.5 space-y-0.5">
                            <div className="h-1.5 rounded-full overflow-hidden" style={{ backgroundColor: 'var(--bg-subtle)' }}>
                              <div
                                className="h-full transition-all"
                                style={{
                                  width: `${Math.max(4, Math.min(100, Math.round(m.progress || 0)))}%`,
                                  backgroundColor: 'var(--accent)',
                                }}
                              />
                            </div>
                            <div className="text-[10px]" style={{ color: 'var(--text-muted)' }}>
                              {m.message || '正在下载模型…'}
                            </div>
                          </div>
                        )}
                        {m.state === 'error' && m.message && (
                          <div className="text-[11px] mt-1" style={{ color: 'var(--danger)' }}>
                            {m.message}
                          </div>
                        )}
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        {m.active ? (
                          <span className="text-xs font-medium px-2 py-1 rounded" style={{ color: 'var(--accent)' }}>
                            当前使用
                          </span>
                        ) : m.state === 'downloading' ? (
                          <div className="flex items-center gap-1.5">
                            <span className="text-xs font-mono" style={{ color: 'var(--text-muted)' }}>
                              {Math.round(m.progress || 0)}%
                            </span>
                            <button
                              type="button"
                              disabled={asrBusy}
                              onClick={() => handleCancelAsrModelDownload(m.id).catch(report)}
                              className="px-2 py-0.5 rounded border text-[11px] cursor-pointer disabled:opacity-50"
                              style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}
                            >
                              取消
                            </button>
                          </div>
                        ) : m.installed ? (
                          <button
                            type="button"
                            disabled={asrBusy}
                            onClick={() => handleSelectAsrModel(m.id).catch(report)}
                            className="px-2.5 py-1 rounded border text-xs cursor-pointer disabled:opacity-50"
                            style={{ borderColor: 'var(--accent)', color: 'var(--accent)' }}
                          >
                            设为默认
                          </button>
                        ) : (
                          <button
                            type="button"
                            disabled={asrBusy}
                            onClick={() => handleDownloadAsrModel(m.id).catch(report)}
                            className="px-2.5 py-1 rounded text-xs text-white flex items-center gap-1 cursor-pointer disabled:opacity-50"
                            style={{ backgroundColor: 'var(--accent)' }}
                          >
                            <Download size={12} />
                            下载并启用
                          </button>
                        )}
                        {m.installed && !m.builtin && m.state !== 'downloading' && (
                          <button
                            type="button"
                            aria-label={`删除模型 ${m.id}`}
                            disabled={asrBusy}
                            onClick={() => handleDeleteAsrModel(m.id).catch(report)}
                            className="p-1 text-red-500 cursor-pointer disabled:opacity-50"
                            title="删除本地模型释放磁盘空间"
                          >
                            <Trash2 size={13} />
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>

                {asrSettings && (
                  <label className="flex items-center justify-between gap-2 pt-1 text-xs cursor-pointer" style={{ color: 'var(--text-secondary)' }}>
                    <span>新模型下载完成或切换后，自动清理旧的已下载模型（保留内置 Base，节省空间）</span>
                    <input
                      type="checkbox"
                      disabled={asrBusy}
                      checked={asrSettings.auto_cleanup_old_models ?? true}
                      onChange={(e) => handleToggleAutoCleanupModels(e.target.checked).catch(report)}
                      className="w-4 h-4 shrink-0 accent-[var(--accent)]"
                    />
                  </label>
                )}

                {asrNotice && (
                  <div className="text-xs flex items-center gap-1.5" style={{ color: 'var(--accent)' }}>
                    <CheckCircle2 size={14} />
                    {asrNotice}
                  </div>
                )}

                <details className="rounded-lg border p-2.5" style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-page)' }}>
                  <summary className="cursor-pointer text-xs font-medium flex items-center justify-between gap-2 select-none">
                    <span>云端高速转写接口（可选 · Groq / OpenAI Whisper）</span>
                    <span style={{ color: asrProviders.length > 0 ? 'var(--accent)' : 'var(--text-muted)' }}>
                      {asrProviders.length > 0 ? `已配置 ${asrProviders.length} 个` : '未配置'}
                    </span>
                  </summary>
                  <div className="mt-3 space-y-2.5">
                    {asrProviders.length > 0 && (
                      <div className="space-y-1.5">
                        {asrProviders.map((p) => (
                          <div
                            key={p.id}
                            className="p-2 rounded border flex items-center justify-between gap-2 text-xs"
                            style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-panel)' }}
                          >
                            <div className="min-w-0">
                              <div className="font-medium truncate">
                                {p.name}
                                {p.is_default ? (
                                  <span className="ml-1.5 text-[10px] px-1.5 py-0.5 rounded" style={{ backgroundColor: 'var(--accent-soft)', color: 'var(--accent)' }}>
                                    默认
                                  </span>
                                ) : null}
                              </div>
                              <div className="text-[11px] font-mono truncate" style={{ color: 'var(--text-muted)' }}>
                                {p.model} · {p.base_url}
                              </div>
                            </div>
                            <div className="flex items-center gap-1.5 shrink-0">
                              <button
                                type="button"
                                onClick={async () => {
                                  setError('');
                                  setAsrTestMsg('测试中…');
                                  try {
                                    const res = await api.testProvider(p.id);
                                    setAsrTestMsg(res.ok ? `连接正常：${String(res.sample || p.model)}` : `连接失败：${res.error || '未知错误'}`);
                                  } catch (err) {
                                    report(err);
                                    setAsrTestMsg('');
                                  }
                                }}
                                className="px-2 py-1 rounded border cursor-pointer"
                                style={{ borderColor: 'var(--border-subtle)' }}
                              >
                                测试
                              </button>
                              {!p.is_default && (
                                <button
                                  type="button"
                                  onClick={() => api.updateProvider(p.id, { is_default: true }).then(load).catch(report)}
                                  className="px-2 py-1 rounded border cursor-pointer"
                                  style={{ borderColor: 'var(--border-subtle)' }}
                                >
                                  设为默认
                                </button>
                              )}
                              <button
                                type="button"
                                aria-label={`删除转写接口 ${p.name}`}
                                onClick={async () => {
                                  if (confirm('删除该云端转写接口？')) await api.deleteProvider(p.id).then(load).catch(report);
                                }}
                                className="p-1 text-red-500 cursor-pointer"
                              >
                                <Trash2 size={13} />
                              </button>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                    {asrTestMsg && (
                      <div className="text-xs" style={{ color: asrTestMsg.startsWith('连接正常') ? 'var(--accent)' : 'var(--danger)' }}>
                        {asrTestMsg}
                      </div>
                    )}
                    <div className="flex items-center gap-1.5 flex-wrap text-[11px]">
                      <span style={{ color: 'var(--text-muted)' }}>快捷预设：</span>
                      <button
                        type="button"
                        onClick={() => {
                          setAsrName('Groq Whisper');
                          setAsrBaseUrl('https://api.groq.com/openai/v1');
                          setAsrModelName('whisper-large-v3-turbo');
                        }}
                        className="px-2 py-0.5 rounded border cursor-pointer"
                        style={{ borderColor: 'var(--border-subtle)' }}
                      >
                        Groq (whisper-large-v3-turbo)
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setAsrName('OpenAI Whisper');
                          setAsrBaseUrl('https://api.openai.com/v1');
                          setAsrModelName('whisper-1');
                        }}
                        className="px-2 py-0.5 rounded border cursor-pointer"
                        style={{ borderColor: 'var(--border-subtle)' }}
                      >
                        OpenAI (whisper-1)
                      </button>
                    </div>
                    <form onSubmit={(e) => handleAddAsrProvider(e).catch(report)} className="grid grid-cols-2 gap-2 text-xs">
                      <input
                        aria-label="转写接口名称"
                        value={asrName}
                        onChange={(e) => setAsrName(e.target.value)}
                        placeholder="接口名称（如 Groq Whisper）"
                        className="px-2.5 py-1.5 rounded border"
                        style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
                      />
                      <input
                        aria-label="转写模型"
                        value={asrModelName}
                        onChange={(e) => setAsrModelName(e.target.value)}
                        placeholder="whisper-large-v3-turbo"
                        className="px-2.5 py-1.5 rounded border font-mono"
                        style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
                      />
                      <input
                        aria-label="转写接口地址"
                        value={asrBaseUrl}
                        onChange={(e) => setAsrBaseUrl(e.target.value)}
                        placeholder="https://api.groq.com/openai/v1"
                        className="col-span-2 px-2.5 py-1.5 rounded border font-mono"
                        style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
                      />
                      <input
                        aria-label="转写 API Key"
                        type="password"
                        value={asrApiKey}
                        onChange={(e) => setAsrApiKey(e.target.value)}
                        placeholder="API Key（保存到本地数据库）"
                        className="px-2.5 py-1.5 rounded border"
                        style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
                      />
                      <button
                        type="submit"
                        disabled={asrBusy}
                        className="px-3 py-1.5 rounded text-white flex items-center justify-center gap-1 cursor-pointer disabled:opacity-50"
                        style={{ backgroundColor: 'var(--accent)' }}
                      >
                        <Plus size={13} />
                        保存云端转写接口
                      </button>
                    </form>
                  </div>
                </details>
              </div>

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

              <div
                className="space-y-2.5 pt-4 border-t"
                style={{ borderColor: 'var(--border-subtle)' }}
              >
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <span className="font-medium">
                    B 站登录凭据（可选，仅限需要登录的字幕）
                  </span>
                  <span
                    className="text-[11px] px-2 py-0.5 rounded"
                    style={{
                      backgroundColor: biliSettings?.configured ? 'var(--accent-soft)' : 'var(--bg-subtle)',
                      color: biliSettings?.configured ? 'var(--accent)' : 'var(--text-muted)',
                    }}
                  >
                    {biliSettings?.saved_in_db
                      ? `已连接 ${biliSettings.masked}`
                      : biliSettings?.using_env_fallback
                        ? `环境变量生效 ${biliSettings.masked}`
                        : '未配置'}
                  </span>
                </div>
                <BilibiliLoginPanel
                  settings={biliSettings}
                  showClear
                  onSettingsChange={setBiliSettings}
                  onReadinessChange={onReadinessChange}
                />
              </div>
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
              {admin && storageInfo?.local_mode && storageInfo.db_path && (
                <div className="pt-3 border-t space-y-2" style={{ borderColor: 'var(--border-subtle)' }}>
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <div className="flex items-center gap-1.5 font-medium">
                      <HardDrive size={14} />
                      <span>本地数据存储</span>
                    </div>
                    <button
                      type="button"
                      disabled={snapshotBusy}
                      onClick={() => void handleCreateSnapshot()}
                      className="px-3 py-1.5 rounded border text-xs cursor-pointer disabled:opacity-50"
                      style={{ borderColor: 'var(--border-subtle)' }}
                    >
                      {snapshotBusy ? '正在保存…' : '立即创建快照'}
                    </button>
                  </div>
                  <div className="text-xs space-y-1" style={{ color: 'var(--text-muted)' }}>
                    <div className="break-all">
                      数据库：<code className="select-all">{storageInfo.db_path}</code>
                    </div>
                    <div>
                      模式：
                      {storageInfo.storage_mode === 'user_data'
                        ? '用户统一数据目录（多环境共享）'
                        : storageInfo.storage_mode === 'env'
                          ? '环境变量指定（SLUSHAY_DB_PATH）'
                          : '项目目录本地文件'}
                      {' · '}
                      {storageInfo.video_count} 个视频 · {storageInfo.corpus_count} 条语料 ·{' '}
                      {(((storageInfo.db_size_bytes || 0) + (storageInfo.wal_size_bytes || 0)) / 1024 / 1024).toFixed(2)} MB
                    </div>
                  </div>
                  {storageInfo.alternate_dbs && storageInfo.alternate_dbs.filter((d) => d.missing_video_count > 0).length > 0 && (
                    <div className="space-y-1.5 pt-1">
                      {storageInfo.alternate_dbs
                        .filter((d) => d.missing_video_count > 0)
                        .map((alt) => (
                          <div
                            key={alt.path}
                            className="p-2 rounded border flex items-center justify-between gap-2 flex-wrap text-xs"
                            style={{ borderColor: 'var(--accent)', backgroundColor: 'var(--bg-subtle)' }}
                          >
                            <div className="min-w-0 flex-1">
                              <div className="font-medium">
                                检测到另一处本地库（含 {alt.missing_video_count} 个未导入视频）
                              </div>
                              <div className="break-all opacity-80">{alt.path}</div>
                            </div>
                            <button
                              type="button"
                              disabled={mergingPath !== null}
                              onClick={() => void handleMergeAlternate(alt.path)}
                              className="px-2.5 py-1 rounded border cursor-pointer disabled:opacity-50"
                              style={{ borderColor: 'var(--accent)', color: 'var(--accent)' }}
                            >
                              {mergingPath === alt.path ? '合并中…' : '安全合并'}
                            </button>
                          </div>
                        ))}
                    </div>
                  )}
                  {snapshotHint && (
                    <div className="text-xs flex items-center gap-1.5" style={{ color: 'var(--accent)' }}>
                      <CheckCircle2 size={14} />
                      <span>{snapshotHint}</span>
                    </div>
                  )}
                </div>
              )}
              {admin && telemetryState && (
                <div className="pt-3 border-t space-y-2" style={{ borderColor: 'var(--border-subtle)' }}>
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <div className="flex items-center gap-1.5 font-medium">
                      <ShieldCheck size={14} />
                      <span>匿名使用数据分享</span>
                    </div>
                    <label className="flex items-center gap-2 text-xs cursor-pointer select-none">
                      <input
                        type="checkbox"
                        checked={telemetryState.enabled}
                        disabled={telemetryBusy}
                        onChange={(e) => void handleToggleTelemetry(e.target.checked)}
                      />
                      <span>{telemetryState.enabled ? '已开启' : '已关闭（默认）'}</span>
                    </label>
                  </div>
                  <div className="text-xs leading-relaxed" style={{ color: 'var(--text-muted)' }}>
                    完全不涉及个人隐私与本地任何情况（绝不收集视频链接、标题、本地文件路径、生词笔记、字幕、用户名、IP 或设备 ID）。仅按天匿名汇总版本号、系统大类、语种/主题偏好与纯功能计数至 GitHub「用户数据反馈」私有仓库，帮助改进产品。
                  </div>
                  <div className="flex items-center gap-2 flex-wrap text-xs">
                    <button
                      type="button"
                      onClick={() => setShowTelemetryPreview((v) => !v)}
                      className="px-2.5 py-1 rounded border cursor-pointer"
                      style={{ borderColor: 'var(--border-subtle)' }}
                    >
                      {showTelemetryPreview ? '收起数据预览' : '预览待发送 JSON'}
                    </button>
                    {telemetryState.enabled && (
                      <button
                        type="button"
                        disabled={telemetryFlushBusy}
                        onClick={() => void handleFlushTelemetry()}
                        className="px-2.5 py-1 rounded border cursor-pointer disabled:opacity-50"
                        style={{ borderColor: 'var(--border-subtle)' }}
                      >
                        {telemetryFlushBusy ? '发送中…' : '立即发送一次'}
                      </button>
                    )}
                    {telemetryState.last_sent_at && (
                      <span style={{ color: 'var(--text-muted)' }}>
                        上次发送：{telemetryState.last_sent_at}
                      </span>
                    )}
                  </div>
                  {showTelemetryPreview && (
                    <pre
                      className="p-2.5 rounded border text-[11px] overflow-auto max-h-44"
                      style={{
                        borderColor: 'var(--border-subtle)',
                        backgroundColor: 'var(--bg-subtle)',
                        color: 'var(--text-secondary)',
                      }}
                    >
                      {JSON.stringify(telemetryState.preview_payload, null, 2)}
                    </pre>
                  )}
                  {telemetryHint && (
                    <div className="text-xs flex items-center gap-1.5" style={{ color: 'var(--accent)' }}>
                      <CheckCircle2 size={14} />
                      <span>{telemetryHint}</span>
                    </div>
                  )}
                </div>
              )}
              {admin && (
                <div className="pt-3 border-t space-y-2" style={{ borderColor: 'var(--border-subtle)' }}>
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <div>
                      <div className="font-medium">应用版本与更新</div>
                      <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
                        {updateStatus ? `当前 v${updateStatus.current_version}` : '正在读取版本…'}
                        {updateStatus?.state === 'ready'
                          ? ` · v${updateStatus.target_version || updateStatus.latest_version} 已就绪，待重启`
                          : (
                            <>
                              {updateStatus?.checked && !updateStatus.update_available && ' · 已是最新版本'}
                              {updateStatus?.update_available && !updateStatus.ignored
                                ? ` · 有新版本 v${updateStatus.latest_version}${
                                    updateStatus.update_kind === 'patch' && formatUpdateSize(updateStatus.asset_size)
                                      ? `（增量更新 ${formatUpdateSize(updateStatus.asset_size)}）`
                                      : ''
                                  }`
                                : ''}
                              {updateStatus?.ignored && updateStatus.update_available
                                ? ` · 已忽略 v${updateStatus.latest_version}`
                                : ''}
                            </>
                          )}
                      </div>
                    </div>
                    <div className="flex items-center gap-2 flex-wrap">
                      {updateStatus?.state === 'ready' && (
                        <button
                          type="button"
                          disabled={restartingUpdate}
                          onClick={() => void handleRestartReadyUpdate()}
                          className="px-3 py-1.5 rounded border text-xs flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
                          style={{ borderColor: 'var(--accent)', color: 'var(--accent)' }}
                        >
                          <RefreshCw size={12} />
                          {restartingUpdate ? '重启中…' : '立即重启'}
                        </button>
                      )}
                      {updateStatus?.ignored && updateStatus.update_available && (
                        <button
                          type="button"
                          disabled={checkingUpdate || importingPatch}
                          onClick={() => void handleUnignoreAndNotify()}
                          className="px-3 py-1.5 rounded border text-xs cursor-pointer disabled:opacity-50"
                          style={{ borderColor: 'var(--border-subtle)' }}
                        >
                          恢复提醒
                        </button>
                      )}
                      {updateStatus?.install_mode === 'windows_installer' && (
                        <>
                          <input
                            ref={patchInputRef}
                            type="file"
                            accept=".zip,application/zip"
                            className="hidden"
                            aria-label="选择本地增量更新包"
                            onChange={(e) => {
                              const picked = e.target.files?.[0];
                              if (picked) void handleImportLocalPatch(picked);
                            }}
                          />
                          <button
                            type="button"
                            disabled={
                              checkingUpdate ||
                              importingPatch ||
                              restartingUpdate ||
                              ['downloading', 'verifying', 'installing', 'restarting'].includes(updateStatus.state)
                            }
                            onClick={() => patchInputRef.current?.click()}
                            className="px-3 py-1.5 rounded border text-xs flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
                            style={{ borderColor: 'var(--border-subtle)' }}
                          >
                            <Upload size={12} />
                            {importingPatch ? '校验中…' : '导入离线补丁'}
                          </button>
                        </>
                      )}
                      <button
                        type="button"
                        disabled={checkingUpdate || importingPatch || restartingUpdate}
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
