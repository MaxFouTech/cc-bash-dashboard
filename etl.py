"""
ETL: Process Claude Code session JSONL files into a SQLite database
for Grafana dashboard consumption.
"""

import json
import glob
import os
import re
import sqlite3
from datetime import datetime, timezone

PROJECTS_DIR = os.path.expanduser("~/.claude/projects")
DB_PATH = os.path.join(os.path.dirname(__file__), "claude_bash.db")

# ---------- Secret detection patterns ----------
SECRET_PATTERNS = [
    (r"sk-ant-api\S+", "Anthropic API Key"),
    (r"sk-[a-zA-Z0-9]{20,}", "OpenAI-style API Key"),
    (r"ghp_[a-zA-Z0-9]{36,}", "GitHub PAT"),
    (r"gho_[a-zA-Z0-9]{36,}", "GitHub OAuth Token"),
    (r"github_pat_[a-zA-Z0-9_]{22,}", "GitHub Fine-grained PAT"),
    (r"glpat-[a-zA-Z0-9\-_]{20,}", "GitLab PAT"),
    (r"xoxb-[0-9]{10,}-[0-9]{10,}-[a-zA-Z0-9]{24}", "Slack Bot Token"),
    (r"xoxp-[0-9]{10,}-[0-9]{10,}-[a-zA-Z0-9]{24}", "Slack User Token"),
    (r"AIza[0-9A-Za-z\-_]{35}", "Google API Key"),
    (r"AKIA[0-9A-Z]{16}", "AWS Access Key"),
    (r"(?i)(password|passwd|pwd)\s*[=:]\s*\S+", "Password in arg"),
    (r"(?i)(secret|token|apikey|api_key|api-key)\s*[=:]\s*\S{8,}", "Generic secret"),
    (r"Bearer\s+[a-zA-Z0-9\-_.]+", "Bearer Token"),
]

