# Changelog

## 0.2.0 — Unreleased

- Persistent YouTube media/subtitle cache with TTL, LRU size limits, diagnostics
  and `vidsight cache info|clear`.
- Short-segment range downloads and parallel subtitle/media retrieval, with
  original timestamps and existing MCP inputs preserved.

## 0.1.0 — 2026-11-29

- Timestamped YouTube subtitles, optional HTTP/local transcription and sampled frames.
- Configuration-driven OpenAI-compatible, Anthropic, Gemini, Ollama and optional
  in-process GGUF providers; one-time selection without cross-provider retries.
- Three typed MCP tools over stdio, a CLI and offline configuration diagnostics.
- Conservative image/context budgets, explicit evidence warnings, cloud policy
  enforcement and sanitized public errors.
- 103 offline tests, including generated-media and MCP stdio integration tests.
