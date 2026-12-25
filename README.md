# marble-honor

MagicOS 11 (Android 17) DSU porting scripts, compatibility hooks, and offline verification tools for Redmi Note 12 Turbo (`marble`, host kernel `5.10.276`).

> **Current status (`r66-marble`)**: This repository contains source code, scripts, tests, changelog, and sanitized bug reports. Proprietary firmware images, vendor blobs, compiled APKs/DEX/SO artifacts, signing keys, and device logs are **not** included.

## Base ROM & Build Requirements

You **cannot** build a flashable/bootable DSU package directly from this repository alone. It provides the porting scripts, compatibility hooks, and offline verification tools; you must supply your own base ROM and toolchain:

- **Tested base ROM image**: Honor MagicOS 11 **`AAK-LGRP1-CHN 11.0.0.117(SP3)`** (Android 17) — five baseline partition images (`system`, `system_ext`, `product`, `vendor`, `odm`).
- **Host environment (DSU)**: Lunaris kernel `5.10.276` (standard DSU inherits the host kernel).
- **Build toolchain**: Android SDK (`android-35`), `xposed-api-82.jar`, NDK (note: some local scripts still contain workstation-specific SDK paths that need adjusting).
- **Signing key**: Your own keystore for self-built settings/hook APKs and RRO overlays.

## Related 6.6 Kernel Repository (Maintained Separately)

