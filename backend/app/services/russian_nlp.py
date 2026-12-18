from __future__ import annotations

import re
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any

import pymorphy3

from .russian_stress import RussianStressResolver, links

_GLOSS_DB_PATH = Path(__file__).resolve().parents[3] / "data" / "ru_gloss_lexicon.db"

# High-frequency Russian acronyms & abbreviations that pymorphy3 otherwise mis-lemmatizes (e.g. ИИ -> ия Genitive!)
RUSSIAN_ACRONYMS: dict[str, dict[str, str]] = {
    "ИИ": {"zh": "人工智能（искусственный интеллект）", "en": "artificial intelligence (AI)", "full": "искусственный интеллект"},
    "СМИ": {"zh": "大众传媒；媒体（средства массовой информации）", "en": "mass media", "full": "средства массовой информации"},
    "РФ": {"zh": "俄罗斯联邦（Российская Федерация）", "en": "Russian Federation", "full": "Российская Федерация"},
    "США": {"zh": "美国（Соединённые Штаты Америки）", "en": "United States (USA)", "full": "Соединённые Штаты Америки"},
    "ООН": {"zh": "联合国（Организация Объединённых Наций）", "en": "United Nations (UN)", "full": "Организация Объединённых Наций"},
    "СССР": {"zh": "苏联（Союз Советских Социалистических Республик）", "en": "USSR / Soviet Union", "full": "Союз Советских Социалистических Республик"},
    "ВВП": {"zh": "国内生产总值（валовой внутренний продукт）", "en": "GDP (gross domestic product)", "full": "валовой внутренний продукт"},
    "НДС": {"zh": "增值税（налог на добавленную стоимость）", "en": "VAT (value-added tax)", "full": "налог на добавленную стоимость"},
    "МГУ": {"zh": "莫斯科国立大学（Московский государственный университет）", "en": "Moscow State University (MSU)", "full": "Московский государственный университет"},
    "МВД": {"zh": "内务部（Министерство внутренних дел）", "en": "Ministry of Internal Affairs", "full": "Министерство внутренних дел"},
    "МИД": {"zh": "外交部（Министерство иностранных дел）", "en": "Ministry of Foreign Affairs", "full": "Министерство иностранных дел"},
    "МЧС": {"zh": "紧急情况部（Министерство по чрезвычайным ситуациям）", "en": "Ministry of Emergency Situations", "full": "Министерство по чрезвычайным ситуациям"},
    "ФСБ": {"zh": "联邦安全局（Федеральная служба безопасности）", "en": "Federal Security Service (FSB)", "full": "Федеральная служба безопасности"},
    "КГБ": {"zh": "克格勃；国家安全委员会", "en": "KGB", "full": "Комитет государственной безопасности"},
    "ЦРУ": {"zh": "美国中央情报局（CIA）", "en": "CIA", "full": "Центральное разведывательное управление"},
    "ФБР": {"zh": "美国联邦调查局（FBI）", "en": "FBI", "full": "Федеральное бюро расследований"},
    "ЦБ": {"zh": "中央银行（Центральный банк）", "en": "Central Bank", "full": "Центральный банк"},
    "ЕС": {"zh": "欧盟（Европейский союз）", "en": "European Union (EU)", "full": "Европейский союз"},
    "СНГ": {"zh": "独联体（Содружество Независимых Государств）", "en": "CIS", "full": "Содружество Независимых Государств"},
    "НАТО": {"zh": "北约（NATO）", "en": "NATO", "full": "Организация Североатлантического договора"},
    "ВОЗ": {"zh": "世界卫生组织（WHO）", "en": "World Health Organization (WHO)", "full": "Всемирная организация здравоохранения"},
    "МВФ": {"zh": "国际货币基金组织（IMF）", "en": "IMF", "full": "Международный валютный фонд"},
    "КНР": {"zh": "中华人民共和国（Китайская Народная Республика）", "en": "People's Republic of China (PRC)", "full": "Китайская Народная Республика"},
    "ОАЭ": {"zh": "阿联酋（Объединённые Арабские Эмираты）", "en": "UAE", "full": "Объединённые Арабские Эмираты"},
    "ЖКХ": {"zh": "住房与市政公用事业", "en": "housing and communal services", "full": "жилищно-коммунальное хозяйство"},
    "ДТП": {"zh": "交通事故（дорожно-транспортное происшествие）", "en": "traffic accident", "full": "дорожно-транспортное происшествие"},
    "БПЛА": {"zh": "无人机（беспилотный летательный аппарат）", "en": "UAV / drone", "full": "беспилотный летательный аппарат"},
    "ПВО": {"zh": "防空（противовоздушная оборона）", "en": "air defense", "full": "противовоздушная оборона"},
    "АЭС": {"zh": "核电站（атомная электростанция）", "en": "nuclear power plant", "full": "атомная электростанция"},
    "ГЭС": {"zh": "水电站（гидроэлектростанция）", "en": "hydroelectric power plant", "full": "гидроэлектростанция"},
    "ТЦ": {"zh": "购物中心（торговый центр）", "en": "shopping mall", "full": "торговый центр"},
    "ВУЗ": {"zh": "高等院校（высшее учебное заведение）", "en": "university / higher education institution", "full": "высшее учебное заведение"},
    "НИИ": {"zh": "科学研究所（научно-исследовательский институт）", "en": "research institute", "full": "научно-исследовательский институт"},
    "РАН": {"zh": "俄罗斯科学院（Российская академия наук）", "en": "Russian Academy of Sciences", "full": "Российская академия наук"},
    "ЕГЭ": {"zh": "俄罗斯统一国家考试（高考）", "en": "Unified State Exam (EGE)", "full": "Единый государственный экзамен"},
    "ОГЭ": {"zh": "俄罗斯基础国家考试（中考）", "en": "Basic State Exam (OGE)", "full": "Основной государственный экзамен"},
    "ЧП": {"zh": "突发事件；紧急情况（чрезвычайное происшествие）", "en": "emergency / incident", "full": "чрезвычайное происшествие"},
    "ИТ": {"zh": "信息技术（информационные технологии）", "en": "IT (information technology)", "full": "информационные технологии"},
    "ПК": {"zh": "个人电脑（персональный компьютер）", "en": "PC (personal computer)", "full": "персональный компьютер"},
    "МФЦ": {"zh": "多功能政务服务中心", "en": "multifunctional public service center", "full": "многофункциональный центр"},
    "ЗАГС": {"zh": "民事登记处（民政局）", "en": "civil registry office", "full": "запись актов гражданского состояния"},
    "ГИБДД": {"zh": "国家交通安全检查局（交警）", "en": "traffic police", "full": "Государственная инспекция безопасности дорожного движения"},
    "ИНН": {"zh": "纳税人识别号（税号）", "en": "taxpayer identification number", "full": "идентификационный номер налогоплательщика"},
    "ОМС": {"zh": "强制医疗保险", "en": "compulsory medical insurance", "full": "обязательное медицинское страхование"},
    "ДМС": {"zh": "商业补充医疗保险", "en": "voluntary medical insurance", "full": "добровольное медицинское страхование"},
    "ООО": {"zh": "有限责任公司", "en": "LLC", "full": "общество с ограниченной ответственностью"},
    "ИП": {"zh": "个体工商户", "en": "sole proprietor", "full": "индивидуальный предприниматель"},
    "МФТИ": {"zh": "莫斯科物理技术学院", "en": "MIPT", "full": "Московский физико-технический институт"},
    "ВШЭ": {"zh": "俄罗斯高等经济大学（HSE）", "en": "Higher School of Economics (HSE)", "full": "Высшая школа экономики"},
    "МКАД": {"zh": "莫斯科环城公路", "en": "Moscow Ring Road (MKAD)", "full": "Московская кольцевая автомобильная дорога"},
}


