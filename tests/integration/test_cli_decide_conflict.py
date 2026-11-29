"""DECISION-CREATE-CONFLICT-CHECK-ALL-PATHS-1: ``sm decide`` prints the service's refusal and sends the answers.

Hosted mode against a real loopback HTTP server that returns the contract's 409 body
(``smart-memory-docs`` ``DECISION-CREATE-CONFLICT-CHECK-ALL-PATHS-1/decision-create-conflict-contract.json``) until the
request carries ``conflict_choices``. The CLI, config, hosted client and HTTP stack are the real ones; the local
(Lite) backend is not involved and is unchanged.
"""

# === 1. IMPORTS ===
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from click.testing import CliRunner

from smartmemory_app import config, storage
from smartmemory_app.cli import cli

# === 2. STUB SERVICE ===
RULE = {
    "id": "dec_monthly",
    "content": "Invoices are sent monthly.",
    "kind": "replaces",
}
CLASH = {
    "id": "dec_eu",
    "content": "EU invoices go out on the 1st.",
    "kind": "clash",
    "why": "different day",
}
CONFLICT = {
    "error_code": "decision_conflict",
    "message": "Not recorded",
    "conflicts": [RULE],
    "choices": ["replace", "keep_both", "cancel"],
}
UNAVAILABLE = {
    "error_code": "decision_conflict_check_unavailable",
    "check_error": "effects_judge_unavailable",
    "message": "the check could not run to the end, so the decision was not recorded",
}
STATE: dict = {"seen": [], "refusal": CONFLICT}


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = json.loads(raw or b"{}")
        if self.path != "/memory/decisions/create":
            return self._send(404, {"detail": "not found"})
        STATE["seen"].append(body)
        choices = body.get("conflict_choices")
        if STATE["refusal"] is UNAVAILABLE:
            return self._send(503, {"detail": UNAVAILABLE})
        if choices is None and STATE["refusal"] is None:
            return self._send(200, {"decision_id": "dec_recorded"})
        if choices is None:
            return self._send(409, {"detail": STATE["refusal"]})
        if all(c["choice"] == "cancel" for c in choices.values()):
            return self._send(200, {"status": "cancelled", "decision_id": None})
        return self._send(200, {"decision_id": "dec_new", "replaced": list(choices)})

    def do_GET(self):
        self._send(404, {"detail": "not found"})

    def _send(self, status, payload):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


# === 3. FIXTURES ===
@pytest.fixture
def hosted(monkeypatch, tmp_path):
    for key in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "http_proxy",
        "https_proxy",
        "ALL_PROXY",
        "all_proxy",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    STATE.update(seen=[], refusal=CONFLICT)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("SMARTMEMORY_MODE", "remote")
    monkeypatch.setenv("SMARTMEMORY_API_URL", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("SMARTMEMORY_API_KEY", "test_dcc_key")
    monkeypatch.setattr(config, "config_path", lambda: tmp_path / "config.toml")
    monkeypatch.setattr(
        storage, "_remote_memory", None
    )  # the hosted client is a singleton: one per stub port
    yield STATE
    srv.shutdown()


def decide(*extra):
    return CliRunner().invoke(
        cli, ["decide", "Invoices are sent weekly.", "--why", "cash flow", *extra]
    )


# === 4. TESTS ===
def test_a_contradiction_prints_the_rules_in_plain_words_and_records_nothing(hosted):
    result = decide()
    assert result.exit_code == 1, result.output
    assert "Not recorded: this contradicts 1 rule(s) already in force" in result.output
    assert (
        'dec_monthly: "Invoices are sent monthly." (the new text would replace it)'
        in result.output
    )
    for flag in ("--replace ID", "--keep-both ID[=SCOPE]", "--cancel"):
        assert flag in result.output
    assert "conflict_choices" not in hosted["seen"][0]


def test_replace_is_sent_and_records(hosted):
    result = decide("--replace", "dec_monthly", "--json")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["decision_id"] == "dec_new"
    assert hosted["seen"][0]["conflict_choices"] == {
        "dec_monthly": {"choice": "replace"}
    }


def test_keep_both_with_a_scope_is_sent(hosted):
    result = decide("--keep-both", "dec_monthly=EU customers")
    assert result.exit_code == 0, result.output
    assert hosted["seen"][0]["conflict_choices"] == {
        "dec_monthly": {"choice": "keep_both", "scope": "EU customers"}
    }


def test_cancel_records_nothing_and_sends_no_create(hosted):
    hosted["refusal"] = {**CONFLICT, "conflicts": [RULE, CLASH]}
    result = decide("--cancel")
    assert result.exit_code == 0, result.output
    assert "Cancelled: nothing was recorded." in result.output
    assert hosted["seen"] == []


def test_cancel_records_nothing_when_the_conflict_is_gone(hosted):
    """Fix r1 (review M3): the rules changed since the refusal, so a plain create would now save. Cancel must not."""
    hosted["refusal"] = None
    result = decide("--cancel", "--json")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {"decision_id": None, "status": "cancelled"}
    assert "Recorded decision" not in result.output
    assert hosted["seen"] == []


def test_a_clash_is_described_with_the_judges_reason(hosted):
    hosted["refusal"] = {**CONFLICT, "conflicts": [CLASH]}
    result = decide()
    assert result.exit_code == 1
    assert "they clash: different day" in result.output


def test_json_mode_prints_the_refusal_as_json_and_exits_1(hosted):
    result = decide("--json")
    assert result.exit_code == 1
    first = json.loads(result.stdout.splitlines()[0])
    assert first["decision_id"] is None
    assert first["conflicts"] == [RULE]


def test_a_check_that_could_not_run_is_said_plainly(hosted):
    hosted["refusal"] = UNAVAILABLE
    result = decide()
    assert result.exit_code == 1
    assert "the conflict check could not run" in result.output


def test_cancel_cannot_be_mixed_with_a_choice(hosted):
    result = decide("--cancel", "--replace", "dec_monthly")
    assert result.exit_code == 2
    assert hosted["seen"] == []
