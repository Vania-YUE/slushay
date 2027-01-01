from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import asdict
from time import perf_counter
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import Response

from app.db import get_conn, utc_now
from app.languages.registry import get_adapter
from app.tenancy import fetch_accessible_sentence, fetch_accessible_video, user_id
from app.schemas import (
    CaptionImportRequest,
    CaptionPreviewRequest,
    SemanticResegmentRequest,
    SentenceMergeRequest,
    SentenceSplitRequest,
    SentenceUpdate,
)
from app.services.captions import (
    CaptionParseError,
    ParsedCue,
    PreparedSentence,
    TimedWord,
    align_translation_by_interval,
    deduplicate_rolling_cues,
    is_filler_word,
    norm_match_token,
    parse_captions,
    preview_pasted_captions,
    resegment_raw_cues,
    sanitize_cues,
    strip_filler_words,
)
from app.services.russian_stress import RussianStressResolver, persist, refresh_tokens
from app.services.segmenter import (
    REAL,
    SemanticSentenceSegmenter,
    SentenceIntegrityValidator,
    match_words,
    tokens,
)
from app.services.study_rows import missing_count, reading_rows
from app.services.translation import translate_video_sentences

router = APIRouter(prefix="/api", tags=["captions"])


def _get_video_lang(conn: sqlite3.Connection, video_id: int) -> str:
    row = conn.execute("SELECT language_code FROM videos WHERE id = ?", (video_id,)).fetchone()
    return (row["language_code"] if row and row["language_code"] else "ru")


def _is_primary_track(track_lang: str, video_lang: str) -> bool:
    if track_lang in ("source", "auto"):
        return True
    if track_lang == video_lang:
        return True
    return track_lang not in ("zh", "en")


def _primary_raw_filter(video_lang: str) -> str:
    return "track_lang != 'zh'" if video_lang == "en" else "track_lang NOT IN ('zh', 'en')"


_CORE_EDGE_RE = re.compile(r"^[^\w\u0301\u0300]+|[^\w\u0301\u0300]+$")


def _core_text(raw: str) -> str:
    stripped = (raw or "").strip()
    if not norm_match_token(stripped):
        return stripped
    return _CORE_EDGE_RE.sub("", stripped)


_MAX_WORD_COALESCE = 8


def _words_fit_inside_surface(surface: str, group_words: list[TimedWord]) -> bool:
    """Verify >=2 consecutive TimedWords strictly partition a single lexical token
    surface in monotone order without crossing spaces or absorbing external punctuation.
    """
    if len(group_words) < 2:
        return False
    src0 = group_words[0].timing_source
    if any(w.timing_source != src0 for w in group_words):
        return False
    surf_norm_chars: list[tuple[str, int, int]] = []
    for i, ch in enumerate(surface):
        nc = norm_match_token(ch)
        for sub_c in nc:
            surf_norm_chars.append((sub_c, i, i + 1))
    surf_norm = "".join(c for c, _, _ in surf_norm_chars)
    if not surf_norm:
        return False
    word_norms = [norm_match_token(w.text) for w in group_words]
    if "".join(word_norms) != surf_norm:
        return False
    norm_cursor = 0
    char_cursor = 0
    surf_fold = surface.replace("’", "'")
    for w, wn in zip(group_words, word_norms):
        if wn:
            if not surf_norm.startswith(wn, norm_cursor):
                return False
            first_char_pos = surf_norm_chars[norm_cursor][1]
            if first_char_pos < char_cursor:
                return False
            norm_cursor += len(wn)
            char_cursor = surf_norm_chars[norm_cursor - 1][2]
        else:
            raw = (w.text or "").strip().replace("’", "'")
            if not raw:
                return False
            pos = surf_fold.find(raw, char_cursor)
            if pos < 0:
                return False
            char_cursor = pos + len(raw)
    return norm_cursor == len(surf_norm)


def _merge_timed_words(surface: str, group_words: list[TimedWord]) -> TimedWord:
    start_ms = group_words[0].start_ms
    end_ms = max(start_ms + 1, max(w.end_ms for w in group_words))
    avg_conf = round(sum(w.confidence for w in group_words) / len(group_words), 3)
    return TimedWord(
        text=surface,
        start_ms=start_ms,
        end_ms=end_ms,
        timing_source=group_words[0].timing_source,
        confidence=avg_conf,
    )


def _align_token_spans(adapter, text, parts, target_words):
    if not target_words or not parts:
        return None
    n_words = len(target_words)
    norms = [norm_match_token(w.text) for w in target_words]
    raws = [(w.text or "").strip() for w in target_words]
    if any(not raw for raw in raws):
        return None

    needed_norms = {k for k in norms if k}
    max_norm_len = max((len(k) for k in needed_norms), default=0)
    punct_targets = {raw for key, raw in zip(norms, raws) if not key}
    max_punct_len = max((len(p) for p in punct_targets), default=0)

    # Split into contiguous whitespace-free groups so we never merge across spaces.
    groups = []
    g_start = 0
    for i in range(1, len(parts)):
        if parts[i]["start_char"] > parts[i - 1]["end_char"]:
            groups.append((g_start, i))
            g_start = i
    groups.append((g_start, len(parts)))

    part_norms = [norm_match_token(t["surface"]) for t in parts]
    single_by_norm = defaultdict(list)
    for idx, (tok, pnorm) in enumerate(zip(parts, part_norms)):
        if pnorm and not tok["is_punctuation"]:
            single_by_norm[pnorm].append(idx)

    by_norm = defaultdict(list)
    by_punct = defaultdict(list)
    for gs, ge in groups:
        if needed_norms:
            for lo in range(gs, ge):
                if not part_norms[lo]:
                    continue
                acc_len = 0
                for hi in range(lo, ge):
                    if part_norms[hi]:
                        acc_len += len(part_norms[hi])
                        if acc_len > max_norm_len:
                            break
                        surface = text[parts[lo]["start_char"]:parts[hi]["end_char"]]
                        key = norm_match_token(surface)
                        if key in needed_norms:
                            by_norm[key].append((lo, hi, surface))
        if punct_targets:
            for lo in range(gs, ge):
                if not parts[lo]["is_punctuation"]:
                    continue
                for hi in range(lo, ge):
                    if not parts[hi]["is_punctuation"]:
                        break
                    surface = text[parts[lo]["start_char"]:parts[hi]["end_char"]]
                    if len(surface) > max_punct_len:
                        break
                    if surface in punct_targets:
                        by_punct[surface].append((lo, hi, surface))

    cores = [_core_text(raw).lower() for raw in raws]

    # Build monotone transitions from word position j -> next_j:
    # - k = 1: single TimedWord -> 1..m contiguous parts inside one whitespace-free span
    # - k >= 2: 2.._MAX_WORD_COALESCE split TimedWords -> 1 compound lexical token (e.g. It+'s -> It's, по+-русски -> по-русски)
    edges: list[list[tuple[int, int, int, str, TimedWord, int, int]]] = [[] for _ in range(n_words)]
    for j in range(n_words):
        hits = by_norm.get(norms[j]) if norms[j] else by_punct.get(raws[j])
        if hits:
            w = target_words[j]
            core_j = cores[j]
            for lo, hi, surface in hits:
                ex = 1 if surface.lower() == core_j else 0
                edges[j].append((j + 1, lo, hi, surface, w, 0, ex))
        src0 = target_words[j].timing_source
        acc_norm = norms[j]
        max_k = min(_MAX_WORD_COALESCE, n_words - j)
        for k in range(2, max_k + 1):
            w_end = target_words[j + k - 1]
            if w_end.timing_source != src0:
                break
            acc_norm += norms[j + k - 1]
            if not acc_norm:
                continue
            cand_parts = single_by_norm.get(acc_norm)
            if not cand_parts:
                continue
            grp = target_words[j : j + k]
            for p_idx in cand_parts:
                surface = parts[p_idx]["surface"]
                if _words_fit_inside_surface(surface, grp):
                    edges[j].append((j + k, p_idx, p_idx, surface, _merge_timed_words(surface, grp), k - 1, 1))

    if not edges[0]:
        return None

    lex_prefix = [0] * (len(parts) + 1)
    for i, pnorm in enumerate(part_norms):
        lex_prefix[i + 1] = lex_prefix[i] + (1 if pnorm else 0)

    # Forward DP over word cursor j in 0..n_words.
    # states[j] maps last consumed part index `hi` -> (score, backpointer)
    # where backpointer = (prev_j, prev_hi, lo, hi, surface, tw).
    # Score maximizes: (-word_merges, exact_matches, adjacent_lex, -part_merges, -lex_gaps).
    states: list[dict[int, tuple[tuple[int, int, int, int, int], tuple]]] = [
        {} for _ in range(n_words + 1)
    ]

    for next_j, lo, hi, surface, tw, w_merge, ex in edges[0]:
        sc = (-w_merge, ex, 0, -(hi - lo), 0)
        cur = states[next_j].get(hi)
        if cur is None or sc > cur[0]:
            states[next_j][hi] = (sc, (0, -1, lo, hi, surface, tw))

    for j in range(1, n_words):
        prev_map = states[j]
        if not prev_map or not edges[j]:
            continue
        prev_by_hi = sorted(prev_map.items(), key=lambda kv: kv[0])
        cur_edges = sorted(edges[j], key=lambda e: (e[1], e[2], e[0]))
        p = 0
        best_any = None  # (key_any, prev_hi)
        best_adj: dict[int, tuple[tuple[int, int, int, int, int], int]] = {}
        for next_j, lo, hi, surface, tw, w_merge, ex in cur_edges:
            while p < len(prev_by_hi) and prev_by_hi[p][0] < lo:
                prev_hi, (sc_a, _) = prev_by_hi[p]
                lex_a = lex_prefix[prev_hi + 1]
                key_any = (sc_a[0], sc_a[1], sc_a[2], sc_a[3], sc_a[4] + lex_a)
                if best_any is None or key_any > best_any[0]:
                    best_any = (key_any, prev_hi)
                if lex_a not in best_adj or sc_a > best_adj[lex_a][0]:
                    best_adj[lex_a] = (sc_a, prev_hi)
                p += 1
            lex_b = lex_prefix[lo]
            p_merge = hi - lo
            best_sc = None
            best_prev_hi = -1
            if lex_b in best_adj:
                sc_a, prev_hi = best_adj[lex_b]
                best_sc = (sc_a[0] - w_merge, sc_a[1] + ex, sc_a[2] + 1, sc_a[3] - p_merge, sc_a[4])
                best_prev_hi = prev_hi
            if best_any is not None:
                key_any, prev_hi = best_any
                sc_any = (key_any[0] - w_merge, key_any[1] + ex, key_any[2], key_any[3] - p_merge, key_any[4] - lex_b)
                if best_sc is None or sc_any > best_sc:
                    best_sc = sc_any
                    best_prev_hi = prev_hi
            if best_sc is None:
                continue
            cur = states[next_j].get(hi)
            if cur is None or best_sc > cur[0]:
                states[next_j][hi] = (best_sc, (j, best_prev_hi, lo, hi, surface, tw))

    if not states[n_words]:
        return None

    best_hi = max(states[n_words], key=lambda hi: states[n_words][hi][0])
    chosen = []
    cur_j, cur_hi = n_words, best_hi
    while cur_j > 0:
        _, (prev_j, prev_hi, lo, hi, surface, tw) = states[cur_j][cur_hi]
        chosen.append((lo, hi, surface, tw))
        cur_j, cur_hi = prev_j, prev_hi
    chosen.reverse()

    rebuilt, exact = [], {}
    cursor = 0
    for lo, hi, surface, word in chosen:
        if lo < cursor:
            return None
        rebuilt.extend(dict(t) for t in parts[cursor:lo])
        exact[len(rebuilt)] = word
        is_punct = all(parts[k]["is_punctuation"] for k in range(lo, hi + 1))
        rebuilt.append({
            **parts[lo],
            "surface": surface,
            "normalized": adapter.normalize(surface),
            "end_char": parts[hi]["end_char"],
            "is_punctuation": is_punct,
        })
        cursor = hi + 1
    rebuilt.extend(dict(t) for t in parts[cursor:])
    for idx, tok in enumerate(rebuilt):
        tok["token_index"] = idx
    return rebuilt, exact


