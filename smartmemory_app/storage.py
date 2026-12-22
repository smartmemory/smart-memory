"""DIST-LITE-5: Storage — dual-mode dispatch (local SQLite or remote hosted API).

get_memory() returns either a local SmartMemory instance or a RemoteMemory instance
depending on config. All callers (server.py MCP tools, local_api.py viewer) go through
this module and duck-type on the result — each operation has an explicit branch
because the return types differ (MemoryItem vs dict, sort_by support, etc.).

Local deps (smartmemory-core, filelock) are hard dependencies — always available.
"""

from __future__ import annotations

import atexit
import inspect
import logging
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from filelock import FileLock, Timeout

if TYPE_CHECKING:
    from smartmemory import SmartMemory
    from smartmemory_app.remote_backend import RemoteMemory

from smartmemory_app.config import (
    LLM_PROVIDER_TABLE,
    LOCAL_PLACEHOLDER_KEY,
    NO_LLM_PROVIDER_OFF_LINE,
    NO_LOCAL_MODEL_OFF_LINE,
    SmartMemoryConfig,
    UnconfiguredError,
    is_configured,
    llm_off,
    llm_provider_none,
    load_config,
    local_llm_without_model,
    set_derived_env,
)
from smartmemory_app.workspace_tag import (
    TAG_KEY,
    install as install_workspace_tag,
    row_workspace,
    tag_properties,
)

log = logging.getLogger(__name__)

# Producer-owned fields. Shared with CLI validation so hosted writes cannot
# bypass the property protection used by storage.ingest().
RESERVED_INGEST_PROPERTIES = frozenset(
    {
        "memory_type",
        "node_category",
        "item_id",
        "content",
        "embedding",
        "created_at",
        "valid_from",
        "valid_to",
        "origin",
    }
)

# What a user may not set through `sm add --prop`: the producer-owned fields plus
# `workspace_id`. Not part of RESERVED_INGEST_PROPERTIES itself, because ingest()
# receives the stamped workspace_id as a property (daemon stamp, `sm add` fallback,
# lifecycle hooks) and must keep it.
USER_RESERVED_PROPERTIES = RESERVED_INGEST_PROPERTIES | {"workspace_id", TAG_KEY}

_memory: "SmartMemory | None" = None
_data_path: Path | None = None  # resolved once on first init; reused by ingest()
_init_lock = threading.Lock()

_remote_memory: "RemoteMemory | None" = None
_remote_init_lock = threading.Lock()

WRITE_LOCK_TIMEOUT = (
    30.0  # seconds, override with SMARTMEMORY_WRITE_LOCK_TIMEOUT (0 < value <= 300)
)


class StoreBusyError(RuntimeError):
    """Write ownership could not be acquired. No write has started."""


class _StoreWriteLock(FileLock):
    def acquire(self, *args, **kwargs):
        try:
            return super().acquire(*args, **kwargs)
        except Timeout as exc:
            raise StoreBusyError(
                "Store busy. Try again after current writes finish, or start the daemon with sm start."
            ) from exc


# --- Directory & lock resolution -------------------------------------------------


def _resolve_data_dir(explicit: str | None = None) -> Path:
    """Plugin-layer env var adapter. Core factory does not read env vars."""
    raw = explicit or os.environ.get("SMARTMEMORY_DATA_DIR")
    base = Path(raw) if raw else Path.home() / ".smartmemory"
    return base


def _get_lock_file(data_path: Path):
    timeout = float(
        os.environ.get("SMARTMEMORY_WRITE_LOCK_TIMEOUT", WRITE_LOCK_TIMEOUT)
    )
    if not math.isfinite(timeout) or not 0 < timeout <= 300:
        raise ValueError(
            "SMARTMEMORY_WRITE_LOCK_TIMEOUT must be greater than 0 and at most 300 seconds."
        )
    return _StoreWriteLock(str(data_path / ".write.lock"), timeout=timeout)


# --- Singleton lifecycle ---------------------------------------------------------


def _timed_startup_step(
    on_progress: Callable[[str], None],
    starting: str,
    finished: str,
    action: Callable[[], object],
) -> object:
    """Run one startup action with truthful, flushable progress around it."""
    on_progress(f"{starting}...")
    started = time.perf_counter()
    result = action()
    on_progress(f"{finished} ({time.perf_counter() - started:.1f}s)")
    return result


def _run_startup_warmups(
    on_progress: Callable[[str], None],
    ensure_spacy: Callable[[], object],
    require_embedding: Callable[[], object],
) -> None:
    """Run independent model prerequisites concurrently with truthful progress.

    Progress callbacks stay on the caller thread: both steps are announced before
    submission, and each completion is emitted only after its future resolves. All
    futures are inspected so one failure can never hide a sibling failure.
    """
    steps = (
        (
            "Loading language tools (spaCy)",
            "Language tools ready",
            ensure_spacy,
        ),
        (
            "Checking the local AI model",
            "Local AI model ready",
            require_embedding,
        ),
    )
    for starting, _finished, _action in steps:
        on_progress(f"{starting}...")

    started_at: dict[int, float] = {}
    failures: dict[int, BaseException] = {}
    with ThreadPoolExecutor(
        max_workers=len(steps), thread_name_prefix="smartmemory-warmup"
    ) as executor:
        futures = {}
        for index, (_starting, _finished, action) in enumerate(steps):
            started_at[index] = time.perf_counter()
            futures[executor.submit(action)] = index

        for future in as_completed(futures):
            index = futures[future]
            try:
                future.result()
            except BaseException as exc:
                failures[index] = exc
            else:
                finished = steps[index][1]
                elapsed = time.perf_counter() - started_at[index]
                on_progress(f"{finished} ({elapsed:.1f}s)")

    ordered_failures = [failures[index] for index in sorted(failures)]
    if len(ordered_failures) == 1:
        raise ordered_failures[0]
    if ordered_failures:
        if all(isinstance(exc, Exception) for exc in ordered_failures):
            raise ExceptionGroup(
                "Startup prerequisite warmups failed", ordered_failures
            )
        raise BaseExceptionGroup(
            "Startup prerequisite warmups failed", ordered_failures
        )


def apply_runtime_config() -> SmartMemoryConfig:
    """Apply persisted provider settings before memory construction or worker spawn."""
    from smartmemory_app.worker_entry import install_worker_spawner

    install_worker_spawner()  # before load_config: no store is built if it raises
    cfg = load_config()
    if not os.environ.get("SMARTMEMORY_EMBEDDING_PROVIDER"):
        os.environ["SMARTMEMORY_EMBEDDING_PROVIDER"] = cfg.embedding_provider
    pin_llm_model(cfg)
    if llm_off(cfg):
        _hold_llm_route_off()
    if llm_provider_none(cfg):
        _block_llm_transport()
    _guard_llm_route()
    return cfg


def pin_llm_model(cfg: SmartMemoryConfig, environ=None) -> dict[str, str]:
    """Pin SMARTMEMORY_LLM_MODEL from config. Returns ``{name: origin}`` it set.

    ``environ`` defaults to os.environ. sm doctor runs it on a copy so it reports
    the model every command will use (SETUP-DOCTOR-1).
    """
    env = os.environ if environ is None else environ
    derived: dict[str, str] = {}
    # CORE-LLM-GEMINI-1 (review finding 2): pin the LLM model from config so the
    # configured provider is honored. An explicit cfg.llm_model is respected for
    # any provider (previously ignored entirely); a gemini provider with no explicit
    # model gets the Gemini default — core's get_default_model() prioritises by
    # key-presence and (without this) never selected Gemini, so a gemini selection
    # silently routed elsewhere. Mirrors the embedding pin; an explicit
    # SMARTMEMORY_LLM_MODEL env var still wins.
    #
    # TOUR-ASK-502-1: the same gap hit groq and openai. get_default_model() ranks
    # the Claude Agent SDK above every provider key whenever `claude_agent_sdk` is
    # importable. smartmemory does not depend on it, but a shared interpreter
    # (e.g. a conda base) may carry it, so a "groq" setup sent every call_llm
    # (ask, Tier-2 extraction) to the `claude` CLI, which exits 1 when it is not
    # logged in under this HOME: `sm ask` returned 502 "Command failed with exit
    # code 1". Only "claude-agent" (and "none") keep core's own default.
    # Pinning the model, not core's LLM_PROVIDER: that pin also rewrites key and
    # endpoint resolution for every call in the process, and "openai" as a pin
    # does not change get_default_model() at all.
    if not env.get("SMARTMEMORY_LLM_MODEL"):
        env.pop("SMARTMEMORY_LLM_MODEL", None)  # an empty value counts as unset
        if cfg.llm_model:
            set_derived_env(
                env, "SMARTMEMORY_LLM_MODEL", cfg.llm_model, "llm_model", derived
            )
        else:
            provider_model = _provider_default_model(cfg.llm_provider, env)
            if provider_model:
                set_derived_env(
                    env,
                    "SMARTMEMORY_LLM_MODEL",
                    provider_model,
                    f"{(cfg.llm_provider or '').lower()} provider default",
                    derived,
                )
    return derived


