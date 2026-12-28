#!/usr/bin/env bash
set -euo pipefail

# Build a self-contained macOS .app bundle and compressed .dmg installer for Слушай (Slushay).
# Usage:
#   ./packaging/macos/build_macos.sh --variant Full --version 1.1.0 --arch arm64

VARIANT="Full"
VERSION="0.1.0"
ARCH_LABEL=""
SKIP_FRONTEND=0
SKIP_SMOKE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --variant) VARIANT="$2"; shift 2 ;;
    --version) VERSION="$2"; shift 2 ;;
    --arch) ARCH_LABEL="$2"; shift 2 ;;
    --skip-frontend-build) SKIP_FRONTEND=1; shift ;;
    --skip-smoke-test) SKIP_SMOKE=1; shift ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done

if [[ "$VARIANT" != "Full" && "$VARIANT" != "Lite" ]]; then
  echo "Error: --variant must be Full or Lite (got: $VARIANT)" >&2
  exit 1
fi

HOST_ARCH="$(uname -m)"
if [[ -z "$ARCH_LABEL" ]]; then
  if [[ "$HOST_ARCH" == "arm64" ]]; then
    ARCH_LABEL="arm64"
  else
    ARCH_LABEL="x64"
  fi
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
BUILD_ROOT="$SCRIPT_DIR/build"
DIST_ROOT="$SCRIPT_DIR/dist"
STAGE_DIR="$BUILD_ROOT/stage-${ARCH_LABEL}-${VARIANT}"
APP_NAME="Слушай.app"
APP_BUNDLE="$STAGE_DIR/$APP_NAME"
APP_CONTENTS="$APP_BUNDLE/Contents"
APP_MACOS="$APP_CONTENTS/MacOS"
APP_RES="$APP_CONTENTS/Resources"
APP_ROOT="$APP_RES/app"

mkdir -p "$BUILD_ROOT" "$DIST_ROOT"

echo "============================================================"
echo "[macOS Build] Slushay v${VERSION} (${ARCH_LABEL}, ${VARIANT})"
echo "============================================================"

# 1. Build frontend production bundle
if [[ "$SKIP_FRONTEND" -eq 0 || ! -f "$REPO_ROOT/frontend/dist/index.html" ]]; then
  echo "[macOS Build] Building frontend/dist..."
  (
    cd "$REPO_ROOT/frontend"
    if [[ ! -d node_modules ]]; then
      npm ci
    fi
    npm run build
  )
fi

# 2. Ensure standalone relocatable macOS Python 3.12 via uv
echo "[macOS Build] Ensuring standalone relocatable Python 3.12 via uv..."
uv python install 3.12
STANDALONE_PY_BIN="$(uv python find --managed-python 3.12)"
STANDALONE_PY_DIR="$(cd "$(dirname "$STANDALONE_PY_BIN")/.." && pwd)"
echo "[macOS Build] Standalone Python dir: $STANDALONE_PY_DIR"

# 3. Clean & create .app skeleton
rm -rf "$STAGE_DIR"
mkdir -p "$APP_MACOS" "$APP_RES" "$APP_ROOT/backend/scripts" "$APP_ROOT/frontend" "$APP_ROOT/launcher" "$APP_ROOT/data"

# 4. Write Info.plist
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
  <string>${VERSION}</string>
  <key>CFBundleVersion</key>
  <string>${VERSION}</string>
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

# 5. Compile native Swift Menu Bar executable
echo "[macOS Build] Compiling native Swift Menu Bar host..."
swiftc -O -framework Cocoa "$SCRIPT_DIR/SlushayMenuBar.swift" -o "$APP_MACOS/Slushay"
chmod +x "$APP_MACOS/Slushay"

