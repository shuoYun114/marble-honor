# Known Issues (Open Bugs)

These sanitized bug reports are ready to be filed directly as GitHub Issues for the `marble` MagicOS 11 DSU port (`r66-marble`).

---

## Issue 1: [Bug][r66] Mobile data unavailable after boot (`defaultDataSubId=-1`, `multi_sim_data_call=null`, no `MarbleData` logs)

### Labels
`bug`, `telephony`, `r66`, `regression`

### Summary
After booting `r66-marble` on `23049RAD8C` (`marble`, kernel `5.10.276`), both SIM cards reach `LOADED` and `areAllSubscriptionsLoaded=true`, yet mobile data cannot be used because `defaultDataSubId` and `activeDataSubId` remain `-1`, and `global:multi_sim_data_call` remains `null`.

### Environment
- Build: `r66-marble` (`ro.build.display.id=AAK-LGRP1-CHN 11.0.0.117(SP3)`)
- On-device SHA-256 verified matching `r66-marble` release for:
  - `/system/bin/marble_refresh_sync.sh`
  - `/system/etc/init/marble_refresh_sync.rc`
  - `/system/lib64/libmarblehook.so`
  - `/system/framework/marblehook/marblehook-core.dex`
  - `/system/framework/marblehook/marblehook-builtin.apk`
  - `/system/framework/marblehook/wallet-compat.apk`
  - `/system/priv-app/MarbleHookSettings/MarbleHookSettings.apk`
  - `/product/overlay/MarblePortAboutR66.apk`
- Dual-SIM config: Slot 0 (`subId=1`, `LOADED`), Slot 1 (`subId=2`, `LOADED`), `switch_dual_card_slots=0`, `user_datacall_sub=null`.
- `mobile_data=1`, `data_roaming=0`, `airplane_mode_on=0`.
- `com.android.shell` holds `MODIFY_PHONE_STATE=granted`, `WRITE_SETTINGS=granted`, `WRITE_SECURE_SETTINGS=granted`.

### Observed Behavior
- `global:multi_sim_data_call=null`
- `global:user_datacall_sub=null`
- `system:switch_dual_card_slots=0`
- `dumpsys isub`:
  - `defaultSubId=1`
  - `defaultDataSubId=-1`
  - `activeDataSubId=-1`
  - `areAllSubscriptionsLoaded=true`
  - `mSimState[0]=LOADED`, `mSimState[1]=LOADED`
- `init.svc.marble_data_restore=stopped`
- **No `MarbleData` log lines** were present in `logcat` (`main`/`system`/`crash`/`events`/`radio`), and no matching `avc:` denial for `marble_data_restore` or `isub` appeared in the captured buffers.
- Note: On the previous `r65-marble` live boot, `defaultDataSubId` did transition `-1 -> 1` and LTE connected normally. The exact reason `marble_data_restore` exited without emitting `MarbleData` logs or setting `multi_sim_data_call` on `r66` has **not yet been root-caused**.

### Expected Behavior
When `multi_sim_data_call` is `null` and the selected primary slot (`switch_dual_card_slots=0`) is `LOADED` with `areAllSubscriptionsLoaded=true`, `marble_data_restore` should request `service call isub 31 i32 <subId>`, confirm `defaultDataSubId=<subId>` and `multi_sim_data_call=<subId>`, and emit `MarbleData` log entries for diagnosis.

### Additional Evidence / Notes
- Feeding the captured `r66` `isub` dump and settings into the script's parsing conditions locally yields:
  `stored=[null] slot=[0] uds=[null] sub=[1] ready=[1] loaded=[1] current=[-1]`
  — all preconditions are met, and `dumpsys isub` has LF line endings with matching indentation (`  Logical SIM slot 0: subId=1`).
- `/system/bin/marble_refresh_sync.sh` has LF line endings, mode `0755`, SELinux label `u:object_r:system_file:s0`.
- Investigation paused per user request; leaving this open for future debugging.

### Investigation Checklist
- Check whether `init` actually executed `marble_data_restore` (or hit a silent `exec`/shell/env failure before reaching `log -t MarbleData`).
- Check if `logcat` ring buffer wrapped early or if `marble_data_restore` exited via `case "$stored" in ...` before logging.
- Verify `service call isub 31 i32 <subId>` behavior when run directly as `u:r:shell:s0` at boot vs after boot.
- Add explicit start/exit diagnostic logging (without sensitive identifiers) in `marble_data_restore`.

