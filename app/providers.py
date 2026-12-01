import ipaddress
import json
from hashlib import sha256
from time import monotonic
from urllib.parse import quote, urlsplit

import httpx
import keyring

from app.store import timestamp
from app.types import Reply, Source, Usage
from app.rate_limits import ProviderError, RateLimited, cooldown, defer, quota_exhausted, retry_after
from app.structured import StructuredOutputError, final_text, wire_schema


ENDPOINTS = {
    "OpenAI": "https://api.openai.com/v1",
    "Google Gemini": "https://generativelanguage.googleapis.com/v1beta",
    "Anthropic": "https://api.anthropic.com/v1",
    "OpenRouter": "https://openrouter.ai/api/v1",
    "Groq": "https://api.groq.com/openai/v1",
    "DeepSeek": "https://api.deepseek.com/v1",
    "Ollama": "http://localhost:11434/v1",
    "OpenAI-compatible": "",
}


class Cancelled(RuntimeError):
    pass


class Credentials:
    service = "ScriptForgeAI"

    def __init__(self, namespace=""):
        self.namespace = namespace
        self.session = {}

    def account(self, slot):
        return f"{self.namespace}:{slot}" if self.namespace else slot

    def get(self, slot):
        if slot in self.session:
            return self.session[slot]
        try:
            return keyring.get_password(self.service, self.account(slot)) or ""
        except Exception:
            return ""

    def save(self, slot, secret, session_only):
        if session_only:
            self.session[slot] = secret
            return
        try:
            keyring.set_password(self.service, self.account(slot), secret)
        except Exception:
            raise ProviderError("Credential storage is unavailable. Select ‘Keep for this session only’.") from None
        self.session.pop(slot, None)

    def clear(self, slot):
        try:
            if keyring.get_password(self.service, self.account(slot)):
                keyring.delete_password(self.service, self.account(slot))
        except Exception:
            raise ProviderError("The system credential manager could not remove this key.") from None
        self.session.pop(slot, None)


def validated_base(config):
    raw = (config.base_url or ENDPOINTS.get(config.provider, "")).rstrip("/")
    try:
        parsed = urlsplit(raw)
        host = parsed.hostname
        _ = parsed.port
        try:
            local = ipaddress.ip_address(host or "").is_loopback
        except ValueError:
            local = host == "localhost"
    except ValueError:
        raise ProviderError("Enter a valid API base URL.") from None
    if (not host or parsed.username or parsed.password or parsed.query or parsed.fragment
            or (parsed.scheme != "https" and not (local and parsed.scheme == "http"))):
        raise ProviderError("Use an HTTPS API URL or a local HTTP endpoint, without embedded credentials.")
    return raw


def check_cancel(cancel):
    if cancel.is_set():
        raise Cancelled("Generation stopped.")


def status_error(code, *, transient=False):
    messages = {
        400: "The provider rejected the request. Check model parameters and context length.",
        401: "The provider rejected the API key. Update it in Settings.",
        402: "The provider reports insufficient API balance.",
        403: "This key does not have access to the requested model or feature.",
        404: "The endpoint or model was not found. Check the base URL and model ID.",
        413: "The provider rejected the context size. Select fewer documents or samples.",
        429: "The provider rate limit or quota was reached. Check your plan and retry later.",
        432: "The search provider’s credit or plan limit was reached.",
        433: "The search provider’s spending limit was reached.",
    }
    return ProviderError(messages.get(code, f"The provider returned HTTP {code}."), status=code,
                         transient=transient, sent=code >= 500)


class UnsupportedFormat(ProviderError):
    pass


def response_error(response, attempt):
    code = response.status_code
    if quota_exhausted(response):
        return RateLimited("The provider’s account quota is exhausted. Review the provider dashboard.",
                           quota=True, sent=False, status=code)
    if code == 429:
        return RateLimited("The provider rate limit was reached.", retry_after(response.headers, attempt), sent=False)
    if code in {400, 422}:
        try:
            data = response.json().get("error", {})
        except (ValueError, AttributeError):
            data = {}
        if isinstance(data, dict):
            error_code = data.get("code")
            if error_code in ("json_validate_failed", "structured_output_validation_failed"):
                return StructuredOutputError(["The provider could not validate the generated JSON."], status=code)
            message = str(data.get("message", "")).casefold()
            field = str(data.get("param", "")).casefold()
            formats = ("response_format", "json_schema", "responsemimetype", "output_config")
            if (any(item in field or item in message for item in formats)
                    and any(item in message for item in ("support", "invalid", "schema", "not allowed", "unknown"))):
                return UnsupportedFormat("The model rejected its native JSON format.", status=code, sent=False)
    return status_error(code, transient=code in {408, 500, 502, 503, 504, 529})


