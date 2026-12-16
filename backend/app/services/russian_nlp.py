from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

import pymorphy3

# Preserve Cyrillic + combining acute accent (\u0301) + hyphenated Russian words (по-русски)
TOKEN_RE = re.compile(
    r"[А-Яа-яЁёA-Za-z0-9]+(?:[\u0301\u0300\u0308\-][А-Яа-яЁёA-Za-z0-9]+)*[\u0301]?|[^\s]",
    re.UNICODE,
)
CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")
COMBINING_ACCENT_RE = re.compile(r"[\u0301\u0300]")

POS_LABELS_ZH = {
    "NOUN": "名词",
    "ADJF": "形容词(全)",
    "ADJS": "形容词(短)",
    "COMP": "比较级",
    "VERB": "动词",
    "INFN": "动词不定式",
    "PRTF": "形动词(全)",
    "PRTS": "形动词(短)",
    "GRND": "副动词",
    "NUMR": "数词",
    "ADVB": "副词",
    "NPRO": "代词",
    "PRED": "谓语副词",
    "PREP": "前置词",
    "CONJ": "连词",
    "PRCL": "语气词",
    "INTJ": "感叹词",
}

CASE_LABELS_ZH = {
    "nomn": "第一格(主格)",
    "gent": "第二格(生格)",
    "datv": "第三格(与格)",
    "accs": "第四格(宾格)",
    "ablt": "第五格(工具格)",
    "loct": "第六格(前置格)",
    "voct": "呼格",
    "gen2": "第二生格",
    "acc2": "第二宾格",
    "loc2": "第二前置格",
}

GENDER_LABELS_ZH = {"masc": "阳性", "femn": "阴性", "neut": "中性"}
NUMBER_LABELS_ZH = {"sing": "单数", "plur": "复数"}
TENSE_LABELS_ZH = {"past": "过去时", "pres": "现在时", "futr": "将来时"}
PERSON_LABELS_ZH = {"1per": "第一人称", "2per": "第二人称", "3per": "第三人称"}
ASPECT_LABELS_ZH = {"perf": "完成体", "impf": "未完成体"}

