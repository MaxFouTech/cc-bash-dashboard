# Claude Code Bash Command Analyzer

A Grafana dashboard that extracts, classifies, and visualizes every bash command executed during [Claude Code](https://docs.anthropic.com/en/docs/claude-code) sessions. Surface security risks, detect inefficiencies, and understand your usage patterns.

## What it does

Claude Code stores full session transcripts as JSONL files in `~/.claude/projects/`. This tool parses those files, extracts every `Bash` tool invocation, and loads them into a SQLite database with rich metadata. A Grafana dashboard then visualizes the data across 34 panels.

### Data flow

```
~/.claude/projects/*/*.jsonl
        │
        ▼
   etl.py  ──→  claude_bash.db  ──→  Grafana Dashboard
   (extract,     (SQLite)             (34 panels,
    classify,                          4 sections)
    detect)
```

## Dashboard sections

### 1. Overview
- Total commands, sessions, projects (KPI cards)
- Commands over time (bar chart)
- Category distribution (pie chart — Git, Package Management, Server/Process, etc.)
- Top 20 base commands
- Full command drill-down table with flag highlighting

### 2. Security & Hygiene
- **Secrets detected** in command arguments (API keys, tokens, passwords) with type breakdown
- **Destructive commands** audit (`rm -rf`, `git push --force`, `--no-verify`, `kill -9`, etc.)
- `.env` and credential file access log
- Security risk score per project

### 3. Efficiency & Quality
- **Tool misuse rate** — commands like `cat`, `grep`, `find`, `sed` that should use Claude's built-in Read, Grep, Glob, Edit tools
- **Redundant commands** — identical consecutive commands (wasted cycles)
- **Kill/restart cycles** — server thrashing patterns
- Background command lifecycle
- Commands per session distribution

### 4. Patterns & Exploration
- Activity heatmap (day of week x hour)
- Project technology profiles (which tools are used where)
- Session warmup fingerprints (first 3 commands per session)
- Command complexity distribution (pipes, subshells)
- Git sub-command breakdown
- Longest commands

## Detection patterns

### Secrets (13 patterns)
Anthropic API keys, OpenAI keys, GitHub PATs, GitLab PATs, Slack tokens, Google API keys, AWS access keys, Bearer tokens, passwords and generic secrets in arguments.

### Destructive operations (12 patterns)
`rm -rf`, `git reset --hard`, `git push --force`, `git clean -f`, `git checkout -- .`, `git branch -D`, `--no-verify`, `kill -9`, `dropdb`, `DROP TABLE/DATABASE`.

### Command categories (15)
Git, Package Management, Build/Compile, Test/Lint, Server/Process, File Operations, File Viewing, Search, Network, Docker/Containers, Cloud/CLI Tools, Directory Navigation, Text Processing, Environment/Shell, Media Processing.

## Setup

### Prerequisites
- Python 3.10+
- Grafana (open source, free)
- Claude Code session history (`~/.claude/projects/`)

No external Python packages required — uses only the standard library.

### Install

```bash
# Install Grafana
brew install grafana
brew services start grafana

# Install SQLite datasource plugin
grafana cli \
  --homepath "$(brew --prefix grafana)/share/grafana" \
  --configOverrides "paths.data=/opt/homebrew/var/lib/grafana" \
  plugins install frser-sqlite-datasource

# Restart to load plugin
brew services restart grafana
```

### Configure

```bash
# Set your Grafana admin password
echo "GRAFANA_ADMIN_PASSWORD=your_password_here" > .env

# Create the SQLite datasource in Grafana
curl -s -X POST -u "admin:your_password_here" "http://localhost:3000/api/datasources" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Claude Bash SQLite",
    "type": "frser-sqlite-datasource",
    "access": "proxy",
    "uid": "claude-bash-sqlite",
    "jsonData": { "path": "/opt/homebrew/var/lib/grafana/claude_bash.db" }
  }'

# Enable the plugin
curl -s -X POST -u "admin:your_password_here" \
  "http://localhost:3000/api/plugins/frser-sqlite-datasource/settings" \
  -H "Content-Type: application/json" -d '{"enabled": true}'
```

### Run

```bash
# First run (or refresh data anytime)
./refresh.sh
```

This runs the ETL, copies the database to Grafana's data directory, builds the dashboard JSON, and imports it.

**Dashboard URL:** http://localhost:3000/d/claude-bash-analysis

## Files

| File | Purpose |
|---|---|
| `etl.py` | Extract bash commands from JSONL, classify, detect secrets/issues, write to SQLite |
| `build_dashboard.py` | Generate Grafana dashboard JSON (34 panels, 4 sections) |
| `analyze_bash_commands.py` | Standalone CLI report (no Grafana needed) |
| `refresh.sh` | One-command data refresh and dashboard reimport |
| `test_dashboard.py` | Validate all panel queries against live Grafana |
| `.env` | Grafana admin password (not committed) |

## Standalone CLI usage

If you just want a terminal report without Grafana:

```bash
python3 analyze_bash_commands.py
```

Outputs a categorized breakdown with counts, percentages, top commands per category, sample commands, and per-project stats.

## SQLite schema

The `commands` table has 23 columns including:

| Column | Description |
|---|---|
| `command` | Full bash command text |
| `base_command` | First command token (e.g., `git`, `npm`) |
| `category` | Classified category |
| `project` | Source project path |
| `session_id` | Claude Code session UUID |
| `timestamp` | ISO 8601 timestamp |
| `has_secret` | Secret detected in args (0/1) |
| `secret_types` | Types of secrets found |
| `is_destructive` | Destructive pattern matched (0/1) |
| `is_tool_misuse` | Should have used a dedicated tool (0/1) |
| `is_redundant` | Identical to previous command in session (0/1) |
| `pipe_count` | Number of pipe operators |
| `has_subshell` | Contains `$()` or backticks (0/1) |

6 pre-built views: `v_sessions`, `v_kill_restart`, `v_warmup`, `v_project_profile`, `v_daily_activity`, `v_hourly_activity`.

## License

MIT
