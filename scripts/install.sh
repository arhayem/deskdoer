#!/bin/bash
# Install Deskdoer for this user. Run it again after downloading a new version; settings and permissions stay.
#
#   scripts/install.sh                 install and open
#   scripts/install.sh --login-item    also open it every time you log in
#   scripts/install.sh --no-open       install without opening it
#   scripts/install.sh --dev           run straight from this folder, for working on the code
#
# The program goes to ~/Library/Application Support/deskdoer/runtime and the app to ~/Applications, so you can move
# or delete this folder afterwards (except with --dev).
set -euo pipefail
NAME="Deskdoer"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
APP="$HOME/Applications/Deskdoer.app"
SUPPORT="$HOME/Library/Application Support/deskdoer"
RUNTIME="$SUPPORT/runtime"
SIGN_ID="${SIGN_ID:--}"  # a code-signing certificate's name; "-" signs without one
LOGIN=0 OPEN=1 DEV=0
for a in "$@"; do
  case "$a" in
    --login-item) LOGIN=1 ;;
    --no-open) OPEN=0 ;;
    --dev) DEV=1 ;;
    -h|--help) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $a (see --help)"; exit 2 ;;
  esac
done

# --- what it needs, all checked before anything is changed
missing=0
need() { missing=1; printf '\n• %s\n  %s\n' "$1" "$2"; }
macos="$(sw_vers -productVersion)"
[ "${macos%%.*}" -ge 14 ] || need "macOS 14 or later" "This Mac has macOS $macos. Update it in System Settings → General → Software Update."
xcrun --find clang >/dev/null 2>&1 || need "Apple's Command Line Tools, to build the small app that holds the permissions" "Run: xcode-select --install"
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$HOME/.cargo/bin"
command -v uv >/dev/null || need "uv, which downloads the right Python and the libraries $NAME uses" "Run: brew install uv   or see https://docs.astral.sh/uv/getting-started/installation/"
if [ "$missing" = 1 ]; then
  printf '\n%s needs the above first. Nothing was changed. Run this script again afterwards.\n' "$NAME"
  exit 1
fi

# --- the program, built next to the old one and swapped in only once it works
works() {  # starts the server for a moment on a free port, with throwaway settings
  local dir; dir="$(mktemp -d)"
  DESKDOER_CHECK=1 DESKDOER_CONFIG="$dir/config.json" "$1" -m deskdoer.menubar || { echo "The new copy didn't start, so nothing was changed."; exit 1; }
  rm -rf "$dir"
}
if [ "$DEV" = 1 ]; then
  (cd "$REPO" && uv sync --quiet)
  PY="$REPO/.venv/bin/python"
  works "$PY"
else
  PY="$RUNTIME/bin/python"
  NEW="$SUPPORT/runtime.new"
  mkdir -p "$SUPPORT"
  rm -rf "$NEW"
  trap 'rm -rf "$NEW"' EXIT
  echo "Getting Python and the libraries (a few minutes the first time)"
  uv venv --quiet --no-project --managed-python --python "$(tr -d '[:space:]' < "$REPO/.python-version" 2>/dev/null || echo 3.13)" --relocatable "$NEW"
  (cd "$REPO" && uv export --quiet --frozen --no-dev --no-emit-project -o "$NEW/requirements.txt" >/dev/null)
  uv pip install --quiet --python "$NEW/bin/python" --require-hashes -r "$NEW/requirements.txt"
  uv pip install --quiet --python "$NEW/bin/python" --no-deps "$REPO"
  (cd / && works "$NEW/bin/python")
fi

# --- close a running copy from this same place
if pkill -TERM -U "$(id -u)" -f "^$APP/Contents/MacOS/deskdoer"; then
  for _ in $(seq 40); do pgrep -U "$(id -u)" -f "^$APP/Contents/MacOS/deskdoer" >/dev/null || break; sleep 0.25; done
fi
if [ "$DEV" = 0 ]; then
  rm -rf "$SUPPORT/runtime.old"
  [ ! -d "$RUNTIME" ] || mv "$RUNTIME" "$SUPPORT/runtime.old"
  mv "$NEW" "$RUNTIME"
  rm -rf "$SUPPORT/runtime.old"
fi

# --- the app. macOS ties permissions to its signature, so it is rebuilt only when something in it changes. That is also
#     why its own version stays at 1: About shows the real one.
plist() {
  local cal="AI apps you connect to $NAME can read and add events when you ask them to."
  local rem="AI apps you connect to $NAME can read and add reminders when you ask them to."
  cat <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>$NAME</string>
  <key>CFBundleDisplayName</key><string>$NAME</string>
  <key>CFBundleIdentifier</key><string>local.deskdoer</string>
  <key>CFBundleExecutable</key><string>deskdoer</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>CFBundleShortVersionString</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>LSUIElement</key><true/>
  <key>NSCalendarsFullAccessUsageDescription</key><string>$cal</string>
  <key>NSCalendarsUsageDescription</key><string>$cal</string>
  <key>NSRemindersFullAccessUsageDescription</key><string>$rem</string>
  <key>NSRemindersUsageDescription</key><string>$rem</string>
  <key>NSContactsUsageDescription</key><string>AI apps you connect to $NAME can look up your contacts when you ask them to.</string>
  <key>NSAppleEventsUsageDescription</key><string>AI apps you connect to $NAME can use Notes, Messages, Music and Finder when you ask them to.</string>
</dict></plist>
PLIST
}
id="$( (plist; cat "$REPO/app/launcher.c" "$REPO/app/AppIcon.icns"; echo "$PY $SIGN_ID") | shasum -a 256 | cut -d' ' -f1)"
if [ "$(cat "$APP/Contents/Resources/build-id" 2>/dev/null || true)" != "$id" ]; then
  [ ! -d "$APP" ] || echo "The app itself changed, so macOS may ask for its permissions again."
  mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
  cp "$REPO/app/AppIcon.icns" "$APP/Contents/Resources/AppIcon.icns"
  plist > "$APP/Contents/Info.plist"
  xcrun clang -O2 -Wall -DDESKDOER_PYTHON="\"$PY\"" -o "$APP/Contents/MacOS/deskdoer" "$REPO/app/launcher.c"
  echo "$id" > "$APP/Contents/Resources/build-id"
  codesign --force --sign "$SIGN_ID" "$APP" 2>/dev/null
  touch "$APP"  # refreshes Finder's icon
fi

if [ "$LOGIN" = 1 ]; then
  "$PY" -c 'from deskdoer import menubar as m; m.AGENT.parent.mkdir(parents=True, exist_ok=True); m.AGENT.write_text(m.login_item(m.app_path()))'
fi
echo "$NAME is installed in ~/Applications."
if [ "$OPEN" = 1 ]; then
  open "$APP"
  echo "Look for its icon in the menu bar. The first time, it opens by itself with three short steps."
fi
