from fastapi.testclient import TestClient
from app.main import app


def test_preserve_links(tmp_path,monkeypatch):
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(tmp_path/"links.db"))
    with TestClient(app) as client:
        vid = client.post("/api/videos/seed-sample?language_code=es").json()['id']
        url = f"/api/videos/{vid}"
        def rows():
            return client.get(url).json()['sentences']
        a,b=rows()[:2]
        client.patch(f"/api/sentences/{a['id']}",json={"note":"primera"})
        client.patch(f"/api/sentences/{b['id']}",json={"note":"segunda","bookmarked":True})
        item=client.post("/api/corpus/items",json={"text_ru":"palabra","language_code":"es",
            "video_id":vid,"sentence_id":b["id"]}).json()
        client.post(f"/api/sentences/{a['id']}/merge",json={"next_sentence_id":b["id"]}).raise_for_status()
        assert rows()[0]["note"]=="primera\nsegunda"
        for operation in ("restore-raw-cues","resegment"):
            client.post(url+"/"+operation).raise_for_status()
            dest=next(s for s in rows() if s["bookmarked"])
            assert dest["note"]=="primera\nsegunda"
            assert client.get("/api/corpus/items?item_type=word").json()[0]["sentence_id"]==dest["id"]
        assert item["id"]
        client.patch(f"/api/sentences/{rows()[4]['id']}",json={"note":"archived"})
        client.post(url+"/captions/import",json={"format":"srt","track_lang":"source",
            "content":"1\n00:08:00,000 --> 00:08:04,000\nNueva entrevista.\n"}).raise_for_status()
        assert not rows()[0]["note"]
        assert client.get("/api/corpus/items?item_type=note").json()[0]["note"]=="archived"
        assert client.get("/api/corpus/items?item_type=sentence").json()[0]["note"]=="primera\nsegunda"
