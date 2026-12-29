#!/usr/bin/env bash
# =====================================================================
# run.sh - one command to set up (first time) and start the website.
#
#   bash run.sh               set up if needed, then start the server
#   bash run.sh --reset-db    wipe the database and re-create it with demo data
#
# Needs: Python 3 and MySQL already installed and running (see README).
# =====================================================================
set -e
cd "$(dirname "$0")"

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }

command -v python3 >/dev/null 2>&1 || { echo "python3 was not found. Install it with: brew install python"; exit 1; }
command -v mysql   >/dev/null 2>&1 || { echo "mysql was not found. Install it with: brew install mysql && brew services start mysql"; exit 1; }

# ---- 1. virtual environment + packages ------------------------------
if [ ! -d venv ]; then
  say "Creating a Python virtual environment (one time)..."
  python3 -m venv venv
fi
# shellcheck disable=SC1091
source venv/bin/activate
pip install -q --disable-pip-version-check -r requirements.txt

# ---- 2. .env (database password + admin key) ------------------------
if [ ! -f .env ]; then
  say "First-time setup"
  read -r -s -p "MySQL root password (press Enter if you never set one): " DBPW; echo
  read -r -p "Admin key for the admin page [admin123]: " AK; AK=${AK:-admin123}
  cat > .env <<EOF
DB_HOST=127.0.0.1
DB_PORT=3306
DB_USER=root
DB_PASSWORD=${DBPW}
DB_NAME=ticket_booking
ADMIN_KEY=${AK}
EOF
  echo "Saved .env (it is git-ignored, so it never leaves your computer)."
fi

# ---- 3. database ------------------------------------------------------
has_tables() {
  python - <<'PY' >/dev/null 2>&1
import sys
sys.path.insert(0, ".")
from backend.db import get_connection
cur = get_connection().cursor()
cur.execute("SHOW TABLES LIKE 'bookings'")
sys.exit(0 if cur.fetchone() else 1)
PY
}

if [ "$1" = "--reset-db" ]; then
  read -r -p "This DELETES all data in the ticket_booking database. Type yes to continue: " OK
  [ "$OK" = "yes" ] || { echo "Cancelled."; exit 0; }
  python scripts/init_db.py
elif ! has_tables; then
  say "Creating the database, tables, triggers, procedures and demo data..."
  if ! python scripts/init_db.py; then
    echo
    echo "Could not set up the database. Common causes:"
    echo "  * MySQL is not running   -> brew services start mysql"
    echo "  * wrong password in .env -> fix DB_PASSWORD in the .env file and run this again"
    exit 1
  fi
fi

# ---- 4. start the server ----------------------------------------------
PORT="${PORT:-8000}"
say "Starting Headout at  http://127.0.0.1:${PORT}   (press Ctrl+C to stop)"
echo "API documentation:       http://127.0.0.1:${PORT}/docs"
exec uvicorn backend.main:app --host 127.0.0.1 --port "$PORT"
