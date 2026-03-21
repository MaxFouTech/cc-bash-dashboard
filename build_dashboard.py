"""
Build the Grafana dashboard JSON programmatically.
This ensures consistent query format and proper variable handling.
"""

import json

DS = {"uid": "claude-bash-sqlite", "type": "frser-sqlite-datasource"}

# Filter clauses — Grafana interpolates ${var} before sending to the SQLite plugin.
# When "All" is selected, Grafana sends '$__all', making the first condition true → no filter.
PF = "('${project}' = '$__all' OR project = '${project}')"
CF = "('${category}' = '$__all' OR category = '${category}')"

# Security flag: custom values — "all", "secrets", "destructive", "misuse"
SF = ("('${security}' = 'all'"
      " OR ('${security}' = 'secrets' AND has_secret = 1)"
      " OR ('${security}' = 'destructive' AND is_destructive = 1)"
      " OR ('${security}' = 'misuse' AND is_tool_misuse = 1))")

# Time filter: uses Grafana's built-in time range picker.
# Grafana sends ${__from} and ${__to} as epoch ms. SQLite timestamps are ISO strings.
# We convert epoch ms to ISO via strftime in SQLite.
TF = ("(timestamp IS NULL"
      " OR timestamp >= strftime('%Y-%m-%dT%H:%M:%S', ${__from} / 1000, 'unixepoch')"
      " AND timestamp <= strftime('%Y-%m-%dT%H:%M:%S', ${__to} / 1000, 'unixepoch'))")

# Combined filter for most panels
F = f"{PF} AND {CF} AND {SF} AND {TF}"

# For v_sessions view: uses first_cmd_time instead of timestamp
TF_SESSIONS = ("(first_cmd_time IS NULL"
               " OR first_cmd_time >= strftime('%Y-%m-%dT%H:%M:%S', ${__from} / 1000, 'unixepoch')"
               " AND first_cmd_time <= strftime('%Y-%m-%dT%H:%M:%S', ${__to} / 1000, 'unixepoch'))")
F_SESSIONS = f"{PF} AND {TF_SESSIONS}"

# For v_kill_restart view: uses kill_time instead of timestamp
TF_KILL = ("(kill_time IS NULL"
           " OR kill_time >= strftime('%Y-%m-%dT%H:%M:%S', ${__from} / 1000, 'unixepoch')"
           " AND kill_time <= strftime('%Y-%m-%dT%H:%M:%S', ${__to} / 1000, 'unixepoch'))")
F_KILL = f"{PF} AND {TF_KILL}"


def target(sql, ref="A"):
    return {"queryText": sql, "rawQueryText": sql, "refId": ref, "datasource": DS}


def stat_panel(pid, title, sql, color, gx, gy, thresholds=None):
    th = thresholds or [{"color": color, "value": None}]
    return {
        "id": pid, "title": title, "type": "stat",
        "gridPos": {"h": 4, "w": 4, "x": gx, "y": gy},
        "datasource": DS,
        "targets": [target(sql)],
        "fieldConfig": {"defaults": {"thresholds": {"steps": th}, "color": {"mode": "thresholds"}}, "overrides": []},
        "options": {"reduceOptions": {"calcs": ["lastNotNull"]}, "textMode": "value", "colorMode": "background", "graphMode": "none", "justifyMode": "center"}
    }


def table_panel(pid, title, sql, gx, gy, gw=12, gh=8, overrides=None):
    return {
        "id": pid, "title": title, "type": "table",
        "gridPos": {"h": gh, "w": gw, "x": gx, "y": gy},
        "datasource": DS,
        "targets": [target(sql)],
        "fieldConfig": {"defaults": {}, "overrides": overrides or []},
        "options": {"showHeader": True, "sortBy": [], "footer": {"show": False}}
    }


def bar_panel(pid, title, sql, x_field, gx, gy, gw=6, gh=8, color="blue", orientation="horizontal"):
    return {
        "id": pid, "title": title, "type": "barchart",
        "gridPos": {"h": gh, "w": gw, "x": gx, "y": gy},
        "datasource": DS,
        "targets": [target(sql)],
        "fieldConfig": {"defaults": {"color": {"mode": "fixed", "fixedColor": color}}, "overrides": []},
        "options": {"xField": x_field, "stacking": "none", "orientation": orientation, "barWidth": 0.7, "tooltip": {"mode": "single"}}
    }


