"""Record a decision and display its reasons on the command line."""

# === 1. IMPORTS ===
import json

import click


# === 2. PUBLIC API ===
@click.command("decide")
@click.argument("text")
@click.option("--why", required=True, help="Reason for the decision.")
@click.option(
    "--ruled-out", multiple=True, help="Option ruled out. Repeat for each option."
)
@click.option(
    "--json", "as_json", is_flag=True, help="Print the new decision ID as JSON."
)
@click.option(
    "--replace",
    "replace_id",
    help="If TEXT contradicts a rule in force, replace the rule with this ID.",
)
@click.option(
    "--keep-both",
    "keep_both",
    multiple=True,
    metavar="ID[=SCOPE]",
    help="Keep the rule with this ID beside the new one. A clash needs =SCOPE, "
    "where the new rule applies. Repeat for each rule.",
)
@click.option(
    "--cancel",
    "cancel",
    is_flag=True,
    help="If TEXT contradicts a rule in force, record nothing.",
)
def decide_cmd(
    text: str,
    why: str,
    ruled_out: tuple[str, ...],
    as_json: bool,
    replace_id: str | None,
    keep_both: tuple[str, ...],
    cancel: bool,
) -> None:
    """Record TEXT as a new decision.

    The service checks TEXT against the rules in force first. If it contradicts
    one, nothing is recorded and the command lists the rules. Run it again with
    --replace ID, --keep-both ID[=SCOPE] or --cancel to answer.
    """
    from smartmemory_app.cli import _DAEMON_NOT_RUNNING_MSG, _memory_request

    # 1. Validate all inputs before sending the write.
    body = {
        "content": _nonblank(text, "TEXT"),
        "rationale": _nonblank(why, "--why"),
        "rejected_alternatives": [
            _nonblank(option, "--ruled-out") for option in ruled_out
        ],
    }
    choices = _choices_from_flags(replace_id, keep_both, cancel)
    if choices:
        body["conflict_choices"] = choices
    # 2. Send the same create contract to the configured backend.
    try:
        result = _memory_request("POST", "/memory/decisions/create", json=body)
    except click.ClickException as exc:
        detail = _decision_refusal(exc)
        if detail is None:
            raise
        if cancel and detail.get("error_code") == _CONFLICT_CODE:
            result = _cancel_all(_memory_request, body, detail)
        else:
            _refuse(detail, as_json)
    if result is None:
        raise click.ClickException(_DAEMON_NOT_RUNNING_MSG)
    if isinstance(result, dict) and result.get("status") == "cancelled":
        click.echo(
            json.dumps({"decision_id": None, "status": "cancelled"})
            if as_json
            else "Cancelled: nothing was recorded."
        )
        return
    decision_id = result.get("decision_id") if isinstance(result, dict) else None
    if not isinstance(decision_id, str) or not decision_id.strip():
        raise click.ClickException("SmartMemory returned a decision without an ID.")

    # 3. Identify the newly recorded decision.
    click.echo(
        json.dumps({"decision_id": decision_id})
        if as_json
        else f"Recorded decision {decision_id}"
    )


def render_reasons(decision: dict) -> None:
    """Show the stated reason and each alternative in its original order."""
    rationale = decision.get("rationale") or decision.get("reasoning")
    if rationale:
        click.echo(f"  rationale: {rationale}")
    for alternative in decision.get("rejected_alternatives") or []:
        click.echo(f"  ruled out: {alternative}")


def render_lineage_item(item: dict, match: dict) -> None:
    """Use the full matched decision and its reasons when displaying its lineage row."""
    if not isinstance(item, dict):
        return
    is_decision = match.get("memory_type") == "decision" and match[
        "item_id"
    ] == item.get("item_id")
    content = match.get("content") if is_decision else item.get("content", "")
    click.echo(
        f"[{item.get('memory_type', '?')}] {content} ({str(item.get('item_id', ''))[:8]})"
    )
    if is_decision:
        render_reasons(match.get("metadata") or {})


# === 3. INTERNAL HELPERS ===
_CONFLICT_CODE = "decision_conflict"
_UNAVAILABLE_CODE = "decision_conflict_check_unavailable"


def _choices_from_flags(
    replace_id: str | None, keep_both: tuple[str, ...], cancel: bool
) -> dict:
    """Build the create call's ``conflict_choices`` from the flags (empty when none)."""
    if cancel and (replace_id or keep_both):
        raise click.UsageError(
            "--cancel cannot be combined with --replace or --keep-both."
        )
    choices: dict = {}
    if replace_id:
        choices[_nonblank(replace_id, "--replace")] = {"choice": "replace"}
    for entry in keep_both:
        rule_id, _, scope = entry.partition("=")
        rule_id = _nonblank(rule_id, "--keep-both")
        if rule_id in choices:
            raise click.BadParameter(
                f"{rule_id} is named twice", param_hint="--keep-both"
            )
        choice: dict = {"choice": "keep_both"}
        if scope.strip():
            choice["scope"] = scope.strip()
        choices[rule_id] = choice
    return choices


def _decision_refusal(exc: click.ClickException) -> dict | None:
    """The service's refusal detail when ``exc`` wraps a ``decision_conflict`` (or unavailable) answer, else None."""
    body = getattr(exc.__cause__, "body", None)
    detail = body.get("detail") if isinstance(body, dict) else None
    if isinstance(detail, dict) and detail.get("error_code") in (
        _CONFLICT_CODE,
        _UNAVAILABLE_CODE,
    ):
        return detail
    return None


def _cancel_all(request, body: dict, detail: dict):
    """Answer a refusal with cancel for every rule it listed, so the service records the cancel."""
    ids = [
        r["id"]
        for r in detail.get("conflicts") or []
        if isinstance(r, dict) and r.get("id")
    ]
    body = {
        **body,
        "conflict_choices": {rule_id: {"choice": "cancel"} for rule_id in ids},
    }
    return request("POST", "/memory/decisions/create", json=body)


def _refuse(detail: dict, as_json: bool) -> None:
    """Say in plain words that nothing was recorded and how to answer, then exit with an error."""
    if as_json:
        click.echo(json.dumps({"decision_id": None, **detail}))
    raise click.ClickException(_refusal_text(detail))


def _refusal_text(detail: dict) -> str:
    """Plain-words text for a conflict or check-unavailable refusal."""
    if detail.get("error_code") == _UNAVAILABLE_CODE:
        return (
            "Not recorded: the conflict check could not run, so SmartMemory "
            f"cannot tell whether this contradicts a rule in force. {detail.get('message') or ''}".strip()
        )
    rules = [r for r in detail.get("conflicts") or [] if isinstance(r, dict)]
    lines = [f"Not recorded: this contradicts {len(rules)} rule(s) already in force:"]
    for rule in rules:
        how = (
            "the new text would replace it"
            if rule.get("kind") == "replaces"
            else f"they clash: {rule.get('why') or 'the judge says they contradict'}"
        )
        lines.append(f'  {rule.get("id")}: "{rule.get("content") or ""}" ({how})')
    lines += [
        "Run the same command again and answer for each rule:",
        "  --replace ID           retire that rule and record this one",
        "  --keep-both ID[=SCOPE] keep both (a clash needs =SCOPE: where the new rule applies)",
        "  --cancel               record nothing",
    ]
    return "\n".join(lines)


def _nonblank(value: str, parameter: str) -> str:
    """Trim surrounding whitespace and reject empty CLI arguments."""
    if not value.strip():
        raise click.BadParameter("must contain text", param_hint=parameter)
    return value.strip()
