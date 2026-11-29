import io
from pathlib import Path

import pytest
import numpy as np
from PIL import Image

from vidsight.core import orchestrator
from vidsight.media.cache import CachedMedia
from vidsight.media.frames import select_evidence_frames
from vidsight.providers.base import ConfigurationError, ImageBlock, ProviderResponseError, VisionResponse
from vidsight.providers.transcription.base import TranscriptSegment
from vidsight.providers.transcription.chunks import trim_overlap
from vidsight.providers.transcription.registry import resolve_stt

URL = "https://youtu.be/abcdefghijk"


def frame(timestamp, color):
    output = io.BytesIO()
    Image.new("RGB", (48, 24), (color, color, color)).save(output, "PNG")
    return ImageBlock(output.getvalue(), "image/png", timestamp)


def test_frame_duplicates_and_timestamps():
    images = tuple(frame(t, value) for t, value in enumerate((0, 0, 100, 100, 250)))
    selected, warnings, count = select_evidence_frames(images, 12)
    assert [b.timestamp for b in selected] == [0, 2, 4]
    assert count == 2 and "2 frame trùng" in warnings[0]
    assert select_evidence_frames((), 12) == ((), (), 0)


def test_near_duplicate_threshold_is_configurable():
    images = (frame(0, 100), frame(1, 101), frame(2, 200))
    assert select_evidence_frames(images, 12, .01)[2] == 1
    assert select_evidence_frames(images, 12, 0)[2] == 0


@pytest.mark.parametrize("limit", [1, 2, 4, 12])
def test_scene_priority_and_hard_image_limit(limit):
    images = tuple(frame(t, value) for t, value in enumerate((0, 10, 20, 30, 40, 230, 240, 245)))
    selected, warnings, _ = select_evidence_frames(images, limit, 0, .3)
    times = [b.timestamp for b in selected]
    assert len(times) <= limit and times == sorted(times) and times[0] == 0
    if limit >= 2:
        assert times[-1] == 7
    if limit == 4:
        assert 5 in times  # First candidate after the large scene change.
        assert warnings


@pytest.mark.parametrize("name,value", [("VIDSIGHT_FRAME_DEDUP_THRESHOLD", "1.1"),
                                       ("VIDSIGHT_SCENE_THRESHOLD", "-1")])
def test_frame_threshold_validation(name, value):
    with pytest.raises(ConfigurationError):
        orchestrator.VideoAnalyzer({name: value})


def configure_long_video(monkeypatch, *, duration=1800):
    segments = [TranscriptSegment(i, i + 20, "evidence " * 28) for i in range(0, duration, 30)]
    monkeypatch.setattr(orchestrator, "fetch_subtitles", lambda _, **kw: segments)
    monkeypatch.setattr(orchestrator.youtube, "download", lambda url, directory: (Path(directory) / "fake.mp4", duration))
    monkeypatch.setattr(orchestrator.youtube, "download_segment",
                        lambda *args: CachedMedia(Path("fake"), duration))
    return segments


def test_long_video_maps_each_window_then_reduces_with_same_provider(monkeypatch):
    configure_long_video(monkeypatch)
    calls, creations, closed = [], [], []
    class Fake:
        def generate(self, request):
            calls.append(request)
            return VisionResponse("window answer", "ollama", "m",
                                  {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15})
        def close(self):
            closed.append(True)
    def create(config):
        creations.append(config.provider)
        return Fake()
    monkeypatch.setattr(orchestrator, "create_provider", create)
    result = orchestrator.VideoAnalyzer({"LLM_PROVIDER": "ollama", "LLM_MODEL": "m"}).analyze(URL)
    assert len(calls) == 4 and creations == ["ollama"] and closed == [True]
    for request, (left, right) in zip(calls[:3], ((0, 600), (600, 1200), (1200, 1800))):
        assert f"{left:.3f}–{right:.3f}s only" in request.user_text
    assert "Synthesize" in calls[-1].user_text
    assert result["analysis"]["usage"] == {"input_tokens": 40, "output_tokens": 20, "total_tokens": 60}
    assert result["diagnostics"]["analysis_calls"] == 4
    assert any("3 windows" in warning for warning in result["warnings"])
    assert not any("reduced transcript" in warning for warning in result["warnings"])


