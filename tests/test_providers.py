import json
from threading import Event

import httpx
import pytest

from app.providers import Credentials, ProviderError, adapter, validated_base
from app.rate_limits import RateLimited, retry_after
from app.research import SearchAPI, TAVILY
from app.types import ProviderConfig


@pytest.fixture
def transport(monkeypatch):
    real = httpx.Client

    def use(handler):
        monkeypatch.setattr(httpx, "Client", lambda **kwargs: real(transport=httpx.MockTransport(handler), **kwargs))

    return use


def test_openai_compatibility_and_event_stream(transport):
    def handler(request):
        assert request.headers["Authorization"] == "Bearer synthetic-key"
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "model-for-test"}]})
        data = json.loads(request.content)
        assert data["model"] == "model-for-test"
        assert data["max_completion_tokens"] == 75
        assert data["stream_options"] == {"include_usage": True}
        events = [
            {"choices": [{"delta": {"content": "Sample "}}]},
            {"choices": [{"delta": {"content": "draft"}}]},
            {"choices": [], "usage": {"prompt_tokens": 8, "completion_tokens": 2}},
        ]
        body = "".join("data: " + json.dumps(event) + "\n\n" for event in events) + "data: [DONE]\n\n"
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=body)

    transport(handler)
    client = adapter(ProviderConfig(slot="A", provider="OpenAI", model="model-for-test"), "synthetic-key")
    assert client.models(Event()) == ["model-for-test"]
    received = []
    reply = client.chat("Write.", "Example.", Event(), limit=75, on_text=received.append)
    assert reply.text == "Sample draft" and received == ["Sample ", "draft"] and reply.usage.total == 10


def test_gemini_grounding_only_reports_returned_sources(transport):
    def handler(request):
        assert request.headers["x-goog-api-key"] == "synthetic-key"
        assert request.url.path.endswith("/models/model-for-test:generateContent")
        assert json.loads(request.content)["tools"] == [{"google_search": {}}]
        return httpx.Response(200, json={
            "candidates": [{"content": {"parts": [{"text": "Official facts"}]},
                            "groundingMetadata": {"groundingChunks": [
                                {"web": {"uri": "https://example.edu/degrees", "title": "Example programme"}}],
                                "webSearchQueries": ["Example programme requirements"],
                                "groundingSupports": [{"segment": {"text": "An official fact"},
                                                       "groundingChunkIndices": [0]}]}}],
            "usageMetadata": {"promptTokenCount": 15, "candidatesTokenCount": 8},
        })

    transport(handler)
    client = adapter(ProviderConfig(slot="A", provider="Google Gemini", model="model-for-test"), "synthetic-key")
    reply = client.chat("Find official sources.", "Example programme.", Event(), grounding=True)
    assert reply.text == "Official facts"
    assert reply.sources[0].status == "provider-grounded"
    assert reply.sources[0].url == "https://example.edu/degrees"
    assert reply.sources[0].excerpt == "An official fact"
    assert reply.search_queries == ["Example programme requirements"]


def test_anthropic_errors_omit_credentials(transport):
    def handler(request):
        assert request.headers["x-api-key"] == "synthetic-key"
        assert request.url.path == "/v1/messages"
        return httpx.Response(401, json={"error": {"message": "Invalid synthetic-key"}})

    transport(handler)
    client = adapter(ProviderConfig(provider="Anthropic", model="model-for-test"), "synthetic-key")
    with pytest.raises(ProviderError, match="rejected the API key") as failure:
        client.chat("Edit.", "Example.", Event())
    assert "synthetic-key" not in str(failure.value)


def test_only_local_http_and_session_fallback(monkeypatch):
    with pytest.raises(ProviderError, match="HTTPS"):
        validated_base(ProviderConfig(slot="A", provider="OpenAI-compatible", base_url="http://example.org"))
    assert validated_base(ProviderConfig(provider="Ollama")).startswith("http://localhost")

    def fail(*_):
        raise RuntimeError("Credential manager unavailable")

    monkeypatch.setattr("app.providers.keyring.set_password", fail)
    credentials = Credentials("tests")
    with pytest.raises(ProviderError, match="this session only"):
        credentials.save("A", "synthetic-key", False)
    credentials.save("A", "synthetic-key", True)
    assert credentials.get("A") == "synthetic-key"


def test_tavily_basic_credits_retry_only_on_throttle(transport):
    requests = []

    def handler(request):
        requests.append(request)
        assert request.url == "https://api.tavily.com/search"
        assert request.headers["Authorization"] == "Bearer tvly-test-key"
        payload = json.loads(request.content)
        assert payload["query"] == "Example University"
        assert payload["search_depth"] == "basic" and payload["auto_parameters"] is False
        assert payload["include_usage"] is True and payload["include_raw_content"] == "markdown"
        if len(requests) == 1:
            return httpx.Response(429, headers={"Retry-After": "0.025"})
        return httpx.Response(200, json={"results": [{"url": "https://example.edu", "title": "University",
                                                     "content": "Official programme findings",
                                                     "raw_content": "Full programme description."}],
                                         "usage": {"credits": 1}})

    transport(handler)
    waited = []
    reply = SearchAPI(TAVILY, "tvly-test-key").search("Example University", Event(), on_wait=waited.append)
    assert len(requests) == 2 and waited[0] > 0 and reply.credits == 1
    assert reply.sources[0].excerpt == "Official programme findings"


def test_quota_has_no_retry_and_next_request_uses_provider_cooldown(transport):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(429, json={"error": {"code": "insufficient_quota"}})

    transport(handler)
    a = adapter(ProviderConfig(slot="A", provider="OpenAI", model="writer"), "quota-test-key")
    b = adapter(ProviderConfig(provider="OpenAI", model="writer"), "quota-test-key")
    with pytest.raises(RateLimited, match="account quota"):
        a.chat("system", "draft", Event())
    with pytest.raises(RateLimited, match="wait"):
        b.chat("system", "revision", Event())
    assert len(requests) == 1
    assert retry_after({"retry-after-ms": "250"}) == .25
