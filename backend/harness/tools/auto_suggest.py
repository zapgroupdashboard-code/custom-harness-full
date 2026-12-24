"""Autocomplete tool: Google search suggestions for a keyword.

Mirrors the suggestqueries lookup used by the Express autoComplete
handler: client=firefox, then take the suggestion list from the
second element of the JSON response.
"""

from urllib.parse import urlencode

import httpx

from backend.harness.tools.registry import tool

SUGGEST_URL = "https://suggestqueries.google.com/complete/search"
SUGGEST_TIMEOUT_SEC = 10


def fetch_suggestions(query: str, lang: str = "") -> list[str]:
    """Call Google suggest and return the raw suggestion strings."""
    params = {
        "client": "firefox",
        "q": query,
    }
    language = (lang or "").strip()
    if language:
        params["hl"] = language

    url = f"{SUGGEST_URL}?{urlencode(params)}"
    response = httpx.get(url, timeout=SUGGEST_TIMEOUT_SEC)
    response.raise_for_status()
    payload = response.json()

    if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[1], list):
        raise ValueError("Unexpected suggest response shape.")

    return [str(item) for item in payload[1] if str(item).strip()]


def _format_suggestions(keyword: str, suggestions: list[str]) -> str:
    """Turn the raw suggestion list into text the model can read."""
    lines = [f"### Auto-suggest results for: {keyword}", ""]
    if not suggestions:
        lines.append("(no suggestions returned)")
        return "\n".join(lines)

    for index, suggestion in enumerate(suggestions, start=1):
        lines.append(f"{index}. {suggestion}")
    return "\n".join(lines)


@tool
def auto_suggest(keyword: str, lang: str = "") -> str:
    """Return Google autocomplete suggestions for a keyword.

    Use this when the user wants search-box completions, related query
    phrasings, or popular ways people type a term. This is not a full
    web search — it only returns suggestion strings. Use web_search when
    you need pages, facts, or sources.

    Args:
        keyword: The partial query to complete, for example "alarm clock"
            or a Hebrew prefix. Empty keywords are refused.
        lang: Optional language hint passed as Google's hl parameter,
            for example "en" or "he". Leave empty to let Google choose.

    Returns:
        A numbered list of suggestion strings, or an error message.
    """
    query = (keyword or "").strip()
    if not query:
        return "[auto_suggest error] keyword is empty."

    try:
        suggestions = fetch_suggestions(query, lang)
    except Exception as e:
        return f"[auto_suggest error] Suggest lookup failed: {e}"

    return _format_suggestions(query, suggestions)
