import io
import math
from dataclasses import replace

import numpy as np
from PIL import Image, UnidentifiedImageError

from ..providers.base import (Capabilities, ImageBlock,
                              UnsupportedCapabilityError, VisionRequest)
from .budget import fit_budget, temporal_sample


def select_evidence_frames(images: tuple[ImageBlock, ...], limit: int,
                           duplicate_threshold: float = .01,
                           scene_threshold: float = .3) -> tuple[tuple[ImageBlock, ...], tuple[str, ...], int]:
    """Compare small pixel samples; prioritize sampled scene cuts, then time coverage."""
    kept, pixels, histograms = [], [], []
    for block in sorted(images, key=lambda b: b.timestamp):
        try:
            with Image.open(io.BytesIO(block.data)) as image:
                sample = np.asarray(image.convert("RGB").resize((32, 32)), dtype=np.float32) / 255
        except (OSError, ValueError, Image.DecompressionBombError):
            raise UnsupportedCapabilityError("Invalid frame during scene sampling") from None
        if pixels and float(np.abs(sample - pixels[-1]).mean()) <= duplicate_threshold:
            continue
        histogram = np.concatenate([np.histogram(sample[:, :, channel], bins=16, range=(0, 1))[0]
                                    for channel in range(3)]).astype(float)
        histogram /= histogram.sum()
        kept.append(block)
        pixels.append(sample)
        histograms.append(histogram)
    removed = len(images) - len(kept)
    warnings = [f"Đã bỏ {removed} frame trùng (near-duplicate sampled frames)."] if removed else []
    if not kept or limit == 1:
        selected = kept[:limit]
    elif len(kept) <= limit:
        selected = kept
    else:
        cuts = [(float(np.abs(histograms[i] - histograms[i - 1]).sum() / 2), i)
                for i in range(1, len(kept) - 1)]
        priority = [i for score, i in sorted(cuts, reverse=True) if score >= scene_threshold]
        indices = {0, len(kept) - 1}
        indices.update(priority[:min(max(0, limit - 2), limit // 2)])
        for position in range(1, limit - 1):
            if len(indices) == limit:
                break
            target = kept[0].timestamp + position * (kept[-1].timestamp - kept[0].timestamp) / (limit - 1)
            indices.add(min((i for i in range(len(kept)) if i not in indices),
                            key=lambda i: abs(kept[i].timestamp - target)))
        selected = [kept[i] for i in sorted(indices)]
    if len(selected) < len(kept):
        warnings.append(f"Scene/time sampling selected {len(selected)}/{len(kept)} distinct frames; viewing is sparse.")
    return tuple(selected), tuple(warnings), removed


def sample_indices(count: int, limit: int) -> list[int]:
    if count <= limit:
        return list(range(count))
    if limit == 1:
        return [0]
    return [round(i * (count - 1) / (limit - 1)) for i in range(limit)]


def normalize_image(block: ImageBlock, caps: Capabilities) -> ImageBlock:
    if not math.isfinite(block.timestamp) or block.timestamp < 0:
        raise UnsupportedCapabilityError("Image timestamp must be finite and nonnegative")
    if len(block.data) > 12 * 1024 * 1024:
        raise UnsupportedCapabilityError("Encoded image exceeds Vidsight 12 MiB limit")
    try:
        with Image.open(io.BytesIO(block.data)) as image:
            image.load()
            image.thumbnail((caps.max_image_side_px, caps.max_image_side_px))
            fmt = caps.image_formats[0]
            output = io.BytesIO()
            image.convert("RGB").save(output, format=fmt.upper())
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise UnsupportedCapabilityError("Invalid or oversized image") from None
    return ImageBlock(output.getvalue(), f"image/{fmt}", block.timestamp)


def prepare_request(request: VisionRequest, caps: Capabilities) -> tuple[VisionRequest, tuple[str, ...]]:
    if request.response_format and (request.response_format != "json_object" or not caps.supports_json_mode):
        raise UnsupportedCapabilityError("JSON mode is not enabled for this model")
    if request.max_tokens <= 0:
        raise UnsupportedCapabilityError("max_tokens must be positive")
    if not math.isfinite(request.max_tokens) or int(request.max_tokens) != request.max_tokens:
        raise UnsupportedCapabilityError("max_tokens must be an integer")
    if request.temperature is not None and not math.isfinite(request.temperature):
        raise UnsupportedCapabilityError("temperature must be finite")
    images = sorted((b for b in request.blocks if isinstance(b, ImageBlock)), key=lambda b: b.timestamp)
    if images and not caps.supports_images:
        raise UnsupportedCapabilityError("Model vision capability unknown/disabled; set LLM_SUPPORTS_IMAGES=true only after verification")
    warnings = []
    selected = temporal_sample(images, caps.max_images_per_request)
    normalized = {id(block): normalize_image(block, caps) for block in selected}
    if len(selected) < len(images):
        warnings.append(f"Sampled {len(selected)}/{len(images)} frames across the supplied time range.")
    blocks = tuple(normalized[id(b)] if isinstance(b, ImageBlock) else b for b in request.blocks
                   if not isinstance(b, ImageBlock) or id(b) in normalized)
    result = replace(request, blocks=blocks)
    result, budget_warnings = fit_budget(result, caps)
    if sum(len(b.data) for b in blocks if isinstance(b, ImageBlock)) > 12 * 1024 * 1024:
        raise UnsupportedCapabilityError("Image payload exceeds Vidsight 12 MiB budget; narrow range")
    return result, (*warnings, *budget_warnings)
