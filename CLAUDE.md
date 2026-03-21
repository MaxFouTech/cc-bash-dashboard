# CLAUDE.md

## Project

Claude Code Bash Command Analyzer — extracts, classifies, and visualizes bash commands from Claude Code sessions in a Grafana dashboard.

## Key files

- `etl.py` — JSONL → SQLite pipeline (main data processing)
- `build_dashboard.py` — generates Grafana dashboard JSON (34 panels)
- `refresh.sh` — one-command data refresh + dashboard reimport
- `analyze_bash_commands.py` — standalone CLI report (no Grafana needed)
- `test_dashboard.py` — validates all panel queries against Grafana API

## Workflow

- Run `./refresh.sh` to rebuild data and update the dashboard
- Run `python3 test_dashboard.py` to validate all panels return data
- `dashboard.json` and `claude_bash.db` are generated — do not commit them

## TODO

See [TODO.md](TODO.md) for public release tasks and planned improvements.
