from __future__ import annotations

import re
from typing import Any

# Preserve Spanish diacritics (á é í ó ú ü ñ) and inverted punctuation (¿ ¡)
ES_TOKEN_RE = re.compile(
    r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9]+|[^\s]",
    re.UNICODE,
)
ES_WORD_RE = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]")

SPANISH_ACRONYMS: dict[str, dict[str, Any]] = {
    "IA": {"zh": "人工智能（Inteligencia Artificial）", "en": "Artificial Intelligence (AI)", "full": "Inteligencia Artificial"},
    "LLM": {
        "zh": "大语言模型（Large Language Model）",
        "en": "Large Language Model",
        "full": "Modelo de lenguaje grande (LLM)",
        "senses": ["大语言模型（Large Language Model）", "法学硕士（LL.M.，法律语境）"],
    },
    "AGI": {"zh": "通用人工智能（AGI）", "en": "Artificial General Intelligence", "full": "Inteligencia Artificial General"},
    "API": {"zh": "应用程序接口（API）", "en": "Application Programming Interface", "full": "Interfaz de programación de aplicaciones"},
    "ONU": {"zh": "联合国（Organización de las Naciones Unidas）", "en": "United Nations (UN)", "full": "Organización de las Naciones Unidas"},
    "UE": {"zh": "欧盟（Unión Europea）", "en": "European Union (EU)", "full": "Unión Europea"},
    "EEUU": {"zh": "美国（Estados Unidos）", "en": "United States (USA)", "full": "Estados Unidos"},
    "PIB": {"zh": "国内生产总值（PIB / GDP）", "en": "GDP (Gross Domestic Product)", "full": "Producto Interior Bruto"},
    "IVA": {"zh": "增值税（IVA / VAT）", "en": "VAT (Value-Added Tax)", "full": "Impuesto sobre el Valor Añadido"},
    "ONG": {"zh": "非政府组织（ONG / NGO）", "en": "NGO", "full": "Organización no gubernamental"},
    "OMS": {"zh": "世界卫生组织（OMS / WHO）", "en": "WHO", "full": "Organización Mundial de la Salud"},
    "OTAN": {"zh": "北约（OTAN / NATO）", "en": "NATO", "full": "Organización del Tratado del Atlántico Norte"},
    "FMI": {"zh": "国际货币基金组织（FMI / IMF）", "en": "IMF", "full": "Fondo Monetario Internacional"},
    "RAE": {"zh": "西班牙皇家学院（RAE）", "en": "Royal Spanish Academy", "full": "Real Academia Española"},
    "DNI": {"zh": "西班牙国民身份证（DNI）", "en": "Spanish National ID", "full": "Documento Nacional de Identidad"},
    "NIE": {"zh": "外国人居留证号（NIE）", "en": "Foreigner Identity Number", "full": "Número de Identidad de Extranjero"},
    "IPC": {"zh": "居民消费价格指数（IPC / CPI）", "en": "Consumer Price Index (CPI)", "full": "Índice de Precios de Consumo"},
    "PYME": {"zh": "中小企业（PYME / SME）", "en": "Small and Medium-sized Enterprise (SME)", "full": "Pequeña y mediana empresa"},
    "RRHH": {"zh": "人力资源（RR.HH. / HR）", "en": "Human Resources (HR)", "full": "Recursos Humanos"},
    "TIC": {"zh": "信息与通信技术（TIC / ICT）", "en": "ICT", "full": "Tecnologías de la Información y la Comunicación"},
    "CEO": {"zh": "首席执行官（CEO）", "en": "Chief Executive Officer", "full": "Director ejecutivo (CEO)"},
    "GPU": {"zh": "图形处理器（GPU）", "en": "Graphics Processing Unit", "full": "Unidad de procesamiento gráfico"},
    "CPU": {"zh": "中央处理器（CPU）", "en": "Central Processing Unit", "full": "Unidad central de procesamiento"},
}

_UNAMBIGUOUS_LOWER_ES_ACRONYMS: set[str] = {
    "llm", "agi", "api", "onu", "eeuu", "pib", "ong", "oms", "otan", "fmi", "dni", "nie", "pyme", "rrhh", "ceo", "gpu", "cpu",
}
_ES_ACRONYM_SURFACE_RE = re.compile(r"^[A-ZÁÉÍÓÚÜÑ]{2,6}s?$")


