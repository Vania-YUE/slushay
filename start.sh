#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="8765"
REBUILD=0
OPEN_BROWSER=1

while [[ $# -gt 0 ]]; do
  case "$1" in
    --port|-p)
      PORT="${2:?Missing value for --port}"
      shift 2
      ;;
    --rebuild)
      REBUILD=1
      shift
      ;;
    --no-open)
      OPEN_BROWSER=0
      shift
      ;;
    --help|-h)
      echo "Usage: ./start.sh [--port 8765] [--rebuild] [--no-open]"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      echo "Usage: ./start.sh [--port 8765] [--rebuild] [--no-open]" >&2
      exit 1
      ;;
  esac
done

if [[ "$REBUILD" -eq 1 || ! -f "$ROOT_DIR/frontend/dist/index.html" ]]; then
  if ! command -v npm >/dev/null 2>&1; then
    echo "Error: Node.js / npm is required to build the frontend. Install Node.js 22+ first." >&2
    exit 1
  fi
  echo "[Slushay] Building frontend..."
  (
    cd "$ROOT_DIR/frontend"
    if [[ ! -d node_modules ]]; then
      npm ci
    fi
    npm run build
  )
fi

cd "$ROOT_DIR/backend"
PYTHON_BIN="$ROOT_DIR/backend/.venv/bin/python"

if [[ ! -x "$PYTHON_BIN" ]]; then
  if command -v uv >/dev/null 2>&1; then
    echo "[Slushay] Setting up Python virtual environment via uv..."
    uv sync
  elif command -v python3 >/dev/null 2>&1; then
    echo "[Slushay] uv not found; setting up Python virtual environment via python3 -m venv + pip..."
    python3 -m venv "$ROOT_DIR/backend/.venv"
    REQ_TMP="$(mktemp)"
    trap 'rm -f "$REQ_TMP"' EXIT
    "$PYTHON_BIN" -c "import pathlib, sys, tomllib; deps = tomllib.loads(pathlib.Path('pyproject.toml').read_text('utf-8'))['project']['dependencies']; pathlib.Path(sys.argv[1]).write_text('\n'.join(deps) + '\n', encoding='utf-8')" "$REQ_TMP"
    "$PYTHON_BIN" -m pip install -r "$REQ_TMP"
    rm -f "$REQ_TMP"
    trap - EXIT
  else
    echo "Error: Neither uv nor python3 (3.11+) was found. Install Python 3.11+ or uv first." >&2
    exit 1
  fi
fi

if [[ ! -f "$ROOT_DIR/data/ru_stress_lexicon.db" ]]; then
  echo "[Slushay] Tip: Offline Russian stress dictionary not found yet."
  echo "          To enable verified offline Russian stress marks, run once:"
  echo "          cd \"$ROOT_DIR/backend\" && .venv/bin/python scripts/build_ru_stress_lexicon.py"
fi

URL="http://127.0.0.1:${PORT}"
echo "[Slushay] Starting local workbench at ${URL}"

if [[ "$OPEN_BROWSER" -eq 1 ]]; then
  (
    sleep 2
    if command -v open >/dev/null 2>&1; then
      open "$URL" >/dev/null 2>&1 || true
    elif command -v xdg-open >/dev/null 2>&1; then
      xdg-open "$URL" >/dev/null 2>&1 || true
    fi
  ) &
fi

exec "$PYTHON_BIN" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
