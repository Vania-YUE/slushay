"""Local regressions for contextual subtitle translation and selective ASR review."""
import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace as Obj

import pytest

from app.db import get_conn, init_db, utc_now
from app.services import asr, translation as tr


@pytest.mark.parametrize("lang,before,line,after,expected", [
    ("en", "I broke my pencil.", "Can I borrow your rubber?", "I need to erase it.", "eraser"),
    ("en", "We need birth control.", "Did you bring a rubber?", "Please.", "condom"),
    ("en", "I need a pencil.", "A rubber band.", "OK.", "rubber band"),
    ("en", "A pencil.", "A rubber.", "Condoms.", "rubber"),
    ("ru", "Ключи у меня.", "Замок сломан.", "Что делать?", "замок"),
    ("es", "Me duelen los pies.", "Hay un banco.", "Vamos a sentarnos.", "para sentarse"),
])
def test_selected_line_reads_real_neighbors_but_writes_only_target(
    tmp_path, monkeypatch, lang, before, line, after, expected,
):
    path = tmp_path / "context.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(path))
    init_db(path)
    with get_conn() as db:
        vid = db.execute("""INSERT INTO videos(youtube_id,url,title,language_code,created_at,updated_at)
            VALUES ('context1234','local://dialogue','Lesson',?,?,?)""", (lang, utc_now(), utc_now())).lastrowid
        for i, text in enumerate([before, line, after]):
            db.execute("""INSERT INTO sentences(video_id,seq_index,start_ms,end_ms,text_ru,original_text_ru,
                original_start_ms,original_end_ms,text_zh) VALUES (?,?,?,?,?,?,?,?,?)""",
                (vid, i, i*1000, i*1000+900, text, text, i*1000, i*1000+900, "手动" if i != 1 else ""))
        sid = db.execute("SELECT id FROM sentences WHERE seq_index=1").fetchone()[0]

    seen = []

    async def translate(lines, source, target):
        seen.append(lines)
        return ["前", "正确译文", "后"] if target == "zh-CN" else ["Before", "The translation.", "After"]

    monkeypatch.setattr(tr, "translate_free_gtx_batch", translate)

    def run():
        return asyncio.run(tr.translate_video_sentences(video_id=vid, sentence_ids=[sid], builtin_only=True))

    assert run()["translated"] == 1
    assert seen[0][0] == before and seen[0][-1] == after and expected in seen[0][1]
    with get_conn() as db:
        rows = db.execute("SELECT text_ru,text_zh FROM sentences ORDER BY seq_index").fetchall()
        assert [r[0] for r in rows] == [before, line, after]
        assert [r[1] for r in rows] == ["手动", "正确译文", "手动"]
        db.execute("UPDATE sentences SET text_zh='' WHERE id=?", (sid,))
    assert run()["cache_hits"] == 1
    with get_conn() as db:
        db.execute("UPDATE sentences SET text_ru='New context' WHERE seq_index=0")
        db.execute("UPDATE sentences SET text_zh='' WHERE id=?", (sid,))
    assert run()["cache_hits"] == 0


def _segment(text, confidence):
    return Obj(start=0, end=3, text=text, words=[
        Obj(word=" "+w, start=i, end=i+.8, probability=confidence) for i, w in enumerate(text.split())
    ])