def lookup_spanish_acronym(word: str) -> tuple[str, dict[str, Any]] | None:
    raw = (word or "").strip().strip(".,;:!?\"'()[]{}«»—–-¡¿")
    if not raw:
        return None
    if _ES_ACRONYM_SURFACE_RE.fullmatch(raw):
        stem = raw[:-1] if len(raw) >= 3 and raw.endswith("s") and raw[:-1].isupper() else raw
        if stem in SPANISH_ACRONYMS:
            return stem, SPANISH_ACRONYMS[stem]
    low = raw.lower()
    low_stem = low[:-1] if len(low) >= 4 and low.endswith("s") and low[:-1] in _UNAMBIGUOUS_LOWER_ES_ACRONYMS else low
    if low_stem in _UNAMBIGUOUS_LOWER_ES_ACRONYMS:
        key = low_stem.upper()
        if key in SPANISH_ACRONYMS:
            return key, SPANISH_ACRONYMS[key]
    return None

# Diacritic-sensitive homographs that MUST NEVER be merged
ES_DIACRITIC_HOMOGRAPHS: dict[str, dict[str, str]] = {
    "si": {"lemma": "si", "pos": "CONJ", "pos_zh": "连词", "zh": "如果；是否", "en": "if; whether", "note": "无重音符号：连词（如果/是否），区别于 sí（是/自己）"},
    "sí": {"lemma": "sí", "pos": "ADVB", "pos_zh": "副词/代词", "zh": "是；对；自己（前置词后）", "en": "yes; oneself", "note": "带重音符号：肯定副词或反身代词，区别于 si（如果）"},
    "el": {"lemma": "el", "pos": "ART", "pos_zh": "定冠词(阳性单数)", "zh": "这个（阳性单数定冠词）", "en": "the (masc. sg.)", "note": "无重音符号：阳性定冠词，区别于 él（他）"},
    "él": {"lemma": "él", "pos": "NPRO", "pos_zh": "人称代词(第三人称单数)", "zh": "他", "en": "he; him", "note": "带重音符号：主格/前置词格人称代词“他”，区别于 el（定冠词）"},
    "tu": {"lemma": "tu", "pos": "DET", "pos_zh": "物主限定词", "zh": "你的", "en": "your (sg.)", "note": "无重音符号：非重读物主形容词“你的”，区别于 tú（你）"},
    "tú": {"lemma": "tú", "pos": "NPRO", "pos_zh": "人称代词(第二人称单数)", "zh": "你", "en": "you (informal sg.)", "note": "带重音符号：第二人称单数主格代词“你”（区别于拉美常见 vos / usted）"},
    "mas": {"lemma": "mas", "pos": "CONJ", "pos_zh": "连词(书面)", "zh": "但是；然而（= pero）", "en": "but (literary)", "note": "无重音符号：书面转折连词，区别于 más（更/多）"},
    "más": {"lemma": "más", "pos": "ADVB", "pos_zh": "副词", "zh": "更；更多；加", "en": "more, most, plus", "note": "带重音符号：程度副词，区别于 mas（但是）"},
    "ano": {"lemma": "ano", "pos": "NOUN", "pos_zh": "名词(阳性)", "zh": "肛门", "en": "anus", "note": "无 ñ：与 año（年）词义完全不同，切勿混淆"},
    "año": {"lemma": "año", "pos": "NOUN", "pos_zh": "名词(阳性)", "zh": "年；岁", "en": "year", "note": "带 ñ：年/岁（如 veinte años 二十岁），区别于 ano"},
    "años": {"lemma": "año", "pos": "NOUN", "pos_zh": "名词(阳性复数)", "zh": "年；岁（复数）", "en": "years", "note": "带 ñ 的复数形式，词元为 año"},
}

