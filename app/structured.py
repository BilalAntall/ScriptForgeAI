import json
import re
from functools import lru_cache

from pydantic import ValidationError

from app.rate_limits import ProviderError


class StructuredOutputError(ProviderError):
    def __init__(self, issues, *, finish_reason=None, status=None):
        self.issues = issues
        self.finish_reason = finish_reason
        clipped = finish_reason in {"length", "max_tokens", "max_output_tokens", "stream_interrupted"}
        message = ("The model stopped before completing its structured reply." if clipped else
                   "The model’s final answer did not match the required response format.")
        super().__init__(message, status=status)


def final_text(text):
    # Only remove explicitly delimited reasoning before the answer. Leave tags inside JSON strings alone.
    result = text.lstrip("\ufeff \t\r\n")
    while True:
        opening = re.search(r"(?i)<(think|thinking|analysis|reasoning)>", result)
        if not opening or "{" in result[:opening.start()]:
            return result
        close = re.search(rf"(?i)</{opening[1]}>", result[opening.end():])
        if not close:
            return ""
        result = result[opening.end() + close.end():].lstrip()


@lru_cache(maxsize=24)
def wire_schema(model, strict=False):
    def clean(value):
        if isinstance(value, list):
            return [clean(item) for item in value]
        if not isinstance(value, dict):
            return value
        result = {key: clean(item) for key, item in value.items() if key not in {"title", "default"}}
        if strict and "properties" in result:
            required = set(result.get("required", []))
            for key, definition in result["properties"].items():
                if key not in required and not any(item.get("type") == "null" for item in definition.get("anyOf", [])):
                    result["properties"][key] = {"anyOf": [definition, {"type": "null"}]}
            result["required"] = list(result["properties"])
            result["additionalProperties"] = False
        return result

    # Constraints still run locally. Use the constrained-decoding subset for native strict providers.
    source = model.model_json_schema()
    if strict:
        def subset(value):
            if isinstance(value, dict):
                skipped = {"minLength", "maxLength", "minItems", "maxItems", "minimum", "maximum", "pattern"}
                return {key: subset(item) for key, item in value.items() if key not in skipped}
            return [subset(item) for item in value] if isinstance(value, list) else value
        source = subset(source)
    return clean(source)


def schema_json(model):
    return json.dumps(wire_schema(model), ensure_ascii=False, separators=(",", ":"))


def structured_prompt(system, schema, *, include_schema=True, native=False):
    if native:
        return system + "\nReturn the final answer as one JSON object."
    schema_text = schema_json(schema) if include_schema else json.dumps(schema.__name__)
    return system + "\nReturn one JSON object. Escape line breaks in strings.\n" + schema_text


def object_chunks(text):
    start, closing, quoted, escaped = None, [], False, False
    for index, char in enumerate(text):
        if start is None:
            if char == "{":
                start, closing = index, ["}"]
            continue
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "{[":
            closing.append("}" if char == "{" else "]")
        elif char in "}]":
            if char != closing[-1]:
                return
            closing.pop()
            if not closing:
                yield text[start:index + 1]
                start = None


_TRAILING = re.compile(r'("(?:\\.|[^"\\])*")|,(\s*[}\]])', re.S)


def no_duplicate_keys(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("Duplicate JSON property")
        result[key] = value
    return result


def validation_fields(error, model):
    issues = []
    for item in error.errors(include_input=False, include_context=False, include_url=False)[:8]:
        path = ".".join(str(part) for part in item["loc"]
                        if isinstance(part, int) or re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,35}", str(part)))
        path = path.split(".")[0] if path.split(".")[0] not in model.model_fields else path
        if path.split(".")[0] not in model.model_fields:
            path = ""
        issues.append(f"{path or 'response'} · {item['type']}")
    return issues


def parse_structured(reply, model):
    reason = reply.finish_reason
    if reason in {"content_filter", "safety", "blocked", "tool_calls", "refusal"}:
        raise ProviderError("The provider did not return a usable final answer. Check the model and request.")
    problems = ["A complete JSON object is required."]
    text = final_text(reply.text)
    for chunk in object_chunks(text):
        try:
            value = json.loads(chunk, object_pairs_hook=no_duplicate_keys, strict=False)
        except ValueError:
            fixed = _TRAILING.sub(lambda match: match[1] or match[2], chunk)
            try:
                value = json.loads(fixed, object_pairs_hook=no_duplicate_keys, strict=False)
            except ValueError:
                problems = ["Invalid JSON syntax or duplicate properties."]
                continue
        try:
            return model.model_validate(value)
        except ValidationError as error:
            problems = validation_fields(error, model)
    raise StructuredOutputError(problems, finish_reason=reason)
