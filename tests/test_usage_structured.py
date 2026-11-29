import json
import sys
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest

from vidsight.core import orchestrator
from vidsight.providers.base import Capabilities, ProviderResponseError, VisionRequest
from vidsight.providers.config import ConfigurationError, ProviderConfig, resolve_config
from vidsight.providers.registry import create_provider
from vidsight.providers.structured import SCHEMA_INSTRUCTION, structured_request


ANSWER = {"summary": "Summary", "timeline_points": [{"start": 0, "end": 2, "point": "Evidence"}],
          "answer": "Answer"}


def response_body(name, text="ok", usage=None):
    if name == "anthropic":
        return {"content": [{"type": "text", "text": text}], "stop_reason": "end_turn", "usage": usage}
    if name == "gemini":
        return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
                "usageMetadata": usage}
    if name == "ollama":
        return {"message": {"content": text}, "done": True, "done_reason": "stop", **(usage or {})}
    return {"choices": [{"message": {"content": text}, "finish_reason": "stop"}], "usage": usage}


@pytest.mark.parametrize("name,usage,expected", [
    ("openai", {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
     {"input_tokens": 12, "output_tokens": 3, "total_tokens": 15}),
    ("anthropic", {"input_tokens": 12, "output_tokens": 3, "cache_creation_input_tokens": 5,
                   "cache_read_input_tokens": 10},
     {"input_tokens": 27, "output_tokens": 3, "total_tokens": 30}),
    # Reported totals can include thought tokens. Preserve them rather than recomputing.
    ("gemini", {"promptTokenCount": 12, "candidatesTokenCount": 3, "totalTokenCount": 25},
     {"input_tokens": 12, "output_tokens": 3, "total_tokens": 25}),
    ("ollama", {"prompt_eval_count": 12, "eval_count": 3},
     {"input_tokens": 12, "output_tokens": 3, "total_tokens": 15}),
    ("openai", {"total_tokens": 12}, {"total_tokens": 12}),
    ("openai", {"prompt_tokens": 0, "completion_tokens": 0},
     {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}),
    ("gemini", {"promptTokenCount": 12}, {"input_tokens": 12}),
    ("openai", {"prompt_tokens": True, "completion_tokens": -2, "total_tokens": "secret"}, None),
    ("anthropic", {"input_tokens": 12, "output_tokens": 3, "cache_read_input_tokens": True},
     {"input_tokens": 12, "output_tokens": 3, "total_tokens": 15}),
])
def test_usage_normalized_from_http(name, usage, expected):
    provider = create_provider(ProviderConfig(name, "m", "https://test"),
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=response_body(name, usage=usage))))
    try:
        assert provider.generate(VisionRequest(None, "q")).usage == expected
    finally:
        provider.close()


@pytest.mark.parametrize("name", ["openai", "anthropic", "gemini", "ollama"])
def test_missing_usage_is_null(name):
    provider = create_provider(ProviderConfig(name, "m", "https://test"),
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=response_body(name))))
    try:
        assert provider.generate(VisionRequest(None, "q")).usage is None
    finally:
        provider.close()


@pytest.mark.parametrize("name", ["openai", "gemini", "ollama"])
def test_structured_schema_on_wire_and_validated(name):
    def handler(req):
        payload = json.loads(req.content)
        assert json.dumps(payload).count("timeline_points") == 2  # Property and required field.
        if name == "openai":
            assert payload["response_format"] == {"type": "json_object"}
        elif name == "gemini":
            assert payload["generationConfig"]["responseMimeType"] == "application/json"
        else:
            assert payload["format"] == "json"
        return httpx.Response(200, json=response_body(name, json.dumps(ANSWER)))
    cfg = ProviderConfig(name, "m", "https://test", json_mode=True,
                         capabilities=Capabilities(supports_json_mode=True))
    provider = create_provider(cfg, transport=httpx.MockTransport(handler))
    try:
        # Caller may already have budgeted the schema; it must not be added again.
        request = structured_request(VisionRequest("system", "q"))
        assert structured_request(request) == request
        result = provider.generate(request)
        assert result.structured == ANSWER and result.valid_json is True
        assert json.loads(result.text) == ANSWER
    finally:
        provider.close()


