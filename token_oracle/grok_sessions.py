"""Live Grok CLI session discovery via active_sessions.json + /proc argv.

All filesystem roots are injectable for hermetic tests. Soft-fail throughout:
corrupt/missing files → empty list; never raises to callers.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from .agent_status import SESSION_TTL_MS, TOOL


def _read_active(path: Path) -> list:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, list):
            return data
        return []
    except Exception:
        return []


def _pid_alive(proc_root: Path, pid: int) -> bool:
    try:
        return (proc_root / str(pid)).is_dir()
    except Exception:
        return False


def _read_cmdline(proc_root: Path, pid: int) -> list[str]:
    try:
        raw = (proc_root / str(pid) / "cmdline").read_bytes()
        parts = raw.split(b"\0")
        return [p.decode("utf-8", errors="replace") for p in parts if p]
    except Exception:
        return []


def _arg_value(argv: list[str], flag: str) -> str | None:
    """Value after ``flag`` (e.g. --model / --effort), or flag=value form."""
    for i, a in enumerate(argv):
        if a == flag:
            if i + 1 < len(argv):
                v = (argv[i + 1] or "").strip()
                return v or None
            return None
        prefix = flag + "="
        if a.startswith(prefix):
            v = a[len(prefix) :].strip()
            return v or None
    return None


def discover_grok_sessions(
    grok_home: Path,
    proc_root: Path = Path("/proc"),
    now_ms: int | None = None,
) -> list[dict]:
    """Return session-record dicts (source_cli='grok') for live Grok CLI processes.

    - read grok_home/'active_sessions.json' (list of {pid, cwd, session_id|sessionId,...})
    - keep entries whose pid is alive (proc_root/<pid> exists)
    - model/effort from proc_root/<pid>/cmdline after --model / --effort;
      missing model → 'grok'; missing effort → key omitted
    """
    try:
        if now_ms is None:
            now_ms = int(time.time() * 1000)
        grok_home = Path(grok_home)
        proc_root = Path(proc_root)
        active = _read_active(grok_home / "active_sessions.json")
        out: list[dict] = []
        for entry in active:
            try:
                if not isinstance(entry, dict):
                    continue
                pid = entry.get("pid")
                try:
                    pid_i = int(pid)
                except (TypeError, ValueError):
                    continue
                if not _pid_alive(proc_root, pid_i):
                    continue
                session_id = entry.get("session_id") or entry.get("sessionId") or None
                cwd = entry.get("cwd") or ""
                argv = _read_cmdline(proc_root, pid_i)
                model = _arg_value(argv, "--model") or "grok"
                effort = _arg_value(argv, "--effort")
                rec: dict = {
                    "schema": 1,
                    "source_cli": "grok",
                    "session_id": session_id,
                    "pid": pid_i,
                    "cwd": cwd,
                    "model": model,
                    "written_by": TOOL,
                    "started_at": now_ms,
                    "updated_at": now_ms,
                    "ttl_ms": SESSION_TTL_MS,
                }
                if effort:
                    rec["effort"] = effort
                # Prefer opened_at from active list as started_at when present (ms or ISO skip)
                opened = entry.get("opened_at")
                if isinstance(opened, (int, float)):
                    rec["started_at"] = int(opened)
                out.append(rec)
            except Exception:
                continue
        return out
    except Exception:
        return []
