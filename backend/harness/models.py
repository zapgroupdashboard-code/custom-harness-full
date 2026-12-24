"""The models people can pick in the app.

To add one, copy an entry and change it. The key is the OpenRouter model ID
(see https://openrouter.ai/models); the model must support tool calling.
Restart the backend after editing this file.

Each entry has:
    name         shown in the picker
    provider     groups the picker
    description  one short line, shown in Settings
    cost         "low", "medium" or "high", relative to the others here

The default for new users is MODEL in config.py, which must be listed here.
"""

from typing import Literal, TypedDict


class ModelInfo(TypedDict):
    name: str
    provider: str
    description: str
    cost: Literal["low", "medium", "high"]


MODELS: dict[str, ModelInfo] = {
    # -- OpenAI --
    "openai/gpt-4o-mini": {
        "name": "GPT-4o mini",
        "provider": "OpenAI",
        "description": "Older and small. Fine for simple tasks.",
        "cost": "low",
    },
    "openai/gpt-6.1-terra": {
        "name": "GPT-6.1 Terra",
        "provider": "OpenAI",
        "description": "Mid-priced model for everyday work.",
        "cost": "medium",
    },
    "openai/gpt-6.2-sol": {
        "name": "GPT-6.2 Sol",
        "provider": "OpenAI",
        "description": "Larger model for harder coding tasks.",
        "cost": "medium",
    },
    # -- Anthropic --
    "anthropic/claude-haiku-5.5": {
        "name": "Claude Haiku 5.5",
        "provider": "Anthropic",
        "description": "Small and inexpensive.",
        "cost": "low",
    },
    "anthropic/claude-sonnet-5.6": {
        "name": "Claude Sonnet 5.6",
        "provider": "Anthropic",
        "description": "Balanced model for coding and longer tasks.",
        "cost": "medium",
    },
    "anthropic/claude-opus-5.6": {
        "name": "Claude Opus 5.6",
        "provider": "Anthropic",
        "description": "For the hardest tasks. The most expensive here.",
        "cost": "high",
    },
    # -- Google --
    "google/gemini-3.8-flash": {
        "name": "Gemini 3.8 Flash",
        "provider": "Google",
        "description": "Mid-priced model for everyday work.",
        "cost": "medium",
    },
    "google/gemini-4-neon": {
        "name": "Gemini 4 Neon",
        "provider": "Google",
        "description": "Fast model for coding and agent work.",
        "cost": "high",
    },
    # -- DeepSeek --
    "deepseek/deepseek-v4.1-flash": {
        "name": "DeepSeek V4.1 Flash",
        "provider": "DeepSeek",
        "description": "Inexpensive open model.",
        "cost": "low",
    },
    # -- Mistral --
    "mistralai/mistral-5-flash": {
        "name": "Mistral 5 Flash",
        "provider": "Mistral",
        "description": "Inexpensive model for simple tasks.",
        "cost": "low",
    },
    # -- Qwen --
    "qwen/qwen3.8-flash": {
        "name": "Qwen3.8 Flash",
        "provider": "Qwen",
        "description": "Inexpensive model for simple tasks.",
        "cost": "low",
    },
}
