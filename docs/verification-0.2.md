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

## Milestone 3: evidence selection (2026-11-29)

- PASS: `uv run --no-sync pytest -q`: **139 passed** (19 added cases).
- PASS: `uv run --no-sync ruff check .`.
- PASS: milestone 2 GitHub CI matrix, run `46279685145`.
- Offline coverage: exact/near duplicate frames, threshold configuration, scene
  priority, first/last frames, limits 1/2/4/12, subtitle language order, partial
  overlap cleanup and retaining repetition at distinct timestamps.
- PASS: a mocked 1800-second video produces three map calls and one synthesis,
  exactly one provider creation/close, and aggregates only returned usage.
  Short-range requests stay single-call; a failed map request stops immediately.
- FAIL: prerequisite real vision probe against the configured OpenAI-compatible
  gateway returned HTTP 400 after 1.206 s; no provider fallback was attempted.
- FAIL (first media attempt): an estimated AV1 container frame count caused the
  final seek to miss a real video frame. Bounded decoder threads and a bounded
  backward seek fix this; an offline regression test covers the estimate error.
- PASS (second media smoke): video `nykOeWgQcHM`, **2586 seconds**, **887 subtitle
  segments**, **240 candidate frames**, **42 near duplicates removed**, **12
  distinct frames selected**, elapsed **27.115 s**. Provider disabled; no AI
  answer is claimed for this media test.
- NOT TESTED: real AI map/reduce, pending a successful gateway request.

Compatibility: existing tests are preserved. Subtitle fakes now accept the
existing adapter's `languages` keyword; identical-frame assertions account for
intentional deduplication. MCP input names and source/timestamp fields are kept.

## Milestone 4: provider depth (2026-11-30)

- PASS: `uv run --no-sync pytest -q`: **180 passed** (41 new cases).
- PASS: `uv run --no-sync ruff check .`.
- PASS: offline doctor with `LLM_PROVIDER=none STT_PROVIDER=none` still reports
  `network_checked=false`, `model_inference_tested=false`.
- Offline coverage: usage normalization for all four HTTP protocols, absent and
  invalid counts, cached Anthropic input, retained Gemini totals; strict schema
  validation and sanitized failures; schema/token budgets across map/reduce;
  idempotent schema instructions; fake GGUF JSON; explicit probe and cloud policy;
  allowlisted gateway categories and the one-retry 400 upstream_error exception.
- FAIL: real remote OpenAI-compatible `gpt-6.1-sol` image probe, command:
  `LLM_SUPPORTS_IMAGES=true LLM_TIMEOUT_SEC=45 LLM_MAX_RETRIES=1 uv run --no-sync
  vidsight --env-file .env.xingchi doctor --probe`. HTTP 400,
  `error.type=invalid_request_error`. This ordinary 400 was not retried and no
  fallback provider was used. Probe output excludes raw response text/body.
- FAIL: real AI map/reduce attempt on the cached **2586-second** lecture
  `nykOeWgQcHM`, with configured transcript-only capability and
  `LLM_TIMEOUT_SEC=40 LLM_MAX_RETRIES=1 LLM_MAX_TOKENS=512`, returned HTTP 400,
  `invalid_request_error` after **37.640 s**. No AI analysis success is claimed.
- FAIL: optional install check in an isolated Python 3.13 environment:
  `uv sync --python 3.13 --extra local --no-build`. PyPI resolved
  `llama-cpp-python==0.3.36` but offered no compatible binary distribution.
  A native build was not started on this memory-constrained workstation.
- NOT TESTED: real GGUF **LLaVA-1.5 + matching mmproj** inference; runtime,
  model and projector are unavailable. No weights were downloaded. No additional
  GGUF handler is claimed.
- NOT TESTED: cloud-native provider and local server inference; no applicable
  current credentials/server were configured.

The first test run had 178 PASS / 2 FAIL because an assertion expected an exact
PNG pixel after intentional JPEG conversion. The corrected assertion permits
JPEG rounding while checking the same dominant color; the full suite then passed.

Compatibility: the three MCP inputs and evidence fields are preserved. JSON mode
is opt-in; legacy explicit `response_format` retains `valid_json=false` for invalid
JSON when strict configured analysis mode is disabled. No real `.env` was edited.
