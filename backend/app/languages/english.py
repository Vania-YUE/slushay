from __future__ import annotations

import re
from typing import Any

# Preserve English contractions (don't, it's, rock'n'roll, smart apostrophe ’) and hyphenated compounds (well-known)
EN_TOKEN_RE = re.compile(
    r"[A-Za-z0-9]+(?:['’\-][A-Za-z0-9]+)*|[^\s]",
    re.UNICODE,
)
EN_WORD_RE = re.compile(r"[A-Za-z]")

# High-frequency modern English acronyms & abbreviations that legacy dictionaries/MT
# otherwise corrupt (e.g. LLM -> "法学硕士" or lowercased "llm" -> "兆；模；毫；米", AGI -> "国际平面设计联盟").
ENGLISH_ACRONYMS: dict[str, dict[str, Any]] = {
    "LLM": {
        "zh": "大语言模型（Large Language Model）",
        "en": "Large Language Model",
        "full": "Large Language Model",
        "senses": ["大语言模型（Large Language Model）", "法学硕士（LL.M.，法律语境）"],
    },
    "AI": {"zh": "人工智能（Artificial Intelligence）", "en": "Artificial Intelligence", "full": "Artificial Intelligence"},
    "AGI": {"zh": "通用人工智能（Artificial General Intelligence）", "en": "Artificial General Intelligence", "full": "Artificial General Intelligence"},
    "API": {"zh": "应用程序接口（Application Programming Interface）", "en": "Application Programming Interface", "full": "Application Programming Interface"},
    "GPU": {"zh": "图形处理器（Graphics Processing Unit）", "en": "Graphics Processing Unit", "full": "Graphics Processing Unit"},
    "CPU": {"zh": "中央处理器（Central Processing Unit）", "en": "Central Processing Unit", "full": "Central Processing Unit"},
    "TPU": {"zh": "张量处理器（Tensor Processing Unit）", "en": "Tensor Processing Unit", "full": "Tensor Processing Unit"},
    "NLP": {"zh": "自然语言处理（Natural Language Processing）", "en": "Natural Language Processing", "full": "Natural Language Processing"},
    "ML": {"zh": "机器学习（Machine Learning）", "en": "Machine Learning", "full": "Machine Learning"},
    "DL": {"zh": "深度学习（Deep Learning）", "en": "Deep Learning", "full": "Deep Learning"},
    "RL": {"zh": "强化学习（Reinforcement Learning）", "en": "Reinforcement Learning", "full": "Reinforcement Learning"},
    "RLHF": {"zh": "基于人类反馈的强化学习（RLHF）", "en": "Reinforcement Learning from Human Feedback", "full": "Reinforcement Learning from Human Feedback"},
    "RAG": {"zh": "检索增强生成（Retrieval-Augmented Generation）", "en": "Retrieval-Augmented Generation", "full": "Retrieval-Augmented Generation"},
    "GPT": {"zh": "生成式预训练变换模型（GPT）", "en": "Generative Pre-trained Transformer", "full": "Generative Pre-trained Transformer"},
    "LM": {"zh": "语言模型（Language Model）", "en": "Language Model", "full": "Language Model"},
    "SDK": {"zh": "软件开发工具包（SDK）", "en": "Software Development Kit", "full": "Software Development Kit"},
    "CLI": {"zh": "命令行界面（Command-Line Interface）", "en": "Command-Line Interface", "full": "Command-Line Interface"},
    "IDE": {"zh": "集成开发环境（IDE）", "en": "Integrated Development Environment", "full": "Integrated Development Environment"},
    "SAAS": {"zh": "软件即服务（SaaS）", "en": "Software as a Service", "full": "Software as a Service"},
    "SQL": {"zh": "结构化查询语言（SQL）", "en": "Structured Query Language", "full": "Structured Query Language"},
    "UI": {"zh": "用户界面（User Interface）", "en": "User Interface", "full": "User Interface"},
    "UX": {"zh": "用户体验（User Experience）", "en": "User Experience", "full": "User Experience"},
    "URL": {"zh": "统一资源定位符；网址（URL）", "en": "Uniform Resource Locator", "full": "Uniform Resource Locator"},
    "HTTP": {"zh": "超文本传输协议（HTTP）", "en": "Hypertext Transfer Protocol", "full": "Hypertext Transfer Protocol"},
    "HTTPS": {"zh": "安全超文本传输协议（HTTPS）", "en": "Hypertext Transfer Protocol Secure", "full": "Hypertext Transfer Protocol Secure"},
    "JSON": {"zh": "JSON 数据交换格式", "en": "JavaScript Object Notation", "full": "JavaScript Object Notation"},
    "HTML": {"zh": "超文本标记语言（HTML）", "en": "HyperText Markup Language", "full": "HyperText Markup Language"},
    "CSS": {"zh": "层叠样式表（CSS）", "en": "Cascading Style Sheets", "full": "Cascading Style Sheets"},
    "OS": {"zh": "操作系统（Operating System）", "en": "Operating System", "full": "Operating System"},
    "VR": {"zh": "虚拟现实（Virtual Reality）", "en": "Virtual Reality", "full": "Virtual Reality"},
    "AR": {"zh": "增强现实（Augmented Reality）", "en": "Augmented Reality", "full": "Augmented Reality"},
    "CEO": {"zh": "首席执行官（Chief Executive Officer）", "en": "Chief Executive Officer", "full": "Chief Executive Officer"},
    "CFO": {"zh": "首席财务官（Chief Financial Officer）", "en": "Chief Financial Officer", "full": "Chief Financial Officer"},
    "CTO": {"zh": "首席技术官（Chief Technology Officer）", "en": "Chief Technology Officer", "full": "Chief Technology Officer"},
    "COO": {"zh": "首席运营官（Chief Operating Officer）", "en": "Chief Operating Officer", "full": "Chief Operating Officer"},
    "CIO": {"zh": "首席信息官（Chief Information Officer）", "en": "Chief Information Officer", "full": "Chief Information Officer"},
    "KPI": {"zh": "关键绩效指标（KPI）", "en": "Key Performance Indicator", "full": "Key Performance Indicator"},
    "OKR": {"zh": "目标与关键成果（OKR）", "en": "Objectives and Key Results", "full": "Objectives and Key Results"},
    "ROI": {"zh": "投资回报率（Return on Investment）", "en": "Return on Investment", "full": "Return on Investment"},
    "GDP": {"zh": "国内生产总值（GDP）", "en": "Gross Domestic Product", "full": "Gross Domestic Product"},
    "CPI": {"zh": "居民消费价格指数（CPI）", "en": "Consumer Price Index", "full": "Consumer Price Index"},
    "FTE": {"zh": "全职当量；全职员工人数（FTE）", "en": "Full-Time Equivalent", "full": "Full-Time Equivalent"},
    "IPO": {"zh": "首次公开募股（IPO）", "en": "Initial Public Offering", "full": "Initial Public Offering"},
    "VC": {"zh": "风险投资；创投（Venture Capital）", "en": "Venture Capital", "full": "Venture Capital"},
    "B2B": {"zh": "企业对企业商业模式（B2B）", "en": "Business-to-Business", "full": "Business-to-Business"},
    "B2C": {"zh": "企业对消费者商业模式（B2C）", "en": "Business-to-Consumer", "full": "Business-to-Consumer"},
    "HR": {"zh": "人力资源（Human Resources）", "en": "Human Resources", "full": "Human Resources"},
    "PR": {"zh": "公关；公共关系（Public Relations）", "en": "Public Relations", "full": "Public Relations"},
    "IT": {"zh": "信息技术（Information Technology）", "en": "Information Technology", "full": "Information Technology"},
    "MBA": {"zh": "工商管理硕士（MBA）", "en": "Master of Business Administration", "full": "Master of Business Administration"},
    "PHD": {"zh": "哲学博士；博士学位（PhD）", "en": "Doctor of Philosophy", "full": "Doctor of Philosophy"},
    "STEM": {"zh": "科学、技术、工程与数学（STEM）", "en": "Science, Technology, Engineering, and Mathematics", "full": "Science, Technology, Engineering, and Mathematics"},
    "NGO": {"zh": "非政府组织（NGO）", "en": "Non-Governmental Organization", "full": "Non-Governmental Organization"},
    "UN": {"zh": "联合国（United Nations）", "en": "United Nations", "full": "United Nations"},
    "EU": {"zh": "欧盟（European Union）", "en": "European Union", "full": "European Union"},
    "US": {"zh": "美国（United States）", "en": "United States", "full": "United States"},
    "USA": {"zh": "美国（United States of America）", "en": "United States of America", "full": "United States of America"},
    "UK": {"zh": "英国（United Kingdom）", "en": "United Kingdom", "full": "United Kingdom"},
    "IMF": {"zh": "国际货币基金组织（IMF）", "en": "International Monetary Fund", "full": "International Monetary Fund"},
    "WHO": {"zh": "世界卫生组织（WHO）", "en": "World Health Organization", "full": "World Health Organization"},
    "NATO": {"zh": "北约；北大西洋公约组织（NATO）", "en": "North Atlantic Treaty Organization", "full": "North Atlantic Treaty Organization"},
    "NASA": {"zh": "美国国家航空航天局（NASA）", "en": "National Aeronautics and Space Administration", "full": "National Aeronautics and Space Administration"},
    "FBI": {"zh": "美国联邦调查局（FBI）", "en": "Federal Bureau of Investigation", "full": "Federal Bureau of Investigation"},
    "CIA": {"zh": "美国中央情报局（CIA）", "en": "Central Intelligence Agency", "full": "Central Intelligence Agency"},
    "MIT": {"zh": "麻省理工学院（MIT）", "en": "Massachusetts Institute of Technology", "full": "Massachusetts Institute of Technology"},
    "DIY": {"zh": "自己动手做（DIY）", "en": "Do It Yourself", "full": "Do It Yourself"},
    "FAQ": {"zh": "常见问题解答（FAQ）", "en": "Frequently Asked Questions", "full": "Frequently Asked Questions"},
    "ASAP": {"zh": "尽快（As Soon As Possible）", "en": "As Soon As Possible", "full": "As Soon As Possible"},
    "FYI": {"zh": "仅供参考（For Your Information）", "en": "For Your Information", "full": "For Your Information"},
    "ETA": {"zh": "预计到达/完成时间（ETA）", "en": "Estimated Time of Arrival", "full": "Estimated Time of Arrival"},
}

