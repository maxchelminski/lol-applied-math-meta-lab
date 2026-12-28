#!/usr/bin/env bash
set -euo pipefail

exec > >(tee -a /var/log/lml-vm-startup.log) 2>&1
echo "[lml-startup] Starting bootstrap at $(date -u +%Y-%m-%dT%H:%M:%SZ)"

# 1. Configure 1 GB swapfile (idempotent) for e2-micro memory headroom
if [ ! -f /swapfile ]; then
  fallocate -l 1G /swapfile || dd if=/dev/zero of=/swapfile bs=1M count=1024
  chmod 600 /swapfile
  mkswap /swapfile
fi
if ! swapon --show | grep -q '/swapfile'; then
  swapon /swapfile
fi
if ! grep -q '/swapfile' /etc/fstab; then
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

# 2. Install base packages
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y --no-install-recommends git python3 python3-venv python3-pip ca-certificates

# 3. Clone or update repository
REPO_URL="https://github.com/maxchelminski/lol-applied-math-meta-lab.git"
APP_DIR="/opt/league-meta-lab"
if [ -d "$APP_DIR/.git" ]; then
  git -C "$APP_DIR" fetch origin main
  git -C "$APP_DIR" reset --hard origin/main
else
  rm -rf "$APP_DIR"
  git clone --depth 1 --branch main "$REPO_URL" "$APP_DIR"
fi

# 4. Create Python venv and install backend dependencies
VENV_DIR="$APP_DIR/backend/.venv"
if [ ! -d "$VENV_DIR" ]; then
  python3 -m venv "$VENV_DIR"
fi
"$VENV_DIR/bin/pip" install --upgrade pip
"$VENV_DIR/bin/pip" install -r "$APP_DIR/backend/requirements.txt"

# 5. Install runner script (fetches RIOT_API_KEY from Secret Manager into memory only)
cat >/usr/local/bin/run-lml-scraper.sh <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

export STORAGE_BACKEND=bigquery
export GCP_PROJECT_ID=lolappliedmath
export BQ_DATASET=league_meta_lab
export GCS_BUCKET=lolappliedmath-data
export PYTHONUNBUFFERED=1

# Load Riot API key in memory only (never written to disk)
RIOT_API_KEY="$(gcloud secrets versions access latest --secret=riot-api-key --project=lolappliedmath | tr -d '\r\n')"
export RIOT_API_KEY

cd /opt/league-meta-lab/backend
exec /opt/league-meta-lab/backend/.venv/bin/python -m app.ingestion.scraper \
  --regions na1,euw1,kr,oc1 \
  --seeds-per-region 250 \
  --days 3 \
  --max-matches-per-region 400 \
  --load-bigquery \
  --cleanup-local \
  --loop-sleep-sec 60
EOF
chmod 755 /usr/local/bin/run-lml-scraper.sh

# 6. Install and start systemd service
cat >/etc/systemd/system/lml-scraper.service <<'EOF'
[Unit]
Description=League Meta Lab 24/7 Multi-Region Riot Scraper
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=/usr/local/bin/run-lml-scraper.sh
Restart=always
RestartSec=30
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable lml-scraper.service
systemctl restart lml-scraper.service
echo "[lml-startup] Bootstrap complete at $(date -u +%Y-%m-%dT%H:%M:%SZ)"
