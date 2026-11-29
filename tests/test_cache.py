import json
import threading
from dataclasses import replace

import pytest

from vidsight.cli import doctor
from vidsight.core import orchestrator
from vidsight.media import youtube
from vidsight.media.cache import CacheConfig, CachedMedia, VideoCache
from vidsight.mcp_server import VideoResult
from vidsight.providers.base import ConfigurationError, ProviderResponseError, VisionResponse
from vidsight.providers.transcription.base import TranscriptSegment

ID = "abcdefghijk"
URL = f"https://youtu.be/{ID}"


def media(tmp_path, content=b"media", duration=100):
    source = tmp_path / "source.mp4"
    source.write_bytes(content)
    return CachedMedia(source, duration)


def test_hit_miss_ttl_and_independent_copy(tmp_path):
    now = [100.0]
    cache = VideoCache(CacheConfig(tmp_path / "cache", ttl_seconds=10), clock=lambda: now[0])
    output = tmp_path / "output"
    output.mkdir()
    assert cache.get_media(ID, output) is None
    cache.put_media(ID, media(tmp_path))
    cached = cache.get_media(ID, output)
    assert cached.duration == 100 and cached.offset == 0 and cached.path.read_bytes() == b"media"
    assert cache.info()["videos"] == 1
    cache.clear()
    assert cached.path.read_bytes() == b"media"  # In-flight sessions survive cache clear.
    cache.put_media(ID, media(tmp_path))
    now[0] = 111
    assert cache.get_media(ID, output) is None
    assert cache.info()["videos"] == 0


def test_lru_size_limit(tmp_path):
    now = [100.0]
    config = CacheConfig(tmp_path / "cache", max_bytes=2400)
    cache = VideoCache(config, clock=lambda: now[0])
    output = tmp_path / "out"
    output.mkdir()
    for index, identifier in enumerate((ID, "lmnopqrstuv")):
        now[0] = 100 + index
        cache.put_media(identifier, media(tmp_path, b"x" * 900))
    now[0] = 103
    assert cache.get_media(ID, output)
    now[0] = 104
    cache.put_media("zyxwvutsrqp", media(tmp_path, b"x" * 900))
    assert cache.info()["size_bytes"] <= 2400
    assert cache.get_media("lmnopqrstuv", output) is None
    assert cache.get_media(ID, output)


def test_subtitles_cache_language_and_corruption(tmp_path):
    cache = VideoCache(CacheConfig(tmp_path / "cache"))
    segments = [TranscriptSegment(1, 2, "hello", "en")]
    cache.put_subtitles(ID, ("vi", "en"), segments)
    assert cache.get_subtitles(ID, ("vi", "en")) == segments
    assert cache.get_subtitles(ID, ("en",)) is None
    path = tmp_path / "cache" / ID / "subtitles.json"
    data = json.loads(path.read_text())
    data["segments"][0]["start"] = -1
    path.write_text(json.dumps(data))
    assert cache.get_subtitles(ID, ("vi", "en")) is None
    path.write_text("broken")
    assert cache.get_subtitles(ID, ("vi", "en")) is None


def test_range_cache_does_not_replace_full_video(tmp_path):
    cache = VideoCache(CacheConfig(tmp_path / "cache"))
    output = tmp_path / "out"
    output.mkdir()
    part = replace(media(tmp_path), offset=20, range_end=30)
    cache.put_media(ID, part, 20, 30)
    assert cache.get_media(ID, output) is None
    assert cache.get_media(ID, output, 0, 10) is None
    cached = cache.get_media(ID, output, 20, 30)
    assert cached.offset == 20 and cached.range_end == 30
    cache.put_media(ID, replace(part, offset=0, range_end=None))
    assert cache.get_media(ID, output, 50, 90).offset == 0


def test_disabled_cache_and_validation(tmp_path):
    cache = VideoCache(CacheConfig(tmp_path / "cache", max_bytes=0))
    cache.put_media(ID, media(tmp_path))
    cache.put_subtitles(ID, ("en",), [])
    assert not cache.config.directory.exists()
    assert cache.get_media(ID, tmp_path) is None
    assert cache.get_subtitles(ID, ("en",)) is None
    for env in ({"VIDSIGHT_CACHE_MAX_MB": "-1"}, {"VIDSIGHT_CACHE_TTL_DAYS": "0"}):
        with pytest.raises(ConfigurationError):
            CacheConfig.from_env(env)
    assert doctor({})["cache"]["max_mb"] == 2048


def test_cache_symlinks_and_clear_preserve_unrelated_files(tmp_path):
    root = tmp_path / "cache"
    root.mkdir()
    other = root / "user.txt"
    other.write_text("keep")
    cache = VideoCache(CacheConfig(root))
    with pytest.raises(ConfigurationError):
        cache.put_media("../outside", media(tmp_path))
    link = tmp_path / "linked-cache"
    link.symlink_to(root, target_is_directory=True)
    with pytest.raises(ConfigurationError):
        VideoCache(CacheConfig(link)).clear()
    cache.clear()
    assert other.read_text() == "keep"


