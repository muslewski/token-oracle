# Interop — Agent Status Providers

token-oracle's side of the optional **Agent Status Providers** convention.
Oracle remains standalone: forecasts, rate-limit ingest, statusline, and
dashboard work with no siblings installed. When status-herald, agentic-sage,
or llm-armory are co-installed, they read the artifacts below; missing
siblings never error.

**Normative schema** (directory layout, field tables, freshness rules) lives
only in:

[Agent Status Providers (status-herald)](https://github.com/muslewski/status-herald/blob/main/docs/AGENT-STATUS-PROVIDERS.md)

This file documents **what oracle writes and publishes** — not the shared
schema.

---

## What oracle writes (convention)

Root directory resolution follows the convention (`$AGENT_STATUS_DIR` →
`$XDG_RUNTIME_DIR/agent-status/` → `~/.local/state/agent-status/`). All
convention I/O is soft-fail: failures never break `oracle statusline` or
other CLI paths.

### Provider heartbeat

| | |
|--|--|
| Path | `providers/token-oracle.json` |
| Tool id | `token-oracle` |
| Capabilities | `["forecast", "ratelimits", "sessions"]` |

Written (throttled) when:

- `oracle statusline` runs with Claude Code statusline JSON on stdin
- `oracle sessions` (human or `--json`) runs and the kill switch is off

### Session records

| Writer path | When | `source_cli` |
|-------------|------|--------------|
| Statusline tick | Claude Code pipes statusline JSON into `oracle statusline` | `claude` |
| Grok scanner | `oracle sessions` refreshes live Grok processes | `grok` |

Implementation modules:

- `token_oracle/agent_status.py` — resolve dir, heartbeat, session write/list,
  Claude statusline upsert, `oracle sessions --json` table builder
- `token_oracle/grok_sessions.py` — live Grok discovery (`active_sessions.json`
  + `/proc` cmdline for `--model` / `--effort`)

Writes are throttled (skip rewrite when the file mtime is younger than half
the heartbeat TTL). Session records prefer oracle-authored rows when
deduplicating against other writers (e.g. llm-armory launch stamps).

### Kill switch

```bash
export TOKEN_ORACLE_NO_AGENT_STATUS=1
```

When set (any truthy value other than `0` / `false` / `no`), statusline and
`oracle sessions` skip convention **writes**. Reads of existing records for
the sessions table still proceed. Primitives in `agent_status.py` remain
callable for tests.

Override the convention root with `AGENT_STATUS_DIR` if needed.

---

## What oracle publishes (own artifacts)

These are oracle's long-standing machine-readable outputs — separate from the
agent-status directory. They are the token/rate-limit contract consumers
should depend on:

| Artifact | Default path | Produced by |
|----------|--------------|-------------|
| Forecast snapshot | `~/.local/share/token-oracle/forecast.json` | `oracle snapshot` (also `forecast` / `statusline` / `tmux` when `snapshot_writethrough` is true) |
| Rate-limit ingest | `~/.local/share/token-oracle/ratelimits.json` | Claude statusline stdin → `oracle statusline` |
| Live session table | stdout | `oracle sessions --json` |

(`XDG_DATA_HOME` replaces `~/.local/share` when set.)

Older **token-forecast** path names are deprecated; consumers should use the
token-oracle paths above. Status-herald's migration notes for removed
token-forecast defaults live in its
[CHANGELOG](https://github.com/muslewski/status-herald/blob/main/CHANGELOG.md).

Snapshot field reference: [ADAPTERS.md](./ADAPTERS.md).

### `oracle sessions --json` (schema 1)

Live table of **fresh** session records under the convention dir (after a
best-effort Grok refresh). Soft-fail → empty `sessions` array.

```json
{
  "schema": 1,
  "generated_at": 1784217247339,
  "sessions": [
    {
      "source_cli": "claude",
      "session_id": "abc123def456",
      "pid": 4321,
      "cwd": "/home/user/repo",
      "model": "claude-sonnet-4",
      "written_by": "token-oracle",
      "age_ms": 4200
    },
    {
      "source_cli": "grok",
      "session_id": "xyz789",
      "pid": 8765,
      "cwd": "/home/user/other",
      "model": "grok-4.5",
      "written_by": "token-oracle",
      "age_ms": 800,
      "effort": "high"
    }
  ]
}
```

| Field | Always | Notes |
|-------|--------|--------|
| `schema` | yes | `1` |
| `generated_at` | yes | Unix **milliseconds** at table build |
| `sessions` | yes | Array (may be empty) |
| `source_cli` | yes | e.g. `claude`, `grok` |
| `session_id` | yes | May be `null` when only pid is known |
| `pid` | yes | Process id |
| `cwd` | yes | String (may be empty) |
| `model` | yes | May be `null` for some third-party records |
| `written_by` | yes | e.g. `token-oracle`, `llm-armory` |
| `age_ms` | yes | `now − updated_at` (clamped ≥ 0) |
| `effort` | no | Present when known (Grok argv, etc.) |
| `preset` | no | Present when a launcher stamped one |

Human form (no `--json`): compact table, or `no live sessions`.

---

## Sibling roles (oracle's view)

| Sibling | How it uses oracle |
|---------|-------------------|
| [status-herald](https://github.com/muslewski/status-herald) | Reads `forecast.json` / `ratelimits.json` for bar token segment and curtain model line; may also read convention heartbeats/sessions |
| [agentic-sage](https://github.com/muslewski/agentic-sage) | Optional `tokenForecastPath` → `forecast.json`; war MODEL column can use session records |
| [llm-armory](https://github.com/muslewski/llm-armory) | Stamps launch session records; oracle refreshes model truth on later ticks |

See also: [README — Works well with](./README.md#works-well-with).
