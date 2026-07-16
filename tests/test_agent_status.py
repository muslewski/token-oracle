"""Hermetic tests for token_oracle.agent_status convention primitives."""

import json
from pathlib import Path

from token_oracle.agent_status import (
    atomic_write_json,
    read_fresh_json,
    resolve_status_dir,
    session_key,
    upsert_from_claude_statusline,
    write_heartbeat,
)


def _claude_statusline_payload():
    return {
        "session_id": "def456",
        "model": {"id": "claude-fable-5", "display_name": "Fable"},
        "workspace": {"current_dir": "/home/user/repo"},
        "pid": 4321,
        "rate_limits": {
            "five_hour": {"used_percentage": 1.0, "resets_at": 9999999999},
        },
    }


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


def test_statusline_upserts_session_and_heartbeat(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_STATUS_DIR", str(tmp_path))
    monkeypatch.delenv("TOKEN_ORACLE_NO_AGENT_STATUS", raising=False)
    payload = _claude_statusline_payload()
    now_ms = 1784200000000
    assert upsert_from_claude_statusline(payload, now_ms=now_ms, env=dict(**{
        "AGENT_STATUS_DIR": str(tmp_path),
    }))
    sess = tmp_path / "sessions" / "claude-def456.json"
    assert sess.is_file()
    rec = json.loads(sess.read_text())
    assert rec["model"] == "claude-fable-5"
    assert rec["source_cli"] == "claude"
    assert rec["session_id"] == "def456"
    assert rec["pid"] == 4321
    assert rec["cwd"] == "/home/user/repo"
    assert rec["written_by"] == "token-oracle"
    assert (tmp_path / "providers" / "token-oracle.json").is_file()

    # second call within throttle window: mtime unchanged
    mtime1 = sess.stat().st_mtime
    assert upsert_from_claude_statusline(
        payload,
        now_ms=now_ms + 1000,
        env={"AGENT_STATUS_DIR": str(tmp_path)},
    )
    mtime2 = sess.stat().st_mtime
    assert mtime2 == mtime1


def test_statusline_kill_switch_skips_writes(tmp_path, monkeypatch):
    env = {
        "AGENT_STATUS_DIR": str(tmp_path),
        "TOKEN_ORACLE_NO_AGENT_STATUS": "1",
    }
    monkeypatch.setenv("AGENT_STATUS_DIR", str(tmp_path))
    monkeypatch.setenv("TOKEN_ORACLE_NO_AGENT_STATUS", "1")
    payload = _claude_statusline_payload()
    assert upsert_from_claude_statusline(payload, now_ms=1784200000000, env=env) is False
    assert not (tmp_path / "sessions").exists()
    assert not (tmp_path / "providers").exists()


def test_statusline_cli_writes_agent_status(tmp_path, monkeypatch, capsys):
    """Full statusline CLI path writes convention files (soft-fail, no stderr)."""
    import io
    import sys

    from token_oracle.cli.main import main

    feed = tmp_path / "feed.json"
    feed.write_text(json.dumps([[100000.0 - 100.0, 250]]))
    cfg = tmp_path / "cfg.json"
    cfg.write_text(
        json.dumps(
            {
                "source": "generic",
                "source_opts": {"events_path": str(feed)},
                "cache_path": str(tmp_path / "cache.json"),
                "windows": [{"name": "5h", "cap": 1000, "period_secs": 18000}],
            }
        )
    )
    status_dir = tmp_path / "agent-status"
    monkeypatch.setenv("AGENT_STATUS_DIR", str(status_dir))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.delenv("TOKEN_ORACLE_NO_AGENT_STATUS", raising=False)

    payload = json.dumps(_claude_statusline_payload())
    fake = io.StringIO(payload)
    fake.isatty = lambda: False  # type: ignore[method-assign]
    monkeypatch.setattr(sys, "stdin", fake)

    rc = main(["statusline", "--config", str(cfg), "--now", "100000"])
    assert rc == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    sess = status_dir / "sessions" / "claude-def456.json"
    assert sess.is_file()
    assert json.loads(sess.read_text())["model"] == "claude-fable-5"