# Only unambiguous non-word acronyms may match when lowercased (never "us", "it", "who", "stem", etc.)
_UNAMBIGUOUS_LOWER_EN_ACRONYMS: set[str] = {
    "llm", "agi", "api", "gpu", "cpu", "tpu", "nlp", "rlhf", "gpt", "sdk", "cli",
    "saas", "sql", "url", "http", "https", "json", "html", "css", "ceo", "cfo",
    "cto", "coo", "cio", "kpi", "okr", "roi", "gdp", "cpi", "fte", "ipo", "b2b",
    "b2c", "mba", "phd", "ngo", "usa", "imf", "nato", "nasa", "fbi", "cia",
    "diy", "faq", "asap", "fyi",
}
_EN_ACRONYM_SURFACE_RE = re.compile(r"^[A-Z][A-Z0-9]{1,5}s?$")


def lookup_english_acronym(word: str) -> tuple[str, dict[str, Any]] | None:
    """Resolve curated English acronyms while preserving case sensitivity for ambiguous words (US vs us, IT vs it)."""
    raw = (word or "").strip().strip(".,;:!?\"'()[]{}«»—–-")
    if not raw:
        return None
    if raw in ("PhD", "PhDs"):
        return "PhD", ENGLISH_ACRONYMS["PHD"]
    if raw in ("SaaS",):
        return "SaaS", ENGLISH_ACRONYMS["SAAS"]
    if _EN_ACRONYM_SURFACE_RE.fullmatch(raw):
        stem = raw[:-1] if len(raw) >= 3 and raw.endswith("s") and raw[:-1].isupper() else raw
        if stem in ENGLISH_ACRONYMS:
            return stem, ENGLISH_ACRONYMS[stem]
    low = raw.lower()
    low_stem = low[:-1] if len(low) >= 4 and low.endswith("s") and low[:-1] in _UNAMBIGUOUS_LOWER_EN_ACRONYMS else low
    if low_stem in _UNAMBIGUOUS_LOWER_EN_ACRONYMS:
        key = low_stem.upper()
        canon = "PhD" if key == "PHD" else ("SaaS" if key == "SAAS" else key)
        if key in ENGLISH_ACRONYMS:
            return canon, ENGLISH_ACRONYMS[key]
    return None

