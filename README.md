# Mwrt (AP3000M) → CMCC RAX3000M NAND 移植与内存/闪存优化套件

本项目基于对 `Mwrt-ap3000m-1169-24-20261214.bin` 固件包的完整 REA 逆向拆解，提取并适配了 Mwrt 5.1.1169-24 的主题皮肤体系、3D 路由器主图与拓扑架构、5G 模组管理与定制插件，并针对 **CMCC RAX3000M NAND 版（MT7981B / 512MB RAM / 128MB SPI-NAND）** 完成了硬件端口适配与闪存/内存瘦身优化。

> ⚠️ **严禁直刷原包**：原 `Mwrt-ap3000m-1169-24-20261214.bin` 使用 eMMC 设备树（`snand` 处于 `disabled` 状态）且 SquashFS 高达 **142.19 MB**（超过 RAX3000M 整颗 128 MB NAND 闪存），直刷必定变砖或循环重启。

---

## 目录结构

- `files/` — 已完成瘦身与 RAX3000M NAND 适配的 OpenWrt/ImmortalWrt 覆盖层（810 个核心文件，仅 14.74 MB 未压缩 / 约 **3.8 MB** XZ 压缩）：
  - **主题与四套皮肤**：`luci-theme-Mwrt` + `header.ut`/`footer.ut` 注入的 `Aurora（极光）`/`Flat（扁平）`/`Glass（毛玻璃）`/`Water（水玻璃）` 皮肤
  - **3D 主图与拓扑适配**：已改造 `/www/cgi-bin/router3d-data`、`/usr/lib/lua/luci/view/zmode/modem_info.htm`、`/www/luci-static/resources/mwrt-topo.js`、`/usr/lib/lua/luci/controller/modem.lua`，新增 `RAX3000M` 机型识别、MT7531 交换机 DSA 网口（`lan1`~`lan3`）+ `eth1` WAN + USB 3.0 端口映射及轻量化 `rax3000m.png`（9.2 KB，可自由替换为实拍透明 PNG）
  - **5G 通讯壳与定制插件**：`luci-app-WTModem`（精简掉 14.76MB `frpc`、20 张其他机型 PNG 与 `.bak` 冗余）、`luci-app-qmodem` 全家桶、`luci-app-mwbehav` + `mwrt-behav`、`luci-app-mwpbr` + `mwrt-pbr`、`luci-app-mwfiles`、`luci-app-mwcloud`、`luci-app-mwpw`
  - **NAND/RAM 优化补丁**：
    - `/etc/init.d/modeminit`：将每次开机向 `/overlay` 复制 3.4 MB 的 `cp -r` 改为**符号链接 `ln -sfn`**，彻底消除 NAND 擦写损耗与空间翻倍
    - `/etc/sysctl.d/99-rax3000m-memopt.conf`：512MB 内存 `swappiness`/`conntrack`/`vfs_cache_pressure` 调优
    - `/etc/uci-defaults/99z-rax3000m-nand-opt`：自动开启 128MB LZ4 ZRAM、MT7981B HNAT/WED 硬件加速、关闭无风扇机型 PWM 轮询、开启 USB 5G 模组自动扫描
- `configs/` — 三档针对 128MB SPI-NAND 优化的 ImmortalWrt 编译配置：
  - `rax3000m-nand-lite.config`（极简版：SquashFS ~34MB，剩余 `/overlay` > 70MB）
  - `rax3000m-nand-balanced.config`（**推荐平衡版**：含 PassWall2 + `sing-box` 单核，SquashFS ~52MB，剩余 `/overlay` > 50MB）
  - `rax3000m-nand-openclash.config`（OpenClash 单核版：SquashFS ~56MB，剩余 `/overlay` > 46MB）
- `.github/workflows/build-rax3000m-nand.yml` — GitHub Actions 云编译工作流（推荐 Windows 用户直接使用）
- `scripts/build-immortalwrt-rax3000m.sh` — Ubuntu / WSL2 本地编译脚本
- `scripts/deploy-to-rax3000m.sh` — 在线覆盖移植脚本（适用于已刷入 `padavanonly/immortalwrt-mt798x` 24.10 的 RAX3000M NAND 路由器）
- `optional_assets/modem-web-spa/` — 从 `WTModem` 剥离出的 6.49MB FM350/高通 WebUI（如需使用，按需复制回 `files/usr/share/modem/web/`）

---

## 快速使用方式

### 方式一：GitHub Actions 云编译完整 RAX3000M NAND 刷机包（最推荐）
1. 将本目录推送到你的 GitHub 仓库。
2. 打开 **Actions → Build Mwrt-Port for CMCC RAX3000M NAND → Run workflow**，选择配置档（推荐 `balanced`）。
3. 下载产物中的 `immortalwrt-mediatek-filogic-cmcc_rax3000m-nand-squashfs-sysupgrade.bin` 在 U-Boot 或 LuCI 中刷入。

### 方式二：在已刷 Padavanonly ImmortalWrt 24.10 的 RAX3000M NAND 上在线部署
```bash
# 1. 在电脑端打包覆盖层
tar -czf mwrt-rax3000m-overlay.tar.gz -C files .

# 2. 上传到路由器 /tmp
scp mwrt-rax3000m-overlay.tar.gz scripts/deploy-to-rax3000m.sh root@192.168.1.1:/tmp/

# 3. SSH 登录路由器执行（脚本自带机型/架构/剩余空间预检与自动备份）
sh /tmp/deploy-to-rax3000m.sh /tmp/mwrt-rax3000m-overlay.tar.gz
```

> 注：如果在线部署时依赖包（如 `kmod-oaf`、`ucode-mod-ubus`、`libqmi`、`zram-swap`）尚未安装，可先通过 `opkg update && opkg install ...` 安装对应基础依赖，或直接使用方式一编译完整固件（所有文件压入 XZ SquashFS，最省 NAND 空间）。
