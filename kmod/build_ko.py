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

BASE_IMPORTS = {"param_set_uint", "param_get_uint"}

# Linux 4.x ARM64 kernels with CONFIG_ARM64_ERRATUM_843419=y reject ADRP
# R_AARCH64_ADR_PREL_PG_HI21 (275) in apply_relocate_add and require -mcmodel=large.
LARGE_CMODEL_RELOCS = {
    "R_AARCH64_ABS64",
    "R_AARCH64_PREL32",
    "R_AARCH64_CALL26",
    "R_AARCH64_JUMP26",
    "R_AARCH64_MOVW_UABS_G0_NC",
    "R_AARCH64_MOVW_UABS_G1_NC",
    "R_AARCH64_MOVW_UABS_G2_NC",
    "R_AARCH64_MOVW_UABS_G3",
}

SMALL_CMODEL_RELOCS = LARGE_CMODEL_RELOCS | {
    "R_AARCH64_ADR_PREL_PG_HI21",
    "R_AARCH64_ADD_ABS_LO12_NC",
    "R_AARCH64_LDST8_ABS_LO12_NC",
    "R_AARCH64_LDST16_ABS_LO12_NC",
    "R_AARCH64_LDST32_ABS_LO12_NC",
    "R_AARCH64_LDST64_ABS_LO12_NC",
}


def parse_target_spec(target_header):
    text = open(target_header, "r", encoding="utf-8").read()
    vm = re.search(r'^\s*#define\s+TARGET_VERMAGIC\s+"([^"]+)"', text, re.M)
    ms = re.search(r"^\s*#define\s+TARGET_MODULE_SIZE\s+(0x[0-9a-fA-F]+|\d+)", text, re.M)
    mi = re.search(r"^\s*#define\s+TARGET_MODULE_INIT\s+(0x[0-9a-fA-F]+|\d+)", text, re.M)
    me = re.search(r"^\s*#define\s+TARGET_MODULE_EXIT\s+(0x[0-9a-fA-F]+|\d+)", text, re.M)
    mc = re.search(r'^\s*#define\s+TARGET_MCMODEL\s+"([^"]+)"', text, re.M)
    if not (vm and ms and mi and me):
        raise SystemExit("Incomplete TARGET_* metadata in %s" % target_header)
    has_va_printk = bool(re.search(r"^\s*#define\s+VA_PRINTK\b", text, re.M))
    linux_6x_abi = bool(re.search(r"^\s*#define\s+TARGET_LINUX_6X_ABI\b", text, re.M))
    linux_5x_abi = bool(re.search(r"^\s*#define\s+TARGET_LINUX_5X_ABI\b", text, re.M))
    mcmodel = mc.group(1) if mc else ("small" if (linux_6x_abi or linux_5x_abi) else "large")
    if mcmodel not in ("small", "large"):
        raise SystemExit("Unsupported TARGET_MCMODEL %r in %s" % (mcmodel, target_header))
    return {
        "vermagic": vm.group(1),
        "moduleSize": int(ms.group(1), 0),
        "initOffset": int(mi.group(1), 0),
        "exitOffset": int(me.group(1), 0),
        "mcmodel": mcmodel,
        "allowedImports": BASE_IMPORTS if has_va_printk else (BASE_IMPORTS | {"printk"}),
        "allowedRelocs": LARGE_CMODEL_RELOCS if mcmodel == "large" else SMALL_CMODEL_RELOCS,
        "linux6xAbi": linux_6x_abi,
        "linux5xAbi": linux_5x_abi,
    }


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


