import { preferences } from '../api/session';

export interface FilmClip {
  id: string;
  filmId: string;
  filmTitle: string;
  originalTitle: string;
  director: string;
  year: number;
  shotTitle: string;
  label: string;
  group: 'world' | 'soviet';
  aspectRatio?: number;
  isNew?: boolean;
}

export const FILM_CATALOG: readonly FilmClip[] = [
  {
    id: 'breathless',
    filmId: 'breathless',
    filmTitle: '精疲力尽',
    originalTitle: 'À bout de souffle',
    director: '让-吕克·戈达尔',
    year: 1960,
    shotTitle: '车内高频跳切',
    label: 'À bout de souffle · 1960',
    group: 'world',
    aspectRatio: 480 / 356,
    isNew: true,
  },
  {
    id: 'yiyi',
    filmId: 'yiyi',
    filmTitle: '一一',
    originalTitle: 'Yi Yi',
    director: '杨德昌',
    year: 2000,
    shotTitle: '婷婷枕在婆婆膝上',
    label: 'Yi Yi · 2000',
    group: 'world',
    aspectRatio: 520 / 280,
    isNew: true,
  },
  {
    id: 'yiyi_mcdonalds',
    filmId: 'yiyi',
    filmTitle: '一一',
    originalTitle: 'Yi Yi',
    director: '杨德昌',
    year: 2000,
    shotTitle: '父子麦当劳吃汉堡',
    label: 'Yi Yi · 2000',
    group: 'world',
    aspectRatio: 520 / 264,
    isNew: true,
  },
  {
    id: 'yiyi_funeral',
    filmId: 'yiyi',
    filmTitle: '一一',
    originalTitle: 'Yi Yi',
    director: '杨德昌',
    year: 2000,
    shotTitle: '洋洋在阿婆葬礼念信',
    label: 'Yi Yi · 2000',
    group: 'world',
    aspectRatio: 520 / 280,
    isNew: true,
  },
  {
    id: 'eighthalf',
    filmId: 'eighthalf',
    filmTitle: '八部半',
    originalTitle: '8½',
    director: '费德里科·费里尼',
    year: 1963,
    shotTitle: '开场云端凌空梦境',
    label: '8½ · 1963',
    group: 'world',
    aspectRatio: 520 / 280,
    isNew: true,
  },
  {
    id: 'burning_dance',
    filmId: 'burning',
    filmTitle: '燃烧',
    originalTitle: '버닝 · Burning',
    director: '李沧东',
    year: 2018,
    shotTitle: '海美夕阳独舞',
    label: '버닝 · 2018',
    group: 'world',
    aspectRatio: 640 / 266,
    isNew: true,
  },
  {
    id: 'burning_snow',
    filmId: 'burning',
    filmTitle: '燃烧',
    originalTitle: '버닝 · Burning',
    director: '李沧东',
    year: 2018,
    shotTitle: '雪地复仇',
    label: '버닝 · 2018',
    group: 'world',
    aspectRatio: 640 / 266,
    isNew: true,
  },
  {
    id: 'burning_tears',
    filmId: 'burning',
    filmTitle: '燃烧',
    originalTitle: '버닝 · Burning',
    director: '李沧东',
    year: 2018,
    shotTitle: '餐馆非洲见闻与落泪',
    label: '버닝 · 2018',
    group: 'world',
    aspectRatio: 640 / 266,
    isNew: true,
  },
  {
    id: 'brutalist_sparks',
    filmId: 'the_brutalist',
    filmTitle: '粗野派',
    originalTitle: 'The Brutalist',
    director: '布拉迪·科贝特',
    year: 2024,
    shotTitle: '抽烟与迸发火花',
    label: 'The Brutalist · 2024',
    group: 'world',
    aspectRatio: 540 / 326,
    isNew: true,
  },
  {
    id: 'brutalist_liberty',
    filmId: 'the_brutalist',
    filmTitle: '粗野派',
    originalTitle: 'The Brutalist',
    director: '布拉迪·科贝特',
    year: 2024,
    shotTitle: '倒立的自由女神像',
    label: 'The Brutalist · 2024',
    group: 'world',
    aspectRatio: 540 / 326,
    isNew: true,
  },
  {
    id: 'brutalist_architecture',
    filmId: 'the_brutalist',
    filmTitle: '粗野派',
    originalTitle: 'The Brutalist',
    director: '布拉迪·科贝特',
    year: 2024,
    shotTitle: '建筑群混剪与剪影缓行',
    label: 'The Brutalist · 2024',
    group: 'world',
    aspectRatio: 540 / 326,
    isNew: true,
  },
  {
    id: 'paris_booth',
    filmId: 'paris_texas',
    filmTitle: '德州巴黎',
    originalTitle: 'Paris, Texas',
    director: '维姆·文德斯',
    year: 1984,
    shotTitle: '隔镜小室倾诉',
    label: 'Paris, Texas · 1984',
    group: 'world',
    aspectRatio: 540 / 324,
    isNew: true,
  },
  {
    id: 'paris_super8',
    filmId: 'paris_texas',
    filmTitle: '德州巴黎',
    originalTitle: 'Paris, Texas',
    director: '维姆·文德斯',
    year: 1984,
    shotTitle: '重温超八热恋录像',
    label: 'Paris, Texas · 1984',
    group: 'world',
    aspectRatio: 540 / 324,
    isNew: true,
  },
  {
    id: 'paris_stairs',
    filmId: 'paris_texas',
    filmTitle: '德州巴黎',
    originalTitle: 'Paris, Texas',
    director: '维姆·文德斯',
    year: 1984,
    shotTitle: '拾级走上红楼梯',
    label: 'Paris, Texas · 1984',
    group: 'world',
    aspectRatio: 544 / 306,
    isNew: true,
  },
  {
    id: 'ran_meadow',
    filmId: 'ran',
    filmTitle: '乱',
    originalTitle: '乱 · Ran',
    director: '黑泽明',
    year: 1985,
    shotTitle: '绿坡父子折箭',
    label: '乱 · 1985',
    group: 'world',
    aspectRatio: 544 / 306,
    isNew: true,
  },
  {
    id: 'ran_castle',
    filmId: 'ran',
    filmTitle: '乱',
    originalTitle: '乱 · Ran',
    director: '黑泽明',
    year: 1985,
    shotTitle: '走出火城直面大军',
    label: '乱 · 1985',
    group: 'world',
    aspectRatio: 544 / 306,
    isNew: true,
  },
  {
    id: 'ran_cavalry',
    filmId: 'ran',
    filmTitle: '乱',
    originalTitle: '乱 · Ran',
    director: '黑泽明',
    year: 1985,
    shotTitle: '雾中赤旗骑兵冲锋',
    label: '乱 · 1985',
    group: 'world',
    aspectRatio: 544 / 306,
    isNew: true,
  },
  {
    id: 'eye',
    filmId: 'movie_camera',
    filmTitle: '持摄影机的人',
    originalTitle: 'Человек с киноаппаратом',
    director: '吉加·维尔托夫',
    year: 1929,
    shotTitle: '镜头之眼',
    label: 'Человек с киноаппаратом · 1929',
    group: 'soviet',
  },
  {
    id: 'sky',
    filmId: 'earth',
    filmTitle: '土地',
    originalTitle: 'Земля',
    director: '亚历山大·杜甫仁科',
    year: 1930,
    shotTitle: '原野天光',
    label: 'Земля · 1930',
    group: 'soviet',
  },
  {
    id: 'sailors',
    filmId: 'potemkin',
    filmTitle: '战舰波将金号',
    originalTitle: 'Броненосец Потёмкин',
    director: '谢尔盖·爱森斯坦',
    year: 1925,
    shotTitle: '甲板水兵',
    label: 'Броненосец Потёмкин · 1925',
    group: 'soviet',
  },
  {
    id: 'bridge',
    filmId: 'movie_camera',
    filmTitle: '持摄影机的人',
    originalTitle: 'Человек с киноаппаратом',
    director: '吉加·维尔托夫',
    year: 1929,
    shotTitle: '铁桥构图',
    label: 'Человек с киноаппаратом · 1929',
    group: 'soviet',
  },
  {
    id: 'face',
    filmId: 'potemkin',
    filmTitle: '战舰波将金号',
    originalTitle: 'Броненосец Потёмкин',
    director: '谢尔盖·爱森斯坦',
    year: 1925,
    shotTitle: '人物特写',
    label: 'Броненосец Потёмкин · 1925',
    group: 'soviet',
  },
  {
    id: 'street',
    filmId: 'movie_camera',
    filmTitle: '持摄影机的人',
    originalTitle: 'Человек с киноаппаратом',
    director: '吉加·维尔托夫',
    year: 1929,
    shotTitle: '城市街景',
    label: 'Человек с киноаппаратом · 1929',
    group: 'soviet',
  },
  {
    id: 'field',
    filmId: 'earth',
    filmTitle: '土地',
    originalTitle: 'Земля',
    director: '亚历山大·杜甫仁科',
    year: 1930,
    shotTitle: '麦浪田野',
    label: 'Земля · 1930',
    group: 'soviet',
  },
  {
    id: 'camera',
    filmId: 'movie_camera',
    filmTitle: '持摄影机的人',
    originalTitle: 'Человек с киноаппаратом',
    director: '吉加·维尔托夫',
    year: 1929,
    shotTitle: '三脚架机位',
    label: 'Человек с киноаппаратом · 1929',
    group: 'soviet',
  },
  {
    id: 'lion',
    filmId: 'potemkin',
    filmTitle: '战舰波将金号',
    originalTitle: 'Броненосец Потёмкин',
    director: '谢尔盖·爱森斯坦',
    year: 1925,
    shotTitle: '石狮苏醒',
    label: 'Броненосец Потёмкин · 1925',
    group: 'soviet',
  },
  {
    id: 'city',
    filmId: 'movie_camera',
    filmTitle: '持摄影机的人',
    originalTitle: 'Человек с киноаппаратом',
    director: '吉加·维尔托夫',
    year: 1929,
    shotTitle: '都市节奏',
    label: 'Человек с киноаппаратом · 1929',
    group: 'soviet',
  },
  {
    id: 'steps',
    filmId: 'potemkin',
    filmTitle: '战舰波将金号',
    originalTitle: 'Броненосец Потёмкин',
    director: '谢尔盖·爱森斯坦',
    year: 1925,
    shotTitle: '敖德萨阶梯',
    label: 'Броненосец Потёмкин · 1925',
    group: 'soviet',
  },
  {
    id: 'car',
    filmId: 'movie_camera',
    filmTitle: '持摄影机的人',
    originalTitle: 'Человек с киноаппаратом',
    director: '吉加·维尔托夫',
    year: 1929,
    shotTitle: '敞篷跟拍',
    label: 'Человек с киноаппаратом · 1929',
    group: 'soviet',
  },
] as const;