# Offline core Spanish verb forms & vocabulary (covers V2.1 test corpus + high-frequency irregulars)
ES_VERB_FORMS: dict[str, dict[str, str]] = {
    # hablar
    "hablar": {"lemma": "hablar", "mood": "Infinitivo", "tense": "", "person": "", "number": "", "zh": "说；讲", "en": "to speak, talk"},
    "hablo": {"lemma": "hablar", "mood": "Indicativo", "tense": "Presente", "person": "1per", "number": "sing", "zh": "我说", "en": "I speak"},
    "hablas": {"lemma": "hablar", "mood": "Indicativo", "tense": "Presente", "person": "2per", "number": "sing", "zh": "你说", "en": "you speak"},
    "habla": {"lemma": "hablar", "mood": "Indicativo", "tense": "Presente", "person": "3per", "number": "sing", "zh": "他/她说", "en": "he/she speaks"},
    "hablamos": {"lemma": "hablar", "mood": "Indicativo", "tense": "Presente / Pretérito", "person": "1per", "number": "plur", "zh": "我们说", "en": "we speak / spoke"},
    "hablé": {"lemma": "hablar", "mood": "Indicativo", "tense": "Pretérito indefinido", "person": "1per", "number": "sing", "zh": "我说了（简单过去时）", "en": "I spoke"},
    "hablando": {"lemma": "hablar", "mood": "Gerundio", "tense": "", "person": "", "number": "", "zh": "正在说（副动词）", "en": "speaking"},
    "hablado": {"lemma": "hablar", "mood": "Participio", "tense": "", "person": "", "number": "sing", "zh": "说过的（过去分词）", "en": "spoken"},
    # tener
    "tener": {"lemma": "tener", "mood": "Infinitivo", "tense": "", "person": "", "number": "", "zh": "有；拥有", "en": "to have"},
    "tengo": {"lemma": "tener", "mood": "Indicativo", "tense": "Presente", "person": "1per", "number": "sing", "zh": "我有", "en": "I have"},
    "tienes": {"lemma": "tener", "mood": "Indicativo", "tense": "Presente", "person": "2per", "number": "sing", "zh": "你有", "en": "you have"},
    "tiene": {"lemma": "tener", "mood": "Indicativo", "tense": "Presente", "person": "3per", "number": "sing", "zh": "他/她有；（年龄）……岁", "en": "has / is (age)"},
    "tenemos": {"lemma": "tener", "mood": "Indicativo", "tense": "Presente", "person": "1per", "number": "plur", "zh": "我们有", "en": "we have"},
    "tuve": {"lemma": "tener", "mood": "Indicativo", "tense": "Pretérito indefinido", "person": "1per", "number": "sing", "zh": "我曾有/不得不（不规则简单过去时）", "en": "I had"},
    "tuvo": {"lemma": "tener", "mood": "Indicativo", "tense": "Pretérito indefinido", "person": "3per", "number": "sing", "zh": "他/她曾有", "en": "he/she had"},
    "tendría": {"lemma": "tener", "mood": "Condicional", "tense": "Condicional simple", "person": "1per/3per", "number": "sing", "zh": "会有；将会有（条件式）", "en": "would have"},
    "tuviera": {"lemma": "tener", "mood": "Subjuntivo", "tense": "Pretérito imperfecto de subjuntivo", "person": "1per/3per", "number": "sing", "zh": "如果有（虚拟式过去未完成时）", "en": "had (subjunctive)"},
    "tenido": {"lemma": "tener", "mood": "Participio", "tense": "", "person": "", "number": "sing", "zh": "有过的（过去分词，常构成复合时态）", "en": "had (past participle)"},
    # ser / estar / haber
    "ser": {"lemma": "ser", "mood": "Infinitivo", "tense": "", "person": "", "number": "", "zh": "是（本质/永久属性）", "en": "to be (essential)"},
    "es": {"lemma": "ser", "mood": "Indicativo", "tense": "Presente", "person": "3per", "number": "sing", "zh": "是", "en": "is"},
    "sea": {"lemma": "ser", "mood": "Subjuntivo", "tense": "Presente de subjuntivo", "person": "1per/3per", "number": "sing", "zh": "是（现在虚拟式，如 no creo que sea）", "en": "be (present subjunctive)"},
    "fue": {"lemma": "ser", "mood": "Indicativo", "tense": "Pretérito indefinido", "person": "3per", "number": "sing", "zh": "曾是；去了（ser/ir 同形）", "en": "was / went"},
    "estar": {"lemma": "estar", "mood": "Infinitivo", "tense": "", "person": "", "number": "", "zh": "在；处于（状态/位置）", "en": "to be (state/location)"},
    "está": {"lemma": "estar", "mood": "Indicativo", "tense": "Presente", "person": "3per", "number": "sing", "zh": "在；处于", "en": "is (state/location)"},
    "estaba": {"lemma": "estar", "mood": "Indicativo", "tense": "Pretérito imperfecto", "person": "1per/3per", "number": "sing", "zh": "当时处于（过去未完成时）", "en": "was (imperfect)"},
    "haber": {"lemma": "haber", "mood": "Infinitivo", "tense": "", "person": "", "number": "", "zh": "有（助动词，构成复合时态）", "en": "to have (auxiliary)"},
    "hubiera": {"lemma": "haber", "mood": "Subjuntivo", "tense": "Pretérito imperfecto de subjuntivo", "person": "1per/3per", "number": "sing", "zh": "（虚拟过去完成时助动词）如果曾……", "en": "had (past subjunctive aux.)"},
    "habría": {"lemma": "haber", "mood": "Condicional", "tense": "Condicional simple", "person": "1per/3per", "number": "sing", "zh": "（条件完成时助动词）就会……", "en": "would have (aux.)"},
    # Other verbs in V2.1 corpus
    "llamo": {"lemma": "llamarse", "mood": "Indicativo", "tense": "Presente", "person": "1per", "number": "sing", "zh": "我叫（自复动词 llamarse）", "en": "I call myself / my name is"},
    "vivo": {"lemma": "vivir", "mood": "Indicativo", "tense": "Presente", "person": "1per", "number": "sing", "zh": "我居住", "en": "I live"},
    "trabajar": {"lemma": "trabajar", "mood": "Infinitivo", "tense": "", "person": "", "number": "", "zh": "工作", "en": "to work"},
    "viajado": {"lemma": "viajar", "mood": "Participio", "tense": "", "person": "", "number": "sing", "zh": "旅行过的（habría viajado 条件完成时）", "en": "traveled"},
    "creo": {"lemma": "creer", "mood": "Indicativo", "tense": "Presente", "person": "1per", "number": "sing", "zh": "我认为；相信（否定后接虚拟式）", "en": "I believe, think"},
    "di": {"lemma": "dar", "mood": "Indicativo", "tense": "Pretérito indefinido", "person": "1per", "number": "sing", "zh": "我给了（me di cuenta：我意识到）", "en": "I gave"},
    "podrías": {"lemma": "poder", "mood": "Condicional", "tense": "Condicional simple", "person": "2per", "number": "sing", "zh": "你能……吗（礼貌请求）", "en": "could you"},
    "explicar": {"lemma": "explicar", "mood": "Infinitivo", "tense": "", "person": "", "number": "", "zh": "解释；说明", "en": "to explain"},
    "sabe": {"lemma": "saber", "mood": "Indicativo", "tense": "Presente", "person": "3per", "number": "sing", "zh": "知道；会（知识/事实，区别于 conocer）", "en": "knows (fact/how to)"},
    "quieres": {"lemma": "querer", "mood": "Indicativo", "tense": "Presente", "person": "2per", "number": "sing", "zh": "你想；你要", "en": "you want"},
    "venir": {"lemma": "venir", "mood": "Infinitivo", "tense": "", "person": "", "number": "", "zh": "来", "en": "to come"},
}

