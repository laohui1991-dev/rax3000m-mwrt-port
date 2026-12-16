#!/bin/sh
# Safe Online Overlay Migration Script for CMCC RAX3000M NAND
# Prerequisite: Router MUST already run Padavanonly ImmortalWrt-mt798x (24.10, aarch64_cortex-a53)
# Usage:
#   1. Pack files/ on PC:  tar -czf mwrt-rax3000m-overlay.tar.gz -C files .
#   2. SCP both mwrt-rax3000m-overlay.tar.gz and deploy-to-rax3000m.sh to /tmp/ on router
#   3. Run on router:       sh /tmp/deploy-to-rax3000m.sh /tmp/mwrt-rax3000m-overlay.tar.gz

set -eu

TARBALL="${1:-/tmp/mwrt-rax3000m-overlay.tar.gz}"
BACKUP_DIR="/tmp/mwrt-preport-backup-$(date +%Y%m%d%H%M%S)"

echo "=== CMCC RAX3000M NAND Mwrt Port Pre-Flight Checks ==="

# 1. Verify target board & architecture
BOARD="$(cat /tmp/sysinfo/board_name 2>/dev/null || echo unknown)"
ARCH="$(uname -m)"
echo "Detected board: $BOARD | arch: $ARCH | kernel: $(uname -r)"
case "$BOARD" in
    *rax3000m*) ;;
    *)
        echo "ABORT: This script is specifically tuned for cmcc,rax3000m-nand (detected: $BOARD)."
        echo "Pass FORCE_BOARD=1 to override if you know what you are doing."
        [ "${FORCE_BOARD:-0}" = "1" ] || exit 1
        ;;
esac
if [ "$ARCH" != "aarch64" ]; then
    echo "ABORT: Expected aarch64 (MT7981B), got $ARCH."
    exit 1
fi

# 2. Verify tarball exists
if [ ! -f "$TARBALL" ]; then
    echo "ABORT: Overlay tarball not found: $TARBALL"
    exit 1
fi

# 3. Verify writable /overlay has >= 22 MB free (overlay is ~14.7MB uncompressed)
FREE_KB="$(df -k /overlay 2>/dev/null | awk 'NR==2{print $4}')"
FREE_KB="${FREE_KB:-0}"
echo "Writable /overlay free space: $((FREE_KB / 1024)) MB"
if [ "$FREE_KB" -lt 22528 ]; then
    echo "ABORT: Need at least 22 MB free in /overlay (have $((FREE_KB / 1024)) MB)."
    echo "Tip: Use the full source build (GitHub Actions / build-immortalwrt-rax3000m.sh) so the files sit in XZ-compressed SquashFS (~3.8 MB) instead of UBIFS /overlay!"
    exit 1
fi

# 4. Backup existing LuCI templates & configs
echo "Backing up existing templates & configs to $BACKUP_DIR ..."
mkdir -p "$BACKUP_DIR"
for f in /usr/share/ucode/luci/template/header.ut /usr/share/ucode/luci/template/footer.ut /etc/config/luci /etc/config/uhttpd /etc/config/system; do
    [ -f "$f" ] && cp -a "$f" "$BACKUP_DIR/"
done

# 5. Extract overlay
echo "Extracting $TARBALL to / ..."
tar -xzf "$TARBALL" -C /

# 6. Fix executable permissions
chmod +x /etc/init.d/modeminit /etc/init.d/modemwebui /etc/init.d/mwbehavd /etc/init.d/mwrt-pbr /etc/init.d/mwfiles /etc/init.d/smsforward 2>/dev/null || true
chmod +x /www/cgi-bin/router3d-data 2>/dev/null || true
chmod +x /etc/uci-defaults/30_luci-theme-mwrt /etc/uci-defaults/99i-mwrt-luci-perf /etc/uci-defaults/99z-rax3000m-nand-opt 2>/dev/null || true
chmod +x /usr/bin/mwbehavd /usr/bin/atsd_tools /usr/bin/atsd_tools_cli /usr/bin/webuiserver /usr/bin/tom_modem /usr/bin/sms_tool /usr/bin/quectel-CM-5G-M /usr/bin/mwrt-gen-translations 2>/dev/null || true
chmod +x /usr/libexec/mwrt-* /usr/libexec/rpcd/luci.mwrt-* /usr/libexec/rpcd/mwrt-* /usr/libexec/mwfiles-job 2>/dev/null || true

# 7. Run UCI defaults & optimization scripts
echo "Applying RAX3000M NAND optimizations & Mwrt theme defaults..."
sh /etc/uci-defaults/30_luci-theme-mwrt || true
sh /etc/uci-defaults/99i-mwrt-luci-perf || true
sh /etc/uci-defaults/99z-rax3000m-nand-opt || true
sysctl -p /etc/sysctl.d/99-rax3000m-memopt.conf 2>/dev/null || true

# 8. Clear LuCI caches and restart web UI & services
rm -rf /tmp/luci-indexcache* /tmp/luci-modulecache/
/etc/init.d/rpcd restart 2>/dev/null || true
/etc/init.d/uhttpd restart 2>/dev/null || true
/etc/init.d/zram restart 2>/dev/null || true
/etc/init.d/modeminit enable 2>/dev/null || true
/etc/init.d/modeminit restart 2>/dev/null || true

echo "=== Done! Please hard-refresh your browser (Ctrl+F5) to load Mwrt UI & RAX3000M 3D Dashboard ==="
echo "Backup saved at: $BACKUP_DIR"
