import io
import json

import httpx
import pytest
from PIL import Image

from vidsight import cli
from vidsight.providers.base import AuthenticationError, ProviderResponseError, VisionRequest, VisionResponse
from vidsight.providers.config import ConfigurationError, ProviderConfig
from vidsight.providers.registry import create_provider


ENV = {"LLM_PROVIDER": "openai", "LLM_MODEL": "m", "OPENAI_API_KEY": "private-key",
       "LLM_SUPPORTS_IMAGES": "true"}


@pytest.mark.parametrize("status,category,retries,success,calls", [
    (400, "upstream_error", 3, True, 2),
    (400, "upstream_error", 3, False, 2),
    (400, "upstream_error", 0, False, 1),
    (400, "invalid_request_error", 3, False, 1),
    (400, "private-key", 3, False, 1),
    (403, "client_not_allowed", 3, False, 1),
])
def test_gateway_error_category_and_bounded_retry(status, category, retries, success, calls, caplog):
    requests, sleeps = [], []
    def handler(req):
        requests.append(req)
        if success and len(requests) > 1:
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]})
        return httpx.Response(status, json={"error": {"type": category, "message": "private-key transcript"}},
                              headers={"Retry-After": "0"})
    provider = create_provider(ProviderConfig("openai", "m", "https://test", max_retries=retries),
                               transport=httpx.MockTransport(handler), sleep=sleeps.append)
    try:
        if success:
            assert provider.generate(VisionRequest(None, "q")).text == "ok"
        else:
            with pytest.raises(AuthenticationError if status == 403 else ProviderResponseError) as caught:
                provider.generate(VisionRequest(None, "q"))
            assert "private-key" not in str(caught.value) + caplog.text
            assert "transcript" not in str(caught.value) + caplog.text
            assert (f"error.type={category}" in str(caught.value)) == (category != "private-key")
        assert len(requests) == calls and len(sleeps) == calls - 1
    finally:
        provider.close()


def test_doctor_default_never_constructs_provider(monkeypatch):
    monkeypatch.setattr(cli, "create_provider", lambda _: pytest.fail("Offline doctor must not create a client"))
    output = cli.doctor(ENV)
    assert output["network_checked"] is False and output["model_inference_tested"] is False


@pytest.mark.parametrize("response,status,matched", [("GREEN", "pass", True), ("blue", "inconclusive", False)])
def test_probe_one_pixel_no_raw_output_and_closes(monkeypatch, response, status, matched):
    closed = []
    class Fake:
        def generate(self, request):
            assert len(request.blocks) == 1
            with Image.open(io.BytesIO(request.blocks[0].data)) as image:
                assert image.size == (1, 1)
                red, green, blue = image.getpixel((0, 0))
                assert green >= 250 and red <= 5 and blue <= 5  # JPEG rounding is expected.
            assert request.response_format is None and request.max_tokens == 128
            return VisionResponse(response, "openai", "m")
        def close(self):
            closed.append(True)
    def create(config):
        assert config.json_mode is False
        return Fake()
    monkeypatch.setattr(cli, "create_provider", create)
    output = cli.doctor({**ENV, "LLM_JSON_MODE": "true", "LLM_SUPPORTS_JSON_MODE": "true"}, probe=True)
    assert output["probe"]["status"] == status and output["probe"]["expected_color_matched"] == matched
    assert output["network_checked"] is True and output["model_inference_tested"] is True
    assert closed == [True] and "private-key" not in json.dumps(output)


def test_probe_failure_is_sanitized_and_no_fallback(monkeypatch):
    def create(config):
        return create_provider(config, transport=httpx.MockTransport(lambda _: httpx.Response(403,
            json={"error": {"type": "client_not_allowed", "message": "private-key"}})))
    monkeypatch.setattr(cli, "create_provider", create)
    output = cli.doctor(ENV, probe=True)
    assert output["probe"]["status"] == "fail"
    assert "client_not_allowed" in output["probe"]["error"]["message"]
    assert "private-key" not in json.dumps(output)
    assert output["model_inference_tested"] is False


def test_probe_respects_local_policy_and_disabled_vision(monkeypatch):
    monkeypatch.setattr(cli, "create_provider", lambda _: pytest.fail("Must not construct blocked provider"))
    with pytest.raises(ConfigurationError):
        cli.doctor({**ENV, "LLM_ALLOW_CLOUD": "false"}, probe=True)
    for env in ({}, {**ENV, "LLM_SUPPORTS_IMAGES": "false"}):
        output = cli.doctor(env, probe=True)
        assert output["probe"]["status"] == "skipped" and output["network_checked"] is False
