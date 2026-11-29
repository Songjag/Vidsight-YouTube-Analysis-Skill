import pytest
from yt_dlp import YoutubeDL

FORMAT = "best[height<=480]/bestvideo[height<=480]+bestaudio/best"


@pytest.mark.parametrize("combined,expected", [(False, "480+audio"), (True, "combined")])
def test_split_audio_video_selection_without_network(combined, expected):
    formats = [
        {"format_id": "audio", "url": "https://example.test/a.m4a", "ext": "m4a",
         "vcodec": "none", "acodec": "aac"},
        {"format_id": "480", "url": "https://example.test/v.mp4", "ext": "mp4",
         "vcodec": "h264", "acodec": "none", "height": 480},
        {"format_id": "1080", "url": "https://example.test/hd.mp4", "ext": "mp4",
         "vcodec": "h264", "acodec": "none", "height": 1080},
    ]
    if combined:
        formats.append({"format_id": "combined", "url": "https://example.test/both.mp4",
                        "ext": "mp4", "vcodec": "h264", "acodec": "aac", "height": 360})
    with YoutubeDL({"quiet": True, "no_warnings": True, "format": FORMAT}) as downloader:
        result = downloader.process_ie_result({"id": "abcdefghijk", "title": "fixture",
                                               "formats": formats}, download=False)
    assert result["format_id"] == expected
    assert result["height"] <= 480
