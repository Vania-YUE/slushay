import type { LearningLanguage, SourcePlatform } from '../types';

export type CaptionEmptyPrimaryAction =
  | 'switch_language'
  | 'configure_bilibili'
  | 'paste_youtube_transcript'
  | 'retry_captions';

export interface CaptionEmptyActionsInput {
  sourcePlatform?: SourcePlatform | string | null;
  errorCode?: string | null;
  fallbackReason?: string | null;
  captionMessage?: string | null;
  detectedMismatchLang?: LearningLanguage | null;
  bilibiliConfigured: boolean;
}

export interface CaptionEmptyActionsPlan {
  isBili: boolean;
  isYouTube: boolean;
  isBlockedOrRestricted: boolean;
  biliNeedsAuth: boolean;
  primaryAction: CaptionEmptyPrimaryAction;
  biliSettingsLabel: '配置 B 站 SESSDATA' | '更新 B 站凭据';
  showBiliSettingsInStatusBar: boolean;
}

export function resolveCaptionEmptyActions(input: CaptionEmptyActionsInput): CaptionEmptyActionsPlan {
  const platform = input.sourcePlatform || '';
  const errorCode = input.errorCode || '';
  const fb = input.fallbackReason || '';
  const msg = input.captionMessage || '';

  const isBili = platform === 'bilibili';
  const isYouTube = !platform || platform === 'youtube';
  const biliNeedsAuth =
    isBili &&
    (errorCode === 'LOGIN_REQUIRED' ||
      errorCode === 'REQUEST_BLOCKED' ||
      fb.startsWith('LOGIN_REQUIRED') ||
      fb.startsWith('REQUEST_BLOCKED') ||
      msg.includes('SESSDATA'));
  const isBlockedOrRestricted =
    errorCode === 'REQUEST_BLOCKED' ||
    errorCode === 'LOGIN_REQUIRED' ||
    errorCode === 'RATE_LIMITED' ||
    fb.startsWith('REQUEST_BLOCKED') ||
    fb.startsWith('LOGIN_REQUIRED');

  const biliNoCcOrNoAsr =
    isBili &&
    !biliNeedsAuth &&
    (fb.startsWith('NO_CC_CAPTIONS') || errorCode === 'TRANSCRIPTION_UNAVAILABLE');

  let primaryAction: CaptionEmptyPrimaryAction = 'retry_captions';
  if (input.detectedMismatchLang) {
    primaryAction = 'switch_language';
  } else if (isBili && !input.bilibiliConfigured && !biliNoCcOrNoAsr) {
    primaryAction = 'configure_bilibili';
  } else if (isYouTube && isBlockedOrRestricted) {
    primaryAction = 'paste_youtube_transcript';
  }

  return {
    isBili,
    isYouTube,
    isBlockedOrRestricted,
    biliNeedsAuth,
    primaryAction,
    biliSettingsLabel: input.bilibiliConfigured ? '更新 B 站凭据' : '配置 B 站 SESSDATA',
    showBiliSettingsInStatusBar: isBili && (biliNeedsAuth || (!input.bilibiliConfigured && !biliNoCcOrNoAsr)),
  };
}

export interface AutoRetryBiliInput {
  videoId: number | null;
  sourcePlatform?: SourcePlatform | string | null;
  status: string;
  sentenceCount: number;
  pollingActive: boolean;
  starting: boolean;
  prevConfigured: boolean | null;
  currConfigured: boolean | null;
  alreadyAutoRetriedVideoId: number | null;
}

/**
 * Only auto-retry once when the user actively transitions Bilibili credentials
 * from unconfigured (false) -> configured (true) while staying on a failed/cancelled
 * empty Bilibili lesson. Never fires on initial readiness load (null -> true).
 */
export function shouldAutoRetryAfterBiliConfigured(input: AutoRetryBiliInput): boolean {
  if (!input.videoId || input.sourcePlatform !== 'bilibili') return false;
  if (input.prevConfigured !== false || input.currConfigured !== true) return false;
  if (input.alreadyAutoRetriedVideoId === input.videoId) return false;
  if (input.sentenceCount > 0 || input.pollingActive || input.starting) return false;
  return input.status === 'failed' || input.status === 'cancelled';
}
