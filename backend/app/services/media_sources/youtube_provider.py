from app.services import asr, youtube
from .base import MediaMetadata, MediaSourceRef, output_stem
from .generic_provider import GenericProvider


def parse_youtube(raw: str) -> MediaSourceRef:
    ident = youtube.extract_youtube_id(raw)
    return MediaSourceRef("youtube", ident, f"https://www.youtube.com/watch?v={ident}",
                          thumbnail_url=f"https://i.ytimg.com/vi/{ident}/hqdefault.jpg")


class YouTubeProvider(GenericProvider):
    def fetch_metadata(self, ref, *, proxy=""):
        return MediaMetadata(**youtube.fetch_youtube_metadata(ref.source_id))

    def fetch_captions(self, ref, lang, *, proxy=""):
        bundle = youtube.retrieve(ref.source_id, lang)
        words = [word for s in bundle.sentences for word in s.words if word.timing_source != "estimated"]
        return bundle.raw_cues, words, bundle.language_code

    def download_audio(self, ref, dest_dir, job_id, *, proxy=""):
        output_stem(dest_dir, job_id)
        path, meta = asr.download_youtube_audio(youtube.extract_youtube_id(ref.source_id), job_id,
                                                 proxy=proxy, dest_dir=dest_dir)
        return path, MediaMetadata(**meta)
