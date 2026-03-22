# cc-bash-dashboard

A Grafana dashboard that extracts, classifies, and visualizes every bash command executed during [Claude Code](https://docs.anthropic.com/en/docs/claude-code) sessions. Surface security risks, detect inefficiencies, and understand your usage patterns — then ask Claude Code about what you see, directly from the dashboard.

## What it does

Claude Code stores full session transcripts as JSONL files in `~/.claude/projects/`. This tool parses those files, extracts every `Bash` tool invocation, and loads them into a SQLite database with rich metadata. A Grafana dashboard visualizes the data across 34 panels, and a Grafana plugin lets you ask Claude Code questions about any panel.

### Data flow

```
~/.claude/projects/*/*.jsonl
        |
        v
   etl.py  -->  claude_bash.db  -->  Grafana Dashboard
   (extract,     (SQLite)             (34 panels, 4 sections)
    classify,                               |
    detect)                                 v
                                    "Ask Claude Code" (panel menu)
                                          |
                                          v
                                    channel.ts  <-->  Claude Code session
                                    (MCP channel,     (investigates, queries DB,
                                     SSE streaming)    sends answer back)
```

## Ask Claude Code

A Grafana app plugin adds **"Ask Claude Code"** to every panel's context menu. Click the panel menu, select "Ask Claude Code", type a question, and get an answer — with real-time progress updates as Claude investigates.

This uses Claude Code's [Channels](https://docs.anthropic.com/en/docs/claude-code/channels) feature (research preview) to bridge Grafana and a Claude Code session via a two-way MCP channel server.

### How it works

1. You click the panel menu and select "Ask Claude Code"
2. A modal opens showing the panel context (title, type, query, data)
3. You type a question (e.g. "Why are so many commands flagged as tool misuse?")
4. The question + panel data is sent to the channel server (`channel.ts`)
5. The channel server forwards it to your Claude Code session
6. Claude investigates using its tools (queries the database, reads files, etc.)
7. Progress updates stream back in real-time ("Querying database...", "Analyzing 67 records...")
8. The final answer renders with full markdown support (tables, code blocks, headers)

### Start a session

```bash
claude --dangerously-load-development-channels server:grafana-assistant
```

If Claude Code isn't running, the modal shows a warning with the command to start it.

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
- [Bun](https://bun.sh) (for the channel server)
- Node.js 18+ (for building the Grafana plugin)

No external Python packages required — uses only the standard library.

### Install Grafana

```bash
brew install grafana
brew services start grafana

# Install SQLite datasource plugin
grafana cli \
  --homepath "$(brew --prefix grafana)/share/grafana" \
  --configOverrides "paths.data=/opt/homebrew/var/lib/grafana" \
  plugins install frser-sqlite-datasource

brew services restart grafana
```

### Configure Grafana

```bash
# Set your Grafana admin password
echo "GRAFANA_ADMIN_PASSWORD=your_password_here" > .env

# Create the SQLite datasource
curl -s -X POST -u "admin:your_password_here" "http://localhost:3000/api/datasources" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Claude Bash SQLite",
    "type": "frser-sqlite-datasource",
    "access": "proxy",
    "uid": "claude-bash-sqlite",
    "jsonData": { "path": "/opt/homebrew/var/lib/grafana/claude_bash.db" }
  }'
```

### Install the Grafana plugin

```bash
# Allow unsigned plugin
# In /opt/homebrew/etc/grafana/grafana.ini, under [plugins]:
# allow_loading_unsigned_plugins = claudecode-assistant-app

# Build the plugin
cd grafana-plugin
npm install
npm run build

# Install into Grafana
cp -r dist /opt/homebrew/var/lib/grafana/plugins/claudecode-assistant-app
brew services restart grafana

# Enable the plugin
source ../.env
curl -s -X POST -u "admin:$GRAFANA_ADMIN_PASSWORD" \
  "http://localhost:3000/api/plugins/claudecode-assistant-app/settings" \
  -H "Content-Type: application/json" -d '{"enabled": true}'
```

### Install channel server dependencies

```bash
bun add @modelcontextprotocol/sdk
```

### Run

```bash
# Refresh data and dashboard
./refresh.sh

# Start Claude Code with the channel (optional, for Ask Claude Code)
claude --dangerously-load-development-channels server:grafana-assistant
```

**Dashboard URL:** http://localhost:3000/d/claude-bash-analysis

## Files

| File | Purpose |
|---|---|
| `etl.py` | Extract bash commands from JSONL, classify, detect secrets/issues, write to SQLite |
| `build_dashboard.py` | Generate Grafana dashboard JSON (34 panels, 4 sections) |
| `channel.ts` | MCP channel server — bridges Grafana plugin to Claude Code with SSE streaming |
| `grafana-plugin/` | Grafana app plugin — adds "Ask Claude Code" to every panel menu |
| `.mcp.json` | MCP server config for Claude Code |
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

The `bash_commands` table includes:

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
