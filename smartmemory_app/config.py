"""DIST-LITE-5: Config file, env var overlay, OS keychain integration.

Single canonical config path: ~/.config/smartmemory/config.toml (XDG on Linux/macOS,
%APPDATA%\\smartmemory\\config.toml on Windows). Written by `smartmemory setup`.

API keys use the OS keychain via `keyring`, with a user-only Windows file fallback, never the config file.
The config only stores `api_key_set = true` as a sentinel. The SMARTMEMORY_API_KEY
env var bypasses the keychain entirely — the correct path for CI/Docker.
"""

from __future__ import annotations

import logging
import os
import sys
import tomllib
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import tomli_w


log = logging.getLogger(__name__)

_VALID_MODES = frozenset({"local", "remote"})

# Canonical set of env vars that satisfy "an LLM key is available" for local
# Tier-2 entity extraction + enrichment. Must stay in sync with the key-loading
# list in viewer_server.main() — these are the providers core's litellm routing
# can use. Single source of truth so the daemon (worker start), the ingest
# endpoint (Tier-2 enqueue), the boot banner, and `smartmemory status` all agree.
# Previously each site hardcoded its own GROQ|OPENAI check, so an Anthropic- or
# DeepSeek-only user silently got NO extraction even with a valid key.
LLM_KEY_ENV_VARS = (
    "GROQ_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "DEEPSEEK_API_KEY",
    "GEMINI_API_KEY",
)

# CLI-PROVIDER-ROUTE-1: the one provider table. provider -> (key env var or None, default model or None,
# the hosts a call for that provider may reach). Every site that maps a configured llm_provider to a key, a
# model or an endpoint reads this, so a provider cannot be offered by setup and then mapped to another
# provider's model or endpoint. A model of None means "the user's chosen model" (local servers) or "no LLM"
# (none). Hosts are exact, normalized host names (llm_errors.normalized_host): the send guard allows a cloud
# provider only these (WRAPPER-2.0-LLM-PROVIDER-ROUTE-PORT-1 F1); local servers and none list none here (local
# servers get loopback plus their llm_base_url host, llm_errors.allowed_hosts). Providers absent here are not
# supported.
LLM_PROVIDER_TABLE: dict[str, tuple[str | None, str | None, tuple[str, ...]]] = {
    "groq": (
        "GROQ_API_KEY",
        "openai/gpt-oss-120b",
        ("api.groq.com",),
    ),  # core's Groq default (is_groq_model routes it)
    "openai": (
        "OPENAI_API_KEY",
        None,
        ("api.openai.com", "us.api.openai.com", "eu.api.openai.com"),
    ),  # None: $OPENAI_MODEL or core's gpt-4o-mini (provider_default_model). Hosts: + OpenAI's data-residency hosts
    "anthropic": (
        "ANTHROPIC_API_KEY",
        "claude-haiku-4-5-20251001",
        ("api.anthropic.com",),
    ),  # = core _CLAUDE_ALIAS_TO_MODEL["haiku"]
    "gemini": (
        "GEMINI_API_KEY",
        "gemini/gemini-2.0-flash",
        ("generativelanguage.googleapis.com",),
    ),
    "claude-agent": (
        None,
        "sonnet",
        ("api.anthropic.com",),
    ),  # the Agent SDK alias; without the SDK core expands it to the Anthropic API
    "ollama": (None, None, ()),
    "lmstudio": (None, None, ()),
    "none": (None, None, ()),
}
LLM_PROVIDER_KEY_ENV: dict[str, str] = {
    p: k for p, (k, _m, _h) in LLM_PROVIDER_TABLE.items() if k
}

# CLI-DAEMON-KEY-PRECEDENCE-1: llm_provider -> the one env var that provider reads, for
# loading, health (``llm_key_present``) and the missing-key messages (preflight). Main
# keeps a second copy with deepseek; 2.0 keeps one table (deepseek is not supported
# since CLI-PROVIDER-ROUTE-1, so it is an unknown provider here).
PROVIDER_KEY_ENV = LLM_PROVIDER_KEY_ENV