EN_CONTRACTIONS: dict[str, dict[str, str]] = {
    "don't": {"lemma": "do", "pos": "AUX", "pos_zh": "助动词缩写", "zh": "不（do not 口语缩写）", "en": "do not", "note": "英语高频否定缩写：do + not"},
    "doesn't": {"lemma": "do", "pos": "AUX", "pos_zh": "助动词缩写", "zh": "不（does not 第三人称单数）", "en": "does not", "note": "第三人称单数否定缩写：does + not"},
    "didn't": {"lemma": "do", "pos": "AUX", "pos_zh": "助动词缩写", "zh": "没有（did not 过去时）", "en": "did not", "note": "一般过去时否定缩写：did + not"},
    "won't": {"lemma": "will", "pos": "AUX", "pos_zh": "情态动词缩写", "zh": "不会；将不（will not）", "en": "will not", "note": "不规则将来时否定缩写：will + not"},
    "can't": {"lemma": "can", "pos": "AUX", "pos_zh": "情态动词缩写", "zh": "不能；不可能（cannot）", "en": "cannot", "note": "情态动词否定缩写：can + not"},
    "couldn't": {"lemma": "can", "pos": "AUX", "pos_zh": "情态动词缩写", "zh": "不能；无法（could not）", "en": "could not", "note": "过去/委婉情态否定缩写：could + not"},
    "shouldn't": {"lemma": "should", "pos": "AUX", "pos_zh": "情态动词缩写", "zh": "不应该（should not）", "en": "should not", "note": "建议否定缩写：should + not"},
    "wouldn't": {"lemma": "would", "pos": "AUX", "pos_zh": "情态动词缩写", "zh": "不会；不愿（would not）", "en": "would not", "note": "虚拟/过去将来否定缩写：would + not"},
    "isn't": {"lemma": "be", "pos": "VERB", "pos_zh": "系动词缩写", "zh": "不是（is not）", "en": "is not", "note": "be 动词否定缩写：is + not"},
    "aren't": {"lemma": "be", "pos": "VERB", "pos_zh": "系动词缩写", "zh": "不是（are not）", "en": "are not", "note": "be 动词否定缩写：are + not"},
    "wasn't": {"lemma": "be", "pos": "VERB", "pos_zh": "系动词缩写", "zh": "当时不是（was not）", "en": "was not", "note": "过去时否定缩写：was + not"},
    "weren't": {"lemma": "be", "pos": "VERB", "pos_zh": "系动词缩写", "zh": "当时不是（were not）", "en": "were not", "note": "过去时复数/虚拟否定缩写：were + not"},
    "haven't": {"lemma": "have", "pos": "AUX", "pos_zh": "助动词缩写", "zh": "还没有（have not）", "en": "have not", "note": "现在完成时否定缩写：have + not"},
    "hasn't": {"lemma": "have", "pos": "AUX", "pos_zh": "助动词缩写", "zh": "还没有（has not）", "en": "has not", "note": "现在完成时第三人称否定缩写：has + not"},
    "hadn't": {"lemma": "have", "pos": "AUX", "pos_zh": "助动词缩写", "zh": "当时还没（had not）", "en": "had not", "note": "过去完成时否定缩写：had + not"},
    "i'm": {"lemma": "be", "pos": "NPRO", "pos_zh": "代词+系动词缩写", "zh": "我是；我在（I am）", "en": "I am", "note": "口语连读缩写：I + am"},
    "you're": {"lemma": "be", "pos": "NPRO", "pos_zh": "代词+系动词缩写", "zh": "你是；你在（you are）", "en": "you are", "note": "口语缩写：you + are（区别于所有格 your）"},
    "we're": {"lemma": "be", "pos": "NPRO", "pos_zh": "代词+系动词缩写", "zh": "我们是（we are）", "en": "we are", "note": "口语缩写：we + are"},
    "they're": {"lemma": "be", "pos": "NPRO", "pos_zh": "代词+系动词缩写", "zh": "他们是（they are）", "en": "they are", "note": "口语缩写：they + are（区别于 their/there）"},
    "he's": {"lemma": "be", "pos": "NPRO", "pos_zh": "代词+动词缩写", "zh": "他是 / 他已经（he is / he has）", "en": "he is / he has", "note": "结合后接词判断为 he is 还是 he has"},
    "she's": {"lemma": "be", "pos": "NPRO", "pos_zh": "代词+动词缩写", "zh": "她是 / 她已经（she is / she has）", "en": "she is / she has", "note": "结合后接词判断为 she is 还是 she has"},
    "it's": {"lemma": "be", "pos": "NPRO", "pos_zh": "代词+动词缩写", "zh": "它是 / 已经（it is / it has）", "en": "it is / it has", "note": "口语缩写：it is / it has（区别于所有格 its）"},
    "that's": {"lemma": "be", "pos": "NPRO", "pos_zh": "代词+动词缩写", "zh": "那是；就是那样（that is）", "en": "that is / that has", "note": "播客高频口语表达：that is"},
    "there's": {"lemma": "be", "pos": "ADVB", "pos_zh": "存在句缩写", "zh": "有；存在（there is）", "en": "there is / there has", "note": "口语存在句缩写：there is"},
    "what's": {"lemma": "be", "pos": "NPRO", "pos_zh": "疑问词缩写", "zh": "什么是；怎么了（what is）", "en": "what is / what has", "note": "口语疑问缩写：what is"},
    "i've": {"lemma": "have", "pos": "NPRO", "pos_zh": "代词+助动词缩写", "zh": "我已经；我有（I have）", "en": "I have", "note": "现在完成时口语缩写：I + have"},
    "you've": {"lemma": "have", "pos": "NPRO", "pos_zh": "代词+助动词缩写", "zh": "你已经（you have）", "en": "you have", "note": "口语缩写：you + have"},
    "we've": {"lemma": "have", "pos": "NPRO", "pos_zh": "代词+助动词缩写", "zh": "我们已经（we have）", "en": "we have", "note": "口语缩写：we + have"},
    "they've": {"lemma": "have", "pos": "NPRO", "pos_zh": "代词+助动词缩写", "zh": "他们已经（they have）", "en": "they have", "note": "口语缩写：they + have"},
    "i'll": {"lemma": "will", "pos": "NPRO", "pos_zh": "代词+助动词缩写", "zh": "我将；我会（I will）", "en": "I will", "note": "将来时口语缩写：I + will"},
    "you'll": {"lemma": "will", "pos": "NPRO", "pos_zh": "代词+助动词缩写", "zh": "你会（you will）", "en": "you will", "note": "将来时口语缩写：you + will"},
    "we'll": {"lemma": "will", "pos": "NPRO", "pos_zh": "代词+助动词缩写", "zh": "我们会（we will）", "en": "we will", "note": "将来时口语缩写：we + will"},
    "they'll": {"lemma": "will", "pos": "NPRO", "pos_zh": "代词+助动词缩写", "zh": "他们会（they will）", "en": "they will", "note": "将来时口语缩写：they + will"},
    "i'd": {"lemma": "would", "pos": "NPRO", "pos_zh": "代词+助动词缩写", "zh": "我会 / 我曾（I would / I had）", "en": "I would / I had", "note": "后接动词原形为 I would，后接过去分词为 I had"},
    "you'd": {"lemma": "would", "pos": "NPRO", "pos_zh": "代词+助动词缩写", "zh": "你会 / 你曾（you would / you had）", "en": "you would / you had", "note": "后接原形为 you would，后接过去分词为 you had"},
    "let's": {"lemma": "let", "pos": "VERB", "pos_zh": "祈使缩写", "zh": "让我们（let us）", "en": "let us", "note": "提议祈使句固定缩写：let + us"},
    "gonna": {"lemma": "go", "pos": "VERB", "pos_zh": "口语连读缩略", "zh": "将要；打算（= going to）", "en": "going to (informal)", "note": "自然口语高频连读缩略，播客访谈极常见"},
    "wanna": {"lemma": "want", "pos": "VERB", "pos_zh": "口语连读缩略", "zh": "想要（= want to）", "en": "want to (informal)", "note": "自然口语高频连读缩略：want to"},
    "gotta": {"lemma": "get", "pos": "VERB", "pos_zh": "口语连读缩略", "zh": "必须；得（= have got to）", "en": "got to / have to (informal)", "note": "口语缩略表达：have got to"},
    "kinda": {"lemma": "kind", "pos": "ADVB", "pos_zh": "口语连读缩略", "zh": "有点儿；算是（= kind of）", "en": "kind of (informal)", "note": "口语弱化语气词：kind of"},
    "sorta": {"lemma": "sort", "pos": "ADVB", "pos_zh": "口语连读缩略", "zh": "有几分；有点（= sort of）", "en": "sort of (informal)", "note": "口语弱化语气词：sort of"},
    "ain't": {"lemma": "be", "pos": "AUX", "pos_zh": "非正式否定缩写", "zh": "不是；没有（非正式口语）", "en": "am/is/are/have/has not (informal)", "note": "英美非正式口语及歌词常见否定缩略"},
    "y'all": {"lemma": "you", "pos": "NPRO", "pos_zh": "口语代词缩写", "zh": "你们大家（= you all）", "en": "you all (informal)", "note": "美式口语复数第二人称代词"},
    "outta": {"lemma": "out", "pos": "PREP", "pos_zh": "口语连读缩略", "zh": "从……出来（= out of）", "en": "out of (informal)", "note": "自然口语连读缩略：out of"},
}

