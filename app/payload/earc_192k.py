#!/usr/bin/env python3
"""
LG webOS eARC 192 kHz Passthrough Unlocker (earc_192k.py)
Compatible with Python 3.5+ across webOS 4.5 through webOS 26 (zero f-strings).
"""
import errno
import fcntl
import glob
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import time

VERSION = "1.0.3"
APP_ID = "io.earc192k.unlock"
STATE_DIR = "/var/lib/earc-192k"
RUN_PRIMARY = "/run/earc-192k"
RUN_FALLBACK = "/var/lib/earc-192k/run"
INIT_HOOK = "/var/lib/webosbrew/init.d/99-earc-192k"
AVR_MOD_NAME = "earc_avr_flag"


def ensure_secure_dir(path):
    parent = os.path.dirname(path)
    if parent and not os.path.exists(parent):
        try:
            os.makedirs(parent, 0o755)
        except OSError:
            pass
    if not os.path.exists(path):
        os.mkdir(path, 0o700)
    st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != 0:
        raise RuntimeError("Insecure runtime directory: %s" % path)
    if (st.st_mode & 0o777) != 0o700:
        os.chmod(path, 0o700)
    return path


def get_run_dir():
    for candidate in (RUN_PRIMARY, RUN_FALLBACK):
        try:
            return ensure_secure_dir(candidate)
        except Exception:
            continue
    raise RuntimeError("Unable to establish root-owned runtime directory")


def open_secure_write(path):
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(path, flags, 0o600)
    return os.fdopen(fd, "wb")


def atomic_write_json(path, obj):
    tmp = path + ".tmp.%d" % os.getpid()
    raw = (json.dumps(obj, indent=2, sort_keys=True) + "\n").encode("utf-8")
    with open_secure_write(tmp) as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_json(path, default_val):
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != 0:
            return default_val
        with open(path, "rb") as f:
            return json.loads(f.read().decode("utf-8"))
    except Exception:
        return default_val


class TxLock(object):
    def __init__(self):
        self.fd = None

    def __enter__(self):
        rdir = get_run_dir()
        lpath = os.path.join(rdir, "sync.lock")
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        self.fd = os.open(lpath, flags, 0o600)
        fcntl.flock(self.fd, fcntl.LOCK_EX)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.fd is not None:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_UN)
            finally:
                os.close(self.fd)
                self.fd = None


def load_config():
    cfg_path = os.path.join(STATE_DIR, "config.json")
    cfg = read_json(cfg_path, {})
    if not isinstance(cfg, dict):
        cfg = {}
    return {
        "enabled": bool(cfg.get("enabled", True)),
        "avrFixEnabled": bool(cfg.get("avrFixEnabled", False)),
        "cachedArcPort": cfg.get("cachedArcPort", None),
        "appOrigin": cfg.get("appOrigin", ""),
    }


def save_config(cfg):
    ensure_secure_dir(STATE_DIR)
    atomic_write_json(os.path.join(STATE_DIR, "config.json"), cfg)


def load_ledger():
    rdir = get_run_dir()
    data = read_json(os.path.join(rdir, "ledger.json"), {})
    return data if isinstance(data, dict) else {}


def save_ledger(ledger):
    rdir = get_run_dir()
    atomic_write_json(os.path.join(rdir, "ledger.json"), ledger)


