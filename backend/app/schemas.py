from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator


class VideoCreate(BaseModel):
    url: str
    title: str = Field(default="", max_length=200)
    channel: str = Field(default="", max_length=120)
    duration_ms: int = 0
    language_code: Literal["auto", "ru", "en", "es"] = "ru"
    preferred_language: Literal["", "ru", "en", "es"] = ""


class VideoUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    channel: str | None = Field(default=None, max_length=120)
    duration_ms: int | None = None
    last_position_ms: int | None = None
    playback_rate: float | None = None
    subtitle_offset_ms: int | None = None
    lead_ms: int | None = None
    lag_ms: int | None = None
    embed_status: str | None = None
    language_code: Literal["ru", "en", "es"] | None = None
    in_shelf: bool | None = None


class CaptionImportRequest(BaseModel):
    content: str
    format: Literal["auto", "srt", "vtt", "youtube_transcript", "timestamped", "plain"] = "auto"
    track_lang: Literal["ru", "es", "zh", "en", "source"] = "source"
    replace_existing: bool = True
    semantic_segment: bool = True


class CaptionPreviewRequest(BaseModel):
    content: str
    format: Literal["auto", "srt", "vtt", "youtube_transcript", "timestamped", "plain"] = "auto"
    language_code: Literal["ru", "en", "es"] = "ru"


class SentenceUpdate(BaseModel):
    text_ru: str | None = None
    text_zh: str | None = None
    text_en: str | None = None
    start_ms: int | None = None
    end_ms: int | None = None
    bookmarked: bool | None = None
    note: str | None = None


class SentenceSplitRequest(BaseModel):
    split_index: int = Field(..., ge=1)


class SentenceMergeRequest(BaseModel):
    next_sentence_id: int


AsrModelSize = Literal["base", "small", "medium", "large-v3-turbo"]
AsrProviderMode = Literal["local", "cloud", "auto"]


class AsrSettingsUpdate(BaseModel):
    model_size: AsrModelSize | None = None
    provider_mode: AsrProviderMode | None = None
    beam_size: int | None = Field(default=None, ge=0, le=5)
    auto_cleanup_old_models: bool | None = None


class PipelineRunRequest(BaseModel):
    action: Literal[
        "auto_repair",
        "refetch_captions",
        "retranscribe",
        "retranslate",
        "align_words",
        "verify_audio",
    ] = "auto_repair"
    force: bool = False
    asr_model: AsrModelSize | None = None


class SemanticResegmentRequest(BaseModel):
    use_ai: bool = False
    retranslate: bool = False
    min_sec: float = Field(default=3.0, ge=1.0, le=15.0)
    max_sec: float = Field(default=15.0, ge=5.0, le=30.0)
    hard_max_sec: float = Field(default=25.0, ge=10.0, le=60.0)


class StressOverrideRequest(BaseModel):
    surface: str
    lemma: str = ""
    sentence: str = ""
    stressed_form: str = ""
    note: str = ""
    action: Literal["override", "reverify", "clear"] = "override"


class MorphAnalyzeRequest(BaseModel):
    word: str
    sentence: str = ""
    include_paradigm: bool = True
    language_code: Literal["ru", "en", "es"] = "ru"


class TranslateRequest(BaseModel):
    text: str
    source_lang: Literal["ru", "en", "es"] = "ru"
    translation_type: Literal["word", "phrase", "sentence", "deep_explain"] = "sentence"
    mode: Literal["natural", "literal", "word_order", "word_by_word", "context"] = "natural"
    context_before: str = ""
    context_after: str = ""
    sentence_text: str = ""
    lemma: str = ""
    provider_id: int | None = None
    use_cache: bool = True
    allow_mock: bool = True
    builtin_only: bool = False


class BatchTranslateRequest(BaseModel):
    video_id: int
    sentence_ids: list[int] = Field(default_factory=list)
    mode: Literal["natural", "literal", "word_order", "word_by_word", "context"] = "natural"
    provider_id: int | None = None
    allow_mock: bool = True


