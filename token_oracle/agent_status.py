"""Agent Status Provider convention (schema 1) — dir/read/write primitives.

Writes heartbeats under providers/ and session records under sessions/.
All I/O is soft-fail: never raises to callers; returns False/None on failure.
See status-herald docs AGENT-STATUS-PROVIDERS.md (sibling repo) for the
normative convention; this module is an independent implementation.

Kill-switch: set TOKEN_ORACLE_NO_AGENT_STATUS=1 to skip all convention writes
(consumed by statusline/sessions callers; this module still exposes primitives).
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path

SCHEMA = 1
TOOL = "token-oracle"
HEARTBEAT_TTL_MS = 30_000
SESSION_TTL_MS = 60_000

_SAFE_KEY = re.compile(r"[^A-Za-z0-9._-]+")


def resolve_status_dir(env: dict | None = None) -> Path:
    """1. $AGENT_STATUS_DIR  2. $XDG_RUNTIME_DIR/agent-status  3. ~/.local/state/agent-status"""
    e = env if env is not None else os.environ
    explicit = e.get("AGENT_STATUS_DIR")
    if explicit:
        return Path(explicit)
    xdg = e.get("XDG_RUNTIME_DIR")
    if xdg:
        return Path(xdg) / "agent-status"
    return Path(os.path.expanduser("~/.local/state/agent-status"))


def atomic_write_json(path: Path, obj: dict) -> bool:
    """mkdir -p parent; tempfile in same dir + os.replace. True on success, False on ANY failure."""
    try:
        path = Path(path)
        parent = path.parent
        if parent and str(parent) not in ("", "."):
            parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(parent) if parent else ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(obj, fh)
            os.replace(tmp, path)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            return False
        return True
    except Exception:
        return False


def _ts_field(obj: dict) -> int | None:
    """Heartbeat uses 'ts'; session records use 'updated_at'."""
    if "ts" in obj:
        try:
            return int(obj["ts"])
        except (TypeError, ValueError):
            return None
    if "updated_at" in obj:
        try:
            return int(obj["updated_at"])
        except (TypeError, ValueError):
            return None
    return None


def read_fresh_json(path: Path, now_ms: int) -> dict | None:
    """None if absent, corrupt, or now_ms - obj['ts'] >= obj['ttl_ms'] (session records use
    'updated_at' as ts field)."""
    try:
        path = Path(path)
        with open(path, encoding="utf-8") as fh:
            obj = json.load(fh)
        if not isinstance(obj, dict):
            return None
        ts = _ts_field(obj)
        ttl = obj.get("ttl_ms")
        if ts is None or ttl is None:
            return None
        try:
            ttl_i = int(ttl)
        except (TypeError, ValueError):
            return None
        if now_ms - ts >= ttl_i:
            return None
        return obj
    except Exception:
        return None


def _throttle_fresh(path: Path, half_ttl_ms: float) -> bool:
    """True if existing file mtime is younger than half_ttl_ms (skip rewrite)."""
    try:
        mtime = path.stat().st_mtime
        age_ms = (time.time() - mtime) * 1000.0
        return age_ms < half_ttl_ms
    except OSError:
        return False


def write_heartbeat(dir: Path, now_ms: int, pid: int, capabilities: list[str]) -> bool:
    """providers/token-oracle.json; throttled: skip (return True) if existing file mtime
    is younger than HEARTBEAT_TTL_MS/2."""
    try:
        path = Path(dir) / "providers" / f"{TOOL}.json"
        if path.is_file() and _throttle_fresh(path, HEARTBEAT_TTL_MS / 2):
            return True
        obj = {
            "schema": SCHEMA,
            "tool": TOOL,
            "pid": int(pid),
            "ts": int(now_ms),
            "ttl_ms": HEARTBEAT_TTL_MS,
            "capabilities": list(capabilities),
        }
        return atomic_write_json(path, obj)
    except Exception:
        return False


def session_key(source_cli: str, session_id: str | None, pid: int) -> str:
    """'<source_cli>-<session_id>' sanitized to [A-Za-z0-9._-]; fallback '<source_cli>-pid<pid>'."""
    if session_id:
        raw = f"{source_cli}-{session_id}"
    else:
        raw = f"{source_cli}-pid{pid}"
    return _SAFE_KEY.sub("_", raw)


def write_session_record(dir: Path, record: dict) -> bool:
    """sessions/<key>.json; fills schema/written_by/updated_at/ttl_ms defaults;
    throttled like heartbeat."""
    try:
        if not isinstance(record, dict):
            return False
        source_cli = record.get("source_cli") or "unknown"
        session_id = record.get("session_id")
        pid = int(record.get("pid") or 0)
        key = session_key(str(source_cli), session_id, pid)
        path = Path(dir) / "sessions" / f"{key}.json"

        if path.is_file() and _throttle_fresh(path, HEARTBEAT_TTL_MS / 2):
            return True

        now_ms = int(record.get("updated_at") or int(time.time() * 1000))
        started_at = record.get("started_at")
        if started_at is None and path.is_file():
            try:
                prev = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(prev, dict) and "started_at" in prev:
                    started_at = prev["started_at"]
            except Exception:
                started_at = None
        if started_at is None:
            started_at = now_ms

        out = dict(record)
        out.setdefault("schema", SCHEMA)
        out.setdefault("written_by", TOOL)
        out.setdefault("ttl_ms", SESSION_TTL_MS)
        out["updated_at"] = now_ms
        out["started_at"] = started_at
        # ensure required identity fields are typed sanely
        out["source_cli"] = str(source_cli)
        if session_id is not None:
            out["session_id"] = session_id
        out["pid"] = pid
        return atomic_write_json(path, out)
    except Exception:
        return False


def list_fresh_sessions(dir: Path, now_ms: int) -> list[dict]:
    """All fresh session records in dir/sessions/, corrupt/expired skipped."""
    out: list[dict] = []
    try:
        sessions = Path(dir) / "sessions"
        if not sessions.is_dir():
            return out
        for p in sessions.iterdir():
            if not p.is_file() or p.suffix != ".json":
                continue
            obj = read_fresh_json(p, now_ms)
            if obj is not None:
                out.append(obj)
    except Exception:
        return out
    return out


def agent_status_disabled(env: dict | None = None) -> bool:
    """True when TOKEN_ORACLE_NO_AGENT_STATUS is set (truthy non-empty)."""
    e = env if env is not None else os.environ
    v = e.get("TOKEN_ORACLE_NO_AGENT_STATUS", "")
    return bool(v) and v not in ("0", "false", "False", "no", "NO")


def _dedupe_session_records(records: list[dict]) -> list[dict]:
    """Dedupe by session_key; prefer written_by=token-oracle, then freshest updated_at."""
    by_key: dict[str, dict] = {}
    for rec in records:
        if not isinstance(rec, dict):
            continue
        key = session_key(
            str(rec.get("source_cli") or "unknown"),
            rec.get("session_id"),
            int(rec.get("pid") or 0),
        )
        prev = by_key.get(key)
        if prev is None:
            by_key[key] = rec
            continue
        prev_oracle = prev.get("written_by") == TOOL
        cur_oracle = rec.get("written_by") == TOOL
        if cur_oracle and not prev_oracle:
            by_key[key] = rec
        elif prev_oracle and not cur_oracle:
            continue
        else:
            try:
                cur_u = int(rec.get("updated_at") or 0)
            except (TypeError, ValueError):
                cur_u = 0
            try:
                prev_u = int(prev.get("updated_at") or 0)
            except (TypeError, ValueError):
                prev_u = 0
            if cur_u >= prev_u:
                by_key[key] = rec
    return list(by_key.values())


def _public_session_row(rec: dict, now_ms: int) -> dict:
    """Stable schema-1 row for oracle sessions --json (additive-only surface)."""
    try:
        updated = int(rec.get("updated_at") or now_ms)
    except (TypeError, ValueError):
        updated = now_ms
    row = {
        "source_cli": rec.get("source_cli"),
        "session_id": rec.get("session_id"),
        "pid": rec.get("pid"),
        "cwd": rec.get("cwd") or "",
        "model": rec.get("model"),
        "written_by": rec.get("written_by"),
        "age_ms": max(0, now_ms - updated),
    }
    if rec.get("effort") is not None:
        row["effort"] = rec["effort"]
    if rec.get("preset") is not None:
        row["preset"] = rec["preset"]
    return row


def collect_sessions_table(
    *,
    now_ms: int | None = None,
    env: dict | None = None,
    grok_home: Path | None = None,
    proc_root: Path | None = None,
    refresh_grok: bool = True,
) -> dict:
    """Refresh Grok records, list fresh sessions, return schema-1 table.

    Soft-fail: unreadable dir / discovery errors → {"schema":1,"sessions":[]}.
    """
    try:
        if now_ms is None:
            now_ms = int(time.time() * 1000)
        e = env if env is not None else os.environ
        status_dir = resolve_status_dir(e)

        if not agent_status_disabled(e):
            write_heartbeat(
                status_dir,
                now_ms,
                os.getpid(),
                ["forecast", "ratelimits", "sessions"],
            )
            if refresh_grok:
                try:
                    from .grok_sessions import discover_grok_sessions

                    gh = grok_home if grok_home is not None else Path(
                        os.path.expanduser("~/.grok")
                    )
                    pr = proc_root if proc_root is not None else Path("/proc")
                    for rec in discover_grok_sessions(gh, proc_root=pr, now_ms=now_ms):
                        write_session_record(status_dir, rec)
                except Exception:
                    pass

        records = list_fresh_sessions(status_dir, now_ms)
        deduped = _dedupe_session_records(records)
        # stable-ish sort: source_cli, session_id, pid
        deduped.sort(
            key=lambda r: (
                str(r.get("source_cli") or ""),
                str(r.get("session_id") or ""),
                int(r.get("pid") or 0),
            )
        )
        sessions = [_public_session_row(r, now_ms) for r in deduped]
        return {"schema": SCHEMA, "generated_at": now_ms, "sessions": sessions}
    except Exception:
        return {
            "schema": SCHEMA,
            "generated_at": int(now_ms if now_ms is not None else time.time() * 1000),
            "sessions": [],
        }


def upsert_from_claude_statusline(
    payload: dict,
    *,
    now_ms: int | None = None,
    env: dict | None = None,
    pid: int | None = None,
) -> bool:
    """Best-effort heartbeat + Claude session record from statusline stdin JSON.

    Soft-fail: never raises. Returns True if writes were attempted/skipped by
    throttle, False if disabled or payload unusable. Kill-switch:
    TOKEN_ORACLE_NO_AGENT_STATUS=1.
    """
    try:
        e = env if env is not None else os.environ
        if agent_status_disabled(e):
            return False
        if not isinstance(payload, dict):
            return False
        if now_ms is None:
            now_ms = int(time.time() * 1000)
        status_dir = resolve_status_dir(e)
        caps = ["forecast", "ratelimits", "sessions"]
        write_heartbeat(status_dir, now_ms, os.getpid(), caps)

        session_id = payload.get("session_id")
        model_obj = payload.get("model")
        model_id = None
        if isinstance(model_obj, dict):
            model_id = model_obj.get("id") or model_obj.get("display_name")
        elif isinstance(model_obj, str):
            model_id = model_obj
        if not model_id:
            model_id = "claude"

        workspace = payload.get("workspace") if isinstance(payload.get("workspace"), dict) else {}
        cwd = workspace.get("current_dir") or payload.get("cwd") or ""

        rec_pid = payload.get("pid")
        if rec_pid is None:
            rec_pid = pid if pid is not None else os.getppid()
        try:
            rec_pid = int(rec_pid)
        except (TypeError, ValueError):
            rec_pid = os.getppid()

        record = {
            "source_cli": "claude",
            "session_id": session_id,
            "pid": rec_pid,
            "cwd": cwd,
            "model": model_id,
            "updated_at": now_ms,
        }
        write_session_record(status_dir, record)
        return True
    except Exception:
        return False
