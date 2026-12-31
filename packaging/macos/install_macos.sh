#!/usr/bin/env bash
set -euo pipefail

# Слушай · Slushay — macOS One-Line Installer (Apple Silicon M1–M4 & Intel)
# Installs a native /Applications/Слушай.app with zero Node.js, Homebrew, or Xcode required,
# and zero Gatekeeper quarantine warnings.
#
# Usage:
#   Full (recommended for Russian learners):
#     curl -fsSL https://raw.githubusercontent.com/Vania-YUE/slushay/main/packaging/macos/install_macos.sh | bash
#   Lite (smaller, without offline Russian stress dictionary or local faster-whisper):
#     curl -fsSL https://raw.githubusercontent.com/Vania-YUE/slushay/main/packaging/macos/install_macos.sh | bash -s -- --lite
#   Uninstall app (keeps user data in ~/Library/Application Support/Slushay):
#     curl -fsSL https://raw.githubusercontent.com/Vania-YUE/slushay/main/packaging/macos/install_macos.sh | bash -s -- --uninstall

VARIANT="Full"
VERSION_TAG="latest"
NO_LAUNCH=0
UNINSTALL=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --lite) VARIANT="Lite"; shift ;;
    --full) VARIANT="Full"; shift ;;
    --tag) VERSION_TAG="${2:?Missing tag value}"; shift 2 ;;
    --no-launch) NO_LAUNCH=1; shift ;;
    --uninstall) UNINSTALL=1; shift ;;
    --help|-h)
      echo "Usage: install_macos.sh [--full | --lite] [--tag v1.0.5] [--no-launch] [--uninstall]"
      exit 0
      ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "Error: This installer is for macOS (Darwin). On Linux/Windows, see https://github.com/Vania-YUE/slushay#download" >&2
  exit 1
fi

ARCH="$(uname -m)"
USER_DATA_DIR="${SLUSHAY_USER_DATA_DIR:-$HOME/Library/Application Support/Slushay}"

if [[ -w "/Applications" ]]; then
  APPS_DIR="/Applications"
else
  APPS_DIR="$HOME/Applications"
  mkdir -p "$APPS_DIR"
fi

APP_NAME="Слушай.app"
APP_BUNDLE="$APPS_DIR/$APP_NAME"
APP_CONTENTS="$APP_BUNDLE/Contents"
APP_MACOS="$APP_CONTENTS/MacOS"
APP_RES="$APP_CONTENTS/Resources"
APP_ROOT="$APP_RES/app"

stop_existing_slushay() {
  local old_py="$APP_ROOT/.venv/bin/python"
  local old_srv="$APP_ROOT/launcher/slushay_server.py"
  if [[ -x "$old_py" && -f "$old_srv" ]]; then
    SLUSHAY_USER_DATA_DIR="$USER_DATA_DIR" "$old_py" "$old_srv" --stop >/dev/null 2>&1 || true
  fi
  pkill -f "Слушай.app/Contents/MacOS/Slushay" >/dev/null 2>&1 || true
  sleep 0.5
}

if [[ "$UNINSTALL" -eq 1 ]]; then
  echo "[Слушай] Stopping running server and removing $APP_BUNDLE..."
  stop_existing_slushay
  rm -rf "$APP_BUNDLE"
  echo "[Слушай] Uninstalled $APP_BUNDLE."
  echo "         Your study data is preserved at: $USER_DATA_DIR"
  exit 0
fi

echo "============================================================"
echo "  Слушай · Slushay — macOS Installer (${ARCH}, ${VARIANT})"
echo "  Install path : $APP_BUNDLE"
echo "  User data    : $USER_DATA_DIR"
echo "============================================================"

# 1. Ensure uv is available (zero Homebrew/sudo needed)
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  echo "[1/6] Installing uv (fast standalone Python package manager)..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
fi
UV_BIN="$(command -v uv)"

# 2. Download prebuilt Slushay macOS bundle (includes backend + prebuilt frontend/dist)
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/slushay-install.XXXXXX")"
trap 'rm -rf "$TMP_DIR"' EXIT

if [[ "$VERSION_TAG" == "latest" ]]; then
  BUNDLE_URL="https://github.com/Vania-YUE/slushay/releases/latest/download/slushay-macos-bundle.tar.gz"
  SUMS_URL="https://github.com/Vania-YUE/slushay/releases/latest/download/SHA256SUMS.txt"
else
  BUNDLE_URL="https://github.com/Vania-YUE/slushay/releases/download/${VERSION_TAG}/slushay-macos-bundle.tar.gz"
  SUMS_URL="https://github.com/Vania-YUE/slushay/releases/download/${VERSION_TAG}/SHA256SUMS.txt"
fi

