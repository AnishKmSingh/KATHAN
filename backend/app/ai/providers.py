"""LLM providers for structured output (OpenAI or Gemini over HTTPS).

`generate_json` returns the parsed JSON for any JSON schema; `extract` returns a
validated `ExtractionPayload` for claim extraction. API keys come only from
settings (environment variables) and are never logged.
"""

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

import httpx
from pydantic import ValidationError

from app.ai.schema import ExtractionPayload, llm_json_schema
from app.core.config import Settings
from app.core.errors import ServiceUnavailable

PROMPT_DIR = Path(__file__).parent / "prompts"


def render_prompt(name: str, **values: str) -> str:
    template = (PROMPT_DIR / name).read_text(encoding="utf-8")
    for key, value in values.items():
        template = template.replace("{" + key + "}", value)
    return template


class ExtractionProvider(Protocol):
    method: str  # stored on each claim, e.g. "llm:openai"
    label: str

    def extract(self, prompt: str) -> ExtractionPayload: ...

    def generate_json(self, prompt: str, schema: dict, name: str) -> dict: ...


def _parse(content: str, provider: str) -> ExtractionPayload:
    try:
        return ExtractionPayload.model_validate(json.loads(content))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise ServiceUnavailable(f"{provider} returned output that does not match the claim schema: {exc}") from exc


class TemporaryLLMError(ServiceUnavailable):
    """The provider is overloaded (503) or rate-limiting (429): the same request may succeed later."""


TEMPORARY_STATUS = {429, 503}
RETRY_ATTEMPTS = 3  # first try + 2 retries
RETRY_BASE_SECONDS = 2.0  # waits 2 s, then 4 s
sleep = time.sleep  # replaced in tests


def _http_error(provider: str, exc: httpx.HTTPStatusError) -> ServiceUnavailable:
    status = exc.response.status_code
    cls = TemporaryLLMError if status in TEMPORARY_STATUS else ServiceUnavailable
    return cls(f"{provider} API error {status}: {exc.response.text[:300]}")


def with_retries(call: Callable[[], str]) -> str:
    """Run `call`, retrying only temporary errors (429, 503) with exponential backoff."""
    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            return call()
        except TemporaryLLMError as exc:
            if attempt == RETRY_ATTEMPTS:
                raise TemporaryLLMError(f"{exc.message} (gave up after {RETRY_ATTEMPTS} attempts)") from exc
            sleep(RETRY_BASE_SECONDS * 2 ** (attempt - 1))
    raise AssertionError("unreachable")


def _loads(content: str, provider: str) -> dict:
    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ServiceUnavailable(f"{provider} returned output that is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ServiceUnavailable(f"{provider} returned JSON that is not an object.")
    return data


class OpenAIProvider:
    method = "llm:openai"

    def __init__(self, settings: Settings) -> None:
        self._key = settings.openai_api_key.get_secret_value()
        self._model = settings.openai_model
        self._timeout = settings.llm_timeout_seconds
        self.label = f"OpenAI ({self._model})"

    def extract(self, prompt: str) -> ExtractionPayload:
        return _parse(self._content(prompt, llm_json_schema(), "claim_extraction"), "OpenAI")

    def generate_json(self, prompt: str, schema: dict, name: str) -> dict:
        return _loads(with_retries(lambda: self._content(prompt, schema, name)), "OpenAI")

    def _content(self, prompt: str, schema: dict, name: str) -> str:
        body = {
            "model": self._model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": name, "strict": True, "schema": schema},
            },
        }
        try:
            response = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {self._key}"},
                json=body,
                timeout=self._timeout,
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
        except httpx.HTTPStatusError as exc:
            raise _http_error("OpenAI", exc) from exc
        except (httpx.HTTPError, KeyError, IndexError) as exc:
            raise ServiceUnavailable(f"OpenAI API request failed: {exc}") from exc
        return content


def _gemini_schema(schema: dict) -> dict:
    """Gemini's responseSchema uses OpenAPI style: `nullable` instead of type lists."""
    out: dict = {}
    for key, value in schema.items():
        if key == "additionalProperties":
            continue
        if key == "type" and isinstance(value, list):
            out["type"] = next(t for t in value if t != "null")
            out["nullable"] = True
        elif isinstance(value, dict):
            out[key] = _gemini_schema(value) if key != "properties" else {k: _gemini_schema(v) for k, v in value.items()}
        else:
            out[key] = value
    return out


class GeminiProvider:
    method = "llm:gemini"

    def __init__(self, settings: Settings) -> None:
        self._key = settings.gemini_api_key.get_secret_value()
        self._model = settings.gemini_model
        self._timeout = settings.llm_timeout_seconds
        self.label = f"Google Gemini ({self._model})"

    def extract(self, prompt: str) -> ExtractionPayload:
        return _parse(self._content(prompt, llm_json_schema()), "Gemini")

    def generate_json(self, prompt: str, schema: dict, name: str) -> dict:  # noqa: ARG002
        return _loads(with_retries(lambda: self._content(prompt, schema)), "Gemini")

    def _content(self, prompt: str, schema: dict) -> str:
        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
                "responseSchema": _gemini_schema(schema),
            },
        }
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self._model}:generateContent"
        try:
            response = httpx.post(url, headers={"x-goog-api-key": self._key}, json=body, timeout=self._timeout)
            response.raise_for_status()
            content = response.json()["candidates"][0]["content"]["parts"][0]["text"]
        except httpx.HTTPStatusError as exc:
            raise _http_error("Gemini", exc) from exc
        except (httpx.HTTPError, KeyError, IndexError) as exc:
            raise ServiceUnavailable(f"Gemini API request failed: {exc}") from exc
        return content


def get_llm_provider(settings: Settings) -> ExtractionProvider | None:
    """Return the configured LLM provider, or None when no API key is configured."""
    if not settings.llm_configured:
        return None
    if settings.llm_provider == "openai":
        return OpenAIProvider(settings)
    return GeminiProvider(settings)
