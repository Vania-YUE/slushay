import { describe, expect, it } from 'vitest';
import {
  resolveCaptionEmptyActions,
  shouldAutoRetryAfterBiliConfigured,
} from '../captionEmptyActions';

describe('resolveCaptionEmptyActions', () => {
  it('highlights SESSDATA setup for unconfigured Bilibili lessons', () => {
    const plan = resolveCaptionEmptyActions({
      sourcePlatform: 'bilibili',
      errorCode: 'LOGIN_REQUIRED',
      fallbackReason: 'LOGIN_REQUIRED: need SESSDATA',
      captionMessage: '需要配置 SESSDATA',
      detectedMismatchLang: null,
      bilibiliConfigured: false,
    });

    expect(plan.primaryAction).toBe('configure_bilibili');
    expect(plan.biliSettingsLabel).toBe('配置 B 站 SESSDATA');
    expect(plan.showBiliSettingsInStatusBar).toBe(true);
  });

  it('promotes retry_captions and demotes credential button once SESSDATA is configured', () => {
    const plan = resolveCaptionEmptyActions({
      sourcePlatform: 'bilibili',
      errorCode: 'VALIDATION_FAILED',
      fallbackReason: 'NO_CC_CAPTIONS: 平台未提供匹配语言的原生 CC 字幕',
      captionMessage: '字幕已取回，分句或时间轴未通过完整性检查，已保留原有学习记录。',
      detectedMismatchLang: null,
      bilibiliConfigured: true,
    });

    expect(plan.primaryAction).toBe('retry_captions');
    expect(plan.biliSettingsLabel).toBe('更新 B 站凭据');
    expect(plan.biliNeedsAuth).toBe(false);
    expect(plan.showBiliSettingsInStatusBar).toBe(false);
  });

  it('does not push SESSDATA setup when Bilibili confirmed NO_CC_CAPTIONS or Lite ASR is unavailable', () => {
    const plan = resolveCaptionEmptyActions({
      sourcePlatform: 'bilibili',
      errorCode: 'TRANSCRIPTION_UNAVAILABLE',
      fallbackReason: 'NO_CC_CAPTIONS: 平台未提供匹配语言的原生 CC 字幕',
      captionMessage: '该视频未提供匹配语言的原生 CC 字幕，且当前未启用离线语音识别',
      detectedMismatchLang: null,
      bilibiliConfigured: false,
    });

    expect(plan.primaryAction).toBe('retry_captions');
    expect(plan.biliNeedsAuth).toBe(false);
    expect(plan.showBiliSettingsInStatusBar).toBe(false);
  });

  it('still promotes retry_captions after configuring SESSDATA on cancelled or auth-failed Bilibili lessons', () => {
    const plan = resolveCaptionEmptyActions({
      sourcePlatform: 'bilibili',
      errorCode: 'LOGIN_REQUIRED',
      fallbackReason: 'LOGIN_REQUIRED: cookie required',
      captionMessage: '已取消字幕获取任务',
      detectedMismatchLang: null,
      bilibiliConfigured: true,
    });

    expect(plan.primaryAction).toBe('retry_captions');
    expect(plan.biliSettingsLabel).toBe('更新 B 站凭据');
    expect(plan.showBiliSettingsInStatusBar).toBe(true);
  });

  it('keeps language switch as top priority when language mismatch is detected', () => {
    const plan = resolveCaptionEmptyActions({
      sourcePlatform: 'bilibili',
      errorCode: 'NO_CAPTIONS',
      detectedMismatchLang: 'en',
      bilibiliConfigured: false,
    });

    expect(plan.primaryAction).toBe('switch_language');
  });

  it('preserves YouTube blocked recovery priority', () => {
    const blocked = resolveCaptionEmptyActions({
      sourcePlatform: 'youtube',
      errorCode: 'REQUEST_BLOCKED',
      detectedMismatchLang: null,
      bilibiliConfigured: false,
    });
    expect(blocked.primaryAction).toBe('paste_youtube_transcript');

    const normal = resolveCaptionEmptyActions({
      sourcePlatform: 'youtube',
      errorCode: 'NO_CAPTIONS',
      detectedMismatchLang: null,
      bilibiliConfigured: false,
    });
    expect(normal.primaryAction).toBe('retry_captions');
  });
});

describe('shouldAutoRetryAfterBiliConfigured', () => {
  const base = {
    videoId: 3,
    sourcePlatform: 'bilibili' as const,
    status: 'failed',
    sentenceCount: 0,
    pollingActive: false,
    starting: false,
    prevConfigured: false as boolean | null,
    currConfigured: true as boolean | null,
    alreadyAutoRetriedVideoId: null as number | null,
  };

  it('triggers on false -> true transition for an empty failed/cancelled Bilibili lesson', () => {
    expect(shouldAutoRetryAfterBiliConfigured(base)).toBe(true);
    expect(shouldAutoRetryAfterBiliConfigured({ ...base, status: 'cancelled' })).toBe(true);
  });

  it('never triggers on initial readiness load (null -> true) or repeat', () => {
    expect(shouldAutoRetryAfterBiliConfigured({ ...base, prevConfigured: null })).toBe(false);
    expect(shouldAutoRetryAfterBiliConfigured({ ...base, alreadyAutoRetriedVideoId: 3 })).toBe(false);
  });

  it('never triggers when sentences already exist, polling is active, or non-Bilibili', () => {
    expect(shouldAutoRetryAfterBiliConfigured({ ...base, sentenceCount: 10 })).toBe(false);
    expect(shouldAutoRetryAfterBiliConfigured({ ...base, pollingActive: true })).toBe(false);
    expect(shouldAutoRetryAfterBiliConfigured({ ...base, sourcePlatform: 'youtube' })).toBe(false);
  });
});
