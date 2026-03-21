"""Test all dashboard panel queries against Grafana API."""

import json
import os
import urllib.request
import base64

GRAFANA_URL = "http://localhost:3000"

# Read password from .env
GRAFANA_PASS = ""
env_path = os.path.join(os.path.dirname(__file__), ".env")
with open(env_path) as f:
    for line in f:
        if line.startswith("GRAFANA_ADMIN_PASSWORD="):
            GRAFANA_PASS = line.split("=", 1)[1].strip()
            break

if not GRAFANA_PASS:
    raise SystemExit("GRAFANA_ADMIN_PASSWORD not found in .env")

AUTH = base64.b64encode(f"admin:{GRAFANA_PASS}".encode()).decode()


def query_grafana(sql: str) -> dict:
    payload = json.dumps({
        "queries": [{
            "refId": "A",
            "datasource": {"uid": "claude-bash-sqlite"},
            "queryText": sql,
            "rawQueryText": sql,
        }]
    }).encode()

    req = urllib.request.Request(
        f"{GRAFANA_URL}/api/ds/query",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Basic {AUTH}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read())


def main():
    with open(os.path.join(os.path.dirname(__file__), "dashboard.json")) as f:
        d = json.load(f)

    ok = 0
    fail = 0

    for p in d["dashboard"]["panels"]:
        if p["type"] == "row":
            continue
        for t in p.get("targets", []):
            sql = t.get("queryText", "")
            if not sql:
                continue
            # Simulate Grafana variable interpolation for "All" / default state
            sql = sql.replace("${project}", "$__all")
            sql = sql.replace("${category}", "$__all")
            sql = sql.replace("${security}", "all")
            # Time range: use epoch ms for 2020-01-01 to 2030-01-01
            sql = sql.replace("${__from}", "1577836800000")
            sql = sql.replace("${__to}", "1893456000000")
            try:
                resp = query_grafana(sql)
                result = resp.get("results", {}).get("A", {})
                error = result.get("error", "")
                if error:
                    status = f"ERROR: {error[:60]}"
                    fail += 1
                else:
                    frames = result.get("frames", [])
                    if frames and frames[0].get("schema", {}).get("fields"):
                        vals = frames[0].get("data", {}).get("values", [])
                        rows = len(vals[0]) if vals else 0
                        cols = len(frames[0]["schema"]["fields"])
                        status = f"OK ({rows} rows, {cols} cols)"
                        ok += 1
                    else:
                        status = "EMPTY (no fields)"
                        fail += 1
            except Exception as e:
                status = f"EXCEPTION: {e}"
                fail += 1

            print(f"  P{p['id']:>3} {p['title'][:48]:<48} {status}")

    print(f"\n{'=' * 65}")
    print(f"Results: {ok} OK, {fail} FAILED out of {ok + fail} panels")


if __name__ == "__main__":
    main()