---

## Issue 2: [Bug][r66] Double-click power button still opens flashlight instead of Xiaomi Wallet (`syhx_tsm_power_shortcut=1`)

### Labels
`bug`, `wallet`, `input`, `r66`

### Summary
Even with `global:syhx_tsm_power_shortcut=1` and the `r66` `PowerShortcutCompat` hook installed in `wallet-compat.apk`, double-clicking the power button still turns on the flashlight instead of opening Xiaomi Wallet's `com.miui.tsmclient.ui.quick.DoubleClickActivity`.

### Environment
- Build: `r66-marble`
- Settings:
  - `global:syhx_tsm_power_shortcut=1`
  - `global:persist.sys.shortcut.power_double_click=3` (flashlight)
- Pinned TSM APK present at `/system/priv-app/SyhxMiuiTSM/MITSMClient.apk`.
- `system_server` boot log confirms `MarbleHook` ran early:
  `I MarbleHook: Pinned TSM isolated before NFC reconciliation`

### Observed Behavior
Double-clicking the power button logs:
```
I HwPhoneWindowManager: Double click channel: doubleClickPowerBtn, flashlight
```
and toggles the camera torch instead of launching `com.miui.tsmclient/.ui.quick.DoubleClickActivity`.

Also observed on the same boot:
- `/data/system/marblehook` directory does not exist (`No such file or directory`).
- No `SYHX` / `PowerShortcut` / `MarbleHook` error lines for `powerPress` appeared in the captured `logcat` buffer (either the hook was not hit, silently skipped, or fell back before logging).

### Expected Behavior
When `global:syhx_tsm_power_shortcut=1` and the pinned `MITSMClient.apk` passes verification, double-clicking the power button should intercept the double-press before `mDoublePressOnPowerBehavior` (`13`, flashlight) runs and launch Xiaomi Wallet's card-switch screen (keeping lockscreen intact, 1s debounce).

### Additional Evidence / Notes
- In `HwPhoneWindowManager.java`, `mDoublePressOnPowerBehavior=13` invokes `switchFlashLight("doubleClickPowerBtn")`, which logs `Double click channel: doubleClickPowerBtn, flashlight`.
- `PhoneWindowManager.powerPress(long, int, int, boolean)` calls `powerMultiPressAction(displayId, eventTime, interactive, mDoublePressOnPowerBehavior)` when `count == 2 && !hasPowerKeyPolicy(4)`.
- Investigation paused per user request; leaving this open for future debugging.

### Investigation Checklist
- Confirm whether `PowerShortcutCompat.install(param.classLoader)` actually executed inside `system_server` and whether `findAndHookMethod` matched the live `PhoneWindowManager.powerPress` / `getMaxMultiPressPowerCount` overload.
- Check whether `verifyPinnedTsm(context)` returned `true` or threw on the live device.
- Check why `HwPhoneWindowManager` still reached `switchFlashLight("doubleClickPowerBtn")` (verify whether `powerPress` ran at all or if an early/alternative handler intercepted the double-click).
- Confirm whether `/data/system/marblehook/scopes.json` is being synced after `AMS.finishBooting()` (`global:marble_hook_user_modules` was `null` in this capture).

---

## Issue 3: [Bug] Honor Security Service "Find Device" is not working

### Labels
`bug`, `security`

### Summary
The "Find Device" feature under Honor Security Service is currently broken / non-functional on this port.

### Status
Confirmed broken by user testing; detailed live logs for Find Device have not yet been captured.

---

## Other Unverified / Deferred Items
- **Honor Connect** (including Keyboard/Mouse Sharing and Screen Sharing): entries integrated in Settings, **untested** on real hardware.
- **Xiaomi Wallet** card rendering, cloud sync, and Error 13 (`eSE` basic channel authorization denial in prior live checks).
- **Generic third-party Xposed module loading** (offline tests passed; live module test pending).
- **Gallery edit / save / return** on-device (3 portrait bokeh libs not bundled in APK).
- **Honor Share**, second-screen freeze, and real battery/thermal comparison benchmarks.
