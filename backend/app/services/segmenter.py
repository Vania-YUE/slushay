"""Lossless boundaries over caption text. Only sentence bounds may be estimated."""

import re
from difflib import SequenceMatcher
from functools import lru_cache

from razdel import sentenize

from .captions import (
    PreparedSentence,
    _pause_weight_for_word_tail,
    _token_speech_weight,
    norm_match_token,
)
from .russian_nlp import get_analyzer

REAL = {"caption", "aligned", "asr"}
ABBR = re.compile(
    r"(?:^|\s)(?:т|т\.\s*[едп]|г|ул|им|sr|sra|dr|mr|mrs|ms|prof|st|vs|etc|e\.g|i\.e|u\.s|u\.k)\.$",
    re.I,
)
JOIN = set(
    "и но или что чтобы потому если когда хотя который которая которые как так ведь пока где а в на к из от с по за без до для о об не ни то бы ли же вот этот эта это эти этой этого мой моя моё мои наш наша наше наши ваш ваша свой своя добро буду будет нужно можно que porque aunque si como cuando pero y o de en a para por con el la los las un una no ni muy más menos me te se nos os lo le les mi mis tu tus su sus este esta estos estas ese esa voy va entonces mientras además sino cada todo toda todos todas otro otra otros otras algún alguna algunos ningún and but or that because if when while although which who where to of in on at for with from by about into the a an my your our their his her this these those not most very really more less too quite some any every each all both such other another don't doesn't didn't can't won't couldn't wouldn't shouldn't i'm you're we're they're it's that's".split()
)
SUB = set(
    "что чтобы потому если когда хотя который которая которые где que porque aunque cuando that because although when while which where unless".split()
)
_EN_STRONG_CLAUSE_STARTERS = {
    "but", "so", "because", "although", "though", "whereas", "however",
    "actually", "basically", "instead", "otherwise", "meanwhile", "when", "while", "if",
}
_EN_SOFT_CLAUSE_STARTERS = {"and", "then", "well", "now", "it's", "that's", "there's", "i'm", "we're", "they're", "you're"}
_ES_STRONG_CLAUSE_STARTERS = {
    "pero", "porque", "entonces", "aunque", "cuando", "mientras", "sino", "además", "bueno", "pues",
}
_ES_SOFT_CLAUSE_STARTERS = {"y", "así", "luego", "si"}
_EN_ES_NON_BREAK_TAIL = {"so", "then", "entonces", "además", "sino", "mientras"}
_EN_REL_SUB = {"that", "which", "who", "where", "que"}


@lru_cache(maxsize=4096)
def pos(word):
    return get_analyzer().parse(word)[0].tag.POS if word else None


def match_words(parts, words):
    """Monotone alignment, leaving unmatched text untimed."""
    keys = [norm_match_token(p) for p in parts]
    source = [norm_match_token(w.text) for w in words]
    if keys == source:
        return dict(enumerate(words))
    mapping = {}
    for i, j, n in SequenceMatcher(
        None, keys, source, autojunk=False
    ).get_matching_blocks():
        for k in range(n):
            mapping[i + k] = words[j + k]
    return mapping


def _match_gap(parts, p_lo, p_hi, words, w_lo, w_hi, grouped):
    part_atoms = [
        [
            (norm_match_token(m.group()), m.start(), m.end())
            for m in re.finditer(r"[\w\u0301]+", parts[pi])
            if norm_match_token(m.group())
        ]
        for pi in range(p_lo, p_hi)
    ]
    cur_p = cur_c = 0
    for wi in range(w_lo, w_hi):
        w = words[wi]
        wn = norm_match_token(w.text)
        raw = (w.text or "").strip()
        found = None
        for rel_p in range(cur_p, p_hi - p_lo):
            pi = p_lo + rel_p
            start_c = cur_c if rel_p == cur_p else 0
            if not wn:
                pos = parts[pi].find(raw, start_c) if raw else -1
                if pos >= 0:
                    found = (rel_p, pos + len(raw))
                    break
                continue
            atoms = part_atoms[rel_p]
            for a, (_, a_start, _) in enumerate(atoms):
                if a_start < start_c:
                    continue
                acc = ""
                for b in range(a, len(atoms)):
                    acc += atoms[b][0]
                    if acc == wn:
                        found = (rel_p, atoms[b][2])
                        break
                    if len(acc) >= len(wn):
                        break
                if found is not None:
                    break
            if found is not None:
                break
            # Fallback for BPE sub-atom splits (e.g. '30' + 's' inside '30s', '100' + 'kg' inside '100kg')
            # strictly anchored at atom start or current in-atom cursor, never crossing spaces.
            for anorm, a_start, a_end in atoms:
                if a_end <= start_c or len(anorm) <= len(wn):
                    continue
                chars = []
                for idx in range(a_start, a_end):
                    nc = norm_match_token(parts[pi][idx])
                    for sub_c in nc:
                        chars.append((sub_c, idx, idx + 1))
                c_lo = 0 if start_c <= a_start else next((k for k, (_, s, _) in enumerate(chars) if s >= start_c), len(chars))
                if c_lo < len(chars) and "".join(c for c, _, _ in chars[c_lo:]).startswith(wn):
                    found = (rel_p, chars[c_lo + len(wn) - 1][2])
                    break
            if found is not None:
                break
        if found is not None:
            cur_p, cur_c = found
            grouped.setdefault(p_lo + cur_p, []).append(w)