def luna_call(uri, payload=None, timeout_sec=2.5):
    cmd = ["/usr/bin/luna-send", "-n", "1", uri, json.dumps(payload or {})]
    try:
        out = subprocess.check_output(cmd, stderr=subprocess.DEVNULL, timeout=timeout_sec).decode(
            "utf-8", errors="replace"
        )
        for line in reversed(out.strip().splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                return json.loads(line)
    except Exception:
        pass
    return {}


def parse_arc_port_int(val):
    if isinstance(val, bool):
        return None
    if isinstance(val, int) and 1 <= val <= 8:
        return val
    if isinstance(val, str) and val.strip().isdigit():
        n = int(val.strip())
        if 1 <= n <= 8:
            return n
    return None


def read_driver_earc_on():
    try:
        with open("/proc/lgtv-driver/audio/sndout", "r", errors="replace") as f:
            txt = f.read(4096).replace(" ", "")
        return "EArcOnOff=On" in txt
    except OSError:
        return False


def is_earc_link_active(topo):
    return topo.get("activation", "").lower() == "earc" or bool(topo.get("driverEarcOn"))


def get_earc_topology(cfg, persist_cache=False):
    edid_info = luna_call("luna://com.webos.service.arccontroller/getARCEDIDInfo", {})
    arc_state = luna_call("luna://com.webos.service.arccontroller/getARCState", {})
    snd_cat = luna_call(
        "luna://com.webos.service.settings/getSystemSettings",
        {"category": "sound"},
    ).get("settings", {})
    snd_named = luna_call(
        "luna://com.webos.service.settings/getSystemSettings",
        {"category": "sound", "keys": ["soundOutput", "soundOutputDigital", "eArcSupport"]},
    ).get("settings", {})
    snd = {}
    if isinstance(snd_cat, dict):
        snd.update(snd_cat)
    if isinstance(snd_named, dict):
        snd.update(snd_named)
    hdmi_fmt = (
        luna_call(
            "luna://com.webos.service.settings/getSystemSettings",
            {"category": "option", "keys": ["hdmiInputAudioFormat"]},
        )
        .get("settings", {})
        .get("hdmiInputAudioFormat", {})
    )
    if not isinstance(hdmi_fmt, dict):
        hdmi_fmt = {}

    arc_port = parse_arc_port_int(edid_info.get("arcHDMIPort"))
    if arc_port is None:
        arc_port = parse_arc_port_int(arc_state.get("arcHDMIPort"))
    if arc_port is not None and cfg.get("cachedArcPort") != arc_port:
        cfg["cachedArcPort"] = arc_port
        if persist_cache:
            try:
                fresh = load_config()
                fresh["cachedArcPort"] = arc_port
                save_config(fresh)
            except Exception:
                pass
    elif arc_port is None:
        arc_port = parse_arc_port_int(cfg.get("cachedArcPort"))

    driver_earc = read_driver_earc_on()
    activation = str(arc_state.get("arcActivation", "") or "").strip()
    if driver_earc and activation.lower() != "earc":
        activation = "eARC"
    caps = arc_state.get("earcCapability", [])
    adv = arc_state.get("advancedEarcCapability", [])
    sink_multich = False
    if isinstance(caps, list):
        for c in caps:
            if str(c).upper() in ("AC3", "DD", "EAC3", "DD+", "TRUEHD", "MAT", "MAT2PCM", "DTS", "DTSHD", "DTSHD_MA"):
                sink_multich = True
    if isinstance(adv, list):
        for item in adv:
            if isinstance(item, dict) and int(item.get("maxChannelNumber", 0) or 0) > 2:
                sink_multich = True

    return {
        "arcPort": arc_port,
        "topologyReady": arc_port is not None,
        "activation": activation,
        "driverEarcOn": driver_earc,
        "snd": snd,
        "hdmiFmt": hdmi_fmt,
        "sinkMultichannel": sink_multich,
    }


def discover_ports():
    paths = sorted(glob.glob("/proc/lg/hdmi20/port[0-9]/edid_file_rw"))
    out = []
    for p in paths:
        m = re.search(r"/port(\d+)/edid_file_rw$", p)
        if m:
            out.append((int(m.group(1)), p))
    return out


def parse_edid_text(raw_bytes):
    tokens = raw_bytes.decode("ascii", errors="ignore").split()
    if len(tokens) not in (256, 512):
        return None
    try:
        edid = bytearray(int(t, 16) for t in tokens)
    except ValueError:
        return None
    if any(b < 0 or b > 255 for b in edid):
        return None
    if edid[0:8] != bytearray(b"\x00\xff\xff\xff\xff\xff\xff\x00"):
        return None
    max_blocks = len(edid) // 128
    declared_blocks = min(max_blocks, 1 + edid[0x7E])
    if declared_blocks < 2:
        return None
    for blk in range(declared_blocks):
        base = blk * 128
        if (sum(edid[base : base + 128]) & 0xFF) != 0:
            return None
    return edid


def format_edid_text(edid):
    rows = len(edid) // 16
    lines = []
    for r in range(rows):
        chunk = edid[r * 16 : (r + 1) * 16]
        lines.append(" ".join("0x%02x" % b for b in chunk) + "\n")
    return "".join(lines).encode("ascii")


def inspect_edid_cta(edid):
    """Scan all valid CTA-861 extension blocks for LPCM SADs, bitstream SADs, and HDMI physical port."""
    max_blocks = len(edid) // 128
    declared_blocks = min(max_blocks, 1 + edid[0x7E])
    lpcm_sads = []  # list of (block_index, byte_offset, ch_count, rate_mask, depth_mask)
    has_compressed = False
    phys_port = None

    for blk in range(1, declared_blocks):
        base = blk * 128
        if edid[base] != 0x02:
            continue
        dtd_off = edid[base + 2]
        if dtd_off < 4 or dtd_off > 127:
            continue
        pos = base + 4
        end = base + dtd_off
        while pos < end:
            tag = (edid[pos] >> 5) & 0x07
            blen = edid[pos] & 0x1F
            if pos + 1 + blen > end:
                break
            if tag == 1:  # Audio Data Block
                for s in range(pos + 1, pos + 1 + blen - 2, 3):
                    fmt_code = (edid[s] >> 3) & 0x0F
                    if fmt_code == 1:
                        ch = (edid[s] & 0x07) + 1
                        lpcm_sads.append((blk, s, ch, edid[s + 1], edid[s + 2]))
                    elif fmt_code in (2, 7, 10, 11, 12):
                        has_compressed = True
            elif tag == 3 and blen >= 5:  # Vendor-Specific Data Block
                # HDMI Licensing LLC OUI 00-0C-03 -> physical address A.B.C.D at pos+4, pos+5
                if edid[pos + 1] == 0x03 and edid[pos + 2] == 0x0C and edid[pos + 3] == 0x00:
                    a_nibble = (edid[pos + 4] >> 4) & 0x0F
                    if 1 <= a_nibble <= 8:
                        phys_port = a_nibble
            pos += 1 + blen

    unlocked_192k = any(ch >= 8 and (rates & 0x40) != 0 for (_, _, ch, rates, _) in lpcm_sads)
    return {
        "lpcmSads": lpcm_sads,
        "hasBitstreamSads": has_compressed,
        "unlocked192k": unlocked_192k,
        "physPort": phys_port,
    }


def recompute_block_checksum(edid, blk_idx):
    base = blk_idx * 128
    edid[base + 127] = (256 - (sum(edid[base : base + 127]) & 0xFF)) & 0xFF


def write_edid_atomic(proc_path, payload_bytes):
    fd = os.open(proc_path, os.O_WRONLY)
    try:
        written = os.write(fd, payload_bytes)
        return written == len(payload_bytes)
    finally:
        os.close(fd)


def earc_settings_valid(topo):
    snd = topo["snd"]
    earc_on = snd.get("eArcSupport") in ("on", True, "true", 1, "1")
    return (
        snd.get("soundOutput") == "external_arc"
        and earc_on
        and snd.get("soundOutputDigital") == "passThrough"
    )


def compute_edid_unlock_patch(edid, lpcm_sads):
    """Return (patched_edid_copy, edits) without mutating input edid."""
    patched = bytearray(edid)
    edits = []
    touched_blocks = set()
    best_sad = max(lpcm_sads, key=lambda item: item[2])
    for blk, off, ch, rates, depths in lpcm_sads:
        orig_3 = bytes(patched[off : off + 3])
        new_b0 = 0x0F if (off == best_sad[1]) else patched[off]
        new_b1 = rates | 0x7F
        new_b2 = depths | 0x07
        if (new_b0, new_b1, new_b2) != (orig_3[0], orig_3[1], orig_3[2]):
            edits.append([off, "".join("%02x" % b for b in orig_3)])
            patched[off] = new_b0
            patched[off + 1] = new_b1
            patched[off + 2] = new_b2
            touched_blocks.add(blk)
    for blk in touched_blocks:
        recompute_block_checksum(patched, blk)
    return patched, edits


V4L2_CID_EXT_HDMI_HPD = 0x00985909
_CACHED_HPD_V4L2 = None


def _v4l2_ext_ioctl(fd, is_set, which_val, port_1based, hpd_cmd):
    import ctypes

    payload = ctypes.create_string_buffer(struct.pack("<ii", int(port_1based), int(hpd_cmd)), 8)
    payload_addr = ctypes.addressof(payload)
    # struct v4l2_ext_control is packed (20 bytes on both 32-bit ARM and 64-bit ARM64)
    ext_ctrl = ctypes.create_string_buffer(
        struct.pack("<IIIQ", V4L2_CID_EXT_HDMI_HPD, 8, 0, payload_addr), 20
    )
    ctrl_addr = ctypes.addressof(ext_ctrl)
    ptr_sz = ctypes.sizeof(ctypes.c_void_p)
    nr = 72 if is_set else 71  # VIDIOC_S_EXT_CTRLS=72, VIDIOC_G_EXT_CTRLS=71
    if ptr_sz == 8:
        ext_ctrls = bytearray(struct.pack("<IIIiIIQ", which_val, 1, 0, 0, 0, 0, ctrl_addr))
        ioc = (3 << 30) | (32 << 16) | (ord("V") << 8) | nr
    else:
        ext_ctrls = bytearray(struct.pack("<IIIiII", which_val, 1, 0, 0, 0, ctrl_addr & 0xFFFFFFFF))
        ioc = (3 << 30) | (24 << 16) | (ord("V") << 8) | nr
    fcntl.ioctl(fd, ioc, ext_ctrls, True)


def discover_hdmi_v4l2_hpd():
    """Find and read-only verify LG's hdmi20_v4l2 node supporting V4L2_CID_EXT_HDMI_HPD."""
    global _CACHED_HPD_V4L2
    if _CACHED_HPD_V4L2 is not None:
        return _CACHED_HPD_V4L2

    preferred = []
    fallback = []
    for npath in sorted(glob.glob("/sys/class/video4linux/video*/name")):
        vname = os.path.basename(os.path.dirname(npath))
        dev_path = "/dev/%s" % vname
        try:
            st = os.lstat(dev_path)
            if not stat.S_ISCHR(st.st_mode):
                continue
            label = open(npath, "r", errors="ignore").read(64).strip().lower()
        except OSError:
            continue
        if "earc" in label or "cec" in label:
            continue
        if "hdmi" in label or label in ("o20", "e60", "o22", "m23", "o24", "o26"):
            preferred.append(dev_path)
        else:
            fallback.append(dev_path)

    for dev_path in preferred + fallback:
        fd = None
        try:
            fd = os.open(dev_path, os.O_RDWR | os.O_NONBLOCK)
            for which_val in (0, 0x00980000):
                try:
                    # Strictly read-only VIDIOC_G_EXT_CTRLS probe on port 1
                    _v4l2_ext_ioctl(fd, False, which_val, 1, 0)
                    _CACHED_HPD_V4L2 = (dev_path, which_val)
                    return _CACHED_HPD_V4L2
                except Exception:
                    continue
        except OSError:
            pass
        finally:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass

    _CACHED_HPD_V4L2 = ("", 0)
    return _CACHED_HPD_V4L2


def pulse_port_hpd(port_idx):
    """Trigger LG's native HDMI20_Module_Set_RestartHPD(port_idx) via V4L2_CID_EXT_HDMI_HPD."""
    dev_path, which_val = discover_hdmi_v4l2_hpd()
    if not dev_path:
        return False
    fd = None
    try:
        fd = os.open(dev_path, os.O_RDWR | os.O_NONBLOCK)
        _v4l2_ext_ioctl(fd, True, which_val, int(port_idx) + 1, 2)
        return True
    except Exception:
        return False
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def pulse_connected_inputs(topo=None, cfg=None):
    """Pulse HPD on connected non-eARC HDMI inputs so source devices re-read unlocked EDID."""
    if cfg is None:
        cfg = load_config()
    if topo is None:
        topo = get_earc_topology(cfg, persist_cache=False)
    pulsed = []
    for port_idx, rw_path in discover_ports():
        try:
            edid = parse_edid_text(open(rw_path, "rb").read())
        except OSError:
            edid = None
        if edid is None:
            continue
        meta = inspect_edid_cta(edid)
        hdmi_label = meta["physPort"] if meta["physPort"] is not None else (port_idx + 1)
        if topo["topologyReady"] and hdmi_label == topo["arcPort"]:
            continue
        vid = read_port_video_status(port_idx)
        if vid["has5v"] or vid["connected"]:
            if pulse_port_hpd(port_idx):
                pulsed.append("HDMI %d" % hdmi_label)
    return pulsed


def sync_ports(cfg, topo=None, pulse_hpd=True):
    """Apply or revert owned 192 kHz EDID edits safely under TxLock."""
    ports = discover_ports()
    if not ports:
        return []
    if topo is None:
        topo = get_earc_topology(cfg, persist_cache=True)

    ledger = load_ledger()
    changed_labels = []

    earc_ready = (
        topo["topologyReady"]
        and earc_settings_valid(topo)
        and is_earc_link_active(topo)
    )

    for port_idx, rw_path in ports:
        key = "port%d" % port_idx
        try:
            raw = open(rw_path, "rb").read()
        except OSError:
            continue
        edid = parse_edid_text(raw)
        if edid is None:
            continue

        cur_hash = hashlib.sha256(bytes(edid)).hexdigest()
        meta = inspect_edid_cta(edid)
        hdmi_label = meta["physPort"] if meta["physPort"] is not None else (port_idx + 1)
        is_earc_port = topo["topologyReady"] and (hdmi_label == topo["arcPort"])
        fmt_setting = str(topo["hdmiFmt"].get("hdmi%d" % hdmi_label, "bitstream") or "bitstream").lower()

        want_unlock = (
            bool(cfg.get("enabled", True))
            and earc_ready
            and (not is_earc_port)
            and (fmt_setting != "pcm")
            and bool(meta["lpcmSads"])
            and (meta["hasBitstreamSads"] or topo["sinkMultichannel"])
        )

        owned = ledger.get(key)
        is_owned_current = isinstance(owned, dict) and owned.get("patchedSha256") == cur_hash

        if want_unlock:
            if is_owned_current or meta["unlocked192k"]:
                continue
            patched_edid, edits = compute_edid_unlock_patch(edid, meta["lpcmSads"])
            if not edits:
                continue
            patched_hash = hashlib.sha256(bytes(patched_edid)).hexdigest()
            # Persist write-ahead ownership record BEFORE writing EDID to /proc
            ledger[key] = {
                "patchedSha256": patched_hash,
                "origSha256": cur_hash,
                "edits": edits,
            }
            save_ledger(ledger)
            wrote_ok = False
            try:
                wrote_ok = write_edid_atomic(rw_path, format_edid_text(patched_edid))
            except OSError:
                wrote_ok = False
            rb_hash = ""
            try:
                rb = parse_edid_text(open(rw_path, "rb").read())
                if rb is not None:
                    rb_hash = hashlib.sha256(bytes(rb)).hexdigest()
            except OSError:
                pass
            if wrote_ok and rb_hash == patched_hash:
                changed_labels.append("HDMI %d" % hdmi_label)
                if pulse_hpd:
                    vid = read_port_video_status(port_idx)
                    if vid["has5v"] or vid["connected"]:
                        pulse_port_hpd(port_idx)
            elif rb_hash == cur_hash:
                del ledger[key]
                save_ledger(ledger)
        else:
            # Revert ONLY edits demonstrably owned by us on this exact EDID generation
            if not is_owned_current:
                if key in ledger:
                    del ledger[key]
                    save_ledger(ledger)
                continue
            touched_blocks = set()
            valid_revert = True
            for pair in owned.get("edits", []):
                if not isinstance(pair, list) or len(pair) != 2:
                    valid_revert = False
                    break
                off = int(pair[0])
                orig_bytes = bytearray.fromhex(str(pair[1]))
                if off < 128 or off + 3 > len(edid) or len(orig_bytes) != 3:
                    valid_revert = False
                    break
                edid[off : off + 3] = orig_bytes
                touched_blocks.add(off // 128)
            if not (valid_revert and touched_blocks):
                continue
            for blk in touched_blocks:
                recompute_block_checksum(edid, blk)
            expected_rev_hash = hashlib.sha256(bytes(edid)).hexdigest()
            wrote_ok = False
            try:
                wrote_ok = write_edid_atomic(rw_path, format_edid_text(edid))
            except OSError:
                wrote_ok = False
            rb_hash = ""
            try:
                rb = parse_edid_text(open(rw_path, "rb").read())
                if rb is not None:
                    rb_hash = hashlib.sha256(bytes(rb)).hexdigest()
            except OSError:
                pass
            if wrote_ok and rb_hash == expected_rev_hash:
                del ledger[key]
                save_ledger(ledger)
                changed_labels.append("HDMI %d" % hdmi_label)
                if pulse_hpd:
                    vid = read_port_video_status(port_idx)
                    if vid["has5v"] or vid["connected"]:
                        pulse_port_hpd(port_idx)

    return changed_labels


def avr_ko_path(script_dir):
    rel = os.uname()[2] if hasattr(os, "uname") else ""
    candidate = os.path.join(script_dir, "earc_avr_flag_%s.ko" % rel)
    if os.path.isfile(candidate):
        return candidate
    installed = os.path.join(STATE_DIR, "earc_avr_flag_%s.ko" % rel)
    if os.path.isfile(installed):
        return installed
    return None


def avr_module_loaded():
    try:
        with open("/proc/modules", "r") as f:
            for line in f:
                if line.split()[0] == AVR_MOD_NAME:
                    return True
    except OSError:
        pass
    return False


def unload_avr_module():
    if avr_module_loaded():
        try:
            subprocess.call(["/sbin/rmmod", AVR_MOD_NAME], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass


def read_active_hdmi_audio():
    out = {}
    try:
        with open("/proc/lgtv-driver/audio/hdmi", "r", errors="replace") as f:
            for line in f:
                if "=" in line:
                    k, v = line.split("=", 1)
                    out[k.strip()] = v.strip()
    except OSError:
        pass
    rate_str = out.get("SamplingRate", "0")
    m = re.search(r"\d+", rate_str)
    rate = int(m.group(0)) if m else 0
    return {"codec": out.get("Codec", ""), "sampleRate": rate}


def read_output_arc_channels():
    for p in glob.glob("/proc/aaudio/processors/dsp1/output_arc/*/prop"):
        try:
            with open(p, "r", errors="replace") as f:
                txt = f.read(4096)
            m = re.search(r"^stride-shift=\(int\)(\d+)", txt, re.M)
            if m:
                shift = int(m.group(1))
                if shift >= 5:
                    return 8
                if shift == 3:
                    return 2
        except OSError:
            pass
    return 0


def sync_avr_flag(cfg, script_dir, active_state, earc_ready):
    """Manage optional AVR Bitstream Flag module during 192 kHz eARC passthrough."""
    ko = avr_ko_path(script_dir)
    if (
        not earc_ready
        or not cfg.get("avrFixEnabled", False)
        or not cfg.get("enabled", True)
        or ko is None
    ):
        if avr_module_loaded():
            unload_avr_module()
        active_state["channels"] = 0
        return

    aud = read_active_hdmi_audio()
    if aud["sampleRate"] == 192000 and aud["codec"] == "PCM":
        ch = read_output_arc_channels()
        if ch in (2, 8):
            if (not avr_module_loaded()) or active_state.get("channels") != ch:
                unload_avr_module()
                rc = subprocess.call(
                    ["/sbin/insmod", ko, "channels=%d" % ch, "rate=192000"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if rc == 0:
                    active_state["channels"] = ch
        return

    if avr_module_loaded():
        unload_avr_module()
        active_state["channels"] = 0


def proc_starttime(pid):
    try:
        with open("/proc/%d/stat" % pid, "r") as f:
            raw = f.read()
        after_comm = raw.rsplit(")", 1)[1].split()
        return after_comm[19]
    except Exception:
        return None


def watcher_pid_info():
    try:
        rdir = get_run_dir()
        pfile = os.path.join(rdir, "watch.pid")
        st = os.lstat(pfile)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != 0:
            return None
        parts = open(pfile, "r").read().strip().split()
        if len(parts) != 2:
            return None
        pid = int(parts[0])
        expected_start = parts[1]
        if pid <= 1:
            return None
        if proc_starttime(pid) != expected_start:
            return None
        cmd = open("/proc/%d/cmdline" % pid, "rb").read().decode("utf-8", errors="ignore")
        if "earc_192k.py" not in cmd:
            return None
        return pid
    except Exception:
        return None


def find_running_watcher_pids():
    my_pid = os.getpid()
    pids = []
    p_from_file = watcher_pid_info()
    if p_from_file is not None and p_from_file != my_pid:
        pids.append(p_from_file)
    for cpath in glob.glob("/proc/[0-9]*/cmdline"):
        try:
            pid = int(cpath.split("/")[2])
            if pid <= 1 or pid == my_pid or pid in pids:
                continue
            st = os.lstat(cpath)
            if st.st_uid != 0:
                continue
            raw = open(cpath, "rb").read().decode("utf-8", errors="ignore")
            if "earc_192k.py" in raw and "--watch-daemon" in raw:
                pids.append(pid)
        except Exception:
            continue
    return pids


def stop_watcher():
    pids = find_running_watcher_pids()
    for pid in pids:
        try:
            os.kill(pid, 15)
        except OSError:
            pass
    if pids:
        for _ in range(15):
            if not find_running_watcher_pids():
                break
            time.sleep(0.1)
    for pfile in (os.path.join(get_run_dir(), "watch.pid"), "/tmp/earc-192k-watch.pid"):
        try:
            if os.path.lexists(pfile):
                st = os.lstat(pfile)
                if st.st_uid == 0 and stat.S_ISREG(st.st_mode):
                    os.unlink(pfile)
        except Exception:
            pass


def migrate_legacy_v1_state():
    """Adopt v1.0.0/v1.0.1 /tmp backup ownership into v1.0.2 ledger without overwriting newer EDIDs."""
    legacy_dir = "/tmp/earc-192k-stock"
    try:
        st = os.lstat(legacy_dir)
    except OSError:
        return
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != 0:
        return
    ledger = load_ledger()
    dirty = False
    for port_idx, rw_path in discover_ports():
        key = "port%d" % port_idx
        bfile = os.path.join(legacy_dir, "%s.edid" % key)
        if key in ledger:
            continue
        try:
            bst = os.lstat(bfile)
            if not stat.S_ISREG(bst.st_mode) or bst.st_uid != 0:
                continue
            stock_edid = parse_edid_text(open(bfile, "rb").read())
            cur_edid = parse_edid_text(open(rw_path, "rb").read())
            if stock_edid is None or cur_edid is None or len(stock_edid) != len(cur_edid):
                continue
            stock_meta = inspect_edid_cta(stock_edid)
            if not stock_meta["lpcmSads"]:
                continue
            sim_patched, edits = compute_edid_unlock_patch(stock_edid, stock_meta["lpcmSads"])
            # Only adopt ownership if current live EDID is the exact patch of this backup generation
            if edits and sim_patched == cur_edid:
                ledger[key] = {
                    "patchedSha256": hashlib.sha256(bytes(cur_edid)).hexdigest(),
                    "origSha256": hashlib.sha256(bytes(stock_edid)).hexdigest(),
                    "edits": edits,
                }
                dirty = True
        except Exception:
            continue
    if dirty:
        save_ledger(ledger)
    shutil.rmtree(legacy_dir, ignore_errors=True)


def start_watcher_bg(target_py):
    if watcher_pid_info() is not None:
        return
    py_exe = sys.executable or "/usr/bin/python3"
    subprocess.Popen(
        [py_exe, target_py, "--watch-daemon"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    for _ in range(10):
        if watcher_pid_info() is not None:
            break
        time.sleep(0.1)


def optimize_lg_settings(ports_meta, cfg):
    luna_call(
        "luna://com.webos.service.settings/setSystemSettings",
        {"category": "sound", "settings": {"soundOutput": "external_arc"}},
    )
    time.sleep(0.25)
    luna_call(
        "luna://com.webos.service.settings/setSystemSettings",
        {
            "category": "sound",
            "settings": {"eArcSupport": "on", "soundOutputDigital": "passThrough"},
        },
    )
    topo = get_earc_topology(cfg)
    existing_keys = list(topo["hdmiFmt"].keys())
    if not existing_keys:
        existing_keys = ["hdmi%d" % p["hdmi"] for p in ports_meta]
    fmt_map = {}
    for k in existing_keys:
        if re.match(r"^hdmi\d+$", str(k)):
            fmt_map[str(k)] = "bitstream"
    if fmt_map:
        luna_call(
            "luna://com.webos.service.settings/setSystemSettings",
            {"category": "option", "settings": {"hdmiInputAudioFormat": fmt_map}},
        )


def read_port_video_status(port_idx):
    status_path = "/proc/lg/hdmi20/port%d/status" % port_idx
    info = {"connected": False, "has5v": False, "resolution": "", "dolbyVision": False}
    try:
        with open(status_path, "r", errors="replace") as f:
            head = "".join(f.readline() for _ in range(26))
        if re.search(r"is5Vconnected\[1\]|connected:\s*on\b|PHY\s+Lock\[1\]", head, re.I):
            info["has5v"] = True
        m_dv = re.search(r"Dolby HDR Info\[(\d+)\]", head)
        if m_dv and int(m_dv.group(1)) > 0:
            info["dolbyVision"] = True
        m_sig = re.search(
            r"\[Stable Sync Info\][\s\S]*?Sig:\[(\d+)\]\(\d+\)x\[(\d+)\]\(\d+\)@\[(\d+)\]Hz",
            head,
        )
        if m_sig and int(m_sig.group(1)) > 0:
            info["connected"] = True
            info["has5v"] = True
            info["resolution"] = "%sx%s@%sHz" % (m_sig.group(1), m_sig.group(2), m_sig.group(3))
    except OSError:
        pass
    return info


def ensure_installed(script_path, from_app=False):
    ensure_secure_dir(STATE_DIR)
    src_dir = os.path.dirname(os.path.abspath(script_path))
    target_py = os.path.join(STATE_DIR, "earc_192k.py")
    changed_code = False

    src_bytes = open(script_path, "rb").read()
    old_bytes = b""
    if os.path.isfile(target_py):
        try:
            old_bytes = open(target_py, "rb").read()
        except OSError:
            old_bytes = b""

    if src_bytes != old_bytes:
        changed_code = True
        tmp = target_py + ".tmp.%d" % os.getpid()
        with open_secure_write(tmp) as f:
            f.write(src_bytes)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o755)
        os.replace(tmp, target_py)

    # Copy any bundled exact-kernel AVR helper .ko files
    for ko_file in glob.glob(os.path.join(src_dir, "earc_avr_flag_*.ko")):
        dst_ko = os.path.join(STATE_DIR, os.path.basename(ko_file))
        ko_bytes = open(ko_file, "rb").read()
        if not os.path.isfile(dst_ko) or open(dst_ko, "rb").read() != ko_bytes:
            tmp_ko = dst_ko + ".tmp.%d" % os.getpid()
            with open_secure_write(tmp_ko) as f:
                f.write(ko_bytes)
            os.chmod(tmp_ko, 0o600)
            os.replace(tmp_ko, dst_ko)

    py_exe = sys.executable or "/usr/bin/python3"
    boot_sh = os.path.join(STATE_DIR, "boot.sh")
    boot_txt = "#!/bin/sh\n'%s' '%s' --boot >/dev/null 2>&1\n" % (
        py_exe.replace("'", "'\\''"),
        target_py.replace("'", "'\\''"),
    )
    tmp_sh = boot_sh + ".tmp.%d" % os.getpid()
    with open_secure_write(tmp_sh) as f:
        f.write(boot_txt.encode("utf-8"))
    os.chmod(tmp_sh, 0o755)
    os.replace(tmp_sh, boot_sh)

    if os.path.isdir("/var/lib/webosbrew/init.d"):
        try:
            if os.path.lexists(INIT_HOOK):
                os.unlink(INIT_HOOK)
            os.symlink(boot_sh, INIT_HOOK)
        except OSError:
            pass

    cfg = load_config()
    if from_app or APP_ID in script_path:
        origin = os.path.abspath(script_path)
    else:
        prev_origin = cfg.get("appOrigin", "")
        origin = prev_origin if (prev_origin and os.path.exists(prev_origin)) else ""
    if cfg.get("appOrigin") != origin:
        cfg["appOrigin"] = origin
        save_config(cfg)

    migrate_legacy_v1_state()
    if changed_code or os.path.lexists("/tmp/earc-192k-watch.pid"):
        stop_watcher()
    return target_py, changed_code


def perform_uninstall(cfg):
    stop_watcher()
    unload_avr_module()
    cfg["enabled"] = False
    cfg["avrFixEnabled"] = False
    restored = sync_ports(cfg)
    if os.path.lexists(INIT_HOOK):
        try:
            os.unlink(INIT_HOOK)
        except OSError:
            pass
    unresolved = bool(load_ledger())
    if not unresolved and os.path.exists(RUN_PRIMARY):
        shutil.rmtree(RUN_PRIMARY, ignore_errors=True)
    if os.path.exists(STATE_DIR):
        if unresolved:
            for fn in os.listdir(STATE_DIR):
                if fn != "run":
                    p = os.path.join(STATE_DIR, fn)
                    if os.path.isdir(p) and not os.path.islink(p):
                        shutil.rmtree(p, ignore_errors=True)
                    else:
                        try:
                            os.unlink(p)
                        except OSError:
                            pass
        else:
            shutil.rmtree(STATE_DIR, ignore_errors=True)
    return restored


def collect_status(script_dir):
    ports_raw = discover_ports()
    if not ports_raw:
        return {
            "ok": False,
            "version": VERSION,
            "error": "This LG TV model does not expose /proc/lg/hdmi20 EDID controls.",
        }

    cfg = load_config()
    topo = get_earc_topology(cfg)
    audio_live = read_active_hdmi_audio()
    ledger = load_ledger()
    ko_supported = avr_ko_path(script_dir) is not None

    ports = []
    for port_idx, rw_path in ports_raw:
        try:
            edid = parse_edid_text(open(rw_path, "rb").read())
        except OSError:
            edid = None
        if edid is None:
            continue
        m = inspect_edid_cta(edid)
        unlocked = m["unlocked192k"]
        has_bitstream = m["hasBitstreamSads"]
        hdmi_label = m["physPort"] if m["physPort"] is not None else (port_idx + 1)
        vid = read_port_video_status(port_idx)
        is_earc = topo["topologyReady"] and (hdmi_label == topo["arcPort"])
        fmt_setting = str(topo["hdmiFmt"].get("hdmi%d" % hdmi_label, "bitstream") or "bitstream")
        ports.append(
            {
                "hdmi": hdmi_label,
                "portIndex": port_idx,
                "isEarcPort": is_earc,
                "unlocked192k": unlocked,
                "ownedByApp": ("port%d" % port_idx) in ledger,
                "hasBitstreamSads": has_bitstream,
                "inputFormat": fmt_setting,
                "connected": vid["connected"],
                "resolution": vid["resolution"],
                "dolbyVision": vid["dolbyVision"],
            }
        )

    ports.sort(key=lambda x: x["hdmi"])
    earc_active = is_earc_link_active(topo)
    settings_ok = earc_settings_valid(topo)
    non_earc_ports = [p for p in ports if not p["isEarcPort"]]
    unlocked_count = sum(1 for p in non_earc_ports if p["unlocked192k"])
    all_inputs_pcm = bool(non_earc_ports) and all(
        str(p.get("inputFormat", "")).lower() == "pcm" for p in non_earc_ports
    )

    standby_reason = ""
    if cfg["enabled"]:
        if not earc_active:
            standby_reason = "Waiting for active eARC connection"
        elif not settings_ok:
            standby_reason = "LG Pass-Through setting needed"
        elif unlocked_count == 0:
            standby_reason = (
                "HDMI Input Audio Format is set to PCM (click Auto-Fix below)"
                if all_inputs_pcm
                else "Waiting for eligible HDMI input"
            )

    return {
        "ok": True,
        "version": VERSION,
        "enabled": cfg["enabled"],
        "avrFixEnabled": cfg["avrFixEnabled"] and ko_supported,
        "avrFixSupported": ko_supported,
        "avrFixActiveNow": avr_module_loaded(),
        "kernelRelease": os.uname()[2] if hasattr(os, "uname") else "",
        "watcherRunning": watcher_pid_info() is not None,
        "bootHookInstalled": os.path.exists(INIT_HOOK),
        "arcHDMIPort": topo["arcPort"],
        "arcActivation": topo["activation"] or "none",
        "earcLinkActive": earc_active,
        "lgSettingsOk": settings_ok,
        "unlockedInputCount": unlocked_count,
        "hpdSupported": bool(discover_hdmi_v4l2_hpd()[0]),
        "standbyReason": standby_reason,
        "liveHdmiAudio": audio_live,
        "ports": ports,
    }


def read_edid_fingerprints():
    fps = {}
    for port_idx, rw_path in discover_ports():
        try:
            fps[port_idx] = hashlib.md5(open(rw_path, "rb").read()).digest()
        except OSError:
            pass
    return fps


def run_watch_daemon(script_dir):
    rdir = get_run_dir()
    dlock_path = os.path.join(rdir, "daemon.lock")
    flags = os.O_RDWR | os.O_CREAT
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    lock_fd = os.open(dlock_path, flags, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(lock_fd)
        return

    my_pid = os.getpid()
    st_ticks = proc_starttime(my_pid) or "0"
    pfile = os.path.join(rdir, "watch.pid")
    with open_secure_write(pfile) as pf:
        pf.write(("%d %s\n" % (my_pid, st_ticks)).encode("ascii"))

    last_fps = {}
    last_topo_check = 0.0
    last_earc_ready = False
    avr_state = {"channels": 0}

    while True:
        try:
            cfg = load_config()
            origin = cfg.get("appOrigin", "")
            if origin and not os.path.exists(origin):
                # User deleted the app from LG Home Screen -> auto-clean everything!
                with TxLock():
                    perform_uninstall(cfg)
                return

            if not cfg.get("enabled", True):
                unload_avr_module()
                time.sleep(2.0)
                continue

            cur_fps = read_edid_fingerprints()
            now = time.monotonic()
            if cur_fps != last_fps or (now - last_topo_check) >= 30.0:
                with TxLock():
                    cfg = load_config()
                    topo = get_earc_topology(cfg, persist_cache=True)
                    last_earc_ready = (
                        topo["topologyReady"]
                        and earc_settings_valid(topo)
                        and is_earc_link_active(topo)
                    )
                    sync_ports(cfg, topo=topo)
                last_fps = read_edid_fingerprints()
                last_topo_check = now

            if cfg.get("avrFixEnabled", False) and avr_ko_path(script_dir) is not None:
                for _ in range(12):
                    cfg_tick = load_config()
                    if not cfg_tick.get("avrFixEnabled", False) or not cfg_tick.get("enabled", True):
                        unload_avr_module()
                        avr_state["channels"] = 0
                        break
                    sync_avr_flag(cfg_tick, script_dir, avr_state, last_earc_ready)
                    time.sleep(0.25)
            else:
                if avr_module_loaded():
                    unload_avr_module()
                    avr_state["channels"] = 0
                time.sleep(3.0)
        except Exception:
            time.sleep(3.0)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "--status"
    script_path = os.path.abspath(__file__)
    script_dir = os.path.dirname(script_path)

    if cmd == "--watch-daemon":
        run_watch_daemon(script_dir)
        return

    if cmd == "--boot":
        with TxLock():
            cfg = load_config()
            origin = cfg.get("appOrigin", "")
            if origin and not os.path.exists(origin):
                perform_uninstall(cfg)
                return
            if cfg.get("enabled", True):
                sync_ports(cfg)
                start_watcher_bg(script_path)
        return

    if cmd == "--bootstrap":
        if not discover_ports():
            print(json.dumps(collect_status(script_dir)))
            return
        pulsed = []
        with TxLock():
            target, upgraded = ensure_installed(script_path, from_app=True)
            cfg = load_config()
            if cfg.get("enabled", True):
                topo = get_earc_topology(cfg, persist_cache=True)
                changed = sync_ports(cfg, topo=topo)
                # If upgraded from <=1.0.2 where EDIDs were unlocked without HPD pulse, refresh once
                if upgraded and not changed:
                    pulsed = pulse_connected_inputs(topo=topo, cfg=cfg)
                start_watcher_bg(target)
        st = collect_status(os.path.dirname(target))
        if pulsed:
            st["pulsedPorts"] = pulsed
        print(json.dumps(st))
        return

    if cmd == "--enable":
        if not discover_ports():
            print(json.dumps(collect_status(script_dir)))
            return
        pulsed = []
        with TxLock():
            target, _ = ensure_installed(script_path)
            cfg = load_config()
            cfg["enabled"] = True
            save_config(cfg)
            topo = get_earc_topology(cfg, persist_cache=True)
            changed = sync_ports(cfg, topo=topo)
            if not changed:
                pulsed = pulse_connected_inputs(topo=topo, cfg=cfg)
            start_watcher_bg(target)
        st = collect_status(os.path.dirname(target))
        st["changedPorts"] = changed
        st["pulsedPorts"] = changed or pulsed
        print(json.dumps(st))
        return

    if cmd == "--pulse-hpd":
        with TxLock():
            cfg = load_config()
            topo = get_earc_topology(cfg, persist_cache=False)
            if cfg.get("enabled", True):
                sync_ports(cfg, topo=topo, pulse_hpd=False)
            pulsed = pulse_connected_inputs(topo=topo, cfg=cfg)
        st = collect_status(script_dir)
        st["pulsedPorts"] = pulsed
        print(json.dumps(st))
        return

    if cmd == "--disable":
        with TxLock():
            cfg = load_config()
            cfg["enabled"] = False
            save_config(cfg)
            stop_watcher()
            unload_avr_module()
            changed = sync_ports(cfg)
        st = collect_status(script_dir)
        st["changedPorts"] = changed
        print(json.dumps(st))
        return

    if cmd in ("--avr-fix-on", "--avr-fix-off"):
        want = cmd == "--avr-fix-on"
        with TxLock():
            target, _ = ensure_installed(script_path)
            tdir = os.path.dirname(target)
            if want and avr_ko_path(tdir) is None:
                st = collect_status(tdir)
                st["ok"] = False
                st["error"] = "AV Receiver Fix is not supported on kernel %s (not needed for Sonos)." % (
                    st.get("kernelRelease", "unknown")
                )
                print(json.dumps(st))
                return
            cfg = load_config()
            cfg["avrFixEnabled"] = want
            save_config(cfg)
            if not want:
                unload_avr_module()
            elif cfg.get("enabled", True):
                stop_watcher()
                start_watcher_bg(target)
        print(json.dumps(collect_status(tdir)))
        return

    if cmd == "--fix-settings":
        with TxLock():
            st_pre = collect_status(script_dir)
            if st_pre.get("ok"):
                cfg = load_config()
                optimize_lg_settings(st_pre.get("ports", []), cfg)
                time.sleep(0.5)
                if cfg.get("enabled", True):
                    sync_ports(cfg)
        print(json.dumps(collect_status(script_dir)))
        return

    if cmd == "--uninstall":
        with TxLock():
            cfg = load_config()
            restored = perform_uninstall(cfg)
        print(json.dumps({"ok": True, "uninstalled": True, "restoredPorts": restored}))
        return

    if cmd == "--json-status":
        # Strictly read-only: never mutates disk or EDIDs
        print(json.dumps(collect_status(script_dir)))
        return

    # Human-readable CLI --status
    st = collect_status(script_dir)
    if not st.get("ok"):
        print("Error: %s" % st.get("error", "Unsupported TV"))
        sys.exit(1)
    print("LG eARC 192 kHz Unlocker v%s" % st["version"])
    print(
        "  Enabled: %s | Watcher: %s | Boot Hook: %s | AVR Fix: %s"
        % (st["enabled"], st["watcherRunning"], st["bootHookInstalled"], st["avrFixEnabled"])
    )
    print(
        "  eARC Port: HDMI %s (%s) | LG Settings OK: %s"
        % (st["arcHDMIPort"] or "?", st["arcActivation"], st["lgSettingsOk"])
    )
    if st["standbyReason"]:
        print("  Note: %s" % st["standbyReason"])
    if st["liveHdmiAudio"]["sampleRate"]:
        print("  Active HDMI Audio: %s @ %d Hz" % (st["liveHdmiAudio"]["codec"], st["liveHdmiAudio"]["sampleRate"]))
    for p in st["ports"]:
        role = (
            "eARC Soundbar Out (untouched)"
            if p["isEarcPort"]
            else ("8ch 192 kHz UNLOCKED" if p["unlocked192k"] else "48 kHz stock")
        )
        sig = (" [%s%s]" % (p["resolution"], " DV" if p["dolbyVision"] else "")) if p["connected"] else ""
        print("  HDMI %d: %s (format=%s)%s" % (p["hdmi"], role, p["inputFormat"], sig))


if __name__ == "__main__":
    main()