def test_second_question_does_not_download_or_fetch_subtitles(tmp_path, monkeypatch):
    calls = []
    def download(url, directory):
        calls.append("media")
        path = directory / "source.mp4"
        path.write_bytes(b"media")
        return path, 100
    def subtitles(identifier, **kwargs):
        calls.append("subtitles")
        return [TranscriptSegment(1, 2, "evidence")]
    class Fake:
        def generate(self, request):
            return VisionResponse("answer", "ollama", "m")
        def close(self):
            pass
    monkeypatch.setattr(youtube, "download", download)
    monkeypatch.setattr(orchestrator, "fetch_subtitles", subtitles)
    monkeypatch.setattr(orchestrator, "create_provider", lambda _: Fake())
    analyzer = orchestrator.VideoAnalyzer({"LLM_PROVIDER": "ollama", "LLM_MODEL": "m",
                                           "VIDSIGHT_CACHE_DIR": str(tmp_path / "cache")})
    first = analyzer.analyze(URL, "first?")
    second = analyzer.analyze(URL, "second?")
    assert calls == ["media", "subtitles"] or calls == ["subtitles", "media"]
    assert first["diagnostics"]["cache"] == "miss"
    assert second["diagnostics"]["cache"] == second["diagnostics"]["subtitles_cache"] == "hit"
    assert second["diagnostics"]["download_range"] is False
    assert second["source"] == "transcript-only"
    assert VideoResult.model_validate(second).analysis.text == "answer"


def test_fetches_are_parallel(monkeypatch):
    barrier = threading.Barrier(2, timeout=3)
    def subtitles(identifier, **kwargs):
        barrier.wait()
        return []
    def download(url, directory):
        barrier.wait()
        return directory / "fake.mp4", 100
    monkeypatch.setattr(orchestrator, "fetch_subtitles", subtitles)
    monkeypatch.setattr(youtube, "download", download)
    assert orchestrator.VideoAnalyzer({}).analyze(URL)["source"] == "raw-timeline"


@pytest.mark.parametrize("start,end,ranged", [(10, 20, True), (0, 49, True), (0, 50, False), (0, 100, False), (80, None, True)])
def test_ytdlp_download_ranges(tmp_path, monkeypatch, start, end, ranged):
    downloads = []
    path = tmp_path / "source.mp4"
    class FakeDL:
        def __init__(self, options):
            self.params = options
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def extract_info(self, url, download):
            if download:
                downloads.append(dict(self.params))
                path.write_bytes(b"media")
            return {"duration": 100}
        def prepare_filename(self, info):
            return str(path)
    monkeypatch.setattr(youtube, "YoutubeDL", FakeDL)
    result = youtube.download_segment(URL, tmp_path, start, end)
    assert result.offset == (start if ranged else 0)
    assert ("download_ranges" in downloads[0]) is ranged
    if ranged:
        assert list(downloads[0]["download_ranges"]({}, None)) == [
            {"start_time": start, "end_time": 100 if end is None else end}]
        assert downloads[0]["force_keyframes_at_cuts"] is True


def test_ranged_frames_keep_original_timestamps(tmp_path, monkeypatch):
    from test_http import image_block
    monkeypatch.setattr(orchestrator, "fetch_subtitles", lambda _, **kw: [])
    monkeypatch.setattr(youtube, "download_segment", lambda *args: CachedMedia(tmp_path / "fake", 100, 20, 30))
    def frames(path, start, end, count):
        assert (start, end) == (0, 10)
        return (image_block(0), image_block(9))
    monkeypatch.setattr(youtube, "extract_frames", frames)
    class Fake:
        def generate(self, request):
            assert [b.timestamp for b in request.blocks] == [20]
            return VisionResponse("answer", "ollama", "m")
        def close(self):
            pass
    monkeypatch.setattr(orchestrator, "create_provider", lambda _: Fake())
    env = {"LLM_PROVIDER": "ollama", "LLM_MODEL": "m", "LLM_SUPPORTS_IMAGES": "true"}
    result = orchestrator.VideoAnalyzer(env).analyze(URL, start=20, end=30)
    assert result["frame_timestamps"] == [20, 29]
    assert result["submitted_frame_timestamps"] == [20]  # Identical images are intentionally deduplicated.


def test_subtitle_failure_is_not_cached(monkeypatch):
    analyzer = orchestrator.VideoAnalyzer({})
    def unavailable(identifier, **kwargs):
        raise ProviderResponseError("unavailable")
    monkeypatch.setattr(orchestrator, "fetch_subtitles", unavailable)
    assert analyzer._subtitles(ID)[1] == "miss"
    assert analyzer.cache.get_subtitles(ID, ("vi", "en")) is None