ES_VOCAB_GLOSSARY: dict[str, dict[str, str]] = {
    "me": {"lemma": "me", "pos": "NPRO", "pos_zh": "代词(第一人称宾/与/自复)", "zh": "我；我自己", "en": "me / myself"},
    "carlos": {"lemma": "Carlos", "pos": "NOUN", "pos_zh": "专有名词", "zh": "卡洛斯", "en": "Carlos"},
    "y": {"lemma": "y", "pos": "CONJ", "pos_zh": "连词", "zh": "和；与", "en": "and"},
    "en": {"lemma": "en", "pos": "PREP", "pos_zh": "前置词", "zh": "在……里；在（某地）", "en": "in, on, at"},
    "madrid": {"lemma": "Madrid", "pos": "NOUN", "pos_zh": "专有名词", "zh": "马德里", "en": "Madrid"},
    "ayer": {"lemma": "ayer", "pos": "ADVB", "pos_zh": "副词", "zh": "昨天", "en": "yesterday"},
    "que": {"lemma": "que", "pos": "CONJ", "pos_zh": "连词/关系代词", "zh": "（引导从句）；……的", "en": "that / which"},
    "hasta": {"lemma": "hasta", "pos": "PREP", "pos_zh": "前置词", "zh": "直到", "en": "until"},
    "tarde": {"lemma": "tarde", "pos": "ADVB", "pos_zh": "副词/名词", "zh": "晚；迟；下午", "en": "late; afternoon"},
    "tiempo": {"lemma": "tiempo", "pos": "NOUN", "pos_zh": "名词(阳性)", "zh": "时间；天气", "en": "time; weather"},
    "a": {"lemma": "a", "pos": "PREP", "pos_zh": "前置词", "zh": "向；到；在", "en": "to, at"},
    "españa": {"lemma": "España", "pos": "NOUN", "pos_zh": "专有名词", "zh": "西班牙", "en": "Spain"},
    "no": {"lemma": "no", "pos": "PRCL", "pos_zh": "否定词", "zh": "不；没有", "en": "no, not"},
    "una": {"lemma": "uno", "pos": "DET", "pos_zh": "不定冠词(阴性)", "zh": "一个", "en": "a, an (fem.)"},
    "buena": {"lemma": "bueno", "pos": "ADJF", "pos_zh": "形容词(阴性)", "zh": "好的", "en": "good (fem.)"},
    "idea": {"lemma": "idea", "pos": "NOUN", "pos_zh": "名词(阴性)", "zh": "主意；想法", "en": "idea"},
    "cuenta": {"lemma": "cuenta", "pos": "NOUN", "pos_zh": "名词(阴性)", "zh": "账单；意识（darse cuenta de）", "en": "account; realization"},
    "de": {"lemma": "de", "pos": "PREP", "pos_zh": "前置词", "zh": "……的；关于；从", "en": "of, from, about"},
    "equivocado": {"lemma": "equivocado", "pos": "ADJF", "pos_zh": "形容词(阳性)", "zh": "弄错的；错误的", "en": "mistaken, wrong"},
    "otra": {"lemma": "otro", "pos": "DET", "pos_zh": "限定词(阴性)", "zh": "另一个；再（otra vez 再一次）", "en": "another, other"},
    "vez": {"lemma": "vez", "pos": "NOUN", "pos_zh": "名词(阴性)", "zh": "次；回", "en": "time, occasion"},
    "mi": {"lemma": "mi", "pos": "DET", "pos_zh": "物主限定词", "zh": "我的", "en": "my"},
    "hermano": {"lemma": "hermano", "pos": "NOUN", "pos_zh": "名词(阳性)", "zh": "哥哥；弟弟", "en": "brother"},
    "veinte": {"lemma": "veinte", "pos": "NUMR", "pos_zh": "数词", "zh": "二十", "en": "twenty"},
}

