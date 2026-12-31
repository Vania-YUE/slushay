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

  it('shows elapsed time without inventing installation percentages', () => {
    const feedback = computeRestartingFeedback(12000, true, 92, '1.0.14', 'patch');
    expect(feedback.progress).toBe(92);
    expect(feedback.message).toContain('已等待 12 秒');
    expect(feedback.message).not.toContain('%');
    expect(getUpdatePillLabel(makeStatus({ state: 'ready' }), false, false)).toBe('更新已就绪');
    expect(getUpdatePillLabel(makeStatus({ state: 'restarting', progress: 92 }), false, false)).toBe('正在重启…');
    expect(computeRestartingFeedback(5000, true, 92, '1.0.14', 'full').message).toContain('正在安装并重启');
  });

  it('distinguishes preparation, verified reload and retry', () => {
    expect(getUpdatePillLabel(makeStatus({ state: 'installing', progress: 90 }), false, false)).toBe('准备安装…');
    expect(getUpdatePillLabel(makeStatus({ state: 'restarting', progress: 100 }), false, false)).toBe('正在刷新…');
    expect(getUpdatePillLabel(makeStatus({ state: 'idle' }), false, false)).toBe('后台下载 v1.0.7');
    expect(getUpdatePillLabel(makeStatus({ state: 'idle' }), false, true)).toBe('后台下载');
    expect(getUpdatePillLabel(makeStatus({ state: 'error', error: 'timeout' }), false, false)).toBe('后台下载 v1.0.7');
    expect(getUpdatePillLabel(makeStatus({ install_mode: 'git_source', state: 'idle' }), false, false)).toBe('更新至 v1.0.7');
    expect(computeRestartingFeedback(0, false, 92, '1.0.14', 'patch').message).toContain('准备安装 v1.0.14');
  });

  it('formats update asset sizes cleanly for KB, MB, and invalid values', () => {
    expect(formatUpdateSize(0)).toBe('');
    expect(formatUpdateSize(-100)).toBe('');
    expect(formatUpdateSize(undefined)).toBe('');
    expect(formatUpdateSize(512 * 1024)).toBe('512 KB');
    expect(formatUpdateSize(Math.round(5.6 * 1024 * 1024))).toBe('5.6 MB');
    expect(formatUpdateSize(135 * 1024 * 1024)).toBe('135 MB');
  });

});