def completion_status(data):
    choices = data.get("choices") or [{}]
    choice = choices[0]
    finish = choice.get("finish_reason")
    if choice.get("message", {}).get("refusal"):
        finish = "refusal"
    reasons = {"stop", "length", "content_filter", "tool_calls", "function_call", "refusal", "max_tokens",
               "max_output_tokens", "end_turn", "stop_sequence", "safety", "blocked"}
    return finish.casefold() if isinstance(finish, str) and finish.casefold() in reasons else None


def final_content(message):
    content = message.get("content")
    if isinstance(content, list):
        return "".join(item["text"] for item in content if isinstance(item, dict)
                       and item.get("type") in {"text", "output_text"} and isinstance(item.get("text"), str))
    return content if isinstance(content, str) else ""


class Adapter:
    supports_grounding = False
    simulated = False

    def __init__(self, config, key):
        self.config = config
        self.base = validated_base(config)
        self.key = key
        self.format_override = None
        if not key and config.provider not in {"Ollama", "OpenAI-compatible"}:
            raise ProviderError(f"Enter an API key for {config.provider}.")

    @property
    def rate_scope(self):
        endpoint = urlsplit(self.base)
        return (endpoint.scheme, endpoint.netloc, sha256(self.key.encode()).digest())

    @property
    def headers(self):
        return {"Authorization": f"Bearer {self.key}"} if self.key else {}

    def model_path(self):
        return "/models"

    def chat_payload(self, system, user, limit, stream, grounding):
        data = {
            "model": self.config.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": stream,
        }
        limit_field = "max_completion_tokens" if self.config.provider in {"OpenAI", "Groq"} else "max_tokens"
        data[limit_field] = limit
        if self.config.temperature is not None:
            data["temperature"] = self.config.temperature
        if stream and self.config.provider in {"OpenAI", "OpenRouter", "Groq", "DeepSeek"}:
            data["stream_options"] = {"include_usage": True}
        return "/chat/completions", data

    def structured_mode(self):
        if self.format_override is not None:
            return self.format_override
        provider = self.config.provider
        model = self.config.model.casefold()
        if provider == "Groq":
            return "schema" if model in {
                "openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b", "meta-models/muse-spark-open"
            } else "json"
        if provider in {"OpenAI", "Anthropic"}:
            return "schema"
        if provider in {"Google Gemini", "OpenRouter", "DeepSeek", "Ollama"}:
            return "json"
        return "prompt"

    def set_structured_mode(self, payload, schema, mode):
        if mode == "schema":
            payload["response_format"] = {"type": "json_schema", "json_schema": {
                "name": schema.__name__, "strict": True, "schema": wire_schema(schema, strict=True),
            }}
        elif mode == "json":
            payload["response_format"] = {"type": "json_object"}

    def finish_reason(self, data):
        return completion_status(data)

    def unpack(self, data, stream):
        choices = data.get("choices") or []
        message = choices[0].get("delta" if stream else "message", {}) if choices else {}
        raw = data.get("usage") or (data.get("x_groq") or {}).get("usage") or {}
        return final_content(message), Usage(
            input=raw.get("prompt_tokens") or 0, output=raw.get("completion_tokens") or 0,
            reasoning=(raw.get("completion_tokens_details") or {}).get("reasoning_tokens"),
        ), []

    def request(self, method, path, cancel, *, payload=None, stream=None, attempts=3, on_wait=None,
                retry_statuses=None, retry_connect=False, maximum_wait=20):
        for attempt in range(attempts):
            check_cancel(cancel)
            seconds = cooldown(self.rate_scope)
            if seconds:
                self.wait_for_provider(seconds, cancel, on_wait, maximum_wait)
            delivered = False
            try:
                with httpx.Client(timeout=self.config.timeout, follow_redirects=False) as client:
                    with client.stream(method, self.base + path, headers=self.headers, json=payload) as response:
                        if not response.is_success:
                            response.read()
                            response.raise_for_status()
                        if stream is None:
                            result = response.read()
                            check_cancel(cancel)
                            return json.loads(result)
                        if "text/event-stream" not in response.headers.get("content-type", ""):
                            stream(json.loads(response.read()), False)
                            return None
                        for line in response.iter_lines():
                            check_cancel(cancel)
                            if not line.startswith("data:"):
                                continue
                            value = line[5:].strip()
                            if value == "[DONE]":
                                break
                            delivered = True
                            stream(json.loads(value), True)
                        return None
            except httpx.HTTPStatusError as exc:
                code = exc.response.status_code
                error = response_error(exc.response, attempt)
                if isinstance(error, RateLimited) and error.quota:
                    defer(self.rate_scope, 60)
                    raise error from None
                retry = error.transient if retry_statuses is None else code in retry_statuses
                wait = error.seconds if isinstance(error, RateLimited) else retry_after(exc.response.headers, attempt)
                if code == 429:
                    defer(self.rate_scope, wait)
            except httpx.TransportError as exc:
                sent = not isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout))
                error = ProviderError("The provider connection failed or timed out.", transient=not delivered, sent=sent)
                retry = not delivered and (retry_statuses is None or (retry_connect and not sent))
                wait = retry_after({}, attempt)
            except (ValueError, TypeError, KeyError):
                raise ProviderError("The provider returned an unreadable response.") from None
            if not retry or attempt == attempts - 1:
                raise error from None
            if not cooldown(self.rate_scope):
                self.wait_for_provider(wait, cancel, on_wait, maximum_wait)

    @staticmethod
    def wait_for_provider(seconds, cancel, on_wait, maximum_wait=20):
        if seconds > maximum_wait:
            raise RateLimited("The provider asked ScriptForge to wait before trying again.", seconds, sent=False)
        deadline = monotonic() + seconds
        remaining = seconds
        while remaining > 0:
            if on_wait:
                on_wait(remaining)
            if cancel.wait(min(1, remaining)):
                check_cancel(cancel)
            remaining = deadline - monotonic()

    def models(self, cancel):
        data = self.request("GET", self.model_path(), cancel)
        return sorted({item["id"] for item in data.get("data", []) if item.get("id")})

    def reported_search_queries(self, data):
        return []

    def chat(self, system, user, cancel, *, limit=None, on_text=None, grounding=False, on_wait=None,
             schema=None, attempts=None):
        if not self.config.model.strip():
            raise ProviderError("Enter or discover a model ID before connecting.")
        streaming = on_text is not None and schema is None
        path, payload = self.chat_payload(system, user, limit or self.config.output_tokens, streaming, grounding)
        if schema and not grounding:
            self.set_structured_mode(payload, schema, self.structured_mode())
        chunks, sources = [], {}
        queries = {}
        usage = Usage()
        finish = None

        def collect(data, stream):
            nonlocal usage, finish
            if not isinstance(data, dict):
                if schema is not None:
                    raise StructuredOutputError(["The provider response is missing its final message."], status=200)
                raise ProviderError("The provider returned an unreadable response.")
            if data.get("error"):
                raise ProviderError("The model returned an error during generation.")
            chunk, current, found = self.unpack(data, stream)
            reasoning = max(usage.reasoning or 0, current.reasoning or 0) if any(
                value is not None for value in (usage.reasoning, current.reasoning)) else None
            usage = Usage(input=max(usage.input, current.input), output=max(usage.output, current.output),
                          reasoning=reasoning)
            finish = self.finish_reason(data) or finish
            sources.update({item.url: item for item in found})
            queries.update(dict.fromkeys(self.reported_search_queries(data)))
            if chunk:
                chunks.append(chunk)
                if streaming:
                    on_text(chunk)

        data = self.request("POST", path, cancel, payload=payload, stream=collect if streaming else None,
                            attempts=attempts or (1 if grounding else 3), on_wait=on_wait)
        if data is not None:
            collect(data, False)
        check_cancel(cancel)
        text = final_text("".join(chunks))
        if not text and schema is None:
            raise ProviderError("The model returned no text. Check the model or try a higher output limit.")
        return Reply(text=text, usage=usage, sources=list(sources.values()), finish_reason=finish, http_status=200,
                     search_queries=list(queries))


