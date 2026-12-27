from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Callable

from app.languages.english import (
    analyze_en_word,
    detect_en_expressions,
    is_english_word,
    normalize_en,
    tokenize_en,
)
from app.languages.spanish import (
    analyze_es_word,
    detect_es_expressions,
    is_spanish_word,
    normalize_es,
    tokenize_es,
)
from app.services.russian_nlp import (
    analyze_word as analyze_ru_word,
    detect_colloquial_expressions as detect_ru_expressions,
    is_russian_word,
    normalize_ru,
    tokenize_sentence as tokenize_ru,
)


@dataclass(frozen=True)
class LanguageCapabilities:
    supportsCases: bool
    supportsStressAnnotation: bool
    supportsVerbAspect: bool
    supportsSubjunctive: bool
    supportsRegionalVariants: bool
    supportsVerbConjugation: bool


@dataclass(frozen=True)
class LanguageAdapter:
    language_code: str
    display_name: str
    native_name: str
    flag: str
    capabilities: LanguageCapabilities
    tokenize: Callable[[str], list[dict[str, Any]]]
    normalize: Callable[[str], str]
    is_target_word: Callable[[str], bool]
    analyze_word: Callable[[str, str, bool], dict[str, Any]]
    detect_expressions: Callable[[str], list[dict[str, str]]]
    translation_rules: str
    grammar_rules: str

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "language_code": self.language_code,
            "display_name": self.display_name,
            "native_name": self.native_name,
            "flag": self.flag,
            "capabilities": asdict(self.capabilities),
        }


RUSSIAN_ADAPTER = LanguageAdapter(
    language_code="ru",
    display_name="俄语",
    native_name="Русский",
    flag="🇷🇺",
    capabilities=LanguageCapabilities(
        supportsCases=True,
        supportsStressAnnotation=True,
        supportsVerbAspect=True,
        supportsSubjunctive=False,
        supportsRegionalVariants=False,
        supportsVerbConjugation=True,
    ),
    tokenize=tokenize_ru,
    normalize=normalize_ru,
    is_target_word=is_russian_word,
    analyze_word=analyze_ru_word,
    detect_expressions=detect_ru_expressions,
    translation_rules=(
        "Target source language is Russian (Русский). "
        "Keep Russian native filler/discourse nuances honest (e.g., ну, короче, прям). "
        "Write natural, human-sounding Simplified Chinese with proper Chinese punctuation (，。？！、) matching spoken rhythm—avoid stiff translationese. "
        "Use up-to-date contemporary Chinese terminology for modern tech, AI, business, and internet terms. "
        "Note grammatical case, verb aspect (perf/impf), and stress if relevant."
    ),
    grammar_rules=(
        "In context_note (in Simplified Chinese, concise), cover: Russian syntax/grammar structure, "
        "grammatical case, verb aspect (完成体/未完成体), verb government (управление), stress/homographs, "
        "slang/colloquial nuances, and register."
    ),
)

SPANISH_ADAPTER = LanguageAdapter(
    language_code="es",
    display_name="西班牙语",
    native_name="Español",
    flag="🇪🇸",
    capabilities=LanguageCapabilities(
        supportsCases=False,
        supportsStressAnnotation=False,
        supportsVerbAspect=False,
        supportsSubjunctive=True,
        supportsRegionalVariants=True,
        supportsVerbConjugation=True,
    ),
    tokenize=tokenize_es,
    normalize=normalize_es,
    is_target_word=is_spanish_word,
    analyze_word=analyze_es_word,
    detect_expressions=detect_es_expressions,
    translation_rules=(
        "Target source language is Spanish (Español). "
        "Write natural, human-sounding Simplified Chinese with clear Chinese punctuation (，。？！、) and idiomatic word order—never output unpunctuated walls of text or stiff literal translationese. "
        "Use contemporary Chinese terms for modern tech, AI, social media, and business vocabulary, and infer modern meanings from context. "
        "Identify infinitive lemma, tense/mood (Indicativo/Subjuntivo/Condicional/Imperativo), "
        "gender/number, enclitic/pronominal forms, fixed idioms, and regional differences (Spain vs Latin America) when applicable."
    ),
    grammar_rules=(
        "In context_note (in Simplified Chinese, concise), cover: Spanish infinitive lemma, "
        "mood & tense (虚拟式 Subjuntivo / 条件式 / 简单过去时 vs 过去未完成时), ser vs estar / por vs para / saber vs conocer distinctions, "
        "enclitic or reflexive pronouns, fixed collocations, and Spain vs Latin America usage (vosotros/ustedes/voseo) when relevant."
    ),
)

ENGLISH_ADAPTER = LanguageAdapter(
    language_code="en",
    display_name="英语",
    native_name="English",
    flag="🇬🇧",
    capabilities=LanguageCapabilities(
        supportsCases=False,
        supportsStressAnnotation=False,
        supportsVerbAspect=False,
        supportsSubjunctive=False,
        supportsRegionalVariants=True,
        supportsVerbConjugation=True,
    ),
    tokenize=tokenize_en,
    normalize=normalize_en,
    is_target_word=is_english_word,
    analyze_word=analyze_en_word,
    detect_expressions=detect_en_expressions,
    translation_rules=(
        "Target source language is English (British & American spoken English, podcasts, interviews). "
        "Translate like an experienced human bilingual subtitle editor into vivid, natural, idiomatic Simplified Chinese with human warmth and clear Chinese punctuation (，。？！、)—even when the English transcript lacks punctuation. "
        "Reorder clauses into natural Chinese flow, drop redundant pronouns and mechanical filler literalism (don't blindly repeat '你知道' for every 'you know'), and avoid overuse of '……'. "
        "Always use current contemporary Chinese terminology for modern 2020s tech/AI/business/culture words (e.g., LLM=大语言模型, AI agent=智能体/AI 代理 rather than 代理商, hallucinate=产生幻觉, prompt=提示词, fine-tune=微调, deep learning=深度学习, podcast=播客)."
    ),
    grammar_rules=(
        "In context_note (in Simplified Chinese, concise), cover: exact contextual meaning, "
        "phrasal verbs or fixed collocations, contractions/connected speech nuances, "
        "UK vs US usage differences when relevant, and register/tone."
    ),
)

_REGISTRY: dict[str, LanguageAdapter] = {
    "ru": RUSSIAN_ADAPTER,
    "en": ENGLISH_ADAPTER,
    "es": SPANISH_ADAPTER,
}


def get_adapter(language_code: str | None = "ru") -> LanguageAdapter:
    code = (language_code or "ru").strip().lower()
    return _REGISTRY.get(code, RUSSIAN_ADAPTER)


def list_languages() -> list[dict[str, Any]]:
    return [adapter.to_public_dict() for adapter in _REGISTRY.values()]
