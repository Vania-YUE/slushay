import { beforeEach, describe, expect, it } from 'vitest';
import type { CatalogLesson, CatalogTopic, CorpusItem, SentenceItem, VideoItem } from '../../types';
import { offlineCache } from '../offlineCache';

function makeVideo(id: number): VideoItem {
  return {
    id,
    youtube_id: `vid_${id}`,
    url: `https://example.com/${id}`,
    title: `Lesson ${id}`,
    channel: 'Channel',
    duration_ms: 60000,
    thumbnail_url: '',
    last_position_ms: 0,
    playback_rate: 1,
    subtitle_offset_ms: 0,
    lead_ms: 0,
    lag_ms: 0,
    embed_status: 'ok',
    language_code: 'ru',
    created_at: '2026-12-23T00:00:00Z',
    updated_at: '2026-12-23T00:00:00Z',
  };
}

function makeSentence(id: number, videoId: number): SentenceItem {
  return {
    id,
    video_id: videoId,
    seq_index: 0,
    start_ms: 0,
    end_ms: 2000,
    text_ru: 'Привет мир',
    text_ru_stressed: 'Приве́т мир',
    text_zh: '你好世界',
    text_en: 'Hello world',
    raw_cue_ids: [1],
    is_edited: 0,
    original_text_ru: 'Привет мир',
    original_start_ms: 0,
    original_end_ms: 2000,
    bookmarked: 0,
    note: '',
    tokens: [],
  };
}

describe('offlineCache', () => {
  beforeEach(() => {
    offlineCache.clearMemoryForTests();
  });

  it('stores and retrieves lessons, catalog snapshots, and corpus items', async () => {
    const v = makeVideo(101);
    const s = [makeSentence(1, 101)];
    await offlineCache.saveLesson(v, s);
    const loaded = await offlineCache.getLesson(101);
    expect(loaded?.video.title).toBe('Lesson 101');
    expect(loaded?.sentences).toHaveLength(1);

    const topics: CatalogTopic[] = [
      {
        id: 1,
        language_code: 'ru',
        slug: 'daily',
        name: '日常对话',
        description: '',
        icon: '',
        accent_color: '',
        sort_order: 1,
        is_active: true,
        lesson_count: 1,
      },
    ];
    const lessons: CatalogLesson[] = [];
    await offlineCache.saveCatalog('all', topics, lessons);
    const cat = await offlineCache.getCatalog('all');
    expect(cat?.topics[0].slug).toBe('daily');

    const corpus: CorpusItem[] = [
      {
        id: 1,
        language_code: 'ru',
        item_type: 'word',
        text_ru: 'привет',
        normalized: 'привет',
        lemma_id: null,
        lemma_text: 'привет',
        word_form_text: 'привет',
        meaning_zh: '你好',
        meaning_en: 'hi',
        sentence_id: null,
        sentence_text: '',
        context_before: '',
        context_after: '',
        video_id: 101,
        video_title: 'Lesson 101',
        timestamp_ms: 0,
        mastery_status: 'Learning',
        note: '',
        created_at: '2026-12-23T00:00:00Z',
        updated_at: '2026-12-23T00:00:00Z',
      },
    ];
    await offlineCache.saveCorpusItems('ru', corpus);
    const loadedCorpus = await offlineCache.getCorpusItems('ru');
    expect(loadedCorpus?.[0].text_ru).toBe('привет');
  });

  it('evicts oldest cached lessons past the 30-lesson cap', async () => {
    for (let i = 1; i <= 35; i++) {
      await offlineCache.saveLesson(makeVideo(i), [makeSentence(i, i)]);
    }
    expect(await offlineCache.getLesson(35)).not.toBeNull();
    // At most 30 lessons retained
    let found = 0;
    for (let i = 1; i <= 35; i++) {
      if (await offlineCache.getLesson(i)) found += 1;
    }
    expect(found).toBeLessThanOrEqual(30);
  });
});
