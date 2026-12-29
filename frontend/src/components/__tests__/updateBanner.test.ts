import { describe, expect, it } from 'vitest';
import { computeRestartingFeedback, formatUpdateSize, getUpdatePillLabel, isUpdateVisible } from '../UpdateBanner';
import type { AppUpdateStatus } from '../../types';

function makeStatus(overrides: Partial<AppUpdateStatus> = {}): AppUpdateStatus {
  return {
    current_version: '1.0.6',
    latest_version: '1.0.7',
    update_available: true,
    ignored: false,
    ignored_version: '',
    release_name: 'Слушай v1.0.7',
    release_url: 'https://github.com/Vania-YUE/slushay/releases/tag/v1.0.7',
    release_notes: '顶部新增更新通知栏与俄语原生字幕自动识别修复',
    published_at: '2026-12-28T12:00:00Z',
    install_mode: 'windows_installer',
    variant: 'full',
    can_auto_update: true,
    asset_name: 'Slushay-Setup-1.0.7-Full.exe',
    asset_size: 120000000,
    checked: true,
    state: 'idle',
    progress: 0,
    target_version: '',
    message: '',
    error: '',
    ...overrides,
  };
}

describe('UpdateBanner & UpdateHeaderPill visibility', () => {
  it('shows when an unignored update is available', () => {
    expect(isUpdateVisible(makeStatus())).toBe(true);
  });

  it('hides when null, up-to-date, or ignored while idle', () => {
    expect(isUpdateVisible(null)).toBe(false);
    expect(isUpdateVisible(makeStatus({ update_available: false }))).toBe(false);
    expect(isUpdateVisible(makeStatus({ ignored: true, ignored_version: '1.0.7' }))).toBe(false);
  });

  it('stays visible during active download/install/restart and when done', () => {
    for (const state of ['downloading', 'verifying', 'installing', 'restarting', 'done'] as const) {
      expect(isUpdateVisible(makeStatus({ update_available: false, state }))).toBe(true);
    }
  });

  it('advances in-app silent installation progress monotonically without popping up OS wizard', () => {
    const s1 = computeRestartingFeedback(0, false, 92, '1.0.10');
    const s2 = computeRestartingFeedback(9000, false, s1.progress, '1.0.10');
    const s3 = computeRestartingFeedback(1000, true, s2.progress, '1.0.10');
    const s4 = computeRestartingFeedback(12000, true, s3.progress, '1.0.10');

    expect(s1.progress).toBe(92);
    expect(s2.progress).toBeGreaterThan(s1.progress);
    expect(s2.progress).toBeLessThanOrEqual(95);
    expect(s3.progress).toBeGreaterThanOrEqual(96);
    expect(s4.progress).toBeLessThanOrEqual(98);
    expect(s1.message).toContain('后台静默安装');
    expect(s3.message).toContain('正在安装');
    expect(s3.message).toContain('替换程序文件');
  });

  it('shows 正在安装 instead of 正在重启 in header pill during installation states', () => {
    expect(getUpdatePillLabel(makeStatus({ state: 'installing', progress: 90 }), false, false)).toBe('正在安装 90%');
    expect(getUpdatePillLabel(makeStatus({ state: 'restarting', progress: 95 }), false, false)).toBe('正在安装 95%');
    expect(getUpdatePillLabel(makeStatus({ state: 'restarting', progress: 100 }), false, false)).toBe('正在刷新…');
    expect(getUpdatePillLabel(makeStatus({ state: 'error', progress: 0, error: 'timeout' }), false, false)).toBe(
      '更新至 v1.0.7',
    );
  });

  it('formats update asset sizes cleanly for KB, MB, and invalid values', () => {
    expect(formatUpdateSize(0)).toBe('');
    expect(formatUpdateSize(-100)).toBe('');
    expect(formatUpdateSize(undefined)).toBe('');
    expect(formatUpdateSize(512 * 1024)).toBe('512 KB');
    expect(formatUpdateSize(Math.round(5.6 * 1024 * 1024))).toBe('5.6 MB');
    expect(formatUpdateSize(135 * 1024 * 1024)).toBe('135 MB');
  });

  it('uses fast incremental patch wording when updateKind is patch while keeping full wording intact', () => {
    const patchOnline = computeRestartingFeedback(0, false, 92, '1.0.13', 'patch');
    const patchOffline = computeRestartingFeedback(2000, true, patchOnline.progress, '1.0.13', 'patch');
    expect(patchOnline.progress).toBe(92);
    expect(patchOnline.message).toContain('快速应用增量更新');
    expect(patchOnline.message).toContain('v1.0.13');
    expect(patchOffline.progress).toBeGreaterThanOrEqual(96);
    expect(patchOffline.message).toContain('替换 v1.0.13 程序文件');

    const fullOnline = computeRestartingFeedback(0, false, 92, '1.0.13', 'full');
    expect(fullOnline.message).toContain('后台静默安装');
  });
});