ES_COLLOQUIAL_PATTERNS: list[tuple[re.Pattern[str], dict[str, str]]] = [
    (
        re.compile(r"\b(?:tener|tengo|tienes|tiene|tenemos|tuve|tuvo|tendría)\s+que\b", re.I),
        {
            "expression": "tener que + 不定式",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "tener que + [动词原形]",
            "meaning_zh": "不得不；必须做某事",
            "meaning_en": "to have to (do something)",
            "note": "后接动词原形（如 tuve que trabajar），区别于 hay que（泛指必须）",
        },
    ),
    (
        re.compile(r"\b(?:me|te|se|nos|os)\s+(?:di|diste|dio|dimos|doy|da)\s+cuenta\s+de\b|\bdarse\s+cuenta\s+de\b", re.I),
        {
            "expression": "darse cuenta de",
            "category": "动词搭配",
            "register": "conversational",
            "pattern": "darse cuenta de + [名词 / que ...]",
            "meaning_zh": "意识到；发觉",
            "meaning_en": "to realize, notice",
            "note": "代词式动词词块，必须带前置词 de（如 me di cuenta de que...）",
        },
    ),
    (
        re.compile(r"\bechar\s+de\s+menos\b", re.I),
        {
            "expression": "echar de menos",
            "category": "地道习语",
            "register": "conversational",
            "pattern": "echar de menos + [a alguien / algo]",
            "meaning_zh": "想念；怀念（西班牙常用，拉美多用 extrañar）",
            "meaning_en": "to miss someone/something",
            "note": "地区差异提示：西班牙本土高频用 echar de menos，拉美多说 extrañar",
        },
    ),
    (
        re.compile(r"\bacabar\s+de\b", re.I),
        {
            "expression": "acabar de + 不定式",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "acabar de + [动词原形]",
            "meaning_zh": "刚刚做完某事",
            "meaning_en": "to have just done something",
            "note": "一般现在时 acabar de + 原形表示“刚刚……”",
        },
    ),
    (
        re.compile(r"\bno\s+creo\s+que\b", re.I),
        {
            "expression": "no creo que + 虚拟式",
            "category": "句型框架",
            "register": "neutral",
            "pattern": "No creo que + [虚拟式从句]",
            "meaning_zh": "我不认为……",
            "meaning_en": "I don't think that...",
            "note": "否定观点动词 creer/pensar 引导从句时必须使用虚拟式（如 no creo que sea）",
        },
    ),
    (
        re.compile(r"\bsi\s+hubiera\b", re.I),
        {
            "expression": "Si + 虚拟过去完成时, 条件完成时",
            "category": "句型框架",
            "register": "neutral",
            "pattern": "Si hubiera + [过去分词], habría + [过去分词]",
            "meaning_zh": "如果当时……的话，本来就会……（与过去事实相反）",
            "meaning_en": "If I had..., I would have...",
            "note": "第三类虚拟条件句整块框架，表达对过去的假设或遗憾",
        },
    ),
    (
        re.compile(r"\ben\s+realidad\b|\bde\s+hecho\b", re.I),
        {
            "expression": "en realidad / de hecho",
            "category": "观点与逻辑",
            "register": "conversational",
            "pattern": "En realidad / De hecho, + [真实情况]",
            "meaning_zh": "实际上；事实上",
            "meaning_en": "actually, in fact",
            "note": "西语口语反转或补充真实情况的高频词块",
        },
    ),
    (
        re.compile(r"\bsin\s+embargo\b", re.I),
        {
            "expression": "sin embargo",
            "category": "观点与逻辑",
            "register": "neutral",
            "pattern": "Sin embargo, + [转折观点]",
            "meaning_zh": "然而；尽管如此",
            "meaning_en": "however, nevertheless",
            "note": "比 pero 更有层次感的转折词块",
        },
    ),
    (
        re.compile(r"\ba\s+lo\s+mejor\b", re.I),
        {
            "expression": "a lo mejor",
            "category": "地道习语",
            "register": "conversational",
            "pattern": "A lo mejor + [陈述式]",
            "meaning_zh": "也许；说不定（后接陈述式）",
            "meaning_en": "maybe, perhaps",
            "note": "语法要点：a lo mejor 后通常接陈述式（Indicativo），而 quizá(s)/tal vez 可接虚拟式",
        },
    ),
    (
        re.compile(r"\bpor\s+si\s+acaso\b", re.I),
        {
            "expression": "por si acaso",
            "category": "地道习语",
            "register": "conversational",
            "pattern": "[动作] + por si acaso",
            "meaning_zh": "以防万一",
            "meaning_en": "just in case",
            "note": "日常对话高频插入语",
        },
    ),
    (
        re.compile(r"\bpor\s+cierto\b", re.I),
        {
            "expression": "por cierto",
            "category": "口语语气",
            "register": "conversational",
            "pattern": "Por cierto, + [顺便引出的话题]",
            "meaning_zh": "顺便说一句；对了",
            "meaning_en": "by the way",
            "note": "自然切换话题的西语高频口语标记",
        },
    ),
    (
        re.compile(r"\botra\s+vez\b", re.I),
        {
            "expression": "otra vez",
            "category": "地道习语",
            "register": "neutral",
            "pattern": "[动词] + otra vez",
            "meaning_zh": "再一次；重新",
            "meaning_en": "again, once more",
            "note": "同义表达：de nuevo",
        },
    ),
]

