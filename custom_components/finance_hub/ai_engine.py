"""Provider-agnostic HA AI engine supporting ha-omniroute, conversation, and ai_task entities."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

_LOGGER = logging.getLogger(__name__)


def extract_json_object(raw: str) -> dict[str, Any]:
    """Extract a JSON object from LLM text, tolerating fences and minor formatting noise."""
    cleaned = str(raw or "").strip()
    if not cleaned:
        return {}
    if cleaned.startswith("```"):
        cleaned = re.sub(
            r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE | re.DOTALL
        ).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        _LOGGER.debug("Failed to parse JSON from AI response (len=%d)", len(cleaned))
        return {}


async def async_call_ha_ai(
    hass: Any,
    entity_id: str,
    prompt: str,
    *,
    task_name: str = "finance_hub_insight",
    language: str = "de",
) -> str | None:
    """Invoke an HA native conversation.* or ai_task.* entity and return text output."""
    eid = str(entity_id or "").strip()
    if not eid:
        return None
    domain = eid.split(".", 1)[0] if "." in eid else ""
    try:
        if domain == "ai_task":
            resp = await hass.services.async_call(
                "ai_task",
                "generate_data",
                {"entity_id": eid, "task_name": task_name, "instructions": prompt},
                blocking=True,
                return_response=True,
            )
            if isinstance(resp, dict):
                data = resp.get("data")
                if isinstance(data, str):
                    return data
                if isinstance(data, dict):
                    return json.dumps(data, ensure_ascii=False)
            return None
        if domain == "conversation":
            resp = await hass.services.async_call(
                "conversation",
                "process",
                {"agent_id": eid, "text": prompt, "language": language},
                blocking=True,
                return_response=True,
            )
            if isinstance(resp, dict):
                speech = (resp.get("response") or {}).get("speech") or {}
                plain = speech.get("plain") or {}
                text = plain.get("speech")
                if isinstance(text, str) and text.strip():
                    return text
            return None
        _LOGGER.warning(
            "Unsupported AI entity domain for %s (use conversation.* or ai_task.*)", eid
        )
        return None
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("Finance Hub AI call failed for %s: %s", eid, exc)
        return None


async def async_call_ha_ai_json(
    hass: Any,
    entity_id: str,
    prompt: str,
    *,
    task_name: str = "finance_hub_json",
    language: str = "de",
) -> dict[str, Any]:
    """Invoke an HA AI entity and parse a strict JSON object response."""
    raw = await async_call_ha_ai(
        hass, entity_id, prompt, task_name=task_name, language=language
    )
    if not raw:
        return {}
    return extract_json_object(raw)