export type FilmClipId = (typeof FILM_CATALOG)[number]['id'];

export const FILM_CLIP_MAP: ReadonlyMap<string, FilmClip> = new Map(
  FILM_CATALOG.map((clip) => [clip.id, clip]),
);

export const SOVIET_CLASSIC_REEL_IDS: readonly FilmClipId[] = [
  'eye',
  'sky',
  'sailors',
  'bridge',
  'face',
  'street',
  'field',
  'camera',
  'lion',
  'city',
  'steps',
  'car',
];

export const MODERNIST_TRIO_REEL_IDS: readonly FilmClipId[] = [
  'breathless',
  'yiyi',
  'eighthalf',
];

export const CURATED_WORLD_REEL_IDS: readonly FilmClipId[] = [
  'breathless',
  'yiyi',
  'eighthalf',
  'eye',
  'sky',
  'sailors',
  'bridge',
  'field',
  'steps',
];

export const DEFAULT_FILM_REEL_IDS: readonly FilmClipId[] = SOVIET_CLASSIC_REEL_IDS;

export interface FilmReelPreset {
  id: string;
  name: string;
  ids: readonly FilmClipId[];
}

export const FILM_REEL_PRESETS: readonly FilmReelPreset[] = [
  { id: 'modernist_trio', name: '新浪潮与现代经典', ids: MODERNIST_TRIO_REEL_IDS },
  { id: 'world_curated', name: '世界电影艺术精选', ids: CURATED_WORLD_REEL_IDS },
  { id: 'soviet_classic', name: '苏联蒙太奇经典', ids: SOVIET_CLASSIC_REEL_IDS },
  { id: 'all_clips', name: `全部 ${FILM_CATALOG.length} 个切片`, ids: FILM_CATALOG.map((c) => c.id) },
];

