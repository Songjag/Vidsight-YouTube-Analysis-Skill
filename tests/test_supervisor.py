import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from vidsight.core import supervisor
from vidsight.media.cache import CacheConfig, CachedMedia, VideoCache
from vidsight.providers.base import ConfigurationError


def test_real_worker_reuses_cache_and_returns_original_contract(tmp_path):
    root = tmp_path / "cache"
    source = tmp_path / "source"
    source.write_bytes(b"mock media; no decoder needed in raw timeline mode")
    VideoCache(CacheConfig(root)).put_media("abcdefghijk", CachedMedia(source, 10))
    result = supervisor.BoundedAnalyzer({"LLM_PROVIDER": "none", "STT_PROVIDER": "none",
        "VIDSIGHT_CACHE_DIR": str(root)}).analyze(url="https://youtu.be/abcdefghijk")
    assert result["source"] == "raw-timeline" and result["diagnostics"]["cache"] == "hit"
    assert result["frame_timestamps"] == result["submitted_frame_timestamps"] == []
    assert result["warnings"] and result["analysis"] is None


def test_real_worker_preserves_safe_typed_errors():
    with pytest.raises(ConfigurationError) as caught:
        supervisor.BoundedAnalyzer({"LLM_PROVIDER": "none"}).analyze(url="file:///private-key")
    assert "private-key" not in str(caught.value)


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "private-key"])
def test_total_timeout_validation(value):
    with pytest.raises(ConfigurationError, match="VIDSIGHT_ANALYZE_TIMEOUT_SEC"):
        supervisor.BoundedAnalyzer({"VIDSIGHT_ANALYZE_TIMEOUT_SEC": value})


def test_auto_is_pinned_before_worker_creation():
    env = {"OPENAI_API_KEY": "key", "OPENAI_MODEL": "m", "OLLAMA_MODEL": "local",
           "OLLAMA_BASE_URL": "http://localhost:11434"}
    analyzer = supervisor.BoundedAnalyzer(env)
    env["LLM_PROVIDER"] = "ollama"
    assert analyzer._env["LLM_PROVIDER"] == "openai"


@pytest.mark.skipif(os.name != "posix", reason="POSIX process group assertion")
def test_total_timeout_kills_descendants_before_workspace_cleanup(tmp_path, monkeypatch):
    info = tmp_path / "process-info.json"
    bootstrap = tmp_path / "worker.py"
    bootstrap.write_text('''
import json, os, subprocess, sys, time
from pathlib import Path
json.load(sys.stdin)
directory = Path(os.environ["TMPDIR"])
(directory / "partial-media").write_text("partial")
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
Path(%r).write_text(json.dumps({"directory": str(directory), "child": child.pid}))
time.sleep(60)
''' % str(info))
    launch = subprocess.Popen
    def replacement(command, **kwargs):
        assert "private-key" not in " ".join(command)
        return launch([sys.executable, str(bootstrap)], **kwargs)
    monkeypatch.setattr(supervisor.subprocess, "Popen", replacement)
    with pytest.raises(TimeoutError):
        supervisor.BoundedAnalyzer({"VIDSIGHT_ANALYZE_TIMEOUT_SEC": "1",
                                    "LLM_API_KEY": "private-key"}).analyze(url="https://youtu.be/abcdefghijk")
    data = json.loads(info.read_text())
    assert not Path(data["directory"]).exists()
    # A terminated child may briefly remain a zombie until init reaps it.
    status = Path(f"/proc/{data['child']}/stat")
    assert not status.exists() or status.read_text().split()[2] == "Z"


def test_cache_lock_blocks_other_process_until_transaction_finishes(tmp_path):
    cache = VideoCache(CacheConfig(tmp_path / "cache"))
    ready, entered = tmp_path / "ready", tmp_path / "entered"
    script = '''
import sys
from pathlib import Path
from vidsight.media.cache import CacheConfig, VideoCache
Path(sys.argv[2]).touch()
with VideoCache(CacheConfig(Path(sys.argv[1])))._locked():
    Path(sys.argv[3]).touch()
'''
    with cache._locked():
        process = subprocess.Popen([sys.executable, "-c", script, str(cache.config.directory),
                                    str(ready), str(entered)])
        try:
            import time
            deadline = time.monotonic() + 10
            while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                time.sleep(.01)
            assert ready.exists() and not entered.exists()
        except BaseException:
            process.kill()
            process.wait()
            raise
    assert process.wait(timeout=10) == 0 and entered.exists()


def test_cli_total_timeout_is_sanitized_and_bounded(tmp_path):
    cache = VideoCache(CacheConfig(tmp_path / "cache"))
    env_file = tmp_path / "settings.env"
    env_file.write_text("LLM_PROVIDER=none\nSTT_PROVIDER=none\n"
                        "VIDSIGHT_ANALYZE_TIMEOUT_SEC=1\n"
                        f"VIDSIGHT_CACHE_DIR={cache.config.directory}\n")
    # The worker blocks on this OS lock without contacting YouTube.
    with cache._locked():
        result = subprocess.run([sys.executable, "-m", "vidsight", "--env-file", str(env_file),
            "analyze", "https://youtu.be/abcdefghijk", "--question", "private-question"],
            capture_output=True, text=True, timeout=15,
            env={**os.environ, "LLM_PROVIDER": "none", "STT_PROVIDER": "none"})
    assert result.returncode == 2 and not result.stdout
    assert "ProviderTimeoutError" in result.stderr and "private-question" not in result.stderr