# Providers that reach their model without a cloud API key (the Claude Agent SDK, or no
# LLM at all) load no stored credential. The local OpenAI-compatible servers join them in
# ``selected_key_names`` (``_LOCAL_OPENAI_PROVIDERS`` is defined just below).
_KEYLESS_PROVIDERS = frozenset({"none", "claude-agent"})


def selected_key_names(cfg) -> tuple[str, ...]:
    """The key env names the configured provider may read: its own, or none.

    Precedence is explicit provider > exported env > keychain > shell profile, and a
    credential is never used for a provider that is not selected (the daemon once loaded
    a stale OPENAI_API_KEY from the keychain while ``llm_provider`` was groq). A provider
    this table does not know keeps every name, as before: guessing "none" there would
    switch off a route that worked.
    """
    provider = (getattr(cfg, "llm_provider", "") or "none").strip().lower()
    if provider in PROVIDER_KEY_ENV:
        return (PROVIDER_KEY_ENV[provider],)
    if provider in _KEYLESS_PROVIDERS or provider in _LOCAL_OPENAI_PROVIDERS:
        return ()
    return LLM_KEY_ENV_VARS


def present_key_names(cfg) -> tuple[str, ...]:
    """The env names that count as "this provider has a key" for health and the ``sm ask`` gate.

    A cloud provider counts only its own key, so a stale key for another provider never
    reports a key present. Every other provider (a local server's placeholder
    ``OPENAI_API_KEY``, claude-agent, an unknown name) keeps the any-key answer.
    """
    provider = (getattr(cfg, "llm_provider", "") or "none").strip().lower()
    if provider in PROVIDER_KEY_ENV:
        return (PROVIDER_KEY_ENV[provider],)
    return LLM_KEY_ENV_VARS


def load_llm_keys_from_stores(cfg=None) -> list[str]:
    """Fill the selected provider's missing key env var from the OS keychain, then the shell profile.

    ``sm setup`` stores keys in both, so the daemon gets them without sourcing a shell
    profile and without a copy in its plist (``viewer_server.main`` calls this at boot;
    the workers it starts inherit its env). Only the provider chosen in the config (or
    ``SMARTMEMORY_LLM_PROVIDER``) is loaded: ``selected_key_names``. A key already
    exported into this process wins and is never replaced. A selected key found nowhere
    logs a WARNING that names it, because a launchd daemon cannot see a key exported
    only in the shell that ran ``sm restart``. Prints names only, never values. Returns
    the names it loaded.
    """
    if cfg is None:
        try:
            cfg = load_config()
        except Exception as exc:
            log.warning(
                "LLM keys not loaded: the config could not be read (%s: %s)",
                type(exc).__name__,
                exc,
            )
            return []
    loaded = []
    names = selected_key_names(cfg)
    for key_name in names:
        if os.environ.get(key_name):
            continue
        try:
            import keyring

            stored = keyring.get_password("smartmemory", key_name)
            if stored:
                os.environ[key_name] = stored
                print(f"  Loaded {key_name} from keychain", flush=True)
                loaded.append(key_name)
                continue
        except Exception:
            pass
        try:
            from smartmemory_app.setup import _read_env_from_profile

            stored = _read_env_from_profile(key_name)
            if stored:
                os.environ[key_name] = stored
                print(f"  Loaded {key_name} from shell profile", flush=True)
                loaded.append(key_name)
                continue
        except Exception:
            pass
        if len(names) == 1:  # one named provider, so the miss is that provider's
            log.warning(
                "LLM provider %s is selected but %s is not set in this process, the OS "
                "keychain or the shell profile, so LLM extraction is off. A key exported "
                "only in your shell does not reach a background service: run sm setup "
                "(it stores the key), then sm restart.",
                (cfg.llm_provider or "").lower(),
                key_name,
            )
    return loaded


# Local OpenAI-compatible LLM servers → default base URL. These speak the OpenAI
# Chat Completions API, so extraction needs NO provider-specific code: the core
# extraction path already routes through the OpenAI client, which honors
# OPENAI_BASE_URL / OPENAI_API_KEY. Picking one of these providers just means
# "the OpenAI path, pointed at localhost" — we translate it in _apply_local_llm_env.
_LOCAL_OPENAI_PROVIDERS = {
    "ollama": "http://localhost:11434/v1",
    "lmstudio": "http://localhost:1234/v1",
    "localai": "http://localhost:8080/v1",
}


