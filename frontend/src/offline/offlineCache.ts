import type { CatalogLesson, CatalogTopic, CorpusItem, LearningLanguage, SentenceItem, VideoItem } from '../types';

const DB_NAME = 'slushay_offline_v1';
const DB_VERSION = 1;
const MAX_CACHED_LESSONS = 30;

interface CachedLessonRecord {
  videoId: number;
  video: VideoItem;
  sentences: SentenceItem[];
  savedAt: number;
}

interface CachedKVRecord<T = unknown> {
  key: string;
  value: T;
  savedAt: number;
}

// Graceful in-memory fallback when IndexedDB is unavailable (e.g. private mode / non-DOM test env)
const memLessons = new Map<number, CachedLessonRecord>();
const memKV = new Map<string, CachedKVRecord>();

function hasIndexedDB(): boolean {
  return typeof indexedDB !== 'undefined' && indexedDB !== null;
}

let dbPromise: Promise<IDBDatabase | null> | null = null;

function openDb(): Promise<IDBDatabase | null> {
  if (!hasIndexedDB()) return Promise.resolve(null);
  if (dbPromise) return dbPromise;
  dbPromise = new Promise((resolve) => {
    try {
      const req = indexedDB.open(DB_NAME, DB_VERSION);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains('lessons')) {
          const store = db.createObjectStore('lessons', { keyPath: 'videoId' });
          store.createIndex('savedAt', 'savedAt', { unique: false });
        }
        if (!db.objectStoreNames.contains('kv')) {
          db.createObjectStore('kv', { keyPath: 'key' });
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
  return dbPromise;
}

async function kvPut<T>(key: string, value: T): Promise<void> {
  const rec: CachedKVRecord<T> = { key, value, savedAt: Date.now() };
  memKV.set(key, rec);
  const db = await openDb();
  if (!db) return;
  await new Promise<void>((resolve) => {
    try {
      const tx = db.transaction('kv', 'readwrite');
      tx.objectStore('kv').put(rec);
      tx.oncomplete = () => resolve();
      tx.onerror = () => resolve();
    } catch {
      resolve();
    }
  });
}

async function kvGet<T>(key: string): Promise<T | null> {
  const db = await openDb();
  if (!db) {
    const hit = memKV.get(key);
    return hit ? (hit.value as T) : null;
  }
  return new Promise<T | null>((resolve) => {
    try {
      const tx = db.transaction('kv', 'readonly');
      const req = tx.objectStore('kv').get(key);
      req.onsuccess = () => {
        const res = req.result as CachedKVRecord<T> | undefined;
        resolve(res ? res.value : null);
      };
      req.onerror = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}

export const offlineCache = {
  async saveLesson(video: VideoItem, sentences: SentenceItem[]): Promise<void> {
    if (!video?.id || !sentences?.length) return;
    const rec: CachedLessonRecord = { videoId: video.id, video, sentences, savedAt: Date.now() };
    memLessons.set(video.id, rec);
    if (memLessons.size > MAX_CACHED_LESSONS) {
      const oldest = [...memLessons.values()].sort((a, b) => a.savedAt - b.savedAt);
      for (let i = 0; i < oldest.length - MAX_CACHED_LESSONS; i++) {
        memLessons.delete(oldest[i].videoId);
      }
    }

    const db = await openDb();
    if (!db) return;
    await new Promise<void>((resolve) => {
      try {
        const tx = db.transaction('lessons', 'readwrite');
        const store = tx.objectStore('lessons');
        store.put(rec);
        const idx = store.index('savedAt');
        const allReq = idx.getAllKeys();
        allReq.onsuccess = () => {
          const keys = allReq.result || [];
          if (keys.length > MAX_CACHED_LESSONS) {
            const excess = keys.slice(0, keys.length - MAX_CACHED_LESSONS);
            for (const k of excess) store.delete(k);
          }
        };
        tx.oncomplete = () => resolve();
        tx.onerror = () => resolve();
      } catch {
        resolve();
      }
    });
  },

  async getLesson(videoId: number): Promise<{ video: VideoItem; sentences: SentenceItem[]; savedAt: number } | null> {
    const db = await openDb();
    if (!db) {
      const hit = memLessons.get(videoId);
      return hit ? { video: hit.video, sentences: hit.sentences, savedAt: hit.savedAt } : null;
    }
    return new Promise((resolve) => {
      try {
        const tx = db.transaction('lessons', 'readonly');
        const req = tx.objectStore('lessons').get(videoId);
        req.onsuccess = () => {
          const res = req.result as CachedLessonRecord | undefined;
          resolve(res ? { video: res.video, sentences: res.sentences, savedAt: res.savedAt } : null);
        };
        req.onerror = () => resolve(null);
      } catch {
        resolve(null);
      }
    });
  },

  async saveVideos(videos: VideoItem[]): Promise<void> {
    await kvPut('videos:all', videos);
  },

  async getVideos(): Promise<VideoItem[] | null> {
    return kvGet<VideoItem[]>('videos:all');
  },

  async saveCatalog(lang: LearningLanguage | 'all', topics: CatalogTopic[], lessons: CatalogLesson[]): Promise<void> {
    await kvPut(`catalog:${lang}`, { topics, lessons });
  },

  async getCatalog(lang: LearningLanguage | 'all'): Promise<{ topics: CatalogTopic[]; lessons: CatalogLesson[] } | null> {
    return kvGet<{ topics: CatalogTopic[]; lessons: CatalogLesson[] }>(`catalog:${lang}`);
  },

  async saveCorpusItems(lang: LearningLanguage | 'all', items: CorpusItem[]): Promise<void> {
    await kvPut(`corpus:${lang}`, items);
  },

  async getCorpusItems(lang: LearningLanguage | 'all'): Promise<CorpusItem[] | null> {
    return kvGet<CorpusItem[]>(`corpus:${lang}`);
  },

  clearMemoryForTests(): void {
    memLessons.clear();
    memKV.clear();
  },
};
