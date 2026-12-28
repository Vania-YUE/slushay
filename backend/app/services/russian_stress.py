"""Strict surface-form stress resolution. Context only filters attested readings."""

import hashlib
import json
import re
import sqlite3
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from app.db import get_db_path, utc_now

LEXICON = Path(__file__).resolve().parents[3] / "data/ru_stress_lexicon.db"


def get_stress_lexicon_path() -> Path:
    candidate = get_db_path().parent / "ru_stress_lexicon.db"
    if candidate.exists():
        return candidate
    return LEXICON
SOURCE = "OpenRussian (CC BY-SA 4.0)"
# Bump RULES_VERSION whenever orthography, homograph, or stress-resolution rules change
# so upgraded users automatically bypass stale rows in stress_cache.
RULES_VERSION = "yo-v1"
ACUTE = "\u0301"
VOWELS = "аеёиоуыэюя"


def plain(word):
    return word.lower().replace(ACUTE, "")


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest() if text else ""


def links(word):
    q = quote(plain(word))
    urls = {
        "Грамота.ру": f"https://gramota.ru/poisk?query={q}",
        "Академос (РАН)": f"https://orfo.ruslang.ru/search/word?query={q}",
        "OpenRussian": f"https://en.openrussian.org/ru/{q}",
        "Викисловарь": f"https://ru.wiktionary.org/wiki/{q}",
    }

    return [
        dict(id=name, name=name, kind="stress", url=url) for name, url in urls.items()
    ]


def positions(form):
    return [
        i
        for i, c in enumerate(form)
        if c == "ё" or (c in VOWELS and form[i + 1 : i + 2] == ACUTE)
    ]


def render(surface, form):
    raw = surface.replace(ACUTE, "")
    return (
        "".join(c.upper() if raw[i].isupper() else c for i, c in enumerate(plain(form)))
        if "ё" in form and ACUTE not in form
        else "".join(
            c + (ACUTE if i in positions(form) else "") for i, c in enumerate(raw)
        )
    )


# Two-syllable homographs: evidence for first vs second syllable.
CUES = {}
for group, first, last in [
    (
        "замок замка замку замком замке замки",
        "рыцар|башн|корол|средневек|холм|старин|крепост|дворец|принцесс|экскурс",
        "ключ|двер|навесн|отпер|запер|слом|отмыч|закры|откры",
    ),
    (
        "мука муки муку",
        "терпеть|страдан|пытк|мучен|невыносим|сущая|настоящая|страшная|ужасная",
        "пшенич|хлеб|тест[оа]|пирог|блин|килограмм|просе|выпеч|ржан|печень|пекар",
    ),
    (
        "плачу",
        r"слез|плачу(?:\s+\w+)?\s+от\b|из-за\b|от\s+(?:счаст|радост|бол|обид|гор|смех|страх|устал|бессил|злост|умилен)|груст|обид|счаст|боли|горя|радост|рыда",
        r"(?<!из-)за\s+(?:квартир|жиль|комнат|дом|аренд|свет|газ|вод|интернет|телефон|проезд|билет|обед|ужин|завтрак|кофе|еду|товар|покупк|заказ|доставк|услуг|ремонт|лечен|работ|учеб|обучен|курс|вс[её]|эт[оу])|плачу(?:\s+\w+)?\s+за\s+|налог|аренд|рубл|доллар|евро|кредит|ипотек|счет|деньг|карт(?:ой|очк)|наличн|штраф|пошлин|тариф",
    ),
    (
        "стоит стоят стою",
        "сколько|рубл|евро|доллар|дорого|дешево|цена|денег|копеек",
        "сто(?:ит|ят|ю) (?:у |на |в |возле|перед|около|за |под |рядом)|посреди|углу",
    ),
    (
        "уже",
        "ширин|шире|уже чем|уже этой|уже той|стала уже|стал уже|гораздо уже|улиц|дорог|тропинк|коридор|проход|соседн",
        "давно|пришел|пришла|готов|закончил|поздно|сделал|домой|уехал|пора|вечер|уже не |уже был|уже здесь|уже дома|уже знаю",
    ),
    ("атлас", "карт|географ|мира|дорог|анатом", "ткан|плать|шелк|сшит|лент"),
    ("белки", "дерев|орех|лесу", "пищ|аминокис|жиры"),
    ("стрелки", "часов|циферблат", "меткие|стреля"),
    ("духи", "злые|предков", "аромат|француз|пахнут"),
    ("кружки", "ча[йяю]|кофе", "школьн|секци"),
    ("полки", "книж|книг", "военн|армии"),
    ("трусы", "боятся|испугал", "белье|надеть"),
    ("орган", "власти|тела", "собор|музык|играет"),
    ("ирис", "цветок|саду", "конфет|сладк"),
    ("хлопок", "ткан|растет", "громк|раздался"),
    ("парить", "бане|ноги", "воздух|небе"),
    ("писать", "горшок", "письм|текст|книг|стать|стих"),
    ("дорога", "ведет|железн|длинн", "дорога мне|мне дорога"),
    ("дома", "остался|сижу|осталась", "новые|высокие|строят"),
    ("все", "люди|пришли", "все хорошо|все равно"),
]:
    for key in group.split():
        CUES[key] = first, last


