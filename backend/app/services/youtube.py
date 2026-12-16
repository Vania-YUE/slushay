"""Read public YouTube tracks. Never request a translation or a media download."""
import re
from uuid import uuid4
from urllib.parse import parse_qs, urlsplit

from requests import Session
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import (TranscriptsDisabled, NoTranscriptFound,
                                             RequestBlocked, VideoUnavailable)
from app.db import get_conn
from app.services.captions import ParsedCue


class InvalidTrack(ValueError):
    pass


class NoSource(ValueError):
    pass


class TimedSession(Session):
    duration = 0
    actual_id = None

    def request(self, *args, **kwargs):
        kwargs['timeout'] = (8, 18)
        result = super().request(*args, **kwargs)
        if '/youtubei/v1/player' in result.url and result.ok:
            meta = result.json().get('videoDetails', {})
            self.duration = int(meta.get('lengthSeconds') or 0)*1000
            self.actual_id = meta.get('videoId')
        return result


def base(code):
    return code.lower().split('-')[0]


def choose(tracks, lang):
    originals = {base(t.language_code) for t in tracks if t.is_generated}
    if originals and lang not in originals:
        raise NoSource('视频原声轨与课程语言不符，请检查俄语或西语选择')
    options = [t for t in tracks if base(t.language_code) == lang]
    if not options:
        raise NoSource('没有匹配课程语言的原文字幕')
    return sorted(options, key=lambda t:(t.is_generated, t.language_code != lang))


def retrieve(yt, lang):
    with TimedSession() as session:
        tracks = list(YouTubeTranscriptApi(http_client=session).list(yt))
        if session.actual_id and session.actual_id != yt:
            raise InvalidTrack('视频 ID 不匹配')
        options = choose(tracks, lang)
        for t in options:
            args = parse_qs(urlsplit(t._url).query)
            if (args.get('v') != [yt] or args.get('lang') != [t.language_code]
                    or 'tlang' in args or t.video_id != yt):
                raise InvalidTrack('字幕轨来源与视频或语言不符')
            try:
                result = t.fetch()
                if result.snippets:
                    return result, session.duration
            except RequestBlocked:
                raise
            except Exception:
                if t is options[-1]:
                    raise
        raise NoSource('字幕轨返回空内容，请稍后重试')


def parse(source):
    return [ParsedCue(i, round(s.start*1000), round((s.start+s.duration)*1000), s.text)
            for i,s in enumerate(source.snippets)]


def verify(source, cues, yt, lang, duration):
    if source.video_id != yt or base(source.language_code) != lang:
        raise InvalidTrack('视频 ID 或语言不匹配')
    if not cues or len(source.snippets) != len(cues):
        raise InvalidTrack('字幕为空或条数不符')
    previous = -1
    # Compare every row, including first, middle and last. Overlaps are valid.
    for i, (s,c) in enumerate(zip(source.snippets,cues)):
        if not c.text.strip() or c.text != s.text or c.cue_index != i:
            raise InvalidTrack(f'第 {i+1} 条原文缺失或错位')
        if not (0 <= c.start_ms < c.end_ms and c.start_ms >= previous):
            raise InvalidTrack(f'第 {i+1} 条时间无效或乱序')
        if abs(s.start*1000-c.start_ms) > .501 or abs((c.end_ms-c.start_ms)-s.duration*1000)>1.001:
            raise InvalidTrack(f'第 {i+1} 条与原轨时间不符')
        if duration and c.end_ms > duration+5000:
            raise InvalidTrack('字幕尾部超出视频时长')
        previous = c.start_ms
    text = ' '.join(c.text for c in cues)
    ru = len(re.findall('[А-Яа-яЁё]',text))
    latin = len(re.findall('[a-zA-ZáéíóúñüÁÉÍÓÚÑÜ]',text))
    if (lang=='ru' and ru <= latin) or (lang=='es' and latin <= ru):
        raise InvalidTrack('字幕文字与课程语言不符')


def enqueue(conn, tasks, video):
    if video['caption_state'] in ('fetching','checking'):
        return
    job = uuid4().hex
    conn.execute("UPDATE videos SET caption_job=?, caption_state='fetching',caption_message='' WHERE id=?",
                 (job,video['id']))
    tasks.add_task(process, dict(video), job)


def process(video, job):
    from app.routers.captions import ingest_sentences_for_video
    vid, yt, lang = video['id'],video['youtube_id'],video['language_code']

    def mark(state, msg=''):
        with get_conn() as conn:
            return conn.execute("UPDATE videos SET caption_state=?,caption_message=? WHERE id=? AND caption_job=?",
                                (state,msg,vid,job)).rowcount
    try:
        source, duration = retrieve(yt,lang)
        if not mark('checking'):
            return
        cues = parse(source)
        duration = duration or video['duration_ms']
        verify(source,cues,yt,lang,duration)
        kind = '自动' if source.is_generated else '人工'
        reason = f'YouTube {kind} · {source.language_code} · {len(cues)} 条原文与时间已核对'
        if not duration:
            reason += ' · 未取得总时长'
        ingest_sentences_for_video(vid,'',track_lang=lang,verified=(job,yt,cues,kind,reason,duration))
    except InvalidTrack as e:
        mark('failed','字幕复验失败 · '+str(e))
    except NoSource as e:
        mark('failed',str(e))
    except (TranscriptsDisabled,NoTranscriptFound):
        mark('failed','未提供字幕或字幕已关闭')
    except RequestBlocked:
        mark('failed','YouTube 暂时拒绝字幕请求，请稍后重试')
    except VideoUnavailable:
        mark('failed','视频不可访问或已下架')
    except Exception as e:
        mark('failed',f'字幕获取或处理失败（{type(e).__name__}），请检查网络后重试')

