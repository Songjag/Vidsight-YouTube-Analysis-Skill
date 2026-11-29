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
- PENDING: GitHub CI matrix on Python 3.11, 3.12 and 3.13 after pushing this milestone.
- FAIL (first CI attempt): setup-uv's floating `v10` reference was unavailable.
  The workflow now pins the published action release tags.
- NOT TESTED: real AI smoke tests (not required for release metadata changes).

An early doctor attempt failed with `ModuleNotFoundError: cv2` while the original
workspace environment was still installing. The complete temporary environment
passed the checks above. No application behavior or MCP input was changed.
