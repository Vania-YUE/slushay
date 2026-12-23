from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from collections import Counter, defaultdict
from functools import lru_cache
from typing import Any

import httpx

from app.db import get_conn, utc_now
from app.languages.registry import get_adapter
from app.services.billing import post_chat
from app.services.local_dicts import (
    PACK_BY_ID,
    PACK_SPECS,
    _fold_ru_yo,
    _get_disabled_pack_ids,
    lookup_local_dictionaries,
    normalize_lookup_key,
    pack_db_path,
    strip_pinyin,
)
from app.services.russian_nlp import (
    OFFLINE_GLOSSARY,
    POS_LABELS_ZH,
    RUSSIAN_ACRONYMS,
    get_analyzer,
    lookup_openrussian_gloss,
    normalize_ru,
)
from app.services.translation import (
    TranslationError,
    error_message,
    get_active_provider,
    provider_ready,
)

INSIGHTS_PROMPT_VERSION = "expr_chunks_v1"

# Closed-class POS tags that never carry independent lexical learning value as standalone "unknown words"
CLOSED_CLASS_POS: frozenset[str] = frozenset(
    {"CONJ", "PREP", "PRCL", "INTJ", "NPRO", "ART", "DET", "AUX", "NUMR"}
)

# Standalone words that should be excluded from "core unknown vocabulary" (function words, pronouns, fillers, copulas)
RU_STOPWORDS: frozenset[str] = frozenset(
    {
        # Conjunctions, prepositions, particles, interjections
        "и", "а", "но", "да", "или", "либо", "то", "ни", "не", "же", "бы", "ли", "ведь", "уж",
        "что", "чтобы", "чтоб", "как", "если", "когда", "пока", "хотя", "хоть", "будто", "словно",
        "потому", "поэтому", "затем", "потом", "тогда", "значит", "однако", "причём", "причем",
        "в", "во", "на", "с", "со", "к", "ко", "о", "об", "обо", "от", "ото", "до", "из", "изо",
        "у", "за", "по", "под", "подо", "над", "при", "про", "для", "без", "безо", "через",
        "между", "перед", "передо", "после", "около", "вокруг", "среди", "против", "кроме",
        "вот", "вон", "ну", "даже", "лишь", "только", "просто", "уже", "ещё", "еще", "тоже",
        "также", "тут", "там", "здесь", "сюда", "туда", "отсюда", "оттуда", "где", "куда",
        "откуда", "почему", "зачем", "сколько", "столько", "так", "очень", "более", "менее",
        "почти", "совсем", "совершенно", "вообще", "кстати", "короче", "типа", "прям", "прямо",
        "вроде", "мол", "ага", "угу", "ой", "эх", "ох", "ну-ка", "ладно", "давай", "давайте",
        "нет", "нельзя", "можно", "нужно", "надо", "есть", "привет", "спасибо", "пожалуйста",
        # Pronouns & pronominal adjectives (pymorphy3 tags many as ADJF/Apro)
        "я", "ты", "он", "она", "оно", "мы", "вы", "они", "себя", "меня", "тебя", "его", "её",
        "ее", "их", "нас", "вас", "мне", "тебе", "ему", "ей", "нам", "вам", "им", "мной",
        "это", "этот", "эта", "эти", "тот", "та", "те", "такой", "такая", "такое", "такие",
        "какой", "какая", "какое", "какие", "который", "которая", "которое", "которые",
        "свой", "мой", "твой", "наш", "ваш", "чей", "весь", "вся", "всё", "все", "сам", "самый",
        "каждый", "любой", "другой", "иной", "некоторый", "никакой", "ничей", "всякий",
        "кто", "кого", "кому", "кем", "кто-то", "что-то", "какой-то", "где-то", "когда-то",
        "почему-то", "как-то", "никто", "ничто", "ничего", "нечего", "некого", "некто", "нечто",
        "один", "одна", "одно", "одни", "два", "две", "три", "четыре", "пять", "оба", "обе",
        "сейчас", "теперь", "всегда", "никогда", "иногда", "опять", "снова", "вдруг", "сразу",
        # Ultra-basic auxiliary / modal / copula / light verbs
        "быть", "являться", "мочь", "смочь", "стать", "становиться", "иметь", "делать", "сделать",
        "сказать", "говорить", "знать", "думать", "подумать", "хотеть", "захотеть", "хотеться",
        "давать", "дать", "брать", "взять", "идти", "пойти", "ходить", "видеть", "увидеть",
        "смотреть", "посмотреть", "понимать", "понять", "получать", "получить", "жить", "работать",
        "начинать", "начать", "должен", "должный", "может", "будет", "было", "были", "был", "была",
        "нужно", "нужный", "возможно", "возможный", "действительно", "действительный",
    }
)

# High-frequency generic Russian content words: kept if needed on short videos, downweighted on long videos
RU_GENERIC_WORDS: frozenset[str] = frozenset(
    {
        "человек", "люди", "время", "год", "день", "раз", "дело", "жизнь", "мир", "вопрос",
        "вещь", "место", "слово", "сторона", "часть", "конец", "начало", "случай", "работа",
        "дом", "рука", "глаз", "голова", "большой", "маленький", "новый", "старый", "хороший",
        "плохой", "первый", "второй", "третий", "последний", "главный", "общий", "разный",
        "целый", "полный", "высокий", "низкий", "много", "мало", "больше", "меньше", "лучше",
        "хуже", "хорошо", "плохо", "конечно", "наверное", "кажется", "видимо", "понятно",
        "верно", "точно", "действительно", "реально", "обычно", "часто", "редко", "раньше",
        "позже", "сегодня", "вчера", "завтра", "например", "кстати", "проблема", "ситуация",
        "момент", "пример", "результат", "способ", "система", "идея", "мысль", "ответ",
        "минута", "час", "неделя", "месяц", "секунда", "число", "номер", "группа", "уровень",
        "основной", "различный", "определённый", "определенный", "следующий", "прошлый",
        "настоящий", "обычный", "известный", "важный", "сложный", "простой", "интересный",
    }
)

EN_STOPWORDS: frozenset[str] = frozenset(
    {
        "the", "be", "to", "of", "and", "a", "in", "that", "have", "i", "it", "for", "not", "on",
        "with", "he", "as", "you", "do", "at", "this", "but", "his", "by", "from", "they", "we",
        "say", "her", "she", "or", "an", "will", "my", "one", "all", "would", "there", "their",
        "what", "so", "up", "out", "if", "about", "who", "get", "which", "go", "me", "when",
        "make", "can", "like", "no", "just", "him", "know", "take", "into", "your", "some",
        "could", "them", "see", "other", "than", "then", "now", "look", "only", "come", "its",
        "over", "think", "also", "back", "after", "use", "two", "how", "our", "first", "well",
        "even", "want", "because", "any", "these", "give", "most", "us", "very", "really",
        "actually", "basically", "literally", "totally", "yeah", "yes", "okay", "ok", "oh", "um",
        "uh", "right", "here", "where", "why", "much", "many", "more", "very", "too", "should",
        "must", "might", "may", "shall", "been", "being", "am", "is", "are", "was", "were",
        "has", "had", "did", "does", "done", "going", "gonna", "wanna", "gotta", "kinda", "sorta",
        "don't", "doesn't", "didn't", "won't", "can't", "couldn't", "shouldn't", "wouldn't",
        "isn't", "aren't", "wasn't", "weren't", "haven't", "hasn't", "hadn't", "i'm", "you're",
        "we're", "they're", "he's", "she's", "it's", "that's", "there's", "what's", "i've",
        "you've", "we've", "they've", "i'll", "you'll", "we'll", "they'll", "i'd", "you'd",
        "let's", "something", "anything", "nothing", "everything", "someone", "everyone", "anyone",
        "sometimes", "sometime", "somewhere", "anywhere", "nowhere", "everywhere", "somehow",
        "still", "already", "always", "never", "often", "again", "around", "through", "down",
        "off", "before", "while", "since", "until", "though", "although", "whether", "both",
        "each", "every", "few", "own", "same", "such", "those", "whose", "whom", "myself",
        "yourself", "himself", "herself", "itself", "ourselves", "themselves",
    }
)