# 6. Build macOS AppIcon.icns from slushay-512.png
echo "[macOS Build] Generating AppIcon.icns..."
ICONSET_DIR="$BUILD_ROOT/AppIcon.iconset"
rm -rf "$ICONSET_DIR"
mkdir -p "$ICONSET_DIR"
SRC_ICON="$REPO_ROOT/frontend/public/slushay-512.png"
for sz in 16 32 128 256 512; do
  sips -z "$sz" "$sz" "$SRC_ICON" --out "$ICONSET_DIR/icon_${sz}x${sz}.png" >/dev/null
  sz2=$((sz * 2))
  if [[ "$sz2" -le 512 ]]; then
    sips -z "$sz2" "$sz2" "$SRC_ICON" --out "$ICONSET_DIR/icon_${sz}x${sz}@2x.png" >/dev/null
  else
    cp "$SRC_ICON" "$ICONSET_DIR/icon_${sz}x${sz}@2x.png"
  fi
done
iconutil -c icns "$ICONSET_DIR" -o "$APP_RES/AppIcon.icns"
rm -rf "$ICONSET_DIR"

# 7. Copy standalone Python runtime preserving symlinks, trim unused stdlib
echo "[macOS Build] Staging standalone Python 3.12 runtime..."
cp -a "$STANDALONE_PY_DIR" "$APP_ROOT/python"
rm -rf \
  "$APP_ROOT/python/include" \
  "$APP_ROOT/python/share" \
  "$APP_ROOT/python/lib/tcl"* \
  "$APP_ROOT/python/lib/tk"* \
  "$APP_ROOT/python/lib/python3.12/tkinter" \
  "$APP_ROOT/python/lib/python3.12/idlelib" \
  "$APP_ROOT/python/lib/python3.12/test" \
  "$APP_ROOT/python/lib/python3.12/turtledemo" \
  "$APP_ROOT/python/lib/python3.12/ensurepip" \
  "$APP_ROOT/python/lib/python3.12/lib2to3" \
  "$APP_ROOT/python/lib/python3.12/EXTERNALLY-MANAGED"

STAGE_PY="$APP_ROOT/python/bin/python3"

# 8. Install Python dependencies from backend/pyproject.toml
REQ_FILE="$BUILD_ROOT/requirements-${ARCH_LABEL}-${VARIANT}.txt"
SKIP_ASR="0"
if [[ "$VARIANT" == "Lite" ]]; then
  SKIP_ASR="1"
fi

"$STAGE_PY" - "$REPO_ROOT/backend/pyproject.toml" "$REQ_FILE" "$SKIP_ASR" <<'PY'
import pathlib, sys, tomllib
pyproject = pathlib.Path(sys.argv[1])
out_req = pathlib.Path(sys.argv[2])
skip_asr = sys.argv[3] == "1"
deps = tomllib.loads(pyproject.read_text("utf-8"))["project"]["dependencies"]
if skip_asr:
    deps = [d for d in deps if not d.lower().startswith("faster-whisper")]
out_req.write_text("\n".join(deps) + "\n", encoding="utf-8")
PY

echo "[macOS Build] Installing Python dependencies (${VARIANT})..."
uv pip install --python "$STAGE_PY" --break-system-packages --no-cache -r "$REQ_FILE"

# Prune caches & non-pymorphy3 test directories
find "$APP_ROOT/python" -type d -name "__pycache__" -prune -exec rm -rf {} +
find "$APP_ROOT/python/lib/python3.12/site-packages" -type d \( -name "tests" -o -name "test" \) ! -path "*pymorphy3*" -prune -exec rm -rf {} +