@lru_cache(maxsize=4096)
def lookup_openrussian_gloss(lemma: str, pos: str = "") -> str:
    """Return authoritative English glosses from the local OpenRussian SQLite index (45k+ lemmas)."""
    clean = normalize_ru(lemma, fold_yo=True)
    if not clean or not _GLOSS_DB_PATH.exists():
        return ""
    pos_map = {"NOUN": "nouns", "VERB": "verbs", "INFN": "verbs", "ADJF": "adjectives", "ADJS": "adjectives"}
    target_pos = pos_map.get(pos.upper(), "")
    try:
        conn = sqlite3.connect(f"file:{_GLOSS_DB_PATH}?mode=ro", uri=True)
        try:
            if target_pos:
                rows = conn.execute(
                    "SELECT translations_en FROM lexicon_glosses WHERE normalized = ? AND pos = ? LIMIT 3",
                    (clean, target_pos),
                ).fetchall()
            else:
                rows = []
            if not rows:
                rows = conn.execute(
                    "SELECT translations_en FROM lexicon_glosses WHERE normalized = ? LIMIT 3",
                    (clean,),
                ).fetchall()
        finally:
            conn.close()
        parts: list[str] = []
        for (en_str,) in rows:
            for item in str(en_str or "").split(";"):
                s = item.strip()
                if s and s not in parts:
                    parts.append(s)
        return "; ".join(parts[:4])
    except Exception:
        return ""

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
    en_gloss = (gloss["en"] if gloss else "") or lookup_openrussian_gloss(lemma, pos)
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
        "gloss_en": en_gloss,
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


