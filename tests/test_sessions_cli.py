"""Tests for oracle sessions --json (schema 1 live session table)."""

import json

from token_oracle.agent_status import atomic_write_json, collect_sessions_table
from token_oracle.cli.main import main


def _no_grok(monkeypatch):
    """Hermetic: never touch real ~/.grok or /proc during CLI tests."""
    monkeypatch.setattr(
        "token_oracle.grok_sessions.discover_grok_sessions",
        lambda *a, **k: [],
    )


def test_sessions_json_filters_expired_and_corrupt(tmp_path, monkeypatch, capsys):
    _no_grok(monkeypatch)
    status_dir = tmp_path / "as"
    status_dir.mkdir()
    env = {"AGENT_STATUS_DIR": str(status_dir)}
    monkeypatch.setenv("AGENT_STATUS_DIR", str(status_dir))
    monkeypatch.delenv("TOKEN_ORACLE_NO_AGENT_STATUS", raising=False)

    now_ms = 1784200200000
    # fresh
    atomic_write_json(
        status_dir / "sessions" / "claude-fresh1.json",
        {
            "schema": 1,
            "source_cli": "claude",
            "session_id": "fresh1",
            "pid": 100,
            "cwd": "/repo",
            "model": "claude-fable-5",
            "written_by": "token-oracle",
            "started_at": now_ms - 10_000,
            "updated_at": now_ms - 5_000,
            "ttl_ms": 60_000,
        },
    )
    # expired
    atomic_write_json(
        status_dir / "sessions" / "claude-old.json",
        {
            "schema": 1,
            "source_cli": "claude",
            "session_id": "old",
            "pid": 101,
            "cwd": "/old",
            "model": "x",
            "written_by": "token-oracle",
            "started_at": now_ms - 1_000_000,
            "updated_at": now_ms - 120_000,
            "ttl_ms": 60_000,
        },
    )
    # corrupt
    (status_dir / "sessions" / "claude-bad.json").write_text("{nope")

    table = collect_sessions_table(
        now_ms=now_ms,
        env=env,
        refresh_grok=False,
    )
    assert table["schema"] == 1
    assert table["generated_at"] == now_ms
    assert len(table["sessions"]) == 1
    row = table["sessions"][0]
    assert row["session_id"] == "fresh1"
    assert row["model"] == "claude-fable-5"
    assert row["age_ms"] == 5_000
    assert row["written_by"] == "token-oracle"

    # CLI entry (uses os.environ AGENT_STATUS_DIR; Grok discovery stubbed)
    rc = main(["sessions", "--json", "--now", str(now_ms / 1000.0)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["schema"] == 1
    assert len(out["sessions"]) == 1
    assert out["sessions"][0]["session_id"] == "fresh1"


def test_sessions_empty_on_unreadable_dir(tmp_path, monkeypatch, capsys):
    _no_grok(monkeypatch)
    # point at a path that cannot be listed as sessions (file, not dir of sessions)
    bad = tmp_path / "not-a-dir"
    bad.write_text("x")
    monkeypatch.setenv("AGENT_STATUS_DIR", str(bad))
    table = collect_sessions_table(
        now_ms=1000, env={"AGENT_STATUS_DIR": str(bad)}, refresh_grok=False
    )
    assert table["schema"] == 1
    assert table["sessions"] == []

    rc = main(["sessions", "--json", "--now", "1"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["sessions"] == []


def test_sessions_dedupe_prefers_token_oracle(tmp_path, monkeypatch):
    status_dir = tmp_path / "as"
    env = {"AGENT_STATUS_DIR": str(status_dir)}
    monkeypatch.setenv("AGENT_STATUS_DIR", str(status_dir))
    now_ms = 1784200200000
    # Spec: prefer written_by token-oracle, then freshest.
    # Two files share identity; dedupe collapses by session_key(content).
    atomic_write_json(
        status_dir / "sessions" / "grok-abc-armory-copy.json",
        {
            "schema": 1,
            "source_cli": "grok",
            "session_id": "abc",
            "pid": 9,
            "cwd": "/r",
            "model": "from-armory",
            "written_by": "llm-armory",
            "started_at": now_ms - 20_000,
            "updated_at": now_ms - 500,  # fresher timestamp
            "ttl_ms": 60_000,
        },
    )
    atomic_write_json(
        status_dir / "sessions" / "grok-abc-oracle.json",
        {
            "schema": 1,
            "source_cli": "grok",
            "session_id": "abc",
            "pid": 9,
            "cwd": "/r",
            "model": "from-oracle",
            "effort": "high",
            "written_by": "token-oracle",
            "started_at": now_ms - 20_000,
            "updated_at": now_ms - 2000,  # older than armory
            "ttl_ms": 60_000,
        },
    )
    table = collect_sessions_table(now_ms=now_ms, env=env, refresh_grok=False)
    assert len(table["sessions"]) == 1
    assert table["sessions"][0]["model"] == "from-oracle"
    assert table["sessions"][0]["effort"] == "high"


def test_sessions_human_table_empty(tmp_path, monkeypatch, capsys):
    _no_grok(monkeypatch)
    monkeypatch.setenv("AGENT_STATUS_DIR", str(tmp_path / "empty-as"))
    rc = main(["sessions", "--now", "1"])
    assert rc == 0
    assert "no live sessions" in capsys.readouterr().out
