"""Single-command local dev launcher for HospAI PostgreSQL + Flask backend."""
import os
import subprocess
import sys
from pathlib import Path

import pgserver
from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parent
APP_DIR = BACKEND_ROOT / "backend"
PGDATA = BACKEND_ROOT / ".pgdata"

load_dotenv(BACKEND_ROOT / ".env", override=False)

db = pgserver.get_server(str(PGDATA), cleanup_mode=None)
uri = db.get_uri().replace(":@", "@").rsplit("/", 1)[0] + "/hospai"

env = {
    **os.environ,
    "DATABASE_URL": uri,
    "PORT": os.environ.get("PORT", "8010"),
    "SESSION_COOKIE_SECURE": "false",
    "SESSION_PEPPER": os.environ.get("SESSION_PEPPER", "hospai-local-dev-pepper-2026"),
}

print(f"PostgreSQL: {uri}", flush=True)
print(f"Starting Flask backend on http://127.0.0.1:{env['PORT']} ...", flush=True)
sys.exit(subprocess.run([sys.executable, "app.py"], cwd=str(APP_DIR), env=env).returncode)
