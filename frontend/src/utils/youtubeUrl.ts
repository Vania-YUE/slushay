export interface ParsedYouTubeUrl {
  ok: true;
  videoId: string;
  canonicalUrl: string;
  hadExtraParams: boolean;
}

export interface InvalidYouTubeUrl {
  ok: false;
  reason: string;
}

export type YouTubeUrlParseResult = ParsedYouTubeUrl | InvalidYouTubeUrl;

const VIDEO_ID_RE = /^[A-Za-z0-9_-]{11}$/;
const EMBEDDED_URL_RE =
  /https?:\/\/\S+|(?:(?:www\.|m\.|music\.)?youtube(?:-nocookie)?\.com\/\S+|(?:www\.)?youtu\.be\/\S+)/i;

function isAllowedYouTubeHost(hostname: string): boolean {
  const host = hostname.toLowerCase();
  return (
    host === 'youtu.be' ||
    host === 'www.youtu.be' ||
    host === 'youtube.com' ||
    host === 'www.youtube-nocookie.com' ||
    host.endsWith('.youtube.com')
  );
}

/**
 * Normalize any YouTube video link (watch?v=, youtu.be, m.youtube.com, music.youtube.com,
 * shorts/, live/, embed/, v/, share text, or bare 11-char ID) into a clean canonical URL.
 */
export function parseYouTubeUrl(rawInput: string): YouTubeUrlParseResult {
  const raw = (rawInput || '').trim();
  if (!raw) {
    return { ok: false, reason: '请输入 YouTube 视频链接或 11 位视频 ID' };
  }

  const matched = raw.match(EMBEDDED_URL_RE);
  const candidate = matched
    ? matched[0].replace(/[.,);\]>"'!?，。！？】）]+$/, '')
    : raw;

  if (VIDEO_ID_RE.test(candidate)) {
    return {
      ok: true,
      videoId: candidate,
      canonicalUrl: `https://www.youtube.com/watch?v=${candidate}`,
      hadExtraParams: false,
    };
  }

  let parsed: URL;
  try {
    parsed = new URL(candidate.includes('://') ? candidate : `https://${candidate}`);
  } catch {
    return { ok: false, reason: '无法识别该链接，请粘贴标准 YouTube 视频链接或 11 位视频 ID' };
  }

  if (
    (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') ||
    !isAllowedYouTubeHost(parsed.hostname)
  ) {
    return { ok: false, reason: '仅支持 YouTube 视频链接（watch、youtu.be、shorts、live）或 11 位视频 ID' };
  }

  const vParam = parsed.searchParams.get('v');
  if (parsed.pathname === '/playlist' && !vParam) {
    return { ok: false, reason: '当前是播放列表链接，请粘贴具体单个视频的 YouTube 链接' };
  }

  let videoId = '';
  if (vParam && VIDEO_ID_RE.test(vParam)) {
    videoId = vParam;
  } else {
    const segs = parsed.pathname.split('/').filter(Boolean);
    const host = parsed.hostname.toLowerCase();
    if ((host === 'youtu.be' || host === 'www.youtu.be') && segs[0] && VIDEO_ID_RE.test(segs[0])) {
      videoId = segs[0];
    } else if (
      segs.length >= 2 &&
      ['shorts', 'live', 'embed', 'v'].includes(segs[0].toLowerCase()) &&
      VIDEO_ID_RE.test(segs[1])
    ) {
      videoId = segs[1];
    }
  }

  if (!videoId) {
    return { ok: false, reason: '未在链接中找到有效的 11 位 YouTube 视频 ID' };
  }

  const extraKeys = Array.from(parsed.searchParams.keys()).filter((k) => k !== 'v');
  const hadExtraParams =
    extraKeys.length > 0 ||
    parsed.hostname.toLowerCase() !== 'www.youtube.com' ||
    Boolean(parsed.hash);

  return {
    ok: true,
    videoId,
    canonicalUrl: `https://www.youtube.com/watch?v=${videoId}`,
    hadExtraParams,
  };
}
