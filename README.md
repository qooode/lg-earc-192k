# lg-earc-192k

Homebrew Channel app for rooted LG webOS TVs that gets Dolby TrueHD Atmos and Dolby Digital Plus 7.1 through the TV and out over eARC, to a Sonos bar or an AV receiver. No HDMI splitter or EDID emulator in the chain.

Out of the box an LG OLED tells every HDMI source that it only accepts LPCM up to 48 kHz. TrueHD and DD+ 7.1 ride in a carrier that looks like 8-channel 192 kHz audio, so the source (Apple TV 4K in my case) gives up and decodes to PCM. This app patches the LPCM entry in the EDID of each HDMI input so the source is allowed to send the real thing. Video capabilities (4K, 120 Hz, VRR, Dolby Vision, HDR10) are not touched.

It needs root, it runs as root, and it writes to an LG driver interface that isn't a public API. No warranty. If that makes you nervous, read "How it works" and "What it won't do" first.

## Formats

| Format | Stock LG to Sonos over eARC | With the app |
| --- | --- | --- |
| Dolby TrueHD Atmos | falls back to 7.1 PCM | Dolby Atmos (TrueHD) |
| Dolby Digital Plus 7.1 | falls back to PCM | Dolby Digital Plus 7.1 |
| DD+ Atmos (streaming) | Dolby Atmos | Dolby Atmos |
| DTS 5.1 | DTS Surround 5.1 | DTS Surround 5.1 |
| Dolby Digital 5.1 | Dolby Digital 5.1 | Dolby Digital 5.1 |
| DTS-HD MA / DTS:X | 7.1 LPCM on Sonos | 7.1 LPCM on Sonos, bitstream to an AV receiver with AV Receiver Fix on |
| 4K / 120 Hz / Dolby Vision / HDR10 | native | native, unchanged |

What you actually hear still depends on the player app sending that format and the bar or receiver being able to decode it.

## Requirements