# The key a local server's call carries. Local servers ignore auth, but the OpenAI SDK needs a
# non-empty key; the send guard puts it on every local-provider call so an inherited cloud
# OPENAI_API_KEY never reaches a local or LAN server (WRAPPER-2.0-LLM-PROVIDER-ROUTE-PORT-1 F1).
LOCAL_PLACEHOLDER_KEY = "local-llm-no-key"

# Providers where setup asks which local model to use. "none" saves an empty model.
LOCAL_MODEL_PROVIDERS = ("ollama", "lmstudio")

# Said at the end of setup and by `sm status` when a local provider has no model.
NO_LOCAL_MODEL_OFF_LINE = (
    "LLM extraction is off until you pick a model. "
    "Turn it on with: sm config llm_model <model name>"
)


def local_llm_without_model(cfg) -> bool:
    """True when a local LLM provider is configured with no model chosen.

    ``cfg`` is anything with ``llm_provider`` and ``llm_model`` (config or setup result).

    That is the "none" choice in setup: extraction is off. Core's
    ``get_default_model()`` would otherwise fall through to ``gpt-4o-mini`` for an
    empty name, so every gate below treats this state as "no LLM", not as "pick one".
    """
    return (
        cfg.llm_provider or ""
    ).lower() in LOCAL_MODEL_PROVIDERS and not cfg.llm_model


# CLI-TOUR-LLM-ROUTE-1: said when llm_provider is none, by `sm status` and the route hold.
NO_LLM_PROVIDER_OFF_LINE = (
    "No LLM is configured (llm_provider none): extraction is rules-only and sm ask "
    "lists matching memories. Turn it on with: sm setup"
)


def llm_provider_none(cfg) -> bool:
    """True when llm_provider is none and nothing turns the LLM back on: no LLM at all.

    CLI-TOUR-LLM-ROUTE-1 (owner: "none means no LLM"). Core has no "none" value:
    with no model, ``get_default_model()`` picks one by which key is in the
    environment and falls through to ``gpt-4o-mini`` with an inherited
    OPENAI_API_KEY, so a provider-none user reached api.openai.com. Every gate that
    honours ``local_llm_without_model`` honours this too (``llm_off``).

    WRAPPER-2.0-LLM-PROVIDER-ROUTE-PORT-1 F1: an EXPLICIT ``llm_provider none`` (the
    key is in the config file, which ``sm setup`` and ``sm config`` always write, or
    ``SMARTMEMORY_LLM_PROVIDER`` is set; ``cfg.llm_provider_explicit``) is no LLM even
    with a leftover ``llm_model`` or ``llm_base_url``: zero requests. Only the unset
    default (no ``llm_provider`` anywhere, the dataclass's "none") still lets an
    explicit ``llm_model`` or ``llm_base_url`` turn the LLM on, as before. main keeps
    the old rule for both.
    """
    if (cfg.llm_provider or "none").lower() != "none":
        return False
    if getattr(cfg, "llm_provider_explicit", False):
        return True
    return not cfg.llm_model and not getattr(cfg, "llm_base_url", "")


def llm_off(cfg) -> bool:
    """True when no LLM call may be made: provider none, or a local provider with no model."""
    return local_llm_without_model(cfg) or llm_provider_none(cfg)


class UnconfiguredError(RuntimeError):
    """Raised by storage.get_memory() when no config exists and auto-migration fails.

    Typed (not bare RuntimeError) so local_api.py can catch it specifically
    and return HTTP 503 rather than letting FastAPI surface it as 500.
    """


