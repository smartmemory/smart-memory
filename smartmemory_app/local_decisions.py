"""Create a structured decision in the daemon's active Lite store."""

# === 1. IMPORTS ===
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints


# === 2. TYPES ===
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ConflictChoice(BaseModel):
    """The caller's answer for one rule in force (the hosted create's ``conflict_choices`` entry)."""

    model_config = ConfigDict(extra="forbid")

    choice: Literal["replace", "keep_both", "cancel"]
    scope: str | None = Field(None, max_length=500)


class DecisionWrite(BaseModel):
    """Fields supplied by the CLI for a plain decision write. An unknown field is refused, never dropped."""

    model_config = ConfigDict(extra="forbid")

    content: Text
    rationale: Text
    rejected_alternatives: list[Text] = Field(default_factory=list)
    conflict_choices: dict[Text, ConflictChoice] = Field(default_factory=dict)


# === 3. PUBLIC API ===
def create_decision(body: DecisionWrite) -> dict:
    """Persist through the same DecisionManager used by the local MCP backend.

    Local mode runs no conflict check, so ``conflict_choices`` name the rules themselves: ``replace`` supersedes the
    named rule with the new decision, ``keep_both`` records it beside the named rule (with its scope when given).
    """
    from smartmemory.decisions.manager import DecisionManager
    from smartmemory_app.local_api import _get_mem, _rw_lock
    from smartmemory_app.remote_backend import RemoteMemory

    with _rw_lock:
        memory = _get_mem()
        if isinstance(memory, RemoteMemory):
            raise HTTPException(
                501, "Use the hosted service directly to record a decision."
            )
        choices = body.conflict_choices
        if any(picked.choice == "cancel" for picked in choices.values()):
            return {"decision_id": None, "status": "cancelled"}
        replace = [rid for rid, picked in choices.items() if picked.choice == "replace"]
        if len(replace) > 1:
            raise HTTPException(
                400, "A new decision can replace one rule. Nothing was saved."
            )
        manager = DecisionManager(memory)
        for rule_id in choices:
            _require_rule_in_force(memory, rule_id)
        fields = body.model_dump(exclude={"conflict_choices"})
        fields.update(_kept_beside(choices))
        if replace:
            return _replace(memory, replace[0], fields)
        decision = manager.create(**fields)
        return {"decision_id": decision.decision_id}


# === 4. INTERNAL HELPERS ===
def _require_rule_in_force(memory, rule_id: str) -> None:
    rule = memory.get_decision(
        rule_id
    )  # a history read, so a retired rule is named as retired
    if rule is None:
        raise HTTPException(404, f"No decision {rule_id}. Nothing was saved.")
    if rule.status != "active":
        raise HTTPException(
            409,
            f"Decision {rule_id} is {rule.status}, not in force. Nothing was saved.",
        )


def _kept_beside(choices: dict[str, ConflictChoice]) -> dict:
    """The create fields that record the ``keep_both`` answers, the way the hosted create records them."""
    scopes, scoped_with, kept_beside = [], [], []
    for rule_id, picked in choices.items():
        if picked.choice != "keep_both":
            continue
        if scope := " ".join((picked.scope or "").split()):
            scopes.append(scope)
            scoped_with.append(rule_id)
        else:
            kept_beside.append(rule_id)
    if not scopes:
        return {}
    record = {
        "scope": "; ".join(dict.fromkeys(scopes)),
        "scoped_with": scoped_with,
        "kept_beside": kept_beside,
    }
    return {"constraints": scopes, "context_snapshot": {"effects": record}}


def _replace(memory, rule_id: str, fields: dict) -> dict:
    from smartmemory.decisions.held_supersession import (
        DecisionChangeRefused,
        HeldSupersession,
    )
    from smartmemory.models.decision import Decision

    replacement = Decision(decision_id=Decision.generate_id(), **fields)
    try:
        # The memory's own method, not a bare DecisionManager: it gives the replacement the old rule's project.
        result = memory.supersede_decision(
            rule_id,
            replacement,
            reason=fields["rationale"],
            rejected_alternatives=fields["rejected_alternatives"],
            rationale=fields["rationale"],
            constraints=fields.get("constraints"),
        )
    except (ValueError, DecisionChangeRefused) as exc:
        raise HTTPException(409, f"{exc} Nothing was saved.") from exc
    if isinstance(result, HeldSupersession):
        raise HTTPException(
            409,
            f"The replacement of {rule_id} is held for review ({result.review_id}); the rule stays in force until then.",
        )
    return {"decision_id": replacement.decision_id, "replaced": [rule_id]}
