import json

import pytest
from fastapi.testclient import TestClient

from app.db import get_conn
from app.main import app
from app.routers import captions
from app.services.captions import ParsedCue, PreparedSentence, TimedWord
from app.services.russian_stress import LEXICON as RU_STRESS_LEXICON
from app.services.segmenter import SemanticSentenceSegmenter, SentenceIntegrityValidator
from app.services.youtube import TrackBundle


@pytest.mark.parametrize(
    "lang,parts,count",
    [
        ("ru", ["Я думаю,", "что если мы постараемся,", "то всё получится."], 1),
        ("ru", ["Когда я приехал", "в Москву,", "я начал учить русский язык."], 1),
        (
            "ru",
            ["Я буду", "работать в", "этом городе,", "потому что здесь мои друзья."],
            1,
        ),
        ("ru", ["Как дела?", "Хорошо.", "А у тебя?", "Тоже."], 4),
        ("ru", ["Ну, ну,", "короче, я, я", "не знаю."], 1),
        (
            "ru",
            [
                "А. С. Пушкин жил в г. Москве,",
                "т. е. на ул. им. поэта и т. д. и т. п. здесь.",
            ],
            1,
        ),
        (
            "es",
            [
                "¿Cómo está el Sr. Pérez?",
                "¡Bien!",
                "La Sra. García dice que",
                "aunque llueve va a salir porque",
                "la espera el Dr. Díaz.",
            ],
            3,
        ),
    ],
)
def test_examples(lang, parts, count):
    cues = [ParsedCue(i, 2000 * i, 2000 * i + 1900, p) for i, p in enumerate(parts)]
    out = SemanticSentenceSegmenter(lang).segment(cues)
    assert len(out) == count
    assert SentenceIntegrityValidator().validate(cues, out)["ok"]
    assert " ".join(s.text for s in out) == " ".join(parts)


def test_boundaries_and_integrity():
    text = " ".join(["слово"] * 32)
    cues = [ParsedCue(0, 0, 32000, text)]
    words = [
        TimedWord(
            "слово", i * 1000, i * 1000 + 900, ["caption", "aligned", "asr"][i % 3]
        )
        for i in range(32)
    ]
    out = SemanticSentenceSegmenter(
        use_ai=True, boundary_hook=lambda ids: [12, 999]
    ).segment(cues, words)
    check = SentenceIntegrityValidator()
    assert len(out) == 2 and out[0].end_ms == 11900
    assert check.validate(cues, out, words)["ok"]
    assert len(SemanticSentenceSegmenter().segment(cues)) > 1
    out[-1].words.pop()
    assert not check.validate(cues, out, words)["ok"]
    for text in ["", "Как дела? Хорошо.", "и"]:
        assert not check.validate(
            [ParsedCue(0, 0, 1000, text)], [PreparedSentence(0, 1000, text)]
        )["ok"]


@pytest.fixture
def video(tmp_path, monkeypatch):
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(tmp_path / "test.db"))
    with TestClient(app) as client:
        vid = client.post("/api/videos/seed-sample").json()["id"]
        with get_conn() as db:
            db.execute("DELETE FROM raw_cues WHERE video_id=?", (vid,))
            db.execute("DELETE FROM sentences WHERE video_id=?", (vid,))
            row = db.execute("SELECT * FROM videos WHERE id=?", (vid,)).fetchone()
        parts = ["Я думаю,", "что это замок.", "Она плачет."]
        raw = [ParsedCue(i, i * 3000, i * 3000 + 2000, t) for i, t in enumerate(parts)]
        sentences = []
        for c, source in zip(raw, ["aligned", "caption", "asr"]):
            words = [
                TimedWord(w, c.start_ms + j * 500, c.start_ms + j * 500 + 400, source)
                for j, w in enumerate(c.text.split())
            ]
            sentences.append(
                PreparedSentence(
                    c.start_ms, c.end_ms, c.text, [c.cue_index], words, source
                )
            )
        bundle = TrackBundle(
            row["youtube_id"],
            "ru",
            "ru",
            True,
            "mock",
            raw_cues=raw,
            sentences=sentences,
            job_id=row["caption_job"],
        )
        captions.ingest_sentences_for_video(vid, "", bundle=bundle)
        yield client, f"/api/videos/{vid}", vid