def row_panel(pid, title, gy):
    return {"id": pid, "title": title, "type": "row", "gridPos": {"h": 1, "w": 24, "x": 0, "y": gy}, "collapsed": False}


panels = []

# ==================== SECTION 1: OVERVIEW ====================
panels.append(row_panel(100, "OVERVIEW", 0))

panels.append(stat_panel(1, "Total Commands",
    f"SELECT COUNT(*) as value FROM commands WHERE {F}", "blue", 0, 1))

panels.append(stat_panel(2, "Sessions",
    f"SELECT COUNT(DISTINCT session_id) as value FROM commands WHERE {F}", "purple", 4, 1))

panels.append(stat_panel(3, "Projects",
    f"SELECT COUNT(DISTINCT project) as value FROM commands WHERE {F}", "green", 8, 1))

panels.append(stat_panel(4, "Secrets Found",
    f"SELECT SUM(has_secret) as value FROM commands WHERE {F}", "red", 12, 1,
    [{"color": "green", "value": None}, {"color": "yellow", "value": 1}, {"color": "red", "value": 10}]))

panels.append(stat_panel(5, "Destructive Cmds",
    f"SELECT SUM(is_destructive) as value FROM commands WHERE {F}", "orange", 16, 1,
    [{"color": "green", "value": None}, {"color": "orange", "value": 5}, {"color": "red", "value": 20}]))

# Gauge for misuse rate
panels.append({
    "id": 6, "title": "Tool Misuse Rate", "type": "gauge",
    "gridPos": {"h": 4, "w": 4, "x": 20, "y": 1},
    "datasource": DS,
    "targets": [target(f"SELECT ROUND(CAST(SUM(is_tool_misuse) AS FLOAT) / COUNT(*) * 100, 1) as value FROM commands WHERE {F}")],
    "fieldConfig": {"defaults": {"unit": "percent", "min": 0, "max": 50,
        "thresholds": {"steps": [{"color": "green", "value": None}, {"color": "yellow", "value": 10}, {"color": "red", "value": 25}]},
        "color": {"mode": "thresholds"}}, "overrides": []},
    "options": {"reduceOptions": {"calcs": ["lastNotNull"]}, "showThresholdLabels": False, "showThresholdMarkers": True}
})

# Commands over time
panels.append(bar_panel(7, "Commands Over Time",
    f"SELECT DATE(timestamp) as time, COUNT(*) as commands FROM commands WHERE timestamp IS NOT NULL AND {F} GROUP BY DATE(timestamp) ORDER BY time",
    "time", 0, 5, gw=12, color="blue", orientation="vertical"))

# Category distribution - pie chart
panels.append({
    "id": 8, "title": "Category Distribution", "type": "piechart",
    "gridPos": {"h": 8, "w": 6, "x": 12, "y": 5},
    "datasource": DS,
    "targets": [target(f"SELECT category, COUNT(*) as count FROM commands WHERE {F} GROUP BY category ORDER BY count DESC")],
    "transformations": [
        {"id": "renameByRegex", "options": {"regex": "(.*)", "renamePattern": "$1"}},
        {"id": "rowsToFields", "options": {"mappings": [{"fieldName": "category", "handlerKey": "field.name"}, {"fieldName": "count", "handlerKey": "field.value"}]}}
    ],
    "options": {"legend": {"displayMode": "table", "placement": "right", "values": ["value", "percent"]},
        "tooltip": {"mode": "single"}, "pieType": "donut", "reduceOptions": {"calcs": ["lastNotNull"]}}
})

# Top 20 base commands
panels.append(bar_panel(9, "Top 20 Base Commands",
    f"SELECT base_command, COUNT(*) as count FROM commands WHERE {F} GROUP BY base_command ORDER BY count DESC LIMIT 20",
    "base_command", 18, 5, gw=6, color="purple"))

