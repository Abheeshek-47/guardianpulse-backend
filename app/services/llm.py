"""Thin client for a local Ollama server (free, runs on the laptop, no API key).

Every call returns None on any problem (Ollama not running, timeout, invalid JSON, JSON that
fails validation). Callers must then use their rule-based or template fallback, so an alert
never depends on the model.
"""
import json
import logging
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.config import get_settings

log = logging.getLogger("guardianpulse.llm")
T = TypeVar("T", bound=BaseModel)


def chat_json(system: str, user: str, schema: type[T], timeout: float | None = None) -> tuple[T | None, str | None]:
    """Ask the model for JSON matching `schema`. Returns (parsed, error)."""
    s = get_settings()
    if not s.llm_enabled:
        return None, "llm disabled"
    body = {
        "model": s.ollama_model,
        "stream": False,
        # Ollama >= 0.5 accepts a JSON schema here and constrains the output to it.
        "format": schema.model_json_schema(),
        "options": {"temperature": 0},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    try:
        r = httpx.post(f"{s.ollama_url.rstrip('/')}/api/chat", json=body, timeout=timeout or s.llm_timeout_seconds)
        r.raise_for_status()
        content = r.json()["message"]["content"]
        return schema.model_validate(json.loads(content)), None
    except (httpx.HTTPError, KeyError, TypeError, json.JSONDecodeError) as e:
        log.warning("LLM call failed: %s", e)
        return None, f"llm error: {type(e).__name__}"
    except ValidationError as e:
        log.warning("LLM output failed validation: %s", e)
        return None, "llm output failed validation"


def health() -> dict:
    s = get_settings()
    if not s.llm_enabled:
        return {"enabled": False}
    try:
        r = httpx.get(f"{s.ollama_url.rstrip('/')}/api/tags", timeout=2)
        r.raise_for_status()
        names = [m.get("name") for m in r.json().get("models", [])]
        return {"enabled": True, "reachable": True, "model": s.ollama_model, "model_pulled": s.ollama_model in names}
    except httpx.HTTPError:
        return {"enabled": True, "reachable": False, "model": s.ollama_model}
