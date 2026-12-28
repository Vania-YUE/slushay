from __future__ import annotations

import re
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any

import pymorphy3

from app.db import get_db_path

from .russian_stress import CUES, RussianStressResolver, links, plain as stress_plain

_GLOSS_DB_PATH = Path(__file__).resolve().parents[3] / "data" / "ru_gloss_lexicon.db"


def get_gloss_db_path() -> Path:
    candidate = get_db_path().parent / "ru_gloss_lexicon.db"
    if candidate.exists():
        return candidate
    return _GLOSS_DB_PATH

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
    gloss_path = get_gloss_db_path()
    if not clean or not gloss_path.exists():
        return ""
    pos_map = {"NOUN": "nouns", "VERB": "verbs", "INFN": "verbs", "ADJF": "adjectives", "ADJS": "adjectives"}
    target_pos = pos_map.get(pos.upper(), "")
    try:
        conn = sqlite3.connect(f"file:{gloss_path}?mode=ro", uri=True)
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

# Curated native-speaker spoken chunks, verb-government collocations, sentence frames, idioms & fillers
COLLOQUIAL_PATTERNS: list[tuple[re.Pattern[str], dict[str, str]]] = [
    # --- 句型框架 (Reusable Native Sentence Builders) ---
    (
        re.compile(r"\b(?:вы\s+|ты\s+)?даже\s+не\s+представляе(?:те|шь)\b", re.I),
        {
            "expression": "даже не представлять",
            "category": "句型框架",
            "register": "conversational",
            "pattern": "Вы даже не представляете, + [как / что / сколько ...]",
            "meaning_zh": "你简直想象不到……",
            "meaning_en": "you have no idea / you can't even imagine",
            "note": "极强感染力的口语铺垫句架，用来引出惊人事实或幕后付出",
        },
    ),
    (
        re.compile(r"\bдело\s+не\s+в\s+том\b", re.I),
        {
            "expression": "дело не в том, что...",
            "category": "句型框架",
            "register": "conversational",
            "pattern": "Дело не в том, что [A], а в том, что [B]",
            "meaning_zh": "问题不在于……（而在于……）",
            "meaning_en": "it's not that..., it's that...",
            "note": "母语者反驳误解、精准纠偏时的王牌对比句架",
        },
    ),
    (
        re.compile(r"\bдело\s+в\s+том(?:,\s*что)?\b", re.I),
        {
            "expression": "дело в том, что...",
            "category": "句型框架",
            "register": "conversational",
            "pattern": "Дело в том, что + [原因/事实从句]",
            "meaning_zh": "问题在于…… / 事情是这样的……",
            "meaning_en": "the thing is that...",
            "note": "自然引出核心原因或背景，比生硬说 причина в том 更地道",
        },
    ),
    (
        re.compile(r"\bне\s+говоря\s+(?:уже\s+)?о\b", re.I),
        {
            "expression": "не говоря уже о",
            "category": "句型框架",
            "register": "neutral",
            "pattern": "не говоря уже о + [第六格]",
            "meaning_zh": "更不用说……",
            "meaning_en": "not to mention / let alone",
            "note": "递进强调的高频句架，注意前置词 о 后接第六格",
        },
    ),
    (
        re.compile(r"\bвсё\s+зависит\s+от\s+того\b|\bвсе\s+зависит\s+от\s+того\b", re.I),
        {
            "expression": "всё зависит от того...",
            "category": "句型框架",
            "register": "conversational",
            "pattern": "Всё зависит от того, + [как / что / кто ...]",
            "meaning_zh": "一切都取决于……",
            "meaning_en": "it all depends on whether/how...",
            "note": "俄语中“取决于从句”必须用 от того, + 疑问词/что 衔接",
        },
    ),
    (
        re.compile(r"\bразве\s+это\s+не\b", re.I),
        {
            "expression": "разве это не...?",
            "category": "句型框架",
            "register": "conversational",
            "pattern": "Разве это не + [动词/形容词/名词]?",
            "meaning_zh": "这难道不是……吗？",
            "meaning_en": "doesn't that / isn't that...?",
            "note": "访谈与辩论高频反问句架，自带质疑或促成共识的语气",
        },
    ),
    (
        re.compile(r"\bне\s+факт(?:,\s*что)?\b", re.I),
        {
            "expression": "не факт, что...",
            "category": "句型框架",
            "register": "conversational",
            "pattern": "Не факт, что + [从句]",
            "meaning_zh": "未必…… / 不一定……",
            "meaning_en": "not necessarily / it's not a given that...",
            "note": "比 не обязательно 更自然地道，俄语口语表达保留意见首选",
        },
    ),
    (
        re.compile(r"\bболее\s+чем\s+достаточно\b", re.I),
        {
            "expression": "более чем достаточно",
            "category": "句型框架",
            "register": "neutral",
            "pattern": "[第二格/不定式] + более чем достаточно",
            "meaning_zh": "绰绰有余；完全足够",
            "meaning_en": "more than enough",
            "note": "地道程度强化词块，比 очень достаточно 自然得多",
        },
    ),
    (
        re.compile(r"\bхоть\s+какой(?:-то|-нибудь|ая-то|ое-то|ие-то)?\b", re.I),
        {
            "expression": "хоть какой-то",
            "category": "句型框架",
            "register": "conversational",
            "pattern": "хоть какой-то + [名词]",
            "meaning_zh": "哪怕一点点 / 哪怕任何一种",
            "meaning_en": "at least some / any kind of",
            "note": "хоть + 不定代词，传达“退一步哪怕有一丁点也行”的迫切语气",
        },
    ),
    (
        re.compile(r"\bдо\s+такой\s+степени\b", re.I),
        {
            "expression": "до такой степени",
            "category": "句型框架",
            "register": "neutral",
            "pattern": "до такой степени, что + [结果从句]",
            "meaning_zh": "到了如此地步，以至于……",
            "meaning_en": "to such an extent that...",
            "note": "程度结果从句高频框架，避免每次都只用 так ..., что",
        },
    ),
    (
        re.compile(r"\bмало\s+того\b", re.I),
        {
            "expression": "мало того",
            "category": "句型框架",
            "register": "conversational",
            "pattern": "Мало того, + [更进一步的情况]",
            "meaning_zh": "不仅如此；更有甚者",
            "meaning_en": "not only that / what's more",
            "note": "口语与播客中层层加码论述的强力衔接句架",
        },
    ),
    (
        re.compile(r"\bто,\s*что\s+называется\b", re.I),
        {
            "expression": "то, что называется",
            "category": "句型框架",
            "register": "conversational",
            "pattern": "то, что называется + [概念/比喻]",
            "meaning_zh": "也就是所谓的……",
            "meaning_en": "what you'd call / so-called",
            "note": "引出形象比喻或行话时的自然过渡框架",
        },
    ),
    (
        re.compile(r"\bкак\s+бы\s+то\s+ни\s+было\b", re.I),
        {
            "expression": "как бы то ни было",
            "category": "句型框架",
            "register": "neutral",
            "pattern": "Как бы то ни было, + [主句]",
            "meaning_zh": "不管怎么说；无论如何",
            "meaning_en": "be that as it may / anyway",
            "note": "让步收束话题的经典整块句式，直接整块背诵无需拆解语法",
        },
    ),
    (
        re.compile(r"\bне\s+име(?:ет|ют|ю|ешь|ем|ете|л|ла|ли)\s+ничего\s+общего\b", re.I),
        {
            "expression": "не иметь ничего общего с",
            "category": "句型框架",
            "register": "neutral",
            "pattern": "не иметь ничего общего с + [第五格]",
            "meaning_zh": "与……毫无关系",
            "meaning_en": "to have nothing to do with / nothing in common with",
            "note": "划清界限时的母语级整块表达，后接 с + 第五格",
        },
    ),
    # --- 动词搭配 (Verb Government & Collocation Chunks) ---
    (
        re.compile(r"\bвы(?:й|йд|ход)[а-яё]*\s+за\s+предел[а-яё]*\b", re.I),
        {
            "expression": "выйти за пределы",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "выйти / выходить за пределы + [第二格]",
            "meaning_zh": "超出……的界限/范围",
            "meaning_en": "to go beyond the limits of",
            "note": "高频抽象动词词块，常与 разума / нормы / того, что 搭配",
        },
    ),
    (
        re.compile(r"\bстолкн[а-яё]*\s+с\b|\bсталкива[а-яё]*\s+с\b", re.I),
        {
            "expression": "столкнуться с",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "столкнуться / сталкиваться с + [第五格]",
            "meaning_zh": "面临；遭遇（难题/变化）",
            "meaning_en": "to face / run into (a problem)",
            "note": "表达“遇到麻烦/挑战”远比 встретить проблему 地道，固定支配 с + 第五格",
        },
    ),
    (
        re.compile(r"\bиме(?:ю|ешь|ет|ем|ете|ют|л|ла|ли|ть)\s+в\s+виду\b", re.I),
        {
            "expression": "иметь в виду",
            "category": "动词搭配",
            "register": "conversational",
            "pattern": "иметь в виду + [第四格 / что ...]",
            "meaning_zh": "指的是；意思是；考虑到",
            "meaning_en": "to mean / to have in mind",
            "note": "对话澄清意图最高频词块（Что ты имеешь в виду? 你什么意思？）",
        },
    ),
    (
        re.compile(r"\bречь\s+(?:идёт|идет|шла|пойдёт|пойдет)\s+о\b", re.I),
        {
            "expression": "речь идёт о",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "Речь идёт о + [第六格]",
            "meaning_zh": "谈的是……；指的是……",
            "meaning_en": "it's about / we're talking about",
            "note": "访谈与新闻点明主题的招牌搭配，避免生硬直译 Это говорит о",
        },
    ),
    (
        re.compile(r"\bобра(?:т|щ)[а-яё]*\s+внимание\s+на\b", re.I),
        {
            "expression": "обратить внимание на",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "обратить / обращать внимание на + [第四格]",
            "meaning_zh": "注意；关注到……",
            "meaning_en": "to pay attention to",
            "note": "固定动宾介词搭配，记住 на + 第四格 整块输出",
        },
    ),
    (
        re.compile(r"\bприв(?:ед|од|ёл|ел|ела|ели|ести)[а-яё]*\s+к\b", re.I),
        {
            "expression": "привести к",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "привести / приводить к + [第三格]",
            "meaning_zh": "导致；引发（某种后果）",
            "meaning_en": "to lead to / result in",
            "note": "因果分析核心动词块，固定支配 к + 第三格",
        },
    ),
    (
        re.compile(r"\bиме(?:ю|ешь|ет|ем|ете|ют|л|ла|ли|ть)\s+дело\s+с\b", re.I),
        {
            "expression": "иметь дело с",
            "category": "动词搭配",
            "register": "conversational",
            "pattern": "иметь дело с + [第五格]",
            "meaning_zh": "与……打交道；面对的是……",
            "meaning_en": "to deal with",
            "note": "比 работать с 更有“应对棘手对象/局面”的画面感",
        },
    ),
    (
        re.compile(r"\bпри(?:ня|ним)[а-яё]*\s+решени[а-яё]*\b", re.I),
        {
            "expression": "принять решение",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "принять / принимать решение + [不定式 / о + 第六格]",
            "meaning_zh": "做出决定",
            "meaning_en": "to make a decision",
            "note": "经典动宾搭配：俄语用 принять（接受），切忌中式直译 сделать решение",
        },
    ),
    (
        re.compile(r"\b(?:сыгр|игр)[а-яё]*\s+(?:[а-яё]+\s+)?рол[ьией]\b", re.I),
        {
            "expression": "играть роль",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "играть / сыграть [важную / ключевую] роль в + [第六格]",
            "meaning_zh": "起到……作用；扮演角色",
            "meaning_en": "to play a role",
            "note": "高频抽象动宾搭配，常搭配 ключевую / огромную 修饰",
        },
    ),
    (
        re.compile(r"\b(?:взя|бер|бра)[а-яё]*\s+на\s+себя\b", re.I),
        {
            "expression": "взять на себя",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "взять / брать на себя + [ответственность / задачу / риск]",
            "meaning_zh": "承担起；揽下",
            "meaning_en": "to take on / take upon oneself",
            "note": "表达主动担责或接手任务的母语级搭配",
        },
    ),
    (
        re.compile(r"\bпри(?:шл|шёл|шел|д|йд|ход)[а-яё]*\s+к\s+вывод[а-яё]*\b", re.I),
        {
            "expression": "прийти к выводу",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "прийти к выводу, что + [从句]",
            "meaning_zh": "得出结论",
            "meaning_en": "to come to the conclusion that",
            "note": "俄语中“得出结论”常用 прийти к выводу 或 сделать вывод",
        },
    ),
    (
        re.compile(r"\bсв(?:од|ест|ел|ёл|ед)[а-яё]*\s+к\b", re.I),
        {
            "expression": "сводиться к",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "сводиться к + [第三格 / тому, что...]",
            "meaning_zh": "归结为……；说到底就是……",
            "meaning_en": "to boil down to / come down to",
            "note": "提炼复杂问题本质的高频动词搭配（Всё сводится к тому, что...）",
        },
    ),
    (
        re.compile(r"\bиме(?:ет|ют|л|ло|ть)\s+смысл\b", re.I),
        {
            "expression": "иметь смысл",
            "category": "动词搭配",
            "register": "conversational",
            "pattern": "имеет смысл + [不定式]",
            "meaning_zh": "有意义；值得去做；讲得通",
            "meaning_en": "to make sense",
            "note": "等价于英文 make sense，常用于建议“值得做某事”",
        },
    ),
    (
        re.compile(r"\bне\s+имеет\s+значения\b", re.I),
        {
            "expression": "не имеет значения",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "Это не имеет значения",
            "meaning_zh": "没关系；无所谓；不重要",
            "meaning_en": "it doesn't matter",
            "note": "比 не важно 更具分量，访谈与日常通用",
        },
    ),
    (
        re.compile(r"\bприн(?:ес|ос)[а-яё]*\s+в\s+жертву\b", re.I),
        {
            "expression": "принести в жертву",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "принести в жертву + [第四格]",
            "meaning_zh": "牺牲；拿……作代价",
            "meaning_en": "to sacrifice",
            "note": "比单用 пожертвовать 更有画面感的固定三词搭配",
        },
    ),
    (
        re.compile(r"\bпредставля(?:ет|ют|л|ла|ли|ть)\s+собой\b", re.I),
        {
            "expression": "представлять собой",
            "category": "动词搭配",
            "register": "formal",
            "pattern": "[主语] + представляет собой + [第四格]",
            "meaning_zh": "是……；表现为……（定义/拆解本质）",
            "meaning_en": "to represent / to be (in essence)",
            "note": "科普与深度访谈定义概念时的高级表达，注意后接第四格",
        },
    ),
    (
        re.compile(r"\bоказал(?:ись|ся|ась|ось)\s+в\b|\bокаж(?:ется|утся|усь|емся)\s+в\b|\bоказыва[а-яё]*\s+в\b", re.I),
        {
            "expression": "оказаться в + 第六格",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "оказаться в + [第六格：сложной ситуации / центре]",
            "meaning_zh": "陷入/处于（某种境地）",
            "meaning_en": "to find oneself in (a situation)",
            "note": "固定支配关系：в + 前置格（如 в сложной ситуации）",
        },
    ),
    (
        re.compile(r"\bразобра(?:лись|лся|лась|ться)\b|\bразбира[а-яё]*\s+в\b", re.I),
        {
            "expression": "разобраться",
            "category": "动词搭配",
            "register": "conversational",
            "pattern": "разобраться в + [第六格] / с + [第五格]",
            "meaning_zh": "搞定；弄明白；吃透",
            "meaning_en": "to figure out, sort out",
            "note": "в + 第六格表示“懂行/弄明白”，с + 第五格表示“解决麻烦”",
        },
    ),
    (
        re.compile(r"\bпо-русски\b", re.I),
        {
            "expression": "говорить по-русски",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "говорить / понимать по-русски",
            "meaning_zh": "说俄语；用俄语",
            "meaning_en": "to speak Russian / in Russian",
            "note": "动词 говорить + по-русски（副词，非名词格变化）",
        },
    ),
    # --- 观点与逻辑 (Stance, Emphasis, Contrast & Framing) ---
    (
        re.compile(r"\bна\s+самом\s+деле\b", re.I),
        {
            "expression": "на самом деле",
            "category": "观点与逻辑",
            "register": "conversational",
            "pattern": "На самом деле, + [真实情况/反转观点]",
            "meaning_zh": "实际上；说真的；其实",
            "meaning_en": "actually, in fact",
            "note": "访谈最高频反转词块，用来推翻表面印象、抛出真相",
        },
    ),
    (
        re.compile(r"\bдалеко\s+не\b", re.I),
        {
            "expression": "далеко не",
            "category": "观点与逻辑",
            "register": "neutral",
            "pattern": "далеко не + [все / сразу / простой / в ...]",
            "meaning_zh": "远非；绝不是；远远没有",
            "meaning_en": "far from / nowhere near",
            "note": "极具母语感的委婉强否定，比 просто не 更有表达张力",
        },
    ),
    (
        re.compile(r"\bпо\s+сути(?:\s+дела)?\b", re.I),
        {
            "expression": "по сути",
            "category": "观点与逻辑",
            "register": "conversational",
            "pattern": "По сути, + [一针见血的总结]",
            "meaning_zh": "本质上；说白了",
            "meaning_en": "essentially, in essence",
            "note": "把长篇大论浓缩成一句话时的高频词块",
        },
    ),
    (
        re.compile(r"\bтем\s+не\s+менее\b", re.I),
        {
            "expression": "тем не менее",
            "category": "观点与逻辑",
            "register": "neutral",
            "pattern": "Тем не менее, + [转折结论]",
            "meaning_zh": "尽管如此；然而还是",
            "meaning_en": "nevertheless, nonetheless",
            "note": "比单用 но 更稳重、更有辩论层次的让步转折词块",
        },
    ),
    (
        re.compile(r"\bнесмотря\s+на\b", re.I),
        {
            "expression": "несмотря на",
            "category": "观点与逻辑",
            "register": "neutral",
            "pattern": "несмотря на + [第四格 / то, что ...]",
            "meaning_zh": "尽管；不顾",
            "meaning_en": "despite / in spite of",
            "note": "让步状语核心词块，后接第四格或 то, что",
        },
    ),
    (
        re.compile(r"\bс\s+другой\s+стороны\b", re.I),
        {
            "expression": "с другой стороны",
            "category": "观点与逻辑",
            "register": "neutral",
            "pattern": "С одной стороны ..., с другой стороны ...",
            "meaning_zh": "另一方面",
            "meaning_en": "on the other hand",
            "note": "平衡正反观点的经典逻辑词块",
        },
    ),
    (
        re.compile(r"\bс\s+точки\s+зрения\b", re.I),
        {
            "expression": "с точки зрения",
            "category": "观点与逻辑",
            "register": "neutral",
            "pattern": "с точки зрения + [第二格]",
            "meaning_zh": "从……的角度来看",
            "meaning_en": "from the point of view of / in terms of",
            "note": "限定讨论视角的高频词块，注意后面固定接第二格",
        },
    ),
    (
        re.compile(r"\bпо\s+крайней\s+мере\b", re.I),
        {
            "expression": "по крайней мере",
            "category": "观点与逻辑",
            "register": "conversational",
            "pattern": "По крайней мере, + [底线判断]",
            "meaning_zh": "至少；起码",
            "meaning_en": "at least",
            "note": "留有余地、设定底线判断时的母语高频表达",
        },
    ),
    (
        re.compile(r"\bв\s+конце\s+концов\b", re.I),
        {
            "expression": "в конце концов",
            "category": "观点与逻辑",
            "register": "conversational",
            "pattern": "В конце концов, + [最终结论]",
            "meaning_zh": "归根结底；到头来；毕竟",
            "meaning_en": "after all / in the end",
            "note": "等价于英文 at the end of the day，带总结或轻微催促语气",
        },
    ),
    (
        re.compile(r"\bболее\s+того\b", re.I),
        {
            "expression": "более того",
            "category": "观点与逻辑",
            "register": "neutral",
            "pattern": "Более того, + [递进事实]",
            "meaning_zh": "而且；更有甚者",
            "meaning_en": "moreover, furthermore",
            "note": "播客与演讲中递进强化论点的利器",
        },
    ),
    (
        re.compile(r"\bпри\s+этом\b", re.I),
        {
            "expression": "при этом",
            "category": "观点与逻辑",
            "register": "neutral",
            "pattern": "[情况A]，при этом [同时存在的B]",
            "meaning_zh": "与此同时；并且还",
            "meaning_en": "at the same time / while doing so",
            "note": "比 и 更精准地连接两个同时存在或略带反差的事实",
        },
    ),
    (
        re.compile(r"\bтак\s+или\s+иначе\b", re.I),
        {
            "expression": "так или иначе",
            "category": "观点与逻辑",
            "register": "conversational",
            "pattern": "Так или иначе, + [必然结果]",
            "meaning_zh": "不管怎样；或早或晚总归",
            "meaning_en": "one way or another",
            "note": "跳过细节分歧、直接强调大方向必然性时的常用词块",
        },
    ),
    (
        re.compile(r"\bв\s+любом\s+случае\b", re.I),
        {
            "expression": "в любом случае",
            "category": "观点与逻辑",
            "register": "conversational",
            "pattern": "В любом случае, + [结论/决定]",
            "meaning_zh": "无论如何；不管怎样",
            "meaning_en": "in any case / anyway",
            "note": "日常对话和讨论收尾时极高频的兜底表达",
        },
    ),
    (
        re.compile(r"\bв\s+первую\s+очередь\b|\bпрежде\s+всего\b", re.I),
        {
            "expression": "в первую очередь",
            "category": "观点与逻辑",
            "register": "neutral",
            "pattern": "В первую очередь + [首要重点]",
            "meaning_zh": "首先；首要的是",
            "meaning_en": "first and foremost / above all",
            "note": "比 сухой（干巴巴的）во-первых 更自然地强调优先级",
        },
    ),
    (
        re.compile(r"\b(?:грубо|мягко|честно|проще|собственно|иначе)\s+говоря\b", re.I),
        {
            "expression": "честно / грубо / проще говоря",
            "category": "观点与逻辑",
            "register": "conversational",
            "pattern": "[грубо / мягко / проще / честно] говоря, ...",
            "meaning_zh": "粗略地/委婉地/简单地/坦白地说",
            "meaning_en": "roughly / mildly / simply / honestly speaking",
            "note": "俄语副动词 говоря 系列超实用家族，换一个副词就能精准控场",
        },
    ),
    (
        re.compile(r"\bна\s+первый\s+взгляд\b", re.I),
        {
            "expression": "на первый взгляд",
            "category": "观点与逻辑",
            "register": "neutral",
            "pattern": "На первый взгляд ..., но на самом деле ...",
            "meaning_zh": "乍一看；从表面上看",
            "meaning_en": "at first glance",
            "note": "常与 но / на самом деле 搭配，铺垫深层分析",
        },
    ),
    (
        re.compile(r"\bна\s+мой\s+взгляд\b", re.I),
        {
            "expression": "на мой взгляд",
            "category": "观点与逻辑",
            "register": "conversational",
            "pattern": "На мой взгляд, + [观点]",
            "meaning_zh": "在我看来；依我之见",
            "meaning_en": "in my view / the way I see it",
            "note": "比每次都说 я думаю 更地道、更具分寸感",
        },
    ),
    (
        re.compile(r"\bв\s+целом\b", re.I),
        {
            "expression": "в целом",
            "category": "观点与逻辑",
            "register": "neutral",
            "pattern": "В целом, + [整体评价]",
            "meaning_zh": "总体而言；整体上",
            "meaning_en": "overall, on the whole",
            "note": "做整体定调或综述时的高频词块",
        },
    ),
    (
        re.compile(r"\bтаким\s+образом\b", re.I),
        {
            "expression": "таким образом",
            "category": "观点与逻辑",
            "register": "neutral",
            "pattern": "Таким образом, + [推论]",
            "meaning_zh": "这样一来；由此可见",
            "meaning_en": "thus / in this way",
            "note": "自然串起前因后果的逻辑总结词块",
        },
    ),
    (
        re.compile(r"\bпо\s+большому\s+сч[ёе]ту\b", re.I),
        {
            "expression": "по большому счёту",
            "category": "观点与逻辑",
            "register": "conversational",
            "pattern": "По большому счёту, + [本质判断]",
            "meaning_zh": "从大局来看；归根结底",
            "meaning_en": "by and large / when it comes down to it",
            "note": "非常地道的俄语母语评论词块，播客访谈极常见",
        },
    ),
    # --- 地道习语 (Idioms, Metaphors & Fixed Chunks) ---
    (
        re.compile(r"\bза\s+кулисами\b", re.I),
        {
            "expression": "за кулисами",
            "category": "地道习语",
            "register": "conversational",
            "pattern": "происходить / оставаться за кулисами",
            "meaning_zh": "在幕后；不为人知的背后",
            "meaning_en": "behind the scenes",
            "note": "源自剧场“侧幕后”，口语中高频指代“幕后运作/台下付出”",
        },
    ),
    (
        re.compile(r"\bдруг\s+(?:с\s+другом|друга|другу|о\s+друге|от\s+друга)\b", re.I),
        {
            "expression": "друг с другом / друг друга",
            "category": "地道习语",
            "register": "neutral",
            "pattern": "[动词] + друг [介词] другом / друга",
            "meaning_zh": "彼此；互相",
            "meaning_en": "each other / one another",
            "note": "俄语相互代词整块：前置词夹在两个 друг 中间（друг с другом）",
        },
    ),
    (
        re.compile(r"\bв\s+последнее\s+время\b", re.I),
        {
            "expression": "в последнее время",
            "category": "地道习语",
            "register": "neutral",
            "pattern": "В последнее время + [趋势/变化]",
            "meaning_zh": "最近；近来这段时间",
            "meaning_en": "lately, recently",
            "note": "表达近来持续的趋势，比 недавно（某次不久前）更强调持续性",
        },
    ),
    (
        re.compile(r"\bдо\s+конца\b", re.I),
        {
            "expression": "до конца",
            "category": "地道习语",
            "register": "conversational",
            "pattern": "не до конца понимать / довести до конца",
            "meaning_zh": "彻底；完全到底",
            "meaning_en": "completely / all the way through",
            "note": "常与 понимать / осознавать 连用，表示“彻底想通/完全理解”",
        },
    ),
    (
        re.compile(r"\bсо\s+временем\b", re.I),
        {
            "expression": "со временем",
            "category": "地道习语",
            "register": "neutral",
            "pattern": "Со временем + [变化]",
            "meaning_zh": "随着时间的推移；久而久之",
            "meaning_en": "over time / in time",
            "note": "仅两词却极具表达力，整块记下直接替代冗长的时间从句",
        },
    ),
    (
        re.compile(r"\bрано\s+или\s+поздно\b", re.I),
        {
            "expression": "рано или поздно",
            "category": "地道习语",
            "register": "conversational",
            "pattern": "Рано или поздно + [将来时]",
            "meaning_zh": "迟早；早晚有一天",
            "meaning_en": "sooner or later",
            "note": "高频固定词块，语感与英文 sooner or later 完全对位",
        },
    ),
    (
        re.compile(r"\bни\s+в\s+коем\s+случае\b", re.I),
        {
            "expression": "ни в коем случае",
            "category": "地道习语",
            "register": "conversational",
            "pattern": "Ни в коем случае не + [动词]",
            "meaning_zh": "绝不；千万不要",
            "meaning_en": "under no circumstances / no way",
            "note": "俄语强烈劝阻或坚决否定的招牌词块，注意保留双重否定 не",
        },
    ),
    (
        re.compile(r"\bна\s+всякий\s+случай\b", re.I),
        {
            "expression": "на всякий случай",
            "category": "地道习语",
            "register": "conversational",
            "pattern": "[动作] + на всякий случай",
            "meaning_zh": "以防万一；保险起见",
            "meaning_en": "just in case",
            "note": "生活出行、工作沟通最高频实用词块之一",
        },
    ),
    (
        re.compile(r"\bбез\s+понятия\b", re.I),
        {
            "expression": "без понятия",
            "category": "地道习语",
            "register": "informal",
            "pattern": "Я (вообще) без понятия",
            "meaning_zh": "毫无头绪；完全不知道",
            "meaning_en": "no idea / clueless",
            "note": "比 я не знаю 更地道生动，相当于英文 I have no idea",
        },
    ),
    (
        re.compile(r"\bв\s+рамках\b", re.I),
        {
            "expression": "в рамках",
            "category": "地道习语",
            "register": "neutral",
            "pattern": "в рамках + [第二格：проекта / закона / исследования]",
            "meaning_zh": "在……的框架/范围内",
            "meaning_en": "within the framework of",
            "note": "职场、科技、学术访谈高频介词词块，固定搭配第二格",
        },
    ),
    (
        re.compile(r"\bв\s+ряде\b", re.I),
        {
            "expression": "в ряде + 复数第二格",
            "category": "地道习语",
            "register": "neutral",
            "pattern": "в ряде + [областей / случаев / стран]",
            "meaning_zh": "在若干/一系列……中",
            "meaning_en": "in a number of...",
            "note": "比 в нескольких 更干练，深度讨论常用",
        },
    ),
    (
        re.compile(r"\bв\s+курсе\b", re.I),
        {
            "expression": "быть в курсе",
            "category": "地道习语",
            "register": "conversational",
            "pattern": "быть в курсе + [дел / событий] / держать в курсе",
            "meaning_zh": "知情；了解情况；随时同步",
            "meaning_en": "to be in the loop / keep posted",
            "note": "держáть в ку́рсе = 有消息随时通知我，职场与日常必备",
        },
    ),
    (
        re.compile(r"\bкак\s+раз\b", re.I),
        {
            "expression": "как раз",
            "category": "地道习语",
            "register": "conversational",
            "pattern": "как раз + [то, что нужно / сейчас / об этом]",
            "meaning_zh": "正好；恰恰就是",
            "meaning_en": "just / right / precisely",
            "note": "精准呼应上下文的口语高频词块（Я как раз об этом думал）",
        },
    ),
    (
        re.compile(r"\bсамо\s+собой(?:\s+разумеется)?\b", re.I),
        {
            "expression": "само собой",
            "category": "地道习语",
            "register": "conversational",
            "pattern": "Само собой (разумеется), ...",
            "meaning_zh": "那当然；不言而喻",
            "meaning_en": "it goes without saying / naturally",
            "note": "比单说 конечно 更有“理所当然、自然而然”的母语质感",
        },
    ),
    # --- 口语语气 (Conversational Fillers & Discourse Softeners — ranked after substantive chunks) ---
    (
        re.compile(r"\bну,\s*короче\b", re.I),
        {
            "expression": "ну, короче",
            "category": "口语语气",
            "register": "informal",
            "pattern": "Ну, короче, + [重点总结]",
            "meaning_zh": "嗯，总之 / 长话短说",
            "meaning_en": "well, long story short",
            "note": "高频口语开场/过渡词，用于快速切入重点",
        },
    ),
    (
        re.compile(r"\bкороче\b", re.I),
        {
            "expression": "короче",
            "category": "口语语气",
            "register": "informal",
            "pattern": "Короче, + [结论]",
            "meaning_zh": "总之；简而言之",
            "meaning_en": "in short, anyway",
            "note": "口语中常作连接词，并不表示字面“更短”",
        },
    ),
    (
        re.compile(r"\bесли\s+честно\b", re.I),
        {
            "expression": "если честно",
            "category": "口语语气",
            "register": "conversational",
            "pattern": "Если честно, + [真实想法]",
            "meaning_zh": "说实话；老实说",
            "meaning_en": "to be honest, honestly",
            "note": "日常对话高频插入语，缓冲语气并引出真实想法",
        },
    ),
    (
        re.compile(r"\bпрям\b", re.I),
        {
            "expression": "прям",
            "category": "口语语气",
            "register": "informal",
            "pattern": "прям + [形容词/副词/动词]",
            "meaning_zh": "简直；真（= прямо）",
            "meaning_en": "literally, really, straight up",
            "note": "прямо 的口语缩略形式，几乎仅见于真实口语与采访",
        },
    ),
    (
        re.compile(r"\bну,\s*как\s+сказать\b|\bкак\s+сказать\b", re.I),
        {
            "expression": "ну, как сказать",
            "category": "口语语气",
            "register": "conversational",
            "pattern": "Ну, как сказать...",
            "meaning_zh": "怎么说呢……",
            "meaning_en": "well, how should I put it...",
            "note": "母语者组织语言或委婉评价时的经典停顿表达",
        },
    ),
    (
        re.compile(r"\bскажем\s+так\b", re.I),
        {
            "expression": "скажем так",
            "category": "口语语气",
            "register": "conversational",
            "pattern": "Скажем так, + [委婉/概括表达]",
            "meaning_zh": "这么说吧；姑且说",
            "meaning_en": "let's put it this way",
            "note": "访谈嘉宾斟酌措辞、委婉概括时的极高频缓冲词块",
        },
    ),
    (
        re.compile(r"\bв\s+общем(?:-то)?\b", re.I),
        {
            "expression": "в общем",
            "category": "口语语气",
            "register": "conversational",
            "pattern": "В общем, + [概括]",
            "meaning_zh": "总的来说；反正",
            "meaning_en": "in general, basically",
            "note": "口语总结或收束话题时常用",
        },
    ),
    (
        re.compile(r"\bмежду\s+прочим\b", re.I),
        {
            "expression": "между прочим",
            "category": "口语语气",
            "register": "conversational",
            "pattern": "Между прочим, + [补充信息]",
            "meaning_zh": "顺便一提；话说回来",
            "meaning_en": "by the way / incidentally",
            "note": "补充一个容易被忽略但其实很关键的细节",
        },
    ),
    (
        re.compile(r"\bкстати\b", re.I),
        {
            "expression": "кстати",
            "category": "口语语气",
            "register": "conversational",
            "pattern": "Кстати, + [新话题]",
            "meaning_zh": "顺便说一句；对了",
            "meaning_en": "by the way",
            "note": "自然切换话题或顺势插话",
        },
    ),
    (
        re.compile(r"\bтипа\b", re.I),
        {
            "expression": "типа",
            "category": "口语语气",
            "register": "informal",
            "pattern": "типа + [举例/模糊描述]",
            "meaning_zh": "就像是；大概（类似英文 like）",
            "meaning_en": "like, sort of",
            "note": "年轻人口语与街头采访极高频缓冲词",
        },
    ),
    (
        re.compile(r"\bвообще\b", re.I),
        {
            "expression": "вообще",
            "category": "口语语气",
            "register": "conversational",
            "pattern": "вообще нет + [第二格] / что такое вообще ...?",
            "meaning_zh": "根本；完全；总体上",
            "meaning_en": "at all, in general, actually",
            "note": "配否定词表示“根本不”，配疑问词表示“到底……”",
        },
    ),
    (
        re.compile(r"\bслушай(?:те)?\b", re.I),
        {
            "expression": "слушай",
            "category": "口语语气",
            "register": "informal",
            "pattern": "Слушай, + [提议/转折]",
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


_HOMOGRAPH_CUES_LEMMAS: dict[str, tuple[tuple[str, str], tuple[str, str]]] = {
    "плачу": (("плакать", "VERB"), ("платить", "VERB")),
    "стоит": (("стоить", "VERB"), ("стоять", "VERB")),
    "стоят": (("стоить", "VERB"), ("стоять", "VERB")),
    "стою": (("стоить", "VERB"), ("стоять", "VERB")),
    "уже": (("узкий", "COMP"), ("уже", "ADVB")),
    "дорога": (("дорога", "NOUN"), ("дорогой", "ADJS")),
    "дома": (("дома", "ADVB"), ("дом", "NOUN")),
}


_RU_EDGE_PUNCT_RE = re.compile(
    r"^[\s.,;:!?¡¿\"'«»„“”‘’()\[\]{}<>—–\-…/|\\]+|[\s.,;:!?¡¿\"'«»„“”‘’()\[\]{}<>—–\-…/|\\]+$"
)


def analyze_word(
    word: str, sentence: str = "", include_paradigm: bool = True, *, resolver=None
) -> dict[str, Any]:
    word = _RU_EDGE_PUNCT_RE.sub("", word or "") or (word or "").strip()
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

    # General protection for short all-caps Cyrillic acronyms (2..5 chars, not an all-caps shouting sentence).
    # Words containing 'ё' (e.g. ЖИВЁТ, ВСЁ, ЕЩЁ) are genuine Russian words, never acronyms — let them fall through
    # to normal morphology and RussianStressResolver (which applies rule:yo / OpenRussian).
    if (
        2 <= len(raw_surface) <= 5
        and raw_surface.isupper()
        and "ё" not in clean
        and bool(re.fullmatch(r"[А-Я]+", raw_surface))
        and not (sentence and len(sentence) >= 12 and sentence.isupper())
    ):
        acro_detail = (resolver or RussianStressResolver()).resolve_word(word, sentence)
        acro_stressed = acro_detail.get("stressedForm") or ""
        acro_conf = "high" if acro_detail.get("confidence") == "VERIFIED" else "unknown"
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
            "stressed_lemma": acro_stressed or raw_surface,
        }
        return {
            "surface": word,
            "stress_detail": acro_detail,
            "external_stress_links": links(raw_surface),
            "normalized": clean,
            "is_russian": True,
            "primary": primary_gen_acro,
            "candidates": [primary_gen_acro],
            "is_ambiguous": False,
            "disambiguation_note": "全大写西里尔字母缩略词（按原样保留，不强行作名词变格还原）",
            "stressed_form": acro_stressed,
            "stress_confidence": acro_conf,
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

    # Fallback homograph heuristics when offline stress lexicon is absent or unresolved
    if not disambiguation_note and len({c["lemma"] for c in candidates}) > 1:
        if sentence and clean in _HOMOGRAPH_CUES_LEMMAS and clean in CUES:
            ctx_text = stress_plain(sentence).replace("ё", "е").replace(",", "")
            if len(re.findall(r"\b" + re.escape(clean) + r"\b", ctx_text)) == 1:
                hits = [
                    bool(re.search(r"\b(?:" + pattern + ")", ctx_text))
                    for pattern in CUES[clean]
                ]
                if sum(hits) == 1:
                    target_lemma, target_pos = _HOMOGRAPH_CUES_LEMMAS[clean][1 if hits[1] else 0]
                    for idx, cand in enumerate(candidates):
                        if cand["lemma"] == target_lemma and (not target_pos or cand["pos"] == target_pos):
                            selected_idx = idx
                            disambiguation_note = "语境启发式匹配 " + target_lemma
                            break
                    else:
                        for idx, cand in enumerate(candidates):
                            if cand["lemma"] == target_lemma:
                                selected_idx = idx
                                disambiguation_note = "语境启发式匹配 " + target_lemma
                                break
        if not disambiguation_note and clean == "плачу" and candidates[selected_idx]["lemma"] == "плач":
            # Prefer common verbs (платить / плакать) over obscure dative noun плач on score ties,
            # while keeping is_ambiguous=True and preserving all candidates.
            for idx, cand in enumerate(candidates):
                if cand["pos"] == "VERB" and cand["lemma"] in ("платить", "плакать"):
                    selected_idx = idx
                    break

    primary = candidates[selected_idx]
    if not detail.get("lemma") and primary.get("lemma"):
        detail = {**detail, "lemma": primary["lemma"]}
    distinct_lemmas = {c["lemma"] for c in candidates}
    offline_homograph = (
        detail["confidence"] == "UNKNOWN"
        and not disambiguation_note
        and clean in CUES
    )
    if offline_homograph:
        detail = {**detail, "ambiguous": True}
    is_ambiguous = detail["ambiguous"] or (
        (len(distinct_lemmas) > 1 and not disambiguation_note)
        or (len(candidates) > 1 and primary["score"] < 0.75 and not disambiguation_note)
    )

    if is_ambiguous and not disambiguation_note:
        if offline_homograph:
            disambiguation_note = "高频俄语重音同形词，不同重音对应不同词义，请结合语境判断或启用离线重音词典。"
        else:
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
