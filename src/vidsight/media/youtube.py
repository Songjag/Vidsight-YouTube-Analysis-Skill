"""Bounded YouTube ingestion. Downloads belong to the caller's temporary directory."""
import io
import math
import re
import subprocess
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import cv2
from PIL import Image
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError, download_range_func

from ..providers.base import ConfigurationError, ImageBlock, ProviderResponseError
from .cache import CachedMedia


def video_id(url: str) -> str:
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in {"https", "http"} or parsed.username or parsed.password or parsed.port:
            raise ValueError
        if parsed.hostname == "youtu.be":
            candidate = parsed.path.strip("/")
        elif parsed.hostname in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
            candidate = (parse_qs(parsed.query).get("v", [""])[0] if parsed.path == "/watch"
                         else parsed.path.split("/")[-1] if parsed.path.startswith(("/shorts/", "/embed/", "/live/")) else "")
        else:
            raise ValueError
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", candidate):
            raise ValueError
        return candidate
    except ValueError:
        raise ConfigurationError("Provide a valid single-video YouTube URL") from None


class QuietLogger:
    def debug(self, message):
        pass
    def warning(self, message):
        pass
    def error(self, message):
        pass


def download(url: str, directory: Path, max_duration: float = 3600) -> tuple[Path, float]:
    media = _download(url, directory, max_duration)
    return media.path, media.duration


def download_segment(url: str, directory: Path, start: float,
                     end: float | None = None) -> CachedMedia:
    return _download(url, directory, 3600, start, end)


def _download(url: str, directory: Path, max_duration: float, start: float = 0,
              end: float | None = None) -> CachedMedia:
    identifier = video_id(url)
    options = {"quiet": True, "no_warnings": True, "logger": QuietLogger(), "noplaylist": True,
               "socket_timeout": 30, "retries": 2, "fragment_retries": 2,
               "format": "best[height<=480]/bestvideo[height<=480]+bestaudio/best",
               "outtmpl": str(directory / "source.%(ext)s"),
               "max_filesize": 500_000_000}
    try:
        with YoutubeDL(options) as downloader:
            source = f"https://www.youtube.com/watch?v={identifier}"
            info = downloader.extract_info(source, download=False)
            duration = float(info.get("duration") or 0)
            if info.get("is_live") or not math.isfinite(duration) or not 0 < duration <= max_duration:
                raise ConfigurationError("Video must be finite and at most 3600 seconds")
            finish = duration if end is None else end
            if not math.isfinite(start) or not math.isfinite(finish) or not 0 <= start < finish <= duration:
                raise ConfigurationError("Requested time range is outside video duration")
            ranged = finish - start < duration * .5
            if ranged:
                # yt-dlp delegates range downloads to ffmpeg. Exact cuts make
                # the local media time zero correspond to the requested start.
                downloader.params["download_ranges"] = download_range_func(None, [(start, finish)])
                downloader.params["force_keyframes_at_cuts"] = True
            info = downloader.extract_info(source, download=True)
            requested = info.get("requested_downloads") or []
            path = Path(requested[0].get("filepath") or downloader.prepare_filename(info)) if requested else Path(downloader.prepare_filename(info))
            if not path.is_file():
                raise ProviderResponseError("YouTube download did not produce a media file")
            if not 0 < path.stat().st_size <= 500_000_000:
                raise ProviderResponseError("YouTube media exceeds the 500 MB limit or is empty")
            return CachedMedia(path, duration, start if ranged else 0, finish if ranged else None)
    except DownloadError:
        raise ProviderResponseError("YouTube download failed; check availability and yt-dlp installation") from None


def extract_frames(path: Path, start: float, end: float, count: int = 12) -> tuple[ImageBlock, ...]:
    # A server can have many CPU cores. Bound decoder threads per analysis to
    # avoid FFmpeg allocating hundreds of AV1 workers for a small frame sample.
    capture = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 1])
    result = []
    try:
        fps = capture.get(cv2.CAP_PROP_FPS)
        total = capture.get(cv2.CAP_PROP_FRAME_COUNT)
        if not capture.isOpened() or not math.isfinite(fps) or fps <= 0 or total <= 0:
            raise ProviderResponseError("Cannot decode video frames")
        first, last = int(start * fps), min(int(end * fps), int(total) - 1)
        if first > last or count < 1:
            raise ConfigurationError("Invalid frame sampling range")
        indices = sorted({round(first + i * (last - first) / max(1, count - 1)) for i in range(count)})
        for index in indices:
            capture.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, frame = capture.read()
            actual_index = index
            if not ok and index == last:
                # Some containers estimate frame_count from audio duration. A
                # bounded seek backwards finds an actual final video frame.
                for back in (1, 2, max(3, math.ceil(fps / 4)), max(4, math.ceil(fps / 2))):
                    actual_index = max(first, index - back)
                    capture.set(cv2.CAP_PROP_POS_FRAMES, actual_index)
                    ok, frame = capture.read()
                    if ok:
                        break
            if not ok:
                raise ProviderResponseError("A requested frame could not be decoded")
            image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            image.thumbnail((1024, 1024))
            out = io.BytesIO()
            image.save(out, "JPEG")
            timestamp = capture.get(cv2.CAP_PROP_POS_MSEC) / 1000
            if not math.isfinite(timestamp) or timestamp <= 0 and actual_index > 0:
                timestamp = actual_index / fps
            result.append(ImageBlock(out.getvalue(), "image/jpeg", timestamp))
    finally:
        capture.release()
    return tuple(result)


def extract_audio(path: Path, destination: Path, start: float, end: float) -> Path:
    try:
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", str(start), "-i", str(path),
                        "-t", str(end - start), "-vn", "-ar", "16000", "-ac", "1",
                        "-c:a", "pcm_s16le", str(destination)], check=True, capture_output=True, timeout=180)
    except (OSError, subprocess.SubprocessError):
        raise ProviderResponseError("Audio extraction failed; verify ffmpeg and audio track") from None
    return destination
