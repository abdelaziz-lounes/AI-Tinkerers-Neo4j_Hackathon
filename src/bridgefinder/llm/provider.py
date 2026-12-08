"""LLM provider abstraction.

* ``AnthropicProvider`` - official ``anthropic`` SDK, Claude Opus 5.5 by default, structured
  JSON output (``output_config.format``) and server-side refusal fallbacks enabled.
* ``OpenAIProvider`` - official ``openai`` SDK, JSON mode; the model must be configured.
* No provider -> ``None``: callers use the clearly labelled deterministic synthesis.

Only the *presence* of credential environment variables is inspected; values are never read
into logs or the UI.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Protocol

from ..config import Settings


class LLMError(RuntimeError):
    """The model call failed or returned unusable output; callers fall back deterministically."""


class LLMProvider(Protocol):
    name: str
    model: str

    def complete_json(self, system: str, user: str, schema: dict, *, max_tokens: int = 16000) -> dict: ...


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, model: str = "claude-opus-5-5", client=None) -> None:
        import anthropic

        self._sdk = anthropic
        self.model = model
        self.client = client or anthropic.Anthropic()

    def complete_json(self, system: str, user: str, schema: dict, *, max_tokens: int = 16000) -> dict:
        sdk = self._sdk
        try:
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except sdk.AuthenticationError as exc:
            raise LLMError("Anthropic authentication failed - check ANTHROPIC_API_KEY") from exc
        except sdk.PermissionDeniedError as exc:
            raise LLMError("Anthropic credential lacks permission for this model") from exc
        except sdk.NotFoundError as exc:
            raise LLMError(f"Anthropic model not found: {self.model}") from exc
        except sdk.RateLimitError as exc:
            raise LLMError("Anthropic rate limit reached (after SDK retries)") from exc
        except sdk.BadRequestError as exc:
            raise LLMError(f"Anthropic rejected the request: {exc.message}") from exc
        except sdk.APIStatusError as exc:
            raise LLMError(f"Anthropic API error {exc.status_code}") from exc
        except sdk.APIConnectionError as exc:
            raise LLMError("Could not reach the Anthropic API") from exc

        if response.stop_reason == "refusal":
            raise LLMError("The model declined this request")
        if response.stop_reason == "max_tokens":
            raise LLMError("The model output was truncated (max_tokens)")
        text = next((b.text for b in response.content if getattr(b, "type", None) == "text"), None)
        if not text:
            raise LLMError("The model returned no text block")
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMError("The model returned invalid JSON") from exc


class OpenAIProvider:
    name = "openai"

    def __init__(self, model: str, client=None) -> None:
        from openai import OpenAI

        self.model = model
        self.client = client or OpenAI()

    def complete_json(self, system: str, user: str, schema: dict, *, max_tokens: int = 16000) -> dict:
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system + "\nRespond with a single JSON object matching this JSON schema:\n"
                     + json.dumps(schema)},
                    {"role": "user", "content": user},
                ],
                response_format={"type": "json_object"},
            )
        except Exception as exc:  # openai's typed errors vary by version; never leak details
            raise LLMError(f"OpenAI request failed ({type(exc).__name__})") from exc
        text = response.choices[0].message.content if response.choices else None
        if not text:
            raise LLMError("OpenAI returned no content")
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMError("OpenAI returned invalid JSON") from exc


@dataclass
class ProviderStatus:
    provider: LLMProvider | None
    label: str
    detail: str


def _has(name: str) -> bool:
    return bool(os.environ.get(name, "").strip())


def get_provider(settings: Settings) -> ProviderStatus:
    """Pick the configured provider. ``auto`` uses Anthropic if ANTHROPIC_API_KEY is set, else
    OpenAI if OPENAI_API_KEY and BRIDGEFINDER_OPENAI_MODEL are set, else deterministic mode."""
    choice = settings.llm_provider
    deterministic = ProviderStatus(None, "Deterministic synthesis",
                                   "No LLM credentials configured: answers are assembled from graph evidence by rules.")
    if choice == "none":
        return ProviderStatus(None, "Deterministic synthesis", "LLM disabled by BRIDGEFINDER_LLM_PROVIDER=none.")

    want_anthropic = choice == "anthropic" or (choice == "auto" and _has("ANTHROPIC_API_KEY"))
    if want_anthropic:
        try:
            return ProviderStatus(AnthropicProvider(settings.anthropic_model), f"Claude ({settings.anthropic_model})",
                                  "Anthropic SDK with structured JSON output and evidence-id validation.")
        except ImportError:
            return ProviderStatus(None, "Deterministic synthesis", "ANTHROPIC credentials found but the 'anthropic' package is not installed.")
        except Exception as exc:
            return ProviderStatus(None, "Deterministic synthesis", f"Anthropic client unavailable ({type(exc).__name__}).")

    want_openai = choice == "openai" or (choice == "auto" and _has("OPENAI_API_KEY"))
    if want_openai:
        if not settings.openai_model:
            return ProviderStatus(None, "Deterministic synthesis", "OPENAI_API_KEY found but BRIDGEFINDER_OPENAI_MODEL is not set.")
        try:
            return ProviderStatus(OpenAIProvider(settings.openai_model), f"OpenAI ({settings.openai_model})",
                                  "OpenAI SDK JSON mode with evidence-id validation.")
        except ImportError:
            return ProviderStatus(None, "Deterministic synthesis", "OPENAI credentials found but the 'openai' package is not installed.")
        except Exception as exc:
            return ProviderStatus(None, "Deterministic synthesis", f"OpenAI client unavailable ({type(exc).__name__}).")
    return deterministic
