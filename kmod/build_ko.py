#!/usr/bin/env python3
"""
Freestanding ARM64 Linux .ko builder & ABI verifier for earc_avr_flag.
Builds without requiring LG's private kernel source tree using LLVM/Clang
(works out of the box on Linux and macOS with Homebrew llvm).

Usage:
  python3 kmod/build_ko.py                  # builds all kmod/targets/*.h into app/payload/
  python3 kmod/build_ko.py --target 6.12.44-352
"""
import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
PAYLOAD_DIR = os.path.join(REPO_ROOT, "app", "payload")

ALLOWED_IMPORTS = {"param_set_uint", "param_get_uint"}


def find_llvm_tool(names):
    search_dirs = [
        "/opt/homebrew/opt/llvm/bin",
        "/usr/local/opt/llvm/bin",
    ]
    for name in names:
        p = shutil.which(name)
        if p:
            return p
        for d in search_dirs:
            cand = os.path.join(d, name)
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                return cand
    raise SystemExit("Required LLVM/binutils tool not found: %s" % (", ".join(names)))


def verify_abi(ko_path, readelf_bin, nm_bin):
    sections = subprocess.check_output([readelf_bin, "-SW", ko_path], universal_newlines=True)
    mod_rows = [
        line for line in sections.splitlines()
        if ".gnu.linkonce.this_module " in line and "RELA" not in line
    ]
    if not mod_rows:
        raise SystemExit("Missing .gnu.linkonce.this_module section in %s" % ko_path)
    mod_size = int(mod_rows[0].split("PROGBITS")[1].split()[2], 16)

    info = subprocess.check_output([readelf_bin, "-p", ".modinfo", ko_path], universal_newlines=True)
    vermagic = ""
    for line in info.splitlines():
        if "vermagic=" in line:
            vermagic = line.split("vermagic=", 1)[1].strip()
            break
    if not vermagic:
        raise SystemExit("Missing vermagic in .modinfo")

    relocs = subprocess.check_output([readelf_bin, "-rW", ko_path], universal_newlines=True)
    part = relocs.split("Relocation section '.rela.gnu.linkonce.this_module'")[1].split("\n\n")[0]
    offsets = {}
    for sym in ("init_module", "cleanup_module"):
        m = re.search(r"^\s*([0-9a-fA-F]+)\s+.*\b" + sym + r"\b", part, re.M)
        if not m:
            raise SystemExit("Missing relocation for %s" % sym)
        offsets[sym] = "0x%x" % int(m.group(1), 16)

    undef = subprocess.check_output([nm_bin, "-u", ko_path], universal_newlines=True)
    imports = {line.split()[-1] for line in undef.splitlines() if line.strip()}
    unexpected = imports - ALLOWED_IMPORTS
    if unexpected:
        raise SystemExit("Unexpected unresolved kernel imports: %s" % sorted(unexpected))

    return {
        "moduleSize": "0x%x" % mod_size,
        "initOffset": offsets["init_module"],
        "exitOffset": offsets["cleanup_module"],
        "vermagic": vermagic,
        "imports": sorted(imports),
    }


def build_target(target_header, clang_bin, readelf_bin, nm_bin):
    rel = os.path.splitext(os.path.basename(target_header))[0]
    out_ko = os.path.join(PAYLOAD_DIR, "earc_avr_flag_%s.ko" % rel)
    c_src = os.path.join(HERE, "earc_avr_flag.c")
    rel_hdr = "targets/%s.h" % rel

    cmd = [
        clang_bin,
        "--target=aarch64-linux-gnu",
        "-c",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-mbranch-protection=standard",
        "-fno-stack-protector",
        "-fno-pic",
        "-fno-pie",
        "-fno-asynchronous-unwind-tables",
        "-ffreestanding",
        "-fno-builtin",
        "-mgeneral-regs-only",
        "-mno-outline-atomics",
        "-ffile-prefix-map=%s=." % REPO_ROOT,
        "-I",
        HERE,
        '-DTARGET_HEADER="%s"' % rel_hdr,
        c_src,
        "-o",
        out_ko,
    ]
    subprocess.check_call(cmd)
    abi = verify_abi(out_ko, readelf_bin, nm_bin)
    raw = open(out_ko, "rb").read()
    return {
        "target": rel,
        "output": out_ko,
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "abi": abi,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", help="Specific kernel release header name (e.g. 6.12.44-352)")
    args = ap.parse_args()

    clang_bin = find_llvm_tool(["clang"])
    readelf_bin = find_llvm_tool(["llvm-readelf", "aarch64-linux-gnu-readelf", "readelf"])
    nm_bin = find_llvm_tool(["llvm-nm", "aarch64-linux-gnu-nm", "nm"])

    if args.target:
        headers = [os.path.join(HERE, "targets", "%s.h" % args.target)]
    else:
        headers = sorted(glob.glob(os.path.join(HERE, "targets", "*.h")))

    if not headers:
        sys.exit("No target headers found in kmod/targets/")

    results = [build_target(h, clang_bin, readelf_bin, nm_bin) for h in headers]
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
