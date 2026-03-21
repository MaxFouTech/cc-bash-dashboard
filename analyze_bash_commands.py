"""
Analyze all Bash commands executed during Claude Code sessions.
Extracts commands from session JSONL files and categorizes them by operation type.
"""

import json
import glob
import os
from collections import defaultdict, Counter


PROJECTS_DIR = os.path.expanduser("~/.claude/projects")


def extract_bash_commands(projects_dir: str) -> list[dict]:
    """Extract all Bash tool calls from session JSONL files."""
    commands = []
    for filepath in glob.glob(os.path.join(projects_dir, "*/*.jsonl")):
        project = os.path.basename(os.path.dirname(filepath))
        session = os.path.splitext(os.path.basename(filepath))[0]
        with open(filepath, errors="replace") as f:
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
                    commands.append({
                        "command": cmd,
                        "description": inp.get("description", ""),
                        "project": project,
                        "session": session,
                        "timestamp": entry.get("timestamp", ""),
                        "cwd": entry.get("cwd", ""),
                        "background": inp.get("run_in_background", False),
                    })
    return commands


def classify_command(cmd: str) -> str:
    """Classify a bash command into an operation category."""
    # Normalize: take the first token (the base command)
    stripped = cmd.strip()
    # Handle env vars prefix like VAR=val cmd
    tokens = stripped.split()
    base = ""
    for t in tokens:
        if "=" in t and not t.startswith("-"):
            continue
        base = t.split("/")[-1]  # handle absolute paths
        break
    base = base.lower()

    categories = {
        "Git": {
            "git",
        },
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
            "tox", "unittest",
        },
        "Server / Process": {
            "python3", "python", "node", "deno", "ruby", "java",
            "go", "uvicorn", "gunicorn", "flask", "django-admin",
            "next", "lsof", "kill", "pkill", "ps", "htop", "top",
        },
        "File Operations": {
            "cp", "mv", "rm", "mkdir", "touch", "chmod", "chown",
            "ln", "tar", "zip", "unzip", "gzip", "gunzip", "rsync",
            "xattr",
        },
        "File Viewing": {
            "cat", "head", "tail", "less", "more", "wc", "diff",
            "bat",
        },
        "Search": {
            "find", "grep", "rg", "ag", "fd", "locate", "which",
            "where", "type", "command",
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
            "source", ".", "eval", "alias", "which", "whoami",
            "date", "uname", "sw_vers", "system_profiler",
        },
    }

    for category, cmds in categories.items():
        if base in cmds:
            return category

    # Heuristic fallbacks
    if stripped.startswith("git "):
        return "Git"
    if "test" in base or "spec" in base:
        return "Test / Lint"
    if stripped.startswith("docker"):
        return "Docker / Containers"

    return "Other"


def format_project_name(raw: str) -> str:
    """Convert encoded project dir name back to a readable path."""
    return raw.replace("-", "/", 1).replace("-", "/") if raw.startswith("-") else raw


def main():
    print("Scanning Claude Code session files...\n")
    commands = extract_bash_commands(PROJECTS_DIR)
    print(f"Found {len(commands)} Bash commands across all sessions.\n")

    if not commands:
        print("No commands found.")
        return

    # Classify
    by_category = defaultdict(list)
    for cmd_info in commands:
        cat = classify_command(cmd_info["command"])
        by_category[cat] = by_category.get(cat, [])
        by_category[cat].append(cmd_info)

    # Sort categories by count descending
    sorted_cats = sorted(by_category.items(), key=lambda x: -len(x[1]))

    # Summary table
    print("=" * 70)
    print(f"{'Category':<25} {'Count':>7}  {'%':>6}")
    print("-" * 70)
    total = len(commands)
    for cat, cmds in sorted_cats:
        pct = len(cmds) / total * 100
        print(f"  {cat:<23} {len(cmds):>7}  {pct:>5.1f}%")
    print("-" * 70)
    print(f"  {'TOTAL':<23} {total:>7}  100.0%")
    print("=" * 70)

    # Details per category
    print("\n\nDETAILS BY CATEGORY")
    print("=" * 70)
    for cat, cmds in sorted_cats:
        print(f"\n## {cat} ({len(cmds)} commands)")
        print("-" * 50)

        # Show top base commands
        base_cmds = Counter()
        for c in cmds:
            tokens = c["command"].strip().split()
            for t in tokens:
                if "=" not in t or t.startswith("-"):
                    base_cmds[t.split("/")[-1]] += 1
                    break
        print("  Top commands:")
        for cmd_name, count in base_cmds.most_common(8):
            print(f"    {cmd_name:<30} {count:>5}x")

        # Show sample commands (first 5)
        print("  Sample commands:")
        seen = set()
        shown = 0
        for c in cmds:
            short = c["command"][:120]
            if short not in seen:
                seen.add(short)
                desc = c["description"]
                prefix = f"    $ {short}"
                if desc:
                    prefix += f"  # {desc[:50]}"
                print(prefix)
                shown += 1
                if shown >= 5:
                    break

    # Projects summary
    print("\n\nCOMMANDS BY PROJECT")
    print("=" * 70)
    by_project = Counter(c["project"] for c in commands)
    for proj, count in by_project.most_common(15):
        print(f"  {format_project_name(proj):<55} {count:>5}")

    # Background commands
    bg = [c for c in commands if c.get("background")]
    if bg:
        print(f"\n\nBACKGROUND COMMANDS ({len(bg)})")
        print("-" * 50)
        for c in bg[:10]:
            print(f"  $ {c['command'][:100]}")


if __name__ == "__main__":
    main()