- **[shuoYun114/Marble-6.6-Porting (`honor-r6` branch)](https://github.com/shuoYun114/Marble-6.6-Porting/tree/honor-r6)** — Linux `6.6.165-4k-marble-r1` kernel porting branch for Honor (forked from [`AMD178B/Marble-6.6-Porting`](https://github.com/AMD178B/Marble-6.6-Porting)).
- Kept in a separate repository to preserve clean upstream sync, independent GitHub Actions builds, and clear GPL-2.0 licensing boundaries.
- **Warning**: The `honor-r6` 6.6 kernel branch is **untested on real hardware**. Standard DSU boots on the host `5.10` kernel and does not run the `6.6` kernel.

## Quick Links

- [CHANGELOG.md](CHANGELOG.md) — Release history (`r63-data276` → `r66-marble`)
- [KNOWN_ISSUES.md](KNOWN_ISSUES.md) — Active bugs and pending live checks
- [GitHub Issues](https://github.com/shuoYun114/marble-honor/issues) — Tracked open bugs (`#1`, `#2`, `#3`)
- [docs/R66_DSU.md](docs/R66_DSU.md) — `r66-marble` build notes & offline verification summary
- [docs/R65_DSU.md](docs/R65_DSU.md) — `r65-marble` historical notes
- [docs/R64_DSU.md](docs/R64_DSU.md) — `r64-marble` historical notes

## Implemented / Fixed Overview (`r45` → `r66`)

| Category | Item | Summary | Status |
|---|---|---|---|
| Display & UI | Display scaling / ratio | Native `459 DPI` (`376 dp`), eliminating double scaling across SystemUI and camera | Live-verified (`r45`+) |
| Display & UI | Physical 120Hz refresh rate | Restored `SurfaceFlinger` transaction `1035` (`r66`) with screen-off exit and event triggers | Live-verified (`r66`: `120.00 Hz`) |
| Display & UI | Liquid Glass rendering | Fixed `libhwui` null dereference and cross-window `RGBA_8888` buffer mapping (`r61`/`r62`) | Live-verified (`r62` archive) |
| Display & UI | Capsule / Dynamic Island position | Portrait overlay (`MarblePanelPositionR60`) shifting pill and icons to align with center punch-hole | Integrated (`r60`+) |
| Display & UI | Auto-brightness curve | Removed `0.475` cap, aligned 7 curves to `70000 lux`, lifted dark-room low-lux floor | Integrated (`r61`+) |
| Display & UI | Icon corners & lockscreen PIN | Unified desktop icon rounding and removed white boxes on PIN keypad | Live-verified (`r45`+) |
| Biometrics | Side fingerprint | Capacitive side fingerprint unlock (screen-off & screen-on) | Live-verified (`r45`+) |
| Biometrics | Face unlock | 27-entry bridge, minimal `hal_face_default_tmpfs` SELinux rules, lockscreen native auth & cancel isolation | Live-verified (`r62` archive) |
| Freezer & Scheduling | Tombstone / freezer guard | Adapted from [LazyBonesLZY](https://github.com/LazyBonesLZY) & self-modified (separated native freezer from Honor extra freeze when `Binder.Pged` is disconnected) | Ref: LazyBonesLZY, self-modified; observed (`r65`/`r66`) |
| Freezer & Scheduling | 12 cpuset groups & thermal/cache | Adapted from [LazyBonesLZY](https://github.com/LazyBonesLZY) & self-modified (SM7475 `4+3+1` cpusets, balanced thermal default, `BitmapDeocodeCache` `4096`) | Ref: LazyBonesLZY, self-modified; live comparison pending |
| Freezer & Scheduling | Log storm & idle spin fixes | Removed accidental cache-hit logging in `SubscriptionManager`; stopped `HnChrService` & `HwDeviceInfoExServiceEx` idle loops | Integrated (`r63`+) |
| Freezer & Scheduling | Idle polling reduction | Screen-off refresh exit, unplugged charge exit, 10s steady charge polling (300s sim: `150 -> 33` reads) | Screen-off exit live-verified (`r65`); charge polling offline-simulated |
| Hardware & Input | Double-tap to wake | Adapted from [LazyBonesLZY](https://github.com/LazyBonesLZY) & self-modified (Lunaris `sysfs_notify` listener, bounded backoff recovery, serialized writes) | Ref: LazyBonesLZY, self-modified (`r61`+) |
| Hardware & Input | IR blaster (`/dev/lirc0`) | Adapted from [LazyBonesLZY](https://github.com/LazyBonesLZY) & self-modified (native Bionic `IConsumerIr` AIDL service) | Ref: LazyBonesLZY, self-modified; live-verified (`r45`+) |
| Hardware & Input | Bluetooth audio | Adapted from [LazyBonesLZY](https://github.com/LazyBonesLZY) & self-modified (fixed earbuds disconnect / no audio after pairing) | Ref: LazyBonesLZY, self-modified; live-verified (`r45`+) |
| Hardware & Input | Low-power touch / sensors & fast charge | Adapted from [LazyBonesLZY](https://github.com/LazyBonesLZY) & self-modified (55W/67W charging, low-power touch & 56 physical sensors) | Ref: LazyBonesLZY, self-modified; live-verified (`r45`+) |
| Stability & Security | SELinux Enforcing | Runs in Enforcing mode; `0` new static conflicts across `r61`–`r66` | Verified |
| Stability & Security | SecurityServer / QTEE 52.5s ANR | 9 ARM64 instruction patches cutting `OpenKmSession` synchronous retry chain | Integrated (`r61`+) |
| Stability & Security | `com.android.se` & TSM isolation | **Author-fixed**: cross-user broadcast crash fix & pinned Xiaomi TSM isolated UID | Author-fixed; live-verified (`r65` 0 crashes; `r66` isolation logged) |
| Stability & Security | Device name offline fallback | Local validation fallback when network/rule service fails | Live-verified (`r62` archive) |
| Apps & Tooling | Xiaomi Wallet (card cloud sync & Error 13) | **Author-fixed**: Xiaomi Wallet, card cloud sync, Error 13, SE & TSM isolation fixes | Author-fixed (excl. Issue #2 power shortcut) |
| Apps & Tooling | Honor Connect & Honor Share | **Author-fixed**: Honor Connect & Honor Share integration/fixes | Author-fixed |
| Apps & Tooling | YOYO Assistant | Migrated generic `VoiceEngine` / `VisionEngine` packages | Live-verified (`r45`+) |
| Apps & Tooling | About Phone customization | Shows Snapdragon 7+ Gen 2, removes fake chip labels, tracks release tag | Live-verified (`r45`–`r66`) |
| Apps & Tooling | 16 Honor stock tool entries | **Author-fixed**: Settings entries for floating dock, multi-window, Magic Portal, screen recorder, Share, Game Space, IR, Translate, Mirror, Notes, Honor Connect, KB/Mouse Share, Screen Share, Wireless Projection/Display | Author-fixed; hardware check as noted |
| Apps & Tooling | Generic third-party Xposed loading | **Author-fixed**: pre-specialization `scopes.json` read, multi-APK/native `PathClassLoader`, Xposed API 82/93 helpers, searchable scope UI, LSPosed yield, wildcard block | Offline-verified (`r66`); live test pending |
| Apps & Tooling | Gallery compatibility | Fixes MIUIX `mFactory2` crash and adds secondary editor process hook | Offline-verified; live save/return pending |
| Apps & Tooling | Dual-SIM data restore script | Recovers unset `multi_sim_data_call` using active slot's real `subId` | Worked on `r65`; **regressed on `r66` (Issue #1)** |
| Apps & Tooling | Version & host checks | Release identifier rejecting mixed artifacts; non-root ADB vendor handling | Verified |

> **Attribution note**:
> - **Independent / author-fixed**: Xiaomi Wallet (card cloud sync, Error 13, `com.android.se` crash fix & TSM isolation), Ecosystem & Tools, Honor Connect, Honor Share.
> - **Referenced from [LazyBonesLZY](https://github.com/LazyBonesLZY) (with author permission) & self-modified**: Bluetooth earbuds, physical IR blaster, double-tap to wake, low-power touch/sensors, and tombstone/freezer & scheduling.

## Known Open Bugs & Unverified Items

| Item | Status | Notes |
|---|---|---|
| Mobile data unavailable after boot (`r66`) | **Broken ([#1](https://github.com/shuoYun114/marble-honor/issues/1))** | Both SIMs `LOADED`, yet `defaultDataSubId=-1`, `multi_sim_data_call=null`, no `MarbleData` logs |
| Double-click power opens flashlight (`r66`) | **Broken ([#2](https://github.com/shuoYun114/marble-honor/issues/2))** | Still logs `doubleClickPowerBtn, flashlight` despite `syhx_tsm_power_shortcut=1` |
| Honor Security Service — Find Device | **Broken ([#3](https://github.com/shuoYun114/marble-honor/issues/3))** | Find Device feature under Honor Security Service is not working |
| Gallery edit / save / return | **Pending live test** | 3 portrait bokeh vendor libs are not bundled in APK; live save/return untested |
| Generic third-party Xposed module loading | **Pending live test** | `/data/system/marblehook` not present during `r66` capture; awaiting live module test |
| Second-screen hang / real battery & thermal comparison | **Pending live test** | Offline checks only; no live power/thermal benchmark comparison yet |

## Repository Layout (548 Source / Script / Test Files)

All active porting, patching, overlay, hook, verification, and regression scripts are included as pure source text (**193 obsolete one-off wrappers and historical test files pruned; 0 broken local imports**). **No compiled binaries, APKs, DEX, SO, JAR, media, signing keys, or stock system package files are included.**

| Area | Key Scripts & Source Directories Included |
|---|---|
| Base ROM extraction, super/DSU & SELinux bridge | `extract_ota.py`, `extract_xms_super.py`, `prepare_system.sh`, `prepare_vndk.sh`, `prepare_slim.py`, `prepare_policy_bridge.py`, `assemble_super.py`, `build_dsu.py`, `build_marble_*.py`, `probe_android_secilc.sh`, `verify_bridge.py`, `verify_dsu_r18.py`, `verify_sparse.py` |
| Display scaling / DPI & icons | `stage_r38_density.py`, `stage_r38_display_product.py`, `icon-mask-r38/` |
| Physical 120Hz / refresh rate & charge sync | `marble_refresh_sync.sh`, `marble_refresh_policy.py`, `marble_refresh_reply.py`, `marble_refresh_verify.py`, `marble_charge_reply.py`, `marble_sync*.py`, `stage_r29_refresh_startup.py`, `stage_r32_refresh_replay.py`, `stage_r33_agp_default.py`, `stage_r36_agp_game_fps.py`, `stage_r37_agp_smooth_switch.py`, `marble_r64.py`, `marble_r65.py`, `marble_r66.py` |
| Liquid Glass & HWUI rendering | `marble_glass.py`, `marble_hwui_r61.py`, `marble_hwui_r62.py`, `build_marble_glass.py` |
| Capsule / Dynamic Island position | `marble_capsule.py`, `capsule-position/` (`dimens.xml`, `AndroidManifest.xml`, `build_trial.py`) |
| Auto-brightness curve & slider ownership | `marble_brightness_r61.py`, `marble_brightness_owner.py`, `marble_light_queue.py`, `r46_brightness.py`, `brightness-owner/` |
| Lockscreen PIN, UI overlays & About Phone | `build_about_overlay.py`, `build_r46_overlays.py`, `marble_about_r62.py`–`marble_about_r66.py`, `about-r63/` |
| Biometrics (side fingerprint & face unlock) | `marble_face.py`, `marble_face_patch.py`, `marble_face_r61.py`, `marble_face_session_r61.py`, `marble_vendor_r61.py`, `face-port/`, `face-port-r61/`, `face-session-r61/` |
| Double-tap to wake | `marble_touch*.py`, `r46_doubletap.py`, `r47_doubletap.py`, `r49_doubletap.py`, `doubletap-r46/`–`doubletap-r49/`, `touch-guard/`, `touch-pending/`, `touch-r61/`, `touch-recovery/`, `touch-serial/`, `touch-wake/` |
| Freezer, scheduling, thermal & power | `marble_sched_r63.py`, `marble_freezer_*.py`, `r46_freezer.py`, `r46_power.py`, `r46_profile.py`, `freezer-recovery/`, `freezer-serial/`, `freezer-transition/`, `stage_r22_cpuset.py`, `stage_r23_iaware.py`, `stage_r31_cpuset_boost.py`, `stage_r35_dex2oat.py`, `marble_fan.py`, `marble_idle*.py`, `marble_perf276.py`, `vip-r47/` |
| QTEE / SecurityServer ANR & `com.android.se` | `marble_qtee_r61.py`, `marble_se276.py`, `marble_services_r61.py`, `marble_framework_r62.py`, `check_marble_se_api.py` |
| Telephony, dual-SIM & IMS | `marble_data276.py`, `marble_ims_*.py`, `marble_radio_*.py`, `marble_card_lifecycle.py`, `marble_carrier_reload.py`, `marble_telephony_recovery.py`, `r47_sim.py`, `r49_sim_retry.py`, `card-lifecycle/`, `carrier-reload/` |
| Honor Connect/Share, Wallet, TSM, Ecosystem & Hook | `marble-hook-r63/`, `marble-share-r63/`, `marble-wallet-r63/`, `marble-repair276/`, `marble-r64/`, `marble-r65/`, `marble-r66/` (pure sources only) |
| Debloat / region / checks & tests | `marble_debloat_r63.py`, `marble_region_r63.py`, `marble_honor276.py`, `marble_avatar.py`, `avatar-progress/`, `avatar-r46/`, `avatar-r47/`, `inspect_dsu_inputs.py`, `inspect_marble_version.py`, `check_marble_276.py`, `preflight_*.py`, `test_marble_*.py` |
| Docs | `CHANGELOG.md`, `KNOWN_ISSUES.md`, `docs/R64_DSU.md`, `docs/R65_DSU.md`, `docs/R66_DSU.md` |

## Credits

- **[LazyBonesLZY](https://github.com/LazyBonesLZY)** — Used with permission as the reference source for all reference-based fixes in this repository (Bluetooth earbuds, physical IR blaster, double-tap to wake, low-power touch/sensors, tombstone/freezer & scheduling) as well as `marble` 6.6 kernel porting reference.
- **[AMD178B/Marble-6.6-Porting](https://github.com/AMD178B/Marble-6.6-Porting)** — Upstream base for the companion `6.6` kernel repository.

## Security & Privacy Notice

All logs, device identifiers, SIM identifiers, Wi-Fi details, public keys, and local workstation paths are intentionally excluded. Do not commit private device dumps or proprietary ROM files to this repository.
