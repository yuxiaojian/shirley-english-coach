# Android kiosk shell

A thin Kotlin app (`android/`, package `app.shirley.coach`, label "Shirley") around a full-screen WebView. The UI is
still `app/index.html`, loaded from the hosted server, so web changes ship with `deploy.sh` and need no new APK.
The shell only does what a page can't: the mic permission, keep-screen-on, kiosk mode (device owner + lock task),
the parent-only exit and removal, and saving a backup file. No AndroidX, no Compose, no third-party libraries.

Built and checked 2026-11-29 (see "Status" below). Requirement 3 in `plan.md` (fully reversible) drives most of it.

## Files

| File | What |
| --- | --- |
| `android/app/src/main/kotlin/app/shirley/coach/MainActivity.kt` | The WebView, origin lock, mic grant, file chooser, Back, full screen, the hidden parent gesture and dialogs |
| `.../Kiosk.kt` | Device-owner calls: `enter`, `leave`, `remove`, mic self-grant, the picker allowlist |
| `.../AdminReceiver.kt` | The `DeviceAdminReceiver` (`.AdminReceiver`) that becomes the device owner |
| `.../SetupActivity.kt` | adb-only setup: `base_url`, `setup_url`, `parent_pin` |
| `.../ShellBridge.kt` | `window.ShirleyShell` (the contract below) |
| `.../Prefs.kt` | Base URL, the PIN as a salted PBKDF2 hash, the kiosk-wanted flag |
| `android/app/src/main/AndroidManifest.xml` | `testOnly="true"`, permissions, the disabled HOME alias, the DUMP-guarded setup activity |
| `android/kiosk.sh` | `build`, `install`, `setup`, `local`, `owner`, `remove`, `status` |

## Build

- Toolchain (macOS, Homebrew): JDK 21 (`openjdk@21`), Android command-line tools at
  `/opt/homebrew/share/android-commandlinetools` (platform `android-37.0`, build-tools `37.0.0`), Gradle 9.9.3 via
  the wrapper in `android/`.
- **Android Gradle Plugin 9.5.3** (the latest stable on Google Maven, 2026-11-29). AGP 9 has Kotlin built in
  (it bundles Kotlin 2.2.10); no separate Kotlin plugin. compileSdk/targetSdk 37, minSdk 29, Java 17 bytecode.
- `./kiosk.sh build` (or `cd android && ./gradlew assembleDebug`). The APK is
  `android/app/build/outputs/apk/debug/app-debug.apk`. `./gradlew lintDebug`: 0 errors.
