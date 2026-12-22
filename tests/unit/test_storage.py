"""Tests for smartmemory_app.storage singleton and operations."""

import logging

import pytest
from unittest.mock import MagicMock, patch


def _reset_singleton():
    """Reset the storage module singletons between tests."""
    import smartmemory_app.storage as storage

    storage._memory = None
    storage._remote_memory = None


@pytest.fixture(autouse=True)
def reset_storage():
    _reset_singleton()
    yield
    _reset_singleton()


def test_get_memory_singleton(tmp_path):
    """get_memory() returns the same instance on repeated calls."""
    import smartmemory_app.storage as storage

    mock_mem = MagicMock()
    mock_pm = MagicMock()
    mock_pm.get_patterns.return_value = {}
    mock_pm.add_patterns.return_value = 0
    mock_store = MagicMock()

    with (
        patch("smartmemory_app.storage._resolve_data_dir", return_value=tmp_path),
        patch("smartmemory_app.storage.is_configured", return_value=True),
        patch("smartmemory_app.patterns.JSONLPatternStore", return_value=mock_store),
        patch(
            "smartmemory.ontology.pattern_manager.PatternManager", return_value=mock_pm
        ),
        patch("smartmemory.tools.factory.create_lite_memory", return_value=mock_mem),
    ):
        m1 = storage.get_memory()
        m2 = storage.get_memory()
    assert m1 is m2, "get_memory() must return the same singleton"


def test_get_memory_registers_atexit(tmp_path):
    """get_memory() registers the gated store close with atexit on first init (HOOK-CONSUMER-SHUTDOWN-RACE-1)."""
    import smartmemory_app.storage as storage

    mock_mem = MagicMock()
    mock_pm = MagicMock()
    mock_pm.get_patterns.return_value = {}
    mock_pm.add_patterns.return_value = 0
    mock_store = MagicMock()

    with (
        patch("smartmemory_app.storage._resolve_data_dir", return_value=tmp_path),
        patch("smartmemory_app.storage.is_configured", return_value=True),
        patch("smartmemory_app.patterns.JSONLPatternStore", return_value=mock_store),
        patch(
            "smartmemory.ontology.pattern_manager.PatternManager", return_value=mock_pm
        ),
        patch("smartmemory.tools.factory.create_lite_memory", return_value=mock_mem),
        patch("atexit.register") as mock_register,
    ):
        storage.get_memory()
        mock_register.assert_called_once_with(storage._shutdown_at_exit)


@pytest.mark.parametrize("keyed", [False, True])
def test_local_memory_disables_entity_grounding_by_default(tmp_path, keyed):
    """The local CLI profile preserves default ingest quality without network grounding."""
    from smartmemory_app import storage
    from smartmemory_app.config import SmartMemoryConfig

    config = SmartMemoryConfig(
        # llm_provider none (the default) holds the LLM off whatever the key
        # (WRAPPER-2.0-LLM-PROVIDER-NONE-PORT-1), so the row picks a provider.
        mode="local",
        coreference=True,
        llm_provider="groq",
    )
    mock_mem = MagicMock()
    mock_pm = MagicMock()
    mock_store = MagicMock()

    with (
        patch(
            "smartmemory.utils.llm.llm_route_available", return_value=(keyed, "test")
        ),
        patch("smartmemory_app.storage.load_config", return_value=config),
        patch("smartmemory_app.storage._resolve_data_dir", return_value=tmp_path),
        patch("smartmemory_app.patterns.JSONLPatternStore", return_value=mock_store),
        patch(
            "smartmemory.ontology.pattern_manager.PatternManager", return_value=mock_pm
        ),
        patch(
            "smartmemory.tools.factory.create_lite_memory", return_value=mock_mem
        ) as mock_create,
        patch("atexit.register"),
    ):
        storage._get_local_memory()

    profile = mock_create.call_args.kwargs["pipeline_profile"]
    assert profile.profile_name == "lite"
    assert profile.coreference.enabled is True
    assert profile.extraction.llm_extract.enabled is keyed
    assert profile.enrich.enricher_names == (
        None
        if keyed
        else [
            "basic_enricher",
            "sentiment_enricher",
            "topic_enricher",
            "extract_skills_tools",
        ]
    )
    assert profile.enrich.wikidata.enabled is False
    assert profile.enrich.wikidata.sparql_enabled is False
    assert profile.evolve.run_evolution is False
    assert profile.evolve.run_clustering is False