@lru_cache(maxsize=16384)
def slots(word):
    from .russian_nlp import get_analyzer

    result = set()
    for p in get_analyzer().parse(word):
        tag = p.tag
        if tag.POS == "NOUN":
            case = {
                "nomn": "nom",
                "gent": "gen",
                "accs": "acc",
                "datv": "dat",
                "ablt": "inst",
                "loct": "prep",
            }.get(tag.case)
            result.add(
                (p.normal_form, ("pl_" if tag.number == "plur" else "sg_") + str(case))
            )
        if tag.POS == "VERB" and tag.tense == "past":
            result.add(
                (
                    p.normal_form,
                    "past_"
                    + {"masc": "m", "femn": "f", "neut": "n"}.get(tag.gender, "pl"),
                )
            )
    return result


def contextual(word, sentence, rows):
    text = plain(sentence).replace("ё", "е").replace(",", "")
    if len(re.findall(r"\b" + re.escape(word) + r"\b", text)) != 1:
        return rows
    if word in CUES:
        hits = [
            bool(re.search(r"\b(?:" + pattern + ")", text)) for pattern in CUES[word]
        ]
        if sum(hits) == 1:
            if word == "все":
                return [r for r in rows if ("ё" in r["stressed"]) == hits[1]]
            vowels = [i for i, c in enumerate(word) if c in VOWELS]
            return [
                r
                for r in rows
                if (word != "плачу" or r["pos"] == "verbs")
                and (
                    word != "уже"
                    or (r["pos"] == "others" if hits[1] else r["pos"] == "adjectives")
                )
                and positions(r["stressed"]) == [vowels[-1 if hits[1] else 0]]
            ]
    wanted = ()
    if re.search(
        r"\b(?:нет|без|из|для|около|возле|у|с|стакан|бутылка|капля|выпил|немного|много|мало|край|центр|цвет|конца|до|от|после|выпить|хочу|дай|чистой)\s+"
        + word
        + r"\b",
        text,
    ):
        wanted = ("sg_gen",)
    elif re.search(
        r"\b(?:эти|мои|свои|все|обе|чистые|новые|большие|поднял|подними|подняла|вымыл|мыть|мыли|открыл|открыла|открыты|открой|морские|минеральные|высокие|красивые)\s+"
        + word
        + r"\b|\b"
        + word
        + r" (?:были|открыты|болят|дрожат|текут|вверх|чистые)",
        text,
    ):
        wanted = ("pl_nom", "pl_acc")
    elif word == "начала" and re.search(
        r"\b(она|девушка|мама|я|ты) начала\b|начала (?:работать|читать|говорить)", text
    ):
        wanted = ("past_f",)
    elif word in ("вода", "стена", "душа") and re.search(
        r"\b(эта|моя|холодная|чистая|горячая|питьевая) "
        + word
        + r"\b|\b"
        + word
        + " (?:была|течет|кипит|холодная)",
        text,
    ):
        wanted = ("sg_nom",)
    elif word == "начал" and re.search(
        r"\b(?:он|я|ты|недавно) начал\b|начал (?:читать|говорить|работать)", text
    ):
        wanted = ("past_m",)
    elif word == "жила" and "она жила" in text:
        wanted = ("past_f",)
    if wanted:
        return [
            r
            for r in rows
            if r["slot"] in wanted and (r["lemma"], r["slot"]) in slots(word)
        ]
    return rows


