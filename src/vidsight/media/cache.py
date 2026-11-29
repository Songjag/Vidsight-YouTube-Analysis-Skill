"""Bounded, atomic cache of public YouTube evidence; never cache AI responses."""
import json
import math
import os
import re
import shutil
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock
from typing import Callable, Mapping

from ..providers.base import ConfigurationError, ProviderResponseError
from ..providers.config import integer, number
from ..providers.transcription.base import TranscriptSegment, normalize

_LOCK = RLock()
_IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{11}")


@dataclass(frozen=True)
class CacheConfig:
    directory: Path
    max_bytes: int = 2048 * 1024 * 1024
    ttl_seconds: float = 7 * 86400

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "CacheConfig":
        return cls(Path(env.get("VIDSIGHT_CACHE_DIR") or "~/.cache/vidsight").expanduser(),
                   integer(env, "VIDSIGHT_CACHE_MAX_MB", 2048) * 1024 * 1024,
                   number(env, "VIDSIGHT_CACHE_TTL_DAYS", 7, 0.000001) * 86400)


@dataclass(frozen=True)
class CachedMedia:
    path: Path
    duration: float
    offset: float = 0
    range_end: float | None = None


class VideoCache:
    def __init__(self, config: CacheConfig, *, clock: Callable[[], float] = time.time):
        self.config, self.clock = config, clock
        self._lock_depth = 0

    @contextmanager
    def _locked(self):
        # CLI commands and supervised MCP jobs use different processes. Keep
        # media + metadata updates atomic with respect to readers/clear/prune.
        with _LOCK:
            if self._lock_depth:
                yield
                return
            root = self.config.directory
            if root.is_symlink():
                raise ConfigurationError("Cache directories must not be symbolic links")
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            lock_path = root / ".lock"
            if lock_path.is_symlink():
                raise ConfigurationError("Cache lock must not be a symbolic link")
            descriptor = os.open(lock_path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
            try:
                if os.name == "posix":
                    import fcntl
                    fcntl.flock(descriptor, fcntl.LOCK_EX)
                else:
                    import msvcrt
                    if not os.fstat(descriptor).st_size:
                        os.write(descriptor, b"0")
                    os.lseek(descriptor, 0, os.SEEK_SET)
                    msvcrt.locking(descriptor, msvcrt.LK_LOCK, 1)
                self._lock_depth += 1
                try:
                    yield
                finally:
                    self._lock_depth -= 1
            finally:
                # Closing the descriptor releases the OS lock, including on kill.
                os.close(descriptor)

    def _entry(self, identifier: str) -> Path:
        if not _IDENTIFIER.fullmatch(identifier):
            raise ConfigurationError("Cache requires a valid YouTube video ID")
        entry = self.config.directory / identifier
        if entry.is_symlink() or self.config.directory.is_symlink():
            raise ConfigurationError("Cache directories must not be symbolic links")
        return entry

    def _read(self, path: Path) -> dict | None:
        try:
            if path.is_symlink():
                return None
            data = json.loads(path.read_text())
            age = self.clock() - float(data["downloaded_at"])
            return data if isinstance(data, dict) and 0 <= age < self.config.ttl_seconds else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _write(self, path: Path, data: dict) -> None:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as output:
            temporary = Path(output.name)
            try:
                json.dump({**data, "downloaded_at": self.clock()}, output)
                output.close()
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        self._touch(path.parent)

    def _touch(self, entry: Path) -> None:
        marker = entry / ".access"
        marker.touch(mode=0o600)
        os.utime(marker, (self.clock(), self.clock()))

    @staticmethod
    def _range_key(start: float, end: float | None) -> str:
        if start == 0 and end is None:
            return "full"
        finish = float(end).hex() if end is not None else "end"
        return f"range-{float(start).hex()}-{finish}"

    def get_media(self, identifier: str, directory: Path, start: float = 0,
                  end: float | None = None) -> CachedMedia | None:
        if not self.config.max_bytes:
            return None
        with self._locked():
            entry = self._entry(identifier)
            for key in dict.fromkeys(("full", self._range_key(start, end))):
                data = self._read(entry / f"{key}.json")
                source = entry / f"{key}.media"
                if data is None or not source.is_file() or source.is_symlink():
                    continue
                try:
                    duration, offset = float(data["duration"]), float(data["offset"])
                    size = source.stat().st_size
                    if not (math.isfinite(duration) and 0 < duration <= 3600
                            and math.isfinite(offset) and 0 <= offset < duration
                            and 0 < size <= 500_000_000 and size == data["size"]):
                        continue
                except (KeyError, ValueError, TypeError, OSError):
                    continue
                destination = directory / "cached.media"
                shutil.copyfile(source, destination)
                self._touch(entry)
                return CachedMedia(destination, duration, offset, data.get("range_end"))
        return None

    def put_media(self, identifier: str, media: CachedMedia, start: float = 0,
                  end: float | None = None) -> None:
        if not self.config.max_bytes or not media.path.is_file():
            return
        size = media.path.stat().st_size
        if not 0 < size <= min(500_000_000, self.config.max_bytes):
            return
        with self._locked():
            entry = self._entry(identifier)
            key = self._range_key(start, end) if media.range_end is not None else "full"
            entry.mkdir(mode=0o700, parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=entry, delete=False) as output:
                temporary = Path(output.name)
            try:
                shutil.copyfile(media.path, temporary)
                temporary.replace(entry / f"{key}.media")
                self._write(entry / f"{key}.json", {"duration": media.duration,
                            "offset": media.offset, "range_end": media.range_end, "size": size})
            finally:
                temporary.unlink(missing_ok=True)
            self.prune()

    def get_subtitles(self, identifier: str, languages: tuple[str, ...]) -> list[TranscriptSegment] | None:
        if not self.config.max_bytes:
            return None
        with self._locked():
            entry = self._entry(identifier)
            data = self._read(entry / "subtitles.json")
            if data is None or data.get("languages") != list(languages):
                return None
            try:
                rows = data["segments"]
                segments = [s for row in rows for s in normalize([row], row.get("language"))]
            except (KeyError, TypeError, AttributeError, ProviderResponseError):
                return None
            self._touch(entry)
            return segments

    def put_subtitles(self, identifier: str, languages: tuple[str, ...],
                      segments: list[TranscriptSegment]) -> None:
        if not self.config.max_bytes:
            return
        with self._locked():
            self._write(self._entry(identifier) / "subtitles.json",
                        {"languages": languages, "segments": [asdict(s) for s in segments]})
            self.prune()

    def _entries(self) -> list[Path]:
        root = self.config.directory
        if root.is_symlink():
            raise ConfigurationError("Cache directories must not be symbolic links")
        return [p for p in root.iterdir() if _IDENTIFIER.fullmatch(p.name)
                and p.is_dir() and not p.is_symlink()] if root.is_dir() else []

    @staticmethod
    def _size(entry: Path) -> int:
        return sum(p.stat().st_size for p in entry.iterdir() if p.is_file() and not p.is_symlink())

    def prune(self) -> None:
        with self._locked():
            entries = self._entries()
            for entry in entries:
                if not any(self._read(p) is not None for p in entry.glob("*.json")):
                    shutil.rmtree(entry)
            entries = self._entries()
            entries.sort(key=lambda p: (p / ".access").stat().st_mtime if (p / ".access").exists() else 0)
            sizes = {p: self._size(p) for p in entries}
            total = sum(sizes.values())
            for entry in entries:
                if total <= self.config.max_bytes:
                    break
                shutil.rmtree(entry)
                total -= sizes[entry]

    def info(self) -> dict:
        with self._locked():
            self.prune()
            entries = self._entries()
            return {"directory": str(self.config.directory), "videos": len(entries),
                    "size_bytes": sum(self._size(p) for p in entries),
                    "max_bytes": self.config.max_bytes, "ttl_days": self.config.ttl_seconds / 86400}

    def clear(self) -> dict:
        with self._locked():
            entries = self._entries()
            size = sum(self._size(p) for p in entries)
            for entry in entries:
                shutil.rmtree(entry)
            return {"removed_videos": len(entries), "removed_bytes": size}