export const FILM_REEL_STORAGE_KEY = 'studio_film_reel';

export function sanitizeReelIds(ids: unknown): FilmClipId[] {
  if (!Array.isArray(ids)) return [...DEFAULT_FILM_REEL_IDS];
  const valid: FilmClipId[] = [];
  for (const raw of ids) {
    if (typeof raw !== 'string') continue;
    if (!FILM_CLIP_MAP.has(raw)) continue;
    valid.push(raw as FilmClipId);
  }
  return valid.length > 0 ? valid : [...DEFAULT_FILM_REEL_IDS];
}

export function replaceReelSlot(
  ids: readonly FilmClipId[],
  slotIndex: number,
  nextClipId: FilmClipId,
): FilmClipId[] {
  const clean = sanitizeReelIds(ids);
  if (slotIndex < 0 || slotIndex >= clean.length || !FILM_CLIP_MAP.has(nextClipId)) {
    return clean;
  }
  const updated = [...clean];
  updated[slotIndex] = nextClipId;
  return updated;
}

export function loadSavedFilmReel(): FilmClipId[] {
  try {
    const raw = preferences.getItem(FILM_REEL_STORAGE_KEY);
    if (!raw) return [...DEFAULT_FILM_REEL_IDS];
    return sanitizeReelIds(JSON.parse(raw));
  } catch {
    return [...DEFAULT_FILM_REEL_IDS];
  }
}

export function saveFilmReel(ids: readonly FilmClipId[]): FilmClipId[] {
  const clean = sanitizeReelIds(ids);
  try {
    preferences.setItem(FILM_REEL_STORAGE_KEY, JSON.stringify(clean));
  } catch {
    // Ignore storage quota errors in restricted contexts.
  }
  return clean;
}

/**
 * Repeats selected clips cleanly so a single half of the marquee track always has
 * enough frames (default >= 12) to span wide desktop viewports without exposing gaps.
 */
export function buildTrackShots(ids: readonly FilmClipId[], minFrames = 12): FilmClip[] {
  const base = sanitizeReelIds(ids)
    .map((id) => FILM_CLIP_MAP.get(id))
    .filter((clip): clip is FilmClip => Boolean(clip));
  if (base.length === 0) return [];
  const out: FilmClip[] = [];
  while (out.length < Math.max(minFrames, base.length)) {
    for (const clip of base) {
      out.push(clip);
    }
  }
  return out;
}

export function getReelPosterUrl(id: string): string {
  return new URL(`./reels/${id}.webp`, import.meta.url).href;
}

export function getReelVideoUrl(id: string): string {
  return new URL(`./reels/${id}.mp4`, import.meta.url).href;
}
