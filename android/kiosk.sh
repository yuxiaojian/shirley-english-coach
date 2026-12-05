#!/usr/bin/env bash
# Build, install and provision the Shirley kiosk shell. See wiki/android.md.
#   ./kiosk.sh build      build the debug APK (test-only)
#   ./kiosk.sh install    adb install -t -r the APK
#   ./kiosk.sh setup      send the one-time setup link (device token) and the parent PIN to the app
#   ./kiosk.sh local      point the app at http://localhost:8000 over adb reverse (testing)
#   ./kiosk.sh owner      make the app the device owner (phone must have no accounts)
#   ./kiosk.sh remove     USB backstop: remove the device owner with dpm remove-active-admin
#   ./kiosk.sh status     show device owner, lock task and the app's permissions
# Nothing secret is printed: the token goes straight from heroku into the adb intent.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
PKG=app.shirley.coach
ADMIN="$PKG/.AdminReceiver"
APK="$HERE/app/build/outputs/apk/debug/app-debug.apk"

if [ -z "${JAVA_HOME:-}" ] && command -v brew >/dev/null && [ -d "$(brew --prefix openjdk@21 2>/dev/null)" ]; then
  export JAVA_HOME="$(brew --prefix openjdk@21)/libexec/openjdk.jdk/Contents/Home"
fi
export ANDROID_HOME="${ANDROID_HOME:-/opt/homebrew/share/android-commandlinetools}"

need_adb() { command -v adb >/dev/null || { echo "adb not found (brew install --cask android-platform-tools)"; exit 1; }; }

heroku_app() {
  local env="$ROOT/private/deploy.env"
  if [ -z "${HEROKU_APP:-}" ] && [ -f "$env" ]; then
    HEROKU_APP="$(sed -n 's/^HEROKU_APP=//p' "$env" | tail -1)"
  fi
  echo "${HEROKU_APP:?Set HEROKU_APP (or put HEROKU_APP=<your-app> in private/deploy.env)}"
}

# Quote a value for the device's shell (am runs under sh on the phone).
squote() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }

case "${1:-}" in
  build)
    cd "$HERE" && ./gradlew assembleDebug
    echo "APK: $APK"
    ;;
  install)
    need_adb
    [ -f "$APK" ] || (cd "$HERE" && ./gradlew assembleDebug)
    adb install -t -r "$APK"
    ;;
  setup)
    need_adb
    command -v heroku >/dev/null || { echo "heroku CLI not found"; exit 1; }
    APP="$(heroku_app)"
    URL="$(heroku apps:info -a "$APP" --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["app"]["web_url"].rstrip("/"))')"
    TOKEN="$(heroku config:get -a "$APP" SHIRLEY_DEVICE_TOKEN)"
    [ -n "$TOKEN" ] || { echo "SHIRLEY_DEVICE_TOKEN is not set on $APP"; exit 1; }
    read -r -s -p "New parent PIN (4-12 digits, Enter to keep the current one): " PIN; echo
    if [ -n "$PIN" ]; then
      read -r -s -p "Again: " PIN2; echo
      [ "$PIN" = "$PIN2" ] || { echo "PINs differ"; exit 1; }
      [[ "$PIN" =~ ^[0-9]{4,12}$ ]] || { echo "Use 4 to 12 digits"; exit 1; }
    fi
    ARGS="--es base_url $(squote "$URL") --es setup_url $(squote "$URL/?t=$TOKEN")"
    [ -n "$PIN" ] && ARGS="$ARGS --es parent_pin $(squote "$PIN")"
    # Through stdin, not as an argument: adbd logs shell command lines to logcat, and argv shows in `ps`.
    printf 'am start -n %s/.SetupActivity %s >/dev/null\nexit\n' "$PKG" "$ARGS" | adb shell >/dev/null
    unset TOKEN PIN PIN2 ARGS
    echo "Setup sent to the app ($APP)."
    ;;
  local)
    need_adb
    adb reverse tcp:8000 tcp:8000
    adb shell am start -n "$PKG/.SetupActivity" --es base_url "http://localhost:8000" >/dev/null
    echo "App now loads http://localhost:8000 (run: cd server && python3 server.py). Undo: ./kiosk.sh setup"
    ;;
  owner)
    need_adb
    echo "Accounts on the phone (must be none):"
    adb shell dumpsys account 2>/dev/null | grep -E "Accounts:" || true
    adb shell dpm set-device-owner "$ADMIN"
    adb shell am start -n "$PKG/.MainActivity" >/dev/null
    echo "Device owner set; the app starts kiosk mode on launch."
    ;;
  remove)
    need_adb
    adb shell am force-stop "$PKG" || true
    adb shell dpm remove-active-admin "$ADMIN"
    echo "Device owner removed. Uninstall with: adb uninstall $PKG"
    ;;
  status)
    need_adb
    echo "== device owner";  adb shell dpm list-owners 2>/dev/null || adb shell dumpsys device_policy | grep -iE "device owner|admin=" | head -5
    echo "== lock task";     adb shell dumpsys activity activities | grep -iE "mLockTaskModeState|lockTaskMode" | head -3 || true
    echo "== installed";     adb shell pm list packages "$PKG" | grep -q "$PKG" && adb shell dumpsys package "$PKG" | grep -E "versionName|RECORD_AUDIO" | head -4 || echo "not installed"
    echo "== home";          adb shell cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME | tail -1
    ;;
  *)
    sed -n '2,10p' "$0" | sed 's/^# //'
    exit 1
    ;;
esac