def _provider_default_model(provider: str | None, environ=None) -> str | None:
    """The model a configured cloud provider means when the config names none.

    ``environ`` is the env the pin writes to (os.environ when None), so OPENAI_MODEL
    is read from the same place the result lands.
    """
    env = os.environ if environ is None else environ
    provider = (provider or "").lower()
    if provider == "openai":
        return env.get("OPENAI_MODEL") or "gpt-4o-mini"  # core's fallback
    if provider and provider not in LLM_PROVIDER_TABLE:
        log.warning(
            "llm_provider %r is not supported (supported: %s), so no model is pinned and core "
            "falls back to its own default model and endpoint. Run: sm setup",
            provider,
            ", ".join(LLM_PROVIDER_TABLE),
        )
        return None
    return LLM_PROVIDER_TABLE.get(provider, (None, None, ()))[1]


def _hold_llm_route_off() -> None:
    """Make core's LLM route resolver answer no while a local provider has no model.

    Core has no "off" value for its route: with no model it still accepts an ambient
    provider key, an ``OPENAI_BASE_URL`` or the Claude Agent SDK, and the Lite save
    queues LLM extraction on that answer. Every core reader (Lite save placement,
    the work-graph worker, re-extraction, ``PipelineConfig.lite``,
    ``create_lite_memory``) imports ``llm_route_available`` from its module at call
    time, so replacing the module attribute reaches all of them in this process.
    Worker processes call ``apply_runtime_config`` and install it themselves. The
    hold re-reads the config on each call, so picking a model turns the route back on.
    """
    from smartmemory.utils import llm as core_llm

    if getattr(core_llm.llm_route_available, "_no_local_model_hold", False):
        return
    resolve = core_llm.llm_route_available

    # Same call shape as core's resolver: core 2.0.1 calls it as llm_route_available(model)
    # (pipeline/model_router.py:119), a zero-arg shim raised TypeError there.
    def llm_route_available(*args, **kwargs) -> tuple[bool, str]:
        try:
            cfg = load_config()
        except Exception:
            cfg = None  # an unreadable config falls through to core, as before
        if cfg is not None and llm_provider_none(cfg):
            return False, NO_LLM_PROVIDER_OFF_LINE
        if cfg is not None and local_llm_without_model(cfg):
            return False, NO_LOCAL_MODEL_OFF_LINE
        return resolve(*args, **kwargs)

    llm_route_available._no_local_model_hold = True
    llm_route_available.__wrapped__ = resolve
    core_llm.llm_route_available = llm_route_available
    log.info("LLM route held off: no LLM provider, or a local one with no model chosen")


def _block_llm_transport() -> None:
    """Make every core call_llm send path raise while llm_provider is none.

    CLI-TOUR-LLM-ROUTE-1: the route hold above stops the Lite save from queueing
    LLM extraction, but ``call_llm`` (sm ask, re-extraction) never asks it, and core
    has no "none" pin, so an inherited OPENAI_API_KEY was sent to api.openai.com.
    The three functions that send (the same ones doctor's dry run stops) are
    replaced in core's module, which call_llm reads at call time. Each re-reads the
    config, so choosing a provider and restarting turns them back on.
    """
    from smartmemory.utils import llm as core_llm

    from smartmemory_app.llm_errors import LlmProviderNone

    for name in ("call_openai_chat", "_call_claude_agent", "_call_bedrock_converse"):
        real = getattr(core_llm, name, None)
        if real is None:
            log.warning(
                "No-LLM guard: core has no %s, that send path is not blocked", name
            )
            continue
        if _wraps(real, "_no_llm_provider_block"):
            continue

        def blocked(*args, _real=real, _name=name, **kwargs):
            try:
                off = llm_provider_none(load_config())
            except Exception:
                off = True  # fail closed: provider none was configured at start
            if off:
                log.warning(
                    "LLM call refused before sending (%s): llm_provider is none", _name
                )
                raise LlmProviderNone()
            return _real(*args, **kwargs)

        blocked._no_llm_provider_block = True
        blocked.__wrapped__ = real
        setattr(core_llm, name, blocked)
    log.info("LLM send paths blocked: llm_provider is none")


def _wraps(fn, marker: str) -> bool:
    """Whether ``fn`` or anything it wraps carries ``marker`` (the guards stack in either order)."""
    while fn is not None:
        if getattr(fn, marker, False):
            return True
        fn = getattr(fn, "__wrapped__", None)
    return False


def _bearer_for(provider: str, api_key: str | None) -> str | None:
    """The key a guarded call may carry: never another provider's ambient key.

    A local server or an unknown provider (loopback only) gets the local placeholder:
    such servers ignore auth, and an inherited cloud key must not reach them. A cloud
    provider keeps the key core resolved unless it is another provider's ambient key
    (core matches a key to an endpoint by exact host, so ``api.groq.com.`` fell back to
    OPENAI_API_KEY); then it carries its own key, or the placeholder when that is unset.
    ``api_key`` None means the OpenAI SDK would read OPENAI_API_KEY.
    """
    from smartmemory_app.config import LLM_KEY_ENV_VARS, LLM_PROVIDER_KEY_ENV
    from smartmemory_app.llm_errors import ANTHROPIC_FAMILY

    own_name = LLM_PROVIDER_KEY_ENV.get(provider) or (
        "ANTHROPIC_API_KEY" if provider in ANTHROPIC_FAMILY else None
    )
    if own_name is None:
        return LOCAL_PLACEHOLDER_KEY
    own = os.environ.get(own_name) or None
    effective = api_key or os.environ.get("OPENAI_API_KEY")
    foreign = {os.environ.get(n) for n in LLM_KEY_ENV_VARS if n != own_name}
    if effective and effective != own and effective in foreign:
        return own or LOCAL_PLACEHOLDER_KEY
    return api_key


def _guard_llm_route() -> None:
    """Refuse any LLM send to a host the picked provider may not use.

    WRAPPER-2.0-LLM-PROVIDER-ROUTE-PORT-1: the provider table pins a model per
    provider, but core still decides the endpoint from the model name and the ambient
    env, and on 2.0 it sends a ``claude-*`` model with no Agent SDK to api.openai.com
    under whatever OPENAI_API_KEY is set (main's core half, 7d792b92, is not on 2.0).
    Core's extractor also sends a ``llama*`` model to Groq whenever GROQ_API_KEY is set,
    even with a local provider picked, and an inherited ``OPENAI_BASE_URL`` sends every
    call, with the OpenAI key, to whatever host it names. So the two functions that
    send to a provider are wrapped in core's module (call_llm reads them at call time):
    ``call_openai_chat`` may only reach a host on the picked provider's allowlist
    (``llm_errors.refused_host``: a cloud provider's own hosts, a local server's
    loopback or ``llm_base_url`` host, an unknown provider's loopback), and the Claude
    Agent SDK only serves the Anthropic family. A local provider's call carries the
    local placeholder key, and no call carries another provider's ambient key
    (``_bearer_for``). Bedrock needs an explicit
    ``LLM_PROVIDER=bedrock`` pin and is left as is. Each call re-reads the config, as
    the provider-none block does; provider none is that block's job. A refusal sends
    nothing, logs a WARNING and raises ``LlmRouteRefused``.
    """
    from smartmemory.utils import llm as core_llm

    from smartmemory_app.llm_errors import (
        ANTHROPIC_FAMILY,
        LlmRouteRefused,
        OPENAI_URL,
        SOURCE_BASE_URL,
        refusal_remedy,
        refused_host,
    )

    def picked() -> tuple[str, str]:
        try:
            cfg = load_config()
        except Exception:
            return "", ""  # unreadable config: an unknown provider, loopback only
        return (cfg.llm_provider or "none").strip().lower(), cfg.llm_base_url or ""

    def refuse(provider: str, target: str, source: str | None, path: str):
        log.warning(
            "LLM call refused before sending: llm_provider is %r but the call would go to %s (%s). %s",
            provider,
            target,
            path,
            refusal_remedy(provider, source),
        )
        raise LlmRouteRefused(provider, target, source)

    def openai_chat(*args, _real, **kwargs):
        provider, base_url = picked()
        if provider != "none":
            source = None
            target = kwargs.get("api_base")
            if not target and (target := os.environ.get("OPENAI_BASE_URL")):
                source = SOURCE_BASE_URL
            target = target or OPENAI_URL
            host = refused_host(provider, target, base_url)
            if host:
                refuse(provider, host, source, "OpenAI-compatible client")
            kwargs["api_key"] = _bearer_for(provider, kwargs.get("api_key"))
        return _real(*args, **kwargs)

    def claude_agent(*args, _real, **kwargs):
        provider, _base_url = picked()
        if provider != "none" and provider not in ANTHROPIC_FAMILY:
            refuse(provider, "the Claude Agent SDK", None, "Claude Agent SDK")
        return _real(*args, **kwargs)

    for name, check in (
        ("call_openai_chat", openai_chat),
        ("_call_claude_agent", claude_agent),
    ):
        real = getattr(core_llm, name, None)
        if real is None:
            log.warning(
                "Provider route guard: core has no %s, that send path is not guarded",
                name,
            )
            continue
        if _wraps(real, "_provider_route_guard"):
            continue

        def guarded(*args, _real=real, _check=check, **kwargs):
            return _check(*args, _real=_real, **kwargs)

        guarded._provider_route_guard = True
        guarded.__wrapped__ = real
        setattr(core_llm, name, guarded)