# All commands drill-down table
panels.append(table_panel(10, "All Commands (click row to filter)",
    f"SELECT timestamp, project, category, base_command, SUBSTR(command, 1, 120) as command_preview, description, CASE WHEN has_secret THEN '⚠ SECRET' ELSE '' END as secret, CASE WHEN is_destructive THEN '⚠ DESTRUCTIVE' ELSE '' END as destructive, CASE WHEN is_tool_misuse THEN '⚠ MISUSE' ELSE '' END as misuse FROM commands WHERE {F} ORDER BY timestamp DESC LIMIT 500",
    0, 13, gw=24, gh=8,
    overrides=[
        {"matcher": {"id": "byName", "options": "secret"}, "properties": [{"id": "custom.cellOptions", "value": {"type": "color-text"}}, {"id": "color", "value": {"mode": "fixed", "fixedColor": "red"}}]},
        {"matcher": {"id": "byName", "options": "destructive"}, "properties": [{"id": "custom.cellOptions", "value": {"type": "color-text"}}, {"id": "color", "value": {"mode": "fixed", "fixedColor": "orange"}}]},
        {"matcher": {"id": "byName", "options": "misuse"}, "properties": [{"id": "custom.cellOptions", "value": {"type": "color-text"}}, {"id": "color", "value": {"mode": "fixed", "fixedColor": "yellow"}}]}
    ]))

# ==================== SECTION 2: SECURITY ====================
panels.append(row_panel(200, "SECURITY & HYGIENE", 21))

panels.append(table_panel(11, "Secrets Detected in Commands",
    f"SELECT timestamp, project, secret_types, SUBSTR(REPLACE(REPLACE(command, CHAR(10), ' '), CHAR(13), ' '), 1, 100) as command_preview, session_id FROM commands WHERE has_secret = 1 AND {F} ORDER BY timestamp DESC",
    0, 22, gw=12,
    overrides=[{"matcher": {"id": "byName", "options": "secret_types"}, "properties": [{"id": "custom.cellOptions", "value": {"type": "color-text"}}, {"id": "color", "value": {"mode": "fixed", "fixedColor": "red"}}]}]))

# Secret types pie
panels.append({
    "id": 12, "title": "Secret Types Breakdown", "type": "piechart",
    "gridPos": {"h": 8, "w": 6, "x": 12, "y": 22},
    "datasource": DS,
    "targets": [target(f"SELECT secret_types as type, COUNT(*) as count FROM commands WHERE has_secret = 1 AND {F} GROUP BY secret_types ORDER BY count DESC")],
    "transformations": [
        {"id": "rowsToFields", "options": {"mappings": [{"fieldName": "type", "handlerKey": "field.name"}, {"fieldName": "count", "handlerKey": "field.value"}]}}
    ],
    "options": {"legend": {"displayMode": "table", "placement": "bottom", "values": ["value"]},
        "pieType": "donut", "tooltip": {"mode": "single"}, "reduceOptions": {"calcs": ["lastNotNull"]}}
})

# .env access
panels.append(table_panel(15, ".env / Credential File Access",
    f"SELECT timestamp, project, SUBSTR(REPLACE(REPLACE(command, CHAR(10), ' '), CHAR(13), ' '), 1, 100) as command_preview FROM commands WHERE accesses_env = 1 AND {F} ORDER BY timestamp DESC",
    18, 22, gw=6))

# Destructive commands table
panels.append(table_panel(13, "Destructive Commands",
    f"SELECT timestamp, project, destructive_types, SUBSTR(REPLACE(REPLACE(command, CHAR(10), ' '), CHAR(13), ' '), 1, 120) as command_preview, session_id FROM commands WHERE is_destructive = 1 AND {F} ORDER BY timestamp DESC",
    0, 30, gw=12,
    overrides=[{"matcher": {"id": "byName", "options": "destructive_types"}, "properties": [{"id": "custom.cellOptions", "value": {"type": "color-text"}}, {"id": "color", "value": {"mode": "fixed", "fixedColor": "orange"}}]}]))

# Destructive types bar
panels.append(bar_panel(14, "Destructive Types Breakdown",
    f"SELECT destructive_types as type, COUNT(*) as count FROM commands WHERE is_destructive = 1 AND {F} GROUP BY destructive_types ORDER BY count DESC",
    "type", 12, 30, gw=6, color="orange"))