@lru_cache(maxsize=2)
def dictionary(path, version):
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, check_same_thread=False)
    db.row_factory = sqlite3.Row
    return db


@lru_cache(maxsize=32768)
def candidates(path, version, word):
    if not version:
        return []
    rows = dictionary(path, version).execute(
        "SELECT * FROM lexicon_forms WHERE normalized=? ORDER BY slot='accented'",
        (word.replace("ё", "е"),),
    )
    return [
        r
        for r in rows
        if ("ё" not in word or word == r["surface_lower"])
        and len(positions(r["stressed"])) == 1
    ]


class RussianStressResolver:
    def __init__(self, conn=None, lexicon_path=None):
        self.conn = conn
        self.path = Path(lexicon_path if lexicon_path is not None else get_stress_lexicon_path()).resolve()
        self.version = str(self.path.stat().st_mtime_ns) if self.path.exists() else ""

    def resolve_batch(self, words, sentence="", *, refresh=False):
        results = {}
        output = []
        for item in words:
            args = (
                (item, sentence, "")
                if isinstance(item, str)
                else (
                    item["surface"],
                    item.get("sentence", sentence),
                    item.get("lemma") or "",
                )
            )
            if args not in results:
                results[args] = self.resolve_word(*args, refresh=refresh)
            output.append(results[args])
        return output

    def resolve_word(self, surface, sentence="", lemma="", *, refresh=False):
        word = plain(surface)
        lemma = plain(lemma)
        ctx = digest(sentence)
        # Include RULES_VERSION so rule upgrades invalidate previously cached UNKNOWN rows.
        key = digest(json.dumps([surface, lemma, ctx, self.version, RULES_VERSION, 1]))
        if (
            not lemma
            and self.conn is not None
            and self.conn.execute(
                "SELECT 1 FROM stress_overrides WHERE normalized_surface=? AND lemma!=''",
                (word,),
            ).fetchone()
        ):
            base = RussianStressResolver(lexicon_path=self.path).resolve_word(
                surface, sentence
            )
            lemmas = {a["lemma"] for a in base["alternatives"]}
            lemma = base["lemma"] or (lemmas.pop() if len(lemmas) == 1 else "")
        if self.conn is not None:
            override = self.conn.execute(
                """
                SELECT * FROM stress_overrides WHERE normalized_surface=? AND (lemma IN ('',?) OR (context_hash=? AND context_hash!='' AND ?=''))
                AND context_hash IN ('',?) ORDER BY context_hash DESC, lemma DESC LIMIT 1
            """,
                (word, lemma, ctx, lemma, ctx),
            ).fetchone()
            if override:
                return self.result(
                    surface,
                    override["lemma"] or lemma,
                    override["stressed_form"],
                    "manual",
                    str(override["id"]),
                )
            if not refresh:
                hit = self.conn.execute(
                    "SELECT result_json FROM stress_cache WHERE cache_key=?", (key,)
                ).fetchone()
                if hit:
                    return json.loads(hit[0])
        rows = candidates(self.path, self.version, word)
        if lemma and any(r["lemma"] == lemma for r in rows):
            rows = [r for r in rows if r["lemma"] == lemma]
        conflicting_mark = bool(
            ACUTE in surface
            and rows
            and not any(r["stressed"] == surface.lower() for r in rows)
        )
        if ACUTE in surface:
            rows = [r for r in rows if r["stressed"] == surface.lower()]
        if sentence and len({r["stressed"] for r in rows}) > 1:
            rows = contextual(word, sentence, rows) or rows
        choices = {}
        for r in rows:
            ref = (
                r["ref"]
                if r["ref"].startswith("https")
                else f"openrussian:{r['pos']}:{r['lemma']}:{r['slot']}"
            )
            choices.setdefault(
                r["stressed"],
                dict(
                    stressedForm=render(surface, r["stressed"]),
                    lemma=r["lemma"],
                    pos=r["pos"],
                    gramTag=r["slot"],
                    source=SOURCE,
                    sourceReference=ref,
                ),
            )
        if len(choices) == 1:
            form, info = next(iter(choices.items()))
            result = self.result(
                surface, info["lemma"], form, SOURCE, info["sourceReference"]
            )
        elif not choices and word.count("ё") == 1 and ACUTE not in surface:
            # Russian orthography guarantee: a single 'ё' in a word is always stressed,
            # even when the offline OpenRussian stress lexicon has not been built yet.
            result = self.result(
                surface, lemma, word, "Russian Orthography (ё rule)", "rule:yo"
            )
        else:
            result = self.result(surface, lemma, "", SOURCE if rows else "", "")
            if choices:
                same = len({(r["lemma"], r["slot"], r["ref"]) for r in rows}) == 1
                result.update(
                    confidence="MULTIPLE_ACCEPTED" if same else "AMBIGUOUS",
                    ambiguous=not same,
                    alternatives=list(choices.values()),
                )
        if conflicting_mark:
            result["conflict"] = "Input stress differs from OpenRussian"
        if self.conn is not None:
            self.conn.execute(
                "INSERT OR REPLACE INTO main.stress_cache (cache_key,surface,lemma,context_hash,lexicon_version,result_json,created_at) VALUES(?,?,?,?,?,?,?)",
                (
                    key,
                    word,
                    lemma,
                    ctx,
                    self.version,
                    json.dumps(result, ensure_ascii=False),
                    utc_now(),
                ),
            )
        return result

    @staticmethod
    def result(surface, lemma, form, source, ref):
        offsets = [i for i, c in enumerate(surface) if c != ACUTE]
        return dict(
            surface=surface,
            lemma=lemma,
            stressedForm=render(surface, form) if form else "",
            stressPositions=[offsets[i] for i in positions(form)],
            source=source,
            sourceReference=ref,
            confidence="VERIFIED" if form else "UNKNOWN",
            ambiguous=False,
            alternatives=[],
            conflict=None,
            yoRestored="ё" in form and "ё" not in plain(surface),
        )


