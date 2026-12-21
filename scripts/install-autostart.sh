#!/usr/bin/env bash
# Linux: installs a systemd user timer that keeps Docker and the web-router containers running.
# Runs 45 s after login and then every 5 minutes. macOS: see README (cron or launchd).
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python="$root/.venv/bin/python"
[ -x "$python" ] || { echo "$python not found. Run 'uv sync' first." >&2; exit 1; }

unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p "$unit_dir"

cat > "$unit_dir/web-router-watchdog.service" <<EOF
[Unit]
Description=Keep SearXNG and Crawl4AI running for the web-router MCP

[Service]
Type=oneshot
WorkingDirectory=$root
ExecStart=$python -m web_router.ensure --wait 240
EOF

cat > "$unit_dir/web-router-watchdog.timer" <<EOF
[Unit]
Description=Run the web-router watchdog after login and every 5 minutes

[Timer]
OnStartupSec=45
OnUnitActiveSec=5min
Persistent=true

[Install]
WantedBy=timers.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now web-router-watchdog.timer
systemctl --user list-timers web-router-watchdog.timer --no-pager
