# Building & Porting `earc_avr_flag.ko` (Optional AV Receiver Static Fix)

> **Note:** Sonos and auto-detecting eARC soundbars **do not use or load any `.ko` kernel module**. Switch 1 works 100% in pure userland across webOS 5–26 (`LG CX` through `G5`). This optional GPL-2.0 module is used **only** when the user explicitly turns **On** Switch 2 (*AV Receiver Fix — Stop Static on Denon / Marantz / Yamaha / Sony*).

## Bundled Kernel Targets

| Kernel Release (`uname -r`) | LG SoC / TV Models | `struct module` (`size` / `init` / `exit`) | Code Model & ABI | eARC HAL Family | Kernel Imports |
|---|---|---|---|---|---|
| `4.4.84-229.kcl4tv.6` | `O20N` (`OLED C1` / `G1`, webOS 6) | `0x300` / `0x158` / `0x2d8` | `-mcmodel=large` (`CONFIG_ARM64_ERRATUM_843419=y`, ARMv8.0) | `MIXED_IP_AUDIO_SetEarc*` | `param_get_uint`, `param_set_uint`, `printk` |
| `5.4.268-329.ptl4tv.5` | `O22N` (`OLED C3` / `G3`, webOS 25 / FW `33.31.68`) | `0x380` / `0x150` / `0x338` | `-mcmodel=small` (`TARGET_LINUX_5X_ABI`, `.note.Linux` + PLTs, no PAC/BTI) | `audio_hal_earc_set_*` | `param_get_uint`, `param_set_uint` (`printk` via `VA_PRINTK`) |
| `6.12.44-352` | `O24` (`OLED C4` / `G4`, webOS 24/25) | `0x4c0` / `0x138` / `0x480` | `-mcmodel=small` (`.note.Linux` + PAC/BTI) | `audio_hal_earc_set_*` | `param_get_uint`, `param_set_uint` (`_printk` via `VA_PRINTK`) |

## Architecture: Hybrid 64-bit `aarch64` Kernel + 32-bit `armv7l` Userland

LG webOS OLED SoCs across **O20 through O24 (`LG CX` / `C1` through `C4` / `G4`, and newer O24/O26 models)** use a **hybrid 64/32-bit Linux layout**:
- **Kernel space is 64-bit `aarch64`** (`uname -m` reports `aarch64`), so loadable kernel modules (`.ko`) must be compiled as freestanding `aarch64-linux-gnu` ELF relocatables matching the target kernel's `vermagic` and `struct module` layout.
- **Userland is 32-bit `armv7l`** (stock `/usr/bin/node` and system utilities are 32-bit ARMv7 binaries). Userland communicates with `earc_avr_flag.ko` exclusively through `/sbin/insmod`, `/sbin/rmmod`, and text sysfs files under `/sys/module/earc_avr_flag/parameters/`, avoiding any 32/64-bit ioctl pointer-width mismatch.

### Sysfs Parameters & `< 0.05 ms` Hardware State Readback

`earc_avr_flag.ko` imports **only standard `EXPORT_SYMBOL` kernel parameter helpers** (`param_set_uint`, `param_get_uint`, plus `printk` on Linux 4.4 where `printk` is exported directly) and exposes four `0400` (`S_IRUSR`) entries in `/sys/module/earc_avr_flag/parameters/`:
- `channels` (`uint_ops`): requested channel count passed at `insmod` (`2` or `8`).
- `rate` (`uint_ops`): requested sample rate passed at `insmod` (`48000` or `192000`).
- `hw_nonpcm` (`uint_ro_ops`, read-only `.set = param_set_readonly` returning `-EINVAL`, `.arg = (void *)VA_HAL_NONPCM`): live readback of LG's in-kernel `VA_HAL_NONPCM` shadow word (`0` = LPCM, `1` = IEC-61937 non-PCM). If LG's audio service resets `NONPCM` to `0` mid-session (for example across pause, seek, or stream re-latch), the watcher detects `"0"` in `< 0.05 ms` via a single sysfs read and immediately re-applies `NONAUDIO=1`.
- `hw_rate` (`uint_ro_ops`, read-only `.set = param_set_readonly` returning `-EINVAL`, `.arg = (void *)VA_HAL_RATE`): live readback of LG's in-kernel `VA_HAL_RATE` shadow word (Hz).

## Rebuilding from Source

Requires LLVM `clang`, `llvm-readelf`, and `llvm-nm` (on macOS: `brew install llvm`; on Ubuntu/Debian: `apt install clang llvm`):

```sh
python3 kmod/build_ko.py
python3 build_ipk.py
```