EN_GENERIC_WORDS: frozenset[str] = frozenset(
    {
        "time", "year", "people", "person", "way", "day", "man", "thing", "woman", "life", "child", "world",
        "work", "part", "place", "case", "week", "point", "fact", "group", "number", "night",
        "good", "new", "great", "little", "big", "high", "small", "large", "next", "early",
        "young", "important", "public", "bad", "able", "kind", "sort", "lot", "bit", "stuff",
        "mean", "talk", "tell", "feel", "try", "leave", "call", "keep", "let", "begin", "seem",
        "help", "show", "hear", "play", "run", "move", "live", "believe", "bring", "happen",
        "write", "provide", "sit", "stand", "lose", "pay", "meet", "put", "need", "become",
        "start", "change", "turn", "ask", "find", "probably", "maybe", "course", "sure",
        "question", "answer", "problem", "idea", "different", "real", "actually",
    }
)

ES_STOPWORDS: frozenset[str] = frozenset(
    {
        "el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "al", "a", "en",
        "con", "por", "para", "sin", "sobre", "entre", "hasta", "desde", "hacia", "ante", "bajo",
        "y", "e", "o", "u", "pero", "sino", "ni", "que", "si", "sí", "no", "como", "cuando",
        "donde", "dónde", "cómo", "cuándo", "qué", "quién", "quien", "cual", "cuál", "porque",
        "aunque", "mientras", "pues", "entonces", "así", "muy", "más", "menos", "tan", "tanto",
        "ya", "aún", "todavía", "también", "tampoco", "solo", "sólo", "aquí", "ahí", "allí",
        "yo", "tú", "tu", "él", "ella", "usted", "nosotros", "nosotras", "vosotros", "ellos",
        "ellas", "ustedes", "me", "te", "se", "nos", "os", "le", "les", "lo", "mi", "mis", "tus",
        "su", "sus", "nuestro", "nuestra", "este", "esta", "esto", "estos", "estas", "ese", "esa",
        "eso", "esos", "esas", "aquel", "aquella", "todo", "toda", "todos", "todas", "otro",
        "otra", "otros", "otras", "mismo", "misma", "algo", "nada", "alguien", "nadie", "cada",
        "ser", "estar", "haber", "tener", "hacer", "ir", "poder", "decir", "ver", "dar", "saber",
        "querer", "es", "son", "era", "fue", "está", "están", "hay", "bueno", "vale", "claro",
    }
)

ES_GENERIC_WORDS: frozenset[str] = frozenset(
    {
        "vez", "tiempo", "año", "día", "cosa", "vida", "mundo", "casa", "parte", "persona",
        "gente", "momento", "forma", "manera", "caso", "ejemplo", "punto", "gran", "grande",
        "pequeño", "nuevo", "viejo", "bueno", "malo", "primero", "último", "mejor", "peor",
        "mucho", "poco", "siempre", "nunca", "ahora", "después", "antes", "hoy", "ayer", "mañana",
        "creer", "pensar", "hablar", "pasar", "llegar", "dejar", "parecer", "quedar", "poner",
    }
)

# Trivial multi-word sequences that exist in BKRS/ECDICT but have near-zero value as study chunks
TRIVIAL_MULTIWORD_STOP: dict[str, frozenset[str]] = {
    "ru": frozenset(
        {
            "потому что", "так что", "то есть", "даже если", "а что", "я думаю", "не только",
            "как бы", "в том", "о том", "с тем", "при том", "на то", "из-за того", "для того",
            "до того", "после того", "из того", "к тому", "один из", "одна из", "одно из",
            "не может", "не могу", "не знаю", "не надо", "не стоит", "не нужно", "у нас",
            "у меня", "у вас", "у них", "у него", "у неё", "у нее", "из них", "для нас",
            "для них", "для вас", "для меня", "со мной", "с вами", "с нами", "с ними",
            "и так", "ну вот", "ну да", "да нет", "может быть", "должно быть", "то же",
            "так же", "всё это", "все это", "это всё", "это все", "большое спасибо",
            "до свидания", "добрый день", "доброе утро", "добрый вечер", "как дела",
            "что такое", "кто такой", "как это", "что это", "это не", "и не", "а не",
            "но не", "если не", "если вы", "если мы", "если ты", "когда мы", "когда вы",
            "что мы", "что вы", "что они", "что он", "что она", "что я", "потому что...",
            "далеко за...", "то есть...", "как только", "после чего", "перед тем",
        }
    ),
    "en": frozenset(
        {
            "of the", "in the", "to the", "on the", "for the", "at the", "by the", "from the",
            "with the", "and the", "is a", "it is", "this is", "that is", "there is", "there are",
            "i think", "i mean", "i know", "you know", "going to", "want to", "have to", "need to",
            "a lot", "a lot of", "kind of", "sort of", "thank you", "of course", "right now",
            "as well", "a little", "a bit", "so much", "too much", "at all", "in fact",
        }
    ),
    "es": frozenset(
        {
            "de la", "de los", "de las", "en el", "en la", "a la", "por el", "por la", "con el",
            "con la", "para el", "para la", "que no", "que se", "es que", "lo que", "el que",
            "la que", "por eso", "así que", "es decir", "o sea", "buenos días", "muchas gracias",
        }
    ),
}

# Category priority for Tab 2 ("口语表达"): substantive chunks/frames first, fillers last
CATEGORY_PRIORITY: dict[str, int] = {
    "句型框架": 1,
    "动词搭配": 2,
    "观点与逻辑": 3,
    "地道习语": 4,
    "本片地道表达": 5,
    "口语语气": 8,
}

_NOISE_TAG_RE = re.compile(r"\[(?:музыка|music|applause|аплодисменты|смех|laughter|звук|sound)\]", re.I)
_WORD_RE_BY_LANG = {
    "ru": re.compile(r"[А-Яа-яЁё]+(?:-[А-Яа-яЁё]+)*"),
    "en": re.compile(r"[A-Za-z]+(?:['’-][A-Za-z]+)*"),
    "es": re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+"),
}
_RU_CONTENT_POS = frozenset({"NOUN", "VERB", "INFN", "ADJF", "ADJS", "PRTF", "PRTS", "GRND", "ADVB", "COMP"})
_RU_VALID_BIGRAM_SHAPES = frozenset(
    {
        ("ADJF", "NOUN"),
        ("PRTF", "NOUN"),
        ("NOUN", "NOUN"),
        ("VERB", "NOUN"),
        ("INFN", "NOUN"),
        ("ADVB", "VERB"),
        ("ADVB", "INFN"),
        ("ADVB", "ADJF"),
        ("ADVB", "ADJS"),
        ("ADVB", "COMP"),
        ("VERB", "ADVB"),
        ("INFN", "ADVB"),
    }
)


def _stopwords_for(lang: str) -> frozenset[str]:
    if lang == "en":
        return EN_STOPWORDS
    if lang == "es":
        return ES_STOPWORDS
    return RU_STOPWORDS


def _generic_words_for(lang: str) -> frozenset[str]:
    if lang == "en":
        return EN_GENERIC_WORDS
    if lang == "es":
        return ES_GENERIC_WORDS
    return RU_GENERIC_WORDS


@lru_cache(maxsize=8192)
def _ru_morph_info(word: str) -> tuple[str, str, str, bool]:
    """Return (lemma, pos, case, is_pronominal_or_person_name) for a lowercased Russian word."""
    w = normalize_ru(word)
    if not w:
        return "", "", "", False
    if word.isupper() and word in RUSSIAN_ACRONYMS:
        return word, "NOUN", "", False
    parses = get_analyzer().parse(w)
    if not parses:
        return w, "", "", False
    p = parses[0]
    tag = p.tag
    is_non_lexical = (
        "Apro" in tag
        or "Name" in tag
        or "Surn" in tag
        or "Patr" in tag
        or "NPRO" == (tag.POS or "")
    )
    return p.normal_form, (tag.POS or ""), (tag.case or ""), is_non_lexical


