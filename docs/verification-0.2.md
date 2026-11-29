# Vidsight 0.2 verification

All statuses below refer to commands actually run. Default tests block network
access and do not require API keys, model weights or a GPU. No provider smoke
test is implied by an offline test result.

## Milestone 1: release preparation (2026-11-29)

- PASS: Python 3.13.15, `uv sync --python 3.13`, using
  `UV_PROJECT_ENVIRONMENT=/tmp/vidsight-venv` because the workspace disk was slow.
- PASS: `uv run --no-sync pytest -q`: **103 passed**.
- PASS: `uv run --no-sync ruff check .`.
- PASS: `LLM_PROVIDER=none STT_PROVIDER=none uv run --no-sync vidsight
  --env-file /dev/null doctor`: offline validation, `network_checked=false` and
  `model_inference_tested=false`.
- PASS: GitHub release `v0.1.0` published at baseline
  `7cc2dffd017dbf378b243104f718d9cf1892cc64`.
- PASS: GitHub CI matrix on Python 3.11, 3.12 and 3.13, run `46277917541`.
- FAIL (first CI attempt): setup-uv's floating `v10` reference was unavailable.
  The workflow now pins the published action release tags.
- NOT TESTED: real AI smoke tests (not required for release metadata changes).

An early doctor attempt failed with `ModuleNotFoundError: cv2` while the original
workspace environment was still installing. The complete temporary environment
passed the checks above. No application behavior or MCP input was changed.

## Milestone 2: cache and range downloads (2026-11-29)

- PASS: `uv run --no-sync pytest -q`: **120 passed** (17 added cases).
- PASS: `uv run --no-sync ruff check .`.
- PASS: CLI `vidsight cache info` on a separate temporary cache.
- Offline coverage: hit/miss, TTL, LRU eviction, language-sensitive captions,
  corruption, disabled persistence, cache clear during an active session,
  symlink rejection, parallel fetches, exact 50% threshold, original frame
  timestamps and a second question without repeated network ingestion.
- FAIL: real YouTube ingestion smoke on `jNQXAC9IVRw` failed after **3.553 s**
  with sanitized `ProviderResponseError: YouTube download failed`.
- FIXED: YouTube exposed separate video/audio streams, so the original `best`
  selector had no compatible combined format. Added a <=480p split-stream option
  and verified format selection offline against real yt-dlp.
- PASS (second smoke): real 19-second video `jNQXAC9IVRw`, **9.537 s miss →
  0.003 s hit**, exactly **one media download** across two questions. Six subtitle
  segments were reused. This was `LLM_PROVIDER=none`, `source=raw-timeline`;
  no AI inference latency or AI answer is claimed.

Compatibility: all previous 103 tests still pass. MCP inputs are unchanged;
`diagnostics` has a default in `VideoResult`, and raw timeline results now also
explicitly include `submitted_frame_timestamps=[]`.