@dataclass
class SmartMemoryConfig:
    mode: Optional[str] = None  # None = unconfigured; "local" | "remote"
    api_url: str = "https://api.smartmemory.ai"
    api_key_set: bool = False  # sentinel — actual key in OS keychain, never here
    team_id: str = ""
    coreference: bool = False
    llm_provider: str = "none"
    # True when llm_provider came from the config file or SMARTMEMORY_LLM_PROVIDER, not the
    # default above (load_config). Never saved: save_config always writes llm_provider.
    llm_provider_explicit: bool = False
    llm_model: str = ""
    llm_base_url: str = ""  # override for OpenAI-compatible endpoints (ollama/lmstudio/localai); "" = provider default
    embedding_provider: str = "local"  # "local" | "openai" | "ollama"
    spacy_model: str = (
        "en_core_web_sm"  # "en_core_web_sm" | "en_core_web_md" | "en_core_web_lg"
    )
    daemon_port: int = 9014
    data_dir: str = "~/.smartmemory"
    crash_reports: bool = True
    # CLI-REPORT-SEND-EMAIL-1: support contact, stored only on an explicit yes
    contact_email: str = ""
    hook_sync: bool = True  # daemon start refreshes hooks (SM-HOOK-SYNC-CLOBBER-1)


def config_path() -> Path:
    """XDG-aware config path.

    Linux/macOS: ~/.config/smartmemory/config.toml (respects XDG_CONFIG_HOME)
    Windows:     %APPDATA%\\smartmemory\\config.toml
    """
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home()))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "smartmemory" / "config.toml"


_SWITCH_ON = frozenset({"1", "true", "yes", "on"})
_SWITCH_OFF = frozenset({"0", "false", "no", "off"})
_warned_switches: set[str] = set()


def crash_reports_switch(value: object, origin: str) -> bool:
    """The one reading of the crash report switch: anything but a clear yes is off."""
    text = str(value).strip().lower()
    if text in _SWITCH_ON:
        return True
    if text not in _SWITCH_OFF and origin not in _warned_switches:
        _warned_switches.add(origin)
        # The value is not repeated: it may be anything.
        log.warning(
            "Crash reports are off: the value of %s is not one of 1, true, yes, on, "
            "0, false, no, off",
            origin,
        )
    return False


