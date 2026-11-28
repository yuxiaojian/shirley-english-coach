#!/usr/bin/env bash
# Connect an Android phone (Pixel 8a) to the Shirley POC over USB.
#
#   ./phone.sh          check the phone, connect it, open Shirley in Chrome on the phone
#   ./phone.sh check    only print the arrival checks (model, Android, battery, locks)
#
# Before running: on the phone, turn on Developer options > USB debugging, plug in the cable,
# and tap "Allow" on the USB debugging prompt. Start the server first: python3 server.py
set -euo pipefail

PORT="${PORT:-8000}"
cd "$(dirname "$0")"

say()  { printf '\n\033[1m%s\033[0m\n' "$*"; }
ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; }
warn() { printf '  \033[33m!\033[0m %s\n' "$*"; }
fail() { printf '  \033[31m✗\033[0m %s\n' "$*"; exit 1; }

# 1. adb
say "1. Android tools"
if ! command -v adb >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    warn "adb not found; installing with Homebrew (one time)…"
    brew install --cask android-platform-tools
  else
    fail "adb not found. Install Homebrew (https://brew.sh) or Android platform-tools, then re-run."
  fi
fi
ok "adb $(adb version 2>/dev/null | awk 'NR==1 {print $NF}')"

# 2. phone connected and authorized
say "2. Phone"
adb start-server >/dev/null 2>&1 || true
state="$(adb get-state 2>/dev/null || true)"
if [ "$state" != "device" ]; then
  if adb devices | grep -q unauthorized; then
    fail "Phone found but not authorized. Unlock it and tap \"Allow\" on the USB debugging prompt, then re-run."
  fi
  fail "No phone found. Check the cable, and that Developer options > USB debugging is on."
fi
prop() { adb shell getprop "$1" 2>/dev/null | tr -d '\r'; }
ok "$(prop ro.product.manufacturer) $(prop ro.product.model), Android $(prop ro.build.version.release), security patch $(prop ro.build.version.security_patch)"

# 3. arrival checks
say "3. Arrival checks"
batt="$(adb shell dumpsys battery 2>/dev/null | tr -d '\r')"
level="$(printf '%s\n' "$batt" | awk -F': ' '/^ *level:/ {print $2; exit}')"
health="$(printf '%s\n' "$batt" | awk -F': ' '/^ *health:/ {print $2; exit}')"
case "$health" in 2) health_txt="good";; 3) health_txt="overheat";; 4) health_txt="dead";; 5) health_txt="over-voltage";; 7) health_txt="cold";; *) health_txt="unknown ($health)";; esac
ok "Battery charge ${level:-?}%, status: $health_txt"
warn "Battery health (capacity %): check Settings > Battery > Battery health on the phone; return it if under 80%."
accounts="$(adb shell dumpsys account 2>/dev/null | tr -d '\r' | awk '/Accounts:/ {print $2; exit}')"
if [ "${accounts:-0}" = "0" ]; then ok "No accounts signed in (a fresh setup)"; else warn "$accounts account(s) signed in"; fi
oem="$(prop sys.oem_unlock_allowed)"
if [ "$oem" = "1" ]; then ok "OEM unlocking is allowed (bootloader can be unlocked if ever needed)"
else warn "OEM unlocking is off or unavailable (Developer options > OEM unlocking). Not needed for this project."; fi
sim="$(prop gsm.sim.state)"
[ -n "$sim" ] && ok "SIM state: $sim (a SIM isn't needed; Wi-Fi is enough)"

[ "${1:-}" = "check" ] && { say "Done."; exit 0; }

# 4. server running on the laptop?
say "4. Shirley server"
if curl -fsS "http://localhost:$PORT/api/config" >/dev/null 2>&1; then
  ok "Server is running on port $PORT"
else
  fail "Server isn't running. In another terminal: python3 server.py   (then re-run ./phone.sh)"
fi

# 5. phone reaches the laptop as its own localhost (the mic only works on https or localhost)
say "5. Connect phone to laptop"
adb reverse "tcp:$PORT" "tcp:$PORT" >/dev/null
ok "Phone's localhost:$PORT now goes to this laptop over USB"
if adb shell pm grant com.android.chrome android.permission.RECORD_AUDIO >/dev/null 2>&1; then
  ok "Chrome may use the microphone"
else
  warn "Couldn't pre-grant the mic to Chrome; tap Allow when Chrome asks."
fi
adb shell svc power stayon usb >/dev/null 2>&1 && ok "Screen stays on while plugged in" || true

# 6. open Shirley on the phone
say "6. Open Shirley"
adb shell am start -a android.intent.action.VIEW -d "http://localhost:$PORT" -p com.android.chrome >/dev/null 2>&1 \
  || adb shell am start -a android.intent.action.VIEW -d "http://localhost:$PORT" >/dev/null
ok "Opened http://localhost:$PORT in Chrome on the phone. Tap Allow for the microphone the first time."
echo
echo "  If you unplug the cable, plug it back in and run ./phone.sh again."