@lru_cache(maxsize=4096)
def _ru_agree_adj_noun(adj_lemma: str, noun_lemma: str) -> str:
    """Inflect a Russian adjective lemma to agree with the noun lemma's gender in nominative singular."""
    try:
        morph = get_analyzer()
        n_parses = morph.parse(noun_lemma)
        a_parses = morph.parse(adj_lemma)
        if not n_parses or not a_parses:
            return f"{adj_lemma} {noun_lemma}"
        n_tag = n_parses[0].tag
        gender = n_tag.gender
        number = "plur" if "Pltm" in n_tag else "sing"
        target = {"nomn", number}
        if number == "sing" and gender:
            target.add(gender)
        inf = a_parses[0].inflect(target)
        if inf and inf.word:
            return f"{inf.word} {noun_lemma}"
    except Exception:
        pass
    return f"{adj_lemma} {noun_lemma}"


def _is_stopword_lemma(lemma: str, pos: str, lang: str) -> bool:
    raw = (lemma or "").strip()
    low = raw.lower()
    if not low:
        return True
    if pos and pos.upper() in CLOSED_CLASS_POS:
        return True
    # Keep known uppercase acronyms (ИИ, СМИ, AI, US, etc.) even if 2 chars
    is_acronym = raw.isupper() and 2 <= len(raw) <= 6 and raw.isalpha()
    if len(low) <= 2 and not is_acronym:
        return True
    if low.isdigit():
        return True
    stops = _stopwords_for(lang)
    if low in stops or low.replace("ё", "е") in stops:
        return True
    if lang == "ru" and not is_acronym:
        _, m_pos, _, is_apro = _ru_morph_info(low)
        if is_apro or m_pos in CLOSED_CLASS_POS:
            return True
    return False


def _lookup_quick_gloss(text: str, lang: str, lemma: str = "", pos: str = "") -> tuple[str, str]:
    """Fast (<2ms) offline Chinese + English gloss lookup for words or multi-word chunks."""
    zh = ""
    en = ""
    norm = normalize_lookup_key(text, lang)
    if lang == "ru":
        if text in RUSSIAN_ACRONYMS:
            a = RUSSIAN_ACRONYMS[text]
            return a["zh"], a["en"]
        if norm in OFFLINE_GLOSSARY:
            g = OFFLINE_GLOSSARY[norm]
            zh = g.get("zh", "")
            en = g.get("en", "")
    hit = lookup_local_dictionaries(text, lang, lemma=lemma)
    if hit:
        zh = zh or str(hit.get("zh") or "")
        en = en or str(hit.get("en") or "")
    if lang == "ru" and not en and " " not in norm:
        en = lookup_openrussian_gloss(lemma or text, pos)
    if lang == "en" and en.strip().lower() == text.strip().lower():
        en = ""
    return _trim_gloss(zh, 68), _trim_gloss(en, 68)


def _trim_gloss(text: str, max_len: int = 68) -> str:
    clean = re.sub(r"\[?-de\]?", "", (text or ""))
    clean = re.sub(r"\s+", " ", clean).strip(" ,，;；")
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 1].rstrip("；;，, ") + "…"


def _sentence_quality_score(text: str) -> float:
    """Prefer clean, natural, medium-length sentences without [музыка] noise as representative examples."""
    words = [w for w in re.split(r"\s+", (text or "").strip()) if w]
    n = len(words)
    score = 0.0
    if 6 <= n <= 20:
        score += 3.0
    elif 4 <= n <= 28:
        score += 1.5
    else:
        score -= 1.0
    if _NOISE_TAG_RE.search(text or ""):
        score -= 4.0
    if (text or "").strip().endswith((".", "!", "?")):
        score += 0.6
    return score


def _batch_lookup_pack_phrases(candidates: set[str], lang: str) -> dict[str, dict[str, str]]:
    """Single fast SQLite batch query for multi-word phrases in installed local dict packs (e.g. dabruks/ecdict)."""
    if not candidates:
        return {}
    disabled = _get_disabled_pack_ids()
    specs = sorted(
        (p for p in PACK_SPECS if p.language_code == lang and not p.builtin and p.id not in disabled),
        key=lambda p: p.priority,
    )
    results: dict[str, dict[str, str]] = {}
    cand_list = list(candidates)
    for spec in specs:
        db_path = pack_db_path(spec.id)
        if not db_path.exists():
            continue
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            try:
                for i in range(0, len(cand_list), 400):
                    batch = cand_list[i : i + 400]
                    ph = ",".join("?" * len(batch))
                    rows = conn.execute(
                        f"SELECT norm, norm_fold, headword, zh, en FROM entries WHERE norm IN ({ph})",
                        batch,
                    ).fetchall()
                    for r in rows:
                        hw = str(r["headword"] or "").strip()
                        if not hw or hw.endswith(("...", "!", "?")):
                            continue
                        zh = strip_pinyin(str(r["zh"] or "").strip()) if spec.id == "dabruks" else str(r["zh"] or "").strip()
                        en = str(r["en"] or "").strip()
                        if not zh and not en:
                            continue
                        key = str(r["norm"])
                        if key not in results:
                            results[key] = {
                                "headword": hw,
                                "zh": _trim_gloss(zh, 72),
                                "en": _trim_gloss(en, 68),
                                "source": spec.source_label,
                            }
            finally:
                conn.close()
        except Exception:
            continue
    return results