# High-frequency irregular English forms -> (lemma, pos, pos_zh, tense_or_tag, zh_hint)
EN_IRREGULARS: dict[str, tuple[str, str, str, str, str]] = {
    "am": ("be", "VERB", "系动词", "Present 1sg", "是；在"),
    "is": ("be", "VERB", "系动词", "Present 3sg", "是；在"),
    "are": ("be", "VERB", "系动词", "Present pl/2sg", "是；在"),
    "was": ("be", "VERB", "系动词", "Past 1sg/3sg", "曾是；当时在"),
    "were": ("be", "VERB", "系动词", "Past pl/2sg", "曾是；当时在"),
    "been": ("be", "VERB", "系动词", "Past Participle", "（be 的过去分词）"),
    "being": ("be", "VERB", "系动词", "Present Participle", "正在；存在"),
    "has": ("have", "VERB", "动词/助动词", "Present 3sg", "有；已经"),
    "had": ("have", "VERB", "动词/助动词", "Past / PP", "曾有；已经"),
    "does": ("do", "VERB", "动词/助动词", "Present 3sg", "做；助动词"),
    "did": ("do", "VERB", "动词/助动词", "Past", "做了；过去助动词"),
    "done": ("do", "VERB", "动词", "Past Participle", "做完的；完成的"),
    "went": ("go", "VERB", "动词", "Past", "去了"),
    "gone": ("go", "VERB", "动词", "Past Participle", "走了；不见了"),
    "said": ("say", "VERB", "动词", "Past / PP", "说；说道"),
    "made": ("make", "VERB", "动词", "Past / PP", "制作；使得"),
    "knew": ("know", "VERB", "动词", "Past", "知道；了解"),
    "known": ("know", "VERB", "动词", "Past Participle", "已知的；著名的"),
    "thought": ("think", "VERB", "动词/名词", "Past / PP", "想；认为；想法"),
    "took": ("take", "VERB", "动词", "Past", "拿；带；花费"),
    "taken": ("take", "VERB", "动词", "Past Participle", "被拿走；采取"),
    "saw": ("see", "VERB", "动词", "Past", "看见；明白"),
    "seen": ("see", "VERB", "动词", "Past Participle", "看见（过去分词）"),
    "came": ("come", "VERB", "动词", "Past", "来；到达"),
    "got": ("get", "VERB", "动词", "Past / PP", "得到；变得"),
    "gotten": ("get", "VERB", "动词", "Past Participle (US)", "得到；变得（美式过去分词）"),
    "gave": ("give", "VERB", "动词", "Past", "给；提供"),
    "given": ("give", "VERB", "动词", "Past Participle", "给予；鉴于"),
    "found": ("find", "VERB", "动词", "Past / PP", "发现；找到"),
    "told": ("tell", "VERB", "动词", "Past / PP", "告诉；讲述"),
    "became": ("become", "VERB", "动词", "Past", "成为；变得"),
    "left": ("leave", "VERB", "动词/形容词", "Past / PP", "离开；剩下；左边的"),
    "felt": ("feel", "VERB", "动词", "Past / PP", "感觉；觉得"),
    "brought": ("bring", "VERB", "动词", "Past / PP", "带来；引起"),
    "began": ("begin", "VERB", "动词", "Past", "开始"),
    "begun": ("begin", "VERB", "动词", "Past Participle", "开始（过去分词）"),
    "kept": ("keep", "VERB", "动词", "Past / PP", "保持；继续"),
    "held": ("hold", "VERB", "动词", "Past / PP", "握住；举行；持有"),
    "wrote": ("write", "VERB", "动词", "Past", "写；创作"),
    "written": ("write", "VERB", "动词", "Past Participle", "写成的；书面的"),
    "stood": ("stand", "VERB", "动词", "Past / PP", "站立；忍受"),
    "heard": ("hear", "VERB", "动词", "Past / PP", "听见；听说"),
    "meant": ("mean", "VERB", "动词", "Past / PP", "意思是；本打算"),
    "met": ("meet", "VERB", "动词", "Past / PP", "遇见；满足"),
    "ran": ("run", "VERB", "动词", "Past", "跑；经营"),
    "paid": ("pay", "VERB", "动词", "Past / PP", "支付；付出"),
    "sat": ("sit", "VERB", "动词", "Past / PP", "坐"),
    "spoke": ("speak", "VERB", "动词", "Past", "说话；演讲"),
    "spoken": ("speak", "VERB", "动词", "Past Participle", "口语的；说出的"),
    "grew": ("grow", "VERB", "动词", "Past", "成长；增长"),
    "grown": ("grow", "VERB", "动词", "Past Participle", "长大的；成熟的"),
    "lost": ("lose", "VERB", "动词/形容词", "Past / PP", "失去；迷路"),
    "fell": ("fall", "VERB", "动词", "Past", "落下；下降"),
    "fallen": ("fall", "VERB", "动词", "Past Participle", "倒下的；堕落的"),
    "sent": ("send", "VERB", "动词", "Past / PP", "发送；寄出"),
    "built": ("build", "VERB", "动词", "Past / PP", "建造；建立"),
    "understood": ("understand", "VERB", "动词", "Past / PP", "理解；明白"),
    "drew": ("draw", "VERB", "动词", "Past", "画；吸引"),
    "drawn": ("draw", "VERB", "动词", "Past Participle", "画出的；被吸引的"),
    "broke": ("break", "VERB", "动词", "Past", "打破；中断"),
    "broken": ("break", "VERB", "动词/形容词", "Past Participle", "破碎的；损坏的"),
    "spent": ("spend", "VERB", "动词", "Past / PP", "花费；度过"),
    "caught": ("catch", "VERB", "动词", "Past / PP", "抓住；赶上"),
    "taught": ("teach", "VERB", "动词", "Past / PP", "教；教授"),
    "bought": ("buy", "VERB", "动词", "Past / PP", "买；购买"),
    "fought": ("fight", "VERB", "动词", "Past / PP", "战斗；争取"),
    "chose": ("choose", "VERB", "动词", "Past", "选择"),
    "chosen": ("choose", "VERB", "动词", "Past Participle", "被选中的"),
    "drove": ("drive", "VERB", "动词", "Past", "驾驶；驱动"),
    "driven": ("drive", "VERB", "动词", "Past Participle", "驱动的；有动力的"),
    "ate": ("eat", "VERB", "动词", "Past", "吃"),
    "eaten": ("eat", "VERB", "动词", "Past Participle", "吃（过去分词）"),
    "flew": ("fly", "VERB", "动词", "Past", "飞；飞逝"),
    "flown": ("fly", "VERB", "动词", "Past Participle", "飞（过去分词）"),
    "forgot": ("forget", "VERB", "动词", "Past", "忘记"),
    "forgotten": ("forget", "VERB", "动词", "Past Participle", "被遗忘的"),
    "wore": ("wear", "VERB", "动词", "Past", "穿着；佩戴"),
    "worn": ("wear", "VERB", "动词", "Past Participle", "穿旧的；疲惫的"),
    "children": ("child", "NOUN", "名词(复数)", "Plural", "孩子们"),
    "people": ("person", "NOUN", "名词(复数)", "Plural", "人们；人"),
    "men": ("man", "NOUN", "名词(复数)", "Plural", "男人们；人类"),
    "women": ("woman", "NOUN", "名词(复数)", "Plural", "女人们"),
    "better": ("good", "ADJF", "形容词/副词(比较级)", "Comparative", "更好的；更好地"),
    "best": ("good", "ADJF", "形容词/副词(最高级)", "Superlative", "最好的；最"),
    "worse": ("bad", "ADJF", "形容词/副词(比较级)", "Comparative", "更糟的"),
    "worst": ("bad", "ADJF", "形容词/副词(最高级)", "Superlative", "最糟的"),
}