- LG webOS TV, rooted, with [Homebrew Channel](https://github.com/webosbrew/webos-homebrew-channel) installed and Root execution enabled in its settings.
- `/proc/lg/hdmi20/port*/edid_file_rw` has to exist. If it doesn't, the app says "This LG TV model does not expose /proc/lg/hdmi20 EDID controls" and does nothing.
- `python3` on the TV. It is looked up on `PATH`, then `/usr/bin/python3`, then `/opt/bin/python3`. The payload sticks to Python 3.5 syntax.
- An eARC sink on the TV's eARC port. Plain ARC is not enough. Sonos Arc, Arc Ultra, Beam Gen 2, or any eARC AV receiver.
- AV Receiver Fix (optional) additionally needs a helper kernel module built for the TV's exact kernel release. One is bundled, for `6.12.44-352` (LG OLED G4 / C4 on webOS 24). On any other kernel the toggle shows as unavailable and everything else works without it. Source and porting notes are in [`kmod/`](kmod/).

## Install

### From the .ipk

Grab `io.earc192k.unlock_1.0.3_all.ipk` from [Releases](../../releases) or from [`dist/`](dist/) and install it with [webOS Dev Manager](https://github.com/webosbrew/dev-manager-desktop), Homebrew Channel, or

```sh
ares-install io.earc192k.unlock_1.0.3_all.ipk
```

Then open "eARC 192 kHz Unlock" from the app list. First launch copies the payload to `/var/lib/earc-192k`, adds a boot hook and turns the unlock on. It then pulses hot-plug detect (HPD) on the connected inputs, which makes the source re-read the EDID as if the cable had been replugged. If the source was asleep, wake it and start playback. If it still sends PCM, press "Reconnect Apple TV HDMI" in the app or unplug the HDMI cable for 3 seconds.

```
size    64914 bytes
sha256  c3a1881f0ef2f41434d9fb6238f01696da309a8be0f2d35e87bd3aa0f0b5fa63
```

### Over SSH

Copy the repo to the TV and run, as root:

```sh
sh install.sh
```

## Settings you need

Cabling: source into any HDMI input other than the eARC one, bar or receiver on the eARC port.

```
Apple TV 4K --> LG HDMI in        LG HDMI eARC --> Sonos / AV receiver
```

On the TV, under Settings > Sound (the "Auto-Fix LG Sound Settings" button in the app sets all four):

| Setting | Value |
| --- | --- |
| Sound Out | HDMI (ARC) Device |
| Advanced > eARC Support | On |
| Advanced > Digital Sound Output | Pass Through |
| Advanced > HDMI Input Audio Format | Bitstream |

On the Apple TV, under Settings > Video and Audio > Audio Format:

| Setting | Value |
| --- | --- |
| Change Format | Off |
| Continuous Audio Connection | Off |

## The app

One screen. Magic Remote pointer works, so do arrow keys and OK.

`TrueHD Atmos & DD+ 7.1 Passthrough` is the main switch and defaults to on. Leave it on for Sonos and any other eARC bar. Switching it off puts the stock EDID back straight away.

`AV Receiver Fix` defaults to off. It is for Denon, Marantz and Yamaha style receivers that play static or show "Multi Ch PCM" when they get TrueHD or DTS-HD this way. While a 192 kHz stream is passing it loads a small kernel module so the receiver treats the stream as bitstream. Leave it off for Sonos. Also switch it off before playing real uncompressed 192 kHz PCM music, because that gets flagged as bitstream too.

`Reconnect Apple TV HDMI` pulses HPD on every connected input except the eARC port, so the source renegotiates and re-reads the EDID. Same effect as pulling the cable. The picture drops for a moment.

`Auto-Fix LG Sound Settings` applies the four TV settings above.

`Refresh Status` re-reads everything. The screen also polls every 5 seconds on its own.

The chip in the top right shows `Active & Ready`, `Standby: <reason>` or `Off (Stock TV Behavior)`. Below that there is a card per HDMI port: whether it's the eARC port, whether it's unlocked, and what signal is on it.

## CLI

```sh
sh install.sh                 # install, unlock, enable on boot
sh install.sh --status        # status, read-only
sh install.sh --json-status   # same as JSON, read-only
sh install.sh --fix-settings  # Sound Out / eARC / Pass Through / Bitstream
sh install.sh --pulse-hpd     # re-trigger the HDMI handshake on connected inputs
sh install.sh --avr-fix-on    # only on kernels with a helper module (6.12.44-352)
sh install.sh --avr-fix-off
sh install.sh --disable       # stock EDID now, stays installed
sh install.sh --uninstall     # stock EDID, remove everything
```

After install the same flags work on `/var/lib/earc-192k/earc_192k.py` directly.

`--status` prints something like this:

```
LG eARC 192 kHz Unlocker v1.0.3
  Enabled: True | Watcher: True | Boot Hook: True | AVR Fix: False
  eARC Port: HDMI 2 (eARC) | LG Settings OK: True
  HDMI 1: 8ch 192 kHz UNLOCKED (format=bitstream) [3840x2160@60Hz DV]
  HDMI 2: eARC Soundbar Out (untouched) (format=bitstream)
  HDMI 3: 8ch 192 kHz UNLOCKED (format=bitstream)
  HDMI 4: 8ch 192 kHz UNLOCKED (format=bitstream)
```

## How it works

For each input the payload reads the EDID from `/proc/lg/hdmi20/portN/edid_file_rw` and checks the header and every block checksum. If anything is off it leaves that port alone.

It then walks the CTA-861 extension blocks for LPCM Short Audio Descriptors. The one with the most channels is raised to 8 channels. Every LPCM descriptor gets all sample rates from 32 to 192 kHz and 16/20/24 bit. On a typical LG that is `0f 07 07` becoming `0f 7f 07`. The block checksum is recalculated, the EDID is written back, and the port is read again to confirm the write took.

A source only reads the EDID when it sees a hot-plug, so after a successful write (and after a revert) the payload pulses HPD on that input if something is plugged into it. This goes through LG's `hdmi20_v4l2` video device: the payload looks through `/sys/class/video4linux`, checks with a get-only `VIDIOC_G_EXT_CTRLS` call that the node answers the HDMI HPD control, and then sends the restart-HPD command with `VIDIOC_S_EXT_CTRLS`. Both 32-bit and 64-bit webOS userlands are handled. If no such node is found nothing is pulsed and you have to replug or restart playback yourself. Upgrading from 1.0.2 or older triggers one pulse on first launch, because those versions unlocked without it.

No other byte changes. Video modes, HDR, VRR and the bitstream descriptors stay as they were.

The patch is only applied while all of this is true, and it is reverted when any of it stops being true:

- the main switch is on
- the TV reports an active eARC link (not ARC, not TV speakers, not Bluetooth). Besides the arccontroller service the payload also accepts `EArcOnOff=On` in `/proc/lgtv-driver/audio/sndout`, because older firmware (webOS 22: C2, and C3 / G3 builds on the same platform) can report a live eARC link as plain ARC
- Sound Out, eARC Support and Pass Through are set as in the tables above (read from the whole `sound` settings category as well as by key, since older firmware doesn't answer the keyed query for all of them)
- the input is not the eARC port
- HDMI Input Audio Format for that input is not PCM
- the input already advertises compressed audio, or the eARC sink reports multichannel support

A watcher daemon compares the EDIDs every few seconds and re-checks the eARC state at least every 30 seconds. So if you switch to headphones or TV speakers the inputs go back to stock, and they are unlocked again when eARC comes back. The eARC port number is asked from the TV instead of assumed, and each port's HDMI number is taken from the physical address in its own EDID, which is why it works on both 3-port and 4-port sets and whichever port carries eARC.

Files on the TV:

| Path | What |
| --- | --- |
| `/var/lib/earc-192k/earc_192k.py` | installed copy of the payload |
| `/var/lib/earc-192k/config.json` | the two switches, cached eARC port |
| `/var/lib/earc-192k/boot.sh` | boot script |
| `/var/lib/webosbrew/init.d/99-earc-192k` | symlink to `boot.sh`, picked up by Homebrew Channel at boot |
| `/run/earc-192k/` | locks, watcher PID, ownership ledger. Gone after a reboot |

## What it won't do

Before each write the payload stores the SHA-256 of the EDID it is about to produce together with the exact three bytes it replaced. It only ever reverts an EDID whose hash matches that record. If the TV regenerates an EDID in the meantime, say because you changed a 4K120, VRR or Dolby Vision setting, the stale record is thrown away and never applied on top of the new EDID.

An input that already advertises 8-channel 192 kHz is skipped and not claimed as ours.

The ledger entry is saved before the EDID write, and every write is verified by reading the port back.

State and runtime directories are created 0700 and must be owned by root. Files are opened with `O_NOFOLLOW`.

The UI can only pass a fixed allow-list of flags to the payload.

Nothing is written to the firmware image. Writes go to the driver's runtime EDID interface and to the app's own files under `/var/lib/earc-192k`.

AV Receiver Fix is the one part that is not plain userland. It loads a kernel module, `earc_avr_flag`, built for one exact kernel release. It is off by default, only loaded while a 192 kHz PCM-carried stream is active, and unloaded when the stream stops or the toggle goes off.

The module calls four functions of LG's eARC audio HAL at fixed addresses, because they are not exported symbols. Before calling anything it compares the first 16 bytes of each function against a fingerprint and refuses to load (`-EINVAL`) on any difference, so a build for the wrong firmware does nothing. It also refuses to load (`-EBUSY`) unless the eARC link is already running at the requested sample rate. On unload it puts the saved HAL state back, unless webOS has already moved the transmitter on to another stream. What it changes is the IEC 60958 channel status: the non-audio bit is set and, for 8-channel 192 kHz, the HBR frame rate is signalled.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Standby: Waiting for active eARC connection | The sink is on ARC, not eARC, or it is off. eARC Support has to be On and the cable has to be in the TV's eARC port. |
| Standby: LG Pass-Through setting needed | Press Auto-Fix LG Sound Settings. |
| Standby: HDMI Input Audio Format is set to PCM | Same button. It sets every input to Bitstream. |
| Ports say Ready, source still sends PCM | Press Reconnect Apple TV HDMI, or unplug the HDMI cable for 3 seconds. Then check the two Apple TV settings. |
| "Homebrew Channel root service unavailable" or "Enable Root execution" | Enable Root execution in Homebrew Channel settings, reboot the TV. |
| "This LG TV model does not expose /proc/lg/hdmi20 EDID controls" | This firmware has no interface the app can use. |
| AV receiver plays static on TrueHD or DTS-HD | That is what AV Receiver Fix is for. It needs a helper module for your kernel. Only `6.12.44-352` is bundled. |
| AV Receiver Fix says "Sonos Mode" and is greyed out | No helper module for this kernel. `--json-status` shows it under `kernelRelease`. See [`kmod/PORTING.md`](kmod/PORTING.md) for adding one. |
| Stopped working after a firmware update | Open the app once. The main unlock has no kernel dependency. AV Receiver Fix needs a module built for the new kernel. |

For bug reports, attach the output of `sh install.sh --json-status` plus TV model and webOS version.

## Changelog

**1.0.3**

- HDMI handshake is refreshed automatically (HPD pulse) whenever an input is unlocked or reverted, and once when upgrading from 1.0.2 or older. No more replugging the cable.
- New "Reconnect Apple TV HDMI" button, and `--pulse-hpd` on the command line.
- eARC detection falls back to `/proc/lgtv-driver/audio/sndout`, and sound settings are read by full category, so webOS 22 sets (C2 / C3 / G3) no longer show an active eARC link as ARC.

**1.0.2**

- First public release.

## Uninstall

Any of these puts the stock EDID back and removes the boot hook and all installed files:

- delete the app from the home screen. The package's `prerm` hook runs the cleanup. If the TV skips the hook, the watcher or the next boot notices the app is gone and cleans up then.
- `sh install.sh --uninstall`
- `python3 /var/lib/earc-192k/earc_192k.py --uninstall`

To turn it off but keep it installed, use the main switch or `--disable`.

## Building

`build_ipk.py` only needs Python 3. No webOS SDK, no `ares-package`.

```sh
python3 build_ipk.py
```

Output goes to `dist/`:

- `io.earc192k.unlock_<version>_all.ipk`
- `io.earc192k.unlock.manifest.json` with the exact `ipkSize` and `sha256`
- `icon130.png`

Timestamps, owners and member order in the archives are fixed, so the same inputs produce the same SHA-256 on the same Python and zlib. A different zlib can compress differently and give another hash for identical contents. The build aborts if `version` in `app/appinfo.json` and `VERSION` in `app/payload/earc_192k.py` differ.

```
app/
  appinfo.json
  index.html                     TV UI
  icon80.png  icon130.png  splash.png
  payload/
    earc_192k.py                 everything that runs on the TV
    earc_avr_flag_<kernel>.ko    AV Receiver Fix modules, built from kmod/
kmod/
  earc_avr_flag.c                module source (GPL-2.0-only)
  targets/<kernel>.h             addresses and fingerprints per kernel build
  build_ko.py                    builds and ABI-checks the .ko with clang
  PORTING.md                     how to add another kernel
  COPYING                        GPL-2.0 text
build_ipk.py                     packager
install.sh                       SSH installer / controller
dist/                            built package and manifest
```

### Kernel module

Only needed if you change `kmod/` or add a kernel. Requires LLVM `clang`, `llvm-readelf` and `llvm-nm` (`brew install llvm` on macOS, `apt install clang llvm` on Debian/Ubuntu). No LG kernel tree is needed.

```sh
python3 kmod/build_ko.py
python3 build_ipk.py
```

`build_ko.py` compiles `earc_avr_flag.c` once per header in `kmod/targets/`, writes `earc_avr_flag_<uname -r>.ko` into `app/payload/`, and checks the `struct module` size, the init/exit offsets, the vermagic string, and that the only unresolved kernel symbols are `param_set_uint` and `param_get_uint`. [`kmod/PORTING.md`](kmod/PORTING.md) describes how to collect the addresses and fingerprints for another LG kernel.

## No root?

The 48 kHz formats need nothing. With the cabling and settings above, a stock LG already passes DTS 5.1, Dolby Digital 5.1, streaming Atmos (DD+) and 7.1 LPCM to Sonos.

TrueHD Atmos without root takes an inline HDMI 2.1 EDID emulator between source and TV, loaded with a copy of your TV's EDID where the LPCM Short Audio Descriptor is changed from `0f 07 07` to `0f 7f 07` and the CTA extension block checksum is recalculated. Same edit this app makes.

## License

The app, payload and build scripts are [MIT](LICENSE), (c) 2026 Open eARC Contributors. The kernel module source in `kmod/` is GPL-2.0-only, see [`kmod/COPYING`](kmod/COPYING).

Not affiliated with or endorsed by LG, Apple, Sonos, Dolby or DTS. Trademarks belong to their owners.
