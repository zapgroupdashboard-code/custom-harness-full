"""Question tool: expand a keyword into Google question suggestions.

Only Hebrew and English are supported. For each question prefix the tool
asks Google suggest, waits 500ms, and collects the returned strings.
Hebrew queries are "keyword prefix". English queries are "prefix keyword".
"""

from __future__ import annotations

import time

from backend.harness.tools.auto_suggest import fetch_suggestions
from backend.harness.tools.registry import tool

QUESTION_DELAY_SEC = 0.5

QUESTION_PREFIXES_EN = [
    "who",
    "what",
    "when",
    "where",
    "why",
    "how",
    "which",
    "will",
    "can",
    "are",
    "is",
]

QUESTION_PREFIXES_HE = [
    "מי",
    "מה",
    "מתי",
    "איפה",
    "למה",
    "איך",
    "האם",
    "איזה",
    "כמה",
]


def _search_term(keyword: str, prefix: str, language: str) -> str:
    """Build the suggest query the same way as the Express handler."""
    if language == "he":
        return f"{keyword} {prefix}"
    return f"{prefix} {keyword}"


def _unique(items: list[str]) -> list[str]:
    """Keep first-seen order while dropping duplicate suggestions."""
    seen: set[str] = set()
    unique: list[str] = []
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        unique.append(item)
    return unique


def _format_questions(keyword: str, language: str, suggestions: list[str]) -> str:
    lines = [
        f"### Question suggestions for: {keyword}",
        f"Language: {language}",
        "",
    ]
    if not suggestions:
        lines.append("(no suggestions returned)")
        return "\n".join(lines)

    for index, suggestion in enumerate(suggestions, start=1):
        lines.append(f"{index}. {suggestion}")
    return "\n".join(lines)


@tool
def questions(keyword: str, language: str) -> str:
    """Collect Google question suggestions for a keyword in Hebrew or English.

    Use this when the user wants the questions people ask about a topic,
    such as "why ...", "how ...", "למה ...", or "איך ...". This is not a
    full web search and not a single autocomplete lookup. Use auto_suggest
    for plain completions, and web_search when you need pages or facts.

    Only language "he" and language "en" are supported.

    Args:
        keyword: The topic to expand, for example "alarm clock" or
            "שעון מעורר". Empty keywords are refused.
        language: "he" or "en". Other languages are refused.

    Returns:
        A numbered list of unique suggestion strings, or an error message.
    """
    query = (keyword or "").strip()
    if not query:
        return "[questions error] keyword is empty."

    lang = (language or "").strip().lower()
    if lang not in {"he", "en"}:
        return "[questions error] language must be 'he' or 'en'."

    prefixes = QUESTION_PREFIXES_HE if lang == "he" else QUESTION_PREFIXES_EN
    collected: list[str] = []

    try:
        for index, prefix in enumerate(prefixes):
            term = _search_term(query, prefix, lang)
            collected.extend(fetch_suggestions(term, lang))
            if index < len(prefixes) - 1:
                time.sleep(QUESTION_DELAY_SEC)
    except Exception as e:
        return f"[questions error] Suggest lookup failed: {e}"

    return _format_questions(query, lang, _unique(collected))