- **Default base URL:** read at build time from `private/android.properties` (git-ignored), key `shirleyUrl`; without
  that file it is `http://localhost:8000`. The real Heroku URL is never in a tracked file. It can be changed on the
  phone with `--es base_url` (kept in the app's SharedPreferences).
- The debug build is what is installed (it is test-only either way). There's no release signing yet.

## How the shell behaves

- **Origin lock.** Only URLs whose origin (scheme, host, port) equals the base URL's load. Everything else is
  cancelled in `shouldOverrideUrlLoading`: links, `location.href`, `intent:`/`tel:`/`mailto:`. `window.open` is
  refused in `onCreateWindow`, downloads are ignored, and no browser is ever started. Cleartext http is allowed
  only for `localhost`/`127.0.0.1` (network security config). If the server can't be reached, a calm bilingual
  "Can't connect right now" page retries every 15 s.
- **WebView settings:** JavaScript, DOM storage (localStorage) and IndexedDB on; `mediaPlaybackRequiresUserGesture
  = false`; no file or content access; mixed content never; third-party cookies off. Cookies (the HttpOnly device
  cookie) are flushed on every page load and on pause. The user agent ends in `ShirleyShell/<version>`.
- **Mic.** The app asks for `RECORD_AUDIO` (and `MODIFY_AUDIO_SETTINGS`, granted at install). In
  `onPermissionRequest` it grants only `RESOURCE_AUDIO_CAPTURE`, and only if the request's origin equals the base
  origin; camera or anything else is denied. Without the Android permission it asks once with the system dialog.
  As device owner it grants itself `RECORD_AUDIO` with `setPermissionGrantState`, so no dialog shows in lock task.
  getUserMedia and `RTCPeerConnection` (WebRTC to api.openai.com) work in the WebView.
- **Screen:** `FLAG_KEEP_SCREEN_ON` while the activity is shown; system bars hidden (swipe shows them briefly when
  not in kiosk); the page is padded clear of the camera cutout.
- **Back:** does nothing in lock task. Outside kiosk it goes back in the page's history, then to the background.

### `window.ShirleyShell` (contract with `app/index.html`)

Exposed with `addJavascriptInterface`. Every method answers only while the main frame is on the base origin
(otherwise `isShell()`/`isKiosk()` are false and `saveBackup` returns "").

| Method | Returns |
| --- | --- |
| `isShell()` | `true` |
| `isKiosk()` | `true` while lock task is active |
| `saveBackup(filename, text)` | Writes `text` (UTF-8) to the public **Downloads** folder via MediaStore (no storage permission on API 29+) and returns the display path, e.g. `Download/shirley-backup-2026-11-29-1205.json`, or `""` on failure. The name is reduced to `[A-Za-z0-9._-]`, gets `.json` if missing, and MediaStore adds ` (1)` on a clash; the returned path is the real name. |

**Restore:** `<input type=file accept=".json,application/json">` works through `onShowFileChooser`. It opens the
system document picker (`ACTION_OPEN_DOCUMENT`, type `*/*`, because a `.json` in Downloads is often typed
`application/octet-stream`; the page checks the content). In lock task, the picker's package is allowlisted only
while it's open, then the allowlist goes back to the app alone.

The bridge passes the whole backup as one string. Fine for text and a modest number of clips; if backups grow to
tens of MB, switch to chunked writes.

## Install (USB)

```
cd android
./kiosk.sh build
./kiosk.sh install          # adb install -t -r (test-only APKs need -t)
```

Local testing against the laptop server (no device owner needed):

```
cd server && SHIRLEY_MOCK=1 python3 server.py      # or with a key
cd android && ./kiosk.sh local                      # adb reverse tcp:8000 + --es base_url http://localhost:8000
```

## Setup (device token and parent PIN)

Nothing secret is in the APK or the repo. `./kiosk.sh setup`:

1. reads `HEROKU_APP` from `private/deploy.env` (like `server/deploy.sh`),
2. gets the URL from `heroku apps:info --json` (`web_url`) and the token with
   `heroku config:get SHIRLEY_DEVICE_TOKEN`, without printing either,
3. asks for a new parent PIN with `read -s` (4–12 digits, typed twice; Enter keeps the current one),
4. sends `--es base_url <url> --es setup_url <url>/?t=<token> --es parent_pin <pin>` to `.SetupActivity`, through
   `adb shell`'s **stdin**, because adbd logs command-line arguments to logcat and argv shows in `ps`.

The app keeps the base URL, stores the PIN only as a salted PBKDF2-SHA256 hash (120k rounds) in SharedPreferences,
and loads the setup URL once (held in memory only). The server sets the HttpOnly device cookie and redirects to
the plain URL. `setup_url` must be on the base origin, or it is ignored. The app never logs the URL, token or PIN.

`SetupActivity` requires `android.permission.DUMP`: the adb shell has it and no installable app can get it, so only
someone with USB access can repoint the app or change the PIN. It can be run again at any time (rotate the
token, change the PIN).

Never ship a default PIN. With no PIN set, the hidden gesture opens the parent dialog without asking; run
`setup` with a PIN before handing the phone over. The profiles inside the page have no PIN; only leaving kiosk mode
is guarded.

## Provisioning the device owner

Android allows a device owner only on a phone with **no accounts** (and no other users), typically right after a
factory reset.

1. Factory reset. Set up with Wi-Fi only, **add no Google account**. Run System → Software update first.
2. Developer options → USB debugging on; allow the laptop.
3. ```
   cd android
   ./kiosk.sh install
   ./kiosk.sh owner      # adb shell dpm set-device-owner app.shirley.coach/.AdminReceiver, then launches the app
   ./kiosk.sh setup      # device cookie + parent PIN
   ./kiosk.sh status
   ```
4. On launch (every `onResume` while kiosk is wanted) the app, as device owner:
   - `setLockTaskPackages([app.shirley.coach])`, `setLockTaskFeatures(LOCK_TASK_FEATURE_NONE)` (no home, recents,
     notifications, status bar or global actions; the power button still turns the screen off),
   - enables its HOME alias and `addPersistentPreferredActivity` for HOME, so it is the launcher and starts at boot,
   - `setStatusBarDisabled(true)`, `setKeyguardDisabled(true)` (no lock screen, while no screen lock is set),
   - user restrictions `DISALLOW_INSTALL_APPS`, `DISALLOW_ADD_USER`, `DISALLOW_SAFE_BOOT`,
   - grants itself `RECORD_AUDIO`, then `startLockTask()`.
   It never sets `DISALLOW_FACTORY_RESET` (a reset is needed to return the phone) or `DISALLOW_DEBUGGING_FEATURES`
   (adb is the backstop).
5. Keep USB debugging on. It's the removal backstop, and with no app installs allowed and no settings reachable it
   is not a way out for a child.

## Leaving kiosk mode (parent)

Hold the **top-left corner (60 × 60 dp) for 5 seconds**. The touch still reaches the page; moving out of the corner
or a second finger cancels it. A native dialog asks for the parent PIN (number pad; 5 wrong tries lock it for
60 s), then offers:

- **退出锁定模式 · Leave kiosk mode:** `stopLockTask`, clears the persistent HOME preference and disables the HOME
  alias, re-enables the status bar and keyguard, clears the three restrictions, empties the lock-task allowlist.
  The phone works normally; the app stays device owner. Remembered across restarts.
- **进入锁定模式 · Enter kiosk mode:** (shown when not locked) does step 4 again.
- **完全移除锁定 · Remove kiosk completely:** (asks again) does all of "Leave", resets the mic grant state, then
  `clearDeviceOwnerApp()` and removes the admin. Shirley is then a normal app that can be uninstalled.
- **重新加载 · Reload page.**

If the app isn't device owner, the dialog shows only Reload.

## Return checklist

Run this before the phone goes back (and once as a rehearsal in Phase 1: set up kiosk, use it, remove it, reset,
then set it up again).

1. **Back up.** In the page: Settings → Backup. The file goes to `Download/`. Copy it off the phone:
   `adb pull /sdcard/Download/shirley-backup-<date>.json`.
2. **Remove kiosk in the app.** Hold the top-left corner 5 s → PIN → "Remove kiosk completely" → confirm.
   Check: `./kiosk.sh status` shows no device owner; the normal launcher is home again.
3. **Uninstall:** `adb uninstall app.shirley.coach` (or long-press the icon → Uninstall).
4. **Backstop if step 2 or 3 fails** (app broken, PIN lost):
   `./kiosk.sh remove` (`adb shell dpm remove-active-admin app.shirley.coach/.AdminReceiver`; works because the APK
   is test-only), then `adb uninstall app.shirley.coach`. If adb can't reach it either, go to step 5: recovery mode
   is always available.
5. **Factory reset:** Settings → System → Reset options → Erase all data. If the UI is unreachable: power off, hold
   **Power + Volume down** → Recovery mode → "Wipe data/factory reset".
6. **Confirm a clean setup screen:** the phone boots to the "Hi there" welcome screen and setup does **not** ask
   for a previous account ("Verify your account" / FRP). No Google account was ever added, so there should be none.
   Then power off and pack it with the box and accessories (see `device.md`, "Arrival checks").

## Status (2026-11-29)

Verified on the Pixel 8a (Android 17, API 37), **not** as device owner, against `SHIRLEY_MOCK=1 server.py` over
`adb reverse`. The phone's screen was locked, so the checks ran through WebView DevTools and logcat, not by touch:

- builds cleanly (`assembleDebug`, lint 0 errors); `testOnly=true` in the APK; installs with `adb install -t`;
- `SetupActivity` sets `base_url`; the page loads at `http://localhost:8000/` in the WebView (title
  "Shirley · English Coach"); `setup_url` on the base origin loads once, one on another origin is ignored; a
  non-shell caller gets a `SecurityException`; the PIN is stored as salt + hash only;
- `window.ShirleyShell` is present: `isShell()` true, `isKiosk()` false; `saveBackup` wrote a UTF-8 file to
  `Download/` and returned its path; a hostile name (`../../evil name`) became `Download/evil_name.json`;
- blocked: a link click to another site, `location.href` to another site, an `intent:` URL, `window.open`; the page
  stayed on `http://localhost:8000/`;
- mic: without the Android permission, Chromium reports no audio device (the app's request waits for the system
  dialog); with it granted, `getUserMedia({audio})` returns a live track, `getUserMedia({video})` is refused, and
  an `RTCPeerConnection` with the mic track builds an Opus audio offer; the window has `KEEP_SCREEN_ON`;
- setup through stdin leaves nothing in logcat (checked with a canary value).

**Not verified yet:** anything as device owner (lock task, HOME, status bar, keyguard, restrictions, mic
self-grant, Leave/Enter/Remove), the corner gesture and PIN dialog by touch, the system mic dialog by touch, the
file picker for Restore (it needs a visible screen), a live Realtime call to OpenAI, and the hosted setup with the
real token. These are the Phase 1 rehearsal.
