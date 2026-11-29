"""CLI diagnostics are offline unless the user explicitly requests a probe."""
import argparse
import importlib.util
import io
import json
import shutil
import sys
from dataclasses import replace

from PIL import Image

from . import __version__
from .core.supervisor import BoundedAnalyzer
from .media.cache import CacheConfig, VideoCache
from .media.frames import prepare_request
from .providers.base import ImageBlock, ProviderError, VisionRequest
from .providers.config import load_environment, resolve_config
from .providers.registry import create_provider
from .providers.transcription.registry import resolve_stt


def doctor(env: dict[str, str], *, probe: bool = False) -> dict:
    config = resolve_config(env)
    stt = resolve_stt(env)
    diagnostics = list(config.diagnostics) if config else ["No valid provider; raw timeline mode"]
    if config and config.provider == "gguf" and importlib.util.find_spec("llama_cpp") is None:
        diagnostics.append("Missing GGUF optional dependency: uv sync --extra local")
    if stt.provider == "faster_whisper" and importlib.util.find_spec("faster_whisper") is None:
        diagnostics.append("Missing local STT dependency: uv sync --extra stt-local")
    output = {
        "validation": "offline-only", "network_checked": False,
        "provider": config.provider if config else None,
        "supports_images": config.capabilities.supports_images if config else False,
        "diagnostics": diagnostics,
        "stt": stt.provider, "ffmpeg_available": shutil.which("ffmpeg") is not None,
        "gguf_dependency_available": importlib.util.find_spec("llama_cpp") is not None,
        "stt_local_dependency_available": importlib.util.find_spec("faster_whisper") is not None,
        "model_inference_tested": False,
        "cache": {"directory": str(CacheConfig.from_env(env).directory),
                  "max_mb": CacheConfig.from_env(env).max_bytes // (1024 * 1024),
                  "ttl_days": CacheConfig.from_env(env).ttl_seconds / 86400},
    }
    if not probe:
        return output
    output["probe"] = {"status": "skipped", "request_accepted": False,
                       "expected_color_matched": None,
                       "limitation": "One synthetic pixel only; this does not certify general vision capability."}
    if config is None or not config.capabilities.supports_images:
        output["diagnostics"].append("Image probe requires a configured provider with LLM_SUPPORTS_IMAGES=true.")
        return output
    # Probe the image path without imposing the video analysis JSON schema.
    provider = create_provider(replace(config, json_mode=False))
    image = io.BytesIO()
    Image.new("RGB", (1, 1), (0, 255, 0)).save(image, format="PNG")
    request = VisionRequest(
        "Identify only the image's dominant color. Reply with one color word.",
        "What is the dominant color of this image?",
        (ImageBlock(image.getvalue(), "image/png", 0),), max_tokens=min(128, config.max_tokens))
    output["validation"] = "explicit-image-probe"
    try:
        request, _ = prepare_request(request, config.capabilities)
        output["network_checked"] = config.provider != "gguf"
        response = provider.generate(request)
        output["model_inference_tested"] = True
        matched = response.text.strip().lower().rstrip(".! ") == "green"
        output["probe"].update(status="pass" if matched and not response.truncated else "inconclusive",
                               request_accepted=True, expected_color_matched=matched,
                               truncated=response.truncated, usage=response.usage,
                               warnings=list(response.warnings))
    except ProviderError as exc:
        output["probe"].update(status="fail", error={"code": type(exc).__name__, "message": str(exc)})
    finally:
        provider.close()
    return output


def main() -> None:
    parser = argparse.ArgumentParser(prog="vidsight")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--env-file", default=".env")
    commands = parser.add_subparsers(dest="command", required=True)
    diagnostics = commands.add_parser("doctor", help="Validate offline; --probe explicitly tests one image")
    diagnostics.add_argument("--probe", action="store_true", help="Send a synthetic 1x1 image to the selected image-enabled model (may incur cost)")
    commands.add_parser("serve", help="Run the MCP server over stdio (stdout reserved for JSON-RPC)")
    cache = commands.add_parser("cache", help="Inspect or clear cached YouTube evidence")
    cache.add_argument("action", choices=("info", "clear"))
    analyze = commands.add_parser("analyze", help="Analyze a YouTube video")
    analyze.add_argument("url")
    analyze.add_argument("--question", default="Tóm tắt video với mốc thời gian.")
    analyze.add_argument("--start", type=float, default=0)
    analyze.add_argument("--end", type=float)
    analyze.add_argument("--require-vision", action="store_true")
    args = parser.parse_args()
    try:
        env = load_environment(args.env_file)
        if args.command == "serve":
            import anyio
            from .mcp_server import serve_stdio
            anyio.run(serve_stdio, env)
            return
        if args.command == "doctor":
            output = doctor(env, probe=args.probe)
        elif args.command == "cache":
            store = VideoCache(CacheConfig.from_env(env))
            output = store.info() if args.action == "info" else store.clear()
        else:
            output = BoundedAnalyzer(env).analyze(url=args.url, question=args.question,
                start=args.start, end=args.end, require_vision=args.require_vision)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        if args.command == "doctor" and output.get("probe", {}).get("status") == "fail":
            raise SystemExit(2)
    except ProviderError as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
    except TimeoutError:
        print("ProviderTimeoutError: Analysis exceeded the total time budget; narrow the range or check VIDSIGHT_ANALYZE_TIMEOUT_SEC.", file=sys.stderr)
        raise SystemExit(2) from None
    except Exception:
        print("InternalError: Command failed internally; run vidsight doctor and check installation.", file=sys.stderr)
        raise SystemExit(2) from None