def match_words_grouped(parts, words):
    """Lossless monotone alignment supporting compound tokens and adjacent punctuation without spaces."""
    if not words or not parts:
        return {}
    keys = [norm_match_token(p) or p.strip() for p in parts]
    source = [norm_match_token(w.text) or (w.text or "").strip() for w in words]
    if keys == source:
        return {i: [w] for i, w in enumerate(words)}
    grouped = {}
    p_prev = w_prev = 0
    for i, j, n in SequenceMatcher(None, keys, source, autojunk=False).get_matching_blocks():
        if i > p_prev and j > w_prev:
            _match_gap(parts, p_prev, i, words, w_prev, j, grouped)
        elif i == p_prev and j > w_prev:
            # Handle punctuation/symbol-only TimedWords attached to the tail of the
            # previous matched part (e.g. "50" + "%?" on "50%?") or head of the next
            # matched part (e.g. "$" + "100" on "$100"), without inventing lexical matches.
            prev_tail_cursor = 0
            if p_prev > 0:
                prev_part = parts[p_prev - 1]
                last_lex = list(re.finditer(r"[\w\u0301]+", prev_part))
                prev_tail_cursor = last_lex[-1].end() if last_lex else 0
            next_head_end = 0
            if i < len(parts):
                first_lex = re.search(r"[\w\u0301]+", parts[i])
                next_head_end = first_lex.start() if first_lex else len(parts[i])
            next_head_cursor = 0
            for wi in range(w_prev, j):
                w = words[wi]
                raw = (w.text or "").strip()
                if norm_match_token(w.text) or not raw:
                    continue
                if p_prev > 0:
                    pos = parts[p_prev - 1].find(raw, prev_tail_cursor)
                    if pos >= 0:
                        grouped.setdefault(p_prev - 1, []).append(w)
                        prev_tail_cursor = pos + len(raw)
                        continue
                if i < len(parts) and next_head_cursor < next_head_end:
                    pos = parts[i].find(raw, next_head_cursor, next_head_end)
                    if pos >= 0:
                        grouped.setdefault(i, []).append(w)
                        next_head_cursor = pos + len(raw)
        for k in range(n):
            grouped.setdefault(i + k, []).append(words[j + k])
        p_prev, w_prev = i + n, j + n
    return grouped


def tokens(text):
    return re.findall(r"[\w\u0301]+|[^\s]", text)


def _smooth_sentence_boundaries(sentences):
    """Conservative monotonic smoothing on sentence [start_ms, end_ms] without touching real word timings."""
    for s in sentences:
        if s.start_ms < 0:
            s.start_ms = 0
        if s.end_ms <= s.start_ms:
            s.end_ms = s.start_ms + 80
    for i in range(1, len(sentences)):
        prev = sentences[i - 1]
        cur = sentences[i]
        prev_floor = max(
            prev.start_ms + 1,
            min(prev.end_ms, prev.start_ms + 80),
            sentences[i - 2].end_ms if i >= 2 else 0,
        )
        if cur.start_ms < prev.start_ms:
            cur.start_ms = prev.start_ms
        if cur.start_ms < prev.end_ms - 200:
            prev.end_ms = max(prev_floor, min(prev.end_ms, cur.start_ms + 200))
            if cur.start_ms < prev.end_ms - 200:
                cur.start_ms = max(cur.start_ms, prev.end_ms - 200)
        if cur.end_ms <= cur.start_ms:
            cur.end_ms = cur.start_ms + 80
        if cur.end_ms < prev.end_ms:
            if cur.end_ms >= prev_floor:
                prev.end_ms = min(prev.end_ms, cur.end_ms)
            else:
                prev.end_ms = prev_floor
                cur.end_ms = max(cur.start_ms + 80, prev.end_ms)