def snapshot(vid):
    with get_conn() as db:
        return [
            tuple(r)
            for r in db.execute(
                "SELECT * FROM sentences WHERE video_id=? ORDER BY seq_index", (vid,)
            )
        ], [w for _, w in captions.timed_tokens(db, vid)]


def test_upgrade(video, monkeypatch):
    client, url, vid = video

    def rows():
        return client.get(url).json()["sentences"]

    a, b, c = rows()
    with get_conn() as db:
        assert (
            sum(len(json.loads(r["words_json"])) for r in captions.raw_rows(db, vid))
            == 7
        )
        db.executemany(
            "UPDATE sentences SET text_en=? WHERE id=?",
            [("I think", a["id"]), ("it is a castle.", b["id"])],
        )
    client.patch(
        f"/api/sentences/{a['id']}", json={"note": "keep", "bookmarked": True}
    ).raise_for_status()
    client.patch(
        f"/api/sentences/{c['id']}",
        json={"text_ru": "Она плачет!", "text_zh": "她在哭"},
    ).raise_for_status()
    before = snapshot(vid)
    preview = client.post(url + "/upgrade-preview").json()
    assert snapshot(vid) == before
    assert (
        preview["integrity_ok"]
        and preview["merged_count"] == 1
        and preview["sample_diffs"]
    )

    def forbidden(**kwargs):
        pytest.fail("unexpected paid call")

    monkeypatch.setattr(captions, "translate_video_sentences", forbidden)
    result = client.post(url + "/resegment-semantic", json={})
    assert result.status_code == 200, result.text
    info = result.json()
    assert info["token_preservation_rate"] == info["word_timing_preservation_rate"] == 1
    assert before[1] == snapshot(vid)[1] and len(before[1]) == 7
    first, second = rows()
    assert (
        first["note"] == "keep"
        and first["bookmarked"]
        and first["text_en"] == "I think it is a castle."
    )
    assert (
        second["id"] == c["id"]
        and second["text_ru"] == "Она плачет!"
        and second["text_zh"] == "她在哭"
    )
    assert client.post(url + "/reverify-stress").json()["total_words"] == 7
    client.post(url + "/restore-raw-cues").raise_for_status()
    assert before[1] == snapshot(vid)[1]


@pytest.mark.skipif(
    not RU_STRESS_LEXICON.exists(),
    reason="Requires offline Russian stress lexicon (data/ru_stress_lexicon.db)",
)
def test_override(video):
    client, url, vid = video
    endpoint = "/api/nlp/stress/override"
    data = dict(
        surface="замок", lemma="замок", sentence="что это замок.", stressed_form="замо́к"
    )
    assert (
        client.post(endpoint, json={**data, "stressed_form": "другое"}).status_code
        == 422
    )

    def detail():
        return client.post(
            "/api/nlp/analyze", json=dict(word="замок", sentence=data["sentence"])
        ).json()

    assert detail()["stress_detail"]["ambiguous"]
    client.post(endpoint, json=data).raise_for_status()
    assert (
        detail()["stress_detail"]["source"] == "manual"
        and len(detail()["external_stress_links"]) == 4
    )
    assert (
        client.post(endpoint, json={**data, "action": "reverify"}).json()[
            "stressedForm"
        ]
        == "замо́к"
    )
    with get_conn() as db:
        assert (
            db.execute(
                "SELECT stressed_surface FROM token_occurrences WHERE video_id=? AND surface='замок'",
                (vid,),
            ).fetchone()[0]
            == "замо́к"
        )
    assert client.post(endpoint, json={**data, "action": "clear"}).json()["ambiguous"]


def test_rollback(video, monkeypatch):
    client, url, vid = video
    before = snapshot(vid)
    with monkeypatch.context() as m:
        m.setattr(
            SentenceIntegrityValidator,
            "validate",
            lambda *a, **kw: dict(
                ok=False, issues=["bad"], word_timing_preservation_rate=0
            ),
        )
        assert client.post(url + "/resegment-semantic").status_code == 422
    assert snapshot(vid) == before
    monkeypatch.setattr(captions, "_upsert_tokens_for_sentence", lambda *a, **kw: None)
    assert client.post(url + "/resegment-semantic").status_code == 422
    assert snapshot(vid) == before