class GroqAdapter(Adapter):
    def chat_payload(self, system, user, limit, stream, grounding):
        path, payload = super().chat_payload(system, user, limit, stream, grounding)
        model = self.config.model.casefold()
        if model.startswith("openai/gpt-oss-") and "safeguard" not in model:
            payload.update(reasoning_effort="low", include_reasoning=False)
        elif model.startswith("qwen/qwen3"):
            payload.update(reasoning_effort="none", reasoning_format="hidden")
        return path, payload


class AnthropicAdapter(Adapter):
    @property
    def headers(self):
        return {"x-api-key": self.key, "anthropic-version": "2023-06-01"}

    def chat_payload(self, system, user, limit, stream, grounding):
        data = {"model": self.config.model, "system": system,
                "messages": [{"role": "user", "content": user}], "max_tokens": limit, "stream": stream}
        if self.config.temperature is not None:
            data["temperature"] = min(self.config.temperature, 1)
        return "/messages", data

    def set_structured_mode(self, payload, schema, mode):
        if mode == "schema":
            payload["output_config"] = {"format": {"type": "json_schema", "schema": wire_schema(schema, strict=True)}}

    def finish_reason(self, data):
        return completion_status({"choices": [{"finish_reason": data.get("stop_reason")
                                               or (data.get("delta") or {}).get("stop_reason")}]})

    def unpack(self, data, stream):
        if stream:
            raw = data.get("usage") or data.get("message", {}).get("usage") or {}
            chunk = data.get("delta", {}).get("text") or data.get("content_block", {}).get("text") or ""
        else:
            chunk = final_content(data)
            raw = data.get("usage") or {}
        return chunk, Usage(input=raw.get("input_tokens", 0), output=raw.get("output_tokens", 0)), []


