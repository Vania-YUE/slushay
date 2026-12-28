import React, { useEffect, useState } from 'react';
import {
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Download,
  KeyRound,
  Languages,
  QrCode,
  Settings,
  ShieldCheck,
  X,
} from 'lucide-react';
import { api } from '../api/client';
import { preferences } from '../api/session';
import type { LearningLanguage, SettingsTab, SystemReadinessStatus } from '../types';
import { BilibiliLoginPanel } from './BilibiliLoginPanel';
import './readiness-banner.css';

const DISMISS_KEY = 'slushay_readiness_dismissed_v1';
const COLLAPSE_KEY = 'slushay_readiness_collapsed_v1';

interface ReadinessBannerProps {
  readiness: SystemReadinessStatus | null;
  activeLanguage: LearningLanguage;
  compact?: boolean;
  onReadinessChange: (next: SystemReadinessStatus) => void;
  onOpenSettings: (tab: SettingsTab) => void;
}

export const ReadinessBanner: React.FC<ReadinessBannerProps> = ({
  readiness,
  activeLanguage,
  compact = false,
  onReadinessChange,
  onOpenSettings,
}) => {
  const [dismissed, setDismissed] = useState<boolean>(() => preferences.getItem(DISMISS_KEY) === '1');
  const [collapsed, setCollapsed] = useState<boolean>(
    () => preferences.getItem(COLLAPSE_KEY) === '1' || compact,
  );
  const [busyKey, setBusyKey] = useState<string>('');
  const [errMsg, setErrMsg] = useState('');
  const [biliGuideOpen, setBiliGuideOpen] = useState<boolean>(false);
  const [biliSuccess, setBiliSuccess] = useState('');

  const stress = readiness?.ru_stress_lexicon;
  const dabruks = readiness?.offline_dicts.dabruks;
  const openrussian = readiness?.offline_dicts.openrussian;
  const tr = readiness?.translation;
  const bili = readiness?.bilibili;

  const stressBusy = stress?.state === 'downloading' || stress?.state === 'indexing';
  const bkrsBusy = dabruks?.state === 'downloading' || dabruks?.state === 'indexing';
  const orBusy = openrussian?.state === 'downloading' || openrussian?.state === 'indexing';
  const anyBusy = Boolean(stressBusy || bkrsBusy || orBusy);

  useEffect(() => {
    if (!anyBusy) return;
    const id = window.setInterval(() => {
      api
        .getSystemReadiness()
        .then(onReadinessChange)
        .catch(() => {});
    }, 900);
    return () => window.clearInterval(id);
  }, [anyBusy, onReadinessChange]);

  if (!readiness || dismissed) return null;

  const showRuStress = !stress?.installed || stressBusy;
  const langHasZhDict = Boolean(readiness.offline_dicts.any_zh_by_lang?.[activeLanguage]);
  const showDictItem =
    activeLanguage === 'ru'
      ? !dabruks?.installed || !openrussian?.installed || bkrsBusy || orBusy
      : !langHasZhDict;
  const showTranslationItem = !tr?.has_ai_provider;
  const showBiliItem = !compact && (!bili?.configured || Boolean(biliSuccess));

  const missingCount =
    (showRuStress ? 1 : 0) +
    (showDictItem ? 1 : 0) +
    (tr?.mode === 'disabled' ? 1 : 0);

  if (!showRuStress && !showDictItem && !showTranslationItem && !showBiliItem && !anyBusy) {
    return null;
  }

  const handleToggleCollapse = () => {
    const next = !collapsed;
    setCollapsed(next);
    preferences.setItem(COLLAPSE_KEY, next ? '1' : '0');
  };

  const handleDismiss = () => {
    setDismissed(true);
    preferences.setItem(DISMISS_KEY, '1');
  };

  const handleBuildRuStress = async () => {
    setErrMsg('');
    setBusyKey('stress');
    try {
      const next = await api.buildRuStressLexicon();
      onReadinessChange(next);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : '启动重音词典构建失败');
    } finally {
      setBusyKey('');
    }
  };

  const handleDownloadDict = async (packId: string) => {
    setErrMsg('');
    setBusyKey(packId);
    try {
      await api.downloadLocalDictPack(packId);
      const next = await api.getSystemReadiness();
      onReadinessChange(next);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : '启动离线词库下载失败');
    } finally {
      setBusyKey('');
    }
  };

  const handleEnableFreeTranslate = async () => {
    setErrMsg('');
    setBusyKey('free_tr');
    try {
      const next = await api.setFreeTranslateEnabled(true);
      onReadinessChange(next);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : '启用免费翻译兜底失败');
    } finally {
      setBusyKey('');
    }
  };

  const summaryBits: string[] = [];
  if (showRuStress) summaryBits.push(stressBusy ? `重音词典 ${stress?.progress ?? 0}%` : '缺重音词典');
  if (showDictItem) {
    if (bkrsBusy) summaryBits.push(`大BKRS ${dabruks?.progress ?? 0}%`);
    else if (orBusy) summaryBits.push(`OpenRussian ${openrussian?.progress ?? 0}%`);
    else summaryBits.push('缺离线词库');
  }
  if (showTranslationItem) {
    if (tr?.mode === 'disabled') summaryBits.push('翻译未启用');
    else if (tr?.mode === 'builtin_free') summaryBits.push('免费兜底翻译');
  }
  if (showBiliItem && !bili?.configured) {
    summaryBits.push('B 站未登录');
  }

  const biliOnly = !showRuStress && !showDictItem && !showTranslationItem && showBiliItem && !anyBusy;
  const headerTitle = anyBusy
    ? '正在安装词库'
    : biliOnly
      ? 'B 站登录'
      : '本地环境';

  const recommendedPackId =
    activeLanguage === 'ru'
      ? !dabruks?.installed
        ? 'dabruks'
        : 'openrussian'
      : activeLanguage === 'en'
        ? 'ecdict'
        : 'wiktionary_es_zh';

  const recommendedPackLabel =
    recommendedPackId === 'dabruks'
      ? '下载大BKRS俄汉'
      : recommendedPackId === 'openrussian'
        ? '下载OpenRussian'
        : recommendedPackId === 'ecdict'
          ? '下载ECDICT英汉'
          : '下载西汉词库';

  if (biliOnly) {
    return (
      <section
        data-tour="readiness-banner"
        className={`readiness-strip${compact ? ' is-compact' : ''}`}
        aria-label="B 站登录状态"
      >
        <div className="readiness-head">
          <div className="readiness-head-info">
            {bili?.configured ? (
              <CheckCircle2 size={14} className="readiness-item-icon is-ok" aria-hidden="true" />
            ) : (
              <KeyRound size={14} className="readiness-item-icon" aria-hidden="true" />
            )}
            <strong className="readiness-title">B 站登录</strong>
            <span className="readiness-summary">
              {biliSuccess || (bili?.configured ? `已连接 (${bili.masked})` : '未连接 · 仅登录字幕需要')}
            </span>
          </div>
          <div className="readiness-head-actions">
            {!bili?.configured && (
              <button
                type="button"
                className="readiness-btn-primary"
                aria-expanded={biliGuideOpen}
                onClick={() => setBiliGuideOpen((v) => !v)}
              >
                <QrCode size={12} />
                {biliGuideOpen ? '收起' : '扫码登录'}
              </button>
            )}
            <button
              type="button"
              className="readiness-icon-btn"
              aria-label="关闭 B 站登录提示"
              onClick={handleDismiss}
            >
              <X size={14} />
            </button>
          </div>
        </div>

        {biliGuideOpen && !bili?.configured && (
          <div className="readiness-bili-guide">
            <BilibiliLoginPanel
              compact
              autoStartQr
              settings={
                bili
                  ? {
                      configured: bili.configured,
                      saved_in_db: bili.source === 'db',
                      using_env_fallback: bili.source === 'env',
                      source: bili.source,
                      masked: bili.masked,
                    }
                  : null
              }
              onManageInSettings={() => onOpenSettings('sync')}
              onReadinessChange={onReadinessChange}
              onConnected={(saved) => {
                setBiliGuideOpen(false);
                setBiliSuccess(`已连接 (${saved.masked})`);
              }}
            />
          </div>
        )}
      </section>
    );
  }

  return (
    <section
      data-tour="readiness-banner"
      className={`readiness-strip${compact ? ' is-compact' : ''}${collapsed ? ' is-collapsed' : ''}`}
      aria-label="本地环境状态"
    >
      <div className="readiness-head">
        <div className="readiness-head-info">
          <span className="readiness-dot" data-warn={missingCount > 0 ? 'true' : 'false'} aria-hidden="true" />
          <strong className="readiness-title">{headerTitle}</strong>
          {collapsed && summaryBits.length > 0 && (
            <span className="readiness-summary">{summaryBits.join(' · ')}</span>
          )}
        </div>
        <div className="readiness-head-actions">
          <button
            type="button"
            className="readiness-icon-btn"
            aria-expanded={!collapsed}
            aria-label={collapsed ? '展开本地环境状态' : '收起本地环境状态'}
            onClick={handleToggleCollapse}
          >
            {collapsed ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
            <span>{collapsed ? '展开' : '收起'}</span>
          </button>
          <button
            type="button"
            className="readiness-icon-btn"
            aria-label="关闭本地环境提示"
            onClick={handleDismiss}
          >
            <X size={14} />
          </button>
        </div>
      </div>

      {!collapsed && (
        <div className="readiness-body">
          {showRuStress && (
            <div className="readiness-item">
              <div className="readiness-item-text">
                <ShieldCheck size={14} className="readiness-item-icon" aria-hidden="true" />
                <span>
                  <strong>俄语重音词典</strong>：
                  {stressBusy
                    ? `${stress?.message || '构建中…'} (${stress?.progress ?? 0}%)`
                    : stress?.state === 'error'
                      ? stress.message || '构建失败，可重试'
                      : '未构建'}
                </span>
              </div>
              <div className="readiness-item-ops">
                <button
                  type="button"
                  className="readiness-btn-primary"
                  disabled={stressBusy || busyKey === 'stress'}
                  onClick={() => void handleBuildRuStress()}
                >
                  <Download size={12} />
                  {stressBusy ? `${stress?.progress ?? 0}%` : '一键构建'}
                </button>
              </div>
            </div>
          )}

          {showDictItem && (
            <div className="readiness-item">
              <div className="readiness-item-text">
                <BookOpen size={14} className="readiness-item-icon" aria-hidden="true" />
                <span>
                  <strong>离线释义词库</strong>：
                  {bkrsBusy
                    ? `大BKRS 俄汉下载/索引中 (${dabruks?.progress ?? 0}%)`
                    : orBusy
                      ? `OpenRussian 下载/索引中 (${openrussian?.progress ?? 0}%)`
                      : activeLanguage === 'ru'
                        ? [
                            !dabruks?.installed ? '未装大BKRS俄汉' : '',
                            !openrussian?.installed ? '未装OpenRussian俄英' : '',
                          ]
                            .filter(Boolean)
                            .join('、')
                        : '当前语言未装离线中文词库'}
                </span>
              </div>
              <div className="readiness-item-ops">
                <button
                  type="button"
                  className="readiness-btn-primary"
                  disabled={bkrsBusy || orBusy || busyKey === recommendedPackId}
                  onClick={() => void handleDownloadDict(recommendedPackId)}
                >
                  <Download size={12} />
                  {bkrsBusy || orBusy ? '安装中…' : recommendedPackLabel}
                </button>
                <button
                  type="button"
                  className="readiness-btn-ghost"
                  onClick={() => onOpenSettings('dict')}
                >
                  词库管理
                </button>
              </div>
            </div>
          )}

          {showBiliItem && (
            <div className="readiness-bili-block">
              <div className="readiness-item">
                <div className="readiness-item-text">
                  {bili?.configured ? (
                    <CheckCircle2 size={14} className="readiness-item-icon is-ok" aria-hidden="true" />
                  ) : (
                    <KeyRound size={14} className="readiness-item-icon" aria-hidden="true" />
                  )}
                  <span>
                    <strong>B 站登录</strong> · {biliSuccess || (bili?.configured ? `已连接 (${bili.masked})` : '未连接')}
                  </span>
                </div>
                {!bili?.configured && (
                  <div className="readiness-item-ops">
                    <button
                      type="button"
                      className="readiness-btn-primary"
                      aria-expanded={biliGuideOpen}
                      onClick={() => setBiliGuideOpen((v) => !v)}
                    >
                      <QrCode size={12} />
                      {biliGuideOpen ? '收起登录' : '扫码登录'}
                    </button>
                  </div>
                )}
              </div>

              {biliGuideOpen && !bili?.configured && (
                <div className="readiness-bili-guide">
                  <BilibiliLoginPanel
                    compact
                    autoStartQr
                    settings={
                      bili
                        ? {
                            configured: bili.configured,
                            saved_in_db: bili.source === 'db',
                            using_env_fallback: bili.source === 'env',
                            source: bili.source,
                            masked: bili.masked,
                          }
                        : null
                    }
                    onManageInSettings={() => onOpenSettings('sync')}
                    onReadinessChange={onReadinessChange}
                    onConnected={(saved) => {
                      setBiliGuideOpen(false);
                      setBiliSuccess(`已连接 B 站账号（${saved.masked}），可直接导入 B 站字幕。`);
                    }}
                  />
                </div>
              )}
            </div>
          )}

          {showTranslationItem && tr && (
            <div className="readiness-item">
              <div className="readiness-item-text">
                {tr.mode === 'builtin_free' ? (
                  <CheckCircle2 size={14} className="readiness-item-icon is-ok" aria-hidden="true" />
                ) : (
                  <Languages size={14} className="readiness-item-icon" aria-hidden="true" />
                )}
                    <span>
                      <strong>翻译引擎</strong> · {tr.mode === 'builtin_free' ? '免费兜底' : '未启用'}
                    </span>
              </div>
              <div className="readiness-item-ops">
                {tr.mode === 'disabled' && (
                  <button
                    type="button"
                    className="readiness-btn-primary"
                    disabled={busyKey === 'free_tr'}
                    onClick={() => void handleEnableFreeTranslate()}
                  >
                    一键启用免费兜底
                  </button>
                )}
                <button
                  type="button"
                  className="readiness-btn-ghost"
                  onClick={() => onOpenSettings('ai')}
                >
                  <Settings size={12} />
                  配置 API Key
                </button>
              </div>
            </div>
          )}

          {errMsg && (
            <div className="readiness-err" role="alert">
              {errMsg}
            </div>
          )}
        </div>
      )}
    </section>
  );
};
