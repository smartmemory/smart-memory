"""What ``sm setup`` asks, and what a run that cannot ask needs instead.

The text questions of local mode, the model lists of the full-screen setup and the
check that stops an unattended run before it writes anything. Every question shows
the stored value, and Enter keeps it.
"""

from __future__ import annotations

import logging
import os
import sys

import click

from smartmemory_app import console as _console
from smartmemory_app.lite_extra import LITE_INSTALL_CMD

logger = logging.getLogger("smartmemory_app.setup")  # these were setup.py's lines

# Shown wherever the local model choice is made (click prompt and TUI model screen).
NO_LOCAL_MODEL_NOTE = (
    "No local model chosen: SmartMemory will not use your local model for extraction "
    "until you add one. Add it later with: sm config llm_model <model name>"
)


def _prompt_local_model(provider: str, current: str = "") -> str:
    """Ask which local model to use. Enter keeps ``current``, stored as "" for none."""
    default = current or "none"
    click.echo(f"\nWhich {provider} model should SmartMemory use? Default: {default}.")
    click.echo(f"  {NO_LOCAL_MODEL_NOTE}")
    choice = click.prompt("Local model name", default=default).strip()
    return "" if choice.lower() == "none" else choice


# SETUP-RESUMABLE-1: what ``sm setup --yes`` answers to every local question.
LOCAL_DEFAULTS = {
    "mode": "local",
    "coreference": False,
    "llm_provider": "groq",
    "llm_model": "",
    "embedding_provider": "local",
    "spacy_model": "en_core_web_sm",
    "data_dir": "~/.smartmemory",
}


def stored_mode() -> str | None:
    """The mode the config file holds, never the environment's."""
    from smartmemory_app.config import load_config

    return load_config(apply_env=False).mode


def stored_api_key(api_url: str) -> str:
    """The kept API key, only for the service URL it was stored for. "" when none."""
    from smartmemory_app.config import get_api_key, load_config

    cfg = load_config(apply_env=False)
    if not cfg.api_key_set or cfg.api_url.rstrip("/") != api_url.rstrip("/"):
        return ""
    return get_api_key()


def unattended_key(
    mode: str | None, api_key: str | None, api_url: str | None, yes: bool
):
    """The key a run that does not ask will use. Stops at once when an answer is missing.

    Called before anything is written. Returns ``api_key`` unchanged when the run can ask.
    """
    if not yes and _console.can_ask():
        return api_key
    why = (
        "with --yes" if yes else "in a run that cannot ask (no terminal, or CI is set)"
    )
    if mode is None:
        raise click.ClickException(
            f"Setup {why} needs to be told the mode.\n"
            "Missing: --mode (local or remote). A local run also needs --yes to take "
            "the defaults, a remote run --api-key KEY."
        )
    if mode == "local":
        if yes or stored_mode() == "local":
            return api_key
        raise click.ClickException(
            f"Local setup {why} has no stored choices to keep.\n"
            "Missing: coreference, LLM provider, embedding provider, spaCy model and "
            "data folder.\nFix: add --yes to take the defaults, "
            "or run sm setup in a terminal."
        )
    if api_key or os.environ.get("SMARTMEMORY_API_KEY"):
        return api_key
    from smartmemory_app.setup import _remote_api_url

    if kept := stored_api_key(_remote_api_url(api_url)):
        return kept
    raise click.ClickException(
        f"Remote setup {why} needs an API key.\n"
        "Fix: run sm setup --mode remote --yes --api-key KEY\n"
        "A SMARTMEMORY_API_KEY from your shell counts after: "
        "sm env set SMARTMEMORY_API_KEY use\n"
        f"Or, to run it on this machine: {LITE_INSTALL_CMD}, "
        "then run sm setup and pick Local"
    )


def prompt_api_key(api_url: str) -> str:
    """Ask for the API key. With one stored for this URL, Enter keeps it."""
    kept = stored_api_key(api_url)
    if kept and not _console.can_ask():
        return kept
    return click.prompt(
        "SmartMemory API key" + (" (Enter keeps the stored one)" if kept else ""),
        default=kept or None,
        show_default=False,
        hide_input=True,
    )


def choices_with_stored(values: list[str], stored: str) -> list[str]:
    """The choices of a setup question, in both forms of setup.

    A stored value that is not one of them comes first, so Enter keeps it.
    """
    return values if stored in values else [stored, *values]


