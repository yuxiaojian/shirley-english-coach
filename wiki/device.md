# Device

## Choice: refurbished Pixel 8a (unlocked)

- **Why:** good microphones (they matter more than the chip, since the AI runs in the cloud), long update
  support, and kiosk mode works on stock Android without root. (The bootloader turned out to be carrier-locked on
  the unit received; see below.)
- **Bought (2026-11-24):** a refurbished ("Excellent" grade) Pixel 8a, 128 GB, with a 90-day refund/replacement
  window, for roughly $230.
- **Not chosen:**
  - Renewed Premium (about $386, 365-day returns, battery over 90%): too much for a test device.
  - Moto G 2025 (about $120–170): fine for the kids' flavor; weaker microphones.
  - Unihertz Titan 2 Elite ($489.99, physical keyboard): only if she wants real keys.
  - Titan Slim: Android 11, too old.
  - Samsung: bootloader unlocking was removed.
  - Google Home Mini: no way to run custom code on it since Conversational Actions shut down (2023-06-13). Usable
    only as a Bluetooth or Cast speaker.

## Arrival checks (within the return window)

Run `./phone.sh check`, plus:

- [ ] The setup screen doesn't ask for a previous owner's Google account
- [ ] Settings → Battery → Battery health is 80% or higher
- [ ] A test voice recording sounds clean
- [ ] It's carrier-unlocked (reviews of this listing mention some units arriving locked to Verizon). A SIM isn't
      needed, but a locked unit is a sign to swap it.

To return it: remove all accounts and security locks, factory reset, keep the box and accessories.

### Unit received (2026-11-27): kept, but carrier-locked

Arrived early, within the 90-day return window.

- [x] Model and software: Google Pixel 8a, stock. Verified boot is green and the bootloader is locked, so it
      hasn't been modified.
- [x] No accounts signed in, and there was no previous owner's account lock.
- [x] Battery: learned capacity 4442 mAh, the same as its rated capacity, and a cycle count of 1. Looks new or
      replaced. Status good, 36 °C.
- [ ] Battery health % in Settings: not yet confirmed.
- [ ] Test voice recording: not yet done.
- [x] **Carrier lock: Verizon-locked (probably).** OEM unlocking is greyed out while online, and Verizon apps are
      present. The bootloader can't be unlocked, which doesn't matter for this project. Kiosk mode via device
      owner and ADB installs work on a locked phone. **Kept anyway** (see `decisions.md`, 2026-11-27).
- [ ] Software is old: Android 14, security patch 2024-09-05 (AP2A.240905.003.C1). Run System → Software update
      until it's current, before kiosk setup.
- Connects at USB 2.0 speed (480 Mb/s) with the current cable. Fine for `adb`.

## Testing the POC on the phone (Phase 1b)

The mic only works on `localhost` or HTTPS, so the phone reaches the laptop over USB:

1. Finish setup (Wi-Fi only; skipping the Google account is fine).
2. Settings → About phone → tap **Build number** 7×, then Developer options → **USB debugging** on.
3. Plug in and tap **Allow** on the USB debugging prompt.
4. `python3 server.py`, then `./phone.sh`. This installs `adb` if needed, runs the checks, sets up
   `adb reverse tcp:8000 tcp:8000`, grants Chrome the mic, keeps the screen on while plugged in, and opens
   `http://localhost:8000`.

## Kiosk mode (Phase 4)

A stock Pixel with no root: the app becomes the device owner, and Android locks the phone to it.

1. Factory reset, set up with Wi-Fi only, **add no Google account** (Android refuses a device owner while any
   account exists).
2. Turn on USB debugging. Then `adb install coach.apk` and
   `adb shell dpm set-device-owner <package>/.CoachAdminReceiver`.
3. On first launch the app configures itself:
   - sets itself as the default home app and starts lock task mode
   - allowlists only its own package
   - hides the status bar and disables the lock screen
   - schedules system updates for 2–4 a.m.
4. Turn off USB debugging once it's stable. Exit for maintenance is a hidden gesture plus the parent PIN.
5. **Updates:** the app checks the backend nightly and installs new APKs itself via PackageInstaller (allowed for
   the device owner). Installs over ADB and by the device owner are exempt from Android's 2026
   developer-verification rules for sideloaded apps.