EN_COLLOQUIAL_PATTERNS: list[tuple[re.Pattern[str], dict[str, str]]] = [
    # --- 句型框架 ---
    (
        re.compile(r"\bthe\s+way\s+i\s+see\s+it\b", re.I),
        {
            "expression": "the way I see it",
            "category": "句型框架",
            "register": "conversational",
            "pattern": "The way I see it, + [观点]",
            "meaning_zh": "依我来看；照我的理解",
            "meaning_en": "",
            "note": "比机械说 in my opinion 更自然松弛的母语表达",
        },
    ),
    (
        re.compile(r"\bit\s+turns\s+out(?:\s+that)?\b", re.I),
        {
            "expression": "it turns out (that)",
            "category": "句型框架",
            "register": "conversational",
            "pattern": "It turns out (that) + [意料之外的事实]",
            "meaning_zh": "结果发现；原来是……",
            "meaning_en": "",
            "note": "讲故事与科普反转的高频句架",
        },
    ),
    (
        re.compile(r"\bwhen\s+it\s+comes\s+to\b", re.I),
        {
            "expression": "when it comes to",
            "category": "句型框架",
            "register": "conversational",
            "pattern": "When it comes to + [名词 / doing]",
            "meaning_zh": "一说到……；涉及到……时",
            "meaning_en": "",
            "note": "切换话题维度的万能句架，注意 to 是介词，后接动名词",
        },
    ),
    (
        re.compile(r"\bthe\s+thing\s+is\b", re.I),
        {
            "expression": "the thing is",
            "category": "句型框架",
            "register": "conversational",
            "pattern": "The thing is, + [核心问题/真相]",
            "meaning_zh": "问题在于；关键是……",
            "meaning_en": "",
            "note": "口语引出核心矛盾的自然开场框架",
        },
    ),
    # --- 动词搭配 ---
    (
        re.compile(r"\bfigur(?:e|ed|ing|es)\s+out\b", re.I),
        {
            "expression": "figure out",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "figure out + [how to ... / what ...]",
            "meaning_zh": "弄明白；想出办法",
            "meaning_en": "to understand or solve",
            "note": "高频短语动词，口语中常替代 understand / solve",
        },
    ),
    (
        re.compile(r"\bend(?:s|ed|ing)?\s+up\b", re.I),
        {
            "expression": "end up",
            "category": "动词搭配",
            "register": "conversational",
            "pattern": "end up + [doing / in + 地点]",
            "meaning_zh": "最终落得；结果变成",
            "meaning_en": "to eventually reach a state or outcome",
            "note": "常接动名词（end up doing）表示意料之外的最终结果",
        },
    ),
    (
        re.compile(r"\bturn(?:s|ed|ing)?\s+out\b", re.I),
        {
            "expression": "turn out",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "turn out to be + [结果]",
            "meaning_zh": "结果是；原来是",
            "meaning_en": "to prove to be",
            "note": "常用于 turn out to be / turn out well",
        },
    ),
    (
        re.compile(r"\bcom(?:e|es|ing)\s+up\s+with\b|\bcame\s+up\s+with\b", re.I),
        {
            "expression": "come up with",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "come up with + [an idea / a plan / a solution]",
            "meaning_zh": "想出（主意/方案）",
            "meaning_en": "to think of an idea or plan",
            "note": "三词短语动词，创作、访谈、职场极高频",
        },
    ),
    (
        re.compile(r"\bmak(?:e|es|ing)\s+sense\b|\bmade\s+sense\b", re.I),
        {
            "expression": "make sense",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "That makes sense / doesn't make sense",
            "meaning_zh": "有道理；讲得通",
            "meaning_en": "to be logical or understandable",
            "note": "日常回应理解对方观点最自然的词块",
        },
    ),
    (
        re.compile(r"\b(?:grow|grew|growing|grown)\s+up\b", re.I),
        {
            "expression": "grow up",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "grow up + [in ... / doing ...]",
            "meaning_zh": "长大；成长",
            "meaning_en": "to mature into adulthood",
            "note": "人物访谈聊成长背景高频短语动词",
        },
    ),
    (
        re.compile(r"\bgo(?:es|ing)?\s+through\b|\bwent\s+through\b", re.I),
        {
            "expression": "go through",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "go through + [a tough time / changes]",
            "meaning_zh": "经历（困难/阶段）；仔细梳理",
            "meaning_en": "to experience or examine",
            "note": "访谈中常表示“熬过/经历一段时期”",
        },
    ),
    (
        re.compile(r"\bpoint(?:s|ed|ing)?\s+out\b", re.I),
        {
            "expression": "point out",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "point out + [that ...]",
            "meaning_zh": "指出；点明",
            "meaning_en": "",
            "note": "访谈与新闻引述观点的高频动词词块",
        },
    ),
    (
        re.compile(r"\bdeal(?:s|ing|t)?\s+with\b", re.I),
        {
            "expression": "deal with",
            "category": "动词搭配",
            "register": "neutral",
            "pattern": "deal with + [issues / pressure]",
            "meaning_zh": "应对；处理",
            "meaning_en": "",
            "note": "比 handle/solve 更通用的口语高频搭配",
        },
    ),
    (
        re.compile(r"\btak(?:e|es|ing)\s+for\s+granted\b|\btook\s+.{1,25}\s+for\s+granted\b", re.I),
        {
            "expression": "take ... for granted",
            "category": "动词搭配",
            "register": "conversational",
            "pattern": "take [sth/sb] for granted",
            "meaning_zh": "把……视为理所当然",
            "meaning_en": "",
            "note": "中文极难逐字翻、必须整块吸收的黄金词块",
        },
    ),
    # --- 观点与逻辑 ---
    (
        re.compile(r"\bat\s+the\s+end\s+of\s+the\s+day\b", re.I),
        {
            "expression": "at the end of the day",
            "category": "观点与逻辑",
            "register": "conversational",
            "pattern": "At the end of the day, + [核心结论]",
            "meaning_zh": "归根结底；说到底",
            "meaning_en": "ultimately, when everything is considered",
            "note": "英美播客高频总结性习语，不指字面“一天结束时”",
        },
    ),
    (
        re.compile(r"\bin\s+terms\s+of\b", re.I),
        {
            "expression": "in terms of",
            "category": "观点与逻辑",
            "register": "neutral",
            "pattern": "in terms of + [维度/指标]",
            "meaning_zh": "就……而言；在……方面",
            "meaning_en": "with regard to, regarding",
            "note": "深度访谈切换讨论维度的高频过渡词块",
        },
    ),
    (
        re.compile(r"\bon\s+the\s+other\s+hand\b", re.I),
        {
            "expression": "on the other hand",
            "category": "观点与逻辑",
            "register": "neutral",
            "pattern": "On the other hand, + [另一面观点]",
            "meaning_zh": "另一方面",
            "meaning_en": "",
            "note": "对比观点时的清晰转折词块",
        },
    ),
    (
        re.compile(r"\bto\s+be\s+honest\b", re.I),
        {
            "expression": "to be honest",
            "category": "观点与逻辑",
            "register": "conversational",
            "pattern": "To be honest, + [坦诚看法]",
            "meaning_zh": "说实话；坦白讲",
            "meaning_en": "",
            "note": "拉近距离、缓和直率评价的常用开场",
        },
    ),
    # --- 口语语气 ---
    (
        re.compile(r"\b(?:kind of|kinda|sort of|sorta)\b", re.I),
        {
            "expression": "kind of / sort of",
            "category": "口语语气",
            "register": "conversational",
            "pattern": "kind of + [形容词/动词]",
            "meaning_zh": "有点儿；算是；差不多",
            "meaning_en": "somewhat, in a way",
            "note": "播客与访谈极高频语气软化词，连读常念成 kinda / sorta",
        },
    ),
    (
        re.compile(r"\byou\s+know\b", re.I),
        {
            "expression": "you know",
            "category": "口语语气",
            "register": "conversational",
            "pattern": "..., you know, ...",
            "meaning_zh": "你知道的；就是说（口语填充）",
            "meaning_en": "discourse filler seeking shared understanding",
            "note": "母语者访谈自然停顿与寻求共鸣的话语标记",
        },
    ),
]