echo "[2/6] Downloading Slushay app bundle & verifying SHA-256..."
curl -fL --retry 3 --retry-delay 2 "$BUNDLE_URL" -o "$TMP_DIR/bundle.tar.gz"
if ! curl -fL --retry 3 --retry-delay 2 "$SUMS_URL" -o "$TMP_DIR/SHA256SUMS.txt"; then
  echo "Error: Failed to download official SHA256SUMS.txt from $SUMS_URL; aborting installation for security." >&2
  exit 1
fi

EXPECTED_SHA="$(awk 'tolower($NF) == "slushay-macos-bundle.tar.gz" || tolower($NF) == "*slushay-macos-bundle.tar.gz" {print tolower($1); exit}' "$TMP_DIR/SHA256SUMS.txt")"
if [[ ! "$EXPECTED_SHA" =~ ^[0-9a-f]{64}$ ]]; then
  echo "Error: Could not find a valid SHA-256 entry for slushay-macos-bundle.tar.gz in SHA256SUMS.txt; aborting." >&2
  exit 1
fi
ACTUAL_SHA="$(shasum -a 256 "$TMP_DIR/bundle.tar.gz" | awk '{print tolower($1)}')"
if [[ "$ACTUAL_SHA" != "$EXPECTED_SHA" ]]; then
  echo "Error: SHA-256 verification FAILED for slushay-macos-bundle.tar.gz!" >&2
  echo "  Expected: $EXPECTED_SHA" >&2
  echo "  Actual  : $ACTUAL_SHA" >&2
  echo "Installation aborted to protect your system." >&2
  exit 1
fi
echo "      SHA-256 verified OK ($ACTUAL_SHA)"

mkdir -p "$TMP_DIR/extracted"
tar -xzf "$TMP_DIR/bundle.tar.gz" -C "$TMP_DIR/extracted"

# 3. Stop any existing instance & stage fresh .app bundle (user data in ~/Library/Application Support/Slushay is untouched)
echo "[3/6] Installing $APP_NAME into $APPS_DIR..."
stop_existing_slushay
rm -rf "$APP_BUNDLE"
mkdir -p "$APP_MACOS" "$APP_RES" "$APP_ROOT/backend/scripts" "$APP_ROOT/frontend" "$APP_ROOT/launcher" "$APP_ROOT/data"

cp -R "$TMP_DIR/extracted/backend/app" "$APP_ROOT/backend/app"
cp "$TMP_DIR/extracted/backend/pyproject.toml" "$APP_ROOT/backend/pyproject.toml"
cp "$TMP_DIR/extracted/backend/scripts/build_ru_stress_lexicon.py" "$APP_ROOT/backend/scripts/build_ru_stress_lexicon.py"
cp -R "$TMP_DIR/extracted/frontend/dist" "$APP_ROOT/frontend/dist"
cp "$TMP_DIR/extracted/packaging/macos/slushay_server.py" "$APP_ROOT/launcher/slushay_server.py"
for doc in LICENSE COMMERCIAL_LICENSE.md THIRD_PARTY_LICENSES.md README.md README.zh-CN.md; do
  if [[ -f "$TMP_DIR/extracted/$doc" ]]; then
    cp "$TMP_DIR/extracted/$doc" "$APP_ROOT/$doc"
  fi
done

APP_VERSION="1.0.5"
if [[ -f "$TMP_DIR/extracted/VERSION" ]]; then
  APP_VERSION="$(tr -d '[:space:]' < "$TMP_DIR/extracted/VERSION")"
fi

cat > "$APP_ROOT/build_meta.json" <<EOF
{
  "version": "${APP_VERSION}",
  "install_mode": "macos_app",
  "variant": "${VARIANT}"
}
EOF

# 4. Install Python 3.12 + locked dependencies into self-contained .venv inside the .app
echo "[4/6] Setting up Python 3.12 runtime and dependencies (${VARIANT})..."
"$UV_BIN" python install 3.12
"$UV_BIN" venv --python 3.12 "$APP_ROOT/.venv"
VENV_PY="$APP_ROOT/.venv/bin/python"

REQ_FILE="$TMP_DIR/requirements.txt"
SKIP_ASR="0"
if [[ "$VARIANT" == "Lite" ]]; then
  SKIP_ASR="1"
fi

"$VENV_PY" - "$APP_ROOT/backend/pyproject.toml" "$REQ_FILE" "$SKIP_ASR" <<'PY'
import pathlib, sys, tomllib
deps = tomllib.loads(pathlib.Path(sys.argv[1]).read_text("utf-8"))["project"]["dependencies"]
if sys.argv[3] == "1":
    deps = [d for d in deps if not d.lower().startswith("faster-whisper")]
pathlib.Path(sys.argv[2]).write_text("\n".join(deps) + "\n", encoding="utf-8")
PY