def _align_sentence_tokens(adapter, text, words):
    parts = adapter.tokenize(text)
    if not words:
        return parts, {}, True
    lexical = [i for i, t in enumerate(parts) if not t["is_punctuation"]]
    direct = match_words([parts[i]["surface"] for i in lexical], words)
    mapping = {lexical[k]: w for k, w in direct.items()}
    real = [w for w in words if w.timing_source in REAL]
    if len(real) == sum(w.timing_source in REAL for w in mapping.values()):
        return parts, mapping, True

    # A caption/ASR offset can either cover one indivisible written unit (e.g. 7:30)
    # that the dictionary splits into several tokens, OR split a single compound token
    # (e.g. It+'s, don+'t, well+-known, по+-русски) into multiple TimedWords.
    # Reconcile monotone non-overlapping slices strictly within whitespace spans.
    # Never duplicate an offset, merge across spaces, or assign an offset to a nearby word.
    for target in (words, real) if len(words) != len(real) else (real,):
        aligned = _align_token_spans(adapter, text, parts, target)
        if aligned is not None:
            rebuilt, exact = aligned
            return rebuilt, exact, True
    return parts, mapping, False


def _timed_tokens_for_text(adapter, text, words):
    parts, mapping, _ = _align_sentence_tokens(adapter, text, words)
    return parts, mapping