def normalize_en(text: str) -> str:
    return (text or "").replace("’", "'").strip().lower()


def is_english_word(token: str) -> bool:
    return bool(EN_WORD_RE.search(token or ""))


def tokenize_en(text: str) -> list[dict[str, Any]]:
    tokens: list[dict[str, Any]] = []
    for idx, m in enumerate(EN_TOKEN_RE.finditer(text or "")):
        surface = m.group(0)
        is_punct = not bool(re.search(r"[A-Za-z0-9]", surface))
        tokens.append(
            {
                "token_index": idx,
                "surface": surface,
                "normalized": normalize_en(surface),
                "start_char": m.start(),
                "end_char": m.end(),
                "is_punctuation": is_punct,
            }
        )
    return tokens


_EN_NON_VERB_ING: set[str] = {
    "morning", "evening", "nothing", "something", "everything", "anything",
    "during", "ceiling", "sibling", "wedding", "pudding", "darling", "sterling",
    "offspring", "lightning", "spring", "string", "thing", "bring", "king", "ring", "sing", "wing",
}

_EN_KEEP_NO_SILENT_E: set[str] = {
    "listen", "open", "happen", "visit", "edit", "limit", "audit", "exit",
    "credit", "benefit", "inherit", "prohibit", "develop", "gossip", "focus",
    "cancel", "travel", "model", "label", "level", "combat", "format", "target",
    "market", "budget", "interpret", "remember", "consider", "offer", "order",
    "enter", "cover", "answer", "wonder", "suffer", "differ", "deliver",
    "discover", "recover", "matter", "bother", "gather", "whisper", "wait",
    "eat", "beat", "heat", "seat", "treat", "cheat", "repeat", "meet", "keep",
    "sleep", "speak", "break", "seek", "cook", "book", "look", "need", "read",
    "lead", "feed", "feel", "seem", "join", "ruin", "train", "explain", "remain",
    "contain", "gain", "rain", "clean", "mean", "play", "stay", "pay", "say",
    "show", "grow", "know", "follow", "borrow", "allow", "enjoy", "destroy",
    "employ", "annoy", "fix", "mix", "tax", "box", "relax",
}

