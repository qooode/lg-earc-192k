#!/usr/bin/env python3
"""
Zero-dependency reproducible builder for the LG webOS Homebrew Channel .ipk + manifest.json.
Produces a valid GNU ar-format webOS .ipk (debian-binary + control.tar.gz + data.tar.gz)
including prerm clean-uninstall hook and exact ipkSize / sha256 manifest fields.
"""
import glob
import gzip
import hashlib
import io
import json
import os
import struct
import tarfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(HERE, "app")
DIST_DIR = os.path.join(HERE, "dist")


def make_png(width, height):
    raw = bytearray()
    cx, cy = width / 2.0, height / 2.0
    r_outer = width * 0.38
    r_inner = width * 0.24
    for y in range(height):
        raw.append(0)
        for x in range(width):
            dx, dy = x - cx, y - cy
            d2 = dx * dx + dy * dy
            if r_inner * r_inner <= d2 <= r_outer * r_outer:
                raw.extend((16, 185, 129, 255))
            elif d2 < r_inner * r_inner:
                raw.extend((56, 189, 248, 255))
            else:
                raw.extend((11, 18, 32, 255))

    def chunk(tag, data):
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def make_targz(entries):
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0) as gz:
        with tarfile.open(mode="w", fileobj=gz, format=tarfile.USTAR_FORMAT) as tf:
            for name, content, mode in entries:
                ti = tarfile.TarInfo(name=name)
                ti.uid = 0
                ti.gid = 0
                ti.uname = "root"
                ti.gname = "root"
                ti.mtime = 0
                ti.mode = mode
                if content is None:
                    ti.type = tarfile.DIRTYPE
                    tf.addfile(ti)
                else:
                    ti.type = tarfile.REGTYPE
                    ti.size = len(content)
                    tf.addfile(ti, io.BytesIO(content))
    return buf.getvalue()


def make_gnu_ar(members):
    out = bytearray(b"!<arch>\n")
    for name, data in members:
        hdr = f"{name:<16}{'0':<12}{'0':<6}{'0':<6}{'100644':<8}{len(data):<10}`\n"
        assert len(hdr) == 60
        out.extend(hdr.encode("ascii"))
        out.extend(data)
        if len(data) % 2 == 1:
            out.append(0x0A)
    return bytes(out)


def main():
    appinfo = json.loads(open(os.path.join(APP_DIR, "appinfo.json"), "r").read())
    app_id = appinfo["id"]
    ver = appinfo["version"]

    # Enforce version sync between appinfo.json and earc_192k.js
    js_txt = open(os.path.join(APP_DIR, "payload", "earc_192k.js"), "r").read()
    assert ('var VERSION = "%s";' % ver) in js_txt, "Version mismatch between appinfo.json and earc_192k.js"

    for name, sz in (("icon80.png", 80), ("icon130.png", 130)):
        p = os.path.join(APP_DIR, name)
        if not os.path.exists(p):
            open(p, "wb").write(make_png(sz, sz))

    base = f"./usr/palm/applications/{app_id}"
    data_entries = [
        ("./usr", None, 0o755),
        ("./usr/palm", None, 0o755),
        ("./usr/palm/applications", None, 0o755),
        (base, None, 0o755),
        (f"{base}/payload", None, 0o755),
    ]
    pkg_files = [
        ("appinfo.json", 0o644),
        ("index.html", 0o644),
        ("icon80.png", 0o644),
        ("icon130.png", 0o644),
        ("payload/earc_192k.js", 0o755),
    ]
    if os.path.exists(os.path.join(APP_DIR, "splash.png")):
        pkg_files.insert(4, ("splash.png", 0o644))
    for ko_path in sorted(glob.glob(os.path.join(APP_DIR, "payload", "earc_avr_flag_*.ko"))):
        pkg_files.append(("payload/" + os.path.basename(ko_path), 0o644))

    total_size = 0
    for rel, mode in pkg_files:
        raw = open(os.path.join(APP_DIR, rel), "rb").read()
        total_size += len(raw)
        data_entries.append((f"{base}/{rel}", raw, mode))

    data_tgz = make_targz(data_entries)

    control_txt = (
        f"Package: {app_id}\n"
        f"Version: {ver}\n"
        f"Section: misc\n"
        f"Priority: optional\n"
        f"Architecture: all\n"
        f"Installed-Size: {total_size}\n"
        f"Maintainer: Open eARC Contributors\n"
        f"Description: {appinfo['appDescription']}\n"
        f"webOS-Package-Format-Version: 2\n"
        f"webOS-Packager-Version: 1.0.2\n"
    ).encode("utf-8")

    prerm_txt = (
        b"#!/bin/sh\n"
        b"if [ -f /var/lib/earc-192k/earc_192k.js ]; then\n"
        b"  NODE=$(command -v node 2>/dev/null || true)\n"
        b'  [ -x "$NODE" ] || NODE=/usr/bin/node\n'
        b'  [ -x "$NODE" ] || NODE=/opt/bin/node\n'
        b'  [ -x "$NODE" ] && "$NODE" /var/lib/earc-192k/earc_192k.js --uninstall >/dev/null 2>&1 || true\n'
        b"elif [ -f /var/lib/earc-192k/earc_192k.py ]; then\n"
        b"  PY=$(command -v python3 2>/dev/null || true)\n"
        b'  [ -x "$PY" ] || PY=/usr/bin/python3\n'
        b'  [ -x "$PY" ] || PY=/opt/bin/python3\n'
        b'  [ -x "$PY" ] && "$PY" /var/lib/earc-192k/earc_192k.py --uninstall >/dev/null 2>&1 || true\n'
        b"fi\n"
        b"exit 0\n"
    )
    control_tgz = make_targz(
        [
            ("./control", control_txt, 0o644),
            ("./prerm", prerm_txt, 0o755),
        ]
    )

    ipk_bytes = make_gnu_ar(
        [
            ("debian-binary", b"2.0\n"),
            ("control.tar.gz", control_tgz),
            ("data.tar.gz", data_tgz),
        ]
    )

    os.makedirs(DIST_DIR, exist_ok=True)
    for old in glob.glob(os.path.join(DIST_DIR, "*.ipk")):
        os.unlink(old)

    ipk_name = f"{app_id}_{ver}_all.ipk"
    ipk_path = os.path.join(DIST_DIR, ipk_name)
    open(ipk_path, "wb").write(ipk_bytes)

    sha256 = hashlib.sha256(ipk_bytes).hexdigest()
    manifest = {
        "id": app_id,
        "version": ver,
        "type": "web",
        "title": appinfo["title"],
        "appDescription": appinfo["appDescription"],
        "iconUri": "icon130.png",
        "rootRequired": True,
        "ipkUrl": ipk_name,
        "ipkSize": len(ipk_bytes),
        "ipkHash": {"sha256": sha256},
    }
    manifest_path = os.path.join(DIST_DIR, f"{app_id}.manifest.json")
    with open(manifest_path, "w") as mf:
        json.dump(manifest, mf, indent=2)
        mf.write("\n")

    open(os.path.join(DIST_DIR, "icon130.png"), "wb").write(
        open(os.path.join(APP_DIR, "icon130.png"), "rb").read()
    )
    print(f"Built {ipk_path} ({len(ipk_bytes)} bytes, sha256={sha256})")


if __name__ == "__main__":
    main()
