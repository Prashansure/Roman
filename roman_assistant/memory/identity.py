"""Small, deterministic rules for separating Roman and user identity."""

from __future__ import annotations

import re
from typing import Any


_NAME_CORRECTION = re.compile(
    r"\bmy\s+name\s+(?:is\s+not|isn't)\b.*?\b(?:it\s+is|it's)\s+(.+?)(?=[.!?,;]|\s+(?:and|but|because)\b|$)",
    re.IGNORECASE,
)
_NAME_STATEMENT = re.compile(
    r"\bmy\s+name\s+is\s+(.+?)(?=[.!?,;]|\s+(?:and|but|because)\b|$)",
    re.IGNORECASE,
)
_USER_IDENTITY_QUESTION = re.compile(
    r"\b(?:my\s+name|who\s+am\s+i|do\s+you\s+know\s+my\s+name)\b",
    re.IGNORECASE,
)
_ASSISTANT_IDENTITY_QUESTION = re.compile(r"\b(?:your\s+name|who\s+are\s+you)\b", re.IGNORECASE)


def extract_explicit_user_name(text: str) -> str | None:
    """Return a name only when the user explicitly says "my name is ..."."""

    if not isinstance(text, str):
        return None
    match = _NAME_CORRECTION.search(text) or _NAME_STATEMENT.search(text)
    if not match:
        return None
    name = match.group(1).strip().strip("\"'“”‘’ ")
    if not name or len(name) > 100 or any(char.isdigit() for char in name):
        return None
    if name.casefold() in {"what", "unknown", "not", "isn't", "is not"} or name.casefold().startswith("not "):
        return None
    return name


def is_user_identity_question(text: str) -> bool:
    """Identify personal-name questions without matching assistant-name asks."""

    return isinstance(text, str) and bool(_USER_IDENTITY_QUESTION.search(text))


def identity_response(text: str, *, user_name: str | None, assistant_name: str) -> str | None:
    """Answer direct identity questions from configured/profile facts only."""

    if not isinstance(text, str):
        return None
    if _ASSISTANT_IDENTITY_QUESTION.search(text):
        return f"I'm {assistant_name}."
    if is_user_identity_question(text):
        if isinstance(user_name, str) and user_name.strip():
            return f"Your name is {user_name.strip()}."
        return "I don't know your name yet."
    return None


def filter_identity_extraction(extraction: Any) -> Any:
    """Keep model extraction from storing identity guesses or transient junk."""

    if not isinstance(extraction, dict) or not isinstance(extraction.get("memories"), list):
        return extraction
    filtered = dict(extraction)
    filtered["memories"] = []
    identity_keys = {"name", "user name", "assistant name", "full name", "first name"}
    transient_keys = {"question", "query", "prompt", "answer"}
    junk_values = {"undefined", "unknown", "none", "null", "n/a", "not available"}
    question_starts = ("what ", "who ", "why ", "how ", "when ", "where ", "did i ")
    for item in extraction["memories"]:
        if not isinstance(item, dict):
            continue
        category = item.get("category")
        key = item.get("key")
        value = item.get("value")
        if not isinstance(key, str) or not isinstance(value, str):
            continue
        normalized_key = key.strip().casefold().replace("_", " ").replace("-", " ")
        normalized_value = " ".join(value.casefold().split())
        if not normalized_key or not normalized_value or normalized_value in junk_values:
            continue
        if category == "assistant":
            # Roman's identity is configured, not learned from its own output.
            continue
        if category in ("user", "assistant") and normalized_key in identity_keys:
            continue
        if normalized_key in transient_keys:
            continue
        if normalized_value.endswith("?") or normalized_value.startswith(question_starts):
            continue
        if normalized_value.startswith(("forget ", "delete ", "remove ")):
            continue
        filtered["memories"].append(item)
    if not filtered["memories"]:
        filtered["should_remember"] = False
    return filtered
