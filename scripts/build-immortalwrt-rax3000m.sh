#!/usr/bin/env bash
set -euo pipefail

# Build Mwrt-Ported Firmware for CMCC RAX3000M NAND (MT7981B / 128MB SPI-NAND / 512MB RAM)
# Usage: ./scripts/build-immortalwrt-rax3000m.sh [balanced|lite|openclash] [branch]

PROFILE="${1:-balanced}"
BRANCH="${2:-openwrt-24.10-6.6}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PORT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
CFG="$PORT_DIR/configs/rax3000m-nand-${PROFILE}.config"
WORK_DIR="${WORK_DIR:-$PORT_DIR/build_openwrt}"

if [ ! -f "$CFG" ]; then
    echo "ERROR: Config profile not found: $CFG"
    echo "Available: balanced, lite, openclash"
    exit 1
fi

echo "==> [1/5] Cloning padavanonly/immortalwrt-mt798x-6.6 ($BRANCH) into $WORK_DIR"
if [ ! -d "$WORK_DIR/.git" ]; then
    git clone --depth=1 -b "$BRANCH" https://github.com/padavanonly/immortalwrt-mt798x-6.6.git "$WORK_DIR"
fi

cd "$WORK_DIR"

echo "==> [2/5] Updating feeds (PassWall2, OpenClash, OpenAppFilter)"
grep -q "passwall_packages" feeds.conf.default || echo "src-git passwall_packages https://github.com/Openwrt-Passwall/openwrt-passwall-packages.git;main" >> feeds.conf.default
grep -q "passwall2" feeds.conf.default || echo "src-git passwall2 https://github.com/Openwrt-Passwall/openwrt-passwall2.git;main" >> feeds.conf.default
grep -q "openclash" feeds.conf.default || echo "src-git openclash https://github.com/vernesong/OpenClash.git;master" >> feeds.conf.default
grep -q "oaf" feeds.conf.default || echo "src-git oaf https://github.com/destan19/OpenAppFilter.git;master" >> feeds.conf.default
./scripts/feeds update -a
./scripts/feeds install -a

echo "==> [3/5] Installing RAX3000M NAND .config ($PROFILE), LAN IP 192.168.6.1, and Mwrt ported files/ overlay"
sed -i 's/192.168.1.1/192.168.6.1/g' package/base-files/files/bin/config_generate
cp "$CFG" .config
rm -rf files
mkdir -p files
rsync -a "$PORT_DIR/files/" files/
chmod +x files/etc/init.d/* files/etc/uci-defaults/* files/www/cgi-bin/* 2>/dev/null || true
chmod +x files/usr/bin/* files/usr/libexec/* files/usr/libexec/rpcd/* 2>/dev/null || true
make defconfig

echo "==> [4/5] Downloading packages & compiling (this may take 20-45 minutes on first run)"
make download -j"$(nproc)"
make -j"$(nproc)" || make -j1 V=s

echo "==> [5/5] Build complete! Checking image size for 128MB SPI-NAND:"
ls -lh bin/targets/mediatek/filogic/*rax3000m-nand*