`kmod/build_ko.py` compiles `kmod/earc_avr_flag.c` atomically (`.ko.tmp` -> `verify_abi` -> `os.replace`) against every header in `kmod/targets/*.h`, places `earc_avr_flag_<uname-r>.ko` into `app/payload/`, and verifies:
1. Exact `struct module` size and `init_module` / `cleanup_module` relocation offsets against `TARGET_MODULE_*`.
2. Exact `vermagic`, code model (`TARGET_MCMODEL`: `"large"` on Linux 4.x kernels with `CONFIG_ARM64_ERRATUM_843419=y` where `ADRP` `R_AARCH64_ADR_PREL_PG_HI21` reloc `275` is disabled in `apply_relocate_add`; `"small"` on Linux 6.x), and target-specific ABI notes (`.note.Linux` + `.note.gnu.property` PAC/BTI when `TARGET_LINUX_6X_ABI` is defined).
3. Explicit per-target AArch64 relocation whitelist (forbidding `ADRP` / `LO12` relocations under `-mcmodel=large`), zero unexpected unresolved kernel symbols (`param_set_uint` and `param_get_uint`, plus `printk` when `VA_PRINTK` is omitted), and zero leaked host build paths.

---

## Exporting a Read-Only Kernel Profile (`--export-kernel-info`)

On any rooted LG webOS TV whose kernel does not yet have a bundled `.ko`, run over SSH as `root`:

```sh
sh install.sh --export-kernel-info
```

This read-only command packages `/tmp/earc-kernel-profile-<uname-r>.tar.gz` containing:
- `uname -a`, `/etc/starfish-release`, `/etc/os-release`, and `nyx-cmd` OS/device metadata.
- Filtered `/proc/kallsyms` entries (`_stext`, `printk`/`_printk`, `param_set_uint`, `param_get_uint`, `audio_hal_earc_*`, `aud_*`, `output_*`), temporarily setting `/proc/sys/kernel/kptr_restrict` to `0` only if needed and restoring its exact prior value afterward.
- One small reference stock `.ko` (`< 200 KB`) from `/lib/modules/<uname-r>/` so `TARGET_MODULE_SIZE`, `TARGET_MODULE_INIT`, `TARGET_MODULE_EXIT`, and `TARGET_VERMAGIC` can be inspected directly with `llvm-readelf`.

---

## Adding Support for Another LG webOS Kernel (`kmod/targets/<uname-r>.h`)

Because LG's eARC HAL symbols (`audio_hal_earc_set_*`) are local (`t`) symbols rather than `EXPORT_SYMBOL` exports, each kernel build uses an exact target profile header with **48-byte instruction prolog verification** (`#define TARGET_PROLOG_LEN 48`). Checking the first 48 bytes (12 AArch64 instructions) verifies not only `PACIASP` and stack frame setup, but also all `.bss` low-12-bit page-relative `add`/`ldr`/`str` immediate offsets (such as `0x698`, `0xd28`, `+0x38`, `+0x3c`) before executing a single call — aborting safely with `-EINVAL` (`-22`) if kernel text or `.bss` layout differs by 1 byte.

1. **Collect symbol addresses & stock `.ko` metadata:**
   Run `sh install.sh --export-kernel-info` on the TV (or inspect `/proc/kallsyms` and `/lib/modules/$(uname -r)/` manually):
   ```sh
   llvm-readelf -SW -rW -p .modinfo stock_module.ko
   ```
   Record:
   - `TARGET_MODULE_SIZE`: size of `.gnu.linkonce.this_module` (e.g. `0x4c0`)
   - `TARGET_MODULE_INIT` / `TARGET_MODULE_EXIT`: relocation offsets of `init_module` and `cleanup_module` in `.rela.gnu.linkonce.this_module` (e.g. `0x138` and `0x480`)
   - `TARGET_VERMAGIC`: exact `vermagic=` string from `.modinfo`
   - `TARGET_MCMODEL`: inspect relocations in `stock_module.ko` (`llvm-readelf -rW stock_module.ko`) or `/proc/config.gz` (`CONFIG_ARM64_ERRATUM_843419=y`) — use `"large"` on Linux 4.x kernels that forbid `R_AARCH64_ADR_PREL_PG_HI21` (`ADRP`, reloc `275`), and `"small"` on Linux 6.x kernels with `TARGET_LINUX_6X_ABI`.

2. **Decompress `/boot/Image.lz4-*` (`LZ4P` chunked format) to extract 48-byte prologs & HAL shadow globals:**
   LG's `/boot/Image.lz4-*` uses a 32-byte `LZ4P` header (`4c 5a 34 50`) followed by `N` little-endian `uint32` compressed chunk sizes (`256 KiB` uncompressed chunks; `data_start = 32 + 4 * N`). Disassemble `audio_hal_earc_set_on`, `audio_hal_earc_set_output_format`, `audio_hal_earc_set_mute`, and `audio_hal_earc_set_channel` to read:
   - First **48 bytes** (`TARGET_PROLOG_LEN = 48`) of `VA_SET_ON`, `VA_SET_FMT`, `VA_SET_MUTE`, `VA_SET_CHAN` → `TARGET_PROLOG_CHECKS`
   - The eARC shadow globals (`VA_HAL_CS0`, `VA_HAL_CS2`, `VA_HAL_NONPCM`, `VA_HAL_CH`, `VA_HAL_CTRL`, `VA_HAL_RATE`, `VA_HAL_ACMOD`)

3. **Create `kmod/targets/<uname-r>.h` and run `python3 kmod/build_ko.py`.**