def test_shutdown_calls_save_and_close():
    """_shutdown() calls save_all() and SmartMemory.close() on the memory instance.

    _shutdown() prefers CollectionAwareVectorBackend.save_all() (CORE-VEC-DELETE-1) —
    lite mode injects that registry, not a bare UsearchVectorBackend, and the registry
    has no _save() of its own. It prefers SmartMemory.close() (which orchestrates
    evolution worker, ontology store, and graph backend shutdown); only falls back to
    _graph.backend.close() when close() is unavailable.
    """
    import smartmemory_app.storage as storage

    mock_vector = MagicMock()
    mock_mem = MagicMock()
    mock_mem._vector_backend = mock_vector
    storage._memory = mock_mem

    storage._shutdown()

    mock_vector.save_all.assert_called_once()
    mock_vector._save.assert_not_called()
    mock_mem.close.assert_called_once()


def test_shutdown_falls_back_to_save_when_no_save_all():
    """_shutdown() calls _save() directly for the legacy single-backend injection
    path, i.e. a vector backend that has no save_all() (only a bare UsearchVectorBackend,
    not the CollectionAwareVectorBackend registry)."""
    import smartmemory_app.storage as storage

    mock_vector = MagicMock(spec=["_save"])
    mock_mem = MagicMock()
    mock_mem._vector_backend = mock_vector
    storage._memory = mock_mem

    storage._shutdown()

    mock_vector._save.assert_called_once()


def test_shutdown_clears_singleton():
    """_shutdown() sets _memory to None after running."""
    import smartmemory_app.storage as storage

    storage._memory = MagicMock()
    storage._shutdown()
    assert storage._memory is None


def test_shutdown_noop_if_memory_none():
    """_shutdown() does nothing and does not raise if _memory is None."""
    import smartmemory_app.storage as storage

    storage._memory = None
    storage._shutdown()  # must not raise


def test_normalize_ingest_result_str():
    """_normalize_ingest_result returns str directly."""
    from smartmemory_app.storage import _normalize_ingest_result

    assert _normalize_ingest_result("abc-123") == "abc-123"


def test_normalize_ingest_result_dict():
    """_normalize_ingest_result extracts item_id from dict."""
    from smartmemory_app.storage import _normalize_ingest_result

    assert (
        _normalize_ingest_result({"item_id": "abc-123", "queued": False}) == "abc-123"
    )


def test_get_memory_raises_unconfigured_error():
    """get_memory() raises UnconfiguredError when not configured (nothing is auto-written)."""
    import smartmemory_app.storage as storage
    from smartmemory_app.config import UnconfiguredError

    with (
        patch("smartmemory_app.storage.is_configured", return_value=False),
    ):
        with pytest.raises(UnconfiguredError, match="smartmemory setup"):
            storage.get_memory()


def test_ingest_remote_branch_skips_lock(tmp_path):
    """ingest() in remote mode delegates to RemoteMemory without acquiring a lock."""
    import smartmemory_app.storage as storage
    from smartmemory_app.remote_backend import RemoteMemory

    mock_mem = MagicMock(spec=RemoteMemory)
    mock_mem.ingest.return_value = "remote-item-id"

    with (
        patch("smartmemory_app.storage.get_memory", return_value=mock_mem),
        patch("smartmemory_app.storage._get_lock_file") as mock_lock,
    ):
        result = storage.ingest("remote content")

    mock_mem.ingest.assert_called_once_with(
        "remote content", "episodic", context={"memory_type": "episodic"}
    )
    mock_lock.assert_not_called()
    assert result == "remote-item-id"


def test_ingest_warns_when_reserved_properties_are_dropped(
    tmp_path, monkeypatch, caplog
):
    """Caller properties cannot override producer fields, and the loss is visible."""
    import smartmemory_app.storage as storage

    memory = MagicMock()
    memory.ingest.return_value = "item-id"
    monkeypatch.setattr(storage, "_data_path", tmp_path)
    monkeypatch.setattr(storage, "get_memory", lambda: memory)

    with caplog.at_level(logging.WARNING, logger="smartmemory_app.storage"):
        result = storage.ingest(
            "content",
            origin="cli:add",
            properties={
                "memory_type": "procedural",
                "origin": "import:vault",
                "item_id": "forged",
                "source": "user",
                "workspace_id": "test_p1_local_workspace",
            },
        )

    assert result == "item-id"
    assert memory.ingest.call_args.kwargs["context"] == {
        "memory_type": "episodic",
        "origin": "cli:add",
        "source": "user",
        # The project workspace goes to core as a label, never as its ownership stamp.
        "project_workspace": "test_p1_local_workspace",
    }
    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.levelno == logging.WARNING
    ]
    assert len(warnings) == 1
    assert "origin" in warnings[0]
    assert "item_id" in warnings[0]
    assert "memory_type" in warnings[0]