def _ask_local_choices() -> dict:
    """The local-mode questions. Returns the choices (an LLM key goes to its store).

    Each question shows the stored value, and Enter keeps it.
    """
    from smartmemory_app.config import LOCAL_MODEL_PROVIDERS
    from smartmemory_app.setup import (
        _masked_key_hint,
        _persist_env_var,
        _read_env_from_profile,
        keyring_disabled,
        redact_credentials,
        set_secret,
    )
    from smartmemory_app.setup_run import stored_local_choices

    stored = stored_local_choices()
    now = {**LOCAL_DEFAULTS, **stored}

    coref = click.confirm(
        "\nEnable coreference resolution? "
        "(downloads ~500MB fastcoref model on first run)",
        default=bool(now["coreference"]),
    )
    click.echo("\nSmartMemory needs an LLM to extract entities and relationships.")
    click.echo("  groq         free tier, fast inference (recommended)")
    click.echo("  claude-agent Claude Agent SDK, OAuth (no API key)")
    click.echo("  anthropic    Anthropic API (ANTHROPIC_API_KEY)")
    click.echo("  openai       OpenAI API (OPENAI_API_KEY)")
    click.echo("  gemini       Google Gemini API (GEMINI_API_KEY)")
    click.echo("  ollama       free, local (llama3.1, mistral)")
    click.echo("  lmstudio     local, OpenAI-compatible endpoint")
    click.echo("  none         EntityRuler only (very limited)")
    from smartmemory_app.config import LLM_PROVIDER_TABLE

    llm = click.prompt(
        "LLM provider",
        default=now["llm_provider"],
        type=click.Choice(
            choices_with_stored(list(LLM_PROVIDER_TABLE), now["llm_provider"]),
            case_sensitive=False,
        ),
    ).lower()

    # Prompt for API key if the provider needs one
    from smartmemory_app.config import LLM_PROVIDER_KEY_ENV as _LLM_KEY_ENVVAR

    llm_model = ""
    if llm in LOCAL_MODEL_PROVIDERS:
        current = now["llm_model"] if llm == now["llm_provider"] else ""
        llm_model = _prompt_local_model(llm, current)
    key_envvar = _LLM_KEY_ENVVAR.get(llm)
    if key_envvar:
        # Check env, then keychain, then shell profile
        existing = os.environ.get(key_envvar, "").strip()
        if not existing and not keyring_disabled():
            try:
                import keyring

                existing = (
                    keyring.get_password("smartmemory", key_envvar) or ""
                ).strip()
                if existing:
                    os.environ[key_envvar] = existing  # load into current process
            except Exception:
                pass
        if not existing:
            # Try reading from shell profile as last resort
            existing = _read_env_from_profile(key_envvar)
            if existing:
                os.environ[key_envvar] = existing
        if existing:
            api_key = click.prompt(
                f"\n{key_envvar} ({_masked_key_hint(existing)}). Press Enter to keep, or paste new key",
                default="",
                hide_input=True,
            )
        else:
            api_key = click.prompt(
                f"\n{key_envvar} not set. Enter your API key (Enter to skip)",
                default="",
                hide_input=True,
            )
        if api_key.strip():
            _persist_env_var(key_envvar, api_key.strip())
            # Windows persistence and shell guidance are handled above.
            if sys.platform != "win32":
                try:
                    if set_secret(key_envvar, api_key.strip()):
                        click.echo("  Also stored in OS keychain.")
                    else:
                        click.echo(
                            "  OS keychain disabled. Key kept in your shell profile only."
                        )
                except Exception as exc:
                    logger.warning(
                        "OS credential store unavailable, using shell profile: %s",
                        redact_credentials(str(exc), (api_key.strip(),)),
                    )

    embedding = click.prompt(
        "Embedding provider? (local / openai / ollama)",
        default=now["embedding_provider"],
    )

    click.echo("\nspaCy model (used for entity extraction):")
    click.echo("  sm  15MB, fast, good for most use cases")
    click.echo("  md  45MB, better NER accuracy")
    click.echo("  lg  590MB, best accuracy, slower to download")
    sizes = ["sm", "md", "lg"]
    size = now["spacy_model"].removeprefix("en_core_web_")
    spacy_size = click.prompt(
        "Which size?",
        type=click.Choice(choices_with_stored(sizes, size), case_sensitive=False),
        default=size,
    )
    if spacy_size == size:
        spacy_model = now["spacy_model"]
    else:
        spacy_model = f"en_core_web_{spacy_size}"

    data_dir = click.prompt("Default data directory", default=now["data_dir"])
    return {
        "mode": "local",
        "coreference": coref,
        "llm_provider": llm,
        "llm_model": llm_model,
        "embedding_provider": embedding,
        "spacy_model": spacy_model,
        "data_dir": data_dir,
    }


# ── Model discovery ───────────────────────────────────────────────────────


async def _discover_models(provider: str) -> list[dict]:
    """Fetch available models from local/API provider."""
    import httpx

    try:
        async with httpx.AsyncClient(timeout=5) as client:
            if provider == "ollama":
                r = await client.get("http://localhost:11434/api/tags")
                r.raise_for_status()
                models = r.json().get("models", [])
                return [
                    {"name": m["name"], "size": _format_size(m.get("size", 0))}
                    for m in models
                ]
            elif provider == "lmstudio":
                r = await client.get("http://localhost:1234/v1/models")
                r.raise_for_status()
                return [{"name": m["id"]} for m in r.json().get("data", [])]
    except Exception:
        pass
    return []


def _format_size(size_bytes: int) -> str:
    """Format byte count as human-readable (e.g., 4.7 GB)."""
    if size_bytes <= 0:
        return ""
    gb = size_bytes / (1024**3)
    if gb >= 1:
        return f"{gb:.1f} GB"
    mb = size_bytes / (1024**2)
    return f"{mb:.0f} MB"