def verify_abi(ko_path, spec, readelf_bin, nm_bin):
    sections = subprocess.check_output([readelf_bin, "-SW", ko_path], universal_newlines=True)
    mod_rows = [
        line for line in sections.splitlines()
        if ".gnu.linkonce.this_module " in line and "RELA" not in line
    ]
    if not mod_rows:
        raise SystemExit("Missing .gnu.linkonce.this_module section in %s" % ko_path)
    mod_size = int(mod_rows[0].split("PROGBITS")[1].split()[2], 16)
    if mod_size != spec["moduleSize"]:
        raise SystemExit("Module size mismatch: got 0x%x, expected 0x%x" % (mod_size, spec["moduleSize"]))
    has_note_linux = ".note.Linux " in sections
    expect_note_linux = spec["linux6xAbi"] or spec["linux5xAbi"]
    if has_note_linux != expect_note_linux:
        raise SystemExit(".note.Linux section mismatch for %s" % ko_path)
    if expect_note_linux and (".plt " not in sections or ".init.plt " not in sections or ".text.ftrace_trampoline " not in sections):
        raise SystemExit("Missing .plt/.init.plt/.text.ftrace_trampoline section for %s" % ko_path)
    has_gnu_prop = ".note.gnu.property " in sections
    if has_gnu_prop != spec["linux6xAbi"]:
        raise SystemExit(".note.gnu.property section mismatch for %s" % ko_path)
    if spec["linux6xAbi"]:
        notes = subprocess.check_output([readelf_bin, "-n", ko_path], universal_newlines=True)
        if "BTI" not in notes or "PAC" not in notes:
            raise SystemExit("Missing AArch64 BTI/PAC property in .note.gnu.property for %s" % ko_path)

    info = subprocess.check_output([readelf_bin, "-p", ".modinfo", ko_path], universal_newlines=True)
    vermagic = ""
    for line in info.splitlines():
        if "vermagic=" in line:
            vermagic = line.split("vermagic=", 1)[1].strip()
            break
    if vermagic != spec["vermagic"]:
        raise SystemExit("vermagic mismatch: got %r, expected %r" % (vermagic, spec["vermagic"]))

    relocs = subprocess.check_output([readelf_bin, "-rW", ko_path], universal_newlines=True)
    part = relocs.split("Relocation section '.rela.gnu.linkonce.this_module'")[1].split("\n\n")[0]
    offsets = {}
    for sym in ("init_module", "cleanup_module"):
        m = re.search(r"^\s*([0-9a-fA-F]+)\s+.*\b" + sym + r"\b", part, re.M)
        if not m:
            raise SystemExit("Missing relocation for %s" % sym)
        offsets[sym] = int(m.group(1), 16)
    if offsets["init_module"] != spec["initOffset"] or offsets["cleanup_module"] != spec["exitOffset"]:
        raise SystemExit("init/exit offset mismatch in %s" % ko_path)

    reloc_types = set(re.findall(r"\b(R_AARCH64_[A-Z0-9_]+)\b", relocs))
    if not reloc_types:
        raise SystemExit("No AArch64 relocations found in %s" % ko_path)
    bad_relocs = reloc_types - spec["allowedRelocs"]
    if bad_relocs:
        raise SystemExit(
            "Disallowed AArch64 relocations for mcmodel=%s in %s: %s"
            % (spec["mcmodel"], ko_path, sorted(bad_relocs))
        )

    undef = subprocess.check_output([nm_bin, "-u", ko_path], universal_newlines=True)
    imports = {line.split()[-1] for line in undef.splitlines() if line.strip()}
    unexpected = imports - spec["allowedImports"]
    if unexpected:
        raise SystemExit("Unexpected unresolved kernel imports: %s" % sorted(unexpected))

    return {
        "moduleSize": "0x%x" % mod_size,
        "initOffset": "0x%x" % offsets["init_module"],
        "exitOffset": "0x%x" % offsets["cleanup_module"],
        "mcmodel": spec["mcmodel"],
        "vermagic": vermagic,
        "imports": sorted(imports),
        "relocs": sorted(reloc_types),
    }


def build_target(target_header, clang_bin, readelf_bin, nm_bin):
    spec = parse_target_spec(target_header)
    rel = os.path.splitext(os.path.basename(target_header))[0]
    out_ko = os.path.join(PAYLOAD_DIR, "earc_avr_flag_%s.ko" % rel)
    tmp_ko = out_ko + ".tmp"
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
        "-mcmodel=%s" % spec["mcmodel"],
    ]
    if spec["linux6xAbi"]:
        cmd.append("-mbranch-protection=standard")
    cmd += [
        "-fno-stack-protector",
        "-fno-pic",
        "-fno-pie",
        "-fno-asynchronous-unwind-tables",
        "-ffreestanding",
        "-fno-builtin",
        "-fno-ident",
        "-fno-addrsig",
        "-mgeneral-regs-only",
        "-mno-outline-atomics",
        "-ffile-prefix-map=%s=." % REPO_ROOT,
        "-I",
        HERE,
        '-DTARGET_HEADER="%s"' % rel_hdr,
        c_src,
        "-o",
        tmp_ko,
    ]
    try:
        subprocess.check_call(cmd)
        abi = verify_abi(tmp_ko, spec, readelf_bin, nm_bin)
        raw = open(tmp_ko, "rb").read()
        if REPO_ROOT.encode("utf-8") in raw:
            raise SystemExit("Host build path leaked into %s" % out_ko)
        os.replace(tmp_ko, out_ko)
    except BaseException:
        if os.path.exists(tmp_ko):
            os.unlink(tmp_ko)
        raise
    return {
        "target": rel,
        "output": out_ko,
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "abi": abi,
    }


def sync_gx_digest(results):
    """Keep the GX input guard bound to the ABI-verified helper in this build."""
    for result in results:
        if result["target"] != "4.4.84-219.jcl4tvmr.6":
            continue
        entry = os.path.join(PAYLOAD_DIR, "earc_192k.js")
        with open(entry, "rb") as f:
            source = f.read()
        digest = result["sha256"].encode("ascii")
        updated, count = re.subn(
            rb'var GX_MODULE_SHA256 = "[a-f0-9]{64}";',
            b'var GX_MODULE_SHA256 = "' + digest + b'";',
            source,
        )
        if count != 1:
            raise SystemExit("Expected exactly one GX helper digest in earc_192k.js")
        if updated != source:
            with open(entry + ".tmp", "wb") as f:
                f.write(updated)
            os.replace(entry + ".tmp", entry)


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
    sync_gx_digest(results)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
