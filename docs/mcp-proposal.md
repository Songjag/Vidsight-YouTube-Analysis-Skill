# Vidsight MCP contract (0.2.0)

This describes the implemented stdio server. The canonical guide is
[en.md](./en.md); setup is in [HUONG-DAN-CAI-MCP.md](./HUONG-DAN-CAI-MCP.md).

Run `vidsight --env-file /absolute/path/vidsight.env serve`. stdout carries only
JSON-RPC, stderr carries diagnostics. The server identifies as `vidsight`, version
`0.2.0`. It lists tools even if provider configuration is invalid; calls then
return a sanitized configuration error.

| Tool | Required input | Optional input |
| --- | --- | --- |
| `watch_video_overview` | `url: str` | — |
| `analyze_video_segment` | `url: str`, `start: number`, `end: number`, `question: str` | `require_vision: bool = false` |
| `ask_video_question` | `url: str`, `question: str` | `require_vision: bool = false` |

Inputs reject unknown fields, coerced types, nonfinite numbers, empty strings and
invalid time ranges. URL is at most 2048 characters and question at most 8000.
Use a supported single-video YouTube URL, with `0 <= start < end <= duration`.
Playlist/local-file/private-video support is outside scope.

Successful calls return identical JSON in `structuredContent` and a text content
block, validated by `VideoResult`. `tools/list` includes each input/output schema.

| Field | Meaning |
| --- | --- |
| `video_id`, `start`, `end`, `duration` | Original video identity and seconds |
| `source` | `raw-timeline`, `multimodal`, `visual-only`, `transcript-only`, or `metadata-only` |
| `timeline` | Ordered transcript segments with original `start`, `end`, `text`, optional `language` |
| `frame_timestamps` | Extracted candidates, before selection/budget |
| `submitted_frame_timestamps` | Images actually submitted after selection/budget |
| `analysis` | Null without AI, otherwise text/provider/model/usage/warnings/truncation/JSON status and optional validated `structured` analysis |
| `warnings` | Missing, reduced, sampled or truncated evidence and other limitations |
| `diagnostics` | Default `{}`; current results report cache state, download range, duplicate count and AI call count where applicable |

`source=raw-timeline` is not AI analysis. Unknown vision capability stays disabled.
Use `require_vision=true` for claims that require seeing the frames. Even a
multimodal answer is based on sampled evidence.

Errors set `isError=true` with a text JSON block:

```json
{"error":{"code":"ConfigurationError","message":"Sanitized corrective message"}}
```

Errors distinguish argument/configuration, authentication, capability, rate
limit, response, timeout and internal failures. They exclude keys, raw provider
bodies and full transcripts. The total execution timeout uses the existing
`ProviderTimeoutError` code. No error triggers a provider switch.

`MCP_MAX_CONCURRENT` defaults to 1. `VIDSIGHT_ANALYZE_TIMEOUT_SEC` defaults to
900 after acquiring the slot; queue wait is excluded. Each CLI/MCP job has its
own supervised process/workspace. See the guide for resource and cancellation
tradeoffs. Tool names and parameters are unchanged from 0.1.0.
