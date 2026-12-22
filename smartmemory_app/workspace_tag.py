"""The project workspace tag of a local memory (BUG-LITE-WORKSPACE-TAG-SAVE-REFUSED-1).

A Lite store has one owner. Its project workspaces (``ws_<12 hex>`` per folder, or a pinned one) are labels that
recall filters on, not owners. They used to be stored in ``workspace_id``, which is core's OWNERSHIP stamp: since core
2.0.2 a row stamped with a workspace other than the store's own is another owner's, so every tagged save was refused.

The tag now has its own key, ``TAG_KEY``, and core's ownership check is untouched. This module is the one place that
knows both forms:

* ``tag_properties`` moves a ``workspace_id`` the wrapper resolved onto the tag, at every local write.
* ``row_workspace`` reads a row's project workspace, from the tag or from a row stored before this change.
* ``install`` guards the local memory's own by-id writes, so an edit never drops or moves the tag, and a row this
  store tagged the old way can still be edited and deleted by the person who holds the store.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping
from functools import wraps
from typing import Any

log = logging.getLogger(__name__)

TAG_KEY = "project_workspace"
_OWNER_KEY = "workspace_id"
# Core's own stamps on a Lite row: the local alias and the store's minted identity. They name the owner, not a project.
_STORE_OWNER = re.compile(r"local|lite_[0-9a-f]{32}")
_INSTALLED = "_smartmemory_workspace_tag"
_BY_ID_WRITES = (
    "delete",
    "delete_with_report",
    "supersede_decision",
    "retract_decision",
    "restore_decision",
)


# ── Reading and writing the tag ────────────────────────────────────────────


def _project(value: Any) -> str | None:
    if not isinstance(value, str) or not value or _STORE_OWNER.fullmatch(value):
        return None
    return value


def row_workspace(*layers: Any) -> str | None:
    """The project workspace named by a row's property layers, or None for an untagged row.

    The tag wins over the old ``workspace_id`` form in every layer, and an earlier layer over a later one.
    """
    maps = [layer for layer in layers if isinstance(layer, Mapping)]
    for key in (TAG_KEY, _OWNER_KEY):
        for layer in maps:
            if found := _project(layer.get(key)):
                return found
    return None


def tag_properties(properties: Mapping[str, Any] | None) -> dict[str, Any]:
    """A copy of ``properties`` whose ``workspace_id`` is stored as the project tag.

    Nested ``metadata`` is handled too, because core lifts it onto the row.
    """
    out = dict(properties or {})
    workspace = _project(out.pop(_OWNER_KEY, None))
    if workspace:
        out[TAG_KEY] = workspace
    if isinstance(out.get("metadata"), Mapping):
        out["metadata"] = tag_properties(out["metadata"])
    return out


def _without_tag(properties: Mapping[str, Any], stored: str | None) -> dict[str, Any]:
    """``properties`` minus any tag a caller sent: an update never moves an item to another workspace."""
    out = dict(properties)
    if TAG_KEY in out and out.pop(TAG_KEY) != stored:
        log.warning(
            "Dropped %s from an update: an update never moves an item to another workspace",
            TAG_KEY,
        )
    if isinstance(out.get("metadata"), Mapping):
        out["metadata"] = _without_tag(out["metadata"], stored)
    return out


# ── By-id writes on the local memory ───────────────────────────────────────


def _stored(memory: Any, item_id: Any) -> dict[str, Any]:
    backend = getattr(getattr(memory, "_graph", None), "backend", None)
    conn = getattr(backend, "_conn", None)
    if conn is None or not isinstance(item_id, str):
        return {}
    with backend._lock:
        row = conn.execute(
            "SELECT properties FROM nodes WHERE item_id=?", (item_id,)
        ).fetchone()
    try:
        properties = json.loads(row[0]) if row else {}
    except (TypeError, ValueError):
        return {}  # core refuses a malformed row itself, with its own WARNING
    return properties if isinstance(properties, dict) else {}


def _old_form(properties: Mapping[str, Any]) -> str | None:
    """The tag of a row this store wrote before core 2.0.2, or None.

    Only a row with no tenant (or ``local``), no user and no privacy scope: this store never wrote any of those on a
    tagged save, so a row that has one came from somewhere else and stays refused.
    """
    if properties.get("tenant_id") not in (None, "", "local"):
        return None
    if properties.get("user_id") or properties.get("scope"):
        return None
    return _project(properties.get(_OWNER_KEY))


def claim_old_row(memory: Any, item_id: Any, update: Any = None) -> None:
    """Move one old-form row to the new form before the write its holder asked for.

    Uses core's own explicit adoption, so core still decides: it adopts nothing on a store that serves other
    identities, and it keeps the original stamp in the row's history. ``update`` writes the tag back; a delete needs none.
    """
    workspace = _old_form(_stored(memory, item_id))
    adopt = getattr(memory, "adopt_foreign_records", None)
    if workspace is None or adopt is None:
        return
    if item_id not in adopt([item_id]).adopted or update is None:
        return
    try:
        update(item_id, {TAG_KEY: workspace})
    except Exception as exc:
        log.warning(
            "Memory %s lost its workspace tag %s while it was moved to the new form (%s): recall now shows it in "
            "every workspace",
            item_id,
            workspace,
            type(exc).__name__,
        )
        raise


def install(memory: Any) -> Any:
    """Guard ``memory``'s own write methods (idempotent). Returns ``memory``."""
    if getattr(memory, _INSTALLED, False) is True:
        return memory
    update = getattr(memory, "update_properties", None)
    add = getattr(memory, "add", None)
    if update is None or add is None:
        log.warning(
            "Workspace tag guard not installed: %s has no update_properties/add, so an edit through it can drop a "
            "memory's workspace tag",
            type(memory).__name__,
        )
        return memory

    @wraps(update)
    def update_properties(item_id, properties, *args, **kwargs):
        claim_old_row(memory, item_id, update)
        row = _stored(memory, item_id)
        context = row.get("context_snapshot")  # a session lesson carries its tag here
        stored = _project(row.get(TAG_KEY)) or (
            _project(context.get(TAG_KEY)) if isinstance(context, dict) else None
        )
        properties = _without_tag(properties or {}, stored)
        if stored:  # a replace write drops every property it is not given
            properties[TAG_KEY] = stored
        return update(item_id, properties, *args, **kwargs)

    @wraps(add)
    def tagged_add(item, *args, **kwargs):
        if isinstance(item, dict):
            item = tag_properties(item)
        else:
            metadata = getattr(item, "metadata", None)
            if isinstance(metadata, dict) and _project(metadata.get(_OWNER_KEY)):
                item.metadata = tag_properties(metadata)
        if isinstance(kwargs.get("context"), dict):
            kwargs["context"] = tag_properties(kwargs["context"])
        return add(item, *args, **kwargs)

    def claiming(method, keep_tag):
        @wraps(method)
        def call(item_id, *args, **kwargs):
            claim_old_row(memory, item_id, update if keep_tag else None)
            return method(item_id, *args, **kwargs)

        return call

    memory.update_properties = update_properties
    memory.add = tagged_add
    for name in _BY_ID_WRITES:
        method = getattr(memory, name, None)
        if method is not None:
            setattr(
                memory, name, claiming(method, keep_tag=not name.startswith("delete"))
            )
    superseding = getattr(memory, "ingest_superseding", None)
    if superseding is not None:

        @wraps(superseding)
        def ingest_superseding(item, *args, **kwargs):
            old = kwargs.get("supersedes", args[0] if args else None)
            claim_old_row(memory, old, update)
            return superseding(item, *args, **kwargs)

        memory.ingest_superseding = ingest_superseding
    setattr(memory, _INSTALLED, True)
    return memory
