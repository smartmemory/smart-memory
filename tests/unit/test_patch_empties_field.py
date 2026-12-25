"""BUG-PATCH-CLEAR-FIELD-DROPPED-1: the local daemon's PATCH empties a field, or answers 422 and names it."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from smartmemory.errors import FieldNotClearableError

from smartmemory_app import local_api


class _Memory:
    def __init__(self, refuse=None):
        self.calls, self.refuse = [], refuse

    def update_properties(self, item_id, props, write_mode="merge", **kwargs):
        self.calls.append((props, kwargs))
        if self.refuse:
            raise FieldNotClearableError([(self.refuse, "the product sets this date")])


def _patch(monkeypatch, memory, **fields):
    monkeypatch.setattr(local_api, "_get_mem", lambda: memory)
    return local_api.update_memory_item("item-1", local_api.UpdateRequest(**fields))


def test_an_empty_value_asks_core_to_empty_the_field(monkeypatch):
    for fields in (
        {"properties": {"collection": ""}},
        {"metadata": {"collection": None}},
        {"metadata": {"a": {"b": {}}}},
    ):
        memory = _Memory()
        assert _patch(monkeypatch, memory, **fields) == {
            "item_id": "item-1",
            "updated": True,
        }
        assert memory.calls[0][1] == {"clear_empty": True}


def test_an_edit_without_an_empty_value_is_sent_as_before(monkeypatch):
    memory = _Memory()
    _patch(monkeypatch, memory, properties={"tags": [], "importance": 0, "done": False})
    assert memory.calls == [({"tags": [], "importance": 0, "done": False}, {})]


def test_a_metadata_layer_left_empty_by_the_workspace_strip_empties_nothing(
    monkeypatch,
):
    memory = _Memory()
    _patch(monkeypatch, memory, properties={"metadata": {"workspace_id": "ws-other"}})
    assert memory.calls == [({"metadata": {}}, {})]
    memory = _Memory()
    _patch(monkeypatch, memory, properties={"metadata": {"collection": ""}})
    assert memory.calls[0][1] == {"clear_empty": True}


def test_a_field_that_may_not_be_emptied_is_422_and_named(monkeypatch):
    for shape in ("properties", "metadata"):
        with pytest.raises(HTTPException) as refused:
            _patch(
                monkeypatch, _Memory(refuse="created_at"), **{shape: {"created_at": ""}}
            )
        assert refused.value.status_code == 422
        assert refused.value.detail["error_code"] == "field_not_clearable"
        assert refused.value.detail["field"] == f"{shape}.created_at"
        assert "Nothing was changed" in refused.value.detail["message"]


def test_an_emptied_text_is_422_and_named_content(monkeypatch):
    with pytest.raises(HTTPException) as refused:
        _patch(monkeypatch, _Memory(refuse="content"), content="")
    assert refused.value.status_code == 422
    assert refused.value.detail["field"] == "content"


def test_a_core_that_cannot_empty_a_field_is_refused_and_nothing_is_written(
    monkeypatch,
):
    monkeypatch.setattr(local_api, "_core_holds_empty", None)
    for fields in (
        {"properties": {"collection": ""}},
        {"metadata": {"collection": None, "place": "Berlin"}},
        {"metadata": {"a": {"b": {}}}},
    ):
        memory = _Memory()
        with pytest.raises(HTTPException) as refused:
            _patch(monkeypatch, memory, **fields)
        assert refused.value.status_code == 501
        assert refused.value.detail["error_code"] == "empty_fields_unsupported"
        assert "Nothing was changed" in refused.value.detail["message"]
        assert memory.calls == []


def test_a_core_that_cannot_empty_a_field_still_takes_an_edit_without_one(monkeypatch):
    monkeypatch.setattr(local_api, "_core_holds_empty", None)
    memory = _Memory()
    answer = _patch(monkeypatch, memory, properties={"tags": [], "map": {"a": 1}})
    assert answer["updated"] is True
    assert memory.calls == [({"tags": [], "map": {"a": 1}}, {})]


def test_health_says_whether_a_field_can_be_emptied(monkeypatch):
    from smartmemory_app import viewer_server

    assert viewer_server._capabilities("lite")["empty_fields"] is True
    assert viewer_server._capabilities("remote")["empty_fields"] is False
    monkeypatch.setattr(local_api, "_core_holds_empty", None)
    assert viewer_server._capabilities("lite")["empty_fields"] is False