def test_get_remote_memory_singleton(tmp_path):
    """_get_remote_memory() returns the same RemoteMemory instance on repeated calls."""
    import smartmemory_app.storage as storage
    from smartmemory_app.config import SmartMemoryConfig

    cfg = SmartMemoryConfig(
        mode="remote", api_url="https://api.example.com", team_id="t1"
    )
    # RemoteMemory is lazily imported inside _get_remote_memory — patch at source module
    with patch("smartmemory_app.remote_backend.RemoteMemory") as MockRemote:
        m1 = storage._get_remote_memory(cfg)
        m2 = storage._get_remote_memory(cfg)
    assert m1 is m2
    MockRemote.assert_called_once()  # constructor called only once


def test_search_accepts_mcp_recall_kwargs():
    """search() must not raise TypeError when called with the exact MCP memory_search shape.

    Before the fix, storage.search() only accepted (query, top_k, filters,
    include_reference).  The MCP server calls it with memory_type, enable_hybrid,
    decompose_query, multi_hop, max_hops, budget_ms — any of those caused a
    TypeError and broke memory_search in local mode entirely.

    Asserts:
    - No TypeError is raised
    - The underlying mem.search() receives memory_type in its kwargs (forwarded)
    - The underlying mem.search() receives enable_hybrid (documented core kwarg)
    """
    import smartmemory_app.storage as storage

    received_kwargs = {}

    class FakeResult:
        def to_dict(self):
            return {"item_id": "x", "content": "hello", "memory_type": "decision"}

    class FakeMem:
        def search(self, query, **kwargs):
            received_kwargs.update(kwargs)
            return [FakeResult()]

    with patch("smartmemory_app.storage.get_memory", return_value=FakeMem()):
        results = storage.search(
            "q",
            top_k=3,
            memory_type="decision",
            enable_hybrid=True,  # documented core search option
            decompose_query=False,
            multi_hop=False,
            max_hops=3,
            budget_ms=1500,
        )

    # Call must not raise — if we reach here, no TypeError occurred.
    assert isinstance(results, list)

    # memory_type forwarded into core_kwargs
    assert received_kwargs.get("memory_type") == "decision"

    # SEARCH-HOP-STRATEGY-SURFACE-1 closes known option drops.
    assert received_kwargs["enable_hybrid"] is True


def test_search_forwards_lifecycle_and_asof_params():
    """CORE-RETRACTED-RECALL-1: the visibility / time-travel params must reach core.

    This function is the MCP LOCAL backend's only path to core, so a param missing
    from the allowlist does not raise — it silently means nothing. All four were
    missing: `include_superseded` and `as_of_date`/`as_of_strict` since
    PLAT-AUDITABLE-MEMORY-1 (whose MCP changelog claimed they were forwarded), and
    `include_retracted` would have been the fourth.

    The user-visible failure: a local-mode agent asks for an as-of audit answer and
    receives plain present-day search results, with nothing indicating the request
    was ignored.
    """
    import smartmemory_app.storage as storage

    received_kwargs = {}

    class FakeResult:
        def to_dict(self):
            return {"item_id": "x", "content": "hello", "memory_type": "decision"}

    class FakeMem:
        def search(self, query, **kwargs):
            received_kwargs.update(kwargs)
            return [FakeResult()]

    with patch("smartmemory_app.storage.get_memory", return_value=FakeMem()):
        storage.search(
            "q",
            top_k=3,
            include_superseded=True,
            include_retracted=True,
            as_of_date="2026-01-01T00:00:00Z",
            as_of_strict=True,
        )

    assert received_kwargs.get("include_retracted") is True
    assert received_kwargs.get("include_superseded") is True
    assert received_kwargs.get("as_of_date") == "2026-01-01T00:00:00Z"
    assert received_kwargs.get("as_of_strict") is True