# Built-in lightweight offline core Russian glossary for instant hover without API key
OFFLINE_GLOSSARY: dict[str, dict[str, str]] = {
    "человек": {"zh": "人；人类", "en": "person, human", "stress": "челове́к"},
    "познакомиться": {"zh": "认识；结识（完成体）", "en": "to get acquainted, meet (pf.)", "stress": "познако́миться"},
    "интересный": {"zh": "有趣的；有意思的", "en": "interesting", "stress": "интере́сный"},
    "москва": {"zh": "莫斯科", "en": "Moscow", "stress": "Москва́"},
    "жить": {"zh": "居住；生活", "en": "to live", "stress": "жить"},
    "много": {"zh": "许多；很多", "en": "many, much, a lot", "stress": "мно́го"},
    "оказаться": {"zh": "处于；发觉自己处于；结果是（完成体）", "en": "to turn out, find oneself (pf.)", "stress": "оказа́ться"},
    "сложный": {"zh": "复杂的；棘手的", "en": "complex, difficult", "stress": "сло́жный"},
    "ситуация": {"zh": "情况；局势；处境", "en": "situation", "stress": "ситуа́ция"},
    "хорошо": {"zh": "好；很好地", "en": "well, good", "stress": "хорошо́"},
    "говорить": {"zh": "说；讲（未完成体）", "en": "to speak, say (impf.)", "stress": "говори́ть"},
    "по-русски": {"zh": "用俄语；俄式地", "en": "in Russian", "stress": "по-ру́сски"},
    "платить": {"zh": "支付；付钱（未完成体）", "en": "to pay (impf.)", "stress": "плати́ть"},
    "плакать": {"zh": "哭；哭泣（未完成体）", "en": "to cry, weep (impf.)", "stress": "пла́кать"},
    "плач": {"zh": "哭声；啼哭", "en": "crying, weeping", "stress": "плач"},
    "квартира": {"zh": "公寓；套房", "en": "apartment, flat", "stress": "кварти́ра"},
    "счастие": {"zh": "幸福；快乐", "en": "happiness", "stress": "сча́стье"},
    "счастье": {"zh": "幸福；快乐", "en": "happiness", "stress": "сча́стье"},
    "слушать": {"zh": "听；倾听", "en": "to listen", "stress": "слу́шать"},
    "язык": {"zh": "语言；舌头", "en": "language, tongue", "stress": "язы́к"},
    "русский": {"zh": "俄语的；俄罗斯的", "en": "Russian", "stress": "ру́сский"},
    "учить": {"zh": "学习；教", "en": "to study, learn, teach", "stress": "учи́ть"},
    "падеж": {"zh": "格（语法）", "en": "grammatical case", "stress": "паде́ж"},
    "привыкнуть": {"zh": "习惯（完成体）", "en": "to get used to (pf.)", "stress": "привы́кнуть"},
    "разобраться": {"zh": "弄明白；解决（完成体）", "en": "to sort out, figure out (pf.)", "stress": "разобра́ться"},
    "носитель": {"zh": "母语者；载体", "en": "native speaker, carrier", "stress": "носи́тель"},
    "короткий": {"zh": "短的（口语 короче：总之）", "en": "short (colloq. короче: in short)", "stress": "коро́ткий"},
    "короче": {"zh": "总之；长话短说（口语）", "en": "in short, anyway (colloq.)", "stress": "коро́че"},
    "честно": {"zh": "诚实地；说实话", "en": "honestly", "stress": "че́стно"},
    "живой": {"zh": "活的；鲜活的", "en": "living, lively", "stress": "живо́й"},
    "речь": {"zh": "言语；口语；演讲", "en": "speech", "stress": "речь"},
    "день": {"zh": "天；白天", "en": "day", "stress": "день"},
    "месяц": {"zh": "月；月亮", "en": "month, moon", "stress": "ме́сяц"},
    "конец": {"zh": "末尾；结束", "en": "end", "stress": "коне́ц"},
    "центр": {"zh": "中心", "en": "center", "stress": "центр"},
    "давно": {"zh": "很久以前；早就", "en": "long ago, for a long time", "stress": "давно́"},
    "недавно": {"zh": "不久前；最近", "en": "recently", "stress": "неда́вно"},
    "тяжело": {"zh": "沉重地；艰难地", "en": "hard, difficult, heavily", "stress": "тяжело́"},
    "сначала": {"zh": "起初；一开始", "en": "at first, initially", "stress": "снача́ла"},
    "потом": {"zh": "然后；后来", "en": "then, afterwards", "stress": "пото́м"},
    "прям": {"zh": "简直；真（口语，= прямо）", "en": "literally, straight up (colloq.)", "stress": "прям"},
    "ну": {"zh": "嗯；那；嘛（语气词）", "en": "well, come on (particle)", "stress": "ну"},
}