# Security score by project
panels.append(table_panel(16, "Security Risk by Project",
    f"SELECT project, COUNT(*) as total_cmds, SUM(has_secret) as secrets, SUM(is_destructive) as destructive, SUM(accesses_env) as env_access, ROUND((SUM(has_secret) + SUM(is_destructive) * 0.5) / CAST(COUNT(*) AS FLOAT) * 100, 1) as risk_pct FROM commands WHERE {F} GROUP BY project HAVING secrets > 0 OR destructive > 0 ORDER BY risk_pct DESC",
    18, 30, gw=6,
    overrides=[{"matcher": {"id": "byName", "options": "risk_pct"}, "properties": [{"id": "custom.cellOptions", "value": {"type": "color-text"}}, {"id": "thresholds", "value": {"mode": "absolute", "steps": [{"color": "green", "value": None}, {"color": "yellow", "value": 2}, {"color": "red", "value": 5}]}}]}]))

# ==================== SECTION 3: EFFICIENCY ====================
panels.append(row_panel(300, "EFFICIENCY & QUALITY", 38))

# Tool misuse table
panels.append(table_panel(17, "Tool Misuse — Commands That Should Use Dedicated Tools",
    f"SELECT timestamp, project, base_command, SUBSTR(REPLACE(REPLACE(command, CHAR(10), ' '), CHAR(13), ' '), 1, 120) as command_preview, description, CASE base_command WHEN 'cat' THEN 'Use: Read' WHEN 'head' THEN 'Use: Read' WHEN 'tail' THEN 'Use: Read' WHEN 'grep' THEN 'Use: Grep' WHEN 'rg' THEN 'Use: Grep' WHEN 'find' THEN 'Use: Glob' WHEN 'sed' THEN 'Use: Edit' WHEN 'awk' THEN 'Use: Edit' WHEN 'echo' THEN 'Use: Write' END as recommended FROM commands WHERE is_tool_misuse = 1 AND {F} ORDER BY timestamp DESC LIMIT 200",
    0, 39, gw=12,
    overrides=[{"matcher": {"id": "byName", "options": "recommended"}, "properties": [{"id": "custom.cellOptions", "value": {"type": "color-text"}}, {"id": "color", "value": {"mode": "fixed", "fixedColor": "yellow"}}]}]))

# Misuse by command type
panels.append(bar_panel(18, "Misuse by Command Type",
    f"SELECT base_command, COUNT(*) as count FROM commands WHERE is_tool_misuse = 1 AND {F} GROUP BY base_command ORDER BY count DESC",
    "base_command", 12, 39, gw=6, color="yellow"))

# Misuse by project
panels.append(bar_panel(19, "Misuse Rate by Project (%)",
    f"SELECT project, ROUND(CAST(SUM(is_tool_misuse) AS FLOAT) / COUNT(*) * 100, 1) as misuse_pct FROM commands WHERE {F} GROUP BY project HAVING COUNT(*) > 10 ORDER BY misuse_pct DESC LIMIT 15",
    "project", 18, 39, gw=6, color="yellow"))

# Redundant stats
panels.append(stat_panel(20, "Redundant Commands",
    f"SELECT SUM(is_redundant) as value FROM commands WHERE {F}", "yellow", 0, 47,
    [{"color": "green", "value": None}, {"color": "yellow", "value": 50}, {"color": "red", "value": 150}]))

panels.append({
    "id": 21, "title": "Redundant Rate", "type": "gauge",
    "gridPos": {"h": 4, "w": 4, "x": 4, "y": 47},
    "datasource": DS,
    "targets": [target(f"SELECT ROUND(CAST(SUM(is_redundant) AS FLOAT) / COUNT(*) * 100, 1) as value FROM commands WHERE {F}")],
    "fieldConfig": {"defaults": {"unit": "percent", "min": 0, "max": 20,
        "thresholds": {"steps": [{"color": "green", "value": None}, {"color": "yellow", "value": 3}, {"color": "red", "value": 8}]},
        "color": {"mode": "thresholds"}}, "overrides": []},
    "options": {"reduceOptions": {"calcs": ["lastNotNull"]}, "showThresholdLabels": False, "showThresholdMarkers": True}
})

