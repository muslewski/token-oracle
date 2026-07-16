"""Hermetic tests for token_oracle.agent_status convention primitives."""

import json
from pathlib import Path

from token_oracle.agent_status import (
    atomic_write_json,
    read_fresh_json,
    resolve_status_dir,
    session_key,
    write_heartbeat,
)


def test_dir_resolution_order(monkeypatch, tmp_path):
    assert resolve_status_dir({"AGENT_STATUS_DIR": "/x"}) == Path("/x")
    assert resolve_status_dir({"XDG_RUNTIME_DIR": "/run/u"}) == Path("/run/u/agent-status")
    d = resolve_status_dir({})
    assert str(d).endswith(".local/state/agent-status")


def test_atomic_write_and_fresh_read(tmp_path):
    p = tmp_path / "providers" / "token-oracle.json"
    obj = {"schema": 1, "ts": 1000, "ttl_ms": 30000}
    assert atomic_write_json(p, obj)
    assert read_fresh_json(p, now_ms=1000 + 29999) == obj
    assert read_fresh_json(p, now_ms=1000 + 30000) is None  # expired


def test_corrupt_json_is_absent(tmp_path):
    p = tmp_path / "x.json"
    p.write_text("{nope")
    assert read_fresh_json(p, now_ms=0) is None


def test_write_failure_is_soft(tmp_path):
    ro = tmp_path / "ro"
    ro.mkdir()
    ro.chmod(0o400)
    assert atomic_write_json(ro / "sub" / "f.json", {"a": 1}) is False  # no raise


def test_session_key_sanitization():
    assert session_key("grok", "abc/12:3", 9) == "grok-abc_12_3"
    assert session_key("grok", None, 9) == "grok-pid9"


def test_heartbeat_matches_golden(tmp_path):
    write_heartbeat(
        tmp_path,
        now_ms=1784200000000,
        pid=1234,
        capabilities=["forecast", "ratelimits", "sessions"],
    )
    got = json.loads((tmp_path / "providers" / "token-oracle.json").read_text())
    golden = json.loads(Path("tests/fixtures/agent_status/heartbeat.json").read_text())
    assert got == golden