def test_manual_merge_split(video):
    client, url, vid = video
    a, b, _ = client.get(url).json()["sentences"]
    before = snapshot(vid)[1]
    endpoint = f"/api/sentences/{a['id']}"
    client.post(
        endpoint + "/merge", json={"next_sentence_id": b["id"]}
    ).raise_for_status()
    assert snapshot(vid)[1] == before
    client.post(
        endpoint + "/split", json={"split_index": len(a["text_ru"])}
    ).raise_for_status()
    assert snapshot(vid)[1] == before
    client.post(url + "/resegment-semantic").raise_for_status()
    assert snapshot(vid)[1] == before


@pytest.mark.parametrize("lang", ["ru", "es"])
def test_fixture_upgrade(tmp_path, monkeypatch, lang):
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(tmp_path / "fixture.db"))
    with TestClient(app) as client:
        vid = client.post("/api/videos/seed-sample?language_code=" + lang).json()["id"]
        url = f"/api/videos/{vid}"
        preview = client.post(url + "/upgrade-preview").json()
        assert preview["integrity_ok"]
        if lang == "ru":
            assert preview["split_count"] == 0
        result = client.post(url + "/resegment-semantic")
        assert result.status_code == 200, result.text
        assert result.json()["token_preservation_rate"] == 1
        if lang == "es":
            assert client.post(url + "/reverify-stress").json()["total_words"] == 0


def test_json3_import_offline():
    from app.services.captions import parse_json3_payload
    from app.services.youtube import _build_bundle_from_tracks

    cues, words = parse_json3_payload(
        {
            "events": [
                dict(
                    tStartMs=0,
                    dDurationMs=3400,
                    segs=[
                        dict(utf8="Ну", tOffsetMs=0),
                        dict(utf8="ну", tOffsetMs=150),
                        dict(utf8="это замок.", tOffsetMs=600),
                        dict(utf8="Правда?", tOffsetMs=2200),
                    ],
                )
            ]
        }
    )
    assert [w.timing_source for w in words] == [
        "caption",
        "caption",
        "estimated",
        "estimated",
        "caption",
    ]
    bundle = _build_bundle_from_tracks(
        yt_id="fixture",
        course_lang="ru",
        track_lang="ru",
        is_generated=True,
        extractor_level="mock",
        raw_cues=cues,
        words=words,
        companion_asr_words=[],
        aux_zh=[],
        aux_en=[],
        title="fixture",
        channel="fixture",
        duration_ms=4000,
        job_id="test",
    )
    assert [s.text for s in bundle.sentences] == ["Ну ну это замок.", "Правда?"]
    assert [w for s in bundle.sentences for w in s.words] == words


def test_opt_in_translation(video, monkeypatch):
    client, url, vid = video

    async def fake(video_id):
        assert video_id == vid
        return {"translated": 2}

    monkeypatch.setattr(captions, "translate_video_sentences", fake)
    assert (
        client.post(url + "/resegment-semantic", json={"retranslate": True}).json()[
            "retranslated_count"
        ]
        == 2
    )


def test_fine_phrase_protection_for_future_imports():
    raw = [
        ParsedCue(0, 0, 3200, "на этом канале в первый раз, то добро"),
        ParsedCue(1, 3400, 6800, "пожаловать в нашу дружную компанию! А если"),
        ParsedCue(2, 7000, 10200, "не в первый раз, то я снова рада вас"),
        ParsedCue(3, 10400, 12800, "видеть! Последствия"),
        ParsedCue(4, 13700, 15800, "– то, что было."),
    ]
    out = SemanticSentenceSegmenter("ru").segment(raw)
    texts = [s.text for s in out]
    assert texts == [
        "на этом канале в первый раз, то добро пожаловать в нашу дружную компанию!",
        "А если не в первый раз, то я снова рада вас видеть!",
        "Последствия – то, что было.",
    ]
    assert SentenceIntegrityValidator().validate(raw, out)["ok"]
