baseline: 2 failed (pre-existing, not fixing) — tests/test_cli.py::test_statusline_runs, tests/test_dashboard.py::test_size_none_unchanged; 374 passed
task 1: done — agent_status primitives + golden fixtures (commit 4189a0c)
task 2: done — statusline upserts claude sessions + heartbeat (commit 5a39a73)
task 3: done — discover_grok_sessions via active_sessions + /proc cmdline (commit 44b8b69)
task 4: done — oracle sessions --json live session table (commit 308c98f)
final: pytest 393 passed, 1 failed (pre-existing test_statusline_runs only); ruff check . clean; 4 commits
live oracle sessions --json: schema 1, n=22 (5 live grok via discovery + armory claude fixture records); sample:
  {"source_cli":"claude","session_id":null,"pid":1307550,"model":"fixture-model-pro","written_by":"llm-armory","preset":"test",...}
  grok rows also present (source_cli=grok, model=grok or argv model)
task docs-2: done — INTEROP.md + README Works well with + CHANGELOG Unreleased + AGENTS pointer (commit docs only); pytest 393 passed, 1 pre-existing fail; ruff clean
task 2 (docs): done — INTEROP.md + README Works well with + CHANGELOG Unreleased + AGENTS pointer (commit 72f82d5); pytest 393 passed, 1 pre-existing fail; ruff clean