class CompareTranslateRequest(BaseModel):
    text: str
    source_lang: Literal["ru", "en", "es"] = "ru"
    sentence_text: str = ""
    context_before: str = ""
    context_after: str = ""
    lemma: str = ""
    provider_ids: list[int] = Field(default_factory=list)
    modes: list[Literal["natural", "literal", "word_order", "word_by_word", "context"]] = Field(
        default_factory=lambda: ["natural", "literal", "word_order"]
    )
    allow_mock: bool = True


class AIProviderCreate(BaseModel):
    service: Literal["translation", "asr"] = "translation"
    name: str
    base_url: str
    api_key: str = ""
    model: str
    temperature: float = 0.2
    system_prompt: str = ""
    timeout_sec: int = 30
    max_concurrency: int = 3
    budget_limit_usd: float = 5.0
    is_default: bool = False


class AIProviderUpdate(BaseModel):
    name: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    model: str | None = None
    temperature: float | None = None
    system_prompt: str | None = None
    timeout_sec: int | None = None
    max_concurrency: int | None = None
    budget_limit_usd: float | None = None
    is_default: bool | None = None


class DictionarySourceCreate(BaseModel):
    name: str
    url_template: str
    kind: Literal["external", "local"] = "external"
    enabled: bool = True
    language_code: Literal["ru", "en", "es"] = "ru"


class CorpusItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_type: Literal["word", "phrase", "expression", "sentence", "note"] = "word"
    text_ru: str = Field(min_length=1)
    language_code: Literal["ru", "en", "es"] = "ru"
    lemma_text: str = ""
    word_form_text: str = ""
    meaning_zh: str = ""
    meaning_en: str = ""
    sentence_id: int | None = None
    sentence_text: str = ""
    context_before: str = ""
    context_after: str = ""
    video_id: int | None = None
    video_title: str = ""
    timestamp_ms: int = 0
    mastery_status: Literal["New", "Learning", "Reviewing", "Known", "Ignored"] = "Learning"
    note: str = ""

    @model_validator(mode="before")
    @classmethod
    def _normalize_aliases(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        if "text" in out:
            alias_text = out.pop("text")
            if not str(out.get("text_ru") or "").strip():
                out["text_ru"] = alias_text
        if isinstance(out.get("text_ru"), str):
            out["text_ru"] = out["text_ru"].strip()
        for alias in ("translation_zh", "text_zh", "gloss_zh"):
            if alias in out:
                val = out.pop(alias)
                if not str(out.get("meaning_zh") or "").strip() and val is not None:
                    out["meaning_zh"] = str(val)
        for alias in ("translation_en", "text_en", "gloss_en"):
            if alias in out:
                val = out.pop(alias)
                if not str(out.get("meaning_en") or "").strip() and val is not None:
                    out["meaning_en"] = str(val)
        return out


class CorpusItemUpdate(BaseModel):
    meaning_zh: str | None = None
    meaning_en: str | None = None
    mastery_status: Literal["New", "Learning", "Reviewing", "Known", "Ignored"] | None = None
    note: str | None = None


_REVIEW_RATING_ALIASES: dict[str, int] = {
    "1": 1, "again": 1, "hard": 1, "forgot": 1, "fail": 1, "poor": 1, "relearn": 1,
    "忘记": 1, "生疏": 1, "重来": 1, "困难": 1,
    "2": 2, "good": 2, "ok": 2, "medium": 2, "normal": 2, "pass": 2,
    "记得": 2, "模糊": 2, "一般": 2, "良好": 2,
    "3": 3, "easy": 3, "known": 3, "mastered": 3, "great": 3, "perfect": 3,
    "熟练": 3, "简单": 3, "掌握": 3,
}


def parse_review_rating(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError("无效的复习评分 rating：请传入整数 1-3，或字符串 again/hard (1)、good/medium (2)、easy (3)。")
    if isinstance(value, int):
        if 1 <= value <= 3:
            return value
        raise ValueError("无效的复习评分 rating：合法取值范围为整数 1-3，或字符串 again/hard (1)、good/medium (2)、easy (3)。")
    if isinstance(value, str):
        mapped = _REVIEW_RATING_ALIASES.get(value.strip().lower())
        if mapped is not None:
            return mapped
    raise ValueError("无效的复习评分 rating：合法取值范围为整数 1-3，或字符串 again/hard (1)、good/medium (2)、easy (3)。")


class CorpusReviewRateRequest(BaseModel):
    rating: int | str
    language_code: Literal["ru", "es", "en"] | None = None

    @model_validator(mode="after")
    def _normalize_rating(self) -> "CorpusReviewRateRequest":
        self.rating = parse_review_rating(self.rating)
        return self


class LemmaStatusUpdate(BaseModel):
    mastery_status: Literal["New", "Learning", "Reviewing", "Known", "Ignored"]
    gloss_zh: str | None = None
    gloss_en: str | None = None
    notes: str | None = None


class BackupRestoreRequest(BaseModel):
    schema_version: int = 1
    exported_at: str | None = None
    tables: dict[str, list[dict[str, Any]]]


class YouTubeSettingsUpdate(BaseModel):
    youtube_proxy: str | None = None
    auto_heal_enabled: bool | None = None


class YouTubeProxyTestRequest(BaseModel):
    youtube_proxy: str | None = None
    probe_video_id: str = ""


class BatchAlignWordsRequest(BaseModel):
    video_ids: list[int] = Field(default_factory=list)


class RefreshTokenRequest(BaseModel):
    refresh_token: SecretStr = Field(min_length=16, max_length=512)
    device_label: str = Field(default="", max_length=120)


class LogoutRequest(BaseModel):
    refresh_token: SecretStr | None = None
    all_devices: bool = False


class CatalogTopicCreate(BaseModel):
    language_code: Literal["ru", "en", "es"]
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,47}$")
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=240)
    icon: str = Field(default="", max_length=40)
    accent_color: str = Field(default="", max_length=32)
    sort_order: int = 0
    is_active: bool = True


class CatalogTopicUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=240)
    icon: str | None = Field(default=None, max_length=40)
    accent_color: str | None = Field(default=None, max_length=32)
    sort_order: int | None = None
    is_active: bool | None = None


class CatalogPublishRequest(BaseModel):
    topic_slug: str = Field(min_length=1, max_length=48)
    cefr_level: Literal["", "A1", "A2", "B1", "B2", "C1"] = ""
    catalog_order: int = 0
    max_video_height: int = Field(default=720, ge=240, le=1080)
    audio_bitrate: str = Field(default="96k", max_length=16)
    video_bitrate: str = Field(default="800k", max_length=16)
    include_video: bool = True
    sync: bool = False


class CatalogUnpublishRequest(BaseModel):
    delete_media: bool = False


class CatalogShelfToggleRequest(BaseModel):
    in_shelf: bool = True


class UpdateIgnoreRequest(BaseModel):
    version: str = Field(default="", max_length=40)


class FreeTranslateSettingUpdate(BaseModel):
    enabled: bool


class BilibiliSettingsUpdate(BaseModel):
    sessdata: str = Field(default="", max_length=512)


class BilibiliQrPollRequest(BaseModel):
    qrcode_key: str = Field(..., min_length=8, max_length=128)


class TelemetryConsentUpdate(BaseModel):
    consent: Literal["accepted", "declined"]
    language: Literal["ru", "es", "en", "other"] | None = None
    theme: Literal["classic", "print", "film", "other"] | None = None


class TelemetryEventRequest(BaseModel):
    event: str | None = Field(default=None, max_length=40)
    delta: int = Field(default=1, ge=1, le=500)
    error_code: str | None = Field(default=None, max_length=40)
    language: Literal["ru", "es", "en", "other"] | None = None
    theme: Literal["classic", "print", "film", "other"] | None = None
