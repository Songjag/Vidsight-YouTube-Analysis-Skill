# Changelog

## 0.2.0 — Unreleased

- Persistent YouTube media/subtitle cache with TTL, LRU size limits, diagnostics
  and `vidsight cache info|clear`.
- Short-segment range downloads and parallel subtitle/media retrieval, with
  original timestamps and existing MCP inputs preserved.
- Bounded scene sampling, near-duplicate removal, configurable subtitle language
  priority and suffix/prefix overlap cleanup in chunked transcription.
- Same-provider map/reduce for long ranges whose transcripts exceed budget,
  with bounded call counts and explicit evidence/cost warnings.
- Normalized HTTP token usage, opt-in validated JSON analysis, configurable
  output tokens and an explicit one-pixel `doctor --probe` with limited claims.
- Sanitized gateway categories and a single bounded retry for 400 upstream_error;
  ordinary 400s and authentication errors are not retried.

## 0.1.0 — 2026-11-29

- Timestamped YouTube subtitles, optional HTTP/local transcription and sampled frames.
- Configuration-driven OpenAI-compatible, Anthropic, Gemini, Ollama and optional
  in-process GGUF providers; one-time selection without cross-provider retries.
- Three typed MCP tools over stdio, a CLI and offline configuration diagnostics.
- Conservative image/context budgets, explicit evidence warnings, cloud policy
  enforcement and sanitized public errors.
- 103 offline tests, including generated-media and MCP stdio integration tests.