# Unambiguous high-confidence Russian stress forms (surface or lemma -> stressed lowercase)
RU_STRESS_LEXICON: dict[str, str] = {
    "познакомился": "познако́мился",
    "познакомилась": "познако́милась",
    "познакомились": "познако́мились",
    "интересным": "интере́сным",
    "интересный": "интере́сный",
    "интересная": "интере́сная",
    "интересное": "интере́сное",
    "человеком": "челове́ком",
    "человека": "челове́ка",
    "человеку": "челове́ку",
    "человек": "челове́к",
    "центре": "це́нтре",
    "москвы": "москвы́",
    "москве": "москве́",
    "москва": "москва́",
    "людей": "люде́й",
    "люди": "лю́ди",
    "людям": "лю́дям",
    "людьми": "людьми́",
    "каждый": "ка́ждый",
    "каждого": "ка́ждого",
    "каждой": "ка́ждой",
    "слышишь": "слы́шишь",
    "слышать": "слы́шать",
    "живую": "живу́ю",
    "живой": "живо́й",
    "оказались": "оказа́лись",
    "оказался": "оказа́лся",
    "оказалась": "оказа́лась",
    "оказаться": "оказа́ться",
    "сложной": "сло́жной",
    "сложный": "сло́жный",
    "сложная": "сло́жная",
    "ситуации": "ситуа́ции",
    "ситуация": "ситуа́ция",
    "честно": "че́стно",
    "быстро": "бы́стро",
    "разобрались": "разобра́лись",
    "разобраться": "разобра́ться",
    "хорошо": "хорошо́",
    "говорит": "говори́т",
    "говорю": "говорю́",
    "говоришь": "говори́шь",
    "говорят": "говоря́т",
    "говорить": "говори́ть",
    "по-русски": "по-ру́сски",
    "носитель": "носи́тель",
    "квартиру": "кварти́ру",
    "квартира": "кварти́ра",
    "квартире": "кварти́ре",
    "конце": "конце́",
    "конец": "коне́ц",
    "месяца": "ме́сяца",
    "месяц": "ме́сяц",
    "иногда": "иногда́",
    "просто": "про́сто",
    "счастья": "сча́стья",
    "счастье": "сча́стье",
    "когда": "когда́",
    "получается": "получа́ется",
    "слушай": "слу́шай",
    "слушать": "слу́шать",
    "давно": "давно́",
    "учишь": "у́чишь",
    "учить": "учи́ть",
    "русский": "ру́сский",
    "язык": "язы́к",
    "языка": "языка́",
    "только": "то́лько",
    "недавно": "неда́вно",
    "начал": "на́чал",
    "начали": "на́чали",
    "сказать": "сказа́ть",
    "сначала": "снача́ла",
    "было": "бы́ло",
    "была": "была́",
    "были": "бы́ли",
    "тяжело": "тяжело́",
    "падежами": "падежа́ми",
    "падеж": "паде́ж",
    "потом": "пото́м",
    "привык": "привы́к",
    "привыкнуть": "привы́кнуть",
    "короче": "коро́че",
    "много": "мно́го",
    "очень": "о́чень",
    "сейчас": "сейча́с",
    "теперь": "тепе́рь",
    "потому": "потому́",
    "почему": "почему́",
    "конечно": "коне́чно",
    "вообще": "вообще́",
    "кстати": "кста́ти",
    "кажется": "ка́жется",
    "знаешь": "зна́ешь",
    "думаю": "ду́маю",
    "понимаю": "понима́ю",
    "может": "мо́жет",
    "будет": "бу́дет",
    "время": "вре́мя",
    "сегодня": "сего́дня",
    "вчера": "вчера́",
    "завтра": "за́втра",
    "всегда": "всегда́",
    "никогда": "никогда́",
    "здесь": "здесь",
    "тебя": "тебя́",
    "меня": "меня́",
    "себя": "себя́",
    "него": "него́",
    "неё": "неё",
    "работать": "рабо́тать",
    "делает": "де́лает",
    "делать": "де́лать",
    "нужно": "ну́жно",
    "можно": "мо́жно",
    "должен": "до́лжен",
    "должна": "должна́",
    "россия": "росси́я",
    "россии": "росси́и",
    "правда": "пра́вда",
    "история": "исто́рия",
    "проблема": "пробле́ма",
    "вопрос": "вопро́с",
    "ответ": "отве́т",
    "пример": "приме́р",
}

