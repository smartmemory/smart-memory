"""``sm decide --replace`` / ``--keep-both`` against a throwaway Lite store."""

import pytest
from fastapi.testclient import TestClient

from smartmemory_app import local_api


@pytest.fixture
def client(tmp_path, monkeypatch):
    from smartmemory.tools.factory import create_lite_memory

    memory = create_lite_memory(data_dir=str(tmp_path))
    monkeypatch.setattr(local_api, "_get_mem", lambda: memory)
    return TestClient(local_api.api), memory


def _create(client, content, **extra):
    return client.post(
        "/decisions/create", json={"content": content, "rationale": "why", **extra}
    )


def _status(memory, decision_id):
    from smartmemory.decisions.manager import DecisionManager

    return memory.get_decision(decision_id).status


def test_replace_retires_the_named_rule(client):
    api, memory = client
    old = _create(api, "We use Postgres for the ledger").json()["decision_id"]
    res = _create(
        api,
        "We never use Postgres for the ledger",
        conflict_choices={old: {"choice": "replace"}},
    )
    assert res.status_code == 200, res.text
    assert _status(memory, old) == "superseded"
    assert _status(memory, res.json()["decision_id"]) == "active"


def test_keep_both_records_the_scope(client):
    from smartmemory.decisions.manager import DecisionManager

    api, memory = client
    old = _create(api, "Invoices go out monthly").json()["decision_id"]
    res = _create(
        api,
        "Invoices go out weekly",
        conflict_choices={old: {"choice": "keep_both", "scope": "EU only"}},
    )
    assert res.status_code == 200, res.text
    new = DecisionManager(memory).get_decision(res.json()["decision_id"])
    assert new.constraints == ["EU only"] and new.context_snapshot["effects"][
        "scoped_with"
    ] == [old]
    assert _status(memory, old) == "active"


def test_unknown_rule_saves_nothing(client):
    api, _ = client
    res = _create(
        api, "Anything", conflict_choices={"dec_missing": {"choice": "replace"}}
    )
    assert res.status_code == 404
    assert "Anything" not in str(api.get("/list").json())


def test_unknown_field_is_refused(client):
    api, _ = client
    res = _create(api, "Anything", conflict_choice={})
    assert res.status_code == 422


def test_a_retired_rule_cannot_be_replaced_again(client):
    api, memory = client
    old = _create(api, "Ship on Fridays").json()["decision_id"]
    _create(api, "Never ship on Fridays", conflict_choices={old: {"choice": "replace"}})
    res = _create(api, "Ship any day", conflict_choices={old: {"choice": "replace"}})
    assert res.status_code == 409 and "not in force" in res.text