def _extract_video_key_chunks(
    sentences: list[dict[str, Any]],
    lang: str,
    max_chunks: int = 10,
) -> list[dict[str, Any]]:
    """
    Mine high-value 2-4 word lexical chunks ("词块") from THIS video using:
    1) Installed local dictionary phrase matching (including Russian lemmatized head/tail forms)
    2) Syntactic + PMI collocation mining (Adj+Noun, Noun+Gen, Verb+Obj/Prep+Noun, recurring idioms)
    """
    if not sentences:
        return []
    word_re = _WORD_RE_BY_LANG.get(lang, _WORD_RE_BY_LANG["ru"])
    stops = _stopwords_for(lang)
    trivial_mw = TRIVIAL_MULTIWORD_STOP.get(lang, frozenset())

    sent_tokens: list[tuple[dict[str, Any], list[str]]] = []
    unigram_counts: Counter[str] = Counter()
    total_words = 0

    for s in sentences:
        clean_text = _NOISE_TAG_RE.sub(" ", s["text_ru"] or "")
        words = [m.group(0) for m in word_re.finditer(clean_text)]
        if len(words) < 2:
            continue
        sent_tokens.append((s, words))
        for w in words:
            unigram_counts[w.lower()] += 1
            total_words += 1

    if total_words < 4:
        return []

    # Step 1: Collect candidate 2-grams and 3-grams with occurrences
    # Track canonical key -> stats
    gram_hits: dict[str, dict[str, Any]] = {}
    dict_query_keys: set[str] = set()
    dict_key_to_canon: dict[str, str] = {}

    def _register(
        canon: str,
        display: str,
        chunk_type: str,
        s: dict[str, Any],
        dict_probe_keys: list[str],
        bonus: float = 1.0,
    ) -> None:
        if canon in trivial_mw or display.lower() in trivial_mw:
            return
        entry = gram_hits.get(canon)
        if entry is None:
            entry = {
                "canon": canon,
                "display_counts": Counter(),
                "chunk_type": chunk_type,
                "count": 0,
                "sent_ids": set(),
                "occurrences": [],
                "best_sent": None,
                "best_quality": -999.0,
                "bonus": bonus,
                "dict_probes": set(),
            }
            gram_hits[canon] = entry
        entry["count"] += 1
        entry["display_counts"][display] += 1
        entry["bonus"] = max(entry["bonus"], bonus)
        for pk in dict_probe_keys:
            if pk and pk not in trivial_mw:
                entry["dict_probes"].add(pk)
                dict_query_keys.add(pk)
                dict_key_to_canon.setdefault(pk, canon)
        if s["id"] not in entry["sent_ids"]:
            entry["sent_ids"].add(s["id"])
            entry["occurrences"].append(
                {
                    "sentence_id": s["id"],
                    "start_ms": s["start_ms"],
                    "matched_text": display,
                }
            )
            q = _sentence_quality_score(s["text_ru"])
            if q > entry["best_quality"]:
                entry["best_quality"] = q
                entry["best_sent"] = s

    for s, words in sent_tokens:
        lows = [w.lower() for w in words]
        if lang == "ru":
            morphs = [_ru_morph_info(w) for w in words]
            # 2-grams
            for i in range(len(words) - 1):
                w1, w2 = lows[i], lows[i + 1]
                l1, p1, c1, ap1 = morphs[i]
                l2, p2, c2, ap2 = morphs[i + 1]
                raw_2 = f"{w1} {w2}"
                if raw_2 in trivial_mw:
                    continue
                # Probe dictionary for clean surface & lemmatized 2-grams (e.g. "за кулисами", "далеко не", "в рамках")
                if not ap1 and not ap2 and not (p1 in {"CONJ", "PRCL", "NPRO"} and p2 in {"CONJ", "PRCL", "NPRO"}):
                    if (w1 not in stops or w2 not in stops) and len(w1) >= 2 and len(w2) >= 2:
                        # Dictionary probe candidate (even PREP+NOUN like "за кулисами", "в целом")
                        if p1 == "PREP" and p2 == "NOUN" and w2 not in stops:
                            _register(
                                raw_2,
                                f"{words[i]} {words[i+1]}".lower(),
                                "固定短语",
                                s,
                                [raw_2],
                                bonus=1.05,
                            )
                        elif (p1, p2) in _RU_VALID_BIGRAM_SHAPES and not (w1 in stops or w2 in stops) and not (l1 in stops or l2 in stops):
                            # Canonicalize Adj+Noun / Noun+Noun / Verb+Noun by lemmas so inflected occurrences merge!
                            if (p1, p2) == ("ADJF", "NOUN"):
                                canon = _ru_agree_adj_noun(l1, l2)
                                ctype = "名词词块"
                                probes = [raw_2, canon, f"{l1} {l2}"]
                            elif (p1, p2) == ("NOUN", "NOUN") and c2 == "gent":
                                canon = f"{l1} {w2}"
                                ctype = "名词词块"
                                probes = [raw_2, canon, f"{l1} {l2}"]
                            elif p1 in {"VERB", "INFN"} and p2 == "NOUN":
                                canon = f"{l1} {w2}"
                                ctype = "动词搭配"
                                probes = [raw_2, canon, f"{l1} {l2}"]
                            elif p1 in {"VERB", "INFN"} or p2 in {"VERB", "INFN"}:
                                canon = f"{l1} {l2}"
                                ctype = "动词搭配"
                                probes = [raw_2, canon]
                            else:
                                canon = f"{l1} {l2}"
                                ctype = "高频搭配"
                                probes = [raw_2, canon]
                            _register(canon, f"{words[i]} {words[i+1]}".lower(), ctype, s, probes, bonus=1.2)
                        elif p1 in {"ADVB", "COMP"} and p2 in {"PRCL", "CONJ", "ADJF", "ADVB"} and raw_2 not in trivial_mw:
                            # E.g. "далеко не", "более чем"
                            _register(raw_2, raw_2, "固定短语", s, [raw_2], bonus=0.95)
            # 3-grams (Verb + Prep + Noun, e.g. "выйти за пределы", "принести в жертву", "столкнуться с проблемой"; Prep + Adj + Noun, e.g. "в последнее время")
            for i in range(len(words) - 2):
                w1, w2, w3 = lows[i], lows[i + 1], lows[i + 2]
                l1, p1, _, ap1 = morphs[i]
                l2, p2, _, ap2 = morphs[i + 1]
                l3, p3, _, ap3 = morphs[i + 2]
                raw_3 = f"{w1} {w2} {w3}"
                if raw_3 in trivial_mw:
                    continue
                if p1 in {"VERB", "INFN"} and p2 == "PREP" and p3 == "NOUN" and l1 not in stops and l3 not in stops:
                    canon = f"{l1} {w2} {w3}"
                    _register(canon, f"{l1} {w2} {w3}", "动词搭配", s, [raw_3, canon], bonus=1.45)
                elif p1 == "PREP" and p2 in {"ADJF", "NUMR"} and p3 == "NOUN" and not ap2 and l3 not in stops:
                    canon = raw_3
                    _register(canon, raw_3, "固定短语", s, [raw_3], bonus=1.25)
                elif p1 == "NOUN" and p2 == "ADJF" and p3 == "NOUN" and not ap2 and l1 not in stops and l3 not in stops:
                    canon = f"{l1} {w2} {w3}"
                    _register(canon, f"{words[i]} {words[i+1]} {words[i+2]}".lower(), "名词词块", s, [raw_3, canon], bonus=1.35)
        else:
            # English / Spanish: content-bearing 2-grams and 3-grams (Content+Content or Verb/Content+Prep+Content)
            for i in range(len(words) - 1):
                w1, w2 = lows[i], lows[i + 1]
                raw_2 = f"{w1} {w2}"
                if raw_2 in trivial_mw or len(w1) < 3 or len(w2) < 3:
                    continue
                if w1 not in stops and w2 not in stops:
                    _register(raw_2, raw_2, "高频词块", s, [raw_2], bonus=1.2)
            for i in range(len(words) - 2):
                w1, w2, w3 = lows[i], lows[i + 1], lows[i + 2]
                raw_3 = f"{w1} {w2} {w3}"
                if raw_3 in trivial_mw or len(w1) < 3 or len(w3) < 3:
                    continue
                if w1 not in stops and w3 not in stops and w2 in {"of", "in", "to", "on", "for", "with", "out", "up", "into", "de", "en", "a", "con", "por", "para"}:
                    _register(raw_3, raw_3, "固定搭配", s, [raw_3], bonus=1.35)

    # Step 2: Single fast batch query against local dictionary packs
    dict_hits = _batch_lookup_pack_phrases(dict_query_keys, lang)

    # Step 3: Score & filter chunks
    scored: list[tuple[float, dict[str, Any]]] = []
    min_stat_count = 2 if len(sentences) >= 8 else 1

    for canon, entry in gram_hits.items():
        dict_match = None
        for pk in entry["dict_probes"]:
            if pk in dict_hits:
                dict_match = dict_hits[pk]
                break
        cnt = entry["count"]
        sent_spread = len(entry["sent_ids"])
        # Require either: (a) confirmed multi-word dictionary phrase, or (b) recurring statistical collocation
        if not dict_match and cnt < min_stat_count:
            continue
        # Reject single-occurrence PREP+NOUN unless verified in dictionary
        if entry["chunk_type"] == "固定短语" and not dict_match and sent_spread < 2:
            continue

        parts = canon.split()
        # Lightweight PMI proxy using unigram frequencies
        denom = 1.0
        for p in parts:
            denom *= max(1, unigram_counts.get(p, cnt))
        pmi = math.log2(max(1.0, (cnt * (total_words ** (len(parts) - 1))) / denom))
        pmi_factor = max(0.6, min(2.4, 0.8 + pmi * 0.14))

        score = (1.0 + math.log2(cnt)) * (1.0 + 0.35 * min(sent_spread, 6)) * entry["bonus"] * pmi_factor
        if dict_match:
            score *= 1.55

        # Choose clean display form: dictionary headword if matched, else canonical lemma form (or most common surface)
        if dict_match:
            display_chunk = dict_match["headword"]
            meaning_zh = dict_match["zh"]
            meaning_en = dict_match["en"]
        else:
            # Prefer canonical for Russian Adj+Noun (nominative!), most common surface otherwise
            if lang == "ru" and entry["chunk_type"] in {"名词词块", "动词搭配"}:
                display_chunk = canon
            else:
                display_chunk = entry["display_counts"].most_common(1)[0][0]
            meaning_zh = ""
            meaning_en = ""

        # Reject chunks where all words are generic/stop
        generics = _generic_words_for(lang)
        if not dict_match and all(p in stops or p in generics for p in parts):
            continue

        best_sent = entry["best_sent"]
        if not best_sent:
            continue

        scored.append(
            (
                score,
                {
                    "chunk": display_chunk,
                    "canon": canon,
                    "chunk_type": entry["chunk_type"],
                    "count": cnt,
                    "meaning_zh": meaning_zh,
                    "meaning_en": meaning_en,
                    "sentence_id": best_sent["id"],
                    "start_ms": best_sent["start_ms"],
                    "sentence_text": best_sent["text_ru"],
                    "occurrences": entry["occurrences"][:5],
                    "dict_verified": bool(dict_match),
                },
            )
        )

    scored.sort(key=lambda x: (-x[0], -x[1]["count"], x[1]["chunk"]))

    # Step 4: Deduplicate overlapping sub-grams (keep stronger/cleaner form)
    final_chunks: list[dict[str, Any]] = []
    seen_norm: set[str] = set()
    kept_token_sets: list[tuple[set[str], int]] = []

    for _score, item in scored:
        norm_c = normalize_lookup_key(item["chunk"], lang)
        if not norm_c or norm_c in seen_norm:
            continue
        toks = set(norm_c.split())
        # Skip if strictly subsumed by an already-kept longer chunk with similar count
        is_sub = False
        for k_toks, k_cnt in kept_token_sets:
            if toks < k_toks and item["count"] <= k_cnt * 1.5:
                is_sub = True
                break
            if k_toks < toks and k_cnt >= item["count"] * 1.5:
                is_sub = True
                break
        if is_sub:
            continue
        seen_norm.add(norm_c)
        kept_token_sets.append((toks, item["count"]))
        item.pop("canon", None)
        final_chunks.append(item)
        if len(final_chunks) >= max_chunks:
            break

    return final_chunks


