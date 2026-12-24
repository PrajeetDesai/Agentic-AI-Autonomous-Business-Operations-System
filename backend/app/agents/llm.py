"""Configurable LLM providers with Pydantic-validated structured outputs.

Providers:
  * mock      – built-in deterministic heuristic engine (no credentials, fully offline)
  * anthropic – Claude via the official Anthropic SDK (structured outputs with ``messages.parse``)
  * openai    – OpenAI (or any OpenAI-compatible endpoint) via its REST API in JSON mode
  * ollama    – local models served by Ollama

Every LLM response is validated against a Pydantic schema. When a call fails (missing
credentials, network error, refusal, invalid output) the service falls back to the heuristic
engine if ``ai.fallback_to_mock`` is enabled, and records why in the call metadata.
"""
from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Optional, TypeVar

import httpx
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services import settings_service

logger = logging.getLogger("opspilot.ai")
T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    """Raised when an LLM provider cannot produce a valid structured result."""


@dataclass
class AICallMeta:
    task: str
    provider: str
    model: str
    used_fallback: bool = False
    error: Optional[str] = None
    duration_ms: float = 0.0
    input_truncated: bool = False

    def as_dict(self) -> dict:
        return asdict(self)


def _schema_instructions(schema: type[BaseModel]) -> str:
    return (
        "Respond ONLY with a single JSON object that validates against this JSON Schema. "
        "Use ISO dates (YYYY-MM-DD) for every date field and null when unknown.\n"
        f"{json.dumps(schema.model_json_schema(), separators=(',', ':'))}"
    )


def _parse_json_object(text: str) -> dict:
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise LLMError("Model response did not contain a JSON object")
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise LLMError(f"Model returned invalid JSON: {exc}") from exc


class BaseLLMProvider:
    name = "base"

    def __init__(self, model: str, timeout: float) -> None:
        self.model = model
        self.timeout = timeout

    @classmethod
    def credential_status(cls) -> tuple[bool, str]:
        return True, "No credentials required"

    def generate(self, system: str, prompt: str, schema: type[T]) -> T:  # pragma: no cover - interface
        raise NotImplementedError


class AnthropicProvider(BaseLLMProvider):
    """Claude via the official Anthropic Python SDK."""

    name = "anthropic"
    # Models that accept server-side refusal fallbacks (beta "server-side-fallback-2026-07-01").
    FALLBACK_CAPABLE = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}

    def __init__(self, model: str, timeout: float) -> None:
        super().__init__(model, timeout)
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise LLMError("The 'anthropic' package is not installed. Run: pip install anthropic") from exc
        self._sdk = anthropic
        # Credentials resolve from ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN or an `ant auth login` profile.
        self._client = anthropic.Anthropic(timeout=timeout, max_retries=2)

    @classmethod
    def credential_status(cls) -> tuple[bool, str]:
        if os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"):
            return True, "Anthropic credentials found in the environment"
        profile_dir = Path.home() / ".config" / "anthropic"
        if os.getenv("ANTHROPIC_PROFILE") or (profile_dir.is_dir() and any(profile_dir.iterdir())):
            return True, "Using the Anthropic sign-in profile created by `ant auth login`"
        return False, "Run `ant auth login` (or set ANTHROPIC_API_KEY) to use Claude"

    def generate(self, system: str, prompt: str, schema: type[T]) -> T:
        sdk = self._sdk
        kwargs: dict = {
            "model": self.model,
            "max_tokens": 16000,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
            "output_format": schema,
            # Classification / extraction workloads do well at low effort.
            "output_config": {"effort": "low"},
        }
        try:
            if self.model in self.FALLBACK_CAPABLE:
                response = self._client.beta.messages.parse(
                    **kwargs, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
            else:
                response = self._client.messages.parse(**kwargs)
        except sdk.AuthenticationError as exc:
            raise LLMError("Anthropic authentication failed – run `ant auth login` or set ANTHROPIC_API_KEY") from exc
        except sdk.RateLimitError as exc:
            raise LLMError("Anthropic rate limit reached – try again shortly") from exc
        except sdk.APIStatusError as exc:
            raise LLMError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        except sdk.APIConnectionError as exc:
            raise LLMError("Could not reach the Anthropic API") from exc

        if response.stop_reason == "refusal":
            raise LLMError("The model declined this request")
        if response.stop_reason == "max_tokens":
            raise LLMError("The model response was truncated (max_tokens reached)")
        parsed = response.parsed_output
        if parsed is None:
            raise LLMError("The model did not return structured output")
        # Re-validate through our schema so normalising validators always run.
        return schema.model_validate(parsed.model_dump() if isinstance(parsed, BaseModel) else parsed)


class OpenAIProvider(BaseLLMProvider):
    """OpenAI chat completions (works with OpenAI-compatible servers via OPENAI_BASE_URL)."""

    name = "openai"

    @classmethod
    def credential_status(cls) -> tuple[bool, str]:
        if os.getenv("OPENAI_API_KEY"):
            return True, "OPENAI_API_KEY found in the environment"
        return False, "Set OPENAI_API_KEY to use OpenAI"

    def generate(self, system: str, prompt: str, schema: type[T]) -> T:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise LLMError("OPENAI_API_KEY is not set")
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": f"{system}\n\n{_schema_instructions(schema)}"},
                {"role": "user", "content": prompt},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
        }
        try:
            response = httpx.post(f"{settings.OPENAI_BASE_URL.rstrip('/')}/chat/completions", json=body,
                                  headers={"Authorization": f"Bearer {api_key}"}, timeout=self.timeout)
        except httpx.HTTPError as exc:
            raise LLMError(f"Could not reach the OpenAI API: {exc}") from exc
        if response.status_code >= 400:
            raise LLMError(f"OpenAI API error {response.status_code}: {response.text[:300]}")
        try:
            content = response.json()["choices"][0]["message"]["content"]
        except (KeyError, IndexError, ValueError) as exc:
            raise LLMError("Unexpected OpenAI response format") from exc
        return schema.model_validate(_parse_json_object(content))