# ---------- Destructive command patterns ----------
DESTRUCTIVE_PATTERNS = [
    (r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f", "rm -rf"),
    (r"\brm\s+-[a-zA-Z]*f[a-zA-Z]*r", "rm -rf"),
    (r"\bgit\s+reset\s+--hard", "git reset --hard"),
    (r"\bgit\s+push\s+.*--force", "git push --force"),
    (r"\bgit\s+push\s+-f\b", "git push -f"),
    (r"\bgit\s+clean\s+-[a-zA-Z]*f", "git clean -f"),
    (r"\bgit\s+checkout\s+--\s+\.", "git checkout -- ."),
    (r"\bgit\s+branch\s+-D\b", "git branch -D"),
    (r"--no-verify", "--no-verify"),
    (r"\bkill\s+-9\b", "kill -9"),
    (r"\bdropdb\b", "dropdb"),
    (r"\bDROP\s+(TABLE|DATABASE)\b", "DROP TABLE/DATABASE"),
]

# ---------- Tool misuse: commands that should use dedicated tools ----------
MISUSE_COMMANDS = {"cat", "head", "tail", "grep", "rg", "find", "sed", "awk", "echo"}

# ---------- .env access ----------
ENV_FILE_PATTERN = re.compile(r"\.env\b|credentials|\.secret|\.pem|\.key\b", re.IGNORECASE)


def classify_command(cmd: str) -> str:
    """Classify a bash command into an operation category."""
    stripped = cmd.strip()
    tokens = stripped.split()
    base = ""
    for t in tokens:
        if "=" in t and not t.startswith("-"):
            continue
        base = t.split("/")[-1]
        break
    base = base.lower()

    categories = {
        "Git": {"git"},
        "Package Management": {
            "npm", "npx", "yarn", "pnpm", "pip", "pip3", "uv",
            "brew", "cargo", "gem", "composer", "apt", "apt-get",
            "conda", "poetry", "bun",
        },
        "Build / Compile": {
            "make", "cmake", "gcc", "g++", "javac", "tsc", "webpack",
            "vite", "esbuild", "rollup", "turbo",
        },
        "Test / Lint": {
            "pytest", "jest", "mocha", "vitest", "eslint", "prettier",
            "ruff", "mypy", "pylint", "flake8", "black", "isort",
            "tox",
        },
        "Server / Process": {
            "python3", "python", "node", "deno", "ruby", "java",
            "go", "uvicorn", "gunicorn", "flask",
            "lsof", "kill", "pkill", "ps",
        },
        "File Operations": {
            "cp", "mv", "rm", "mkdir", "touch", "chmod", "chown",
            "ln", "tar", "zip", "unzip", "gzip", "rsync", "xattr",
        },
        "File Viewing": {
            "cat", "head", "tail", "less", "more", "wc", "diff", "bat",
        },
        "Search": {
            "find", "grep", "rg", "ag", "fd", "locate", "which", "type",
        },
        "Network": {
            "curl", "wget", "ssh", "scp", "ping", "nc", "nmap",
            "dig", "nslookup", "traceroute", "ifconfig", "ipconfig",
            "netstat", "openssl",
        },
        "Docker / Containers": {
            "docker", "docker-compose", "podman", "kubectl", "helm",
        },
        "Cloud / CLI Tools": {
            "aws", "gcloud", "az", "gh", "vercel", "fly", "heroku",
            "terraform", "pulumi", "cf", "acli",
        },
        "Directory Navigation": {
            "ls", "pwd", "cd", "tree", "du", "df", "open",
        },
        "Text Processing": {
            "sed", "awk", "sort", "uniq", "cut", "tr", "xargs",
            "tee", "jq", "yq",
        },
        "Environment / Shell": {
            "echo", "export", "env", "printenv", "set", "unset",
            "source", "eval", "alias", "whoami",
            "date", "uname", "sw_vers", "system_profiler",
        },
        "Media Processing": {
            "ffmpeg", "ffprobe", "sips", "cwebp", "convert", "magick",
            "imagemagick",
        },
    }

    for category, cmds in categories.items():
        if base in cmds:
            return category

    if stripped.startswith("git "):
        return "Git"
    if stripped.startswith("docker"):
        return "Docker / Containers"

    return "Other"


def get_base_command(cmd: str) -> str:
    """Extract the base command name."""
    tokens = cmd.strip().split()
    for t in tokens:
        if "=" in t and not t.startswith("-"):
            continue
        return t.split("/")[-1]
    return tokens[0] if tokens else ""


def detect_secrets(cmd: str) -> list[tuple[str, str]]:
    """Return list of (matched_text, secret_type) found in command."""
    found = []
    for pattern, label in SECRET_PATTERNS:
        for m in re.finditer(pattern, cmd):
            found.append((m.group()[:40], label))
    return found


def detect_destructive(cmd: str) -> list[tuple[str, str]]:
    """Return list of (matched_text, pattern_name) for destructive patterns."""
    found = []
    for pattern, label in DESTRUCTIVE_PATTERNS:
        if re.search(pattern, cmd):
            found.append((label, label))
    return found


def is_tool_misuse(cmd: str) -> bool:
    """Check if this command should have used a dedicated Claude tool."""
    base = get_base_command(cmd).lower()
    return base in MISUSE_COMMANDS


def accesses_env_file(cmd: str) -> bool:
    """Check if command references .env or credential files."""
    return bool(ENV_FILE_PATTERN.search(cmd))


def extract_port(cmd: str) -> str | None:
    """Try to extract a port number from a server/kill command."""
    # Common patterns: -p 3000, :3000, --port 3000, -ti :3000
    m = re.search(r"(?:[:=-]|port\s+)(\d{2,5})\b", cmd)
    return m.group(1) if m else None


def format_project_name(raw: str) -> str:
    """Convert encoded project dir name back to readable path."""
    if raw.startswith("-"):
        return raw[1:].replace("-", "/")
    return raw


def parse_timestamp(ts) -> str | None:
    """Convert various timestamp formats to ISO string."""
    if not ts:
        return None
    if isinstance(ts, str):
        # Already ISO
        return ts[:23]
    if isinstance(ts, (int, float)):
        # Epoch ms
        try:
            dt = datetime.fromtimestamp(ts / 1000, tz=timezone.utc)
            return dt.strftime("%Y-%m-%dT%H:%M:%S")
        except (ValueError, OSError):
            return None
    return None


def extract_all_commands(projects_dir: str) -> list[dict]:
    """Extract all Bash tool calls from session JSONL files."""
    commands = []
    for filepath in glob.glob(os.path.join(projects_dir, "*/*.jsonl")):
        project_raw = os.path.basename(os.path.dirname(filepath))
        project = format_project_name(project_raw)
        session = os.path.splitext(os.path.basename(filepath))[0]

        with open(filepath, errors="replace") as f:
            session_cmds = []
            for line in f:
                try:
                    entry = json.loads(line)
                except (json.JSONDecodeError, ValueError):
                    continue
                msg = entry.get("message", {})
                content = msg.get("content", [])
                if not isinstance(content, list):
                    continue
                for block in content:
                    if not isinstance(block, dict) or block.get("name") != "Bash":
                        continue
                    inp = block.get("input", {})
                    cmd = inp.get("command", "")
                    if not cmd.strip():
                        continue

                    ts = parse_timestamp(entry.get("timestamp"))
                    base_cmd = get_base_command(cmd)
                    category = classify_command(cmd)
                    secrets = detect_secrets(cmd)
                    destructive = detect_destructive(cmd)
                    misuse = is_tool_misuse(cmd)
                    env_access = accesses_env_file(cmd)
                    bg = inp.get("run_in_background", False)
                    port = extract_port(cmd)
                    cmd_length = len(cmd)
                    pipe_count = cmd.count("|")
                    has_subshell = "$(" in cmd or "`" in cmd

                    rec = {
                        "command": cmd,
                        "description": inp.get("description", ""),
                        "base_command": base_cmd,
                        "category": category,
                        "project": project,
                        "session_id": session,
                        "timestamp": ts,
                        "cwd": entry.get("cwd", ""),
                        "git_branch": entry.get("gitBranch", ""),
                        "background": 1 if bg else 0,
                        "has_secret": 1 if secrets else 0,
                        "secret_types": "; ".join(s[1] for s in secrets) if secrets else None,
                        "secret_matches": "; ".join(s[0] for s in secrets) if secrets else None,
                        "is_destructive": 1 if destructive else 0,
                        "destructive_types": "; ".join(d[1] for d in destructive) if destructive else None,
                        "is_tool_misuse": 1 if misuse else 0,
                        "accesses_env": 1 if env_access else 0,
                        "port": port,
                        "cmd_length": cmd_length,
                        "pipe_count": pipe_count,
                        "has_subshell": 1 if has_subshell else 0,
                    }
                    session_cmds.append(rec)

            # Detect redundant consecutive commands within a session
            for i, rec in enumerate(session_cmds):
                if i > 0 and rec["command"].strip() == session_cmds[i - 1]["command"].strip():
                    rec["is_redundant"] = 1
                else:
                    rec["is_redundant"] = 0
                rec["session_order"] = i

            commands.extend(session_cmds)

    return commands


def build_database(commands: list[dict], db_path: str):
    """Write all command data into SQLite."""
    if os.path.exists(db_path):
        os.remove(db_path)

    conn = sqlite3.connect(db_path)
    c = conn.cursor()

    c.execute("""
        CREATE TABLE commands (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            command TEXT,
            description TEXT,
            base_command TEXT,
            category TEXT,
            project TEXT,
            session_id TEXT,
            timestamp TEXT,
            cwd TEXT,
            git_branch TEXT,
            background INTEGER DEFAULT 0,
            has_secret INTEGER DEFAULT 0,
            secret_types TEXT,
            secret_matches TEXT,
            is_destructive INTEGER DEFAULT 0,
            destructive_types TEXT,
            is_tool_misuse INTEGER DEFAULT 0,
            accesses_env INTEGER DEFAULT 0,
            is_redundant INTEGER DEFAULT 0,
            port TEXT,
            cmd_length INTEGER,
            pipe_count INTEGER,
            has_subshell INTEGER DEFAULT 0,
            session_order INTEGER
        )
    """)

    # Indexes for common Grafana queries
    c.execute("CREATE INDEX idx_category ON commands(category)")
    c.execute("CREATE INDEX idx_project ON commands(project)")
    c.execute("CREATE INDEX idx_session ON commands(session_id)")
    c.execute("CREATE INDEX idx_timestamp ON commands(timestamp)")
    c.execute("CREATE INDEX idx_has_secret ON commands(has_secret)")
    c.execute("CREATE INDEX idx_is_destructive ON commands(is_destructive)")
    c.execute("CREATE INDEX idx_is_tool_misuse ON commands(is_tool_misuse)")

    cols = [
        "command", "description", "base_command", "category", "project",
        "session_id", "timestamp", "cwd", "git_branch", "background",
        "has_secret", "secret_types", "secret_matches",
        "is_destructive", "destructive_types",
        "is_tool_misuse", "accesses_env", "is_redundant",
        "port", "cmd_length", "pipe_count", "has_subshell", "session_order",
    ]
    placeholders = ", ".join(["?"] * len(cols))
    insert_sql = f"INSERT INTO commands ({', '.join(cols)}) VALUES ({placeholders})"

    rows = [tuple(cmd[col] for col in cols) for cmd in commands]
    c.executemany(insert_sql, rows)

    # ---------- Derived views for Grafana ----------

    # Sessions summary
    c.execute("""
        CREATE VIEW v_sessions AS
        SELECT
            session_id,
            project,
            MIN(timestamp) as first_cmd_time,
            MAX(timestamp) as last_cmd_time,
            COUNT(*) as command_count,
            SUM(has_secret) as secrets_count,
            SUM(is_destructive) as destructive_count,
            SUM(is_tool_misuse) as misuse_count,
            SUM(is_redundant) as redundant_count,
            SUM(background) as background_count
        FROM commands
        GROUP BY session_id
    """)

    # Kill/restart cycles: sessions where kill/pkill is followed by server start on same port
    c.execute("""
        CREATE VIEW v_kill_restart AS
        SELECT
            a.session_id,
            a.project,
            a.port,
            a.command as kill_command,
            a.timestamp as kill_time,
            b.command as restart_command,
            b.timestamp as restart_time
        FROM commands a
        JOIN commands b ON a.session_id = b.session_id
            AND a.port = b.port
            AND b.session_order = a.session_order + 1
        WHERE a.base_command IN ('kill', 'pkill', 'lsof')
            AND b.background = 1
            AND a.port IS NOT NULL
    """)

    # Session warmup: first 3 commands per session
    c.execute("""
        CREATE VIEW v_warmup AS
        SELECT *
        FROM commands
        WHERE session_order < 3
    """)

    # Project technology profile
    c.execute("""
        CREATE VIEW v_project_profile AS
        SELECT
            project,
            category,
            COUNT(*) as cmd_count
        FROM commands
        GROUP BY project, category
        ORDER BY project, cmd_count DESC
    """)

    # Daily activity
    c.execute("""
        CREATE VIEW v_daily_activity AS
        SELECT
            DATE(timestamp) as day,
            COUNT(*) as total_commands,
            SUM(has_secret) as secrets,
            SUM(is_destructive) as destructive,
            SUM(is_tool_misuse) as misuse,
            SUM(is_redundant) as redundant,
            COUNT(DISTINCT session_id) as sessions,
            COUNT(DISTINCT project) as projects
        FROM commands
        WHERE timestamp IS NOT NULL
        GROUP BY DATE(timestamp)
    """)

    # Hour-of-day heatmap
    c.execute("""
        CREATE VIEW v_hourly_activity AS
        SELECT
            CAST(strftime('%w', timestamp) AS INTEGER) as day_of_week,
            CAST(strftime('%H', timestamp) AS INTEGER) as hour,
            COUNT(*) as cmd_count
        FROM commands
        WHERE timestamp IS NOT NULL
        GROUP BY day_of_week, hour
    """)

    conn.commit()
    conn.close()


def main():
    print("Extracting commands from JSONL files...")
    commands = extract_all_commands(PROJECTS_DIR)
    print(f"  Found {len(commands)} commands")

    # Quick stats
    secrets = sum(1 for c in commands if c["has_secret"])
    destructive = sum(1 for c in commands if c["is_destructive"])
    misuse = sum(1 for c in commands if c["is_tool_misuse"])
    redundant = sum(1 for c in commands if c["is_redundant"])
    env_access = sum(1 for c in commands if c["accesses_env"])

    print(f"  Secrets detected: {secrets}")
    print(f"  Destructive commands: {destructive}")
    print(f"  Tool misuse: {misuse}")
    print(f"  Redundant: {redundant}")
    print(f"  .env access: {env_access}")

    print(f"\nWriting to {DB_PATH}...")
    build_database(commands, DB_PATH)
    print("Done. Database ready for Grafana.")


if __name__ == "__main__":
    main()
