#!/bin/sh
# 1-line SSH installer / controller for LG webOS eARC 192 kHz Passthrough Unlocker
# Usage on rooted LG TV (SSH as root):
#   sh install.sh                      # install, unlock HDMI inputs, enable on boot
#   sh install.sh --fix-settings       # auto-configure LG eARC + Pass Through + Bitstream
#   sh install.sh --avr-fix-on         # enable optional AVR NONAUDIO=1 helper (supported kernels)
#   sh install.sh --avr-fix-off        # disable optional AVR helper
#   sh install.sh --export-kernel-info # export read-only kernel profile for kmod porting
#   sh install.sh --status             # read-only status across HDMI ports
#   sh install.sh --disable            # restore stock 48 kHz EDID immediately
#   sh install.sh --uninstall          # restore stock EDID and remove all installed files
set -eu

ACTION="${1:---enable}"
DEST_DIR="/var/lib/earc-192k"
HERE="$(cd "$(dirname "$0")" && pwd)"

if [ "$(id -u)" != "0" ]; then
  echo "Error: must run as root on the rooted LG webOS TV." >&2
  exit 1
fi

NODE_BIN="$(command -v node 2>/dev/null || true)"
if [ -z "$NODE_BIN" ] && [ -x "/usr/bin/node" ]; then NODE_BIN="/usr/bin/node"; fi
if [ -z "$NODE_BIN" ] && [ -x "/opt/bin/node" ]; then NODE_BIN="/opt/bin/node"; fi
if [ -z "$NODE_BIN" ]; then
  echo "Error: node not found on this webOS build." >&2
  exit 1
fi

has_hdmi_proc() {
  for d in /proc/lg/hdmi20 /proc/lg/hdmi21 /proc/lgtv-driver/hdmi20 /proc/lgtv-driver/hdmi21 /proc/lgtv-driver/hdmi; do
    if [ -d "$d" ]; then
      return 0
    fi
  done
  return 1
}

find_src_dir() {
  if [ -f "$HERE/app/payload/earc_192k.js" ]; then
    printf '%s\n' "$HERE/app/payload"
  elif [ -f "$HERE/earc_192k.js" ]; then
    printf '%s\n' "$HERE"
  elif [ -f "$DEST_DIR/earc_192k.js" ]; then
    printf '%s\n' "$DEST_DIR"
  else
    echo "Error: earc_192k.js payload not found." >&2
    exit 1
  fi
}

LAST_OUT=""
run_checked_cmd() {
  script_path="$1"
  cmd_arg="$2"
  require_json="$3"
  LAST_OUT=""
  rc=0
  LAST_OUT="$("$NODE_BIN" "$script_path" "$cmd_arg")" || rc=$?
  EARC_JSON="$LAST_OUT" EARC_RC="$rc" EARC_REQ_JSON="$require_json" "$NODE_BIN" -e '
    var raw = String(process.env.EARC_JSON || "").replace(/\s+$/, "");
    var rc = parseInt(process.env.EARC_RC || "0", 10) || 0;
    var reqJson = process.env.EARC_REQ_JSON === "1";
    var obj = null;
    if (raw) {
      try { obj = JSON.parse(raw); } catch (e1) {
        var lines = raw.split(/\r?\n/);
        try { obj = JSON.parse(lines[lines.length - 1]); } catch (e2) { obj = null; }
      }
    }
    if (obj && obj.ok === false) {
      process.stderr.write("Error: " + String(obj.error || "Command failed.") + "\n");
      process.exit(1);
    }
    if (rc !== 0) {
      if (raw) process.stderr.write(raw + "\n");
      process.exit(1);
    }
    if (reqJson && (!obj || typeof obj !== "object")) {
      process.stderr.write("Error: Unexpected response from earc_192k.js" + (raw ? (": " + raw) : "") + "\n");
      process.exit(1);
    }
  '
}

case "$ACTION" in
  install|--enable|--fix-settings|--pulse-hpd|--avr-fix-on|--avr-fix-off)
    if ! has_hdmi_proc; then
      echo "Error: no supported LG HDMI procfs directory found (/proc/lg/hdmi20, /proc/lg/hdmi21, /proc/lgtv-driver/hdmi*)." >&2
      exit 1
    fi
    SRC_DIR="$(find_src_dir)"
    CMD="$ACTION"
    [ "$CMD" = "install" ] && CMD="--enable"
    run_checked_cmd "$SRC_DIR/earc_192k.js" "$CMD" "1"
    STATUS_JS="$DEST_DIR/earc_192k.js"
    [ -f "$STATUS_JS" ] || STATUS_JS="$SRC_DIR/earc_192k.js"
    "$NODE_BIN" "$STATUS_JS" --status
    if [ "$CMD" = "--enable" ]; then
      echo ""
      if printf '%s\n' "$LAST_OUT" | grep -Eq '"hpdSupported"[[:space:]]*:[[:space:]]*false'; then
        echo "Unplug and replug the Apple TV HDMI cable for 3 seconds once so Apple TV re-reads the unlocked EDID."
      else
        echo "HDMI handshake refreshed automatically (or unplug/replug HDMI once for 3s on older webOS)."
      fi
    fi
    ;;
  --export-kernel-info)
    SRC_DIR="$(find_src_dir)"
    run_checked_cmd "$SRC_DIR/earc_192k.js" "--export-kernel-info" "0"
    if [ -n "$LAST_OUT" ]; then
      printf '%s\n' "$LAST_OUT"
    fi
    ;;
  --disable)
    SRC_DIR="$(find_src_dir)"
    run_checked_cmd "$SRC_DIR/earc_192k.js" "--disable" "1"
    printf '%s\n' "$LAST_OUT"
    ;;
  --status|--json-status)
    SRC_DIR="$(find_src_dir)"
    "$NODE_BIN" "$SRC_DIR/earc_192k.js" "$ACTION"
    ;;
  --uninstall)
    if [ -f "$DEST_DIR/earc_192k.js" ]; then
      run_checked_cmd "$DEST_DIR/earc_192k.js" "--uninstall" "1"
    else
      SRC_DIR="$(find_src_dir)"
      run_checked_cmd "$SRC_DIR/earc_192k.js" "--uninstall" "1"
    fi
    echo "Uninstalled and restored stock HDMI EDID."
    ;;
  *)
    echo "Usage: $0 [install|--enable|--pulse-hpd|--fix-settings|--avr-fix-on|--avr-fix-off|--export-kernel-info|--status|--json-status|--disable|--uninstall]" >&2
    exit 2
    ;;
esac