def load_config(apply_env: bool = True) -> SmartMemoryConfig:
    """Load config from file, apply env var overrides.

    ``apply_env=False`` returns the file layer only. Use it to read, change and
    save_config(): otherwise inherited SMARTMEMORY_* values get written into the
    file for every project (CLI-ENV-DETECT-1).

    Missing file → SmartMemoryConfig(mode=None) (unconfigured).
    Invalid TOML → warns and returns unconfigured, crash reports off (never raises).
    Env vars are applied after file parse and win, except SMARTMEMORY_CRASH_REPORTS:
    either it or the file turns crash reports off.
    """
    # CLI-ENV-DETECT-1: this project's ignore/override decisions about inherited
    # SMARTMEMORY_* variables apply before any of them is read (env_pin).
    from smartmemory_app.env_pin import ensure_applied

    ensure_applied()
    path = config_path()
    cfg = SmartMemoryConfig()

    if path.exists():
        try:
            raw = tomllib.loads(path.read_text(encoding="utf-8"))
            sm = raw.get("smartmemory", {})
            local = raw.get("local", {})
            remote = raw.get("remote", {})
            file_mode = sm.get("mode")
            if file_mode is not None and file_mode not in _VALID_MODES:
                warnings.warn(
                    f"Invalid mode {file_mode!r} in config file {path} "
                    f"(expected one of {sorted(_VALID_MODES)}), treating as unconfigured.",
                    stacklevel=2,
                )
                file_mode = None
            # Also honoured above the first section, where TOML puts a line that was
            # written without one: a user who wrote "off" there means off.
            cfg.crash_reports = all(
                crash_reports_switch(
                    table["crash_reports"], "crash_reports in the config file"
                )
                for table in (raw, sm)
                if "crash_reports" in table
            )
            email = sm.get("contact_email", "")
            cfg.contact_email = email if isinstance(email, str) else ""
            cfg.hook_sync = sm.get("hook_sync", True) is not False
            cfg.mode = file_mode
            cfg.api_url = remote.get("api_url", cfg.api_url)
            cfg.api_key_set = remote.get("api_key_set", False)
            cfg.team_id = remote.get("team_id", "")
            cfg.coreference = local.get("coreference", False)
            cfg.llm_provider = local.get("llm_provider", "none")
            cfg.llm_provider_explicit = "llm_provider" in local
            cfg.llm_model = local.get("llm_model", "")
            cfg.llm_base_url = local.get("llm_base_url", "")
            cfg.embedding_provider = local.get("embedding_provider", "local")
            cfg.spacy_model = local.get("spacy_model", cfg.spacy_model)
            cfg.daemon_port = local.get("daemon_port", 9014)
            cfg.data_dir = local.get("data_dir", "~/.smartmemory")
        except Exception as exc:
            cfg.crash_reports = False  # The file may say off: we cannot know.
            warnings.warn(
                f"Failed to parse config at {path}: {exc} (treating as unconfigured, "
                "crash reports off).",
                stacklevel=2,
            )

    if not apply_env:
        return cfg

    # Env vars always win — applied after file parse
    if mode := os.environ.get("SMARTMEMORY_MODE"):
        if mode not in _VALID_MODES:
            raise ValueError(
                f"Invalid SMARTMEMORY_MODE={mode!r}. "
                f"Expected one of: {', '.join(sorted(_VALID_MODES))}"
            )
        cfg.mode = mode
    if url := os.environ.get("SMARTMEMORY_API_URL"):
        cfg.api_url = url
    if os.environ.get("SMARTMEMORY_API_KEY"):
        cfg.api_key_set = True  # presence satisfies the configured check
    # The CLI's remote workspace. SMARTMEMORY_WORKSPACE_ID is not overlaid here: in the
    # CLI it names the local daemon workspace (scope_header.local_override). The
    # smartmemory-mcp server applies its own env rule before cfg.team_id
    # (SMARTMEMORY_WORKSPACE_ID, then SMARTMEMORY_TEAM_ID, then this file value;
    # MCP-WORKSPACE-ENV-PRECEDENCE-1), and saves with apply_env=False.
    if tid := os.environ.get("SMARTMEMORY_TEAM_ID"):
        cfg.team_id = tid
    if d := os.environ.get("SMARTMEMORY_DATA_DIR"):
        cfg.data_dir = d
    if p := os.environ.get("SMARTMEMORY_LLM_PROVIDER"):
        cfg.llm_provider = p
        cfg.llm_provider_explicit = True
    if m := os.environ.get("SMARTMEMORY_LLM_MODEL"):
        cfg.llm_model = m
    if b := os.environ.get("SMARTMEMORY_LLM_BASE_URL"):
        cfg.llm_base_url = b
    if ep := os.environ.get("SMARTMEMORY_EMBEDDING_PROVIDER"):
        cfg.embedding_provider = ep
    if dp := os.environ.get("SMARTMEMORY_DAEMON_PORT"):
        cfg.daemon_port = int(dp)

    # The variable can only turn reports off, never overrule "off" in the file.
    if (switch := os.environ.get("SMARTMEMORY_CRASH_REPORTS")) is not None:
        if not crash_reports_switch(switch, "SMARTMEMORY_CRASH_REPORTS"):
            cfg.crash_reports = False
    if os.environ.get("SMARTMEMORY_HOOK_SYNC") == "0":
        cfg.hook_sync = False

    # Translate a local OpenAI-compatible provider into the env vars the core
    # extraction path already consumes. Done after file+env resolution so config
    # and env are fully merged first.
    _apply_local_llm_env(cfg)

    return cfg