@pytest.mark.parametrize("candidate,prob,expected", [
    ("I need help", .96, "I need help"),
    ("I need help", .6, "I knead help"),
    ("unrelated new words", .99, "I knead help"),
    ("I need more help", .98, "I knead help"),
])
def test_local_review_preserves_boundaries_and_rejects_unsafe_changes(monkeypatch, candidate, prob, expected):
    monkeypatch.setattr(asr, "_decode_audio_window", lambda *a: [0.] * 64000)
    monkeypatch.setattr(asr, "_is_model_cached", lambda size: True)
    monkeypatch.setattr(asr, "_review_memory_available", lambda: True)
    monkeypatch.setattr(asr, "_resolve_model_size", lambda size: "small")
    monkeypatch.setattr(asr, "_resolve_effective_beam_size", lambda *args: 3)
    models = []

    def load(size):
        models.append(size)
        seg = _segment("I knead help", .55) if size == "small" else _segment(candidate, prob)
        return Obj(transcribe=lambda audio, **kwargs: ([seg], Obj(language="en")))

    monkeypatch.setattr(asr, "get_whisper_model", load)
    previews = []
    cues, words, _, _ = asr.transcribe_audio_with_whisper(None, "en", preview_cb=lambda c: previews.append(c.text))
    assert previews == ["I knead help"]
    assert models == ["small", "large-v3-turbo"]
    assert cues[0].text == " ".join(w.text for w in words) == expected
    assert all(a.end_ms <= b.start_ms for a, b in zip(words, words[1:]))
    assert words[-1].end_ms <= cues[0].end_ms
    models.clear()
    asr.transcribe_audio_with_whisper(None, "en", model_size="small")
    assert models == ["small"]
    monkeypatch.setattr(asr, "_review_memory_available", lambda: False)
    models.clear()
    asr.transcribe_audio_with_whisper(None, "en")
    assert models == ["small"]


def test_foreign_intro_skips_discarded_pass(monkeypatch):
    def bad_pass():
        raise AssertionError("unwanted language should never be decoded")
        yield

    def transcribe(audio, language, **kwargs):
        return (bad_pass(), Obj(language="zh")) if not language else ([_segment("Hoy hace sol", .97)], Obj(language=language))

    monkeypatch.setattr(asr, "_decode_audio_window", lambda *a: [0.] * 64000)
    monkeypatch.setattr(asr, "_resolve_effective_beam_size", lambda *a: 1)
    monkeypatch.setattr(asr, "get_whisper_model", lambda size: Obj(transcribe=transcribe))
    cues, *_ = asr.transcribe_audio_with_whisper(None, "auto", model_size="large-v3-turbo", preferred_language="es")
    assert cues[0].text == "Hoy hace sol"


def test_free_provider_does_not_assign_collapsed_lines(monkeypatch):
    async def post(self, url, **kwargs):
        assert kwargs["data"]["text"] == ["Привет.\nКак дела?"]
        return Obj(status_code=200, raise_for_status=lambda: None, json=lambda: {"text": ["合并了两句。"]})

    monkeypatch.setattr(tr.httpx.AsyncClient, "post", post)
    assert asyncio.run(tr.translate_free_yandex_batch(["Привет.", "Как дела?"], "ru", "zh-CN")) == ["", ""]


def test_deepl_and_chat_keep_context_out_of_target_ids(monkeypatch):
    row = {"id": 7, "text_ru": "Hay un banco.", "before": "Estoy cansado.", "after": "Vamos a sentarnos."}
    context = row["before"] + "\n" + row["after"]

    async def post(self, url, **kwargs):
        assert kwargs["json"]["text"] == [row["text_ru"]]
        assert kwargs["json"]["context"] == context
        return Obj(raise_for_status=lambda: None, json=lambda: {"translations": [{"text": "有张长凳。"}]})

    @asynccontextmanager
    async def chat(client, provider, url, headers, body):
        prompt = body["messages"][-1]["content"]
        targets = json.loads(prompt.splitlines()[-1])
        assert targets == [{"id": 7, "before": row["before"], "text": row["text_ru"], "after": row["after"]}]
        reply = {"items": [{"id": 7, "zh": "有张长凳。", "en": "There is a bench."}]}
        yield {"choices": [{"message": {"content": json.dumps(reply)}}]}

    monkeypatch.setattr(tr.httpx.AsyncClient, "post", post)
    monkeypatch.setattr(tr, "post_chat", chat)
    provider = {"base_url": "https://api-free.deepl.com/v2/translate", "translation_context": context}
    assert asyncio.run(tr._call_deepl_batch_lang(provider, [row["text_ru"]], "es", "zh-CN")) == ["有张长凳。"]
    result, _ = asyncio.run(tr._call_openai_compatible_batch(
        {"base_url": "https://example.org", "model": "test"}, items=[row], source_lang="es",
    ))
    assert result == {7: ("有张长凳。", "There is a bench.")}
