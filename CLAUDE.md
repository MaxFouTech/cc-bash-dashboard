# CLAUDE.md

## Project

cc-bash-dashboard — extracts, classifies, and visualizes bash commands from Claude Code sessions in a Grafana dashboard with interactive Claude Code integration.

## Key files

- `etl.py` — JSONL → SQLite pipeline (main data processing)
- `build_dashboard.py` — generates Grafana dashboard JSON (34 panels)
- `channel.ts` — MCP channel server bridging Grafana plugin to Claude Code (SSE streaming)
- `grafana-plugin/` — Grafana app plugin adding "Ask Claude Code" to panel menus
- `.mcp.json` — MCP server config for Claude Code
- `refresh.sh` — one-command data refresh + dashboard reimport
- `analyze_bash_commands.py` — standalone CLI report (no Grafana needed)
- `test_dashboard.py` — validates all panel queries against Grafana API

## Workflow

- Run `./refresh.sh` to rebuild data and update the dashboard
- Run `python3 test_dashboard.py` to validate all panels return data
- `dashboard.json` and `claude_bash.db` are generated — do not commit them
- To use "Ask Claude Code": `claude --dangerously-load-development-channels server:grafana-assistant`

## Grafana plugin rebuild

```bash
cd grafana-plugin && npm run build && cp -r dist/* /opt/homebrew/var/lib/grafana/plugins/claudecode-assistant-app/
```

## TODO

See [TODO.md](TODO.md) for public release tasks and planned improvements.