def _apply_local_llm_env(cfg: SmartMemoryConfig, environ=None) -> dict[str, str]:
    """Route a local OpenAI-compatible ``llm_provider`` to the standard OpenAI env
    vars, so local LLMs need no bespoke integration — an OpenAI-compatible URL *is*
    the OpenAI path.

    Sets (only when unset — never clobbers an explicit user value):
      - ``OPENAI_BASE_URL``   → ``llm_base_url`` or the provider's localhost default
      - ``OPENAI_API_KEY``    → a placeholder (local servers ignore auth, but the
        OpenAI SDK requires a non-empty key AND ``llm_key_present()`` gates Tier-2
        extraction on a key being present — so this also flips the daemon out of the
        keyless Tier-1-only downgrade)
      - ``SMARTMEMORY_LLM_MODEL`` → ``llm_model`` (core's ``get_default_model()`` reads it)

    Child processes (the Tier-2 enrichment worker) inherit these vars. No-op for
    cloud providers / "none" — those users supply real provider keys themselves.

    ``environ`` defaults to os.environ. Returns ``{name: origin}`` for every name
    it set, so sm doctor can run the same translation on a copy (SETUP-DOCTOR-1).

    A local provider with no model chosen sets nothing: each of the three vars is a
    route to core's ``llm_route_available()`` (an explicit endpoint alone is one), and
    that resolver, not ``llm_key_present()``, decides whether a Lite save queues LLM
    extraction. ``storage.apply_runtime_config`` holds the resolver off for that state.
    """
    default_base = _LOCAL_OPENAI_PROVIDERS.get((cfg.llm_provider or "").lower())
    if not default_base or local_llm_without_model(cfg):
        return {}
    env = os.environ if environ is None else environ
    derived: dict[str, str] = {}
    if cfg.llm_base_url:
        set_derived_env(
            env, "OPENAI_BASE_URL", cfg.llm_base_url, "llm_base_url", derived
        )
    else:
        set_derived_env(
            env, "OPENAI_BASE_URL", default_base, "provider default", derived
        )
    set_derived_env(
        env, "OPENAI_API_KEY", LOCAL_PLACEHOLDER_KEY, "local placeholder", derived
    )
    if cfg.llm_model:
        set_derived_env(
            env, "SMARTMEMORY_LLM_MODEL", cfg.llm_model, "llm_model", derived
        )
    return derived


# Env names that SmartMemory itself put into os.environ from a config setting,
# never inherited from the shell: {name: (the setting it came from, value)}. sm
# doctor reads it so a translated value is not reported as "from env"
# (SETUP-DOCTOR-1). Values here are config values or fixed placeholders.
DERIVED_ENV: dict[str, tuple[str, str]] = {}


def set_derived_env(
    environ, name: str, value: str, origin: str, record: dict | None = None
) -> bool:
    """``environ.setdefault(name, value)`` that remembers it set the name.

    Returns True when it set the value. A name already present is left alone,
    exactly like setdefault, and is not recorded.
    """
    if name in environ:
        return False
    environ[name] = value
    if record is not None:
        record[name] = origin
    if environ is os.environ:
        DERIVED_ENV[name] = (origin, value)
    return True


def save_config(cfg: SmartMemoryConfig) -> None:
    """Write config to file. Creates directory with mode 0o700 (owner-read-only).

    Raises ConfigUnreadableError (writes nothing) when the file exists but cannot
    be read or parsed: rewriting it would replace the user's settings with defaults.
    """
    path = config_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    data: dict = {
        "smartmemory": {
            "crash_reports": cfg.crash_reports,
            **({"contact_email": cfg.contact_email} if cfg.contact_email else {}),
        },
        "local": {
            "coreference": cfg.coreference,
            "llm_provider": cfg.llm_provider,
            "llm_model": cfg.llm_model,
            "llm_base_url": cfg.llm_base_url,
            "embedding_provider": cfg.embedding_provider,
            "spacy_model": cfg.spacy_model,
            "daemon_port": cfg.daemon_port,
            "data_dir": cfg.data_dir,
        },
        "remote": {
            "api_url": cfg.api_url,
            "api_key_set": cfg.api_key_set,
            "team_id": cfg.team_id,
        },
    }
    if not cfg.hook_sync:
        data["smartmemory"]["hook_sync"] = False
    if cfg.mode is not None:
        data["smartmemory"]["mode"] = cfg.mode
    elif cfg.crash_reports and cfg.hook_sync and not cfg.contact_email:
        del data["smartmemory"]
    # CLI-ENV-DETECT-1: keep tables other writers own (per-project env decisions).
    from smartmemory_app.env_pin import carry_over_tables

    carry_over_tables(path, data)
    path.write_text(tomli_w.dumps(data), encoding="utf-8")


def is_configured() -> bool:
    """True if mode is set via env var or config file."""
    # CLI-ENV-DETECT-1: this project's ignore/override decisions about inherited
    # SMARTMEMORY_* variables apply before any of them is read (env_pin).
    from smartmemory_app.env_pin import ensure_applied

    ensure_applied()
    if os.environ.get("SMARTMEMORY_MODE"):
        return True
    return load_config().mode is not None


