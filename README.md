# LG OLED eARC Passthrough Unlock (`Apple TV 4K → LG OLED → Sonos & eARC Receivers`)

Unlocks lossless **Dolby TrueHD Atmos** and **Dolby Digital Plus 7.1** passthrough from **Apple TV 4K** through **LG webOS OLED TVs** directly to **Sonos (Arc / Arc Ultra / Beam Gen 2)** and **eARC AV Receivers** — while keeping **full 4K Dolby Vision (`24–120 Hz`)**.

---

## Simple Two-Switch Controls (Plain English)

1. **TrueHD Atmos & DD+ 7.1 Passthrough** *(Default: **On**)*
   - Recommended **On** for **Sonos** and all high-rate eARC soundbars.
   - Pure userland (zero kernel modules, safe across LG webOS firmware updates, zero flash writes).
2. **AV Receiver Fix — Stop Static on Denon / Marantz / Yamaha** *(Default: **Off**)*
   - **Leave Off for Sonos.**
   - Turn **On** only if your AV Receiver plays static (or displays Multi-Channel PCM) instead of TrueHD Atmos or DTS-HD on supported LG kernels. *(Note: while On, 192 kHz streams are flagged as bitstream for your AV receiver; switch Off if playing uncompressed 192 kHz stereo PCM music.)*

---

## What Formats Work

| Format | Stock LG + Sonos eARC | With `eARC 192 kHz Unlock` |
| --- | :---: | :---: |
| **Dolby TrueHD Atmos** | Falls back to 7.1 PCM | **`Dolby Atmos (TrueHD)`** |
| **Dolby Digital Plus 7.1** | Falls back to PCM | **`Dolby Digital Plus 7.1`** |
| **Dolby Digital Plus Atmos (Streaming)** | `Dolby Atmos` | **`Dolby Atmos`** |
| **DTS Surround 5.1** | `DTS Surround 5.1` | **`DTS Surround 5.1`** |
| **Dolby Digital 5.1** | `Dolby Digital 5.1` | **`Dolby Digital 5.1`** |
| **DTS-HD / DTS:X** | `7.1 LPCM` on Sonos | **`7.1 LPCM` on Sonos / Bitstream with AV Receiver Fix** |
| **4K Dolby Vision / HDR10 / 120 Hz** | Full native | **Full native** |

---

## Smart & Automatic Across All HDMI Ports

- **Plug Apple TV into ANY HDMI port anytime:** Reads your LG TV's real physical HDMI port topology (`HDMI 1–3` on 3-port models, `HDMI 1–4` on 4-port models), leaves your eARC Soundbar port untouched (whether on `HDMI 2` or `HDMI 3`), and unlocks all other HDMI inputs automatically.
- **Auto-suspends when you switch to Headphones / TV Speakers / Plain ARC:** Only unlocks when an active **eARC** link and **Pass Through** are live; if you switch to Bluetooth headphones or TV speakers at night, it automatically restores stock TV behavior and resumes when eARC reconnects.
- **Exact ownership tracking & clean uninstall:** Never downgrades native 192 kHz receivers, never overwrites 4K120 / VRR / Dolby Vision changes, and deleting the app from your LG Home Screen automatically restores stock HDMI EDID and removes the boot hook.

---

## Quick Setup Checklist

1. **Direct HDMI cabling (no external eARC splitter required):**
   - `Apple TV 4K → Any LG HDMI Input`
   - `LG HDMI eARC Port → Sonos / eARC Receiver`
2. **LG TV Sound settings** *(or click **Auto-Fix LG Sound Settings** inside the app)*:
   - `Sound Out` = **HDMI(ARC) Device**
   - `Advanced → eARC Support` = **On**
   - `Advanced → Digital Sound Output` = **Pass Through**
   - `Advanced → HDMI Input Audio Format` = **Bitstream**
3. **Apple TV 4K settings:**
   - `Settings → Video and Audio → Audio Format → Change Format` = **Off**
   - `Settings → Video and Audio → Audio Format → Continuous Audio Connection` = **Off**

---

## Installation (Rooted LG webOS TV with Homebrew Channel)

### Option 1 — LG TV App (`.ipk`, Magic Remote UI)

1. Download [`io.earc192k.unlock_1.0.2_all.ipk`](dist/io.earc192k.unlock_1.0.2_all.ipk) (or add `io.earc192k.unlock.manifest.json` in Homebrew Channel).
2. Install via webOS Dev Manager / `ares-install io.earc192k.unlock_1.0.2_all.ipk` / Homebrew Channel.
3. Open **eARC 192 kHz Unlock** from your LG Home Screen Apps bar (ensure **Root execution** is enabled in Homebrew Channel → Settings).
4. Restart movie playback once (or switch HDMI input away and back once) so Apple TV picks up the unlocked capabilities.

### Option 2 — 1-Line SSH Command

```sh
sh install.sh
```

Other commands:

```sh
sh install.sh --status        # Read-only status across all HDMI ports
sh install.sh --fix-settings  # Set LG Sound Out = eARC + Pass Through + Bitstream
sh install.sh --disable       # Immediately restore stock 48 kHz EDID
sh install.sh --uninstall     # Restore stock EDID and remove all files
```

---

## Unrooted LG TV + Sonos Guide

1. **Free (`48 kHz` formats, zero extra hardware):** With direct cabling + the checklist above, stock LG OLEDs **already pass `DTS Surround 5.1`, `Dolby Digital 5.1`, streaming `Dolby Atmos`, and `Lossless 7.1 LPCM` directly to Sonos**.
2. **Unlocking `TrueHD Atmos` without rooting:** Place an inline **HDMI 2.1 EDID emulator** on the Apple TV cable (`Apple TV → EDID Emulator → LG HDMI-In`) loaded with a clone of your LG TV's EDID (preserving Dolby Vision) where the CTA-861 LPCM Short Audio Descriptor (`0f 07 07`) is updated to `0f 7f 07` (`8ch 32–192 kHz LPCM`) and the CTA extension block checksum (`0xFF`) is recalculated.
