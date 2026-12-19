#!/bin/sh
# 1-line SSH installer / controller for LG webOS eARC 192 kHz Passthrough Unlocker
# Usage on rooted LG TV (SSH as root):
#   sh install.sh                 # install, unlock HDMI inputs, enable on boot
#   sh install.sh --fix-settings  # auto-configure LG eARC + Pass Through + Bitstream
#   sh install.sh --status        # read-only status across HDMI ports
#   sh install.sh --disable       # restore stock 48 kHz EDID immediately
#   sh install.sh --uninstall     # restore stock EDID and remove all installed files
set -eu

ACTION="${1:---enable}"
DEST_DIR="/var/lib/earc-192k"
HERE="$(cd "$(dirname "$0")" && pwd)"

if [ "$(id -u)" != "0" ]; then
  echo "Error: must run as root on the rooted LG webOS TV." >&2
  exit 1
fi

PY_BIN="$(command -v python3 2>/dev/null || true)"
if [ -z "$PY_BIN" ] && [ -x "/usr/bin/python3" ]; then PY_BIN="/usr/bin/python3"; fi
if [ -z "$PY_BIN" ] && [ -x "/opt/bin/python3" ]; then PY_BIN="/opt/bin/python3"; fi
if [ -z "$PY_BIN" ]; then
  echo "Error: python3 not found on this webOS build." >&2
  exit 1
fi

find_src_dir() {
  if [ -f "$HERE/app/payload/earc_192k.py" ]; then
    printf '%s\n' "$HERE/app/payload"
  elif [ -f "$HERE/earc_192k.py" ]; then
    printf '%s\n' "$HERE"
  elif [ -f "$DEST_DIR/earc_192k.py" ]; then
    printf '%s\n' "$DEST_DIR"
  else
    echo "Error: earc_192k.py payload not found." >&2
    exit 1
  fi
}

case "$ACTION" in
  install|--enable|--fix-settings|--pulse-hpd|--avr-fix-on|--avr-fix-off)
    if [ ! -d "/proc/lg/hdmi20" ]; then
      echo "Error: /proc/lg/hdmi20 not found on this TV." >&2
      exit 1
    fi
    SRC_DIR="$(find_src_dir)"
    CMD="$ACTION"
    [ "$CMD" = "install" ] && CMD="--enable"
    "$PY_BIN" "$SRC_DIR/earc_192k.py" "$CMD" >/dev/null
    "$PY_BIN" "$DEST_DIR/earc_192k.py" --status
    if [ "$CMD" = "--enable" ]; then
      echo ""
      echo "HDMI handshake refreshed automatically. If your player was asleep,"
      echo "wake it (or replug its HDMI cable once for 3s) and start playback."
    fi
    ;;
  --status|--json-status|--disable)
    SRC_DIR="$(find_src_dir)"
    "$PY_BIN" "$SRC_DIR/earc_192k.py" "$ACTION"
    ;;
  --uninstall)
    if [ -f "$DEST_DIR/earc_192k.py" ]; then
      "$PY_BIN" "$DEST_DIR/earc_192k.py" --uninstall >/dev/null
    else
      SRC_DIR="$(find_src_dir)"
      "$PY_BIN" "$SRC_DIR/earc_192k.py" --uninstall >/dev/null
    fi
    echo "Uninstalled and restored stock HDMI EDID."
    ;;
  *)
    echo "Usage: $0 [install|--enable|--pulse-hpd|--fix-settings|--avr-fix-on|--avr-fix-off|--status|--disable|--uninstall]" >&2
    exit 2
    ;;
esac
