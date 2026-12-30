import type { SourcePlatform } from '../types';
import { parseYouTubeUrl } from './youtubeUrl';

export interface ParsedMediaInput {
  ok: boolean;
  platform?: SourcePlatform;
  label?: string;
  canonicalInput?: string;
  importUrl?: string;
  reason?: string;
}

const URL_EXTRACT_RE = /https?:\/\/[^\s"'<>\]）)】]+/i;
const BILI_BV_RE = /\b(BV[0-9A-Za-z]{10})\b/;
const BILI_AV_RE = /(?:^|\/|\b)(av\d+)\b/i;
const DIRECT_EXT_RE = /\.(mp3|m4a|mp4|webm|ogg|opus|wav|flac|aac)(?:[?#]|$)/i;

export function parseMediaInput(raw: string): ParsedMediaInput {
  const text = (raw || '').trim();
  if (!text) {
    return { ok: false, reason: '请粘贴 YouTube、B站、播客或直链音视频地址' };
  }

  // A bare av + nine digits is also a syntactically valid YouTube ID.
  const avId = text.match(/^av(\d+)(?:\?p=(\d+))?$/i);
  if (avId) {
    const id = 'av' + avId[1];
    const part = avId[2];
    return {
      ok: true,
      platform: 'bilibili',
      label: `B站 · ${id}${part ? ' · P' + part : ''}`,
      canonicalInput: `https://www.bilibili.com/video/${id}${part ? '?p=' + part : ''}`,
    };
  }

  // 1. Check YouTube (including bare 11-char IDs and share text)
  const yt = parseYouTubeUrl(text);
  if (yt.ok) {
    return {
      ok: true,
      platform: 'youtube',
      label: `YouTube · ${yt.videoId}`,
      canonicalInput: yt.canonicalUrl,
      importUrl: yt.startTime ? `${yt.canonicalUrl}&t=${encodeURIComponent(yt.startTime)}` : undefined,
    };
  }
  if (yt.isYouTube) return { ok: false, platform: 'youtube', reason: yt.reason };

  // 2. Check Bilibili (BV / av / b23.tv / App share text)
  const extractedUrl = text.match(URL_EXTRACT_RE)?.[0]?.replace(/[。，、！!？?；;,.]+$/, '') || '';
  const bv = text.match(BILI_BV_RE)?.[1];
  if (bv) {
    const pMatch = text.match(/[?&]p=(\d+)/i);
    const suffix = pMatch && Number(pMatch[1]) > 1 ? ` · P${pMatch[1]}` : '';
    return {
      ok: true,
      platform: 'bilibili',
      label: `B站 · ${bv}${suffix}`,
      canonicalInput: extractedUrl || `https://www.bilibili.com/video/${bv}${pMatch ? `?p=${pMatch[1]}` : ''}`,
    };
  }
  if (/b23\.tv\//i.test(extractedUrl) || /bilibili\.com\//i.test(extractedUrl)) {
    const av = text.match(BILI_AV_RE)?.[1];
    return {
      ok: true,
      platform: 'bilibili',
      label: av ? `B站 · ${av}` : 'B站短链',
      canonicalInput: extractedUrl,
    };
  }

  // 3. Direct audio/video URL
  if (extractedUrl && DIRECT_EXT_RE.test(extractedUrl)) {
    return {
      ok: true,
      platform: 'direct',
      label: '直链音视频',
      canonicalInput: extractedUrl,
    };
  }

  // 4. Generic public HTTP(S) media / podcast page
  if (extractedUrl) {
    try {
      const u = new URL(extractedUrl);
      if (u.protocol === 'http:' || u.protocol === 'https:') {
        return {
          ok: true,
          platform: 'generic',
          label: u.hostname.replace(/^www\./, ''),
          canonicalInput: extractedUrl,
        };
      }
    } catch {
      // fall through
    }
  }

  return {
    ok: false,
    reason: '未识别到有效链接，请粘贴 YouTube、B站（BV / b23.tv）、播客或音视频链接',
  };
}