if ! "$UV_BIN" pip install --python "$VENV_PY" -r "$REQ_FILE"; then
  if [[ "$VARIANT" == "Full" && "$ARCH" == "x86_64" ]]; then
    echo "[Слушай] Local faster-whisper wheel unavailable on Intel macOS; installing core dependencies cleanly (Cloud ASR still supported)..."
    "$VENV_PY" - "$APP_ROOT/backend/pyproject.toml" "$REQ_FILE" "1" <<'PY'
import pathlib, sys, tomllib
deps = tomllib.loads(pathlib.Path(sys.argv[1]).read_text("utf-8"))["project"]["dependencies"]
deps = [d for d in deps if not d.lower().startswith("faster-whisper")]
pathlib.Path(sys.argv[2]).write_text("\n".join(deps) + "\n", encoding="utf-8")
PY
    "$UV_BIN" pip install --python "$VENV_PY" -r "$REQ_FILE"
    echo "Intel fallback: local faster-whisper disabled" > "$APP_ROOT/lite.marker"
  else
    echo "Error: Failed to install Python dependencies." >&2
    exit 1
  fi
fi

# Provide python/bin/python3 as an exec wrapper (NOT a symlink):
# Per PEP 405, symlinking outside .venv causes CPython's realpath() to skip .venv/pyvenv.cfg
# and boot bare base Python without site-packages. exec preserves argv[0] inside .venv so
# both current and older Swift Menu Bar hosts activate .venv cleanly.
mkdir -p "$APP_ROOT/python/bin"
rm -f "$APP_ROOT/python/bin/python3"
cat > "$APP_ROOT/python/bin/python3" <<'PYWRAP'
#!/bin/sh
APP_ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)"
exec "$APP_ROOT/.venv/bin/python" "$@"
PYWRAP
chmod +x "$APP_ROOT/python/bin/python3"