# Top redundant commands
panels.append(table_panel(22, "Top Repeated Commands",
    f"SELECT SUBSTR(REPLACE(REPLACE(command, CHAR(10), ' '), CHAR(13), ' '), 1, 80) as command, COUNT(*) as times_repeated, project FROM commands WHERE is_redundant = 1 AND {F} GROUP BY SUBSTR(command, 1, 80) ORDER BY times_repeated DESC LIMIT 20",
    8, 47, gw=8))

# Commands per session
panels.append(bar_panel(23, "Commands Per Session (Top 30)",
    f"SELECT SUBSTR(session_id, 1, 8) as session, command_count, project FROM v_sessions WHERE {F_SESSIONS} ORDER BY command_count DESC LIMIT 30",
    "session", 16, 47, gw=8, color="blue"))

# Redundant detail
panels.append(table_panel(24, "Redundant Commands Detail",
    f"SELECT timestamp, project, SUBSTR(session_id, 1, 8) as session, SUBSTR(REPLACE(REPLACE(command, CHAR(10), ' '), CHAR(13), ' '), 1, 100) as command_preview, session_order FROM commands WHERE is_redundant = 1 AND {F} ORDER BY timestamp DESC LIMIT 100",
    0, 51, gw=8))

# Kill/restart
panels.append(table_panel(25, "Kill/Restart Cycles",
    f"SELECT project, port, SUBSTR(REPLACE(REPLACE(kill_command, CHAR(10), ' '), CHAR(13), ' '), 1, 60) as kill_cmd, SUBSTR(REPLACE(REPLACE(restart_command, CHAR(10), ' '), CHAR(13), ' '), 1, 60) as restart_cmd, kill_time FROM v_kill_restart WHERE {F_KILL} ORDER BY kill_time DESC LIMIT 50",
    8, 51, gw=8))

# Background commands
panels.append(table_panel(26, "Background Commands",
    f"SELECT timestamp, project, SUBSTR(REPLACE(REPLACE(command, CHAR(10), ' '), CHAR(13), ' '), 1, 100) as command_preview, port, SUBSTR(session_id, 1, 8) as session FROM commands WHERE background = 1 AND {F} ORDER BY timestamp DESC",
    16, 51, gw=8))

# ==================== SECTION 4: PATTERNS ====================
panels.append(row_panel(400, "PATTERNS & EXPLORATION", 59))

# Heatmap — uses view, apply time filter via subquery
panels.append(table_panel(27, "Activity Heatmap (Day x Hour)",
    f"SELECT CASE CAST(strftime('%w', timestamp) AS INTEGER) WHEN 0 THEN 'Sun' WHEN 1 THEN 'Mon' WHEN 2 THEN 'Tue' WHEN 3 THEN 'Wed' WHEN 4 THEN 'Thu' WHEN 5 THEN 'Fri' WHEN 6 THEN 'Sat' END as day, CAST(strftime('%H', timestamp) AS INTEGER) || ':00' as hour, COUNT(*) as cmd_count FROM commands WHERE {F} GROUP BY day, hour ORDER BY CAST(strftime('%w', timestamp) AS INTEGER), CAST(strftime('%H', timestamp) AS INTEGER)",
    0, 60, gw=12))

# Project profile
panels.append(table_panel(28, "Project Technology Profile",
    f"SELECT project, category, COUNT(*) as cmd_count, ROUND(CAST(COUNT(*) AS FLOAT) / (SELECT COUNT(*) FROM commands c2 WHERE c2.project = commands.project) * 100, 1) as pct FROM commands WHERE {F} GROUP BY project, category ORDER BY project, cmd_count DESC",
    12, 60, gw=12))

# Warmup
panels.append(table_panel(29, "Session Warmup — First 3 Commands",
    f"SELECT SUBSTR(session_id, 1, 8) as session, session_order + 1 as step, base_command, category, SUBSTR(REPLACE(REPLACE(command, CHAR(10), ' '), CHAR(13), ' '), 1, 80) as command_preview, project FROM commands WHERE session_order < 3 AND {F} ORDER BY session_id, session_order LIMIT 200",
    0, 68, gw=12))

