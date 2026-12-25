"""Quick saves through the app share one worker (BUG-LITE-WORKERS-PILE-UP-ON-QUICK-SAVES-1).

Real CLI processes, a real daemon, real workers, locks and SQLite. Every Python process the app starts loads a
``sitecustomize`` that logs its command line, so each started worker is counted, however short it lived.
"""

import json
import os
import signal
import sqlite3
import subprocess
import sys
import time

import httpx
import psutil
import pytest

SAVES = 12

# Logs every start and refuses outside connections. A worker waits before it loads while ``hold-workers`` exists (a slow
# machine, made certain; at most a minute, well inside core's limit for a loading worker), or dies there once if asked.
GUARD = """
import json, os, socket, sys, time
sys.modules["claude_agent_sdk"] = None
_root = os.environ["START_ONCE_ROOT"]
_real = socket.socket.connect
def _connect(self, address):
    host = address[0] if isinstance(address, tuple) else None
    if host is not None and host not in ("127.0.0.1", "::1", "localhost"):
        raise OSError("test guard: non-loopback connect refused")
    return _real(self, address)
socket.socket.connect = _connect
with open(os.path.join(_root, "starts.log"), "a") as log:
    log.write(json.dumps([os.getpid(), sys.orig_argv]) + "\\n")
if "smartmemory_app.worker_entry" in sys.orig_argv:
    try:
        os.unlink(os.path.join(_root, "next-worker-dies"))
    except FileNotFoundError:
        pass
    else:
        os._exit(3)
    _until = time.monotonic() + 60
    while os.path.exists(os.path.join(_root, "hold-workers")) and time.monotonic() < _until:
        time.sleep(0.1)
"""

ADD_DAEMON_DOWN = """
import sys
from smartmemory_app import cli
cli._daemon_request = lambda *a, **k: None
cli.cli(["add", sys.argv[1]], standalone_mode=False)
"""


class App:
    """The installed app on a throwaway store, in its own processes."""

    def __init__(self, root, port):
        self.root, self.port = root, port
        self.store = (root / "store").resolve()
        site = root / "site"
        site.mkdir()
        (site / "sitecustomize.py").write_text(GUARD)
        self.env = {
            "HOME": str(root / "home"),
            "PATH": os.environ["PATH"],
            "PYTHONPATH": os.pathsep.join([str(site), *filter(None, sys.path)]),
            "XDG_CONFIG_HOME": str(root / "config"),
            "START_ONCE_ROOT": str(root),
            "HF_HOME": os.environ["HF_HOME"],
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "PYTHON_KEYRING_BACKEND": "keyring.backends.null.Keyring",
            "SMARTMEMORY_DATA_DIR": str(self.store),
            "SMARTMEMORY_DAEMON_PORT": str(port),
            "SMARTMEMORY_NO_WARM": "1",
            "SMARTMEMORY_NO_UPDATE_CHECK": "1",
            "SMARTMEMORY_CRASH_REPORTS": "0",
            "SMARTMEMORY_ENV_CHECK": "0",
            "SMARTMEMORY_HOOK_SYNC": "0",
            "SMARTMEMORY_HOOK_AUTOSTART": "0",
        }
        (root / "home").mkdir()
        self.python(
            "from smartmemory_app.config import SmartMemoryConfig, save_config\n"
            f"save_config(SmartMemoryConfig(mode='local', data_dir={str(self.store)!r}, "
            f"llm_provider='none', daemon_port={port}))"
        )

    def python(self, script, *args):
        done = subprocess.run(
            [sys.executable, "-c", script, *args],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-4000:]
        return done.stdout

    def add(self, number):
        self.python(ADD_DAEMON_DOWN, f"Alice wrote note {number} about telescopes.")

    def workers(self):
        """PIDs of every worker started so far, dead ones included."""
        rows = [
            json.loads(line)
            for line in (self.root / "starts.log").read_text().splitlines()
        ]
        return [
            pid
            for pid, argv in rows
            if "smartmemory_app.worker_entry" in argv and str(self.store) in argv
        ]

    def query(self, sql):
        with sqlite3.connect(self.store / "memory.db", timeout=30) as conn:
            return conn.execute(sql).fetchall()

    def open_boxes(self):
        tables = {
            row[0]
            for row in self.query("SELECT name FROM sqlite_master WHERE type='table'")
        }
        return sum(
            self.query(
                f"SELECT COUNT(*) FROM {table} WHERE status IN ('pending','running')"
            )[0][0]
            for table in ("work_nodes", "wg_box")
            if table in tables
        )

    def wait_all_finished(self, saves):
        """Every save's run has ended and nothing is left open."""
        deadline = time.monotonic() + 240
        while True:
            finished = self.query("SELECT COUNT(DISTINCT run_id) FROM wg_terminal")[0][
                0
            ]
            left = self.open_boxes()
            if finished >= saves and left == 0:
                return
            assert time.monotonic() < deadline, (
                f"{finished} of {saves} saves finished, {left} boxes open: "
                + (self.store / "worker.log").read_text(errors="replace")[-3000:]
            )
            time.sleep(0.3)

    def close(self):
        pids = set(self.workers())
        try:
            pids.add(int((self.store / "daemon.pid").read_text().split()[0]))
        except (OSError, ValueError, IndexError):
            pass
        for pid in pids:
            try:
                process = psutil.Process(pid)
                if str(self.root) not in process.environ().get("START_ONCE_ROOT", ""):
                    continue
                process.send_signal(signal.SIGTERM)
                process.wait(timeout=20)
            except psutil.TimeoutExpired:
                process.kill()
            except psutil.Error:
                pass


@pytest.fixture
def app(tmp_path, cli_test_port):
    root = tmp_path / "app"
    root.mkdir()
    port = int(os.environ["SMARTMEMORY_DAEMON_PORT"])
    running = App(root, port)
    try:
        yield running
    finally:
        running.close()


def test_twelve_quick_command_line_saves_start_one_worker(app):
    (app.root / "hold-workers").touch()
    for number in range(SAVES):
        app.add(number)
    assert len(app.workers()) == 1
    (app.root / "hold-workers").unlink()
    app.wait_all_finished(SAVES)
    assert len(app.workers()) == 1


def test_daemon_start_and_twelve_quick_saves_start_one_worker(app):
    (app.root / "hold-workers").touch()
    app.python("from smartmemory_app import daemon; daemon.start_daemon()")
    with httpx.Client(
        base_url=f"http://127.0.0.1:{app.port}", timeout=120, trust_env=False
    ) as client:
        for number in range(SAVES):
            reply = client.post(
                "/memory/ingest",
                json={"content": f"Alice wrote note {number} about telescopes."},
            )
            assert reply.status_code == 200, reply.text[:500]
    assert len(app.workers()) == 1
    (app.root / "hold-workers").unlink()
    app.wait_all_finished(SAVES)
    assert len(app.workers()) == 1


def test_next_save_replaces_a_worker_that_died_at_its_start(app):
    (app.root / "next-worker-dies").touch()
    app.add(1)
    deadline = time.monotonic() + 60
    while (app.root / "next-worker-dies").exists():
        assert time.monotonic() < deadline, "no worker was started"
        time.sleep(0.1)
    assert app.open_boxes() > 0
    app.add(2)
    app.wait_all_finished(2)
    assert len(app.workers()) == 2