# 5. Compile offline Russian stress & gloss dictionaries for Full variant
if [[ "$VARIANT" == "Full" ]]; then
  if [[ -d "$TMP_DIR/extracted/data/dicts" ]]; then
    mkdir -p "$APP_ROOT/data/dicts"
    shopt -s nullglob
    bundled_dbs=("$TMP_DIR/extracted/data/dicts/"*.db)
    shopt -u nullglob
    if [[ ${#bundled_dbs[@]} -gt 0 ]]; then
      cp "${bundled_dbs[@]}" "$APP_ROOT/data/dicts/"
      echo "      Copied bundled offline dict packs: ${bundled_dbs[*]##*/}"
    fi
  fi
  echo "[5/6] Building offline Russian stress & gloss dictionaries (OpenRussian CC BY-SA 4.0)..."
  echo "      (Note: Full offline dictionaries require network access; in restricted networks you can finish/download Dabruks & FreeDict packs from the top readiness banner inside the app.)"
  if ! "$VENV_PY" "$APP_ROOT/backend/scripts/build_ru_stress_lexicon.py"; then
    echo "[Слушай] 提示：离线俄语重音词典需联网构建（当前网络拉取失败，不影响启动）。"
    echo "         启动后可在应用顶部引导条补齐/下载离线词典，或联网后重试："
    echo "         \"$VENV_PY\" \"$APP_ROOT/backend/scripts/build_ru_stress_lexicon.py\""
  fi
else
  echo "[5/6] Lite mode selected — skipping offline Russian dictionary build."
  echo "Lite variant: local faster-whisper disabled by default" > "$APP_ROOT/lite.marker"
fi

# 6. Create macOS Info.plist, AppIcon.icns, and native Menu Bar executable (or zero-Xcode fallback launcher)
echo "[6/6] Finalizing $APP_NAME bundle & icon..."
cat > "$APP_CONTENTS/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>zh_CN</string>
  <key>CFBundleDisplayName</key>
  <string>Слушай</string>
  <key>CFBundleExecutable</key>
  <string>Slushay</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundleIdentifier</key>
  <string>app.slushay.desktop</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>Слушай</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>${APP_VERSION}</string>
  <key>CFBundleVersion</key>
  <string>${APP_VERSION}</string>
  <key>LSMinimumSystemVersion</key>
  <string>12.0</string>
  <key>LSUIElement</key>
  <true/>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSAppTransportSecurity</key>
  <dict>
    <key>NSAllowsLocalNetworking</key>
    <true/>
  </dict>
</dict>
</plist>
EOF

# Build native .icns using built-in macOS sips + iconutil (works without Xcode!)
SRC_ICON="$TMP_DIR/extracted/frontend/public/slushay-512.png"
if [[ -f "$SRC_ICON" ]] && command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
  ICONSET="$TMP_DIR/AppIcon.iconset"
  mkdir -p "$ICONSET"
  for sz in 16 32 128 256 512; do
    sips -z "$sz" "$sz" "$SRC_ICON" --out "$ICONSET/icon_${sz}x${sz}.png" >/dev/null 2>&1 || true
    sz2=$((sz * 2))
    if [[ "$sz2" -le 512 ]]; then
      sips -z "$sz2" "$sz2" "$SRC_ICON" --out "$ICONSET/icon_${sz}x${sz}@2x.png" >/dev/null 2>&1 || true
    else
      cp "$SRC_ICON" "$ICONSET/icon_${sz}x${sz}@2x.png"
    fi
  done
  iconutil -c icns "$ICONSET" -o "$APP_RES/AppIcon.icns" >/dev/null 2>&1 || true
fi

# Compile native Swift Menu Bar app ONLY if Command Line Tools / Xcode are already installed (never trigger CLT prompt)
BUILT_SWIFT=0
if xcode-select -p >/dev/null 2>&1 && command -v swiftc >/dev/null 2>&1 && [[ -f "$TMP_DIR/extracted/packaging/macos/SlushayMenuBar.swift" ]]; then
  if swiftc -O -framework Cocoa "$TMP_DIR/extracted/packaging/macos/SlushayMenuBar.swift" -o "$APP_MACOS/Slushay" >/dev/null 2>&1; then
    BUILT_SWIFT=1
    echo "      Built native macOS Menu Bar host (Swift)."
  fi
fi

if [[ "$BUILT_SWIFT" -eq 0 ]]; then
  cat > "$APP_MACOS/Slushay" <<'LAUNCH'
#!/usr/bin/env bash
set -euo pipefail
MACOS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_ROOT="$(cd "$MACOS_DIR/../Resources/app" && pwd)"
PY="$APP_ROOT/.venv/bin/python"
SRV="$APP_ROOT/launcher/slushay_server.py"
USER_DATA="${SLUSHAY_USER_DATA_DIR:-$HOME/Library/Application Support/Slushay}"
LOG_FILE="$USER_DATA/logs/slushay.log"
mkdir -p "$USER_DATA/data" "$USER_DATA/logs"

check_health() {
  local p="$1"
  curl --noproxy '*' -fsS --max-time 1 "http://127.0.0.1:${p}/api/health" 2>/dev/null | grep -q '"slushay"'
}

read_port() {
  if [[ -f "$USER_DATA/runtime.json" ]]; then
    "$PY" -c "import json,sys; print(json.load(open(sys.argv[1])).get('port', 8765))" "$USER_DATA/runtime.json" 2>/dev/null || echo 8765
  else
    echo 8765
  fi
}

CUR_PORT="$(read_port)"
if check_health "$CUR_PORT"; then
  open "http://127.0.0.1:${CUR_PORT}/"
  exit 0
fi

PYTHONUTF8=1 PYTHONNOUSERSITE=1 SLUSHAY_USER_DATA_DIR="$USER_DATA" SLUSHAY_AUTH_MODE=local \
  nohup "$PY" "$SRV" --port 8765 </dev/null >/dev/null 2>>"$LOG_FILE" &

for _ in $(seq 1 160); do
  PORT="$(read_port)"
  if check_health "$PORT"; then
    open "http://127.0.0.1:${PORT}/"
    osascript -e "display notification \"已启动本地精听工作台 (http://127.0.0.1:${PORT})\" with title \"Слушай (Slushay)\"" >/dev/null 2>&1 || true
    exit 0
  fi
  sleep 0.25
done

osascript -e "display dialog \"Слушай 启动超时，请查看日志：\n${LOG_FILE}\" with title \"Слушай (Slushay)\" buttons {\"打开日志\", \"关闭\"} default button 1" >/dev/null 2>&1 && open "$LOG_FILE" || true
exit 1
LAUNCH
  echo "      Installed zero-Xcode native launcher."
fi

chmod +x "$APP_MACOS/Slushay"

# Remove any accidental quarantine flags (usually none since created locally)
xattr -dr com.apple.quarantine "$APP_BUNDLE" >/dev/null 2>&1 || true

echo ""
echo "============================================================"
echo "  ✅ Слушай · Slushay (${APP_VERSION}, ${VARIANT}) installed!"
echo "  App location : $APP_BUNDLE"
echo "  Study data   : $USER_DATA_DIR/data/slushay.db"
echo "  Offline dicts: 如需补齐大俄汉离线词典（Dabruks / FreeDict），启动后可在顶部引导条一键补齐/下载"
if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "  ffmpeg tip   : 未检测到 ffmpeg（部分 B 站/本地音视频转码需要），建议运行: brew install ffmpeg"
fi
echo "  To stop      : \"$APP_ROOT/.venv/bin/python\" \"$APP_ROOT/launcher/slushay_server.py\" --stop"
echo "============================================================"

if [[ "$NO_LAUNCH" -eq 0 ]]; then
  echo "Launching Слушай..."
  open "$APP_BUNDLE"
fi
