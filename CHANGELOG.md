# Changelog

All notable changes for the MagicOS 11 DSU port on Redmi Note 12 Turbo (`marble`, host kernel `5.10.276`).

> Note: Entries distinguish **offline-verified** changes from **live-device verified** behavior and **known open issues**. See [KNOWN_ISSUES.md](KNOWN_ISSUES.md) for active bug reports.

## r66-marble (2026-12-25)

### Fixed / Changed
- **Physical 120Hz refresh rate switching (live-verified on r66)**: Restored `service call SurfaceFlinger 1035 i32 "$MODE"` in `marble_refresh_sync.sh` (`60Hz -> 0`, `90Hz -> 2`, `120Hz -> 1`, `smart 60-120Hz -> 1`) with `Result: Parcel(NULL)` and current-user verification, while keeping screen-off exit, event-driven wake triggers, and 10s charge polling. Verified on-device via `dumpsys SurfaceFlinger` (`activeDisplayMode={id=1, 120.00 Hz}`, `debugDisplayModeSetByBackdoor=1`, `displayManagerPolicy={defaultModeId=1, [120.00 Hz, 120.00 Hz]}`).
- **Generic third-party Xposed module loading (offline-verified; live pending)**:
  - `system_server` built-in module syncs validated enabled modules to `/data/system/marblehook/scopes.json` on boot completion, config change, and package changes.
  - `libmarblehook.so` reads `scopes.json` pre-specialization in zygote/USAP, blocks `"*"` wildcard scopes, preserves killswitch and standalone LSPosed yield, and adds zero new SELinux rules.
  - `marblehook-core.dex` adds `parseUserModules`, multi-APK/native `PathClassLoader`, crash isolation, and common Xposed API 82/93 compatibility helpers.
  - `MarbleHookSettings.apk` updated to `r66` with per-module enable toggle and searchable multi-select scope picker (including optional `android`).
- **Double-click power button shortcut hook (code added; see Known Issue #2)**: Added `PhoneWindowManager.getMaxMultiPressPowerCount()` and `powerPress()` interception in `wallet-compat.apk` (`PowerShortcutCompat.java`) to prioritize Xiaomi Wallet card switcher when `syhx_tsm_power_shortcut=1` and pinned `MITSMClient.apk` matches. **Did not take effect on live r66 device** (still triggers flashlight); tracked in [KNOWN_ISSUES.md](KNOWN_ISSUES.md).
- **Tooling**: Updated `check_marble_276.py --adb` to handle non-root shell read restrictions on specific vendor files while strictly verifying all readable files.

### Baseline Retained
- Dual-SIM default data restore script (`marble_data_restore`) from `r63-data276` / `r65`. **Regressed / failed on live r66 boot**; tracked in [KNOWN_ISSUES.md](KNOWN_ISSUES.md).
- `com.android.se` cross-user broadcast fix (`0` crashes observed in prior live check).
- Gallery dual-process edit compatibility.
- 16 Honor stock tool entries via `MarblePortAboutR66.apk`.
- Freezer `Binder.Pged` guard (`r64`+).

### Offline Verification
- Five-partition image readback verified (`system` 33,956, `product` 191, `vendor` 5,097 paths; `system_ext` and `odm` match pinned `data276` baseline).
- SELinux: 129,841 existing conflicts retained, **0 new conflicts**.
- OMAPI / SE API checks: 307/307 references resolved, 27/27 implementations present.
- `test_marble_r66`: 9/9 passed; base suite: 65 passed (5 skipped for missing historical `r46`–`r50` images); `data276` & 276 suite: 14 passed; wallet/gallery replay: 12 passed; freezer replay: 39 passed.

### Known Open Issues
- **#1**: Mobile data unavailable after boot on `r66` (`multi_sim_data_call=null`, `defaultDataSubId=-1`, no `MarbleData` logcat output).
- **#2**: Double-click power button still opens flashlight instead of Xiaomi Wallet despite `syhx_tsm_power_shortcut=1`.
- **#3**: Honor Security Service "Find Device" is not working.
- Live test still pending for generic third-party Xposed module loading, Gallery save/return, second-screen freeze, and real battery/thermal comparisons. (Honor Connect, Honor Share, Xiaomi Wallet card cloud sync / Error 13, `com.android.se` crash fix, TSM isolation, and Ecosystem & Tools are author-fixed; Bluetooth earbuds, IR blaster, double-tap to wake, low-power touch/sensors, and tombstone/scheduling are referenced from [LazyBonesLZY](https://github.com/LazyBonesLZY) with permission and self-modified.)

## r65-marble (superseded; archive removed after r66 verification)

- Reduced charge-status polling after negotiation from 2s to 10s (300s offline simulation: 150 -> 33 reads) while retaining plug/unplug triggers.
- Kept `r64` dual-SIM restore, freezer guard, SE/wallet fixes, and Gallery compatibility.
- Expanded Honor stock tool entries in Settings from 8 to 16 (added Face-to-Face Translate, Mirror, Notes, Honor Connect, Keyboard/Mouse Sharing, Screen Sharing, Wireless Projection, and Wireless Display).
- **Live check findings that drove r66**: Fresh boot auto-restored `defaultDataSubId` `-1 -> 1` and connected LTE on `r65`, but SurfaceFlinger remained locked at 60Hz (ignoring AOSP `DisplayModeDirector`) and double-click power opened flashlight (`persist.sys.shortcut.power_double_click=3`).

## r64-marble (superseded; archive removed after r65 verification)

- Separated native freezer path from Honor extra freeze calls when `Binder.Pged` service is disconnected.
- Made `marble_refresh_sync` and `marble_charge_sync` event-driven (`oneshot`) so screen-off and unplugged states exit cleanly instead of polling indefinitely.
- Protected essential `com.android.se` compatibility path; added Gallery secondary editor process handling.
- Added initial 8 Honor tool entries in Settings and updated About phone overlay to `r64`.

## r63-data276 (baseline)

- Added standalone `marble_data_restore` oneshot service (running as `shell`) triggered on `sys.boot_completed=1` and `gsm.sim.state=*` to recover an unset `multi_sim_data_call` using the active slot's real `subId` via `service call isub 31 i32 "$sub"`.
- Preserves explicit user selection (including `-1`), never enables roaming or forces slot switching.
