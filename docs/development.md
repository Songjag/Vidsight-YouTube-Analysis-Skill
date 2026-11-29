# Development and release checks

Use Python 3.11–3.13, uv and ffmpeg. Start from a clean checkout:

```sh
uv sync --locked
uv run --locked pytest -q
uv run --locked ruff check .
LLM_PROVIDER=none STT_PROVIDER=none uv run --locked vidsight doctor
uv build
```

The default suite has 197 cases. Tests use generated media, mock HTTP, fake local
backends and actual supervised/stdio subprocesses with cached or invalid inputs.
They need no provider keys/GPU and must not fetch YouTube or AI services. Real
smokes are separate; record model, command, date, evidence and PASS/FAIL/NOT TESTED
in [verification-0.2.md](./verification-0.2.md). Existing failures must stay visible.

## Container checks

```sh
docker build -t vidsight:0.2.0 .
docker run --rm --network=none -e LLM_PROVIDER=none -e STT_PROVIDER=none vidsight:0.2.0 doctor
uv run --locked python scripts/check_stdio.py --docker vidsight:0.2.0
```

CI runs pytest/lint/offline doctor/build on Python 3.11, 3.12 and 3.13, and builds
the default container in a separate job. The container smoke disables network
and checks initialize/version, all three tools, supervised error handling and
ping without fetching media.

## Publishing

The package, MCP server, OCI tag and `server.json` version must agree. Build and
inspect the wheel/sdist for accidental secrets/media before publishing. The
release tag is immutable; follow-up verification docs can use a separate commit.

- `publish-mcp.yml`: manual dispatch or published GitHub release builds/tests an
  OCI image, pushes it to GHCR, checks anonymous pull and publishes `server.json`
  with official MCP Registry GitHub OIDC. The pinned publisher archive is checked
  against its SHA256. GHCR must permit public pulls; if not, the owner must change
  package visibility to public before rerunning. The workflow does not claim a
  listing if this check or publication fails.
- `publish-pypi.yml`: manual dispatch uses PyPI Trusted Publishing (OIDC). Before
  the first publication the PyPI account owner must add a **pending publisher**
  for project `vidsight`, owner `Songjag`, repository
  `Vidsight-YouTube-Analysis-Skill`, workflow `publish-pypi.yml`, environment
  `pypi`. No API token is stored in the repository. Without that setup, publishing
  fails; an available project name alone does not grant publishing rights.
- Glama and mcp.so are separate directories with their own submission/review
  processes. Track concrete submissions/listing URLs and current status in the
  verification report. `glama.json` only declares maintainers.

Optional local dependency builds and model weights are not required for default
CI. The lockfile includes optional backends but `uv sync`/the image install no
local extras. Keep the one-hour/500 MB limits, one-time provider selection,
sanitized errors and the existing MCP evidence contract intact.