def _upsert_tokens_for_sentence(
    conn: sqlite3.Connection,
    video_id: int,
    sentence_id: int,
    text: str,
    language_code: str = "ru",
    aligned_words: list[TimedWord] | None = None,
) -> list[TimedWord] | None:
    if aligned_words is None:
        aligned_words = [TimedWord(*r) for r in conn.execute(
            """SELECT surface,start_ms,end_ms,timing_source,confidence FROM token_occurrences
               WHERE sentence_id=? AND timing_source IN ('caption','aligned','asr') ORDER BY token_index""",(sentence_id,))]
    conn.execute("DELETE FROM main.token_occurrences WHERE user_id=current_user_id() AND sentence_id = ?", (sentence_id,))
    adapter = get_adapter(language_code)
    tokens, word_map, complete_real = _align_sentence_tokens(adapter, text, aligned_words)
    now = utc_now()

    resolver = RussianStressResolver(conn) if language_code == "ru" else None
    for tok_pos, tok in enumerate(tokens):
        word_form_id = None
        lemma_id = None
        if not tok["is_punctuation"] and adapter.is_target_word(tok["surface"]):
            analysis = adapter.analyze_word(tok["surface"], text, False, **({"resolver": resolver} if resolver else {}))
            primary = analysis.get("primary")
            if primary:
                lemma_str = primary["lemma"]
                pos = primary["pos"]
                row = conn.execute(
                    "SELECT id FROM lemmas WHERE language_code = ? AND lemma = ? AND pos = ?",
                    (adapter.language_code, lemma_str, pos),
                ).fetchone()
                if row:
                    lemma_id = row["id"]
                else:
                    cur = conn.execute(
                        """
                        INSERT INTO main.lemmas (language_code, lemma, normalized, pos, gender, aspect, animacy, stressed_form, gloss_zh, gloss_en, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            adapter.language_code,
                            lemma_str,
                            adapter.normalize(lemma_str),
                            pos,
                            primary.get("gender", ""),
                            primary.get("aspect", ""),
                            primary.get("animacy", ""),
                            primary.get("stressed_lemma", ""),
                            primary.get("gloss_zh", ""),
                            primary.get("gloss_en", ""),
                            now,
                            now,
                        ),
                    )
                    lemma_id = cur.lastrowid

                if lemma_id is not None:
                    wf_row = conn.execute(
                        """
                        SELECT id FROM word_forms
                        WHERE language_code = ? AND normalized = ? AND lemma_id = ? AND pos = ? AND case_tag = ? AND number_tag = ? AND tense_tag = ? AND person_tag = ?
                        """,
                        (
                            adapter.language_code,
                            tok["normalized"],
                            lemma_id,
                            pos,
                            primary.get("case", ""),
                            primary.get("number", ""),
                            primary.get("tense", ""),
                            primary.get("person", ""),
                        ),
                    ).fetchone()
                    if wf_row:
                        word_form_id = wf_row["id"]
                    else:
                        cur = conn.execute(
                            """
                            INSERT INTO main.word_forms (
                                language_code, lemma_id, surface, normalized, stressed_form, stress_confidence,
                                pos, case_tag, number_tag, gender_tag, tense_tag, person_tag,
                                aspect_tag, reflexive, morph_tags_json, candidates_json, is_ambiguous
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                adapter.language_code,
                                lemma_id,
                                tok["surface"],
                                tok["normalized"],
                                analysis.get("stressed_form", ""),
                                analysis.get("stress_confidence", "unknown"),
                                pos,
                                primary.get("case", ""),
                                primary.get("number", ""),
                                primary.get("gender", ""),
                                primary.get("tense", ""),
                                primary.get("person", ""),
                                primary.get("aspect", ""),
                                1 if primary.get("reflexive") else 0,
                                json.dumps(primary, ensure_ascii=False),
                                json.dumps(analysis.get("candidates", []), ensure_ascii=False),
                                1 if analysis.get("is_ambiguous") else 0,
                            ),
                        )
                        word_form_id = cur.lastrowid

        tw = word_map.get(tok_pos)
        token = conn.execute(
            """
            INSERT INTO main.token_occurrences (
                sentence_id, video_id, token_index, surface, normalized,
                start_char, end_char, word_form_id, lemma_id, is_punctuation,
                start_ms, end_ms, timing_source, confidence
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sentence_id,
                video_id,
                tok["token_index"],
                tok["surface"],
                tok["normalized"],
                tok["start_char"],
                tok["end_char"],
                word_form_id,
                lemma_id,
                1 if tok["is_punctuation"] else 0,
                tw.start_ms if tw else None,
                tw.end_ms if tw else None,
                tw.timing_source if tw else "",
                tw.confidence if tw else 0.0,
            ),
        )
        if resolver and word_form_id:
            persist(conn, analysis["stress_detail"], token.lastrowid)
            persist(conn, resolver.resolve_word(tok["surface"]), form_id=word_form_id)
    if not complete_real:
        return None
    return [word_map[k] for k in sorted(word_map) if word_map[k].timing_source in REAL]


def _snapshot(conn, video_id, pair=()):
    """Read original IDs before foreign keys are nulled by DELETE."""
    extra = " AND s.id IN (?,?)" if pair else ""
    args = (video_id, *pair)
    links = {}
    for entry in conn.execute(
        """SELECT c.id,c.item_type,c.sentence_id,c.note FROM corpus_items c
           JOIN sentences s ON s.id=c.sentence_id WHERE s.video_id=?""" + extra, args
    ):
        links.setdefault(entry["sentence_id"], []).append(entry)
    rows = conn.execute(
        "SELECT s.* FROM sentences s WHERE s.video_id=?" + extra + " ORDER BY start_ms,id", args
    )
    return [(s, links.get(s["id"], [])) for s in rows if
            s["id"] in links or s["note"] or s["bookmarked"] or s["text_zh"] or s["text_en"]]


def _relink(conn, video_id, saved, merged_id=None):
    """Shared cue IDs survive resegmentation. On reimport require clear temporal overlap."""
    if not saved:
        return
    video = conn.execute("SELECT title,language_code FROM videos WHERE id=?", (video_id,)).fetchone()
    lang, now = video["language_code"], utc_now()
    adapter = get_adapter(lang)
    rows = conn.execute("SELECT * FROM sentences WHERE video_id=? ORDER BY start_ms,id", (video_id,)).fetchall()
    by_cue = {}
    for row in rows:
        for cue in json.loads(row["raw_cue_ids_json"]):
            by_cue.setdefault(cue, {})[row["id"]] = row

    grouped = {}
    cursor = 0
    for old, links in saved:
        candidates = {}
        for cue in json.loads(old["raw_cue_ids_json"]):
            candidates.update(by_cue.get(cue, {}))
        start, end = old["start_ms"], old["end_ms"]
        if merged_id:
            target = merged_id
        else:
            # Walk ordered intervals instead of comparing every old and new pair.
            shared = bool(candidates)
            if not shared:
                while cursor < len(rows) and rows[cursor]["end_ms"] <= start:
                    cursor += 1
                for j in range(cursor, len(rows)):
                    r = rows[j]
                    if r["start_ms"] >= end:
                        break
                    candidates[r["id"]] = r
            best, target = -1, None
            for nid, r in candidates.items():
                overlap = min(end,r["end_ms"]) - max(start,r["start_ms"])
                union = max(end,r["end_ms"]) - min(start,r["start_ms"])
                score = max(0, overlap) / max(1, union)
                if not shared and score < 0.5:
                    continue
                if score > best:
                    best, target = score, nid
                elif score == best and not shared:
                    target = None
        if target is not None:
            grouped.setdefault(target, []).append((old,links))
        else:
            # Detached corpus entries retain their original text, timestamp and video.
            has_bookmark = any(item["item_type"] == "sentence" for item in links)
            if old["note"] and not any(item["note"] == old["note"] for item in links) or (
                old["bookmarked"] and not has_bookmark
            ):
                kind = "sentence" if old["bookmarked"] and not has_bookmark else "note"
                conn.execute(
                    """INSERT INTO main.corpus_items(language_code,item_type,text_ru,normalized,sentence_text,
                       video_id,video_title,timestamp_ms,meaning_zh,meaning_en,note,created_at,updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (lang,kind,old["text_ru"],adapter.normalize(old["text_ru"]),old["text_ru"],video_id,
                     video["title"],start,old["text_zh"],old["text_en"],old["note"],now,now),
                )

    for row in rows:
        group = grouped.get(row["id"])
        if not group:
            continue
        entries = [e for _,links in group for e in links]
        bookmarks = [e for e in entries if e["item_type"] == "sentence"]
        notes = [s["note"] for s,_ in group] + [e["note"] for e in bookmarks]
        note = "\n".join(dict.fromkeys(n for n in notes if n))
        marked = bool(bookmarks) or any(s["bookmarked"] for s,_ in group)
        text = row["text_ru"]
        # Prefer saved edits for unchanged text, otherwise use the newly aligned track.
        unchanged = " ".join(s["text_ru"] for s,_ in group) == text
        def translation(col):
            previous = " ".join(s[col] for s,_ in group if s[col])
            return (previous if unchanged else "") or row[col] or ""
        zh, en = translation("text_zh"), translation("text_en")
        conn.execute("UPDATE main.sentences SET note=?,bookmarked=?,text_zh=?,text_en=? WHERE user_id=current_user_id() AND id=?",
                     (note,marked,zh,en,row["id"]))
        for item in entries:
            conn.execute("UPDATE main.corpus_items SET sentence_id=?,sentence_text=?,timestamp_ms=? WHERE user_id=current_user_id() AND id=?",
                         (row["id"],text,row["start_ms"],item["id"]))
        if marked:
            if bookmarks:
                conn.execute(
                    """UPDATE main.corpus_items SET text_ru=?,normalized=?,note=?
                       WHERE user_id=current_user_id() AND sentence_id=? AND item_type='sentence'""",
                    (text,adapter.normalize(text),note,row["id"]),
                )
            else:
                conn.execute(
                    """INSERT INTO main.corpus_items(language_code,item_type,text_ru,normalized,sentence_text,
                       video_id,video_title,sentence_id,timestamp_ms,meaning_zh,meaning_en,note,created_at,updated_at)
                       VALUES (?,'sentence',?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (lang,text,adapter.normalize(text),text,video_id,video["title"],row["id"],
                     row["start_ms"],zh,en,note,now,now),
                )


def ingest_sentences_for_video(
    video_id: int,
    content: str,
    fmt: str = "auto",
    track_lang: str = "ru",
    replace_existing: bool = True,
    verified=None,
    bundle=None,
    semantic_segment: bool = False,
) -> dict:
    try:
        if bundle is not None:
            cues = bundle.raw_cues
            resolved_fmt = bundle.extractor_level
        elif verified:
            job, yt, cues, kind, reason, duration = verified
            resolved_fmt = "youtube_asr" if kind == "自动" else "youtube_manual"
        else:
            resolved_fmt, cues = parse_captions(content, fmt)
    except CaptionParseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    now = utc_now()
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if bundle is not None:
            if not conn.execute(
                "SELECT 1 FROM videos WHERE id=? AND caption_job=? AND youtube_id=? AND language_code IN (?, 'auto')",
                (video_id, bundle.job_id, bundle.video_id, bundle.course_lang),
            ).fetchone():
                return {}
        elif verified and not conn.execute("SELECT 1 FROM videos WHERE id=? AND caption_job=? AND youtube_id=? AND language_code IN (?, 'auto')", (video_id,job,yt,track_lang)).fetchone():
            return {}
        vid = conn.execute("SELECT id, title, channel, youtube_id, language_code FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not vid:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")
        video_lang = vid["language_code"] or "ru"
        if bundle is not None and video_lang == "auto" and bundle.course_lang in ("ru", "en", "es"):
            video_lang = bundle.course_lang
            conn.execute("UPDATE main.videos SET language_code = ? WHERE user_id=current_user_id() AND id = ?", (video_lang, video_id))
        elif bundle is None and video_lang == "auto" and track_lang in ("ru", "en", "es"):
            has_existing_primary = conn.execute(
                "SELECT 1 FROM sentences WHERE video_id = ? LIMIT 1",
                (video_id,),
            ).fetchone()
            if replace_existing or not has_existing_primary:
                video_lang = track_lang
                conn.execute("UPDATE main.videos SET language_code = ? WHERE user_id=current_user_id() AND id = ?", (video_lang, video_id))
        effective_track = video_lang if track_lang in ("source", "auto") else track_lang
        is_primary_track = _is_primary_track(track_lang, video_lang)

        if bundle is not None and getattr(bundle, "protect_edits", False) and conn.execute(
            "SELECT 1 FROM sentences WHERE video_id=? AND is_edited=1 LIMIT 1", (video_id,)
        ).fetchone():
            raise HTTPException(status_code=409, detail="检测到手动编辑，已保留当前字幕")
        if replace_existing:
            if is_primary_track:
                conn.execute(f"DELETE FROM main.raw_cues WHERE user_id=current_user_id() AND video_id = ? AND {_primary_raw_filter(video_lang)}", (video_id,))
            else:
                conn.execute("DELETE FROM main.raw_cues WHERE user_id=current_user_id() AND video_id = ? AND track_lang = ?", (video_id, effective_track))

        cue_ids: list[int] = []
        for cue in cues:
            cur = conn.execute(
                """
                INSERT INTO main.raw_cues (video_id, track_lang, cue_index, start_ms, end_ms, raw_text, source_type, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (video_id, effective_track, cue.cue_index, cue.start_ms, cue.end_ms, cue.text, resolved_fmt, now),
            )
            cue_ids.append(cur.lastrowid)

        if bundle is not None:
            aux_tracks = (("zh", bundle.aux_zh_cues),) if video_lang == "en" else (("zh", bundle.aux_zh_cues), ("en", bundle.aux_en_cues))
            for aux_lang, aux_cues in aux_tracks:
                if aux_cues:
                    conn.execute("DELETE FROM main.raw_cues WHERE user_id=current_user_id() AND video_id = ? AND track_lang = ?", (video_id, aux_lang))
                    for ac in aux_cues:
                        conn.execute(
                            """
                            INSERT INTO main.raw_cues (video_id, track_lang, cue_index, start_ms, end_ms, raw_text, source_type, created_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (video_id, aux_lang, ac.cue_index, ac.start_ms, ac.end_ms, ac.text, "youtube_manual_aux", now),
                        )

        if is_primary_track:
            if replace_existing:
                saved = _snapshot(conn, video_id)
                conn.execute("DELETE FROM main.sentences WHERE user_id=current_user_id() AND video_id = ?", (video_id,))
            created_sentences = 0
            expected_stored: list[TimedWord] = []
            if bundle is not None:
                for idx, sent in enumerate(bundle.sentences):
                    mapped_cue_ids = [cue_ids[i] for i in sent.raw_cue_indices if 0 <= i < len(cue_ids)]
                    if not mapped_cue_ids and cue_ids:
                        mapped_cue_ids = [cue_ids[min(idx, len(cue_ids) - 1)]]
                    cur = conn.execute(
                        """
                        INSERT INTO main.sentences (
                            video_id, seq_index, start_ms, end_ms, text_ru, timing_source,
                            raw_cue_ids_json, is_edited, original_text_ru, original_start_ms, original_end_ms
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                        """,
                        (
                            video_id,
                            idx,
                            sent.start_ms,
                            sent.end_ms,
                            sent.text,
                            sent.timing_source or bundle.word_timing_source,
                            json.dumps(mapped_cue_ids),
                            sent.text,
                            sent.start_ms,
                            sent.end_ms,
                        ),
                    )
                    sent_real = [w for w in sent.words if w.timing_source in REAL]
                    reconciled = _upsert_tokens_for_sentence(conn, video_id, cur.lastrowid, sent.text, video_lang, aligned_words=sent.words)
                    if (
                        reconciled is not None
                        and "".join(norm_match_token(w.text) for w in reconciled)
                        == "".join(norm_match_token(w.text) for w in sent_real)
                        and all(w.start_ms < w.end_ms for w in reconciled)
                    ):
                        expected_stored.extend(reconciled)
                    else:
                        expected_stored.extend(sent_real)
                    created_sentences += 1
            elif semantic_segment and resolved_fmt in ("youtube_transcript", "timestamped") and not verified:
                cleaned_for_seg = deduplicate_rolling_cues(sanitize_cues(cues))
                seg_sentences = SemanticSentenceSegmenter(video_lang).segment(cleaned_for_seg, strict_words=False)
                for idx, sent in enumerate(seg_sentences):
                    mapped_cue_ids = [cue_ids[i] for i in sent.raw_cue_indices if 0 <= i < len(cue_ids)]
                    if not mapped_cue_ids and cue_ids:
                        mapped_cue_ids = [cue_ids[min(idx, len(cue_ids) - 1)]]
                    cur = conn.execute(
                        """
                        INSERT INTO main.sentences (
                            video_id, seq_index, start_ms, end_ms, text_ru, timing_source,
                            raw_cue_ids_json, is_edited, original_text_ru, original_start_ms, original_end_ms,
                            segmentation_source
                        ) VALUES (?, ?, ?, ?, ?, 'estimated', ?, 0, ?, ?, ?, 'semantic')
                        """,
                        (
                            video_id,
                            idx,
                            sent.start_ms,
                            sent.end_ms,
                            sent.text,
                            json.dumps(mapped_cue_ids),
                            sent.text,
                            sent.start_ms,
                            sent.end_ms,
                        ),
                    )
                    _upsert_tokens_for_sentence(conn, video_id, cur.lastrowid, sent.text, video_lang)
                    created_sentences += 1
            else:
                ts_tag = "unaligned" if resolved_fmt == "plain" else ("estimated" if resolved_fmt in ("youtube_transcript", "timestamped") else "")
                for idx, (cue, cid) in enumerate(zip(cues, cue_ids)):
                    cur = conn.execute(
                        """
                        INSERT INTO main.sentences (
                            video_id, seq_index, start_ms, end_ms, text_ru, timing_source,
                            raw_cue_ids_json, is_edited, original_text_ru, original_start_ms, original_end_ms
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                        """,
                        (
                            video_id,
                            idx,
                            cue.start_ms,
                            cue.end_ms,
                            cue.text,
                            ts_tag,
                            json.dumps([cid]),
                            cue.text,
                            cue.start_ms,
                            cue.end_ms,
                        ),
                    )
                    _upsert_tokens_for_sentence(conn, video_id, cur.lastrowid, cue.text, video_lang)
                    created_sentences += 1

            if bundle is not None:
                originals = [w for s in bundle.sentences for w in s.words if w.timing_source in REAL]
                report = SentenceIntegrityValidator().validate(cues,bundle.sentences,originals)
                stored = [w for _,w in timed_tokens(conn,video_id)]
                hard_issues = [
                    issue for issue in (report.get("issues") or [])
                    if issue not in ("orphan conjunction", "merged dialogue", "sentence exceeds hard limit")
                ]
                if hard_issues or (replace_existing and time_signature(stored)!=time_signature(expected_stored)):
                    raise HTTPException(422,hard_issues or ["word timing mismatch on import"])
                save_raw_words(conn,video_id,expected_stored)
                conn.execute("UPDATE main.sentences SET segmentation_source='semantic' WHERE user_id=current_user_id() AND video_id=?", (video_id,))
            if replace_existing:
                _realign_secondary_tracks(conn, video_id)
                _relink(conn, video_id, saved)
            max_cue_end = max((c.end_ms for c in cues), default=0)
            sent_end_row = conn.execute(
                "SELECT COALESCE(MAX(end_ms), 0) AS max_end FROM sentences WHERE video_id = ?",
                (video_id,),
            ).fetchone()
            max_end = max(max_cue_end, int(sent_end_row["max_end"] if sent_end_row else 0))
            if bundle is not None:
                placeholder_prefix = f"({vid['youtube_id']})"
                new_title = bundle.title if (bundle.title and (not vid["title"] or placeholder_prefix in vid["title"])) else vid["title"]
                new_channel = bundle.channel or vid["channel"]
                conn.execute(
                    """
                    UPDATE main.videos
                    SET title = ?,
                        channel = ?,
                        duration_ms = CASE WHEN ? > 0 THEN MAX(COALESCE(duration_ms, 0), ?) ELSE MAX(COALESCE(duration_ms, 0), ?) END,
                        caption_state = 'ready',
                        caption_message = ?,
                        verification_level = ?,
                        word_timing_source = ?,
                        word_timing_coverage = ?,
                        pipeline_stage = 'translating_zh',
                        pipeline_progress = 74,
                        updated_at = ?
                    WHERE user_id=current_user_id() AND id = ?
                    """,
                    (
                        new_title,
                        new_channel,
                        bundle.duration_ms,
                        bundle.duration_ms,
                        max_end,
                        bundle.verification_summary,
                        bundle.verification_level,
                        bundle.word_timing_source,
                        bundle.word_timing_coverage,
                        now,
                        video_id,
                    ),
                )
            else:
                conn.execute(
                    "UPDATE main.videos SET duration_ms = MAX(COALESCE(duration_ms, 0), ?), updated_at = ? WHERE user_id=current_user_id() AND id = ?",
                    (max_end, now, video_id),
                )
                if verified:
                    conn.execute(
                        """UPDATE main.videos SET caption_state='ready',caption_message=?,caption_job='',
                           pipeline_stage='completed', pipeline_progress=100,
                           duration_ms=CASE WHEN ?>0 THEN ? ELSE MAX(COALESCE(duration_ms, 0), ?) END WHERE user_id=current_user_id() AND id=?""",
                        (reason, duration, duration, max_end, video_id),
                    )
                else:
                    if resolved_fmt == "youtube_transcript":
                        msg = f"已粘贴 YouTube 文字记录（{created_sentences} 句 · 结束时间按下一条推算）"
                        state_val = "ready"
                        timing_src = "estimated"
                    elif resolved_fmt == "plain":
                        msg = f"已导入无时间戳纯文本（{created_sentences} 句 · 精确时间同步不可用）"
                        state_val = "manual"
                        timing_src = "unaligned"
                    else:
                        msg = f"手动导入 {resolved_fmt.upper()} 字幕（{created_sentences} 句）"
                        state_val = "manual"
                        timing_src = "estimated"
                    conn.execute(
                        """
                        UPDATE main.videos
                        SET caption_state = ?,
                            caption_message = ?,
                            caption_error_code = '',
                            caption_job = '',
                            word_timing_source = ?,
                            caption_diagnostics_json = '{}',
                            pipeline_stage = 'completed',
                            pipeline_progress = 100
                        WHERE user_id=current_user_id() AND id = ?
                        """,
                        (state_val, msg, timing_src, video_id),
                    )
            dur_row = conn.execute("SELECT duration_ms FROM videos WHERE id = ?", (video_id,)).fetchone()
            final_duration_ms = int(dur_row["duration_ms"] or 0) if dur_row else max_end
            return {
                "format": resolved_fmt,
                "track_lang": effective_track,
                "is_primary": True,
                "imported_cues": len(cues),
                "sentences": created_sentences,
                "duration_ms": final_duration_ms,
                "has_timestamps": resolved_fmt != "plain",
                "inferred_end_times": resolved_fmt in ("youtube_panel", "youtube_transcript", "timestamped", "plain"),
            }

        # Secondary track alignment (zh / en) by time interval
        sent_rows = conn.execute(
            "SELECT id, start_ms, end_ms FROM sentences WHERE video_id = ? ORDER BY seq_index ASC",
            (video_id,),
        ).fetchall()
        if not sent_rows:
            raise HTTPException(status_code=400, detail="请先导入原文主字幕，再导入中文或英文辅助字幕轨道")
        aligned = align_translation_by_interval([dict(r) for r in sent_rows], cues)
        col = "text_zh" if effective_track == "zh" else "text_en"
        for sid, text in aligned.items():
            conn.execute(f"UPDATE main.sentences SET {col} = ? WHERE user_id=current_user_id() AND id = ?", (text, sid))
        aux_max_end = max((c.end_ms for c in cues), default=0)
        conn.execute(
            """UPDATE main.videos
               SET duration_ms = CASE WHEN COALESCE(duration_ms, 0) <= 0 AND ? > 0 THEN ? ELSE duration_ms END,
                   updated_at = ?
               WHERE user_id=current_user_id() AND id = ?""",
            (aux_max_end, aux_max_end, now, video_id),
        )
        dur_row = conn.execute("SELECT duration_ms FROM videos WHERE id = ?", (video_id,)).fetchone()
        return {
            "format": resolved_fmt,
            "track_lang": effective_track,
            "is_primary": False,
            "imported_cues": len(cues),
            "aligned_sentences": len(aligned),
            "duration_ms": int(dur_row["duration_ms"] or 0) if dur_row else 0,
        }


@router.post("/videos/{video_id}/captions/preview")
def preview_captions(video_id: int, payload: CaptionPreviewRequest):
    with get_conn() as conn:
        vid = conn.execute("SELECT id, language_code FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not vid:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")
        lang = vid["language_code"] or payload.language_code or "ru"
    try:
        return preview_pasted_captions(payload.content, fmt=payload.format, language_code=lang)
    except CaptionParseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/videos/{video_id}/captions/import")
def import_captions(video_id: int, payload: CaptionImportRequest, tasks: BackgroundTasks):
    res = ingest_sentences_for_video(
        video_id,
        payload.content,
        fmt=payload.format,
        track_lang=payload.track_lang,
        replace_existing=payload.replace_existing,
        semantic_segment=payload.semantic_segment,
    )
    # Only primary imports start a fill. Auxiliary uploads must not overwrite the other language.
    if res.get("sentences") and res.get("is_primary"):
        from app.services.translation import get_active_provider, is_builtin_free_translate_enabled, provider_ready
        from app.services.youtube import enqueue

        with get_conn() as conn:
            row = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
            if row and row["channel"] != "Слушай Built-in Fixture" and missing_count(conn, video_id, row["language_code"]):
                if is_builtin_free_translate_enabled() or provider_ready(get_active_provider()):
                    enqueue(conn, tasks, row, action="retranslate", force=False)
                else:
                    conn.execute(
                        """UPDATE main.videos
                           SET caption_error_code = 'FREE_TRANSLATE_DISABLED',
                               caption_message = '字幕已导入 · 未启用免费翻译兜底，请一键启用或配置翻译模型',
                               updated_at = ?
                           WHERE user_id=current_user_id() AND id = ?""",
                        (utc_now(), video_id),
                    )
    return res


@router.patch("/sentences/{sentence_id}")
def update_sentence(sentence_id: int, payload: SentenceUpdate, tasks: BackgroundTasks):
    from app.services.telemetry import record_corpus_save

    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="无更新字段")
    uid = user_id()
    with get_conn() as conn:
        row, is_owner, is_catalog = fetch_accessible_sentence(conn, sentence_id)
        if not row:
            raise HTTPException(status_code=404, detail="句子不存在")
        if any(value is None for value in updates.values()):
            raise HTTPException(422, "更新字段不能为空值")

        if (not is_owner) and is_catalog:
            if any(k not in ("bookmarked", "note") for k in updates):
                raise HTTPException(status_code=403, detail="精选课程句子正文与时间轴仅管理员可编辑")
            now = utc_now()
            existing = conn.execute(
                "SELECT bookmarked, note FROM main.user_sentence_marks WHERE user_id = ? AND sentence_id = ?",
                (uid, sentence_id),
            ).fetchone()
            new_bookmarked = (
                (1 if updates["bookmarked"] else 0)
                if "bookmarked" in updates
                else (int(existing["bookmarked"]) if existing else 0)
            )
            new_note = (
                updates["note"]
                if "note" in updates
                else (existing["note"] if existing else "")
            )
            conn.execute(
                """
                INSERT INTO main.user_sentence_marks (user_id, video_id, sentence_id, bookmarked, note, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, sentence_id) DO UPDATE SET
                    bookmarked = excluded.bookmarked,
                    note = excluded.note,
                    updated_at = excluded.updated_at
                """,
                (uid, row["video_id"], sentence_id, new_bookmarked, new_note, now),
            )
            if "bookmarked" in updates and new_bookmarked == 0:
                conn.execute(
                    """DELETE FROM main.learning_records WHERE user_id=current_user_id() AND target_type='corpus' AND target_id IN
                       (SELECT id FROM corpus_items WHERE sentence_id=? AND item_type='sentence')""",
                    (sentence_id,),
                )
                conn.execute(
                    "DELETE FROM main.corpus_items WHERE user_id=current_user_id() AND sentence_id=? AND item_type='sentence'",
                    (sentence_id,),
                )
            elif new_bookmarked:
                vid = conn.execute(
                    "SELECT title, language_code FROM main.videos WHERE id = ?",
                    (row["video_id"],),
                ).fetchone()
                lang = vid["language_code"]
                text = row["text_ru"]
                norm = get_adapter(lang).normalize(text)
                cur = conn.execute(
                    """UPDATE main.corpus_items SET text_ru=?,normalized=?,sentence_text=?,timestamp_ms=?,
                       note=CASE WHEN ? THEN ? ELSE note END, updated_at=?
                       WHERE user_id=current_user_id() AND item_type='sentence' AND sentence_id=?""",
                    (text, norm, text, row["start_ms"], "note" in updates, new_note, now, sentence_id),
                )
                if not cur.rowcount:
                    conn.execute(
                        """INSERT INTO main.corpus_items(language_code,item_type,text_ru,normalized,sentence_text,
                           video_id,video_title,sentence_id,timestamp_ms,meaning_zh,meaning_en,note,created_at,updated_at)
                           VALUES (?,'sentence',?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (
                            lang,
                            text,
                            norm,
                            text,
                            row["video_id"],
                            vid["title"],
                            sentence_id,
                            row["start_ms"],
                            row["text_zh"],
                            row["text_en"],
                            new_note,
                            now,
                            now,
                        ),
                    )
            result = {
                k: row[k]
                for k in row.keys()
                if k not in ("video_owner_id", "video_visibility", "video_language_code")
            }
            if updates.get("bookmarked") and not (existing and existing["bookmarked"]):
                tasks.add_task(record_corpus_save, "sentence", lang)
            result["bookmarked"] = new_bookmarked
            result["note"] = new_note
            return result

        if updates.get("start_ms", row["start_ms"]) < 0 or updates.get("end_ms", row["end_ms"]) <= updates.get("start_ms", row["start_ms"]):
            raise HTTPException(422, "结束时间应晚于开始时间")
        if "bookmarked" in updates:
            updates["bookmarked"] = 1 if updates["bookmarked"] else 0
        if any(k in updates for k in ("text_ru", "start_ms", "end_ms", "text_zh", "text_en")):
            updates["is_edited"] = 1
        cols = ", ".join(f"{k} = ?" for k in updates)
        conn.execute(f"UPDATE main.sentences SET {cols} WHERE user_id=current_user_id() AND id = ?", list(updates.values()) + [sentence_id])
        if "text_ru" in updates:
            _upsert_tokens_for_sentence(conn, row["video_id"], sentence_id, updates["text_ru"], _get_video_lang(conn, row["video_id"]))
        updated = conn.execute("SELECT * FROM sentences WHERE id = ?", (sentence_id,)).fetchone()
        # Bookmark and its corpus entry are one transaction.
        now = utc_now()
        if updates.get("bookmarked") == 0:
            conn.execute("""DELETE FROM main.learning_records WHERE user_id=current_user_id() AND target_type='corpus' AND target_id IN
                         (SELECT id FROM corpus_items WHERE sentence_id=? AND item_type='sentence')""",(sentence_id,))
            conn.execute("DELETE FROM main.corpus_items WHERE user_id=current_user_id() AND sentence_id=? AND item_type='sentence'", (sentence_id,))
        elif updated["bookmarked"]:
            vid = conn.execute("SELECT title,language_code FROM videos WHERE id=?", (updated["video_id"],)).fetchone()
            lang = vid["language_code"]
            text = updated["text_ru"]
            norm = get_adapter(lang).normalize(text)
            cur = conn.execute("""UPDATE main.corpus_items SET text_ru=?,normalized=?,sentence_text=?,timestamp_ms=?,
                note=CASE WHEN ? THEN ? ELSE note END, updated_at=? WHERE user_id=current_user_id() AND item_type='sentence' AND sentence_id=?""",
                (text,norm,text,updated["start_ms"],"note" in updates,updated["note"],now,sentence_id))
            if not cur.rowcount:
                conn.execute("""INSERT INTO main.corpus_items(language_code,item_type,text_ru,normalized,sentence_text,
                    video_id,video_title,sentence_id,timestamp_ms,meaning_zh,meaning_en,note,created_at,updated_at)
                    VALUES (?,'sentence',?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (lang,text,norm,text,updated["video_id"],vid["title"],sentence_id,updated["start_ms"],
                     updated["text_zh"],updated["text_en"],updated["note"],now,now))
        if updates.get("bookmarked") and not row["bookmarked"]:
            tasks.add_task(record_corpus_save, "sentence", lang)
    return dict(updated)


@router.post("/sentences/{sentence_id}/restore")
def restore_sentence(sentence_id: int):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM sentences WHERE id = ?", (sentence_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="句子不存在")
        conn.execute(
            """
            UPDATE main.sentences
            SET text_ru = original_text_ru, start_ms = original_start_ms, end_ms = original_end_ms, is_edited = 0
            WHERE user_id=current_user_id() AND id = ?
            """,
            (sentence_id,),
        )
        _upsert_tokens_for_sentence(conn, row["video_id"], sentence_id, row["original_text_ru"], _get_video_lang(conn, row["video_id"]),
            raw_words([r for r in raw_rows(conn,row["video_id"]) if r["id"] in json.loads(row["raw_cue_ids_json"])]) or None)
        updated = conn.execute("SELECT * FROM sentences WHERE id = ?", (sentence_id,)).fetchone()
    return dict(updated)


@router.post("/sentences/{sentence_id}/merge")
def merge_sentences(sentence_id: int, payload: SentenceMergeRequest):
    with get_conn() as conn:
        first = conn.execute("SELECT * FROM sentences WHERE id = ?", (sentence_id,)).fetchone()
        second = conn.execute("SELECT * FROM sentences WHERE id = ?", (payload.next_sentence_id,)).fetchone()
        if not first or not second or first["video_id"] != second["video_id"]:
            raise HTTPException(status_code=404, detail="待合并句子不存在或不属于同一视频")

        if second["seq_index"] != first["seq_index"] + 1:
            raise HTTPException(422, "只能合并相邻的下一句")
        saved = _snapshot(conn, first["video_id"], (sentence_id, payload.next_sentence_id))
        merged_words = [w for sid,w in timed_tokens(conn,first["video_id"]) if sid in (sentence_id,payload.next_sentence_id)]
        merged_ru = f"{first['text_ru']} {second['text_ru']}".strip()
        merged_zh = f"{first['text_zh']} {second['text_zh']}".strip()
        merged_en = f"{first['text_en']} {second['text_en']}".strip()
        cues_a = json.loads(first["raw_cue_ids_json"] or "[]")
        cues_b = json.loads(second["raw_cue_ids_json"] or "[]")
        merged_cues = list(dict.fromkeys(cues_a + cues_b))

        conn.execute(
            """
            UPDATE main.sentences
            SET text_ru = ?, text_zh = ?, text_en = ?,
                start_ms = MIN(start_ms, ?), end_ms = MAX(end_ms, ?),
                raw_cue_ids_json = ?, is_edited = 1
            WHERE user_id=current_user_id() AND id = ?
            """,
            (merged_ru, merged_zh, merged_en, second["start_ms"], second["end_ms"], json.dumps(merged_cues), sentence_id),
        )
        conn.execute("DELETE FROM main.sentences WHERE user_id=current_user_id() AND id = ?", (payload.next_sentence_id,))
        _upsert_tokens_for_sentence(conn, first["video_id"], sentence_id, merged_ru, _get_video_lang(conn, first["video_id"]),merged_words)
        _relink(conn, first["video_id"], saved, sentence_id)
        # Reindex seq_index
        rows = conn.execute("SELECT id FROM sentences WHERE video_id = ? ORDER BY seq_index ASC, id ASC", (first["video_id"],)).fetchall()
        for idx, r in enumerate(rows):
            conn.execute("UPDATE main.sentences SET seq_index = ? WHERE user_id=current_user_id() AND id = ?", (idx, r["id"]))
    return {"merged_id": sentence_id}


@router.post("/sentences/{sentence_id}/split")
def split_sentence(sentence_id: int, payload: SentenceSplitRequest):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM sentences WHERE id = ?", (sentence_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="句子不存在")
        text = row["text_ru"]
        if payload.split_index >= len(text):
            raise HTTPException(status_code=400, detail="拆分位置超出句子长度")
        part1 = text[: payload.split_index].strip()
        part2 = text[payload.split_index :].strip()
        if not part1 or not part2:
            raise HTTPException(status_code=400, detail="拆分后的两段文本均不能为空")

        original_words = [w for sid,w in timed_tokens(conn,row["video_id"]) if sid==sentence_id]
        ratio = len(part1) / max(1, len(part1) + len(part2))
        mid_ms = row["start_ms"] + int((row["end_ms"] - row["start_ms"]) * ratio)

        v_lang = _get_video_lang(conn, row["video_id"])
        adapter = get_adapter(v_lang)
        halves = [[t["surface"] for t in adapter.tokenize(part) if not t["is_punctuation"]] for part in (part1,part2)]
        matches = match_words(halves[0]+halves[1],original_words)
        left = [w for i,w in matches.items() if i<len(halves[0])]
        right = [w for i,w in matches.items() if i>=len(halves[0])]
        if left and right and row["start_ms"]<right[0].start_ms<row["end_ms"]:
            mid_ms = right[0].start_ms
        conn.execute(
            "UPDATE main.sentences SET text_ru = ?, end_ms = ?, is_edited = 1 WHERE user_id=current_user_id() AND id = ?",
            (part1, mid_ms, sentence_id),
        )
        _upsert_tokens_for_sentence(conn, row["video_id"], sentence_id, part1, v_lang,left)

        cur = conn.execute(
            """
            INSERT INTO main.sentences (
                video_id, seq_index, start_ms, end_ms, text_ru,
                raw_cue_ids_json, is_edited, original_text_ru, original_start_ms, original_end_ms
            ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
            """,
            (
                row["video_id"],
                row["seq_index"] + 1,
                mid_ms,
                row["end_ms"],
                part2,
                row["raw_cue_ids_json"],
                part2,
                mid_ms,
                row["end_ms"],
            ),
        )
        new_id = cur.lastrowid
        _upsert_tokens_for_sentence(conn, row["video_id"], new_id, part2, v_lang,right)

        rows = conn.execute(
            "SELECT id FROM sentences WHERE video_id = ? ORDER BY start_ms ASC, id ASC",
            (row["video_id"],),
        ).fetchall()
        for idx, r in enumerate(rows):
            conn.execute("UPDATE main.sentences SET seq_index = ? WHERE user_id=current_user_id() AND id = ?", (idx, r["id"]))
    return {"first_id": sentence_id, "second_id": new_id}


def _realign_secondary_tracks(conn: sqlite3.Connection, video_id: int) -> None:
    sent_rows = [
        dict(r)
        for r in conn.execute(
            "SELECT id, start_ms, end_ms FROM sentences WHERE video_id = ? ORDER BY seq_index ASC",
            (video_id,),
        ).fetchall()
    ]
    if not sent_rows:
        return
    v_lang = _get_video_lang(conn, video_id)
    secondary_cols = (("zh", "text_zh"),) if v_lang == "en" else (("zh", "text_zh"), ("en", "text_en"))
    for lang, col in secondary_cols:
        raw_rows = conn.execute(
            "SELECT cue_index, start_ms, end_ms, raw_text FROM raw_cues WHERE video_id = ? AND track_lang = ? ORDER BY cue_index ASC",
            (video_id, lang),
        ).fetchall()
        if not raw_rows:
            continue
        cues = [
            ParsedCue(
                cue_index=r["cue_index"],
                start_ms=r["start_ms"],
                end_ms=r["end_ms"],
                text=r["raw_text"],
            )
            for r in raw_rows
        ]
        aligned = align_translation_by_interval(sent_rows, cues)
        for sid, text in aligned.items():
            conn.execute(f"UPDATE main.sentences SET {col} = ? WHERE user_id=current_user_id() AND id = ?", (text, sid))


@router.post("/videos/{video_id}/reanalyze")
def reanalyze_video_tokens(video_id: int):
    with get_conn() as conn:
        vid = conn.execute("SELECT id, language_code FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not vid:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")
        v_lang = vid["language_code"] or "ru"
        rows = conn.execute("SELECT id, text_ru FROM sentences WHERE video_id = ? ORDER BY seq_index ASC", (video_id,)).fetchall()
        for r in rows:
            _upsert_tokens_for_sentence(conn, video_id, r["id"], r["text_ru"], v_lang)
        conn.execute("UPDATE main.videos SET updated_at = ? WHERE user_id=current_user_id() AND id = ?", (utc_now(), video_id))
    return {"reanalyzed_sentences": len(rows)}


@router.post("/videos/{video_id}/resegment")
def resegment_video(video_id: int):
    with get_conn() as conn:
        vid = conn.execute("SELECT id, language_code FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not vid:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")
        v_lang = vid["language_code"] or "ru"
        raw_ru = [
            dict(r)
            for r in conn.execute(
                f"SELECT id, cue_index, start_ms, end_ms, raw_text, words_json FROM raw_cues WHERE video_id = ? AND {_primary_raw_filter(v_lang)} ORDER BY cue_index ASC",
                (video_id,),
            ).fetchall()
        ]
        if not raw_ru:
            raise HTTPException(status_code=400, detail="没有可用的原始主字幕 (RawCue)")

        segments = resegment_raw_cues(raw_ru)
        saved = _snapshot(conn, video_id)
        conn.execute("DELETE FROM main.sentences WHERE user_id=current_user_id() AND video_id = ?", (video_id,))
        for idx, seg in enumerate(segments):
            cur = conn.execute(
                """
                INSERT INTO main.sentences (
                    video_id, seq_index, start_ms, end_ms, text_ru,
                    raw_cue_ids_json, is_edited, original_text_ru, original_start_ms, original_end_ms
                ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    video_id,
                    idx,
                    seg["start_ms"],
                    seg["end_ms"],
                    seg["text_ru"],
                    json.dumps(seg["raw_cue_ids"]),
                    seg["text_ru"],
                    seg["start_ms"],
                    seg["end_ms"],
                ),
            )
            _upsert_tokens_for_sentence(conn, video_id, cur.lastrowid, seg["text_ru"], v_lang, raw_words([c for c in raw_ru if c["id"] in seg["raw_cue_ids"]]))
        _realign_secondary_tracks(conn, video_id)
        _relink(conn, video_id, saved)
        conn.execute("UPDATE main.videos SET updated_at = ? WHERE user_id=current_user_id() AND id = ?", (utc_now(), video_id))
    return {"raw_cues": len(raw_ru), "sentences": len(segments)}


@router.post("/videos/{video_id}/restore-raw-cues")
def restore_raw_cues(video_id: int):
    with get_conn() as conn:
        vid = conn.execute("SELECT id, language_code FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not vid:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")
        v_lang = vid["language_code"] or "ru"
        raw_ru = [
            dict(r)
            for r in conn.execute(
                f"SELECT id, cue_index, start_ms, end_ms, raw_text, words_json FROM raw_cues WHERE video_id = ? AND {_primary_raw_filter(v_lang)} ORDER BY cue_index ASC",
                (video_id,),
            ).fetchall()
        ]
        if not raw_ru:
            raise HTTPException(status_code=400, detail="没有可用的原始主字幕 (RawCue)")

        saved = _snapshot(conn, video_id)
        conn.execute("DELETE FROM main.sentences WHERE user_id=current_user_id() AND video_id = ?", (video_id,))
        for idx, cue in enumerate(raw_ru):
            cur = conn.execute(
                """
                INSERT INTO main.sentences (
                    video_id, seq_index, start_ms, end_ms, text_ru,
                    raw_cue_ids_json, is_edited, original_text_ru, original_start_ms, original_end_ms
                ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    video_id,
                    idx,
                    cue["start_ms"],
                    cue["end_ms"],
                    cue["raw_text"],
                    json.dumps([cue["id"]]),
                    cue["raw_text"],
                    cue["start_ms"],
                    cue["end_ms"],
                ),
            )
            _upsert_tokens_for_sentence(
                conn, video_id, cur.lastrowid, cue["raw_text"], v_lang, raw_words([cue])
            )
        _realign_secondary_tracks(conn, video_id)
        _relink(conn, video_id, saved)
        conn.execute(
            "UPDATE main.videos SET updated_at = ? WHERE user_id=current_user_id() AND id = ?", (utc_now(), video_id)
        )
    return {"restored_sentences": len(raw_ru)}


def raw_rows(conn, video_id):
    v_lang = _get_video_lang(conn, video_id)
    return conn.execute(
        f"""SELECT * FROM raw_cues WHERE video_id=? AND {_primary_raw_filter(v_lang)}
                           ORDER BY cue_index,id""",
        (video_id,),
    ).fetchall()


def raw_words(rows):
    return [
        TimedWord(**v)
        for r in rows
        for v in json.loads(r["words_json"] or "[]")
        if v["timing_source"] in REAL
    ]


def save_raw_words(conn, video_id, words):
    rows = raw_rows(conn, video_id)
    words = [w for w in words if w.timing_source in REAL]
    if not words or not rows:
        return
    row_pos = {r["id"]: i for i, r in enumerate(rows)}
    parts = [(r["id"], p) for r in rows for p in r["raw_text"].split()]
    matched = match_words([p for _, p in parts], words)
    owners = {id(w): row_pos[parts[k][0]] for k, w in matched.items()}
    next_owner = [len(rows) - 1] * len(words)
    bound = len(rows) - 1
    for i in range(len(words) - 1, -1, -1):
        if id(words[i]) in owners:
            bound = owners[id(words[i])]
        next_owner[i] = bound
    grouped = defaultdict(list)
    floor = 0
    for i, w in enumerate(words):
        idx = owners.get(id(w))
        if idx is None or idx < floor:
            hi = max(floor, next_owner[i])
            idx = min(
                range(floor, hi + 1),
                key=lambda r_idx: (
                    0 if rows[r_idx]["start_ms"] <= w.start_ms <= rows[r_idx]["end_ms"] else min(
                        abs(rows[r_idx]["start_ms"] - w.start_ms),
                        abs(rows[r_idx]["end_ms"] - w.start_ms),
                    ),
                    r_idx,
                ),
            )
        floor = idx
        grouped[rows[idx]["id"]].append(asdict(w))
    conn.executemany(
        "UPDATE main.raw_cues SET words_json=? WHERE user_id=current_user_id() AND id=?",
        [(json.dumps(grouped[r["id"]], ensure_ascii=False), r["id"]) for r in rows],
    )


def time_signature(words):
    return [
        (norm_match_token(w.text), w.start_ms, w.end_ms, w.timing_source, w.confidence)
        for w in words
    ]


def timed_tokens(conn, video_id):
    return [
        (r[0], TimedWord(*r[1:]))
        for r in conn.execute(
            """
        SELECT t.sentence_id,t.surface,t.start_ms,t.end_ms,t.timing_source,t.confidence
        FROM token_occurrences t JOIN sentences s ON s.id=t.sentence_id
        WHERE t.video_id=? AND t.timing_source IN ('caption','asr','aligned')
        ORDER BY s.seq_index,t.token_index""",
            (video_id,),
        )
    ]


def video_language(conn, video_id):
    row = conn.execute(
        "SELECT language_code FROM videos WHERE id=?", (video_id,)
    ).fetchone()
    if not row:
        raise HTTPException(404, "视频不存在")
    return row[0] or "ru"


def plan_upgrade(conn, video_id, options):
    lang = video_language(conn, video_id)
    raw = raw_rows(conn, video_id)
    old = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM sentences WHERE video_id=? ORDER BY seq_index,id",
            (video_id,),
        )
    ]
    if not raw or not old:
        raise HTTPException(422, "没有可用的字幕")
    # Current sentences are the lossless source for edited spans. Freeze them as anchors.
    # For unedited rows, also strip spoken hesitation fillers (um/uh/erm) so legacy courses clean up on upgrade.
    current = []
    for i, s in enumerate(old):
        txt = s["text_ru"] if s["is_edited"] else (strip_filler_words(s["text_ru"]) or s["text_ru"])
        current.append(ParsedCue(i, s["start_ms"], s["end_ms"], txt))
    grouped = defaultdict(list)
    for sid, w in timed_tokens(conn, video_id):
        grouped[sid].append(w)
    backup = raw_words(raw)
    edited = any(r["is_edited"] for r in old)
    if backup and not edited and not grouped:
        parts = [(s["id"], p) for s in old for p in s["text_ru"].split()]
        for k, w in match_words([p for _, p in parts], backup).items():
            grouped[parts[k][0]].append(w)
    edited_ids = {s["id"] for s in old if s["is_edited"]}
    for sid in list(grouped.keys()):
        if sid not in edited_ids:
            grouped[sid] = [w for w in grouped[sid] if not is_filler_word(w.text)]
    engine = SemanticSentenceSegmenter(
        lang, **options.model_dump(exclude={"retranslate"})
    )
    segments, manual, pending, times = [], [], [], []

    def flush():
        if pending:
            try:
                segments.extend(engine.segment(pending, times))
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            pending.clear()
            times.clear()

    for c, s in zip(current, old):
        words = grouped[s["id"]]
        if s["is_edited"]:
            flush()
            item = PreparedSentence(
                c.start_ms, c.end_ms, c.text, [c.cue_index], words, s["timing_source"]
            )
            segments.append(item)
            manual.append(item)
        else:
            pending.append(c)
            times.extend(words)
    flush()
    expected = [w for s in old for w in grouped[s["id"]]]
    validator = SentenceIntegrityValidator(options.hard_max_sec)
    report = validator.validate(current, segments, expected, manual)
    if not edited:
        if tokens(" ".join(r["raw_text"] for r in raw)) != tokens(
            " ".join(s["text_ru"] for s in old)
        ):
            report["issues"].append("raw text differs from stored sentences")
            report["token_preservation_rate"] = 0.0
        clean_backup = [w for w in backup if not is_filler_word(w.text)]
        if clean_backup and time_signature(expected) != time_signature(clean_backup):
            report["issues"].append("raw timing mismatch")
            report["word_timing_preservation_rate"] = 0.0
        report["ok"] = report["ok"] and not report["issues"]
    counts = Counter(i for s in segments for i in s.raw_cue_indices)
    diffs = []
    for s in segments:
        before = [old[i]["text_ru"] for i in s.raw_cue_indices]
        if before != [s.text] and len(diffs) < 5:
            diffs.append(
                dict(before=before, after=s.text, start_ms=s.start_ms, end_ms=s.end_ms)
            )
    stats = dict(
        raw_cues=len(raw),
        merged_count=sum(len(s.raw_cue_indices) > 1 for s in segments),
        split_count=sum(n > 1 for n in counts.values()),
    )
    return lang, old, segments, expected, report, stats, diffs


@router.post("/videos/{video_id}/upgrade-preview")
def upgrade_preview(video_id: int, payload: SemanticResegmentRequest | None = None):
    payload = payload or SemanticResegmentRequest()
    with get_conn() as conn:
        conn.execute("BEGIN")
        lang, old, segments, _, report, stats, diffs = plan_upgrade(
            conn, video_id, payload
        )
        items = [
            dict(surface=t["surface"], sentence=s.text)
            for s in segments
            for t in get_adapter(lang).tokenize(s.text)
            if lang == "ru" and not t["is_punctuation"]
        ]
        counts = Counter(
            r["confidence"] for r in RussianStressResolver(conn).resolve_batch(items)
        )
        conn.rollback()
    return dict(
        video_id=video_id,
        current_sentences=len(old),
        new_sentences=len(segments),
        **stats,
        verified_stress_count=counts["VERIFIED"],
        multiple_accepted_count=counts["MULTIPLE_ACCEPTED"],
        ambiguous_stress_count=counts["AMBIGUOUS"],
        unknown_stress_count=counts["UNKNOWN"],
        integrity_ok=report["ok"],
        integrity_issues=report["issues"],
        sample_diffs=diffs,
    )


@router.post("/videos/{video_id}/resegment-semantic")
async def semantic_upgrade(
    video_id: int, payload: SemanticResegmentRequest | None = None
):
    payload = payload or SemanticResegmentRequest()
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        lang, old, segments, expected, report, stats, _ = plan_upgrade(
            conn, video_id, payload
        )
        if not report["ok"]:
            raise HTTPException(422, report)
        if not raw_words(raw_rows(conn, video_id)):
            save_raw_words(conn, video_id, expected)
        saved = _snapshot(conn, video_id)
        ids = {}
        translations = {}
        for idx, s in enumerate(segments):
            previous = [old[i] for i in s.raw_cue_indices]
            anchor = previous[0]
            if (
                len(previous) == 1
                and s.text == anchor["text_ru"]
                and (
                    anchor["is_edited"]
                    or (s.start_ms, s.end_ms) == (anchor["start_ms"], anchor["end_ms"])
                )
            ):
                sid = anchor["id"]
                conn.execute(
                    "UPDATE main.sentences SET seq_index=?,segmentation_source=? WHERE user_id=current_user_id() AND id=?",
                    (idx, "manual" if anchor["is_edited"] else "semantic", sid),
                )
            else:
                raw_ids = list(
                    dict.fromkeys(
                        cid
                        for r in previous
                        for cid in json.loads(r["raw_cue_ids_json"])
                    )
                )
                sid = conn.execute(
                    """INSERT INTO main.sentences
                    (video_id,seq_index,start_ms,end_ms,text_ru,raw_cue_ids_json,original_text_ru,
                     original_start_ms,original_end_ms,timing_source,segmentation_source)
                    VALUES(?,?,?,?,?,?,?,?,?,?,'semantic')""",
                    (
                        video_id,
                        idx,
                        s.start_ms,
                        s.end_ms,
                        s.text,
                        json.dumps(raw_ids),
                        s.text,
                        s.start_ms,
                        s.end_ms,
                        s.timing_source,
                    ),
                ).lastrowid
            if not anchor["is_edited"]:
                _upsert_tokens_for_sentence(conn, video_id, sid, s.text, lang, s.words)
            if " ".join(r["text_ru"] for r in previous) == s.text:
                translations[sid] = [
                    " ".join(r[col] for r in previous)
                    if all(r[col] for r in previous)
                    else ""
                    for col in ("text_zh", "text_en")
                ]
            for r in previous:
                ids.setdefault(r["id"], sid)
        for src, dest in ids.items():
            if src != dest:
                conn.execute(
                    "UPDATE main.phrases SET context_sentence_id=? WHERE user_id=current_user_id() AND context_sentence_id=?",
                    (dest, src),
                )
                conn.execute("DELETE FROM main.sentences WHERE user_id=current_user_id() AND id=?", (src,))
        _realign_secondary_tracks(conn, video_id)
        _relink(
            conn,
            video_id,
            [(r, links) for r, links in saved if ids[r["id"]] != r["id"]],
        )
        for sid, (zh, en) in translations.items():
            conn.execute(
                """UPDATE main.sentences SET text_zh=coalesce(nullif(?,''),text_zh),
                text_en=coalesce(nullif(?,''),text_en) WHERE user_id=current_user_id() AND id=?""",
                (zh, en, sid),
            )
        written = [w for _, w in timed_tokens(conn, video_id)]
        if time_signature(written) != time_signature(expected):
            raise HTTPException(422, "逐词时间写回不一致")
        conn.execute("UPDATE main.videos SET updated_at=? WHERE user_id=current_user_id() AND id=?", (utc_now(), video_id))
    count = 0
    if payload.retranslate:
        count = (await translate_video_sentences(video_id=video_id))["translated"]
    return dict(
        ok=True,
        before_sentences=len(old),
        after_sentences=len(segments),
        **stats,
        token_preservation_rate=report["token_preservation_rate"],
        word_timing_preservation_rate=report["word_timing_preservation_rate"],
        retranslated_count=count,
        integrity=report,
    )


@router.post("/videos/{video_id}/reverify-stress")
def reverify_stress(video_id: int):
    start = perf_counter()
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        video_language(conn, video_id)
        unique, results = refresh_tokens(conn, video_id=video_id)
    counts = Counter(r["confidence"].lower() for r in results)
    return dict(
        video_id=video_id,
        total_words=len(results),
        unique_forms=unique,
        verified=counts["verified"],
        multiple_accepted=counts["multiple_accepted"],
        ambiguous=counts["ambiguous"],
        unknown=counts["unknown"],
        elapsed_ms=round((perf_counter() - start) * 1000, 2),
    )


_EXPORT_FORMATS = {
    "srt": "application/x-subrip; charset=utf-8",
    "vtt": "text/vtt; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
}
_EXPORT_MODES = ("bilingual", "source", "zh", "en")
_UNSAFE_FILENAME_RE = re.compile(r'[\\/:*?"<>|\r\n]+')


def _format_caption_ts(ms: int, sep: str) -> str:
    clamped = max(0, int(ms or 0))
    hours, rem = divmod(clamped, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1_000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{sep}{millis:03d}"


def _format_txt_ts(ms: int) -> str:
    total_sec = max(0, int(ms or 0)) // 1000
    hours, rem = divmod(total_sec, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def _safe_export_stem(title: str) -> str:
    cleaned = _UNSAFE_FILENAME_RE.sub(" ", title or "").strip()
    cleaned = re.sub(r"\s+", " ", cleaned).strip(". ")
    if len(cleaned) > 60:
        cleaned = cleaned[:60].rstrip(". ")
    return cleaned or "slushay-captions"


def _export_lines_for_sentence(row: sqlite3.Row | dict, export_mode: str, language_code: str) -> list[str]:
    text_src = (row["text_ru"] or "").strip()
    text_zh = (row["text_zh"] or "").strip()
    text_en = (row["text_en"] or "").strip()
    lang = (language_code or "ru").strip().lower()

    if export_mode == "source":
        raw_parts = [text_src]
    elif export_mode == "zh":
        raw_parts = [text_zh or text_src]
    elif export_mode == "en":
        raw_parts = [text_src] if lang == "en" else [text_en or text_src]
    else:
        raw_parts = [text_src]
        if text_zh:
            raw_parts.append(text_zh)
        if lang != "en" and text_en:
            raw_parts.append(text_en)

    lines: list[str] = []
    for part in raw_parts:
        for sub in part.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            cleaned = sub.strip()
            if cleaned:
                lines.append(cleaned)
    return lines


@router.get("/videos/{video_id}/captions/export")
def export_video_captions(
    video_id: int,
    format: str = "srt",
    mode: str = "bilingual",
):
    fmt = (format or "").strip().lower()
    if fmt not in _EXPORT_FORMATS:
        raise HTTPException(400, "不支持的导出格式，仅支持 srt、vtt、txt")

    export_mode = (mode or "").strip().lower()
    if export_mode not in _EXPORT_MODES:
        raise HTTPException(400, "不支持的导出模式，仅支持 bilingual、source、zh、en")

    with get_conn() as conn:
        video, _, _ = fetch_accessible_video(conn, video_id)
        if not video:
            raise HTTPException(404, "课程不存在")
        rows = conn.execute(
            """
            SELECT start_ms, end_ms, text_ru, text_zh, text_en
            FROM main.sentences
            WHERE video_id = ?
            ORDER BY seq_index ASC, id ASC
            """,
            (video_id,),
        ).fetchall()

    if not rows:
        raise HTTPException(400, "该课程暂无可导出的字幕")

    language_code = (video["language_code"] or "ru").strip().lower()
    if export_mode == "bilingual" and video["source_platform"] == "youtube":
        rows = reading_rows(
            [dict(row) for row in rows if not re.fullmatch(r">{2,}", (row["text_ru"] or "").strip())],
            language_code,
        )
    entries: list[tuple[int, int, list[str]]] = []
    for row in rows:
        lines = _export_lines_for_sentence(row, export_mode, language_code)
        if not lines:
            continue
        start_ms = max(0, int(row["start_ms"] or 0))
        end_ms = max(start_ms + 1, int(row["end_ms"] or 0))
        entries.append((start_ms, end_ms, lines))

    if not entries:
        raise HTTPException(400, "该课程暂无可导出的字幕")

    if fmt == "srt":
        blocks = []
        for idx, (start_ms, end_ms, lines) in enumerate(entries, start=1):
            ts_line = f"{_format_caption_ts(start_ms, ',')} --> {_format_caption_ts(end_ms, ',')}"
            blocks.append("\n".join([str(idx), ts_line, *lines]))
        body = "\n\n".join(blocks) + "\n"
    elif fmt == "vtt":
        blocks = []
        for start_ms, end_ms, lines in entries:
            ts_line = f"{_format_caption_ts(start_ms, '.')} --> {_format_caption_ts(end_ms, '.')}"
            blocks.append("\n".join([ts_line, *lines]))
        body = "WEBVTT\n\n" + "\n\n".join(blocks) + "\n"
    else:
        title_text = (video["title"] or "").strip() or f"Video {video_id}"
        blocks = []
        for start_ms, _end_ms, lines in entries:
            head = f"[{_format_txt_ts(start_ms)}] {lines[0]}"
            if len(lines) > 1:
                rest = "\n".join(f"  {line}" for line in lines[1:])
                blocks.append(f"{head}\n{rest}")
            else:
                blocks.append(head)
        body = f"# {title_text}\n\n" + "\n\n".join(blocks) + "\n"

    stem = _safe_export_stem(video["title"] or "")
    encoded_stem = quote(stem, safe="-_.")
    content_disposition = (
        f'attachment; filename="slushay-captions.{fmt}"; '
        f"filename*=UTF-8''{encoded_stem}-{export_mode}.{fmt}"
    )

    from app.services.telemetry import record_event

    record_event("subtitle_export", language=language_code)
    return Response(
        content=body.encode("utf-8"),
        media_type=_EXPORT_FORMATS[fmt],
        headers={"Content-Disposition": content_disposition},
    )
