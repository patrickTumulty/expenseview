#!/usr/bin/env bash
# Installs ExpenseView and runs it as a systemd service that starts on boot.
# Safe to re-run: after a `git pull`, run it again to update dependencies and restart.
#
#   ./setup.sh               install / update, auto-pick a free port (starting at 8642)
#   ./setup.sh --port 9000   use a specific port
#   ./setup.sh --no-service  only set up the virtualenv; don't touch systemd

set -euo pipefail

APP_NAME="expenseview"
DEFAULT_PORT=8642
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$APP_DIR/.venv"
ENV_FILE="$APP_DIR/.env"
SERVICE_FILE="/etc/systemd/system/$APP_NAME.service"

requested_port=""
install_service=true

while [[ $# -gt 0 ]]; do
  case "$1" in
    --port) requested_port="$2"; shift 2 ;;
    --no-service) install_service=false; shift ;;
    -h|--help) sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done

info() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33mwarning:\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31merror:\033[0m %s\n' "$*" >&2; exit 1; }

port_in_use() {
  ss -ltnH "sport = :$1" 2>/dev/null | grep -q .
}

our_service_is_running() {
  systemctl is-active --quiet "$APP_NAME" 2>/dev/null
}

# --- Python ------------------------------------------------------------------

command -v python3 >/dev/null || die "python3 is not installed. Try: sudo apt install python3 python3-venv"

python3 - <<'EOF' || die "Python 3.10 or newer is required."
import sys
sys.exit(0 if sys.version_info >= (3, 10) else 1)
EOF

# Debian/Ubuntu ship venv without ensurepip unless python3-venv is installed.
if ! python3 -c "import ensurepip, venv" 2>/dev/null; then
  if command -v apt-get >/dev/null; then
    py_version="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
    info "Installing python3-venv (needs sudo)"
    sudo apt-get update -qq
    sudo apt-get install -y "python${py_version}-venv" || sudo apt-get install -y python3-venv
  else
    die "Python's venv module is missing. Install it with your package manager."
  fi
fi

if [[ ! -x "$VENV_DIR/bin/python" ]]; then
  info "Creating virtualenv in $VENV_DIR"
  python3 -m venv "$VENV_DIR"
fi

info "Installing Python dependencies"
"$VENV_DIR/bin/pip" install --quiet --upgrade pip
"$VENV_DIR/bin/pip" install --quiet -r "$APP_DIR/requirements.txt"

mkdir -p "$APP_DIR/data"

# --- Port --------------------------------------------------------------------

existing_port=""
if [[ -f "$ENV_FILE" ]]; then
  existing_port="$(sed -n 's/^PORT=//p' "$ENV_FILE" | tail -n1)"
fi

if [[ -n "$requested_port" ]]; then
  port="$requested_port"
  if port_in_use "$port" && ! { [[ "$port" == "$existing_port" ]] && our_service_is_running; }; then
    die "Port $port is already in use by another service. Pick another with --port."
  fi
elif [[ -n "$existing_port" ]]; then
  # Keep the port from a previous install so bookmarks keep working.
  port="$existing_port"
else
  port="$DEFAULT_PORT"
  while port_in_use "$port"; do
    port=$((port + 1))
  done
  [[ "$port" != "$DEFAULT_PORT" ]] && info "Port $DEFAULT_PORT is taken; using $port"
fi

cat > "$ENV_FILE" <<EOF
HOST=0.0.0.0
PORT=$port
EXPENSEVIEW_DATA_DIR=$APP_DIR/data
EOF

# --- Service -----------------------------------------------------------------

if ! $install_service; then
  info "Skipping systemd service. Start it manually with:"
  echo "    $VENV_DIR/bin/uvicorn expenseview.main:app --host 0.0.0.0 --port $port"
  exit 0
fi

command -v systemctl >/dev/null || die "systemd not found. Re-run with --no-service and start it manually."

run_as_user="$(id -un)"
info "Installing systemd service '$APP_NAME' (needs sudo)"
sudo tee "$SERVICE_FILE" >/dev/null <<EOF
[Unit]
Description=ExpenseView bill tracker
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$run_as_user
WorkingDirectory=$APP_DIR
EnvironmentFile=$ENV_FILE
ExecStart=$VENV_DIR/bin/uvicorn expenseview.main:app --host \${HOST} --port \${PORT}
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --quiet "$APP_NAME"
sudo systemctl restart "$APP_NAME"

if command -v ufw >/dev/null && sudo ufw status 2>/dev/null | grep -q "Status: active"; then
  info "Opening port $port in ufw so other devices on your network can reach it"
  sudo ufw allow "$port/tcp" comment "$APP_NAME" >/dev/null
fi

# Give uvicorn a moment to bind before checking.
for _ in {1..20}; do
  port_in_use "$port" && break
  sleep 0.25
done

if ! our_service_is_running || ! port_in_use "$port"; then
  warn "The service didn't come up. Check: sudo journalctl -u $APP_NAME -n 50"
  exit 1
fi

lan_ip="$(hostname -I 2>/dev/null | awk '{print $1}')"
echo
info "ExpenseView is running"
echo "    On this machine:  http://localhost:$port"
[[ -n "$lan_ip" ]] && echo "    On your network:  http://$lan_ip:$port"
echo
echo "    Logs:     sudo journalctl -u $APP_NAME -f"
echo "    Restart:  sudo systemctl restart $APP_NAME"
echo "    Data:     $APP_DIR/data/expenseview.db  (back this file up)"
