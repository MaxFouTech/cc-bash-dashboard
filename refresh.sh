#!/bin/bash
# Refresh the Claude Bash Analysis dashboard data
# Run this whenever you want to update the dashboard with latest session data

set -e
cd "$(dirname "$0")"

# Load credentials
if [ ! -f .env ]; then
  echo "Error: .env file not found."
  echo "Create one with: echo 'GRAFANA_ADMIN_PASSWORD=yourpassword' > .env"
  exit 1
fi
source .env

# Detect Grafana data directory from running process
GRAFANA_DATA_DIR=$(ps aux | grep '[g]rafana' | sed -n 's/.*paths.data=\([^ ]*\).*/\1/p')
if [ -z "$GRAFANA_DATA_DIR" ] || [ ! -d "$GRAFANA_DATA_DIR" ]; then
  # Common defaults
  for dir in /opt/homebrew/var/lib/grafana /usr/local/var/lib/grafana /var/lib/grafana; do
    if [ -d "$dir" ]; then
      GRAFANA_DATA_DIR="$dir"
      break
    fi
  done
fi

if [ -z "$GRAFANA_DATA_DIR" ]; then
  echo "Error: Could not find Grafana data directory. Is Grafana running?"
  exit 1
fi

echo "Running ETL..."
python3 etl.py

echo "Copying database to $GRAFANA_DATA_DIR..."
cp claude_bash.db "$GRAFANA_DATA_DIR/claude_bash.db"

echo "Building dashboard..."
python3 build_dashboard.py

echo "Importing dashboard..."
curl -s -X POST -u "admin:$GRAFANA_ADMIN_PASSWORD" "http://localhost:3000/api/dashboards/db" \
  -H "Content-Type: application/json" \
  -d @dashboard.json > /dev/null

echo ""
echo "Done! Dashboard updated at:"
echo "  http://localhost:3000/d/claude-bash-analysis"