class SemanticSentenceSegmenter:
    def __init__(
        self,
        language_code="ru",
        min_sec=3.0,
        max_sec=15.0,
        soft_cap_sec=20.0,
        hard_max_sec=25.0,
        use_ai=False,
        boundary_hook=None,
    ):
        self.lang = language_code
        self.minimum = min_sec * 1000
        self.target = max_sec * 1000
        self.soft = soft_cap_sec * 1000
        self.hard = hard_max_sec * 1000
        self.hook = boundary_hook if use_ai else None

    def segment(self, cues, words=None, *, strict_words=True):
        texts = [p for cue in cues for p in cue.text.split()]
        aligned = match_words_grouped(texts, words or [])
        if strict_words and sum(len(v) for v in aligned.values()) != len(words or []):
            raise ValueError("Word timings cannot be mapped without loss")
        units = []
        cursor = 0
        for cue in cues:
            pieces = cue.text.split()
            duration = max(1, cue.end_ms - cue.start_ms)
            p_weights = [_token_speech_weight(p) for p in pieces]
            p_pauses = [
                (_pause_weight_for_word_tail(p) if j < len(pieces) - 1 else 0.0)
                for j, p in enumerate(pieces)
            ]
            total_w = max(1e-6, sum(w + pw for w, pw in zip(p_weights, p_pauses)))
            w_cursor = float(cue.start_ms)
            for j, piece in enumerate(pieces):
                ws = aligned.get(cursor, [])
                w_dur = duration * p_weights[j] / total_w
                p_dur = duration * p_pauses[j] / total_w
                est_start = int(round(w_cursor))
                est_end = cue.end_ms if j == len(pieces) - 1 else max(est_start + 1, int(round(w_cursor + w_dur)))
                start = ws[0].start_ms if ws else est_start
                end = ws[-1].end_ms if ws else est_end
                units.append((start, end, cue.cue_index, ws))
                w_cursor += w_dur + p_dur
                cursor += 1
        boundaries = set()
        if self.lang == "ru":
            boundaries = {s.stop for s in sentenize(" ".join(texts))}
        term_count = sum(1 for t in texts if re.search(r'[.!?]["»”]*$', t))
        is_punctuated = len(texts) > 0 and (term_count / max(1, len(texts))) >= 0.03
        hints = set(self.hook(tuple(texts))) if self.hook else set()
        out = []
        begin = offset = 0

        def emit(stop):
            nonlocal begin
            group = units[begin:stop]
            timed = [w for u in group for w in u[3]]
            source = timed[0].timing_source if timed and all(u[3] for u in group) else "estimated"
            s_start = max(0, group[0][0])
            s_end = max(u[1] for u in group)
            if s_end <= s_start:
                s_end = s_start + 80
            out.append(
                PreparedSentence(
                    s_start,
                    s_end,
                    " ".join(texts[begin:stop]),
                    list(dict.fromkeys(u[2] for u in group)),
                    timed,
                    source,
                )
            )
            begin = stop

        safe = None
        is_en_es = self.lang in ("en", "es")
        strong_starters = _EN_STRONG_CLAUSE_STARTERS if self.lang == "en" else _ES_STRONG_CLAUSE_STARTERS
        soft_starters = _EN_SOFT_CLAUSE_STARTERS if self.lang == "en" else _ES_SOFT_CLAUSE_STARTERS
        for i, current in enumerate(texts):
            offset += len(current) + 1
            if i and units[i][1] - units[begin][0] > self.hard:
                emit(safe if safe and safe > begin else i)
                if i > begin and units[i][1] - units[begin][0] > self.hard:
                    emit(i)
            if i + 1 == len(texts):
                emit(i + 1)
                break
            nxt = texts[i + 1]
            tail = " ".join(texts[max(begin, i - 2) : i + 1])
            a, b = current.lower().strip(".,:;!?"), nxt.lower().strip(".,:;!?")
            gap = units[i + 1][0] - units[i][1]
            duration = units[i][1] - units[begin][0]
            word_count = i - begin + 1
            change = units[i][2] != units[i + 1][2]
            abbr = ABBR.search(tail) or re.fullmatch(r"[А-ЯЁA-Z]\.", current)
            terminal = bool(re.search(r'\.["»”]*$', current) and not abbr)
            prev_ended = terminal or bool(re.search(r'[?!…]["»”]*$', current))
            turn = bool(
                re.search(r'[?!]["»”]*$', current)
                or (nxt.startswith(("¿", "¡")) and (prev_ended or a not in JOIN))
                or (change and nxt.startswith(("—", "–", "-")) and (prev_ended or gap >= 1200))
            )
            filler = current.endswith("...") and nxt[0].islower()
            if filler:
                terminal = False
            # For EN/ES, only protect breaking before subordinating conjunctions while the chunk is still short;
            # on longer clauses, breaking right BEFORE "because/when/while/porque/cuando/aunque" produces natural segments.
            if is_en_es:
                sub_protected = (
                    (b in _EN_REL_SUB and word_count < 14)
                    or (b in SUB and b not in _EN_REL_SUB and word_count < 10 and duration < 5000)
                )
            else:
                sub_protected = b in SUB
            tail_protected = (
                is_en_es
                and a in _EN_ES_NON_BREAK_TAIL
                and not prev_ended
                and not current.endswith((",", ":", ";"))
            )
            protected = filler or abbr or a in JOIN or tail_protected or a.isdigit() or sub_protected
            if (
                self.lang == "ru"
                and (change or duration >= self.minimum)
                and not terminal
            ):
                pa, pb = pos(a), pos(b)
                protected = (
                    protected
                    or pa in ("PREP", "ADJF")
                    or (pa == "VERB" and pb == "INFN")
                    or (pa == "ADJS" and pb in ("NPRO", "INFN"))
                    or (pa == "NPRO" and pb == "INFN")
                    or (current.istitle() and nxt.istitle() and pa == "NOUN")
                )
            if (a, b) in {
                ("таким", "образом"),
                ("несмотря", "на"),
                ("потому", "что"),
                ("так", "как"),
                ("добро", "пожаловать"),
                ("до", "свидания"),
                ("может", "быть"),
                ("слава", "богу"),
                ("то", "есть"),
                ("в", "первый"),
                ("первый", "раз"),
                ("в", "общем"),
                ("самом", "деле"),
                ("sin", "embargo"),
                ("por", "ejemplo"),
                ("por", "favor"),
                ("sin", "duda"),
                ("de", "hecho"),
                ("tener", "que"),
                ("darse", "cuenta"),
                ("lo", "mejor"),
                ("así", "que"),
                ("por", "eso"),
                ("o", "sea"),
                ("es", "decir"),
                ("kind", "of"),
                ("sort", "of"),
                ("a", "lot"),
                ("lot", "of"),
                ("you", "know"),
                ("in", "terms"),
                ("terms", "of"),
                ("going", "to"),
                ("want", "to"),
                ("used", "to"),
                ("have", "to"),
                ("able", "to"),
                ("figure", "out"),
                ("turn", "out"),
                ("end", "up"),
                ("opposed", "to"),
                ("related", "to"),
                ("due", "to"),
                ("according", "to"),
                ("compared", "to"),
                ("close", "to"),
                ("next", "to"),
                ("as", "well"),
                ("right", "now"),
                ("until", "now"),
                ("so", "far"),
                ("even", "though"),
                ("even", "if"),
                ("as", "if"),
                ("back", "and"),
                ("more", "and"),
                ("over", "and"),
                ("up", "and"),
                ("and", "so"),
                ("and", "then"),
                ("but", "actually"),
                ("so", "actually"),
            }:
                protected = True
            if not protected:
                safe = i + 1
            mid_sentence_lower = is_punctuated and nxt[0].islower() and not current.endswith((",", ":", ";"))
            pause_break = (
                (gap >= 1600 if not mid_sentence_lower else gap >= 2800)
                or (
                    duration >= self.minimum
                    and (
                        (gap >= 750 and not (is_punctuated and nxt[0].islower()))
                        or offset - 1 in boundaries
                    )
                )
            )
            en_es_clause_break = False
            rem_words = len(texts) - (i + 1)
            if is_en_es and not protected:
                # Some auto/hybrid captions have punctuation in parts of the video (global is_punctuated=True)
                # yet contain long stretches with zero punctuation. Detect local unpunctuated runs as well.
                local_unpunctuated = (not is_punctuated) or (
                    word_count >= 9
                    and not any(
                        re.search(r"[,.;:!?…]$", texts[k])
                        for k in range(begin, i + 1)
                    )
                )
                if local_unpunctuated:
                    en_es_clause_break = (
                        (word_count >= 7 and gap >= 400 and rem_words >= 3)
                        or (word_count >= 11 and gap >= 220 and rem_words >= 3)
                        or ((word_count >= 8 or duration >= 4200) and b in strong_starters and rem_words >= 3)
                        or ((word_count >= 11 or duration >= 5500) and b in soft_starters and rem_words >= 3)
                        or (change and (word_count >= 13 or duration >= 6500) and rem_words >= 4)
                        or (word_count >= 18 and rem_words >= 4)
                        or (duration >= min(self.soft, 9500) and rem_words >= 4)
                    )
                else:
                    en_es_clause_break = (
                        (current.endswith((",", ":", ";")) and (word_count >= 13 or duration >= 7000) and rem_words >= 4)
                        or ((word_count >= 16 or duration >= 8500) and b in strong_starters and rem_words >= 4)
                        or (word_count >= 24 and rem_words >= 4)
                        or (duration >= min(self.soft, 12000) and rem_words >= 4)
                    )
            if (
                turn
                or terminal
                or (
                    not protected
                    and (
                        i + 1 in hints
                        or pause_break
                        or en_es_clause_break
                        or (
                            duration >= self.target
                            and (change or current.endswith((",", ":", ";")))
                        )
                        or duration >= self.soft
                    )
                )
            ):
                emit(i + 1)
                safe = None
            elif is_en_es and not is_punctuated and word_count >= 24:
                if safe and safe > begin:
                    emit(safe)
                    safe = None
                elif a not in JOIN or word_count >= 30:
                    emit(i + 1)
                    safe = None
        _smooth_sentence_boundaries(out)
        return out