_EN_SILENT_E_CVC_RE = re.compile(r"[^aeiou][aeiou][kmpstdf]$")
_EN_SILENT_E_G_RE = re.compile(r"(?:dg|rg|[aeio]g|chang|arrang|exchang|challeng|rang|plung|loung|hing|cring)$")


def _restore_silent_e(stem: str) -> str:
    """Restore silent trailing 'e' stripped before -ing / -ed (e.g. amaz -> amaze, creat -> create, liv -> live)."""
    if len(stem) < 3 or stem in _EN_KEEP_NO_SILENT_E or stem.endswith("e"):
        return stem
    if stem.endswith(("zz", "ss", "ll", "ff", "ck")):
        return stem
    if stem[-1] in "vz":
        return stem + "e"
    if stem[-1] == "c":
        return stem + "e"
    if stem.endswith(("bl", "pl", "tl", "dl", "gl", "cl", "fl", "kl", "zl")):
        return stem + "e"
    if stem.endswith("u") and not stem.endswith(("ou", "au", "eu")):
        return stem + "e"
    if _EN_SILENT_E_G_RE.search(stem):
        return stem + "e"
    if stem.endswith(("creat", "iat", "uat")):
        return stem + "e"
    if stem.endswith(("at", "id", "ad", "od", "ud", "ak", "ik", "ok", "am", "im", "om", "um", "as", "is", "os", "us")):
        if len(stem) >= 3 and stem[-3] not in "aeiou":
            return stem + "e"
    if _EN_SILENT_E_CVC_RE.search(stem) and stem.endswith(("it", "ot", "ut", "ap", "ip", "op", "up")):
        return stem + "e"
    return stem


def _guess_regular_lemma(clean: str) -> tuple[str, str, str, str]:
    """Lightweight deterministic English lemmatizer for regular inflections."""
    if clean.endswith("'s") and len(clean) > 3:
        return clean[:-2], "NOUN", "名词所有格/缩写", "Possessive / 's"
    if len(clean) > 5 and clean.endswith("ies"):
        return clean[:-3] + "y", "NOUN", "名词/动词(-ies)", "Plural / 3sg"
    if len(clean) > 5 and clean.endswith("ied"):
        return clean[:-3] + "y", "VERB", "动词过去式", "Past / PP"
    if len(clean) > 5 and clean.endswith("ing"):
        if clean in _EN_NON_VERB_ING:
            return clean, "WORD", "英语词汇", ""
        stem = clean[:-3]
        if len(stem) >= 3 and stem[-1] == stem[-2] and stem[-1] not in "lsz":
            stem = stem[:-1]
        else:
            stem = _restore_silent_e(stem)
        return stem, "VERB", "动词现在分词/动名词", "Present Participle (-ing)"
    if len(clean) > 4 and clean.endswith("ed"):
        stem = clean[:-2]
        if len(stem) >= 3 and stem[-1] == stem[-2] and stem[-1] not in "lsz":
            stem = stem[:-1]
        else:
            stem = _restore_silent_e(stem)
        return stem, "VERB", "动词过去式/分词", "Past / PP (-ed)"
    if len(clean) > 4 and clean.endswith("ly"):
        return clean, "ADVB", "副词", "Adverb (-ly)"
    if len(clean) > 4 and clean.endswith(("ches", "shes", "xes", "zes", "sses")):
        return clean[:-2], "NOUN", "名词复数/动词三单", "Plural / 3sg (-es)"
    if len(clean) > 3 and clean.endswith("s") and not clean.endswith(("ss", "us", "is", "as")):
        return clean[:-1], "NOUN", "名词复数/动词三单", "Plural / 3sg (-s)"
    if "-" in clean:
        return clean, "ADJF", "复合词", "Compound"
    return clean, "WORD", "英语词汇", ""