# 9. Copy backend app, frontend dist, launcher, and licenses
echo "[macOS Build] Copying Slushay application files..."
cp -R "$REPO_ROOT/backend/app" "$APP_ROOT/backend/app"
find "$APP_ROOT/backend/app" -type d -name "__pycache__" -prune -exec rm -rf {} +
cp "$REPO_ROOT/backend/scripts/build_ru_stress_lexicon.py" "$APP_ROOT/backend/scripts/build_ru_stress_lexicon.py"
cp -R "$REPO_ROOT/frontend/dist" "$APP_ROOT/frontend/dist"
cp "$SCRIPT_DIR/slushay_server.py" "$APP_ROOT/launcher/slushay_server.py"
for doc in LICENSE COMMERCIAL_LICENSE.md THIRD_PARTY_LICENSES.md README.md README.zh-CN.md; do
  if [[ -f "$REPO_ROOT/$doc" ]]; then
    cp "$REPO_ROOT/$doc" "$APP_ROOT/$doc"
  fi
done

cat > "$APP_ROOT/build_meta.json" <<EOF
{
  "version": "${VERSION}",
  "install_mode": "macos_app",
  "variant": "${VARIANT}"
}
EOF

# 10. Variant-specific lexicons or marker
if [[ "$VARIANT" == "Full" ]]; then
  if [[ ! -f "$REPO_ROOT/data/ru_stress_lexicon.db" || ! -f "$REPO_ROOT/data/ru_gloss_lexicon.db" ]]; then
    echo "[macOS Build] Compiling offline Russian stress & gloss lexicons (OpenRussian CC BY-SA 4.0)..."
    mkdir -p "$REPO_ROOT/data"
    "$STAGE_PY" "$REPO_ROOT/backend/scripts/build_ru_stress_lexicon.py"
  fi
  cp "$REPO_ROOT/data/ru_stress_lexicon.db" "$APP_ROOT/data/ru_stress_lexicon.db"
  cp "$REPO_ROOT/data/ru_gloss_lexicon.db" "$APP_ROOT/data/ru_gloss_lexicon.db"
  if [[ -d "$REPO_ROOT/data/dicts" ]]; then
    mkdir -p "$APP_ROOT/data/dicts"
    shopt -s nullglob
    dict_dbs=("$REPO_ROOT/data/dicts/"*.db)
    shopt -u nullglob
    if [[ ${#dict_dbs[@]} -gt 0 ]]; then
      cp "${dict_dbs[@]}" "$APP_ROOT/data/dicts/"
      echo "[macOS Build] Bundled offline dict packs: ${dict_dbs[*]##*/}"
    fi
  fi
else
  echo "Lite variant: local faster-whisper disabled by default" > "$APP_ROOT/lite.marker"
fi

# 11. Code signing (ad-hoc by default; Developer ID when APPLE_SIGN_IDENTITY is provided)
SIGN_ID="${APPLE_SIGN_IDENTITY:--}"
SIGN_ARGS=(--force --sign "$SIGN_ID")
if [[ "$SIGN_ID" != "-" ]]; then
  SIGN_ARGS+=(--options runtime --timestamp)
fi

echo "[macOS Build] Signing Mach-O binaries bottom-up (identity: $SIGN_ID)..."
chmod -R u+w "$APP_ROOT/python"
while IFS= read -r -d '' bin; do
  codesign "${SIGN_ARGS[@]}" "$bin"
done < <(find "$APP_ROOT/python" -type f \( -name "*.dylib" -o -name "*.so" \) -print0)

for pybin in "$APP_ROOT/python/bin/python3.12" "$APP_ROOT/python/bin/python3"; do
  if [[ -f "$pybin" && ! -L "$pybin" ]]; then
    codesign "${SIGN_ARGS[@]}" "$pybin"
  fi
done

codesign "${SIGN_ARGS[@]}" "$APP_MACOS/Slushay"
codesign "${SIGN_ARGS[@]}" "$APP_BUNDLE"
codesign --verify --verbose=2 "$APP_BUNDLE"

# 12. Run comprehensive isolated E2E smoke test (backend + real Swift host)
if [[ "$SKIP_SMOKE" -eq 0 ]]; then
  echo "[macOS Build] Running comprehensive macOS E2E smoke test..."
  PYTHONUTF8=1 "$STAGE_PY" "$SCRIPT_DIR/smoke_test_macos.py" --app-bundle "$APP_BUNDLE" --variant "$VARIANT"
fi

# 13. Package compressed .dmg with Applications drag-link + Gatekeeper quick-start ReadMe
DMG_STAGE="$BUILD_ROOT/dmg-${ARCH_LABEL}-${VARIANT}"
rm -rf "$DMG_STAGE"
mkdir -p "$DMG_STAGE"
cp -a "$APP_BUNDLE" "$DMG_STAGE/$APP_NAME"
ln -s /Applications "$DMG_STAGE/Applications"
cp "$SCRIPT_DIR/DMG_README.txt" "$DMG_STAGE/首次打开说明-ReadMe.txt"

DMG_NAME="Slushay-${VERSION}-macOS-${ARCH_LABEL}-${VARIANT}.dmg"
DMG_PATH="$DIST_ROOT/$DMG_NAME"
rm -f "$DMG_PATH"

echo "[macOS Build] Creating compressed DMG: $DMG_NAME..."
hdiutil create \
  -volname "Слушай (Slushay) ${VERSION}" \
  -srcfolder "$DMG_STAGE" \
  -ov \
  -format UDZO \
  -imagekey zlib-level=9 \
  "$DMG_PATH"

if [[ "$SIGN_ID" != "-" ]]; then
  codesign --force --sign "$SIGN_ID" --timestamp "$DMG_PATH"

  # Optional Apple Notarization + Stapling when Developer ID signing & notary credentials are configured
  if [[ -n "${APPLE_NOTARY_PROFILE:-}" ]]; then
    echo "[macOS Build] Submitting DMG for Apple Notarization (keychain profile)..."
    xcrun notarytool submit "$DMG_PATH" --keychain-profile "$APPLE_NOTARY_PROFILE" --wait
    xcrun stapler staple "$DMG_PATH"
    xcrun stapler validate "$DMG_PATH"
  elif [[ -n "${APPLE_ID:-}" && -n "${APPLE_APP_PASSWORD:-}" && -n "${APPLE_TEAM_ID:-}" ]]; then
    echo "[macOS Build] Submitting DMG for Apple Notarization (Apple ID)..."
    xcrun notarytool submit "$DMG_PATH" \
      --apple-id "$APPLE_ID" \
      --password "$APPLE_APP_PASSWORD" \
      --team-id "$APPLE_TEAM_ID" \
      --wait
    xcrun stapler staple "$DMG_PATH"
    xcrun stapler validate "$DMG_PATH"
  elif [[ -n "${APPLE_API_KEY_PATH:-}" && -n "${APPLE_API_KEY_ID:-}" && -n "${APPLE_API_ISSUER_ID:-}" ]]; then
    echo "[macOS Build] Submitting DMG for Apple Notarization (App Store Connect API key)..."
    xcrun notarytool submit "$DMG_PATH" \
      --key "$APPLE_API_KEY_PATH" \
      --key-id "$APPLE_API_KEY_ID" \
      --issuer "$APPLE_API_ISSUER_ID" \
      --wait
    xcrun stapler staple "$DMG_PATH"
    xcrun stapler validate "$DMG_PATH"
  else
    echo "[macOS Build] Developer ID signed (skipping notarization: no APPLE_NOTARY_* credentials configured)."
  fi
fi

SHASUM_LINE="$(shasum -a 256 "$DMG_PATH" | awk -v name="$DMG_NAME" '{print $1 "  " name}')"
echo "$SHASUM_LINE" > "$DIST_ROOT/${DMG_NAME}.sha256"
SIZE_MB="$(awk -v b="$(stat -f%z "$DMG_PATH")" 'BEGIN{printf "%.1f", b/1048576}')"
echo "[macOS Build] SUCCESS: $DMG_NAME (${SIZE_MB} MB)"
echo "[macOS Build] SHA256: $SHASUM_LINE"
