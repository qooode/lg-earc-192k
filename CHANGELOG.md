# Changelog

## v1.0.8 — 2026-12-21
- **New — LG C3 / G3 (`O22N`, webOS 25 / FW `33.31.68`) Switch 2 AV Receiver Fix:** Added bundled, ABI-verified kernel module `earc_avr_flag_5.4.268-329.ptl4tv.5.ko` (`Linux 5.4.268-329.ptl4tv.5`) with 48-byte eARC HAL prolog safety checks.
- **Improved — Linux 5.x freestanding `.ko` ABI support:** Added `TARGET_LINUX_5X_ABI` (`.note.Linux` + `.plt`/`.init.plt`/`.text.ftrace_trampoline` without PAC/BTI) in `kmod/earc_avr_flag.c` and `kmod/build_ko.py`.
- **Bundled Switch 2 kernels:** LG C1 (`4.4.84-229.kcl4tv.6`), LG C3/G3 (`5.4.268-329.ptl4tv.5`), and LG C4/G4 (`6.12.44-352`).

## v1.0.7 — 2026-12-20
- **Improved:** QuickStart+ STR & HDMI +5V wake EDID recommit and automatic HPD recovery.
- **Improved:** LG C1 (`O20N`) AVR module updates and phantom HDMI port filtering.

## v1.0.6 — 2026-12-20
- **New:** Bundled LG C1 (`4.4.84-229.kcl4tv.6`) Switch 2 AVR module.
- **Improved:** Independent Switch 2 control and Node 0.12 compatibility fixes.

## v1.0.5 — 2026-12-20
- **Improved:** Node 0.12 C9 compatibility, fast standby wake, hardened kmod checks, and porting docs (`--export-kernel-info`).

## v1.0.4 — 2026-12-19
- **Improved:** Zero-Python stock webOS Node.js backend for universal LG webOS 4.5–26 support.

## v1.0.3 — 2026-12-19
- **New:** LG webOS eARC 192 kHz Passthrough Unlock with automatic HPD pulse and O22/C3 userland support.