_EN_EDGE_PUNCT_RE = re.compile(
    r"^[\s.,;:!?¡¿\"'«»„“”‘’()\[\]{}<>—–\-…/|\\]+|[\s.,;:!?¡¿\"'«»„“”‘’()\[\]{}<>—–\-…/|\\]+$"
)


def analyze_en_word(word: str, sentence: str = "", include_paradigm: bool = True) -> dict[str, Any]:
    word = _EN_EDGE_PUNCT_RE.sub("", word or "") or (word or "").strip()
    clean = normalize_en(word)
    if not clean or not is_english_word(clean):
        return {
            "surface": word,
            "normalized": clean,
            "is_russian": False,
            "is_target_word": False,
            "language_code": "en",
            "primary": None,
            "candidates": [],
            "is_ambiguous": False,
            "disambiguation_note": "",
            "stressed_form": "",
            "stress_confidence": "unknown",
            "paradigm": [],
            "grammar_features": {},
        }

    disambiguation_note = ""
    grammar_features: dict[str, Any] = {}
    paradigm: list[dict[str, str]] = []

    acro_hit = lookup_english_acronym(word)
    raw_stripped = (word or "").strip().strip(".,;:!?\"'()[]{}«»—–-")
    if acro_hit:
        canon_key, acro = acro_hit
        is_plural = raw_stripped.endswith("s") and raw_stripped[:-1].upper() == canon_key.upper()
        primary = {
            "lemma": canon_key,
            "pos": "NOUN",
            "pos_zh": "缩略词（复数）" if is_plural else "缩略词",
            "case": "",
            "case_zh": "",
            "number": "plur" if is_plural else "sing",
            "number_zh": "复数" if is_plural else "",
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
            "gloss_en": acro["full"],
            "stressed_lemma": "",
        }
        disambiguation_note = f"英语高频缩略词：{canon_key} = {acro['full']}"
        grammar_features = {"acronym": acro["full"]}
    elif _EN_ACRONYM_SURFACE_RE.fullmatch(raw_stripped):
        stem = raw_stripped[:-1] if len(raw_stripped) >= 3 and raw_stripped.endswith("s") and raw_stripped[:-1].isupper() else raw_stripped
        is_plural = stem != raw_stripped
        primary = {
            "lemma": stem,
            "pos": "NOUN",
            "pos_zh": "缩略词（复数）" if is_plural else "缩略词",
            "case": "",
            "case_zh": "",
            "number": "plur" if is_plural else "sing",
            "number_zh": "复数" if is_plural else "",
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
    elif clean in EN_CONTRACTIONS:
        c = EN_CONTRACTIONS[clean]
        primary = {
            "lemma": c["lemma"],
            "pos": c["pos"],
            "pos_zh": c["pos_zh"],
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
            "raw_tag": c["pos"],
            "gloss_zh": c["zh"],
            "gloss_en": c["en"],
            "stressed_lemma": "",
        }
        disambiguation_note = c["note"]
        grammar_features = {"contraction": c["en"]}
    elif clean in EN_IRREGULARS:
        lemma, pos, pos_zh, form_tag, zh_hint = EN_IRREGULARS[clean]
        primary = {
            "lemma": lemma,
            "pos": pos,
            "pos_zh": pos_zh,
            "case": "",
            "case_zh": "",
            "number": "",
            "number_zh": "",
            "gender": "",
            "gender_zh": "",
            "tense": form_tag,
            "tense_zh": form_tag,
            "person": "",
            "person_zh": "",
            "aspect": "",
            "aspect_zh": "",
            "animacy": "",
            "reflexive": False,
            "score": 1.0,
            "raw_tag": form_tag,
            "gloss_zh": zh_hint,
            "gloss_en": f"form of {lemma} ({form_tag})",
            "stressed_lemma": "",
        }
        grammar_features = {"form": form_tag}
        if include_paradigm and pos == "VERB":
            related = [
                {"form": k, "label": v[3], "raw_tag": v[3]}
                for k, v in EN_IRREGULARS.items()
                if v[0] == lemma
            ]
            paradigm = [{"form": lemma, "label": "Base / Infinitive", "raw_tag": "Base"}, *related][:8]
    else:
        lemma, pos, pos_zh, form_tag = _guess_regular_lemma(clean)
        primary = {
            "lemma": lemma,
            "pos": pos,
            "pos_zh": pos_zh,
            "case": "",
            "case_zh": "",
            "number": "",
            "number_zh": "",
            "gender": "",
            "gender_zh": "",
            "tense": form_tag,
            "tense_zh": form_tag,
            "person": "",
            "person_zh": "",
            "aspect": "",
            "aspect_zh": "",
            "animacy": "",
            "reflexive": False,
            "score": 0.85,
            "raw_tag": form_tag or pos,
            "gloss_zh": "",
            "gloss_en": "",
            "stressed_lemma": "",
        }
        if form_tag:
            grammar_features = {"form": form_tag}

    return {
        "surface": word,
        "normalized": clean,
        "is_russian": False,
        "is_target_word": True,
        "language_code": "en",
        "primary": primary,
        "candidates": [primary] if primary else [],
        "is_ambiguous": False,
        "disambiguation_note": disambiguation_note,
        "stressed_form": "",
        "stress_confidence": "unknown",
        "paradigm": paradigm,
        "grammar_features": grammar_features,
    }


def detect_en_expressions(sentence_text: str) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    for pat, meta in EN_COLLOQUIAL_PATTERNS:
        m = pat.search(sentence_text or "")
        if not m or meta["expression"] in seen:
            continue
        if meta["expression"] == "turn out" and "it turns out (that)" in seen:
            continue
        seen.add(meta["expression"])
        found.append({**meta, "matched_text": m.group(0)})
    return found