def test_wildcard_search_hides_superseded_and_retracted_by_default():
    """CORE-RETRACTED-RECALL-1: the "*" branch never reaches core, so it must filter itself.

    `search("*")` short-circuits to _core_wildcard_rows() and returns without calling
    mem.search(), so core's lifecycle filters cannot run. Without an equivalent filter
    here, wildcard was the one local-mode surface still handing back withdrawn and
    replaced beliefs by default.
    """
    import smartmemory_app.storage as storage

    rows = [
        {"item_id": "live", "content": "a", "metadata": {"status": "active"}},
        {"item_id": "gone", "content": "b", "metadata": {"status": "retracted"}},
        {"item_id": "old", "content": "c", "metadata": {"status": "superseded"}},
        {"item_id": "flagged", "content": "d", "metadata": {"superseded": True}},
    ]

    with (
        patch("smartmemory_app.storage.get_memory", return_value=MagicMock()),
        patch("smartmemory_app.storage._core_wildcard_rows", return_value=list(rows)),
    ):
        default = storage.search("*")
        with_retracted = storage.search("*", include_retracted=True)
        with_both = storage.search("*", include_retracted=True, include_superseded=True)

    assert [r["item_id"] for r in default] == ["live"]
    assert sorted(r["item_id"] for r in with_retracted) == ["gone", "live"]
    assert sorted(r["item_id"] for r in with_both) == ["flagged", "gone", "live", "old"]


def test_ingest_acquires_lock(tmp_path):
    """ingest() acquires FileLock before calling mem.ingest() in local mode."""
    import smartmemory_app.storage as storage

    mock_mem = MagicMock()
    mock_mem.ingest.return_value = "item-123"

    mock_lock_instance = MagicMock()
    mock_lock_instance.__enter__ = MagicMock(return_value=None)
    mock_lock_instance.__exit__ = MagicMock(return_value=False)

    with (
        # get_memory() now checks is_configured() — patch it to return mock directly
        patch("smartmemory_app.storage.get_memory", return_value=mock_mem),
        patch("smartmemory_app.storage._resolve_data_dir", return_value=tmp_path),
        # _get_lock_file() does the lazy filelock import — patch at that boundary
        patch(
            "smartmemory_app.storage._get_lock_file", return_value=mock_lock_instance
        ),
    ):
        result = storage.ingest("test content")

    mock_lock_instance.__enter__.assert_called_once()
    mock_mem.ingest.assert_called_once_with(
        "test content", context={"memory_type": "episodic"}, sync=True
    )
    assert result == "item-123"


@pytest.mark.parametrize("progress", [False, True])
def test_local_startup_is_disk_only(tmp_path, monkeypatch, progress):
    from smartmemory_app import storage
    from smartmemory_app.config import SmartMemoryConfig

    monkeypatch.setenv("SMARTMEMORY_NO_WARM", "1")
    with (
        patch(
            "smartmemory_app.storage.load_config",
            return_value=SmartMemoryConfig(mode="local"),
        ),
        patch("smartmemory_app.storage._resolve_data_dir", return_value=tmp_path),
        patch("smartmemory.tools.factory.create_lite_memory") as create,
        patch("smartmemory.tools.factory._require_spacy_model") as spacy,
        patch(
            "smartmemory.tools.factory._ensure_spacy_model",
            side_effect=AssertionError("runtime download"),
        ),
        patch("smartmemory.tools.factory._require_embedding_model") as embedding,
        patch("atexit.register"),
    ):
        storage._get_local_memory(on_progress=(lambda line: None) if progress else None)
    assert create.call_args.kwargs["auto_download_models"] is False
    if progress:
        spacy.assert_called_once_with("en_core_web_sm")
        embedding.assert_called_once_with(allow_download=False)


