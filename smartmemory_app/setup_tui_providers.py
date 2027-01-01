"""The provider lists of the full-screen setup and their rows."""

from __future__ import annotations

from textual.markup import escape
from textual.widgets.option_list import Option

from smartmemory_app.setup_questions import choices_with_stored

LLM_PROVIDERS = [
    ("groq", "Free tier, fast inference (recommended)"),
    ("claude-agent", "Claude Agent SDK, OAuth (no API key)"),
    ("openai", "OpenAI API"),
    ("anthropic", "Anthropic API"),
    ("gemini", "Google Gemini API"),
    ("ollama", "Local, free (llama3.1, mistral)"),
    ("lmstudio", "Local, OpenAI-compatible endpoint"),
    ("none", "EntityRuler only (very limited)"),
]

EMBEDDING_PROVIDERS = [
    ("local", "Built-in (no API key needed)"),
    ("openai", "OpenAI embeddings (1536-dim)"),
    ("ollama", "Local Ollama embeddings"),
]

STORED_LABEL = "Your stored provider"


def provider_options(
    providers: list[tuple[str, str]], stored: str, width: int
) -> tuple[list[str], list[Option]]:
    """The ids and rows of a provider list, with the stored provider on it."""
    known = dict(providers)
    ids = choices_with_stored(list(known), stored)
    rows = [
        Option(f"{escape(pid):<{width}s} {known.get(pid, STORED_LABEL)}", id=pid)
        for pid in ids
    ]
    return ids, rows
