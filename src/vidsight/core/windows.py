"""Bounded map/reduce using one selected provider and original video timestamps."""
import math
from dataclasses import replace

from ..media.frames import prepare_request
from ..providers.base import Capabilities, ImageBlock, TextBlock, VisionProvider, VisionRequest, VisionResponse
from ..providers.transcription.base import TranscriptSegment


def analyze_windows(provider: VisionProvider, request: VisionRequest, caps: Capabilities,
                    segments: list[TranscriptSegment], frames: tuple[ImageBlock, ...],
                    start: float, end: float) -> tuple[VisionResponse, list[float], list[str], int]:
    windows = math.ceil((end - start) / 600)
    warnings = [f"Long video split into {windows} windows of at most 600s, plus one synthesis request; "
                f"up to {windows + 1} calls to the same provider may incur additional costs."]
    responses, summaries, submitted = [], [], set()
    for index in range(windows):
        left, right = start + index * 600, min(end, start + (index + 1) * 600)
        texts = tuple(TextBlock(f"[{s.start:.3f}–{s.end:.3f}s] {s.text}") for s in segments
                      if s.end > left and s.start < right)
        images = tuple(f for f in frames if left <= f.timestamp < right
                       or index == windows - 1 and f.timestamp == right)
        if not texts and not images:
            warnings.append(f"Window {left:.3f}–{right:.3f}s has no evidence and was skipped.")
            continue
        part = replace(request, user_text=f"Analyze window {left:.3f}–{right:.3f}s only. {request.user_text}",
                       blocks=(*texts, *images))
        part, reduced = prepare_request(part, caps)
        warnings.extend(reduced)
        submitted.update(b.timestamp for b in part.blocks if isinstance(b, ImageBlock))
        response = provider.generate(part)
        responses.append(response)
        warnings.extend(response.warnings)
        summaries.append(TextBlock(f"Window {left:.3f}–{right:.3f}s evidence summary: {response.text}"))
    synthesis = replace(request, user_text="Synthesize only these window summaries. Preserve original timestamps, "
                        "mention evidence gaps and answer the original question. " + request.user_text,
                        blocks=tuple(summaries))
    synthesis, reduced = prepare_request(synthesis, caps)
    warnings.extend(reduced)
    response = provider.generate(synthesis)
    responses.append(response)
    # Only aggregate counts actually returned by every call; never estimate missing usage.
    common = set.intersection(*(set(r.usage or {}) for r in responses))
    usage = {key: sum(r.usage[key] for r in responses) for key in common} or None
    response = replace(response, usage=usage, truncated=any(r.truncated for r in responses))
    if response.truncated:
        warnings.append("At least one window or synthesis response was truncated; analysis is incomplete.")
    return response, sorted(submitted), warnings, len(responses)