class SentenceIntegrityValidator:
    def __init__(self, hard_max_sec=25.0):
        self.limit = hard_max_sec * 1000

    def validate(self, cues, sentences, words=None, manual=()):
        issues = []
        before = tokens(" ".join(c.text for c in cues))
        after = tokens(" ".join(s.text for s in sentences))

        def real(items):
            return [
                (norm_match_token(w.text), w.start_ms, w.end_ms, w.timing_source)
                for w in items
                if w.timing_source in REAL
            ]

        expected = real(words or [])
        actual = real(w for s in sentences for w in s.words)
        if before != after:
            issues.append("token sequence changed")
        if actual != expected:
            issues.append("real word timings changed")
        if not sentences:
            issues.append("empty segmentation")
        prev = None
        for s in sentences:
            if not s.text.strip() or s.start_ms < 0 or s.end_ms <= s.start_ms:
                issues.append("invalid or empty sentence")
            if prev and (
                s.start_ms < prev.start_ms
                or s.start_ms < prev.end_ms - 250
                or s.end_ms < prev.end_ms
            ):
                issues.append("abnormal overlap")
            if s.end_ms - s.start_ms > self.limit:
                issues.append("sentence exceeds hard limit")
            if s.text.lower().strip(" ,") in JOIN or re.search(
                r"\b(?:и|но|что|чтобы|porque|aunque|que|pero|y)$", s.text.lower()
            ):
                issues.append("orphan conjunction")
            if re.search(r'[?]["»”]*\s+(?![—–-]\s*(?:спросил|сказал))\S', s.text):
                issues.append("merged dialogue")
            prev = s
        bad_input_pairs = {
            (x, y)
            for x, y in zip(expected, expected[1:])
            if y[1] < x[1] or y[1] < x[2] - 250
        }
        if any(a < 0 or b <= a for _, a, b, _ in actual) or any(
            (y[1] < x[1] or y[1] < x[2] - 250) and (x, y) not in bad_input_pairs
            for x, y in zip(actual, actual[1:])
        ):
            issues.append("invalid word timing")
        if any(m not in sentences for m in manual):
            issues.append("manual edit lost")
        return dict(
            ok=not issues,
            issues=issues,
            token_preservation_rate=float(before == after),
            word_timing_preservation_rate=float(expected == actual),
        )
