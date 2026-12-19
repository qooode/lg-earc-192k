# Building & Porting `earc_avr_flag.ko` (Optional AV Receiver Static Fix)

> **Note:** Sonos and auto-detecting eARC soundbars **do not use or load any `.ko` kernel module**. This optional GPL-2.0 module is used **only** when the user explicitly turns **On** Switch 2 (*AV Receiver Fix — Stop Static on Denon / Marantz / Yamaha*).

## Rebuilding from Source

Requires LLVM `clang`, `llvm-readelf`, and `llvm-nm` (on macOS: `brew install llvm`; on Ubuntu/Debian: `apt install clang llvm`):

```sh
python3 kmod/build_ko.py
python3 build_ipk.py
```

`kmod/build_ko.py` compiles `kmod/earc_avr_flag.c` against every header in `kmod/targets/*.h`, places `earc_avr_flag_<uname-r>.ko` into `app/payload/`, and verifies:
1. Exact `struct module` size and `init_module` / `cleanup_module` relocation offsets.
2. Exact `vermagic` and Linux 6.x `.note.Linux` + AArch64 BTI/PAC properties (`-mbranch-protection=standard`).
3. Zero unexpected unresolved kernel symbols (`param_set_uint` and `param_get_uint` only).

---

## Adding Support for Another LG webOS Kernel (`kmod/targets/<uname-r>.h`)

Because LG's eARC HAL symbols (`audio_hal_earc_set_*`) are local (`t`) symbols rather than `EXPORT_SYMBOL` exports, each kernel build uses an exact target profile header with **16-byte instruction prolog verification** (so a mismatched binary refuses to load with `-EINVAL` rather than jumping to a wrong address).

On a rooted LG TV over SSH:

1. **Check kernel release & symbol addresses:**
   ```sh
   uname -r
   grep -E "(_printk|audio_hal_earc_set_(on|output_format|mute|channel))$" /proc/kallsyms
   ```
   *(If addresses show `0000000000000000`, temporarily run `echo 0 > /proc/sys/kernel/kptr_restrict` as root, read the addresses, and restore `kptr_restrict`.)*

2. **Check `struct module` layout & `vermagic` from any stock `.ko` on the TV:**
   ```sh
   ls /lib/modules/$(uname -r)/extra/ /lib/modules/$(uname -r)/kernel/ 2>/dev/null
   ```
   Copy one small `.ko` off the TV and run:
   ```sh
   llvm-readelf -SW -rW -p .modinfo stock_module.ko
   ```
   Record:
   - `TARGET_MODULE_SIZE`: size of `.gnu.linkonce.this_module` (e.g. `0x4c0`)
   - `TARGET_MODULE_INIT` / `TARGET_MODULE_EXIT`: relocation offsets of `init_module` and `cleanup_module` in `.rela.gnu.linkonce.this_module` (e.g. `0x138` and `0x480`)
   - `TARGET_VERMAGIC`: exact `vermagic=` string from `.modinfo`

3. **Decompress `/boot/Image.lz4-*` (`LZ4P` chunked format) to inspect the 16-byte prologs & HAL shadow globals:**
   LG's `/boot/Image.lz4-*` uses a 32-byte `LZ4P` header (`4c 5a 34 50`) followed by `N` little-endian `uint32` compressed chunk sizes (`256 KiB` uncompressed chunks; `data_start = 32 + 4 * N`). Disassemble `audio_hal_earc_set_output_format` and `audio_hal_earc_set_channel` to read:
   - First 16 bytes of `VA_SET_ON`, `VA_SET_FMT`, `VA_SET_MUTE`, `VA_SET_CHAN` → `TARGET_PROLOG_CHECKS`
   - The eARC shadow globals (`VA_HAL_CS0`, `VA_HAL_CS2`, `VA_HAL_NONPCM`, `VA_HAL_CH`, `VA_HAL_CTRL`, `VA_HAL_RATE`, `VA_HAL_ACMOD`)

4. **Create `kmod/targets/<uname-r>.h` and run `python3 kmod/build_ko.py`.**