# Most common warmup
panels.append(bar_panel(30, "Most Common Warmup Commands",
    f"SELECT base_command, COUNT(*) as count FROM commands WHERE session_order < 3 AND {F} GROUP BY base_command ORDER BY count DESC LIMIT 10",
    "base_command", 12, 68, gw=6, color="green"))

# Complexity
panels.append(bar_panel(31, "Command Complexity",
    f"SELECT CASE WHEN pipe_count = 0 AND has_subshell = 0 THEN 'Simple' WHEN pipe_count = 1 THEN '1 pipe' WHEN pipe_count = 2 THEN '2 pipes' WHEN pipe_count >= 3 THEN '3+ pipes' END as complexity, COUNT(*) as count FROM commands WHERE {F} GROUP BY complexity ORDER BY count DESC",
    "complexity", 18, 68, gw=6, color="semi-dark-green"))

# Projects by volume
panels.append(bar_panel(32, "Projects by Command Volume",
    f"SELECT project, COUNT(*) as commands FROM commands WHERE {F} GROUP BY project ORDER BY commands DESC LIMIT 20",
    "project", 0, 76, gw=12, color="semi-dark-blue"))

# Git sub-commands
panels.append(bar_panel(33, "Git Sub-Commands",
    f"SELECT CASE WHEN INSTR(command, ' ') > 0 THEN SUBSTR(command, 5, CASE WHEN INSTR(SUBSTR(command, 5), ' ') > 0 THEN INSTR(SUBSTR(command, 5), ' ') - 1 ELSE LENGTH(command) END) ELSE '' END as git_subcmd, COUNT(*) as count FROM commands WHERE category = 'Git' AND {F} GROUP BY git_subcmd HAVING count > 2 ORDER BY count DESC LIMIT 15",
    "git_subcmd", 12, 76, gw=6, color="semi-dark-orange"))

# Longest commands
panels.append(table_panel(34, "Longest Commands",
    f"SELECT cmd_length, project, base_command, SUBSTR(REPLACE(REPLACE(command, CHAR(10), ' '), CHAR(13), ' '), 1, 100) as command_preview FROM commands WHERE {F} ORDER BY cmd_length DESC LIMIT 20",
    18, 76, gw=6))

# ==================== VARIABLES ====================

def make_query_var(name, label, query, include_all=True, sort=1):
    return {
        "name": name,
        "label": label,
        "type": "query",
        "datasource": DS,
        "definition": query,
        "query": query,
        "includeAll": include_all,
        "multi": False,
        "allValue": "$__all",
        "current": {"text": "All", "value": "$__all"},
        "refresh": 1,
        "sort": sort
    }

project_var = make_query_var("project", "Project",
    "SELECT DISTINCT project FROM commands ORDER BY project")

category_var = make_query_var("category", "Category",
    "SELECT DISTINCT category FROM commands ORDER BY category")

security_var = {
    "name": "security",
    "label": "Security",
    "type": "custom",
    "query": "all,secrets,destructive,misuse",
    "current": {"text": "all", "value": "all"},
    "options": [
        {"text": "all", "value": "all", "selected": True},
        {"text": "secrets", "value": "secrets", "selected": False},
        {"text": "destructive", "value": "destructive", "selected": False},
        {"text": "misuse", "value": "misuse", "selected": False},
    ],
    "includeAll": False,
    "multi": False,
}

# ==================== BUILD DASHBOARD ====================

dashboard = {
    "dashboard": {
        "id": None,
        "uid": "claude-bash-analysis",
        "title": "Claude Code — Bash Command Analysis",
        "description": "Deep analysis of all bash commands executed during Claude Code sessions",
        "tags": ["claude", "bash", "analysis"],
        "timezone": "browser",
        "schemaVersion": 39,
        "version": 0,
        "refresh": "",
        "graphTooltip": 1,
        "style": "dark",
        "timepicker": {"hidden": False},
        "time": {"from": "now-1y", "to": "now"},
        "templating": {"list": [project_var, category_var, security_var]},
        "annotations": {"list": []},
        "panels": panels
    },
    "overwrite": True
}

with open("dashboard.json", "w") as f:
    json.dump(dashboard, f, indent=2)

print(f"Dashboard JSON built with {len(panels)} panels")
