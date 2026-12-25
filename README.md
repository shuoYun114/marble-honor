# marble-honor

MagicOS 11 (Android 17) DSU porting scripts, compatibility hooks, and offline verification tools for Redmi Note 12 Turbo (`marble`, host kernel `5.10.276`).

> **Current status (`r66-marble`)**: This repository contains source code, scripts, tests, changelog, and sanitized bug reports. Proprietary firmware images, vendor blobs, compiled APKs/DEX/SO artifacts, signing keys, and device logs are **not** included.

## Quick Links

- [CHANGELOG.md](CHANGELOG.md) — Release history (`r63-data276` → `r66-marble`)
- [KNOWN_ISSUES.md](KNOWN_ISSUES.md) — Active bugs observed on live `r66-marble` hardware
- [docs/R66_DSU.md](docs/R66_DSU.md) — `r66-marble` build notes & offline verification summary
- [docs/R65_DSU.md](docs/R65_DSU.md) — `r65-marble` historical notes
- [docs/R64_DSU.md](docs/R64_DSU.md) — `r64-marble` historical notes

## What Works vs. Known Open Bugs (`r66-marble`)

| Area | Status |
|---|---|
| Physical 120Hz refresh rate (`SurfaceFlinger` transaction `1035`) | **Live-verified** on `r66` (`activeDisplayMode={id=1, 120.00 Hz}`) |
| Screen-off refresh exit & 10s charge-status polling | Offline-verified; screen-off exit live-observed on `r65` |
| Generic third-party Xposed module loading (`libmarblehook.so` + `marblehook-core.dex` + `MarbleHookSettings`) | Offline-verified; live module test pending |
| `com.android.se` cross-user broadcast fix | Live-verified (`0` crashes on `r65`) |
| Dual-SIM default data restore after boot | **Open Bug (#1)** — `multi_sim_data_call=null`, `defaultDataSubId=-1` on live `r66` |
| Double-click power shortcut to Xiaomi Wallet | **Open Bug (#2)** — still opens flashlight on live `r66` despite `syhx_tsm_power_shortcut=1` |
| Wallet cloud sync, Gallery save/return, Honor Share, 16 Honor tool entries | Pending full live hardware validation |

## Repository Layout

- `marble-r66/` — Native hook (`libmarblehook.so` C++), Xposed compatibility runtime (`marblehook-core.dex` Java), `system_server` built-in sync entry, settings app UI, and `PowerShortcutCompat`.
- `marble-r65/`, `marble-r64/`, `marble-hook-r63/`, `marble-repair276/` — Earlier/baseline source components.
- `marble_*.py`, `build_marble_*.py`, `test_marble_*.py` — Image patch builders, version/SELinux/OMAPI verification tools, and offline regression suites.
- `CHANGELOG.md`, `KNOWN_ISSUES.md`, `docs/` — Release notes and sanitized bug reports.

## Security & Privacy Notice

All logs, device identifiers, SIM identifiers, Wi-Fi details, public keys, and local workstation paths are intentionally excluded. Do not commit private device dumps or proprietary ROM files to this repository.