@pytest.mark.parametrize("progress", [False, True])
def test_missing_embedding_startup_preserves_setup_error(
    tmp_path, monkeypatch, progress
):
    from smartmemory.errors import MissingModelError
    from smartmemory.tools import factory
    from smartmemory.utils import hf_models
    from smartmemory_app import storage
    from smartmemory_app.config import SmartMemoryConfig

    monkeypatch.setenv("SMARTMEMORY_EMBEDDING_PROVIDER", "local")
    service = MagicMock(provider="local", backend_name="onnxruntime/cpu")
    service.local_model_name.return_value = "sentence-transformers/all-MiniLM-L6-v2"
    with (
        patch(
            "smartmemory_app.storage.load_config",
            return_value=SmartMemoryConfig(mode="local"),
        ),
        patch("smartmemory_app.storage._resolve_data_dir", return_value=tmp_path),
        patch("smartmemory.tools.factory._require_spacy_model"),
        patch("smartmemory.plugins.embedding.EmbeddingService", return_value=service),
        patch(
            "smartmemory.utils.hf_models.resolve_local_path",
            side_effect=hf_models.HFModelUnavailable("not cached"),
        ) as resolve,
    ):
        with pytest.raises(MissingModelError) as expected:
            factory._require_embedding_model(allow_download=False)
        resolve.reset_mock()
        with pytest.raises(MissingModelError) as caught:
            storage._get_local_memory(
                on_progress=(lambda line: None) if progress else None
            )
    # Core's text names its own command since BUG-LITE-FIRST-INSTALL-EDGES-1, so the
    # wrapper puts `sm setup` first and keeps core's text whole after it.
    assert str(caught.value) == f"{storage._MODEL_SETUP_HINT} {expected.value}"
    assert str(caught.value).startswith("Run sm setup")
    resolve.assert_called_once_with(
        service.local_model_name(), allow_download=False, backend="onnx"
    )
    assert storage._memory is None


@pytest.mark.parametrize("progress", [False, True])
def test_missing_spacy_startup_names_setup(tmp_path, monkeypatch, progress):
    """The configured spaCy model has the same gap: core's command never installs it."""
    from smartmemory.errors import MissingModelError
    from smartmemory_app import storage
    from smartmemory_app.config import SmartMemoryConfig

    monkeypatch.setenv("SMARTMEMORY_EMBEDDING_PROVIDER", "local")
    with (
        patch(
            "smartmemory_app.storage.load_config",
            return_value=SmartMemoryConfig(mode="local", spacy_model="en_core_web_md"),
        ),
        patch("smartmemory_app.storage._resolve_data_dir", return_value=tmp_path),
        patch("spacy.util.is_package", return_value=False),
        patch("smartmemory.tools.factory._require_embedding_model"),
        pytest.raises(MissingModelError) as caught,
    ):
        storage._get_local_memory(on_progress=(lambda line: None) if progress else None)
    assert str(caught.value).startswith("Run sm setup")
    assert str(caught.value).count("Run sm setup") == 1
    assert "en_core_web_md" in str(caught.value)
    assert storage._memory is None


def test_capture_worker_missing_model_names_setup(tmp_path, monkeypatch):
    """The transcript worker opens its own store, so it needs the same hint."""
    from smartmemory.errors import MissingModelError
    from smartmemory_app import capture_worker, storage

    monkeypatch.setenv("SMARTMEMORY_EMBEDDING_PROVIDER", "local")
    monkeypatch.setenv("SMARTMEMORY_DATA_DIR", str(tmp_path))
    with (
        patch(
            "smartmemory.tools.factory.create_lite_memory",
            side_effect=MissingModelError("core text"),
        ),
        pytest.raises(MissingModelError) as caught,
    ):
        capture_worker._memory()
    assert str(caught.value) == f"{storage._MODEL_SETUP_HINT} core text"


@pytest.mark.parametrize("grouped", [False, True])
def test_daemon_missing_model_message_reaches_user_unchanged(
    monkeypatch, capsys, grouped
):
    from smartmemory.errors import MissingModelError
    from smartmemory_app import viewer_server

    message = (
        "Embedding model 'sentence-transformers/all-MiniLM-L6-v2' for backend "
        "'onnxruntime/cpu' is unavailable. Run sm setup or call "
        "create_lite_memory(auto_download_models=True) to download the required files. "
        "Details: not cached"
    )
    monkeypatch.setattr(viewer_server, "_last_warmup_failure", None)
    failure = MissingModelError(message)
    if grouped:
        failure = ExceptionGroup(
            "Startup prerequisite warmups failed",
            [MissingModelError("spaCy unavailable. Rerun sm setup."), failure],
        )
    with (
        patch("smartmemory_app.storage.get_memory", side_effect=failure),
        patch("smartmemory.plugins.embedding.EmbeddingService") as embedder,
    ):
        assert viewer_server._warm_backend() is False
    assert message in capsys.readouterr().out.splitlines()
    embedder.assert_not_called()
    assert "Run sm setup" in viewer_server._last_warmup_failure


def test_scoped_validity_retains_live_facade_parameter_census():
    """New public search qualifiers must not silently disappear in the adapter."""
    from tests.unit.test_search_hop_surface import (
        test_enumerating_core_search_allowlist,
    )

    test_enumerating_core_search_allowlist()