class OllamaProvider(BaseLLMProvider):
    """Local models served by Ollama (structured output via the `format` JSON schema)."""

    name = "ollama"

    @classmethod
    def credential_status(cls) -> tuple[bool, str]:
        return True, f"Uses the Ollama server at {settings.OLLAMA_BASE_URL}"

    def generate(self, system: str, prompt: str, schema: type[T]) -> T:
        body = {
            "model": self.model,
            "stream": False,
            "format": schema.model_json_schema(),
            "options": {"temperature": 0.2},
            "messages": [
                {"role": "system", "content": f"{system}\n\n{_schema_instructions(schema)}"},
                {"role": "user", "content": prompt},
            ],
        }
        try:
            response = httpx.post(f"{settings.OLLAMA_BASE_URL.rstrip('/')}/api/chat", json=body, timeout=self.timeout)
        except httpx.HTTPError as exc:
            raise LLMError(f"Could not reach Ollama at {settings.OLLAMA_BASE_URL}: {exc}") from exc
        if response.status_code >= 400:
            raise LLMError(f"Ollama error {response.status_code}: {response.text[:300]}")
        try:
            content = response.json()["message"]["content"]
        except (KeyError, ValueError) as exc:
            raise LLMError("Unexpected Ollama response format") from exc
        return schema.model_validate(_parse_json_object(content))


PROVIDER_CLASSES: dict[str, type[BaseLLMProvider]] = {
    "anthropic": AnthropicProvider,
    "openai": OpenAIProvider,
    "ollama": OllamaProvider,
}


def provider_catalog() -> list[dict]:
    catalog = [{"name": "mock", "label": "Mock AI (offline heuristic engine)", "configured": True,
                "message": "Runs locally without any API credentials",
                "default_model": settings_service.DEFAULT_MODELS["mock"]}]
    labels = {"anthropic": "Anthropic Claude", "openai": "OpenAI", "ollama": "Ollama (local models)"}
    for name, cls in PROVIDER_CLASSES.items():
        configured, message = cls.credential_status()
        catalog.append({"name": name, "label": labels[name], "configured": configured, "message": message,
                        "default_model": settings_service.DEFAULT_MODELS[name]})
    return catalog


class AIService:
    """Entry point used by agents for every AI call."""

    def __init__(self, db: Session, force_mock: bool = False) -> None:
        self.provider_name: str = "mock" if force_mock else settings_service.get_setting(db, "ai.provider")
        self.model: str = settings_service.DEFAULT_MODELS["mock"] if force_mock else settings_service.effective_ai_model(db)
        self.fallback_enabled: bool = settings_service.get_setting(db, "ai.fallback_to_mock")
        self.calls: list[AICallMeta] = []
        self._provider: Optional[BaseLLMProvider] = None

    @property
    def is_mock(self) -> bool:
        return self.provider_name == "mock"

    def _get_provider(self) -> BaseLLMProvider:
        if self._provider is None:
            cls = PROVIDER_CLASSES.get(self.provider_name)
            if cls is None:
                raise LLMError(f"Unknown AI provider '{self.provider_name}'")
            self._provider = cls(self.model, settings.AI_TIMEOUT_SECONDS)
        return self._provider

    @staticmethod
    def prepare_text(text: str) -> tuple[str, bool]:
        """Bound prompt size. Truncation is reported in call metadata, never silent."""
        limit = settings.AI_MAX_INPUT_CHARS
        if len(text) <= limit:
            return text, False
        return text[:limit] + "\n\n[Content truncated for analysis]", True

    def structured(self, task: str, system: str, prompt: str, schema: type[T], fallback: Callable[[], T],
                   *, input_truncated: bool = False) -> tuple[T, AICallMeta]:
        started = time.perf_counter()
        meta = AICallMeta(task=task, provider=self.provider_name, model=self.model, input_truncated=input_truncated)
        if self.is_mock:
            result = fallback()
        else:
            try:
                result = self._get_provider().generate(system, prompt, schema)
            except (LLMError, ValidationError, ValueError) as exc:
                message = str(exc).splitlines()[0][:300]
                logger.warning("AI call '%s' via %s failed: %s", task, self.provider_name, message)
                if not self.fallback_enabled:
                    meta.error = message
                    meta.duration_ms = (time.perf_counter() - started) * 1000
                    self.calls.append(meta)
                    raise LLMError(message) from exc
                result = fallback()
                meta.used_fallback = True
                meta.error = message
        meta.duration_ms = round((time.perf_counter() - started) * 1000, 2)
        self.calls.append(meta)
        return result, meta

    @property
    def effective_label(self) -> str:
        return "mock" if self.is_mock else self.provider_name
