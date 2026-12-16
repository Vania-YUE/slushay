from types import SimpleNamespace as Obj
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.services import youtube as yt


def track():
    return Obj(video_id='KwDzLaXYBm4', language_code='ru', is_generated=False,
               snippets=[Obj(start=i,duration=1.3,text='Привет мир') for i in range(3)])


def test_verify():
    s=track()
    yt.verify(s,yt.parse(s),s.video_id,'ru',4000)
    for key, val in [('text','错'),('end_ms',4200),('start_ms',50)]:
        cues=yt.parse(s)
        setattr(cues[1],key,val)
        with pytest.raises(yt.InvalidTrack):
            yt.verify(s,cues,s.video_id,'ru',4000)
    with pytest.raises(yt.InvalidTrack):
        yt.verify(s,yt.parse(s),'bad','ru',4000)
    with pytest.raises(yt.InvalidTrack):
        yt.verify(s,yt.parse(s),s.video_id,'es',4000)
    with pytest.raises(yt.InvalidTrack):
        yt.verify(s,[],s.video_id,'ru',1)
    s.snippets[-1].duration=55
    with pytest.raises(yt.InvalidTrack):
        yt.verify(s,yt.parse(s),s.video_id,'ru',4000)


def test_choose():
    manual=track()
    auto=track()
    auto.is_generated=True
    en=track()
    en.language_code='en'
    assert yt.choose([auto,en,manual],'ru')[0] is manual
    with pytest.raises(yt.NoSource):
        yt.choose([en],'ru')
    with pytest.raises(yt.NoSource):
        yt.choose([en,auto],'en')


def test_atomic(tmp_path,monkeypatch):
    monkeypatch.setenv("SLUSHAY_DB_PATH",str(tmp_path/'qa.db'))
    s=track()
    def fail(*args):
        raise yt.NoSource("没有原文字幕")
    monkeypatch.setattr(yt,'retrieve',fail)
    with TestClient(app) as client:
        def create():
            return client.post('/api/videos',json={'url':s.video_id}).json()['id']
        v=create()
        path=f'/api/videos/{v}'
        detail=lambda:client.get(path).json()
        assert detail()['video']['caption_state']=='failed'
        monkeypatch.setattr(yt,'retrieve',lambda *args:(s,4000))
        assert create()==v
        assert create()==v
        assert len(client.get('/api/videos').json())==1
        before=detail()['sentences']
        assert len(before)==3
        s.snippets[1].text=''
        client.post(path+'/captions/retry')
        assert '复验失败' in detail()['video']['caption_message']
        assert detail()['sentences']==before
        monkeypatch.setattr(yt,'retrieve',lambda *args: (_ for _ in ()).throw(TimeoutError()))
        client.post(path+'/captions/retry')
        assert detail()['sentences']==before
        assert detail()['video']['caption_state']=='failed'