# Curated native-speaker colloquial markers, fillers, and idioms for offline M4 extraction
COLLOQUIAL_PATTERNS: list[tuple[re.Pattern[str], dict[str, str]]] = [
    (
        re.compile(r"\bну,\s*короче\b", re.I),
        {
            "expression": "ну, короче",
            "category": "口语填充/话语标记",
            "register": "informal",
            "meaning_zh": "嗯，总之 / 长话短说",
            "meaning_en": "well, long story short",
            "note": "高频口语开场/过渡词，用于快速切入重点",
        },
    ),
    (
        re.compile(r"\bкороче\b", re.I),
        {
            "expression": "короче",
            "category": "口语话语标记",
            "register": "informal",
            "meaning_zh": "总之；简而言之",
            "meaning_en": "in short, anyway",
            "note": "口语中常作连接词，并不表示字面“更短”",
        },
    ),
    (
        re.compile(r"\bесли\s+честно\b", re.I),
        {
            "expression": "если честно",
            "category": "口语插入语",
            "register": "conversational",
            "meaning_zh": "说实话；老实说",
            "meaning_en": "to be honest, honestly",
            "note": "日常对话高频插入语，缓冲语气并引出真实想法",
        },
    ),
    (
        re.compile(r"\bпрям\b", re.I),
        {
            "expression": "прям",
            "category": "口语副词/加强语气",
            "register": "informal",
            "meaning_zh": "简直；真（= прямо）",
            "meaning_en": "literally, really, straight up",
            "note": "прямо 的口语缩略形式，几乎仅见于真实口语与采访",
        },
    ),
    (
        re.compile(r"\bну,\s*как\s+сказать\b|\bкак\s+сказать\b", re.I),
        {
            "expression": "ну, как сказать",
            "category": "口语缓冲/思考标记",
            "register": "conversational",
            "meaning_zh": "怎么说呢……",
            "meaning_en": "well, how should I put it...",
            "note": "母语者组织语言或委婉评价时的经典停顿表达",
        },
    ),
    (
        re.compile(r"\bв\s+общем\b", re.I),
        {
            "expression": "в общем",
            "category": "口语话语标记",
            "register": "conversational",
            "meaning_zh": "总的来说；反正",
            "meaning_en": "in general, basically",
            "note": "总结或转折时常用",
        },
    ),
    (
        re.compile(r"\bтипа\b", re.I),
        {
            "expression": "типа",
            "category": "口语填充词",
            "register": "informal",
            "meaning_zh": "就像是；大概（类似英文 like）",
            "meaning_en": "like, sort of",
            "note": "年轻人口语与街头采访极高频填充词",
        },
    ),
    (
        re.compile(r"\bкстати\b", re.I),
        {
            "expression": "кстати",
            "category": "对话连接词",
            "register": "conversational",
            "meaning_zh": "顺便说一句；对了",
            "meaning_en": "by the way",
            "note": "自然切换话题",
        },
    ),
    (
        re.compile(r"\bвообще\b", re.I),
        {
            "expression": "вообще",
            "category": "口语语气词",
            "register": "conversational",
            "meaning_zh": "根本；完全；总体上",
            "meaning_en": "at all, in general, actually",
            "note": "口语中常用于加强肯定或否定语气",
        },
    ),
    (
        re.compile(r"\bпо-русски\b", re.I),
        {
            "expression": "говорить по-русски",
            "category": "高频固定搭配",
            "register": "neutral",
            "meaning_zh": "说俄语；用俄语",
            "meaning_en": "to speak Russian / in Russian",
            "note": "动词 говорить + по-русски（副词，非名词格变化）",
        },
    ),
    (
        re.compile(r"\bоказал(?:ись|ся|ась|ось)\s+в\b", re.I),
        {
            "expression": "оказаться в + 第六格",
            "category": "动词支配搭配",
            "register": "neutral",
            "meaning_zh": "陷入/处于（某种境地）",
            "meaning_en": "to find oneself in (a situation)",
            "note": "固定支配关系：в + 前置格（如 в сложной ситуации）",
        },
    ),
    (
        re.compile(r"\bразобрал(?:ись|ся|ась)\b", re.I),
        {
            "expression": "разобраться",
            "category": "高频口语动词",
            "register": "conversational",
            "meaning_zh": "搞定；弄明白；处理妥当",
            "meaning_en": "to figure out, sort out",
            "note": "日常表达“把麻烦/问题解决好”",
        },
    ),
    (
        re.compile(r"\bслушай\b", re.I),
        {
            "expression": "слушай",
            "category": "称呼/引起注意",
            "register": "informal",
            "meaning_zh": "听着；我说（熟人对话开场）",
            "meaning_en": "hey listen, look",
            "note": "口语中常作为吸引对方注意的开场词",
        },
    ),
]


def _apply_stress_preserving_case(surface: str, stressed_lower: str) -> str:
    """Restore original surface capitalization onto stressed lowercase form."""
    if not surface or not stressed_lower:
        return stressed_lower
    if surface.isupper():
        return stressed_lower.upper()
    if surface[0].isupper():
        return stressed_lower[0].upper() + stressed_lower[1:]
    return stressed_lower


def detect_colloquial_expressions(sentence_text: str) -> list[dict[str, str]]:
    """Extract Russian colloquial markers, fillers, and conversational collocations offline."""
    found: list[dict[str, str]] = []
    seen_expr: set[str] = set()
    for pattern, meta in COLLOQUIAL_PATTERNS:
        m = pattern.search(sentence_text)
        if not m:
            continue
        expr = meta["expression"]
        # Skip shorter fallback if longer phrase already matched (e.g. 'ну, короче' before 'короче')
        if expr == "короче" and "ну, короче" in seen_expr:
            continue
        if expr == "ну, как сказать" and "как сказать" in seen_expr:
            continue
        if expr in seen_expr:
            continue
        seen_expr.add(expr)
        found.append({**meta, "matched_text": m.group(0)})
    return found