class GeminiAdapter(Adapter):
    supports_grounding = True

    def reported_search_queries(self, data):
        candidates = data.get("candidates") or [{}]
        return [query for query in (candidates[0].get("groundingMetadata") or {}).get("webSearchQueries", [])
                if isinstance(query, str)]

    def set_structured_mode(self, payload, schema, mode):
        if mode != "prompt":
            payload["generationConfig"]["responseMimeType"] = "application/json"

    def finish_reason(self, data):
        candidate = (data.get("candidates") or [{}])[0]
        reason = candidate.get("finishReason")
        if (data.get("promptFeedback") or {}).get("blockReason"):
            return "blocked"
        return completion_status({"choices": [{"finish_reason": reason}]})

    @property
    def headers(self):
        return {"x-goog-api-key": self.key}

    def models(self, cancel):
        path = "/models?pageSize=100"
        found = set()
        for _ in range(10):
            data = self.request("GET", path, cancel)
            found.update(item["name"].removeprefix("models/") for item in data.get("models", [])
                         if "generateContent" in item.get("supportedGenerationMethods", []))
            if not data.get("nextPageToken"):
                break
            path = "/models?pageSize=100&pageToken=" + quote(data["nextPageToken"], safe="")
        return sorted(found)

    def chat_payload(self, system, user, limit, stream, grounding):
        model = quote(self.config.model.removeprefix("models/"), safe="-_.")
        action = "streamGenerateContent?alt=sse" if stream else "generateContent"
        data = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"maxOutputTokens": limit},
        }
        if self.config.temperature is not None:
            data["generationConfig"]["temperature"] = self.config.temperature
        if grounding:
            data["tools"] = [{"google_search": {}}]
        return f"/models/{model}:{action}", data

    def unpack(self, data, stream):
        candidates = data.get("candidates") or [{}]
        candidate = candidates[0]
        chunk = "".join(part.get("text", "") for part in candidate.get("content", {}).get("parts", [])
                        if not part.get("thought"))
        raw = data.get("usageMetadata") or {}
        found = []
        metadata = candidate.get("groundingMetadata") or {}
        excerpts = {}
        for support in metadata.get("groundingSupports", []):
            segment = support.get("segment", {}).get("text", "")
            if segment:
                for index in support.get("groundingChunkIndices", []):
                    excerpts.setdefault(index, []).append(segment)
        for index, item in enumerate(metadata.get("groundingChunks", [])):
            web = item.get("web") or {}
            if web.get("uri", "").startswith("https://"):
                found.append(Source(title=web.get("title") or web["uri"], url=web["uri"],
                                    excerpt=" ".join(excerpts.get(index, []))[:1200],
                                    status="provider-grounded", retrieved_at=timestamp()))
        return chunk, Usage(input=raw.get("promptTokenCount", 0),
                            output=(raw.get("candidatesTokenCount") or 0) + (raw.get("thoughtsTokenCount") or 0),
                            reasoning=raw.get("thoughtsTokenCount")), found


def adapter(config, key):
    if config.provider == "Offline demo":
        from app.demo import DemoAdapter
        return DemoAdapter(config)
    implementation = {"Anthropic": AnthropicAdapter, "Google Gemini": GeminiAdapter,
                      "Groq": GroqAdapter}.get(config.provider, Adapter)
    return implementation(config, key)


