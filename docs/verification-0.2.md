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

## Milestone 5: product and distribution (2026-11-30)

- PASS: `uv sync --python 3.13`, package upgraded to **0.2.0** in the isolated
  environment. The optional STT lock selected a yanked `av==18.1.0`; a targeted
  `uv lock --upgrade-package av` moved that resolution to **18.1.1**.
- PASS: `uv run --no-sync pytest -q`: **197 passed** (17 cases added since
  milestone 4); `uv run --no-sync ruff check .`.
- PASS: `LLM_PROVIDER=none STT_PROVIDER=none uv run --locked vidsight
  --env-file /dev/null doctor`: offline, no inference/network claim.
- PASS: `uv run --locked python scripts/check_stdio.py`: actual CLI subprocess
  initialize/version 0.2.0, three tools, supervised typed error and ping.
- PASS: real subprocess tests for raw cached results, total CLI timeout, process
  group/descendant termination and owned temporary-file cleanup on Linux; OS
  cache locking across processes. MCP tests cover concurrency 1/2, invalid
  configuration, cancellation cleanup and the existing timeout error code.
- PASS: `uv build`: wheel and sdist **0.2.0**. Archive inspection found no private
  `.env`, user instructions, model weights or media. Release checksums are
  generated alongside the artifacts.
- PASS: official `mcp-publisher v1.8.21` archive SHA256 verification, followed by
  `/tmp/mcp-publisher validate`: `server.json is valid`. Validation is separate
  from authentication and publication.
- PASS on GitHub Actions: CI `46291776767` (branch), `46291909054` (PR),
  `46292098596` (merged master). Python **3.11 / 3.12 / 3.13** each passed tests,
  lint, doctor and build. The Docker job built the default image and passed
  offline doctor plus stdio/worker smoke with `--network=none`.
- PASS: final code/container CI
  [46292529131](https://github.com/Songjag/Vidsight-YouTube-Analysis-Skill/actions/runs/46292529131),
  including all three Python versions and a non-root persistent-cache volume
  check. The image now creates its owned cache directory before the first named
  volume mount; the runner verified the mounted cache remained writable.
- NOT TESTED locally: Docker build/runtime; neither Docker nor Podman is
  installed. Container PASS refers to the actual GitHub-hosted runner above.
- PASS: install the built wheel into a separate environment, then run the stdio
  smoke using that environment's `vidsight` executable. No editable source
  installation or local inference extra was used.
- NOT TESTED: Windows process-tree termination/cache locks. These code paths
  are implemented but only Linux was exercised.

Compatibility: the same three tools, inputs, evidence fields and safe error
codes remain. `VideoAnalyzer` is still a synchronous injectable API. CLI/MCP
supervise it in an owned process; startup adds latency that was **not included**
in the earlier direct-pipeline cache timings. Execution timeout excludes MCP
queue wait; cancellation waits for cleanup/completion or this budget. Cache
locks serialize transactions, but concurrent first-time downloads can duplicate
inbound work. No real `.env` was changed.

The previously referenced `HUONG-DAN-CAI-MCP.md` did not exist. A new guide was
written from the implemented behavior in `docs/`, along with the missing MCP
contract/development documents. `docs/en.md` is canonical; translations and the
README carry a lag notice. Historical unverified Gemini/GIF claims were removed.

### External distribution status

PR **#3** merged to `master` at `6055db73ae1c8ce4b69dbef046927aa9766720c2`
after branch/PR CI passed. Follow-up container ownership fix
`ccbd5993de19e2dd976b61d9aa1d7c813cbd9070` is the immutable **v0.2.0** tag target.
Later documentation commits record publication receipts without moving the tag.

- PASS: [GitHub release v0.2.0](https://github.com/Songjag/Vidsight-YouTube-Analysis-Skill/releases/tag/v0.2.0)
  published at **2026-11-30 01:00:30 ICT** (2026-11-29 18:00:30 UTC), neither
  draft nor prerelease, with wheel, sdist and `SHA256SUMS` assets:

  | Asset | Bytes | SHA256 |
  |---|---:|---|
  | `vidsight-0.2.0-py3-none-any.whl` | 51,163 | `3ca8159cdb42a85b0e8ad2c34c07d01d6eac838c4cf99390ec9dccf99d63ba42` |
  | `vidsight-0.2.0.tar.gz` | 210,373 | `32647d4817df3d30ffde0e09eb111bc8b63d63a2d71a460d238da807606cc25b` |

- PASS: [release publication workflow 46292745748](https://github.com/Songjag/Vidsight-YouTube-Analysis-Skill/actions/runs/46292745748)
  built/tested/pushed **`ghcr.io/songjag/vidsight:0.2.0`**, logged out and verified
  anonymous pull, then published with official `mcp-publisher v1.8.21` and GitHub
  OIDC. No private key is committed. Anonymous OCI index/manifest/config reads
  also confirmed Linux/amd64, non-root user and the exact MCP namespace label.
  OCI index digest:
  `sha256:b75dc6fc6ef719e15ae18a02e34241e025930010ba0fcb0e698b5f47353cb2bd`.
  Other container architectures are **NOT TESTED**.
- PASS: [official MCP Registry version API](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.Songjag%2Fvidsight/versions/0.2.0)
  returned HTTP **200**, status **active**, `isLatest=true`, server
  **`io.github.Songjag/vidsight`**, version **0.2.0**, with the published OCI
  package. Registry publication time: **2026-11-30 01:02:10 ICT**
  (2026-11-29 18:02:10 UTC).

- PyPI project `vidsight`: HTTP **404** on 2026-11-30 (name available at check).
  FAIL: actual OIDC publishing attempt, Actions run **46292222807**, returned
  HTTP **422**, `invalid-publisher`: no publisher matching this repository,
  `publish-pypi.yml` and environment `pypi` is registered. No package was uploaded.
  The owner must configure a pending trusted publisher before rerunning; exact
  settings are in [development.md](./development.md#publishing).
  No PyPI token is configured in the checked environment/repository secrets;
  `.pypirc`, `.netrc` and uv's credentials file are absent. Publication remains
  **BLOCKED ON ACCOUNT SETUP**, not successful or complete.
- Glama: the server listing returned HTTP **404**. Current official FAQ directs
  source-server submissions through **Add MCP Server** with a GitHub URL.
  Unauthenticated directory HTML provides sign-in, not a submission form.
  **PR SUBMITTED / PENDING REVIEW** via the public directory that documents Glama
  synchronization: [punkpeye/awesome-mcp-servers PR #21140](https://github.com/punkpeye/awesome-mcp-servers/pull/21140).
  The PR contains exactly one README addition and no deletions; the required
  Glama backlink is present in this repository. This is a directory PR receipt,
  not a web-form submission or an approved/live Glama listing. `glama.json`
  declares the maintainer only.
- mcp.so: web submission returns HTTP **403** from this environment. The
  directory's official [submission thread](https://github.com/chatmcp/mcpso/issues/1)
  requests repository links. **SUBMITTED / PENDING REVIEW**:
  [Vidsight submission receipt](https://github.com/chatmcp/mcpso/issues/1#issuecomment-7260028138).
  A comment receipt is not proof of an approved/live listing.

The release/CI/at-least-one-live-registry acceptance checks are met. The overall
goal still has an outstanding PyPI publication action; real GGUF inference stays
explicitly **NOT TESTED** under the goal's unavailable-model exception.
