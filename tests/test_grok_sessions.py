"""Hermetic tests for Grok live-session discovery (fake grok_home + /proc)."""

import json
from pathlib import Path

from token_oracle.grok_sessions import discover_grok_sessions


def _write_cmdline(proc_root: Path, pid: int, args: list[str]) -> None:
    d = proc_root / str(pid)
    d.mkdir(parents=True)
    (d / "cmdline").write_bytes(b"\0".join(a.encode() for a in args) + b"\0")


def test_discover_live_with_model_effort(tmp_path):
    grok_home = tmp_path / "grok"
    grok_home.mkdir()
    proc_root = tmp_path / "proc"
    proc_root.mkdir()

    active = [
        {"session_id": "abc123", "pid": 111, "cwd": "/home/user/repo"},
        {"session_id": "dead999", "pid": 222, "cwd": "/tmp"},
    ]
    (grok_home / "active_sessions.json").write_text(json.dumps(active))
    _write_cmdline(proc_root, 111, ["grok", "--model", "grok-4.5", "--effort", "high"])
    # pid 222 has no /proc entry → dead

    now_ms = 1784200100000
    got = discover_grok_sessions(grok_home, proc_root=proc_root, now_ms=now_ms)
    assert len(got) == 1
    rec = got[0]
    assert rec["source_cli"] == "grok"
    assert rec["session_id"] == "abc123"
    assert rec["pid"] == 111
    assert rec["cwd"] == "/home/user/repo"
    assert rec["model"] == "grok-4.5"
    assert rec["effort"] == "high"
    assert rec["written_by"] == "token-oracle"
    assert rec["updated_at"] == now_ms
    assert rec["ttl_ms"] == 60000


def test_discover_missing_model_defaults(tmp_path):
    grok_home = tmp_path / "grok"
    grok_home.mkdir()
    proc_root = tmp_path / "proc"
    proc_root.mkdir()
    (grok_home / "active_sessions.json").write_text(
        json.dumps([{"session_id": "x", "pid": 7, "cwd": "/r"}])
    )
    _write_cmdline(proc_root, 7, ["grok", "chat"])
    got = discover_grok_sessions(grok_home, proc_root=proc_root, now_ms=1000)
    assert len(got) == 1
    assert got[0]["model"] == "grok"
    assert "effort" not in got[0]


def test_corrupt_active_sessions_returns_empty(tmp_path):
    grok_home = tmp_path / "grok"
    grok_home.mkdir()
    (grok_home / "active_sessions.json").write_text("{nope")
    got = discover_grok_sessions(grok_home, proc_root=tmp_path / "proc", now_ms=0)
    assert got == []


def test_missing_active_file_returns_empty(tmp_path):
    grok_home = tmp_path / "grok"
    grok_home.mkdir()
    got = discover_grok_sessions(grok_home, proc_root=tmp_path / "proc", now_ms=0)
    assert got == []


def test_sessionId_camel_case_accepted(tmp_path):
    grok_home = tmp_path / "grok"
    grok_home.mkdir()
    proc_root = tmp_path / "proc"
    proc_root.mkdir()
    (grok_home / "active_sessions.json").write_text(
        json.dumps([{"sessionId": "camel", "pid": 3, "cwd": "/c"}])
    )
    _write_cmdline(proc_root, 3, ["grok", "--model", "m1"])
    got = discover_grok_sessions(grok_home, proc_root=proc_root, now_ms=50)
    assert got[0]["session_id"] == "camel"
    assert got[0]["model"] == "m1"