def _find_word_collocations(
    target_lemma: str,
    target_surfaces: set[str],
    sentences: list[dict[str, Any]],
    lang: str,
    max_chunks: int = 2,
) -> tuple[list[str], int, str]:
    """Extract 1-2 clean in-video collocations around a target content word + best example sentence."""
    word_re = _WORD_RE_BY_LANG.get(lang, _WORD_RE_BY_LANG["ru"])
    stops = _stopwords_for(lang)
    colloc_counts: Counter[str] = Counter()
    best_sent: dict[str, Any] | None = None
    best_q = -999.0

    for s in sentences:
        text = s["text_ru"] or ""
        clean_text = _NOISE_TAG_RE.sub(" ", text)
        words = [m.group(0) for m in word_re.finditer(clean_text)]
        lows = [w.lower() for w in words]
        hit_indices = [idx for idx, w in enumerate(lows) if w in target_surfaces or w == target_lemma.lower()]
        if not hit_indices:
            continue
        q = _sentence_quality_score(text)
        if q > best_q:
            best_q = q
            best_sent = s
        for idx in hit_indices:
            # Check left neighbor + target (e.g. Adj+Noun, Prep+Noun, Verb+Noun)
            if idx > 0 and lows[idx - 1] not in stops and len(lows[idx - 1]) >= 3:
                colloc_counts[f"{words[idx - 1].lower()} {words[idx].lower()}"] += 1
            elif idx > 1 and lows[idx - 1] in {"в", "на", "с", "за", "к", "о", "от", "до", "из", "по", "of", "in", "to", "for", "with", "de", "en", "a"} and lows[idx - 2] not in stops and len(lows[idx - 2]) >= 3:
                colloc_counts[f"{words[idx - 2].lower()} {lows[idx - 1]} {words[idx].lower()}"] += 1
            # Check target + right neighbor
            if idx + 1 < len(words) and lows[idx + 1] not in stops and len(lows[idx + 1]) >= 3:
                colloc_counts[f"{words[idx].lower()} {words[idx + 1].lower()}"] += 1

    chunks = [c for c, _ in colloc_counts.most_common(max_chunks)]
    start_ms = int(best_sent["start_ms"]) if best_sent else 0
    sample_sentence = str(best_sent["text_ru"]) if best_sent else ""
    return chunks, start_ms, sample_sentence