def test_short_question_range_does_not_use_map_reduce(monkeypatch):
    configure_long_video(monkeypatch)
    calls = []
    class Fake:
        def generate(self, request):
            calls.append(request)
            return VisionResponse("answer", "ollama", "m")
        def close(self):
            pass
    monkeypatch.setattr(orchestrator, "create_provider", lambda _: Fake())
    result = orchestrator.VideoAnalyzer({"LLM_PROVIDER": "ollama", "LLM_MODEL": "m"}).analyze(URL, start=30, end=60)
    assert len(calls) == 1 and result["diagnostics"]["analysis_calls"] == 1
    assert not any("windows" in warning for warning in result["warnings"])


def test_failed_map_request_does_not_switch_provider(monkeypatch):
    configure_long_video(monkeypatch)
    calls, closed = [], []
    class Broken:
        def generate(self, request):
            calls.append(request)
            raise ProviderResponseError("safe failure")
        def close(self):
            closed.append(True)
    monkeypatch.setattr(orchestrator, "create_provider", lambda _: Broken())
    with pytest.raises(ProviderResponseError):
        orchestrator.VideoAnalyzer({"LLM_PROVIDER": "ollama", "LLM_MODEL": "m"}).analyze(URL)
    assert len(calls) == 1 and closed == [True]


def test_subtitle_language_priority_reaches_fetcher(monkeypatch):
    seen = []
    def subtitles(identifier, languages):
        seen.append(languages)
        return [TranscriptSegment(0, 1, "bonjour", "fr")]
    monkeypatch.setattr(orchestrator, "fetch_subtitles", subtitles)
    analyzer = orchestrator.VideoAnalyzer({"STT_LANGUAGES": "fr,en,vi"})
    assert analyzer._subtitles("abcdefghijk")[0][0].language == "fr"
    assert seen == [("fr", "en", "vi")]
    assert resolve_stt({}).languages == ("vi", "en")
    with pytest.raises(ConfigurationError):
        resolve_stt({"STT_LANGUAGES": "en,,vi"})


@pytest.mark.parametrize("old,new,expected", [
    ("hello world", "world again", "again"),
    ("hello WORLD!", "world again", "again"),
    ("hello world", "hello world", None),
    ("a long boundary phrase", "boundary phrase next words", "next words"),
    ("hello world", "different words", "different words"),
])
def test_stt_suffix_prefix_overlap(old, new, expected):
    result = trim_overlap([TranscriptSegment(0, 3, old)], TranscriptSegment(2, 4, new))
    assert (result.text if result else None) == expected
    if result and expected != new:
        assert result.start == 3


def test_repeated_words_at_distinct_times_are_kept():
    segment = TranscriptSegment(5, 6, "world again")
    assert trim_overlap([TranscriptSegment(0, 3, "hello world")], segment) == segment


def test_estimated_container_frame_count_uses_real_final_frame(monkeypatch):
    from vidsight.media import youtube
    cv2 = youtube.cv2
    class Capture:
        position = 0
        def __init__(self, path, backend, params):
            assert params == [cv2.CAP_PROP_N_THREADS, 1]
        def isOpened(self):
            return True
        def get(self, key):
            return {cv2.CAP_PROP_FPS: 10, cv2.CAP_PROP_FRAME_COUNT: 101,
                    cv2.CAP_PROP_POS_MSEC: self.position * 100}[key]
        def set(self, key, value):
            self.position = value
        def read(self):
            return (False, None) if self.position >= 100 else (True, np.zeros((2, 2, 3), dtype=np.uint8))
        def release(self):
            pass
    monkeypatch.setattr(cv2, "VideoCapture", Capture)
    frames = youtube.extract_frames(Path("fake"), 0, 10.1, 3)
    assert [f.timestamp for f in frames] == [0, 5, 9.9]