def persist(conn, detail, token_id=None, form_id=None):
    fields = """stress_confidence=?,stress_source=?,stress_source_ref=?,stress_positions_json=?,
                stress_alternatives_json=?,stress_conflict=? WHERE user_id=current_user_id() AND id=?"""
    values = (
        detail["stressedForm"],
        detail["confidence"].lower(),
        detail["source"],
        detail["sourceReference"],
        json.dumps(detail["stressPositions"]),
        json.dumps(detail["alternatives"], ensure_ascii=False),
        detail["conflict"] or "",
    )
    if token_id:
        conn.execute(
            "UPDATE main.token_occurrences SET stressed_surface=?," + fields,
            (*values, token_id),
        )
    if form_id:
        conn.execute(
            "UPDATE main.word_forms SET stressed_form=?," + fields, (*values, form_id)
        )


def refresh_tokens(conn, *, video_id=None, word=None, preview=False):
    where = "t.video_id=?" if video_id is not None else "t.normalized=?"
    rows = [
        dict(r)
        for r in conn.execute(
            """
        SELECT t.id,t.surface,t.word_form_id,s.text_ru sentence FROM token_occurrences t
        JOIN sentences s ON s.id=t.sentence_id JOIN videos v ON v.id=t.video_id

        WHERE v.language_code='ru' AND NOT t.is_punctuation AND """
            + where,
            (video_id if video_id is not None else word,),
        )
    ]
    resolver = RussianStressResolver(conn)
    results = resolver.resolve_batch(rows, refresh=True)
    if not preview:
        forms = {}
        for row, detail in zip(rows, results):
            persist(conn, detail, row["id"])
            forms[row["word_form_id"]] = row["surface"]
        if word:
            forms.update(
                conn.execute(
                    "SELECT id,surface FROM word_forms WHERE normalized=? AND language_code='ru'",
                    (word,),
                )
            )
        for fid, surface in forms.items():
            if fid:
                persist(conn, resolver.resolve_word(surface, refresh=True), form_id=fid)
    return len({plain(r["surface"]) for r in rows}), results