def _build_paradigm_table(parse_obj: Any, resolver: RussianStressResolver | None = None) -> list[dict[str, str]]:
    """Build a compact, scannable mini-dictionary declension/conjugation table (<= 8 rows)."""
    pos = getattr(parse_obj.tag, "POS", "") or ""
    lemma = getattr(parse_obj, "normal_form", "") or ""
    res = resolver or RussianStressResolver()

    def _fmt(form: str) -> str:
        if not form:
            return ""
        r = res.resolve_word(form, lemma=lemma)
        return r["stressedForm"] if r.get("confidence") == "VERIFIED" and r.get("stressedForm") else form

    def _inflect(tags: set[str]) -> str:
        try:
            inf = parse_obj.inflect(tags)
            return _fmt(inf.word) if inf else ""
        except Exception:
            return ""

    if pos == "NOUN":
        cases = [
            ("主格 И.", "nomn"),
            ("属格 Р.", "gent"),
            ("与格 Д.", "datv"),
            ("宾格 В.", "accs"),
            ("工具格 Т.", "ablt"),
            ("前置格 П.", "loct"),
        ]
        rows = []
        for label, ctag in cases:
            sg = _inflect({ctag, "sing"})
            pl = _inflect({ctag, "plur"})
            if sg or pl:
                rows.append({"label": label, "sg": sg, "pl": pl})
        return rows

    if pos in ("VERB", "INFN"):
        tense_tag = "futr" if getattr(parse_obj.tag, "aspect", "") == "perf" else "pres"
        rows = []
        for label, tags in [
            ("я", {tense_tag, "1per", "sing"}),
            ("ты", {tense_tag, "2per", "sing"}),
            ("он/она", {tense_tag, "3per", "sing"}),
            ("мы", {tense_tag, "1per", "plur"}),
            ("вы", {tense_tag, "2per", "plur"}),
            ("они", {tense_tag, "3per", "plur"}),
        ]:
            f = _inflect(tags)
            if f:
                rows.append({"label": label, "form": f})
        past_forms = [
            _inflect({"past", "masc"}),
            _inflect({"past", "femn"}),
            _inflect({"past", "plur"}),
        ]
        past_str = " / ".join(x for x in past_forms if x)
        if past_str:
            rows.append({"label": "过去时", "form": past_str})
        imp_sg = _inflect({"impr", "sing"})
        imp_pl = _inflect({"impr", "plur"})
        imp_str = " / ".join(x for x in (imp_sg, imp_pl) if x)
        if imp_str:
            rows.append({"label": "命令式", "form": imp_str})
        return rows

    if pos == "ADJF":
        rows = []
        for label, tags in [
            ("阳性", {"nomn", "masc", "sing"}),
            ("阴性", {"nomn", "femn", "sing"}),
            ("中性", {"nomn", "neut", "sing"}),
            ("复数", {"nomn", "plur"}),
        ]:
            f = _inflect(tags)
            if f:
                rows.append({"label": label, "form": f})
        return rows

    return []