_MODEL_SETUP_HINT = "Run sm setup to install the missing model, then retry."


@contextmanager
def _missing_model_names_setup():
    """Put this package's own fix in front of core's missing-model error.

    Core's text names ``smartmemory-core install-models``, the right command for a
    core-only install. Here it is not enough: it fetches only en_core_web_sm, not the
    configured spaCy model, and a pipx or uv tool install does not put it on PATH.
    The hint goes first so summaries that cut a long reason keep it. Use it as a
    decorator on the core function, so call sites stay as they are.
    """
    from smartmemory.errors import MissingModelError

    try:
        yield
    except MissingModelError as exc:
        raise MissingModelError(f"{_MODEL_SETUP_HINT} {exc}") from exc


def _get_local_memory(
    data_dir: str | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> "SmartMemory":
    """Return the local SmartMemory singleton, initialising on first call.

    Thread-safe via double-checked locking. Registers atexit shutdown on first init.
    Pins the embedding provider from config before creating the memory instance
    so that env var changes (e.g. OPENAI_API_KEY appearing) don't silently switch
    the provider and cause dimension mismatches.
    """
    global _memory, _data_path
    if _memory is not None:
        return _memory
    with _init_lock:
        if _memory is not None:  # double-checked
            return _memory
        _refuse_new_store_if_closing()
        cfg = apply_runtime_config()

        from smartmemory.ontology.pattern_manager import PatternManager
        from smartmemory.tools.factory import create_lite_memory
        from smartmemory_app.event_sink import get_event_sink
        from smartmemory_app.patterns import JSONLPatternStore

        create_lite_memory = _missing_model_names_setup()(create_lite_memory)

        # DIST-FULL-LOCAL-1 Phase 2b: apply coreference config to pipeline profile
        from smartmemory.pipeline.config import PipelineConfig

        # Core owns lite defaults and deferred placement. The wrapper only applies
        # its explicit coreference preference; ground/evolve remain opt-in.
        profile = PipelineConfig.lite(llm_enabled=False if llm_off(cfg) else None)
        profile.coreference.enabled = cfg.coreference
        profile.extraction.entity_ruler.spacy_model = cfg.spacy_model
        profile.extraction.relation_ruler.spacy_model = cfg.spacy_model

        data_path = _resolve_data_dir(data_dir)
        data_path.mkdir(parents=True, exist_ok=True)
        _data_path = data_path  # cache so ingest() uses the same path as the singleton
        pattern_manager = PatternManager(store=JSONLPatternStore(data_path))
        create_kwargs = {
            "data_dir": str(data_path),
            "entity_ruler_patterns": pattern_manager,
            "pipeline_profile": profile,
            "event_sink": get_event_sink(),  # DIST-LITE-3
        }
        if on_progress is None:
            # Direct library callers keep the core factory's established one-shot path.
            memory = create_lite_memory(
                **create_kwargs,
                auto_download_models=False,
            )
        else:
            # The daemon owns the interactive startup surface. Split core's combined
            # prerequisite check into timed steps, then construct from the verified
            # local files. The final factory call repeats only cheap presence checks.
            from smartmemory.tools.factory import (
                _require_spacy_model,
                _require_embedding_model,
            )

            # Each check runs in its own thread and both may fail, so each is wrapped.
            _require_spacy_model = _missing_model_names_setup()(_require_spacy_model)
            _require_embedding_model = _missing_model_names_setup()(
                _require_embedding_model
            )

            _run_startup_warmups(
                on_progress,
                lambda: _require_spacy_model(cfg.spacy_model),
                lambda: _require_embedding_model(allow_download=False),
            )
            memory = _timed_startup_step(
                on_progress,
                "Loading the spaCy language model and opening saved memories",
                "Language model and saved memories ready",
                lambda: create_lite_memory(
                    **create_kwargs,
                    auto_download_models=False,
                ),
            )
        install_workspace_tag(memory)
        # HOOK-CONSUMER-WARMUP-STORE-GATE-FU-1: a store finished after shutdown began is
        # never published. No other thread holds it yet, so this one closes it.
        with _store_gate:
            closing = _store_closing
            if not closing:
                _memory = memory
        if closing:
            _close_memory(memory)
            raise StoreClosingError(
                "SmartMemory is shutting down, the store was closed before first use"
            )
        atexit.register(_shutdown_at_exit)
        # DIST-LITE-WARMSTART-1: warm the local embedder in the background so the
        # user's first add() overlaps the ~12s model load instead of paying it inline.
        # Daemon thread, idempotent, opt out with SMARTMEMORY_NO_WARM=1.
        try:
            from smartmemory_app.warm import warm_models_background

            warm_models_background()
        except Exception:
            pass
        return _memory


def _get_remote_memory(cfg: SmartMemoryConfig) -> "RemoteMemory":
    """Return the RemoteMemory singleton. Double-checked locking, same pattern as local."""
    global _remote_memory
    if _remote_memory is not None:
        return _remote_memory
    with _remote_init_lock:
        if _remote_memory is not None:
            return _remote_memory
        from smartmemory_app.remote_backend import RemoteMemory

        _remote_memory = RemoteMemory(api_url=cfg.api_url, team_id=cfg.team_id)
        return _remote_memory


def get_memory(
    data_dir: str | None = None,
    on_progress: Callable[[str], None] | None = None,
):
    """Return the active memory backend (local or remote).

    Raises UnconfiguredError if no mode is configured: nothing is written
    (PKG-LITE-AS-EXTRA-1: a run before setup no longer writes mode=local, since
    Lite is an opt-in extra and the hosted service is the default). Local mode
    without the Lite extra raises LiteNotInstalledError (an UnconfiguredError)
    naming the install command; the config is left untouched.
    """
    from smartmemory_app.lite_extra import not_configured_message, require_lite

    if not is_configured():
        raise UnconfiguredError(not_configured_message())
    cfg = load_config()
    if cfg.mode == "remote":
        return _get_remote_memory(cfg)
    if _memory is None:
        require_lite()
    return _get_local_memory(data_dir, on_progress=on_progress)


def _shutdown() -> None:
    """Flush state to disk on clean exit. Called by atexit.

    Verified API paths (confirmed against core source):
      CollectionAwareVectorBackend.save_all() — flushes every per-collection backend
                                                 (lite mode injects this registry, not
                                                 a bare UsearchVectorBackend — CORE-VEC-DELETE-1)
      UsearchVectorBackend._save()  — private flush, no public save() (legacy single-backend path)
      SQLiteBackend.close()         — via memory._graph.backend.close() (factory.py:79)
    """
    global _memory
    if _memory is None:
        return
    try:
        _close_memory(_memory)
    finally:
        _memory = None


def _close_memory(memory) -> None:
    """Flush and close one memory instance (see ``_shutdown``), logging a failure."""
    try:
        if hasattr(memory, "_vector_backend") and memory._vector_backend is not None:
            vb = memory._vector_backend
            if hasattr(vb, "save_all"):
                vb.save_all()
            elif hasattr(vb, "_save"):
                vb._save()
        # Use SmartMemory.close() which shuts down evolution worker, ontology
        # store, and graph backend in the correct order.
        if hasattr(memory, "close"):
            memory.close()
        elif hasattr(memory, "_graph") and hasattr(memory._graph, "backend"):
            memory._graph.backend.close()
    except Exception as exc:
        log.warning(
            "SmartMemory shutdown error: session data may not be fully persisted: %s",
            exc,
        )


# HOOK-CONSUMER-SHUTDOWN-RACE-1: closing the SQLite connection while another thread is
# inside a statement crashes the process (SIGSEGV in sqlite.py execute). Work that can
# outlive uvicorn's drain (hook consumer jobs, the /lifecycle phase pool) holds the store
# through ``store_in_use``; the daemon closes it only once no such work is running.
class StoreClosingError(RuntimeError):
    """The daemon is shutting down: the store takes no new work. Nothing was written."""


_store_gate = threading.Condition()
_store_users = 0
_store_closing = False


@contextmanager
def store_in_use():
    """Hold the store open for one unit of work; shutdown never closes it underneath."""
    global _store_users
    with _store_gate:
        if _store_closing:
            raise StoreClosingError(
                "SmartMemory is shutting down, the store takes no new work"
            )
        _store_users += 1
    try:
        yield
    finally:
        with _store_gate:
            _store_users -= 1
            _store_gate.notify_all()


def _refuse_new_store_if_closing() -> None:
    """Once shutdown began, no store is opened (HOOK-CONSUMER-WARMUP-STORE-GATE-FU-1)."""
    with _store_gate:
        if _store_closing:
            raise StoreClosingError(
                "SmartMemory is shutting down, the store is not opened again"
            )


def open_store_gate() -> None:
    """A new daemon lifecycle: the store takes work again."""
    global _store_closing
    with _store_gate:
        _store_closing = False


def close_store_when_idle(timeout: float) -> bool:
    """Refuse new store work, wait up to ``timeout`` s for running work, then close the store.

    Returns False, with the store left open, when work is still running at the deadline:
    the caller exits without closing. Its uncommitted transaction rolls back when SQLite
    next opens the file, and a hook job stays in running/ for the next start.
    """
    global _store_closing
    with _store_gate:
        _store_closing = True
        idle = _store_gate.wait_for(lambda: _store_users == 0, max(0.0, timeout))
        busy = _store_users
    if not idle:
        log.warning(
            "SmartMemory store left open at shutdown: %d unit(s) of work still running on it, "
            "and closing it under them can crash the process. Their uncommitted writes roll back "
            "and hook jobs are retried on the next start",
            busy,
        )
        return False
    _shutdown()
    return True


def _shutdown_at_exit() -> None:
    """atexit: close the store unless work still runs on it (see ``close_store_when_idle``).

    The gate closes first, under the same lock as the count, so no store user can start
    between the check and the close (HOOK-CONSUMER-WARMUP-STORE-GATE-FU-1).
    """
    global _store_closing
    with _store_gate:
        _store_closing = True
        busy = _store_users
    if busy:
        log.warning(
            "SmartMemory store left open at exit: %d unit(s) of work still running on it",
            busy,
        )
        return
    _shutdown()


# --- Helpers -------------------------------------------------------------------


def _normalize_ingest_result(result) -> str | dict:
    """Preserve terminal holds, otherwise normalize to an item_id string.

    SmartMemory.ingest() returns Union[str, Dict[str, Any]]:
      str  — when sync=True (default in Lite mode): item_id directly
      dict — when sync=False: {"item_id": str, "queued": bool}
    Lite mode defaults to sync=True, but we normalize both cases defensively.
    """
    if isinstance(result, str):
        return result
    if isinstance(result, dict) and "schema_version" not in result:
        if result.get("status") == "held":
            return result
        return result.get("item_id") or str(result)
    # Receipt arm (N-02.activate.outer-readers): a save receipt reads as its subject id, never str(receipt).
    from smartmemory_app.save_return import resolve_save_return

    resolved = resolve_save_return(result, op="ingest").value
    return resolved if isinstance(resolved, str) else str(resolved)


def _positive_int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value <= 0:
        log.warning("%s=%r is not a positive integer, using %d", name, raw, default)
        return default
    return value


# LITE-RECALL-WIDEN-UNBOUNDED-1: recall doubles its fetch while filtering leaves slots empty. A workspace that matches
# no row (a session in a fresh git worktree) doubled until one page held the whole store: a full-table read per round,
# under the backend lock, for hours. The widest fetch is this multiple of top_k, and never below the floor.
#   SMARTMEMORY_RECALL_WIDEN_FACTOR   widest recall fetch, as a multiple of top_k (8)
_RECALL_WIDEN_FACTOR = _positive_int_env("SMARTMEMORY_RECALL_WIDEN_FACTOR", 8)
_RECALL_WIDEN_FLOOR = 16


def _recall_fetch_ceiling(requested: int, first_fetch: int) -> int:
    """The widest fetch one recall round may ask for; never below the first fetch, so round 1 is unchanged."""
    return max(first_fetch, _RECALL_WIDEN_FLOOR, _RECALL_WIDEN_FACTOR * requested)


def _recall_clock() -> float:
    """Epoch seconds: the clock a recall ``deadline`` is read on (``lifecycle_api`` stamps it from ``time.time``)."""
    return time.time()


def recall_deadline_passed(deadline: float | None) -> bool:
    """True once ``deadline`` (epoch seconds) has passed. Without a deadline the clock is not read."""
    return deadline is not None and _recall_clock() >= deadline


def _split_recall_counts(top_k: int) -> tuple[int, int]:
    """Split recall budget between recency and semantic passes.

    Keep at least one slot for the recency pass so ``top_k=1`` still returns the
    most recent memory instead of issuing two zero-length searches.
    """
    requested = max(1, top_k)
    recent_k = max(1, (requested + 1) // 2)
    semantic_k = max(0, requested - recent_k)
    return recent_k, semantic_k


# --- Operations ------------------------------------------------------------------


def llm_extraction_warning() -> str | None:
    """Describe missing LLM extraction using the same route resolver as Lite saves.

    API-key presence is insufficient: core also supports local endpoints and
    subscription routes, and rejects keys that cannot serve the selected model.
    Call after runtime configuration has been applied by memory initialization.
    """
    from smartmemory.utils.llm import llm_route_available

    cfg = load_config()
    if llm_provider_none(cfg):
        return NO_LLM_PROVIDER_OFF_LINE
    if local_llm_without_model(cfg):
        return NO_LOCAL_MODEL_OFF_LINE
    available, _ = llm_route_available()
    if available:
        return None
    return (
        "LLM entity/relation extraction unavailable (no usable provider configured), "
        "ruler extraction and local enrichers still run. "
        "Run `smartmemory setup` to configure an LLM provider."
    )


def ingest(
    content: str,
    memory_type: str = "episodic",
    sync: bool = True,
    properties: dict[str, str] | None = None,
    origin: str | None = None,
):
    """Ingest content into the active backend.

    Args:
        content: Text to ingest.
        memory_type: Memory type (episodic, semantic, etc.).
        sync: Both values save through discoverability and queue deferred core work.
              True returns an item_id string; False returns the core result dict
              including item_id, entity_ids, queued and run_id, plus an optional
              warning when core cannot route LLM extraction.
        properties: Optional user-supplied key-value properties stored in metadata.
        origin: Optional provenance tag (DIST-LITE-QUIET-1). Set by write
            surfaces (CLI sm add → "cli:add"). Threaded into core ingest via context
            so the stored item is attributed instead of falling to origin='unknown'.

    Remote mode: delegates to RemoteMemory.ingest() — no file lock needed.
    Local mode: acquires filelock before calling SmartMemory.ingest() because
      usearch and entity_patterns.jsonl require cross-process coordination.
      On Timeout: raises filelock.Timeout — caller surfaces as error string.
    """
    result, remote = _ingest_raw(content, memory_type, sync, properties, origin)
    return result if remote else _legacy_ingest_view(result, sync)


def ingest_with_receipt(
    content: str,
    memory_type: str = "episodic",
    sync: bool = True,
    properties: dict[str, str] | None = None,
    origin: str | None = None,
):
    """The receipt doorway of ``ingest``: the same save, returned as a ``save_return.SaveReturn``.

    ``ingest`` keeps its legacy return (an item_id string, or the sync=False dict) for its existing callers, so a
    core save receipt reads there as its subject id (U4.32). This doorway is for callers that render the receipt
    (MCP ``memory_save``, G52/G137): on the receipt arm ``value`` is the subject id and ``receipt``/``summary`` are
    the wire receipt and its one line; on the legacy arm ``value`` is exactly what ``ingest`` returns and
    ``receipt`` is None (no receipt is made up). Hosted mode is ``ingest``'s hosted return on the legacy arm.
    Refusals (``SaveRejected``, ``SaveReturnRefused``) are the ones ``ingest`` raises. Arguments are ``ingest``'s.
    """
    from smartmemory_app.save_return import SaveReturn, resolve_save_return

    result, remote = _ingest_raw(content, memory_type, sync, properties, origin)
    if remote:  # hosted receipts belong to the hosted-adapters step (see ``save``): ``ingest``'s hosted return, as is
        return SaveReturn(result)
    resolved = resolve_save_return(result, op="ingest")
    if resolved.receipt is not None:
        return resolved
    return SaveReturn(_legacy_ingest_view(result, sync))


def _ingest_raw(content, memory_type, sync, properties, origin):
    """Run one ``ingest`` save and return ``(what core or the hosted client returned, unread; whether hosted)``."""
    mem = get_memory()
    from smartmemory_app.remote_backend import RemoteMemory

    # Reserved keys that user properties must not overwrite.
    # DIST-LITE-QUIET-1 (Codex review): "origin" is reserved — it drives tier visibility
    # AND precedence guards, so it must be set only by the producer (the explicit `origin`
    # param), never via user-supplied properties (which would let a caller claim a
    # privileged origin, e.g. import:vault, and bypass attribution/tiering).
    ctx: dict = {"memory_type": memory_type}
    if origin:
        ctx["origin"] = origin
    if properties:
        dropped = RESERVED_INGEST_PROPERTIES.intersection(properties)
        if dropped:
            log.warning(
                "Dropped reserved ingest properties: %s", ", ".join(sorted(dropped))
            )
        # Flatten user properties into context so they become top-level node
        # properties (metadata keys merge into graph node properties dict).
        for k, v in properties.items():
            if k not in RESERVED_INGEST_PROPERTIES:
                ctx[k] = v
    if isinstance(mem, RemoteMemory):
        return mem.ingest(content, memory_type, context=ctx), True
    # Local path — acquire write lock for cross-process coordination
    # A project workspace is a label on a local memory, never core's ownership stamp.
    ctx = tag_properties(ctx, explicit=True)
    data_path = _data_path if _data_path is not None else _resolve_data_dir()
    lock = _get_lock_file(data_path)
    with lock:
        return mem.ingest(content, context=ctx, sync=sync), False


def _legacy_ingest_view(result, sync: bool):
    """The legacy local ``ingest`` return of one core result: the item_id string, the sync=False dict, or a hold."""
    # sync=False: a receipt reads as the legacy dict; legacy returns pass through unchanged
    if not sync:
        from smartmemory_app.save_return import ingest_dict

        result = ingest_dict(result, op="ingest")
    if isinstance(result, dict) and result.get("status") == "held":
        return result
    if not sync and isinstance(result, dict):
        # Initialization has applied the effective provider/model settings.
        # Use core's placement resolver, not the foreground extraction status:
        # even a configured LLM is deferred and reports ruler_only at save time.
        warning = llm_extraction_warning()
        if warning:
            log.warning("%s", warning)
            return {**result, "warning": warning}
        return result
    return _normalize_ingest_result(result)


def save(call, *, memory=None):
    """Submit one receipt-arm save call (``save_caller.SaveCall``) and return its ``SaveReturn``.

    The explicit-wait, retry-key doorway (C-01.activate.save.local-adapters). It is not ``ingest``: it calls only
    ``SmartMemory.save``, which core refuses with ``SaveNotEnabled`` until the common-receipt facade is enabled, and
    it never falls back to ``add``/``ingest``. Local mode takes the same cross-process write lock as ``ingest``.
    Hosted mode is refused: hosted receipts belong to the hosted-adapters step, and the hosted API is unchanged.

    ``memory`` lets a caller that already holds the local ``SmartMemory`` (the MCP backend) pass it; the default is
    the active backend.
    """
    from contextlib import ExitStack

    from smartmemory_app.save_caller import (
        MEMORY_UNAVAILABLE,
        SAVE_UNAVAILABLE,
        WRITE_LOCK_UNAVAILABLE,
        refuse,
        refuse_from,
        submit,
    )

    try:
        mem = memory if memory is not None else get_memory()
    except Exception as exc:  # the default memory could not be opened: nothing is saved
        refuse_from(
            exc,
            MEMORY_UNAVAILABLE,
            "the local memory could not be opened",
            "nothing was saved and ingest was not used",
        )
    from smartmemory_app.remote_backend import RemoteMemory

    if isinstance(mem, RemoteMemory):
        refuse(
            SAVE_UNAVAILABLE,
            "hosted mode has no receipt save from this client",
            "nothing was saved and ingest was not used",
        )
    stack = ExitStack()
    try:  # only taking the lock is guarded: what submit raises (core's typed refusals) passes through unchanged
        data_path = _data_path if _data_path is not None else _resolve_data_dir()
        stack.enter_context(_get_lock_file(data_path))
    except Exception as exc:  # an unusable data dir, or a lock that is held or times out, saves nothing
        refuse_from(
            exc,
            WRITE_LOCK_UNAVAILABLE,
            "the local write lock could not be taken",
            "nothing was saved and ingest was not used",
        )
    with stack:
        return submit(mem, call)


def persist_provenance(edits) -> dict:
    """Persist a `SessionEdits` batch (CORE-CODE-PROVENANCE-1 Phase 2a) under the
    SAME cross-process write lock as ingest(), so concurrent detached hooks for the
    same session serialize (one :Session node, intact edges). No-op in remote mode
    — provenance capture is local/lite only.

    Returns the persister's counts dict, or a `{"skipped": ...}` marker.
    """
    if not edits or not getattr(edits, "edits", None):
        return {"evidence": 0, "edges": 0, "skipped": "empty"}
    mem = get_memory()
    from smartmemory_app.remote_backend import RemoteMemory

    if isinstance(mem, RemoteMemory):
        log.debug("persist_provenance: remote mode — skipping (local-only capture)")
        return {"evidence": 0, "edges": 0, "skipped": "remote"}
    from smartmemory.provenance.persister import ProvenancePersister

    data_path = _data_path if _data_path is not None else _resolve_data_dir()
    lock = _get_lock_file(data_path)
    with lock:
        return ProvenancePersister(mem).persist(edits)


_WILDCARD_PENDING_WINDOW = 200
_WILDCARD_CORE_CAP = 102_400
#: Reasons the wrapper adds to a gated recall answer, beside core's coverage names, when optional context it
#: would have included could not be read: the answer is then partial, never read as "there was none" (U5.21, C8).
_SNAPSHOT_LOST_REASON = "snapshot_lookup_failed"
_DECISIONS_LOST_REASON = "decision_lookup_failed"


def _gated_fetch_cap() -> int:
    """The widest fetch one gated search may ask for (the read gate is always on).

    Two core bounds, the smaller wins: the budget of core's read gate (``search.lane_gate.DEFAULT_MAX_SCAN``), because a
    wider fetch cannot reach candidates the gate does not examine, and the intake read port's page limit
    (``save.read_port.MAX_PAGE_LIMIT``), because a gated search with a bound port asks the port for ``top_k`` rows and
    core refuses a wider ask (``PendingFacadeUnavailable``).
    """
    from smartmemory.save.read_port import MAX_PAGE_LIMIT
    from smartmemory.search.lane_gate import DEFAULT_MAX_SCAN

    return min(DEFAULT_MAX_SCAN, MAX_PAGE_LIMIT)


class WildcardEnumerationOverflowError(RuntimeError):
    """Core's wildcard enumeration still returned a full window at the cap (U5.22, C1/C4)."""


def _result_dict(hit) -> dict:
    """A core read result as a response dict, its read_status carrier checked first (U5.22, C1/C8).

    Core's ``MemoryItem.to_dict()`` copies the response-only carrier with ``dict()``, so an unreadable carrier would
    escape as a raw ValueError/TypeError, and an empty or stateless dict would be copied as valid. Every result this
    module serializes goes through here: absent stays legacy, unreadable is ``MalformedReadStatusError`` (one WARNING).
    """
    from smartmemory.models.read_status import read_status_of

    from smartmemory_app.recall_format import validated_carrier

    item_id = (
        hit.get("item_id") if isinstance(hit, dict) else getattr(hit, "item_id", None)
    )
    validated_carrier(read_status_of(hit), item_id)
    row = hit.to_dict() if hasattr(hit, "to_dict") else dict(hit)
    # CLAIMS-BUILD-21: core stamps the lanes that found a search hit as the response-only ``_matched_by``, which
    # ``to_dict`` leaves out. Copied only where stamped, so a get or list row gains no key.
    if "_matched_by" in getattr(hit, "__dict__", {}):
        row["matched_by"] = hit._matched_by
    # A local row answers its project workspace as ``metadata.workspace_id``, the name filters and readers use.
    metadata = row.get("metadata")
    # A decision can hold it in its context snapshot alone.
    if isinstance(metadata, dict) and (
        workspace := row_workspace(metadata, metadata.get("context_snapshot"))
    ):
        row["metadata"] = {**metadata, "workspace_id": workspace}
    return row


def _core_wildcard_rows(mem, **core_kwargs) -> list[dict]:
    """Gate-ON wildcard: core's merged enumeration is the one authority for membership, payload and read_status.

    The wrapper's own snapshot scan reads the graph only. It cannot see a receipt-only (intake) item, a newer
    admission revision of a graph row, an admission tombstone or core's origin/lifecycle exclusions, so it is not
    merged with core's answer: core's answer is used whole. Exhaustion is decided from core's own page: a window that
    comes back full is doubled until it comes back short, so no returned row is left without its carrier. A full
    window at the cap is refused (one WARNING, typed error), never truncated.
    """
    from smartmemory.search.visibility_gate import gated_partial_coverage

    window = _WILDCARD_PENDING_WINDOW
    while True:
        hits = mem.search("*", top_k=window, **core_kwargs)
        # U5.21 (C3): a short page is exhaustion only when core did not report its own answer as partial.
        partial = gated_partial_coverage(hits, where="wildcard search")
        if len(hits) > window:
            # C4: the bound caps every fetch. A callee that over-returns broke the window contract, so its page can
            # neither prove exhaustion nor be trusted as complete: refuse, never consume or truncate it.
            log.warning(
                "wildcard search refused: core returned %d hits for a window of %d, so the listing bound is broken",
                len(hits),
                window,
            )
            raise WildcardEnumerationOverflowError(
                f"wildcard enumeration returned {len(hits)} hits for a window of {window}"
            )
        if len(hits) < window and not partial:
            break
        if window >= _WILDCARD_CORE_CAP:
            if len(hits) < window:
                log.warning(
                    "wildcard search refused: core reported a partial answer at the cap of %d hits, "
                    "so the listing would be incomplete",
                    window,
                )
            else:
                log.warning(
                    "wildcard search refused: core still returned a full window of %d hits at the cap, "
                    "so the listing would be incomplete",
                    window,
                )
            raise WildcardEnumerationOverflowError(
                f"wildcard enumeration exceeds {_WILDCARD_CORE_CAP} hits"
            )
        window = min(window * 2, _WILDCARD_CORE_CAP)
    rows = []
    for hit in hits:
        payload = _result_dict(hit)
        rows.append({"confidence": 1.0, "stale": False, "reference": False, **payload})
    return rows


# All explicit caller-settable SmartMemory.search parameters, plus documented kwargs.
# `limit` is deliberately excluded: this wrapper binds/clamps `top_k`, its sole result-count knob.
# The contract test enumerates the live facade signature; unknown keys warn and drop.
_ALLOWED = frozenset(
    {
        "conversation_context",
        "decompose_query",
        "channel_weights",
        "multi_hop",
        "max_hops",
        "budget_ms",
        "semantic_hops",
        "hop_strategy",
        "cleanup",
        "origin",
        "exclude_origins",
        "include_archived",
        "consolidation_first",
        "expertise",
        "attention_fusion",
        "include_consolidated",
        "include_superseded",
        "include_retracted",
        "manual_scan",
        "exclude_speculative",
        "business_scope",
        "valid_at",
        "as_of_date",
        "as_of_strict",
        "fail_if_conflicted",
        "since",
        "until",
        "enable_hybrid",
        "use_ssg",
        "domain",
        "sort_by",
        "reranker",
        "metadata_filter",
        "include_reference",
        "memory_types",
        # PACKS-TYPE-INHERITANCE-1: memory_type matches one type, never its declared
        # child types. Core and the hosted search request both take it.
        "exact_type",
    }
)

_conflict_check = threading.local()


def last_conflict_check() -> dict | None:
    """The "could not decide" marker of this thread's latest ``search()``, unchanged from core.

    Set only on a ``fail_if_conflicted=True`` read with core's ``conflict_check_unsure="mark"`` setting when a pair
    could not be decided. ``None`` after every other search (reset on each call). ``search()`` returns plain rows, so the
    marker travels beside them here instead of being dropped with the list subclass that carried it.
    """
    return getattr(_conflict_check, "value", None)


def _marker_of(results) -> dict | None:
    diagnostics = getattr(results, "diagnostics", None)
    marker = getattr(diagnostics, "conflict_check", None)
    return dict(marker) if marker else None


def search(
    query: str,
    top_k: int = 5,
    filters: dict[str, str] | None = None,
    include_reference: bool = False,
    memory_type: str | None = None,
    **search_kwargs,
) -> list[dict] | dict[str, list[dict]]:
    """Search memories by semantic similarity with optional property filters.

    Args:
        query: Search query string. Use "*" to return all memories.
        top_k: Maximum results.
        filters: Optional property filters (e.g. {"project": "atlas"}).
                 Applied as post-filter on search results.
        memory_type: Restrict to a single memory type (e.g. "decision").
        **search_kwargs: Recall tuning forwarded to the core engine
                 (decompose_query, channel_weights, multi_hop, max_hops,
                 budget_ms, semantic_hops). Unknown keys warn and are dropped so
                 callers/contract drift never raise TypeError here.
    """
    top_k = max(1, min(top_k, 200))  # clamp to [1, 200]
    _conflict_check.value = None
    if search_kwargs.get("origin") is not None and load_config().mode == "remote":
        raise NotImplementedError(
            "--origin is not supported in remote mode: the hosted search API "
            "does not accept origin filters. Remove --origin."
        )
    mem = get_memory()
    # Forward documented core options. Unknown extension keys warn and drop, while
    # the enumerating contract test prevents known facade parameters being lost.
    #
    # CORE-RETRACTED-RECALL-1 (2026-08-05): the lifecycle-visibility and
    # transaction-time params were MISSING from this list, so the MCP local
    # backend — whose only path to core is this function — silently dropped
    # every one of them. `include_superseded` and `as_of_date`/`as_of_strict`
    # had been dropped since PLAT-AUDITABLE-MEMORY-1 despite that feature's MCP
    # changelog claiming they were "forwarded through both backends"; a local-
    # mode agent asking for an as-of audit answer got plain present-day search
    # with no error. `include_retracted` would have been the fourth victim.
    #
    # Note the failure mode this allowlist creates: an unknown key is dropped
    # rather than raising, so a param is either wired here or a warning says it means
    # nothing. Anything added to SmartMemory.search() that callers can set MUST
    # be added here or explicitly documented as excluded beside `_ALLOWED`.
    core_kwargs = {
        k: v for k, v in search_kwargs.items() if k in _ALLOWED and v is not None
    }
    dropped = sorted(search_kwargs.keys() - _ALLOWED)
    if dropped:
        log.warning("Search dropped unsupported kwargs: %s", ", ".join(dropped))
    # False is core's default. Forwarding it alone would turn a "*" listing into a top_k-limited search.
    if core_kwargs.get("exact_type") is False:
        del core_kwargs["exact_type"]
    # `include_reference` is bound by this wrapper rather than captured in
    # search_kwargs, so it must be forwarded explicitly on the core search path.
    if include_reference:
        core_kwargs["include_reference"] = include_reference
    if memory_type:
        core_kwargs["memory_type"] = memory_type
    if core_kwargs:
        # Inspect once for all forwarded options. Never retry a failed search:
        # TypeError inside core is not evidence of a signature mismatch.
        try:
            params = inspect.signature(mem.search).parameters
            accepts_kwargs = any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
            )
            accepted = {
                name
                for name, param in params.items()
                if param.kind
                in (
                    inspect.Parameter.POSITIONAL_OR_KEYWORD,
                    inspect.Parameter.KEYWORD_ONLY,
                )
            }
        except (TypeError, ValueError):
            accepts_kwargs, accepted = False, set()
        unsupported = (
            sorted(core_kwargs.keys() - accepted) if not accepts_kwargs else []
        )
        if unsupported:
            for key in unsupported:
                core_kwargs.pop(key)
            historical = (
                " Historical valid-time filtering is unavailable, upgrade smartmemory-core."
                if "valid_at" in unsupported
                else ""
            )
            log.warning(
                "Search dropped %s: core search does not expose support for these options.%s",
                ", ".join(unsupported),
                historical,
            )
    from smartmemory_app.remote_backend import RemoteMemory

    if isinstance(mem, RemoteMemory):
        if filters:
            raise NotImplementedError(
                "Property filters are not supported in remote mode. Remove --<property> flags."
            )
        rows = mem.search(query, top_k, **core_kwargs)
        # Fix r2 (adjudication-r1 M3): the service's marker survives the envelope unwrap.
        _conflict_check.value = mem.last_conflict_check()
        return rows
    # Wildcard: return ALL memory nodes (not entity/relation/pattern nodes).
    # top_k is intentionally not applied — "*" means "list everything".
    if query.strip() == "*" and set(core_kwargs) <= {
        "include_reference",
        "include_superseded",
        "include_retracted",
    }:
        all_items = _core_wildcard_rows(mem, **core_kwargs)
        # F3: hide raw hook rows from the wildcard listing.
        all_items = [
            r
            for r in all_items
            if not (
                r.get("origin") or r.get("metadata", {}).get("origin") or ""
            ).startswith(("hook:observe", "hook:learn"))
        ]
        if filters:
            all_items = [
                r
                for r in all_items
                if all(
                    r.get("metadata", {}).get(k) == v or r.get(k) == v
                    for k, v in filters.items()
                )
            ]
        if memory_type:
            all_items = [
                r
                for r in all_items
                if (r.get("memory_type") or r.get("metadata", {}).get("memory_type"))
                == memory_type
            ]
        # CORE-PROPS-1 Phase 6: exclude reference data from wildcard by default
        if not include_reference:
            all_items = [r for r in all_items if not r.get("reference", False)]
        # CORE-RETRACTED-RECALL-1 / CORE-SUPERSEDE-DIALECT-SPLIT-1: this branch
        # never reaches core `search()`, so core's lifecycle filters cannot run —
        # wildcard would otherwise be the one local-mode surface still handing back
        # withdrawn and replaced beliefs by default, which is exactly what those
        # features exist to stop. Applied here to match the default core applies,
        # and honouring the same opt-ins so `memory_search("*",
        # include_retracted=True)` still works.
        _want_superseded = bool(search_kwargs.get("include_superseded"))
        _want_retracted = bool(search_kwargs.get("include_retracted"))
        if not (_want_superseded and _want_retracted):

            def _status(r: dict) -> str | None:
                s = r.get("status") or r.get("metadata", {}).get("status")
                return s if isinstance(s, str) else None

            def _keep(r: dict) -> bool:
                if not _want_superseded:
                    meta = r.get("metadata", {}) or {}
                    if (
                        r.get("superseded")
                        or meta.get("superseded")
                        or _status(r) == "superseded"
                    ):
                        return False
                if not _want_retracted and _status(r) == "retracted":
                    return False
                return True

            all_items = [r for r in all_items if _keep(r)]
        return all_items
    from smartmemory.search.results import carry_partial
    from smartmemory.search.visibility_gate import (
        FETCH_BOUND_REASON,
        gated_fetch_bound,
        gated_partial_coverage,
    )

    if not filters:
        results = mem.search(query, top_k=top_k, **core_kwargs)
        _conflict_check.value = _marker_of(
            results
        )  # before the gate helpers, which rebuild the list
        partial = gated_partial_coverage(results, where="local search")
        if isinstance(results, dict):
            # U5.21 (C4): gate ON, no group holds a row past the fetch (a conforming grouped answer is never cut).
            return {
                key: [
                    _result_dict(r)
                    for r in gated_fetch_bound(
                        items, top_k, where=f"local search group {key!r}"
                    )
                ]
                for key, items in results.items()
            }
        results = gated_fetch_bound(results, top_k, where="local search")
        # U5.21 (C8): the call's completeness rides on the returned list (still a plain list to every caller), so a
        # partial answer with no visible row is never read downstream as "nothing found".
        return carry_partial([_result_dict(r) for r in results], partial)
    # With filters: fetch a wider window, then post-filter. If still short,
    # widen progressively to avoid missing sparse matches.
    cap = _gated_fetch_cap()
    asked = 0
    partial: tuple[str, ...] = ()
    settled = False
    for multiplier in (5, 20, 50):
        fetch_k = top_k * multiplier
        # U5.21 (C4): no fetch is wider than the bound core's read gate can examine.
        fetch_k = min(fetch_k, cap)
        if fetch_k <= asked:
            break  # the last round already asked for the bound: a wider window cannot be asked for
        asked = fetch_k
        results = mem.search(query, top_k=fetch_k, **core_kwargs)
        _conflict_check.value = _marker_of(results)
        partial = gated_partial_coverage(results, where="local filtered search")
        # U5.21 (C4): a row past the fetch was never asked for, so it is neither matched nor used (gate ON).
        results = gated_fetch_bound(results, fetch_k, where="local filtered search")
        items = [_result_dict(r) for r in results]
        matched = [
            r
            for r in items
            if all(
                r.get("metadata", {}).get(k) == v or r.get(k) == v
                for k, v in filters.items()
            )
        ]
        if len(matched) >= top_k or (len(results) < fetch_k and not partial):
            settled = True
            break  # enough matches found, or exhausted all results (core's partial answer is not exhaustion)
    if not settled:
        # C3: the widest window this call may ask for is spent and the answer is not proved complete. Said, never
        # presented as an exhausted search.
        log.warning(
            "local filtered search stopped at a fetch of %d: %d of %d wanted matched and candidates past that window "
            "were not examined",
            asked,
            len(matched),
            top_k,
        )
        partial = (*partial, FETCH_BOUND_REASON)
    return carry_partial(matched[:top_k], partial)


def recall(
    cwd: str | None = None,
    top_k: int = 10,
    *,
    query: str | None = None,
    include_snapshot: bool = True,
    workspace_id: str | None = None,
    strict: bool | None = None,
    exclude_ids: list[str] | None = None,
    deadline: float | None = None,
) -> str:
    """HOOK-RECALL-RELEVANCE-1: workspace-scoped, ranked, deduped recall.

    ``deadline`` (epoch seconds, ``time.time``): a widening round does not start past it. Without one the fetch
    ceiling alone bounds the widening (LITE-RECALL-WIDEN-UNBOUNDED-1).

    Bug fixes vs legacy:
      - empty-content items skipped
      - dedup by item_id (then content) — collapses `[concept] smartmemory` × 3
      - origin tier filter (default {1, 2}) — excludes tier-4 system noise
      - workspace metadata filter — Lite SQLiteBackend can't scope at storage layer
      - optional CORE-SUMMARY-1 snapshot frame (≤7d) prepended for SessionStart
      - optional `query` for UserPromptSubmit semantic search
      - JSONL trace at ~/.smartmemory/hook-recall.jsonl

    Remote mode delegates to RemoteMemory.recall (same param contract).
    """
    from smartmemory.origin_policy import filter_by_tiers, get_default_tiers
    from smartmemory_app.recall_format import (
        _item_to_recall_dict,
        filter_hook_items,
        matching_lessons,
        _trace,
        derive_workspace_id,
        format_recall_lines,
        payload_ids,
        record_hook_degradation,
        recall_item_label,
        time_ms,
    )

    from smartmemory.search.results import carry_partial_text
    from smartmemory.search.visibility_gate import (
        FETCH_BOUND_REASON,
        gated_fetch_bound,
        gated_partial_coverage,
    )

    t0 = time_ms()
    mem = get_memory()
    from smartmemory_app.remote_backend import RemoteMemory

    if isinstance(mem, RemoteMemory):
        return mem.recall(
            cwd,
            top_k,
            query=query,
            include_snapshot=include_snapshot,
            workspace_id=workspace_id,
            strict=strict,
            **({"exclude_ids": exclude_ids} if exclude_ids else {}),
        )

    workspace_id = workspace_id or derive_workspace_id(cwd)
    if strict is None:
        strict = os.environ.get("SMARTMEMORY_RECALL_STRICT", "").lower() in (
            "1",
            "true",
            "yes",
        )

    # 1. Optional snapshot frame (graph-mirrored markdown from CORE-SUMMARY-1)
    excluded = set()
    frame = ""
    # U5.21 (C3/C8): why the optional context that rides on the answer is incomplete.
    context_partial: tuple[str, ...] = ()
    # LITE-RECALL-WIDEN-UNBOUNDED-1 (RCLWIDEN-CX F1): no lookup, channel or round starts once the deadline has passed,
    # the first included. ``stopped`` names why widening ended; the one shortfall WARNING below reports it.
    stopped = (
        "deadline" if include_snapshot and recall_deadline_passed(deadline) else ""
    )
    if include_snapshot and not stopped:
        try:
            snaps = mem.search("", memory_type="snapshot", sort_by="recency", top_k=1)
            # The frame is one newest row: a partial answer means the newest one may be unexamined. The reader's WARNING
            # names it and the answer carries it, so a missing frame is not read as "no snapshot".
            context_partial = gated_partial_coverage(
                snaps, where="orient snapshot lookup"
            )
            snaps = gated_fetch_bound(snaps, 1, where="orient snapshot lookup")
        except Exception as exc:  # noqa: BLE001
            # U5.21 (C1): record_hook_degradation reads core's logged mark off ``exc`` (gate ON only), so a refusal the
            # raising site already logged is not logged twice. Any other failure logs as before.
            record_hook_degradation("Orient lost snapshot context", exc)
            snaps = []
            # C8: a lookup that failed is not "no snapshot". The answer says the frame was lost.
            context_partial = (_SNAPSHOT_LOST_REASON,)
        snaps = filter_hook_items(snaps, excluded)
        if snaps:
            snap = snaps[0]
            # Defensive: only honor results that are actually snapshots.
            # `mem.search(memory_type="snapshot")` should filter, but a mocked
            # backend may not — and we don't want to render a non-snapshot as a frame.
            if getattr(snap, "memory_type", None) == "snapshot":
                snap_meta = getattr(snap, "metadata", None) or {}
                ws_match = workspace_id is None or row_workspace(snap_meta) in (
                    None,
                    workspace_id,
                )
                if ws_match and _snapshot_is_fresh(snap, max_days=7):
                    frame = format_recall_lines(
                        [_item_to_recall_dict(snap)], top_k=1
                    ).removeprefix("## SmartMemory Context\n")

    # Filter each channel before allocating its preferred slots. Widen here, at
    # the producing layer, when filtering/dedup leaves eligible slots unfilled.
    tiers = get_default_tiers("recall")
    recall_floor = float(os.environ.get("SMARTMEMORY_RECALL_FLOOR", "0.3"))

    def eligible(rows):
        rows = [
            r
            for r in filter_hook_items(rows, excluded)
            if _item_to_recall_dict(r)["item_id"] not in (exclude_ids or ())
        ]
        tier_rows = filter_by_tiers(rows, tiers)
        allowed = {id(r) for r in tier_rows}
        kept = []
        for r in rows:
            meta = _item_to_recall_dict(r)["metadata"]
            r_ws = meta.get("workspace_id") if isinstance(meta, dict) else None
            reason = None
            if getattr(r, "memory_type", "") == "snapshot":
                reason = "snapshot row covered by optional frame"
            elif id(r) not in allowed:
                reason = f"origin tier outside allowed tiers {tiers}"
            elif workspace_id and r_ws != workspace_id and (r_ws is not None or strict):
                reason = "workspace mismatch or missing strict workspace"
            elif getattr(r, "confidence", 1.0) < recall_floor:
                reason = f"confidence below floor {recall_floor}"
            elif getattr(r, "reference", False):
                reason = "reference exclusion"
            if reason:
                log.warning(
                    "recall dropped %s: %s",
                    recall_item_label(_item_to_recall_dict(r)),
                    reason,
                )
            else:
                kept.append(r)
        return kept

    if not stopped and recall_deadline_passed(deadline):
        stopped = "deadline"
    lessons = []
    try:
        if not stopped:
            lessons = eligible(
                matching_lessons(
                    mem._graph.search_nodes({"memory_type": "decision"}), query
                )
            )
    except Exception as exc:
        record_hook_degradation("Recall lost decision lookup", exc)
        lessons = []
        # C8: a lookup that failed is not "no decisions". The answer says the decisions were lost.
        context_partial = (*context_partial, _DECISIONS_LOST_REASON)

    # CORE-RECALL-NO-MANUAL-SCAN-1: hook recall takes graph search's empty answer as
    # final. Needs core >= 1.5.33 (older SmartMemory.search has no `manual_scan`).
    requested = max(0, top_k)
    fetch_k = max(1, requested * (2 if query else 1))
    # U5.21 (C4): every fetch (the first included) is clamped to what core's read gate can examine, and rows a
    # callee returns beyond the fetch are not used.
    # LITE-RECALL-WIDEN-UNBOUNDED-1: the smaller of the gate's bound and the recall ceiling (a multiple of top_k).
    gate_cap = _gated_fetch_cap()
    cap = min(_recall_fetch_ceiling(requested, fetch_k), gate_cap)
    fetch_k = min(fetch_k, cap)

    def examined(found, bound: int, where: str) -> list:
        return list(gated_fetch_bound(found, bound, where=where))

    recent_k, semantic_k = _split_recall_counts(requested)
    results = []
    # A deadline that passed before the first round: no candidate was examined, so the answer is partial.
    partial_names: tuple[str, ...] = (FETCH_BOUND_REASON,) if stopped else ()
    body = ""
    emitted = 0
    rounds = 0
    while requested and not stopped:
        rounds += 1
        # U5.21 (C3): a short page is exhaustion only when core did not report that answer as partial.
        partial = False
        if query:
            found = mem.search(query, top_k=fetch_k, manual_scan=False)
            partial_names = gated_partial_coverage(found, where="recall search")
            partial = bool(partial_names)
            raw = examined(found, fetch_k, "recall search")
            results = eligible(raw)
            exhausted = len(raw) < fetch_k and not partial
        elif cwd:
            found_recent = mem.search(
                "", top_k=fetch_k, sort_by="recency", manual_scan=False
            )
            found_semantic = mem.search(cwd, top_k=fetch_k, manual_scan=False)
            partial_recent = gated_partial_coverage(
                found_recent, where="recall recency search"
            )
            partial_semantic = gated_partial_coverage(
                found_semantic, where="recall workspace search"
            )
            partial_names = tuple(dict.fromkeys((*partial_recent, *partial_semantic)))
            partial = bool(partial_names)
            recent = examined(found_recent, fetch_k, "recall recency search")
            semantic = examined(found_semantic, fetch_k, "recall workspace search")
            recent_rows, semantic_rows = eligible(recent), eligible(semantic)
            # Preserve ceil(k/2) recency first, then floor(k/2) semantic.
            # Overflow from either channel can replace missing/duplicate slots.
            results = (
                recent_rows[:recent_k]
                + semantic_rows[:semantic_k]
                + recent_rows[recent_k:]
                + semantic_rows[semantic_k:]
            )
            exhausted = (len(recent) < fetch_k and not partial_recent) and (
                len(semantic) < fetch_k and not partial_semantic
            )
        else:
            found = mem.search("", top_k=fetch_k, sort_by="recency", manual_scan=False)
            partial_names = gated_partial_coverage(found, where="orient recency search")
            partial = bool(partial_names)
            raw = examined(found, fetch_k, "orient recency search")
            results = eligible(raw)
            exhausted = len(raw) < fetch_k and not partial

        body = format_recall_lines(
            [_item_to_recall_dict(r) for r in lessons + results],
            top_k=requested,
            lessons_first=not query,
        )
        emitted = body.count("\n- ") if body else 0
        if emitted >= requested or exhausted:
            break
        if fetch_k >= cap:
            # The bound is spent and the answer is not proved complete: a partial answer (core's gate examined only
            # part of what it could) or a full page at the bound. Either way deeper candidates were not examined.
            stopped = (
                "core reported a partial answer"
                if partial
                else "the page came back full"
            )
            if cap < gate_cap:
                stopped = f"ceiling: {stopped}"
            # C3/C8: candidates past the bound were not examined, so the answer is partial whatever made the stop.
            partial_names = (*partial_names, FETCH_BOUND_REASON)
            break
        if recall_deadline_passed(deadline):
            # The next round would start past the read's deadline: deeper candidates were not examined either.
            stopped = "deadline"
            partial_names = (*partial_names, FETCH_BOUND_REASON)
            break
        fetch_k = min(fetch_k * 2, cap)

    if emitted < requested:
        if stopped:
            log.warning(
                "recall shortfall: requested=%s emitted=%d; stopped widening %s (%s), so eligible "
                "candidates past what core examined are not shown",
                _count_text(requested),
                emitted,
                f"at a fetch of {fetch_k}" if rounds else "before the first fetch",
                stopped,
            )
        else:
            log.warning(
                "recall shortfall: requested=%s emitted=%d; eligible distinct candidates exhausted",
                _count_text(requested),
                emitted,
            )

    # 7. Compose: body + optional snapshot frame
    if body and frame:
        out = f"{body}\n\n{frame}"
    elif body:
        out = body
    elif frame:
        out = f"## SmartMemory Context\n\n{frame}"
    else:
        out = ""

    # 8. Trace (never raises)
    _trace(
        phase="recall" if query else "orient",
        payload=out,
        excluded_non_memory=len(excluded),
        ranked_ids=[
            recall_item_label(_item_to_recall_dict(r)) for r in lessons + results
        ]
        + payload_ids(frame),
        workspace_id=workspace_id,
        cwd=cwd,
        query=query,
        candidate_count=len(results),
        emitted=emitted,
        snapshot_used=bool(frame),
        latency_ms=time_ms() - t0,
    )

    # U5.21 (C8): an empty or short recall from a partial answer is not "no memories". The text it returns is the plain
    # str it always was (OFF: the same object) and its ``.partial`` names why core called the answer partial.
    return carry_partial_text(
        out, tuple(dict.fromkeys((*context_partial, *partial_names)))
    )


def _count_text(n: int) -> str:
    """A caller-supplied count for a log line: the digits when it is a machine-sized int, else its bit length.

    ``%d`` of a 5000-digit int raises ``ValueError`` under Python's int-to-str limit, which would turn a WARNING into a
    crash. Same text as ``%d`` for every ordinary count.
    """
    return str(n) if n.bit_length() <= 64 else f"<an integer of {n.bit_length()} bits>"


def _snapshot_is_fresh(snap, max_days: int = 7) -> bool:
    """True if the snapshot's created_at is within max_days. Defaults open on parse failure."""
    from datetime import datetime, timezone

    meta = getattr(snap, "metadata", None) or {}
    created_str = meta.get("created_at") if isinstance(meta, dict) else None
    if not created_str:
        return True  # no timestamp recorded → don't suppress
    try:
        created = datetime.fromisoformat(created_str.replace("Z", "+00:00"))
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - created).days
        return age <= max_days
    except (ValueError, AttributeError):
        return True