def build_video_difficulty(conn: sqlite3.Connection, video_id: int) -> dict[str, Any] | None:
    """Compute difficulty metrics + value-ranked core content words + key video lexical chunks."""
    video = conn.execute(
        "SELECT id, title, duration_ms, language_code FROM videos WHERE id = ?",
        (video_id,),
    ).fetchone()
    if not video:
        return None
    lang = (video["language_code"] or "ru").strip().lower()
    sentences = [
        dict(r)
        for r in conn.execute(
            "SELECT id, start_ms, end_ms, text_ru FROM sentences WHERE video_id = ? ORDER BY seq_index ASC",
            (video_id,),
        ).fetchall()
    ]
    token_rows = conn.execute(
        """
        SELECT t.sentence_id, t.surface, t.normalized, t.lemma_id,
               l.lemma, l.pos, l.mastery_status, l.gloss_zh, l.gloss_en
        FROM token_occurrences t
        LEFT JOIN lemmas l ON l.id = t.lemma_id
        WHERE t.video_id = ? AND t.is_punctuation = 0 AND t.lemma_id IS NOT NULL
        """,
        (video_id,),
    ).fetchall()

    total_tokens = len(token_rows)
    unique_word_forms = len({r["normalized"] for r in token_rows})
    sentence_count = len(sentences)
    avg_words_per_sentence = round(total_tokens / sentence_count, 1) if sentence_count else 0.0

    active_ms = sum(max(0, s["end_ms"] - s["start_ms"]) for s in sentences)
    span_ms = active_ms if active_ms > 0 else int(video["duration_ms"] or 0)
    speech_rate_wpm = round((total_tokens / (span_ms / 60000.0)), 1) if span_ms > 0 and total_tokens > 0 else 0.0

    lemma_meta: dict[int, dict[str, Any]] = {}
    unknown_counts: Counter[int] = Counter()
    lemma_sentences: dict[int, set[int]] = defaultdict(set)
    lemma_surfaces: dict[int, Counter[str]] = defaultdict(Counter)

    for r in token_rows:
        lid = r["lemma_id"]
        st = r["mastery_status"] or "New"
        if lid not in lemma_meta:
            lemma_meta[lid] = {
                "lemma_id": lid,
                "lemma": r["lemma"] or "",
                "pos": r["pos"] or "",
                "status": st,
                "gloss_zh": r["gloss_zh"] or "",
                "gloss_en": r["gloss_en"] or "",
            }
        lemma_sentences[lid].add(r["sentence_id"])
        if r["normalized"]:
            lemma_surfaces[lid][r["normalized"]] += 1
        if st == "New":
            unknown_counts[lid] += 1

    unique_lemmas = len(lemma_meta)
    known_count = sum(1 for m in lemma_meta.values() if m["status"] == "Known")
    learning_count = sum(1 for m in lemma_meta.values() if m["status"] in ("Learning", "Reviewing"))
    new_count = sum(1 for m in lemma_meta.values() if m["status"] == "New")

    # Content-word ratio (excluding function words & stopwords) for a fairer, more honest new-word ratio
    content_lemmas = [
        m for m in lemma_meta.values() if not _is_stopword_lemma(m["lemma"], m["pos"], lang)
    ]
    content_new = sum(1 for m in content_lemmas if m["status"] == "New")

    lexical_diversity = round(unique_lemmas / total_tokens, 3) if total_tokens else 0.0
    known_ratio = round(known_count / unique_lemmas, 3) if unique_lemmas else 0.0
    learning_ratio = round(learning_count / unique_lemmas, 3) if unique_lemmas else 0.0
    new_ratio = round(content_new / len(content_lemmas), 3) if content_lemmas else (round(new_count / unique_lemmas, 3) if unique_lemmas else 0.0)

    score = 0.0
    if speech_rate_wpm >= 135:
        score += 2.0
    elif speech_rate_wpm >= 100:
        score += 1.2
    elif speech_rate_wpm >= 70:
        score += 0.6

    if avg_words_per_sentence >= 12:
        score += 1.5
    elif avg_words_per_sentence >= 8:
        score += 0.8

    if new_ratio >= 0.7:
        score += 1.0
    elif new_ratio >= 0.4:
        score += 0.5

    if total_tokens == 0:
        estimated_level = "未知（暂无字幕）"
    elif score >= 3.5:
        estimated_level = "B2–C1 (中高级母语语速)"
    elif score >= 2.2:
        estimated_level = "B1–B2 (中级真实口语)"
    elif score >= 1.1:
        estimated_level = "A2–B1 (初中级日常)"
    else:
        estimated_level = "A1–A2 (基础入门)"

    # Rank unknown content lemmas by learning value (NOT raw occurrence count!)
    generics = _generic_words_for(lang)
    stops = _stopwords_for(lang)
    ranked_candidates: list[tuple[float, int, int]] = []
    for lid, cnt in unknown_counts.items():
        meta = lemma_meta[lid]
        lemma = meta["lemma"]
        pos = (meta["pos"] or "").upper()
        if _is_stopword_lemma(lemma, pos, lang):
            continue
        # Also skip if dominant surface form is itself a stopword (e.g. нужно->нужный, something->someth)
        dom_surface = lemma_surfaces[lid].most_common(1)[0][0] if lemma_surfaces[lid] else ""
        if dom_surface and (dom_surface in stops or dom_surface.replace("ё", "е") in stops):
            continue
        spread = len(lemma_sentences[lid])
        tf = 1.0 + math.log2(cnt)
        spread_bonus = 1.0 + 0.35 * min(spread, 8)
        pos_weight = 1.18 if pos in {"NOUN", "VERB", "INFN", "ADJF", "ADJS", "PRTF", "GRND"} else (0.95 if pos in {"ADVB", "COMP"} else 0.85)
        len_bonus = 1.0 + min(0.35, max(0, len(lemma) - 5) * 0.05)
        low_lemma = lemma.lower()
        generic_factor = 0.35 if (low_lemma in generics or low_lemma.replace("ё", "е") in generics or dom_surface in generics) else 1.0
        val_score = tf * spread_bonus * pos_weight * len_bonus * generic_factor
        ranked_candidates.append((val_score, cnt, lid))

    ranked_candidates.sort(key=lambda x: (-x[0], -x[1], lemma_meta[x[2]]["lemma"]))

    top_unknown: list[dict[str, Any]] = []
    for val_score, cnt, lid in ranked_candidates[:12]:
        meta = lemma_meta[lid]
        lemma = meta["lemma"]
        pos = meta["pos"]
        gloss_zh = meta["gloss_zh"]
        gloss_en = meta["gloss_en"]
        if not gloss_zh or (lang != "en" and not gloss_en):
            q_zh, q_en = _lookup_quick_gloss(lemma, lang, lemma=lemma, pos=pos)
            gloss_zh = gloss_zh or q_zh
            gloss_en = gloss_en or q_en
        sample_chunks, first_start_ms, sample_sentence = _find_word_collocations(
            lemma, set(lemma_surfaces[lid].keys()), sentences, lang, max_chunks=2
        )
        pos_zh = POS_LABELS_ZH.get(pos.upper(), pos) if lang == "ru" else {
            "NOUN": "名词",
            "VERB": "动词",
            "ADJF": "形容词",
            "ADVB": "副词",
            "WORD": "实词",
        }.get(pos.upper(), pos)
        top_unknown.append(
            {
                "lemma_id": lid,
                "lemma": lemma,
                "pos": pos,
                "pos_zh": pos_zh,
                "count": cnt,
                "sentence_count": len(lemma_sentences[lid]),
                "gloss_zh": gloss_zh,
                "gloss_en": gloss_en,
                "sample_chunks": sample_chunks,
                "first_start_ms": first_start_ms,
                "sample_sentence": sample_sentence,
            }
        )

    key_chunks = _extract_video_key_chunks(sentences, lang, max_chunks=10)

    return {
        "video_id": video_id,
        "language_code": lang,
        "total_tokens": total_tokens,
        "unique_word_forms": unique_word_forms,
        "unique_lemmas": unique_lemmas,
        "content_lemmas": len(content_lemmas),
        "sentence_count": sentence_count,
        "avg_words_per_sentence": avg_words_per_sentence,
        "speech_rate_wpm": speech_rate_wpm,
        "lexical_diversity": lexical_diversity,
        "known_ratio": known_ratio,
        "learning_ratio": learning_ratio,
        "new_ratio": new_ratio,
        "estimated_level": estimated_level,
        "key_chunks": key_chunks,
        "top_unknown_lemmas": top_unknown,
    }


def _normalize_expr_key(expr: str, lang: str) -> str:
    k = normalize_lookup_key(expr, lang)
    k = re.sub(r"\s*\+\s*\[?[^\]+]*\]?", "", k)
    k = re.sub(r"\s+", " ", k).strip()
    if lang == "ru":
        k = _fold_ru_yo(k)
    return k


def _extract_local_expressions(sentences: list[dict[str, Any]], lang: str) -> list[dict[str, Any]]:
    """
    Extract strictly deduplicated, high-value spoken expressions & chunks offline:
    1) Expanded curated spoken chunks, verb-government collocations, sentence frames, idioms & markers
    2) Video-specific idiomatic multi-word phrases verified against local dictionary packs (dabruks/ecdict)
    """
    adapter = get_adapter(lang)
    grouped: dict[str, dict[str, Any]] = {}

    for s in sentences:
        matches = adapter.detect_expressions(s["text_ru"] or "")
        for m in matches:
            expr = m["expression"]
            key = _normalize_expr_key(expr, lang)
            if not key:
                continue
            occ = {
                "sentence_id": s["id"],
                "start_ms": s["start_ms"],
                "matched_text": m.get("matched_text") or expr,
            }
            if key not in grouped:
                grouped[key] = {
                    "expression": expr,
                    "matched_text": occ["matched_text"],
                    "category": m["category"],
                    "register": m.get("register") or "conversational",
                    "pattern": m.get("pattern") or "",
                    "meaning_zh": m["meaning_zh"],
                    "meaning_en": m.get("meaning_en") or "",
                    "note": m.get("note") or "",
                    "source": f"local_{lang}_lexicon",
                    "sentence_id": s["id"],
                    "start_ms": s["start_ms"],
                    "sentence_text": s["text_ru"],
                    "best_quality": _sentence_quality_score(s["text_ru"]),
                    "occurrences": [occ],
                    "seen_sent_ids": {s["id"]},
                }
            else:
                g = grouped[key]
                if s["id"] not in g["seen_sent_ids"]:
                    g["seen_sent_ids"].add(s["id"])
                    g["occurrences"].append(occ)
                    q = _sentence_quality_score(s["text_ru"])
                    if q > g["best_quality"]:
                        g["best_quality"] = q
                        g["sentence_id"] = s["id"]
                        g["start_ms"] = s["start_ms"]
                        g["sentence_text"] = s["text_ru"]
                        g["matched_text"] = occ["matched_text"]

    # Supplement with video-specific local-dictionary-verified multi-word chunks not yet covered
    video_chunks = _extract_video_key_chunks(sentences, lang, max_chunks=14)
    for ch in video_chunks:
        if not ch.get("dict_verified"):
            continue
        if not ch.get("meaning_zh") and not ch.get("meaning_en"):
            continue
        # Skip proper names (e.g. "Южная Корея", "Илон Маск") from spoken expressions tab
        if ch["chunk"] and ch["chunk"][0].isupper():
            continue
        key = _normalize_expr_key(ch["chunk"], lang)
        if not key or key in grouped:
            continue
        # Skip if substring or aspect/stem duplicate of an already curated expression (e.g. обратить/обращать внимание)
        ch_stems = {w[:4] for w in key.split() if len(w) >= 4}
        is_dup = False
        for gk in grouped:
            if key in gk or gk in key:
                is_dup = True
                break
            gk_stems = {w[:4] for w in gk.split() if len(w) >= 4}
            if len(ch_stems) >= 2 and ch_stems == gk_stems:
                is_dup = True
                break
        if is_dup:
            continue
        cat = "动词搭配" if ch["chunk_type"] == "动词搭配" else "本片地道表达"
        grouped[key] = {
            "expression": ch["chunk"],
            "matched_text": ch["occurrences"][0]["matched_text"] if ch.get("occurrences") else ch["chunk"],
            "category": cat,
            "register": "conversational",
            "pattern": "",
            "meaning_zh": ch["meaning_zh"],
            "meaning_en": ch["meaning_en"],
            "note": f"本片真实语境出现 {ch['count']} 次，建议连同例句整块跟读记忆",
            "source": f"local_{lang}_dict_chunk",
            "sentence_id": ch["sentence_id"],
            "start_ms": ch["start_ms"],
            "sentence_text": ch["sentence_text"],
            "best_quality": 1.0,
            "occurrences": ch.get("occurrences") or [
                {"sentence_id": ch["sentence_id"], "start_ms": ch["start_ms"], "matched_text": ch["chunk"]}
            ],
            "seen_sent_ids": {o["sentence_id"] for o in (ch.get("occurrences") or [])} or {ch["sentence_id"]},
        }

    # Build clean output items sorted by learning value (substantive frames/collocations before filler words)
    items: list[dict[str, Any]] = []
    for g in grouped.values():
        occ_list = g["occurrences"]
        items.append(
            {
                "sentence_id": g["sentence_id"],
                "start_ms": g["start_ms"],
                "sentence_text": g["sentence_text"],
                "expression": g["expression"],
                "matched_text": g["matched_text"],
                "category": g["category"],
                "register": g["register"],
                "pattern": g["pattern"],
                "meaning_zh": g["meaning_zh"],
                "meaning_en": g["meaning_en"],
                "note": g["note"],
                "source": g["source"],
                "occurrence_count": len(occ_list),
                "occurrences": occ_list[:6],
            }
        )

    items.sort(
        key=lambda it: (
            CATEGORY_PRIORITY.get(it["category"], 6),
            -min(it["occurrence_count"], 5),
            it["start_ms"],
        )
    )
    return items