def analyze_word(
    word: str, sentence: str = "", include_paradigm: bool = True, *, resolver=None
) -> dict[str, Any]:
    raw_surface = COMBINING_ACCENT_RE.sub("", word or "").strip()
    clean = normalize_ru(word)

    # Protect uppercase Russian acronyms (e.g. ИИ, СМИ, РФ, США, ООН) from pymorphy3 mis-lemmatization (ИИ -> ия Genitive!)
    if raw_surface and raw_surface in RUSSIAN_ACRONYMS:
        acro = RUSSIAN_ACRONYMS[raw_surface]
        primary_acro = {
            "lemma": raw_surface,
            "pos": "NOUN",
            "pos_zh": "缩略词 · 名词(不变格)",
            "case": "",
            "case_zh": "",
            "number": "",
            "number_zh": "",
            "gender": "",
            "gender_zh": "",
            "tense": "",
            "tense_zh": "",
            "person": "",
            "person_zh": "",
            "aspect": "",
            "aspect_zh": "",
            "animacy": "inan",
            "reflexive": False,
            "score": 1.0,
            "raw_tag": "NOUN,inan,Abbr,Fixd",
            "gloss_zh": acro["zh"],
            "gloss_en": acro["en"],
            "stressed_lemma": raw_surface,
        }
        return {
            "surface": word,
            "stress_detail": {
                "surface": raw_surface,
                "lemma": raw_surface,
                "stressedForm": raw_surface,
                "stressPositions": [],
                "source": "Built-in Russian Acronym Glossary",
                "sourceReference": f"acronym:{raw_surface}",
                "confidence": "VERIFIED",
                "ambiguous": False,
                "alternatives": [],
                "conflict": None,
                "yoRestored": False,
            },
            "external_stress_links": links(raw_surface),
            "normalized": clean,
            "is_russian": True,
            "primary": primary_acro,
            "candidates": [primary_acro],
            "is_ambiguous": False,
            "disambiguation_note": f"常见俄语缩略词：{raw_surface} = {acro['full']}",
            "stressed_form": raw_surface,
            "stress_confidence": "high",
            "paradigm": [],
            "paradigm_table": [],
        }

    # General protection for short all-caps Cyrillic acronyms (2..5 chars, not an all-caps shouting sentence)
    if (
        2 <= len(raw_surface) <= 5
        and raw_surface.isupper()
        and bool(re.fullmatch(r"[А-ЯЁ]+", raw_surface))
        and not (sentence and len(sentence) >= 12 and sentence.isupper())
    ):
        primary_gen_acro = {
            "lemma": raw_surface,
            "pos": "NOUN",
            "pos_zh": "缩略词 / 专名",
            "case": "",
            "case_zh": "",
            "number": "",
            "number_zh": "",
            "gender": "",
            "gender_zh": "",
            "tense": "",
            "tense_zh": "",
            "person": "",
            "person_zh": "",
            "aspect": "",
            "aspect_zh": "",
            "animacy": "",
            "reflexive": False,
            "score": 1.0,
            "raw_tag": "NOUN,Abbr",
            "gloss_zh": "",
            "gloss_en": "",
            "stressed_lemma": raw_surface,
        }
        return {
            "surface": word,
            "stress_detail": (resolver or RussianStressResolver()).resolve_word(word, sentence),
            "external_stress_links": links(raw_surface),
            "normalized": clean,
            "is_russian": True,
            "primary": primary_gen_acro,
            "candidates": [primary_gen_acro],
            "is_ambiguous": False,
            "disambiguation_note": "全大写西里尔字母缩略词（按原样保留，不强行作名词变格还原）",
            "stressed_form": "",
            "stress_confidence": "unknown",
            "paradigm": [],
            "paradigm_table": [],
        }

    detail = (resolver or RussianStressResolver()).resolve_word(word, sentence)
    if not clean or not is_russian_word(clean):
        return {
            "surface": word,
            "stress_detail": detail,
            "external_stress_links": links(word),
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
            "stress_detail": detail,
            "external_stress_links": links(word),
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
    stressed_override = detail["stressedForm"]
    stress_confidence = "high" if detail["confidence"] == "VERIFIED" else "unknown"
    if stressed_override and len({c["lemma"] for c in candidates}) > 1:
        for idx, cand in enumerate(candidates):
            if cand["lemma"] == detail["lemma"]:
                selected_idx = idx
                disambiguation_note = "词典与语境匹配 " + detail["lemma"]
                break

    primary = candidates[selected_idx]
    distinct_lemmas = {c["lemma"] for c in candidates}
    is_ambiguous = detail["ambiguous"] or (
        (len(distinct_lemmas) > 1 and not disambiguation_note)
        or (len(candidates) > 1 and primary["score"] < 0.75 and not disambiguation_note)
    )

    if is_ambiguous and not disambiguation_note:
        disambiguation_note = "存在多个可能词形/词元候选，当前仅凭单词无法完全确定，请结合语境或使用 AI 深度解析。"

    paradigm = _build_paradigm(parse_map[selected_idx]) if include_paradigm else []
    paradigm_table = _build_paradigm_table(parse_map[selected_idx], resolver) if include_paradigm else []

    return {
        "surface": word,
        "stress_detail": detail,
        "external_stress_links": links(word),
        "normalized": clean,
        "is_russian": True,
        "primary": primary,
        "candidates": candidates,
        "is_ambiguous": is_ambiguous,
        "disambiguation_note": disambiguation_note,
        "stressed_form": stressed_override,
        "stress_confidence": stress_confidence,
        "paradigm": paradigm,
        "paradigm_table": paradigm_table,
    }
