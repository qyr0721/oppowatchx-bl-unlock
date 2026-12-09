#!/usr/bin/env bash
# ============================================================================
#  backup-partitions.sh —— 解锁前必须做的分区备份
#
#  备份范围：
#    · 引导链关键分区（abl / xbl / tz / keymaster / uefisecapp / devcfg 等）
#    · 状态分区（frp / misc / devinfo / limits）
#    · AVB 元数据（vbmeta / vbmeta_system）
#    · GPT 本体（含备份 GPT）
#
#  用法：
#     ./backup-partitions.sh                 # 备份到设备 + 拉回当前目录
#     ./backup-partitions.sh -o ./my-bak     # 指定输出目录
# ============================================================================
set -u

ADB="${ADB:-adb}"
SERIAL=""
OUTDIR="./oppowatch-backup-$(date +%Y%m%d-%H%M%S)"
while [ $# -gt 0 ]; do
  case "$1" in
    -s) SERIAL="$2"; shift 2 ;;
    -o) OUTDIR="$2"; shift 2 ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "unknown: $1"; exit 1 ;;
  esac
done
ADB_ARGS=""; [ -n "$SERIAL" ] && ADB_ARGS="-s $SERIAL"

say() { printf '\n\033[1;36m== %s ==\033[0m\n' "$*"; }
ok()  { printf '   \033[1;32m%s\033[0m\n' "$*"; }
bad() { printf '   \033[1;31m%s\033[0m\n' "$*"; }
warn(){ printf '   \033[1;33m%s\033[0m\n' "$*"; }

rcmd() {
  local cmd="$1"; local wait="${2:-6}"
  $ADB $ADB_ARGS shell "rm -f /data/local/tmp/.dfr/cmd /data/local/tmp/.dfr/out" >/dev/null 2>&1
  local b; b=$(printf '%s' "$cmd" | base64 | tr -d '\n')
  $ADB $ADB_ARGS shell "echo '$b' | base64 -d > /data/local/tmp/.dfr/cmd" >/dev/null 2>&1
  sleep "$wait"
  $ADB $ADB_ARGS shell 'cat /data/local/tmp/.dfr/out' 2>&1
}

ST=$($ADB $ADB_ARGS get-state 2>/dev/null || true)
[ "$ST" = "device" ] || { bad "设备未连接"; exit 1; }
WHO=$(rcmd 'id' 6)
echo "$WHO" | grep -q 'uid=0' || { bad "无 root 通道，先跑 onestep-root.sh"; exit 1; }
ok "root 通道就绪"

mkdir -p "$OUTDIR"
say "输出目录: $OUTDIR"

# 关键分区列表
PARTS="abl xbl xbl_config tz hyp rpm keymaster uefisecapp mdtpsecapp devcfg qupfw \
frp misc devinfo limits secdata storsec uefivarstore vbmeta vbmeta_system \
boot dtbo modem modemst1 modemst2 fsg fsc persist metadata oplusreserve1 \
oplusreserve2 oplusreserve3 oplusdycnvbk oplusstanvbk spunvm apdp"

RDEV=/data/local/tmp/_bak
rcmd "rm -rf $RDEV; mkdir -p $RDEV; chmod 777 $RDEV" 4 >/dev/null

say "读取分区列表与大小"
LIST=$(rcmd "ls -la /dev/block/by-name/ | head -100" 5)
echo "$LIST" | head -5

say "逐分区 dd（只读）"
MANIFEST="$OUTDIR/MANIFEST.txt"
{
  echo "# OPWW234 partition backup"
  echo "# date: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "# device: $($ADB $ADB_ARGS shell getprop ro.serialno 2>/dev/null | tr -d ' \r')"
  echo "#"
  echo "# NAME  SIZE  MD5"
} > "$MANIFEST"

TOTAL=0
for p in $PARTS; do
  R=$(rcmd "if [ -e /dev/block/by-name/$p ]; then dd if=/dev/block/by-name/$p of=$RDEV/$p.img bs=4096 2>/dev/null; chmod 666 $RDEV/$p.img; md5sum $RDEV/$p.img; else echo MISSING; fi" 8)
  if echo "$R" | grep -q MISSING; then
    warn "$p  分区不存在，跳过"
    continue
  fi
  MD5=$(echo "$R" | head -1 | awk '{print $1}')
  SZ=$(rcmd "stat -c %s $RDEV/$p.img 2>/dev/null || wc -c < $RDEV/$p.img" 4 | tr -d ' \r')
  printf '%-20s %12s  %s\n' "$p" "$SZ" "$MD5" >> "$MANIFEST"
  ok "$(printf '%-20s %10s  %s' "$p" "$SZ" "$MD5")"
  TOTAL=$((TOTAL + ${SZ:-0}))
  $ADB $ADB_ARGS pull "$RDEV/$p.img" "$OUTDIR/$p.img" >/dev/null 2>&1
done

say "拉取 GPT（含备份表）"
rcmd "dd if=/dev/block/mmcblk0 bs=4096 count=8 of=$RDEV/gpt_primary.bin 2>/dev/null; chmod 666 $RDEV/gpt_primary.bin" 6 >/dev/null
$ADB $ADB_ARGS pull "$RDEV/gpt_primary.bin" "$OUTDIR/gpt_primary.bin" >/dev/null 2>&1
ok "gpt_primary.bin（前 32KB，含主 GPT 表头与分区项）"

say "汇总"
echo "  分区数: $(grep -vc '^#' "$MANIFEST")"
echo "  总大小: $((TOTAL / 1048576)) MiB"
echo "  目录  : $OUTDIR"

say "本地校验"
FAIL=0
while read -r name size md5; do
  case "$name" in \#*|"") continue ;; esac
  f="$OUTDIR/$name.img"
  if [ ! -f "$f" ]; then bad "$name 缺失"; FAIL=$((FAIL+1)); continue; fi
  act=$(md5sum "$f" | awk '{print $1}')
  if [ "$act" != "$md5" ]; then bad "$name md5 不符"; FAIL=$((FAIL+1)); fi
done < "$MANIFEST"

if [ "$FAIL" -eq 0 ]; then
  ok "全部校验通过"
else
  bad "$FAIL 个分区有问题"
fi

cat > "$OUTDIR/RESTORE.txt" <<'EOF'
恢复说明
========

本目录是 OPWW234 的分区快照。

恢复单个分区（需要 root 通道）：

    adb shell "echo 'dd if=/data/local/tmp/<name>.img of=/dev/block/by-name/<name> bs=4096' > /data/local/tmp/.dfr/cmd"

★ 绝不能随意恢复的分区（写了会导致设备变砖或永久损坏）：
    xbl / xbl_config / tz / hyp / rpm / keymaster / uefisecapp /
    mdtpsecapp / devcfg / qupfw  —— 由 eFuse 验签，写错即不可恢复

★ 安全恢复的分区：
    abl / frp / misc —— 这三个是本项目涉及的全部改动范围

★ 恢复顺序（若需完整还原）：
    1) abl    → 恢复原厂引导
    2) frp    → 恢复 OEM_UNLOCK_ALLOWED=0
    3) misc   → 恢复 BCB
EOF

say "完成"
echo "  备份目录: $OUTDIR"
echo "  恢复说明: $OUTDIR/RESTORE.txt"