def resolve_readonly_item_id(backend, item_id: str) -> str:
    """Resolve only read-only get prefixes by exact persisted item_id comparison."""
    import re

    if backend.get_node(item_id) is not None:
        return item_id
    if not re.fullmatch(r"[0-9a-fA-F]{6,}", item_id):
        return item_id
    with backend._lock:
        rows = backend._conn.execute(
            "SELECT item_id FROM nodes WHERE substr(item_id, 1, ?) = ? COLLATE NOCASE ORDER BY item_id",
            (len(item_id), item_id),
        ).fetchall()
    if len(rows) > 1:
        raise ValueError(
            "Ambiguous item ID prefix. Use a full ID: "
            + ", ".join(row[0] for row in rows)
        )
    return rows[0][0] if rows else item_id


def get(item_id: str) -> dict:
    """Get a single memory by item_id. Returns dict in both modes.

    Local returns MemoryItem (needs .to_dict()); remote returns dict | None directly.
    """
    mem = get_memory()
    from smartmemory_app.remote_backend import RemoteMemory

    if isinstance(mem, RemoteMemory):
        return mem.get(item_id) or {}  # already a dict
    item = mem.get(resolve_readonly_item_id(mem._graph.backend, item_id))
    return _result_dict(item) if item else {}


def delete(item_id: str) -> bool:
    """Delete one memory, as the daemon's DELETE /memory/{id} does. True when it existed.

    Local deletes take the same cross-process write lock as ingest(). Used by
    sm setup to remove its save-and-recall test memory when no daemon answers.
    """
    mem = get_memory()
    from smartmemory_app.remote_backend import RemoteMemory

    if isinstance(mem, RemoteMemory):
        mem.request("DELETE", f"/memory/{item_id}")
        return True
    data_path = _data_path if _data_path is not None else _resolve_data_dir()
    with _get_lock_file(data_path):
        return bool(mem.delete(item_id))


def get_mirror_state(data_dir: str | None = None):
    """Resolve the actual Lite root without opening memory or creating config.

    A running local singleton's explicit data root wins unless a caller supplies
    another explicit root. Config/namespace may live elsewhere.
    """
    from smartmemory_app.mirror_state import MirrorState

    path = (
        _resolve_data_dir(data_dir)
        if data_dir is not None or _data_path is None
        else _data_path
    )
    return MirrorState(path)
