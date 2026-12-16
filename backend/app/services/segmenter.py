"""Lossless boundaries over caption text. Only sentence bounds may be estimated."""

import re
from difflib import SequenceMatcher
from functools import lru_cache

from razdel import sentenize

from .captions import PreparedSentence, norm_match_token
from .russian_nlp import get_analyzer

REAL = {"caption", "aligned", "asr"}
ABBR = re.compile(r"(?:^|\s)(?:т|т\.\s*[едп]|г|ул|им|sr|sra|dr|etc)\.$", re.I)
JOIN = set(
    "и но или что чтобы потому если когда хотя который которая которые как так ведь пока где а в на к из от с по за без до для о об не ни то бы ли же вот этот эта это эти этой этого мой моя моё мои наш наша наше наши ваш ваша свой своя добро буду будет нужно можно que porque aunque si como cuando pero y o de en a para por con el la los las un una no ni muy más menos me te se nos os lo le les mi mis tu tus su sus este esta estos estas ese esa voy va".split()
)
SUB = set(
    "что чтобы потому если когда хотя который которая которые где que porque aunque cuando".split()
)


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


def match_words_grouped(parts, words):
    """Lossless monotone alignment supporting punctuation-split sub-tokens (e.g. '3,5,' -> '3')."""
    direct = match_words(parts, words)
    if len(direct) == len(words):
        return {i: [w] for i, w in direct.items()}
    expanded = [
        (i, norm_match_token(m))
        for i, p in enumerate(parts)
        for m in (re.findall(r"[\w\u0301]+(?:-[\w\u0301]+)*", p) or [p])
        if norm_match_token(m)
    ]
    exp_keys = [k for _, k in expanded]
    source = [norm_match_token(w.text) for w in words]
    grouped = {}
    for i, j, n in SequenceMatcher(
        None, exp_keys, source, autojunk=False
    ).get_matching_blocks():
        for k in range(n):
            piece_idx = expanded[i + k][0]
            grouped.setdefault(piece_idx, []).append(words[j + k])
    return grouped


def tokens(text):
    return re.findall(r"[\w\u0301]+|[^\s]", text)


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
            for j, piece in enumerate(pieces):
                ws = aligned.get(cursor, [])
                duration = cue.end_ms - cue.start_ms
                start = ws[0].start_ms if ws else cue.start_ms + duration * j // len(pieces)
                end = (
                    ws[-1].end_ms if ws else cue.start_ms + duration * (j + 1) // len(pieces)
                )
                units.append((start, end, cue.cue_index, ws))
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
            s_start = group[0][0]
            s_end = max(u[1] for u in group)
            if out:
                prev_s = out[-1]
                if s_start < prev_s.start_ms:
                    s_start = prev_s.end_ms
                elif s_start < prev_s.end_ms - 200:
                    s_start = max(prev_s.start_ms, prev_s.end_ms - 150)
                if s_end <= s_start:
                    s_end = s_start + 150
                if s_end < prev_s.end_ms:
                    s_end = max(prev_s.end_ms, s_start + 150)
            elif s_end <= s_start:
                s_end = s_start + 150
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
            change = units[i][2] != units[i + 1][2]
            abbr = ABBR.search(tail) or re.fullmatch(r"[А-ЯЁA-Z]\.", current)
            terminal = bool(re.search(r'\.["»”]*$', current) and not abbr)
            prev_ended = terminal or bool(re.search(r'[?!…]["»”]*$', current))
            turn = bool(
                re.search(r'[?!]["»”]*$', current)
                or nxt.startswith(("¿", "¡"))
                or (change and nxt.startswith(("—", "–", "-")) and (prev_ended or gap >= 1200))
            )
            filler = current.endswith("...") and nxt[0].islower()
            if filler:
                terminal = False
            protected = filler or abbr or a in JOIN or a.isdigit() or b in SUB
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
            if (
                turn
                or terminal
                or (
                    not protected
                    and (
                        i + 1 in hints
                        or pause_break
                        or (
                            duration >= self.target
                            and (change or current.endswith((",", ":", ";")))
                        )
                        or duration >= self.soft
                    )
                )
            ):
                emit(i + 1)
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