def llm_key_present() -> bool:
    """True if any supported LLM provider key is set in the environment.

    Used by health (and so `sm status`), the search disclosure and `ask`. It is not
    the queue gate: Lite saves and the core worker ask core's
    ``llm_route_available()``, which ``storage.apply_runtime_config`` holds off when
    a local provider has no model or llm_provider is none (``llm_off``). A cloud provider counts only its own
    key (``present_key_names``, CLI-DAEMON-KEY-PRECEDENCE-1); any other provider checks all of LLM_KEY_ENV_VARS.
    """
    names = LLM_KEY_ENV_VARS
    try:
        cfg = load_config()
        if llm_off(cfg):
            return False
        names = present_key_names(cfg)
    except Exception:
        pass  # an unreadable config falls through to the key check, as before
    return any(os.environ.get(k) for k in names)


def get_api_key() -> str:
    """Return API key. Env var always wins over keychain. Warns if neither set.

    Never raises — headless Linux (Docker, CI) has no usable keychain and
    keyring raises or returns None silently depending on version.
    """
    # CLI-ENV-DETECT-1: this project's ignore/override decisions about inherited
    # SMARTMEMORY_* variables apply before any of them is read (env_pin).
    from smartmemory_app.env_pin import ensure_applied

    ensure_applied()
    if key := os.environ.get("SMARTMEMORY_API_KEY"):
        return key
    try:
        import keyring

        key = keyring.get_password("smartmemory", "api_key") or ""
    except Exception:
        key = ""
    if not key and sys.platform == "win32":
        from smartmemory_app.windows_credentials import read_key

        try:
            key = read_key()
        except OSError as exc:
            warnings.warn(
                f"Protected credential file unavailable: {type(exc).__name__}",
                stacklevel=2,
            )
    if not key:
        # DIST-LITE-QUIET-1 (D1): only warn when a key is *expected* — i.e. remote mode.
        # The FREE/local default needs no key by design, so this warning was pure
        # first-impression noise on the viral zero-account path. "Expected vs unexpected
        # missing config" (DEGRADE-1f) applied to credentials. A genuine remote misconfig
        # still warns (actionable). Guarded so a config-read failure never suppresses it.
        try:
            expects_key = load_config().mode == "remote"
        except Exception:
            expects_key = True
        if expects_key:
            warnings.warn(
                "No API key found. Set SMARTMEMORY_API_KEY env var or run: sm login",
                stacklevel=2,
            )
    return key


def set_api_key(key: str) -> None:
    """Store API key in OS keychain. Warns (does not raise) if keychain unavailable.

    Headless Linux environments (Docker, SSH, CI) commonly have no usable
    Secret Service backend. Callers should tell users to set SMARTMEMORY_API_KEY
    as the env var fallback if this warns.
    """
    from smartmemory_app.keyring_guard import set_secret

    try:
        if set_secret(
            "api_key", key, where="SMARTMEMORY_API_KEY or the Windows credential file"
        ):
            return
    except Exception:
        pass
    if sys.platform == "win32":
        from smartmemory_app.windows_credentials import store_key

        # Failure to restrict the DACL is fatal. Never persist an exposed key.
        store_key(key)
        warnings.warn(
            "OS keychain unavailable. API key stored in a user-only Windows credential file.",
            stacklevel=2,
        )
        return
    warnings.warn(
        "OS keychain unavailable: API key not persisted. "
        "Set SMARTMEMORY_API_KEY env var to avoid re-entering on next run.",
        stacklevel=2,
    )


def _detect_and_migrate() -> bool:
    """Auto-write local config when no config exists.

    Called by storage.get_memory() before raising UnconfiguredError.
    Since all local deps (smartmemory-core, usearch, filelock) are now
    hard dependencies of the smartmemory package, we default to local mode
    on first run — the user has everything they need.

    Returns True if migration succeeded (local config written).
    """
    from smartmemory_app.env_sources import ConfigUnreadableError

    try:
        save_config(SmartMemoryConfig(mode="local"))
    except ConfigUnreadableError as exc:
        # An unreadable config looks unconfigured. Never overwrite it with defaults.
        warnings.warn(exc.format_message(), stacklevel=2)
        return False
    return True