# Light context disambiguation rules for common Russian homographs
HOMOGRAPH_CONTEXT_RULES: dict[str, list[tuple[re.Pattern[str], str, str, str]]] = {
    "плачу": [
        (re.compile(r"\b(за|налог|аренд|квартир|кредит|деньг|рубл|счёт|счет|штраф)\w*", re.I), "платить", "плачу́", "上下文含费用/支付对象 (за ...)，判定为 платить (支付)"),
        (re.compile(r"\b(от|из-за|слёз|слез|счасть|гор|боль|обид|радост)\w*", re.I), "плакать", "пла́чу", "上下文含情绪原因 (от ...)，判定为 плакать (哭泣)"),
    ],
    "замок": [
        (re.compile(r"\b(двер|ключ|закр|откр|слом)\w*", re.I), "замок", "замо́к", "上下文含门/钥匙，判定为 замо́к (锁)"),
        (re.compile(r"\b(корол|рыцар|старин|средневек|башн)\w*", re.I), "замок", "за́мок", "上下文含古堡语境，判定为 за́мок (城堡)"),
    ],
}


@lru_cache(maxsize=1)
def get_analyzer() -> pymorphy3.MorphAnalyzer:
    return pymorphy3.MorphAnalyzer(lang="ru")


def normalize_ru(text: str, fold_yo: bool = False) -> str:
    """Normalize for search while preserving ё by default (separate from original display text)."""
    cleaned = COMBINING_ACCENT_RE.sub("", text).strip().lower()
    if fold_yo:
        cleaned = cleaned.replace("ё", "е")
    return cleaned


def is_russian_word(token: str) -> bool:
    return bool(CYRILLIC_RE.search(token))


def tokenize_sentence(text: str) -> list[dict[str, Any]]:
    tokens: list[dict[str, Any]] = []
    for idx, m in enumerate(TOKEN_RE.finditer(text)):
        surface = m.group(0)
        is_punct = not bool(re.search(r"[А-Яа-яЁёA-Za-z0-9]", surface))
        tokens.append(
            {
                "token_index": idx,
                "surface": surface,
                "normalized": normalize_ru(surface),
                "start_char": m.start(),
                "end_char": m.end(),
                "is_punctuation": is_punct,
            }
        )
    return tokens


def _parse_to_dict(p: Any) -> dict[str, Any]:
    tag = p.tag
    pos = tag.POS or ""
    lemma = p.normal_form
    gloss = OFFLINE_GLOSSARY.get(lemma) or OFFLINE_GLOSSARY.get(normalize_ru(lemma, fold_yo=True))
    reflexive = lemma.endswith("ся") or lemma.endswith("сь")
    return {
        "lemma": lemma,
        "pos": pos,
        "pos_zh": POS_LABELS_ZH.get(pos, pos or "未知"),
        "case": tag.case or "",
        "case_zh": CASE_LABELS_ZH.get(tag.case or "", ""),
        "number": tag.number or "",
        "number_zh": NUMBER_LABELS_ZH.get(tag.number or "", ""),
        "gender": tag.gender or "",
        "gender_zh": GENDER_LABELS_ZH.get(tag.gender or "", ""),
        "tense": tag.tense or "",
        "tense_zh": TENSE_LABELS_ZH.get(tag.tense or "", ""),
        "person": tag.person or "",
        "person_zh": PERSON_LABELS_ZH.get(tag.person or "", ""),
        "aspect": tag.aspect or "",
        "aspect_zh": ASPECT_LABELS_ZH.get(tag.aspect or "", ""),
        "animacy": tag.animacy or "",
        "reflexive": reflexive,
        "score": round(float(p.score), 4),
        "raw_tag": str(tag),
        "gloss_zh": gloss["zh"] if gloss else "",
        "gloss_en": gloss["en"] if gloss else "",
        "stressed_lemma": gloss["stress"] if gloss else "",
    }