def _video_expressions_cache_key(
    video_id: int,
    sentences: list[dict[str, Any]],
    provider: dict[str, Any],
) -> str:
    h = hashlib.sha256()
    h.update(f"{video_id}|{len(sentences)}|".encode("utf-8"))
    for s in sentences[:200]:
        h.update(f"{s['id']}:{s['text_ru']}\n".encode("utf-8"))
    raw = "|".join(
        [
            "video_expressions_ai",
            str(video_id),
            h.hexdigest()[:20],
            str(provider.get("id") or ""),
            str(provider.get("model") or ""),
            INSIGHTS_PROMPT_VERSION,
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _read_ai_expr_cache(cache_key: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT result_json FROM translation_cache WHERE cache_key = ?",
            (cache_key,),
        ).fetchone()
    if not row or not row["result_json"]:
        return None
    try:
        data = json.loads(row["result_json"])
        if isinstance(data, dict) and isinstance(data.get("expressions"), list):
            return data
    except Exception:
        return None
    return None


def _write_ai_expr_cache(
    cache_key: str,
    lang: str,
    video_id: int,
    provider: dict[str, Any],
    payload: dict[str, Any],
    token_usage: dict[str, Any],
) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO main.translation_cache (
                cache_key, source_lang, source_text, lemma, context_hash, target_lang,
                provider_id, model, prompt_version, translation_type,
                result_json, token_usage_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cache_key,
                lang,
                f"video:{video_id}",
                "",
                "",
                "zh-CN",
                str(provider.get("id") or "ai"),
                str(provider.get("model") or ""),
                INSIGHTS_PROMPT_VERSION,
                "video_expressions_ai",
                json.dumps(payload, ensure_ascii=False),
                json.dumps(token_usage, ensure_ascii=False),
                utc_now(),
            ),
        )


def _sample_sentences_for_ai(sentences: list[dict[str, Any]], max_lines: int = 85) -> list[dict[str, Any]]:
    """Evenly sample rich dialogue lines across the video for fast, focused LLM chunk breakdown."""
    clean_pool = [
        s for s in sentences if len((s["text_ru"] or "").split()) >= 4 and not _NOISE_TAG_RE.fullmatch((s["text_ru"] or "").strip())
    ]
    pool = clean_pool if len(clean_pool) >= 12 else sentences
    if len(pool) <= max_lines:
        return pool
    step = len(pool) / max_lines
    return [pool[int(i * step)] for i in range(max_lines)]


async def _extract_ai_expressions(
    video_id: int,
    title: str,
    lang: str,
    sentences: list[dict[str, Any]],
    provider: dict[str, Any],
    force_refresh: bool = False,
) -> tuple[list[dict[str, Any]], str, bool]:
    """
    Video-adaptive AI spoken chunk breakdown (inspired by lexical-chunking & AnSir's authentic dialogue dissection).
    Always grounds every returned item against actual verbatim sentences & timestamps in this video.
    """
    cache_key = _video_expressions_cache_key(video_id, sentences, provider)
    if not force_refresh:
        cached = _read_ai_expr_cache(cache_key)
        if cached:
            return cached["expressions"], str(cached.get("summary") or ""), True

    lang_label = {"ru": "俄语", "es": "西班牙语", "en": "英语"}.get(lang, lang)
    sampled = _sample_sentences_for_ai(sentences)
    sent_by_id = {int(s["id"]): s for s in sentences}
    transcript_block = "\n".join(f"[{s['id']}] {s['text_ru']}" for s in sampled)

    system_prompt = (
        f"你是一位精通「词块学习法 (Lexical Chunks)」与真实原声口语拆解的{lang_label}母语精听教练。"
        "你擅长从真实播客、访谈、Vlog 原声中提炼母语者脱口而出的地道词块、动词支配搭配、可替换句型框架与情景表达，帮助中文学习者摆脱死背孤立单词和中式直译。\n"
        "严格要求：\n"
        "1. 根据本视频的实际题材、语域与真实对白，灵活划分 3-5 个贴合本片的中文表达分类（例如：观点交锋、高频动词搭配、可套用句型框架、地道习语隐喻、情景表达等），不要套用死板空洞的标签。\n"
        "2. 提炼 10-16 条高价值、绝不重复的真实表达/词块。严禁提取孤立的虚词、连词、代词或低价值口水填充词（除非它们组成了有价值的固定句式或词块）。\n"
        "3. 每条表达必须真实出现在下方带编号的原句中，sentence_id 必须是原句编号，matched_text 必须是该句中的原词片段。\n"
        "4. 如果该表达可举一反三造句，请填写 pattern（如：столкнуться с + [第五格] / Вы даже не представляете, + [从句]）；否则留空字符串。\n"
        "5. note 用一句凝练的大白话讲清母语直觉、使用场景或如何避开中式思维。\n"
        "只输出严格合法的 JSON 对象，不要 markdown 代码块或额外文字：\n"
        '{"summary":"用一句话概括本片口语风格与最值得掌握的表达方向",'
        '"expressions":[{"expression":"规范词块形式","matched_text":"原句中出现的片段","sentence_id":123,'
        '"category":"灵活中文分类","register":"informal|conversational|neutral|formal",'
        '"pattern":"可替换句型骨架或空字符串","meaning_zh":"地道中文释义","meaning_en":"简明英文对应(英语视频留空)",'
        '"note":"一句实战用法/母语直觉提示"}]}'
    )
    user_prompt = f"视频标题：{title}\n语言：{lang_label}\n原声字幕抽样（[句ID] 原文）：\n{transcript_block}"

    base = provider["base_url"].rstrip("/")
    url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if provider.get("api_key"):
        headers["Authorization"] = f"Bearer {provider['api_key']}"
    body = {
        "model": provider["model"],
        "temperature": 0.25,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }

    timeout = max(35.0, float(provider.get("timeout_sec", 30)))
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with post_chat(client, provider, url, headers, body) as data:
                content = data["choices"][0]["message"]["content"].strip()
                usage = data.get("usage") or {}
    except Exception as exc:
        raise TranslationError(error_message(exc)) from exc

    if "</think>" in content:
        content = content.split("</think>", 1)[1].strip()
    if content.startswith("```"):
        lines = content.splitlines()
        content = "\n".join(lines[1:-1] if lines[-1].startswith("```") else lines[1:]).strip()
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise TranslationError("模型返回的表达拆解不是合法 JSON，请重试。") from exc

    raw_items = parsed.get("expressions") if isinstance(parsed, dict) else None
    if not isinstance(raw_items, list):
        raise TranslationError("模型未返回有效的表达列表，请重试。")

    summary = str(parsed.get("summary") or "").strip() if isinstance(parsed, dict) else ""

    # Strictly ground & deduplicate every AI-returned item against real sentences in the video
    verified: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        expr = str(raw.get("expression") or "").strip()
        matched = str(raw.get("matched_text") or "").strip()
        meaning_zh = str(raw.get("meaning_zh") or "").strip()
        if not expr or not meaning_zh:
            continue
        key = _normalize_expr_key(expr, lang)
        if not key or key in seen_keys:
            continue

        # Locate grounded occurrences across ALL sentences of the video
        search_terms = [t for t in (matched, expr) if t and len(t) >= 2]
        occ_list: list[dict[str, Any]] = []
        primary_sent: dict[str, Any] | None = None
        claimed_id = raw.get("sentence_id")
        if isinstance(claimed_id, int) and claimed_id in sent_by_id:
            cand_s = sent_by_id[claimed_id]
            low_s = (cand_s["text_ru"] or "").lower()
            if any(t.lower() in low_s for t in search_terms):
                primary_sent = cand_s

        # Scan all sentences to collect every actual timestamp occurrence (and rescue primary_sent if ID shifted)
        needle = (matched or expr).lower()
        needle_alt = expr.lower()
        for s in sentences:
            low_s = (s["text_ru"] or "").lower()
            hit_text = ""
            if needle in low_s:
                hit_text = matched or expr
            elif needle_alt in low_s:
                hit_text = expr
            if hit_text:
                occ_list.append(
                    {
                        "sentence_id": s["id"],
                        "start_ms": s["start_ms"],
                        "matched_text": hit_text,
                    }
                )
                if primary_sent is None:
                    primary_sent = s

        # Fallback: if model gave a valid sentence_id with at least 1 overlapping content stem, accept that sentence
        if primary_sent is None and isinstance(claimed_id, int) and claimed_id in sent_by_id:
            cand_s = sent_by_id[claimed_id]
            low_s = (cand_s["text_ru"] or "").lower()
            stems = [w[:4] for w in re.findall(r"[А-Яа-яЁёA-Za-zÁÉÍÓÚÜÑáéíóúüñ]{4,}", expr.lower())]
            if stems and any(st in low_s for st in stems):
                primary_sent = cand_s
                occ_list.append(
                    {
                        "sentence_id": cand_s["id"],
                        "start_ms": cand_s["start_ms"],
                        "matched_text": matched or expr,
                    }
                )

        if primary_sent is None:
            # Drop hallucinated items not grounded in the video
            continue

        if not occ_list:
            occ_list.append(
                {
                    "sentence_id": primary_sent["id"],
                    "start_ms": primary_sent["start_ms"],
                    "matched_text": matched or expr,
                }
            )

        seen_keys.add(key)
        meaning_en = "" if lang == "en" else str(raw.get("meaning_en") or "").strip()
        verified.append(
            {
                "sentence_id": primary_sent["id"],
                "start_ms": primary_sent["start_ms"],
                "sentence_text": primary_sent["text_ru"],
                "expression": expr,
                "matched_text": matched or occ_list[0]["matched_text"],
                "category": str(raw.get("category") or "地道表达").strip()[:24],
                "register": str(raw.get("register") or "conversational").strip(),
                "pattern": str(raw.get("pattern") or "").strip(),
                "meaning_zh": meaning_zh,
                "meaning_en": meaning_en,
                "note": str(raw.get("note") or "").strip(),
                "source": f"ai_{provider.get('model') or 'llm'}",
                "occurrence_count": len(occ_list),
                "occurrences": occ_list[:6],
            }
        )

    if not verified:
        raise TranslationError("模型未能从本片原句中提取出有效表达，已保留本地词块结果。")

    payload = {"summary": summary, "expressions": verified}
    token_usage = {
        "prompt_tokens": int(usage.get("prompt_tokens") or 0) if isinstance(usage, dict) else 0,
        "completion_tokens": int(usage.get("completion_tokens") or 0) if isinstance(usage, dict) else 0,
        "total_tokens": int(usage.get("total_tokens") or 0) if isinstance(usage, dict) else 0,
    }
    _write_ai_expr_cache(cache_key, lang, video_id, provider, payload, token_usage)
    return verified, summary, False


def _summarize_categories(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts: Counter[str] = Counter()
    order: list[str] = []
    for it in items:
        cat = str(it.get("category") or "地道表达")
        if cat not in counts:
            order.append(cat)
        counts[cat] += 1
    return [{"name": name, "count": counts[name]} for name in order]


async def build_video_expressions(
    video_id: int,
    *,
    mode: str = "auto",
    force_refresh: bool = False,
) -> dict[str, Any] | None:
    """
    Extract deduplicated, flexibly categorized spoken expressions & chunks for a video.
    - mode="local": instant deterministic offline extraction (curated spoken chunks + local dict phrase hits)
    - mode="auto": returns cached AI breakdown if user previously ran AI for this video; else instant local
    - mode="ai": runs video-adaptive AI deep breakdown (cached in SQLite) using configured provider
    """
    with get_conn() as conn:
        vid = conn.execute(
            "SELECT id, title, language_code FROM videos WHERE id = ?",
            (video_id,),
        ).fetchone()
        if not vid:
            return None
        v_lang = (vid["language_code"] or "ru").strip().lower()
        v_title = str(vid["title"] or "")
        sentences = [
            dict(r)
            for r in conn.execute(
                "SELECT id, start_ms, text_ru FROM sentences WHERE video_id = ? ORDER BY seq_index ASC",
                (video_id,),
            ).fetchall()
        ]

    provider = get_active_provider()
    ai_available = provider_ready(provider)
    used_mode = "local"
    summary = ""
    cache_hit = False
    ai_error = ""

    if mode == "ai":
        if not ai_available or not provider:
            raise TranslationError("尚未配置可用的 AI 模型，请在设置中添加模型后再使用 AI 语境拆解。")
        items, summary, cache_hit = await _extract_ai_expressions(
            video_id, v_title, v_lang, sentences, provider, force_refresh=force_refresh
        )
        used_mode = "ai"
    elif mode == "auto" and ai_available and provider and not force_refresh:
        cache_key = _video_expressions_cache_key(video_id, sentences, provider)
        cached = _read_ai_expr_cache(cache_key)
        if cached:
            items = cached["expressions"]
            summary = str(cached.get("summary") or "")
            used_mode = "ai"
            cache_hit = True
        else:
            items = _extract_local_expressions(sentences, v_lang)
    else:
        items = _extract_local_expressions(sentences, v_lang)

    return {
        "video_id": video_id,
        "language_code": v_lang,
        "mode": used_mode,
        "ai_available": ai_available,
        "cache_hit": cache_hit,
        "summary": summary,
        "ai_error": ai_error,
        "count": len(items),
        "categories": _summarize_categories(items),
        "expressions": items,
    }
