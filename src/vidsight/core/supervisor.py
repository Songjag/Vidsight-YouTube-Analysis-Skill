"""Bound CLI/MCP analysis in an owned process tree and temporary workspace."""
import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Mapping

from ..providers import base
from ..providers.config import number
from .orchestrator import VideoAnalyzer


ERRORS = {name: getattr(base, name) for name in (
    "ConfigurationError", "UnsupportedCapabilityError", "AuthenticationError", "RateLimitError",
    "ProviderTimeoutError", "ProviderResponseError")}


def _stop_tree(process: subprocess.Popen) -> None:
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    elif process.poll() is None:
        # taskkill /T also terminates ffmpeg and other worker descendants.
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
        if process.poll() is None:
            process.kill()
    process.communicate()


class BoundedAnalyzer:
    """Public command boundary; never abandon running inference in a worker thread.

    VideoAnalyzer remains the synchronous, directly injectable pipeline. CLI/MCP
    supervise it in a process so native inference and child ffmpeg processes can
    be stopped as well as HTTP calls. No secrets are passed on the command line.
    """

    def __init__(self, env: Mapping[str, str]):
        self.timeout = number(env, "VIDSIGHT_ANALYZE_TIMEOUT_SEC", 900, .01)
        selected = VideoAnalyzer(env)  # Validate offline and resolve auto only once.
        self._env = {**env, "LLM_PROVIDER": selected.config.provider if selected.config else "none",
                     "STT_PROVIDER": selected.stt_config.provider}

    def analyze(self, **arguments) -> dict:
        with TemporaryDirectory(prefix="vidsight-job-") as directory:
            payload = json.dumps({"env": self._env, "arguments": arguments}, allow_nan=False)
            child_env = {**os.environ, "TMPDIR": directory, "TEMP": directory, "TMP": directory}
            try:
                process = subprocess.Popen([sys.executable, "-m", "vidsight.worker"],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    text=True, encoding="utf-8", env=child_env, start_new_session=os.name == "posix")
            except OSError:
                raise RuntimeError("Unable to start video analysis worker; check installation") from None
            try:
                output, _ = process.communicate(payload, timeout=self.timeout)
            except subprocess.TimeoutExpired:
                _stop_tree(process)
                raise TimeoutError("Video analysis exceeded VIDSIGHT_ANALYZE_TIMEOUT_SEC") from None
            except BaseException:
                _stop_tree(process)
                raise
            # A successful worker must have closed any decoder/download children.
            # Also reap descendants left by a crashed worker before deleting files.
            _stop_tree(process)
            try:
                result = json.loads(output)
                if "error" in result:
                    error = result["error"]
                    if error["code"] == "TimeoutError":
                        raise TimeoutError("Video analysis timed out")
                    if error["code"] in ERRORS:
                        raise ERRORS[error["code"]](error["message"])
                    raise RuntimeError("Video analysis failed internally; run vidsight doctor")
                if process.returncode or not isinstance(result["result"], dict):
                    raise ValueError
                return result["result"]
            except (ValueError, KeyError, TypeError):
                raise RuntimeError("Video analysis worker returned an invalid result; run vidsight doctor") from None


def worker_main() -> None:
    """Internal JSON pipe, separate from the MCP stdout protocol."""
    from contextlib import redirect_stdout
    import tempfile

    output = sys.stdout
    # Every temporary pipeline/SDK file belongs to the parent's owned directory.
    tempfile.tempdir = str(Path(os.environ["TMPDIR"]))
    try:
        with redirect_stdout(sys.stderr):
            request = json.load(sys.stdin)
            result = VideoAnalyzer(request["env"]).analyze(**request["arguments"])
            data = {"result": result}
            encoded = json.dumps(data, ensure_ascii=False, allow_nan=False)
    except base.ProviderError as exc:
        encoded = json.dumps({"error": {"code": type(exc).__name__, "message": str(exc)}})
    except TimeoutError:
        encoded = json.dumps({"error": {"code": "TimeoutError", "message": "Video analysis timed out"}})
    except Exception:
        encoded = json.dumps({"error": {"code": "InternalError", "message": "Video analysis failed internally"}})
    output.write(encoded)
    output.flush()