def _build_paradigm(parse_obj: Any, limit: int = 24) -> list[dict[str, str]]:
    forms: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    try:
        for lex in parse_obj.lexeme:
            t = lex.tag
            label_parts = [
                CASE_LABELS_ZH.get(t.case or "", ""),
                NUMBER_LABELS_ZH.get(t.number or "", ""),
                TENSE_LABELS_ZH.get(t.tense or "", ""),
                PERSON_LABELS_ZH.get(t.person or "", ""),
                GENDER_LABELS_ZH.get(t.gender or "", ""),
            ]
            label = " · ".join(x for x in label_parts if x) or str(t)
            key = (lex.word, label)
            if key in seen:
                continue
            seen.add(key)
            forms.append({"form": lex.word, "label": label, "raw_tag": str(t)})
            if len(forms) >= limit:
                break
    except Exception:
        return []
    return forms


def analyze_word(word: str, sentence: str = "", include_paradigm: bool = True) -> dict[str, Any]:
    clean = normalize_ru(word)
    if not clean or not is_russian_word(clean):
        return {
            "surface": word,
            "normalized": clean,
            "is_russian": False,
            "primary": None,
            "candidates": [],
            "is_ambiguous": False,
            "disambiguation_note": "",
            "stressed_form": "",
            "stress_confidence": "unknown",
            "paradigm": [],
        }

    morph = get_analyzer()
    parses = morph.parse(clean)
    if not parses:
        return {
            "surface": word,
            "normalized": clean,
            "is_russian": True,
            "primary": None,
            "candidates": [],
            "is_ambiguous": True,
            "disambiguation_note": "未在本地词典中找到匹配词形",
            "stressed_form": "",
            "stress_confidence": "unknown",
            "paradigm": [],
        }

    # Deduplicate candidates by (lemma, POS, case, number, tense, person)
    candidates: list[dict[str, Any]] = []
    parse_map: list[Any] = []
    seen_keys: set[tuple[str, str, str, str, str, str]] = set()
    for p in parses:
        d = _parse_to_dict(p)
        k = (d["lemma"], d["pos"], d["case"], d["number"], d["tense"], d["person"])
        if k in seen_keys:
            continue
        seen_keys.add(k)
        candidates.append(d)
        parse_map.append(p)
        if len(candidates) >= 6:
            break

    selected_idx = 0
    disambiguation_note = ""
    stressed_override = ""
    stress_confidence = "unknown"

    # Check homograph context rules
    if sentence and clean in HOMOGRAPH_CONTEXT_RULES:
        for pattern, target_lemma, stressed_form, note in HOMOGRAPH_CONTEXT_RULES[clean]:
            if pattern.search(sentence):
                for idx, cand in enumerate(candidates):
                    if cand["lemma"] == target_lemma:
                        selected_idx = idx
                        disambiguation_note = note
                        stressed_override = stressed_form
                        stress_confidence = "context"
                        break
                break

    primary = candidates[selected_idx]
    distinct_lemmas = {c["lemma"] for c in candidates}
    is_ambiguous = (
        (len(distinct_lemmas) > 1 and not disambiguation_note)
        or (len(candidates) > 1 and primary["score"] < 0.75 and not disambiguation_note)
    )

    if not stressed_override and not is_ambiguous:
        # 1. Russian 'ё' is always stressed when unambiguous
        if "ё" in clean:
            stressed_override = word
            stress_confidence = "high"
        # 2. High-confidence exact surface stress lexicon
        elif clean in RU_STRESS_LEXICON:
            stressed_override = _apply_stress_preserving_case(word, RU_STRESS_LEXICON[clean])
            stress_confidence = "high"
        else:
            # 3. Unambiguous glossary hit where lemma matches surface
            gloss = OFFLINE_GLOSSARY.get(primary["lemma"])
            if gloss and gloss.get("stress") and normalize_ru(gloss["stress"]) == clean:
                stressed_override = _apply_stress_preserving_case(word, gloss["stress"])
                stress_confidence = "high"

    if is_ambiguous and not disambiguation_note:
        disambiguation_note = "存在多个可能词形/词元候选，当前仅凭单词无法完全确定，请结合语境或使用 AI 深度解析。"

    paradigm = _build_paradigm(parse_map[selected_idx]) if include_paradigm else []

    return {
        "surface": word,
        "normalized": clean,
        "is_russian": True,
        "primary": primary,
        "candidates": candidates,
        "is_ambiguous": is_ambiguous,
        "disambiguation_note": disambiguation_note,
        "stressed_form": stressed_override,
        "stress_confidence": stress_confidence,
        "paradigm": paradigm,
    }