@pytest.mark.parametrize("text", [
    "not json private-transcript",
    '{"summary":"private-transcript"}',
    json.dumps({**ANSWER, "extra": "private-transcript"}),
    json.dumps({**ANSWER, "timeline_points": [{"start": 2, "end": 1, "point": "private-transcript"}]}),
    json.dumps({**ANSWER, "timeline_points": [{"start": -1, "end": 1, "point": "private-transcript"}]}),
    json.dumps({**ANSWER, "timeline_points": [{"start": "0", "end": 1, "point": "private-transcript"}]}),
    json.dumps({**ANSWER, "timeline_points": [{"start": float("nan"), "end": 1, "point": "private-transcript"}]}),
])
def test_invalid_structured_response_is_safe_and_never_retried(text, caplog):
    calls = []
    def handler(req):
        calls.append(req)
        return httpx.Response(200, json=response_body("openai", text))
    cfg = ProviderConfig("openai", "m", "https://test", json_mode=True,
                         capabilities=Capabilities(supports_json_mode=True))
    provider = create_provider(cfg, transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(ProviderResponseError, match="structured analysis schema") as caught:
            provider.generate(VisionRequest(None, "q", response_format="json_object"))
        assert "private-transcript" not in str(caught.value) + caplog.text
        assert caught.value.__cause__ is None and len(calls) == 1
    finally:
        provider.close()


def test_gguf_structured_contract(monkeypatch):
    class Model:
        def __init__(self, **kwargs):
            pass
        def create_chat_completion(self, **kwargs):
            assert kwargs["messages"][0]["content"].endswith(SCHEMA_INSTRUCTION)
            assert kwargs["response_format"] == {"type": "json_object"}
            return response_body("openai", json.dumps(ANSWER))
        def close(self):
            pass
    monkeypatch.setitem(sys.modules, "llama_cpp", SimpleNamespace(Llama=Model))
    cfg = ProviderConfig("gguf", "m", json_mode=True, capabilities=Capabilities(supports_json_mode=True))
    provider = create_provider(cfg)
    try:
        assert provider.generate(VisionRequest(None, "q")).structured == ANSWER
    finally:
        provider.close()


@pytest.mark.parametrize("value", ["0", "-1", "1.5", "nan", "inf"])
def test_max_tokens_validation(value):
    with pytest.raises(ConfigurationError, match="LLM_MAX_TOKENS"):
        resolve_config({"LLM_PROVIDER": "ollama", "LLM_MODEL": "m", "LLM_MAX_TOKENS": value})


def test_map_reduce_keeps_one_schema_and_configured_token_limit(monkeypatch):
    from test_evidence import configure_long_video, URL
    configure_long_video(monkeypatch)
    calls = []
    def handler(req):
        body = json.loads(req.content)
        calls.append(body)
        assert body["messages"][0]["content"].count(SCHEMA_INSTRUCTION) == 1
        assert body["options"]["num_predict"] == 1234
        return httpx.Response(200, json=response_body("ollama", json.dumps(ANSWER)))
    monkeypatch.setattr(orchestrator, "create_provider", lambda config: create_provider(
        replace(config, base_url="https://test"), transport=httpx.MockTransport(handler)))
    result = orchestrator.VideoAnalyzer({"LLM_PROVIDER": "ollama", "LLM_MODEL": "m",
        "LLM_JSON_MODE": "true", "LLM_SUPPORTS_JSON_MODE": "true", "LLM_MAX_TOKENS": "1234"}).analyze(URL)
    assert len(calls) == 4 and result["analysis"]["structured"] == ANSWER