ENCLITIC_ACCENT_RESTORE = str.maketrans("áéíóú", "aeiou")
ENCLITIC_RE = re.compile(
    r"^(?P<stem>.+?(?:[aeiáéí]r|ndo))(?P<clitics>(?:me|te|se|nos|os|lo|la|los|las|le|les){1,2})$",
    re.I,
)


def normalize_es(text: str, fold_accents: bool = False) -> str:
    """Lowercase Spanish text while preserving á é í ó ú ü ñ by default."""
    cleaned = text.strip().lower()
    if fold_accents:
        cleaned = cleaned.translate(str.maketrans("áéíóúü", "aeiouu"))
    return cleaned


def is_spanish_word(token: str) -> bool:
    return bool(ES_WORD_RE.search(token))


def tokenize_es(text: str) -> list[dict[str, Any]]:
    tokens: list[dict[str, Any]] = []
    for idx, m in enumerate(ES_TOKEN_RE.finditer(text)):
        surface = m.group(0)
        is_punct = not bool(re.search(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9]", surface))
        tokens.append(
            {
                "token_index": idx,
                "surface": surface,
                "normalized": normalize_es(surface),
                "start_char": m.start(),
                "end_char": m.end(),
                "is_punctuation": is_punct,
            }
        )
    return tokens


def _split_enclitics(clean: str) -> tuple[str, list[str]] | None:
    m = ENCLITIC_RE.match(clean)
    if not m:
        return None
    raw_stem = m.group("stem").translate(ENCLITIC_ACCENT_RESTORE)
    raw_clitics = m.group("clitics")
    # Parse 2-3 char clitic tokens greedily (e.g., melo -> ['me', 'lo'])
    clitics: list[str] = []
    rest = raw_clitics
    while rest:
        matched = False
        for c in ("nos", "los", "las", "les", "me", "te", "se", "os", "lo", "la", "le"):
            if rest.startswith(c):
                clitics.append(c)
                rest = rest[len(c) :]
                matched = True
                break
        if not matched:
            return None
    if len(raw_stem) < 3:
        return None
    return raw_stem, clitics


def _build_verb_paradigm_es(lemma: str) -> list[dict[str, str]]:
    forms: list[dict[str, str]] = []
    for word, meta in ES_VERB_FORMS.items():
        if meta["lemma"] == lemma:
            label = " · ".join(x for x in (meta["mood"], meta["tense"], meta["person"], meta["number"]) if x)
            forms.append({"form": word, "label": label or meta["mood"], "raw_tag": meta["tense"] or meta["mood"]})
    return forms


_ES_EDGE_PUNCT_RE = re.compile(
    r"^[\s.,;:!?¡¿\"'«»„“”‘’()\[\]{}<>—–\-…/|\\]+|[\s.,;:!?¡¿\"'«»„“”‘’()\[\]{}<>—–\-…/|\\]+$"
)


def analyze_es_word(word: str, sentence: str = "", include_paradigm: bool = True) -> dict[str, Any]:
    word = _ES_EDGE_PUNCT_RE.sub("", word or "") or (word or "").strip()
    clean = normalize_es(word)
    if not clean or not is_spanish_word(clean):
        return {
            "surface": word,
            "normalized": clean,
            "is_russian": False,
            "is_target_word": False,
            "language_code": "es",
            "primary": None,
            "candidates": [],
            "is_ambiguous": False,
            "disambiguation_note": "",
            "stressed_form": "",
            "stress_confidence": "unknown",
            "paradigm": [],
            "grammar_features": {},
        }

    enclitics: list[str] = []
    lookup_key = clean
    split_res = _split_enclitics(clean)
    if split_res:
        lookup_key, enclitics = split_res

    primary: dict[str, Any] | None = None
    disambiguation_note = ""
    grammar_features: dict[str, Any] = {}
    paradigm: list[dict[str, str]] = []

    acro_hit = lookup_spanish_acronym(word)
    raw_stripped = (word or "").strip().strip(".,;:!?\"'()[]{}«»—–-¡¿")
    if acro_hit:
        canon_key, acro = acro_hit
        primary = {
            "lemma": canon_key,
            "pos": "NOUN",
            "pos_zh": "缩略词",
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
            "raw_tag": "ACRONYM",
            "gloss_zh": acro["zh"],
            "gloss_en": acro["en"],
            "stressed_lemma": "",
        }
        disambiguation_note = f"西语高频缩略词：{canon_key} = {acro['full']}"
        grammar_features = {"acronym": acro["full"]}
    elif _ES_ACRONYM_SURFACE_RE.fullmatch(raw_stripped):
        stem = raw_stripped[:-1] if len(raw_stripped) >= 3 and raw_stripped.endswith("s") and raw_stripped[:-1].isupper() else raw_stripped
        primary = {
            "lemma": stem,
            "pos": "NOUN",
            "pos_zh": "缩略词",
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
            "score": 0.9,
            "raw_tag": "ACRONYM",
            "gloss_zh": "",
            "gloss_en": "",
            "stressed_lemma": "",
        }
        grammar_features = {"acronym": stem}
    elif clean in ES_DIACRITIC_HOMOGRAPHS:
        h = ES_DIACRITIC_HOMOGRAPHS[clean]
        primary = {
            "lemma": h["lemma"],
            "pos": h["pos"],
            "pos_zh": h["pos_zh"],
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
            "raw_tag": h["pos"],
            "gloss_zh": h["zh"],
            "gloss_en": h["en"],
            "stressed_lemma": "",
        }
        disambiguation_note = h["note"]
    elif lookup_key in ES_VERB_FORMS:
        v = ES_VERB_FORMS[lookup_key]
        lemma = v["lemma"]
        is_refl = lemma.endswith("se") or "se" in enclitics
        primary = {
            "lemma": lemma,
            "pos": "VERB",
            "pos_zh": "动词",
            "case": "",
            "case_zh": "",
            "number": v["number"],
            "number_zh": {"sing": "单数", "plur": "复数"}.get(v["number"], ""),
            "gender": "",
            "gender_zh": "",
            "tense": v["tense"],
            "tense_zh": v["tense"],
            "person": v["person"],
            "person_zh": {"1per": "第一人称", "2per": "第二人称", "3per": "第三人称", "1per/3per": "第一/三人称"}.get(v["person"], ""),
            "aspect": "",
            "aspect_zh": v["mood"],
            "animacy": "",
            "reflexive": is_refl,
            "score": 1.0,
            "raw_tag": f"{v['mood']} {v['tense']}".strip(),
            "gloss_zh": v["zh"],
            "gloss_en": v["en"],
            "stressed_lemma": "",
        }
        grammar_features = {
            "mood": v["mood"],
            "tense": v["tense"],
            "enclitic_pronouns": enclitics,
        }
        if enclitics:
            disambiguation_note = f"附着代词拆解：{lookup_key} + {' + '.join(enclitics)}"
        if include_paradigm:
            paradigm = _build_verb_paradigm_es(lemma)
    elif clean in ES_VOCAB_GLOSSARY:
        g = ES_VOCAB_GLOSSARY[clean]
        primary = {
            "lemma": g["lemma"],
            "pos": g["pos"],
            "pos_zh": g["pos_zh"],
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
            "raw_tag": g["pos"],
            "gloss_zh": g["zh"],
            "gloss_en": g["en"],
            "stressed_lemma": "",
        }
    else:
        # Lightweight heuristic fallback for regular infinitives/gerunds/participles/plurals
        lemma_guess = lookup_key
        pos_guess = "WORD"
        pos_zh = "西语词汇"
        if lookup_key.endswith(("ar", "er", "ir")) and len(lookup_key) > 3:
            pos_guess = "VERB"
            pos_zh = "动词不定式"
        elif lookup_key.endswith(("ando", "iendo")) and len(lookup_key) > 5:
            pos_guess = "VERB"
            pos_zh = "副动词 (Gerundio)"
            lemma_guess = lookup_key[:-4] + "ar" if lookup_key.endswith("ando") else lookup_key[:-5] + "er"
        elif lookup_key.endswith("mente") and len(lookup_key) > 6:
            pos_guess = "ADVB"
            pos_zh = "副词"

        primary = {
            "lemma": lemma_guess,
            "pos": pos_guess,
            "pos_zh": pos_zh,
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
            "reflexive": "se" in enclitics,
            "score": 0.7,
            "raw_tag": pos_guess,
            "gloss_zh": "",
            "gloss_en": "",
            "stressed_lemma": "",
        }
        if enclitics:
            grammar_features["enclitic_pronouns"] = enclitics
            disambiguation_note = f"附着代词拆解：{lookup_key} + {' + '.join(enclitics)}"

    return {
        "surface": word,
        "normalized": clean,
        "is_russian": False,
        "is_target_word": True,
        "language_code": "es",
        "primary": primary,
        "candidates": [primary] if primary else [],
        "is_ambiguous": False,
        "disambiguation_note": disambiguation_note,
        "stressed_form": "",
        "stress_confidence": "unknown",
        "paradigm": paradigm,
        "grammar_features": grammar_features,
    }


def detect_es_expressions(sentence_text: str) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    for pat, meta in ES_COLLOQUIAL_PATTERNS:
        m = pat.search(sentence_text)
        if not m or meta["expression"] in seen:
            continue
        seen.add(meta["expression"])
        found.append({**meta, "matched_text": m.group(0)})
    return found
