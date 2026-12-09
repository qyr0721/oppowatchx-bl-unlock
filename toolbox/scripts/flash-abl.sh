#!/usr/bin/env bash
# ============================================================================
#  flash-abl.sh —— 把工程版 ABL 写入 abl 分区
#
#  ★★★ 警告 ★★★
#  这是本仓库唯一会写引导链分区的脚本。写错会导致设备无法启动。
#  执行前必须满足：
#    ① 已有原厂 abl 备份并已拉回 PC
#    ② 已知这是一份海外版（WearOS）ABL，用完必须立即刷回国行
#    ③ 已知晓失败后需要 EDL / 售后
#
#  用法：
#     ./flash-abl.sh <工程版abl文件>          # 写入
#     ./flash-abl.sh --restore                # 刷回原厂（从设备备份）
# ============================================================================
set -u

ADB="${ADB:-adb}"
SERIAL=""
SRC=""
RESTORE=0
while [ $# -gt 0 ]; do
  case "$1" in
    -s) SERIAL="$2"; shift 2 ;;
    --restore) RESTORE=1; shift ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) SRC="$1"; shift ;;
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

DEV=/dev/block/by-name/abl
PARTSZ=1048576
BAK=/data/local/tmp/.dfr/abl_original.img
EXP_STOCK=4da2637cc39be4d612974bb77172328e

say "确认设备与 root 通道"
ST=$($ADB $ADB_ARGS get-state 2>/dev/null || true)
[ "$ST" = "device" ] && ok "adb 在线" || { bad "设备未连接"; exit 1; }
WHO=$(rcmd 'id' 6)
echo "$WHO" | grep -q 'uid=0' && ok "uid=0" || { bad "无 root 通道，先跑 onestep-root.sh"; exit 1; }

say "备份原厂 abl（若尚未备份）"
OUT=$(rcmd "if [ -f $BAK ]; then echo EXISTS; else dd if=$DEV of=$BAK bs=4096 2>/dev/null; chmod 666 $BAK; echo CREATED; fi" 8)
echo "$OUT"
MD5=$(rcmd "md5sum $BAK" 4 | awk '{print $1}')
if [ "$MD5" = "$EXP_STOCK" ]; then
  ok "备份 md5 = $MD5（与原厂一致）"
else
  warn "备份 md5 = $MD5（与原厂 $EXP_STOCK 不同）"
  warn "如果设备已被改过，这个「备份」就不是原厂镜像了"
fi

# ---------------------------------------------------------------------------
if [ "$RESTORE" = "1" ]; then
  say "刷回原厂 abl（从设备上的备份）"
  rcmd "dd if=$BAK of=$DEV bs=4096 conv=notrunc 2>&1; sync" 10 | tail -3
  ACT=$(rcmd "md5sum $DEV" 5 | awk '{print $1}')
  [ "$ACT" = "$EXP_STOCK" ] && ok "回读 md5 = $ACT ✓" || bad "回读 md5 = $ACT（期望 $EXP_STOCK）"
  say "完成 —— 现在可以 reboot 回 Android"
  exit 0
fi

# ---------------------------------------------------------------------------
[ -z "$SRC" ] && { bad "未指定 ABL 文件"; exit 1; }
[ -f "$SRC" ] || { bad "文件不存在: $SRC"; exit 1; }

SIZE=$(wc -c < "$SRC" | tr -d ' ')
say "源文件检查"
ok "大小 = $SIZE 字节"
if [ "$SIZE" -gt "$PARTSZ" ]; then
  bad "超出分区大小 $PARTSZ"; exit 1
fi

MD5SRC=$(md5sum "$SRC" | awk '{print $1}')
ok "md5 = $MD5SRC"

say "镜像来源识别"
# 解压 0x1078 处的 LZMA，检查关键字符串
TMPD=$(mktemp -d); trap 'rm -rf "$TMPD"' EXIT
python3 - "$SRC" "$TMPD/inner.bin" <<'PY' 2>/dev/null || echo "   (python3 不可用，跳过静态检查)"
import sys, lzma, struct
src, dst = sys.argv[1], sys.argv[2]
d = open(src, 'rb').read()
# MZ 可能不在 0，扫一下
mz = d.find(b'MZ')
if mz < 0: sys.exit(1)
props = d[0x1078:0x1078+5]
uncomp = struct.unpack_from('<Q', d, 0x1078+5)[0]
try:
    out = lzma.decompress(props + struct.pack('<Q', uncomp) + d[0x1085:], format=lzma.FORMAT_ALONE)
except Exception:
    sys.exit(1)
open(dst,'wb').write(out)
PY

if [ -f "$TMPD/inner.bin" ]; then
  INNER="$TMPD/inner.bin"
  ok "已解压到 $(( $(wc -c < "$INNER") )) 字节"
  echo
  INITBOOT=$(grep -ac "init_boot" "$INNER" 2>/dev/null || echo 0)
  BOOTCFG=$(grep -ac "BOOTCONFIG" "$INNER" 2>/dev/null || echo 0)
  OPWW234=$(grep -ac "OPWW234" "$INNER" 2>/dev/null || echo 0)
  OLDSTYLE=$(grep -ac "source_code/android/out/target" "$INNER" 2>/dev/null || echo 0)
  NEWSTYLE=$(grep -ac "android/kernel_platform" "$INNER" 2>/dev/null || echo 0)
  echo "   init_boot        出现 $INITBOOT 次"
  echo "   BOOTCONFIG       出现 $BOOTCFG 次"
  echo "   OPWW234          出现 $OPWW234 次"
  echo "   国行代码树标识    出现 $OLDSTYLE 次"
  echo "   海外版代码树标识  出现 $NEWSTYLE 次"
  echo
  if [ "$INITBOOT" != "0" ] || [ "$BOOTCFG" != "0" ] || [ "$NEWSTYLE" != "0" ]; then
    say "识别结果：海外版 ABL（WearOS）"
    cat <<'WARN'
   它能：通过验签、启动、进 fastboot、执行 flashing unlock
   它不能：加载国行 ColorOS（缺 init_boot / BOOTCONFIG）

   ★ 只能当临时工具 ★
   刷入 → fastboot → 解锁 → 立刻执行本脚本 --restore

   原厂 ABL 没有 flash: 命令。一旦离开 fastboot 回到 Android，
   abl 分区就无法再写入，而海外版 ABL 又跑不了国行系统。
WARN
    echo
    if [ "${FORCE:-0}" != "1" ]; then
      printf '   确认继续？输入大写 YES: '
      read -r ans
      [ "$ans" = "YES" ] || { bad "已取消"; exit 1; }
    fi
  else
    say "识别结果：国行 ABL（ColorOS）"
    warn "这是原厂引导程序，用于恢复，不带解锁能力。"
  fi
fi

# ---------------------------------------------------------------------------
say "补齐到分区大小并推入"
PAD="$TMPD/padded.img"
cp "$SRC" "$PAD"
truncate -s "$PARTSZ" "$PAD" 2>/dev/null || dd if=/dev/zero of="$PAD" bs=1 count=0 seek="$PARTSZ" 2>/dev/null
MD5PAD=$(md5sum "$PAD" | awk '{print $1}')
ok "补齐后 md5 = $MD5PAD"

$ADB $ADB_ARGS push "$PAD" /data/local/tmp/.dfr/abl_new.img >/dev/null 2>&1
ok "已推入 /data/local/tmp/.dfr/abl_new.img"

say "写入并校验（失败自动回滚）"
SCRIPT=$(cat <<EOF
set -e
DEV=$DEV
NEW=/data/local/tmp/.dfr/abl_new.img
BAK=$BAK
EXPNEW=$MD5PAD
echo "before: \$(md5sum \$DEV | cut -d' ' -f1)"
dd if=\$NEW of=\$DEV bs=4096 conv=notrunc 2>&1 | tail -1
sync
ACT=\$(md5sum \$DEV | cut -d' ' -f1)
echo "readback: \$ACT"
if [ "\$ACT" = "\$EXPNEW" ]; then
  echo "VERIFY=OK"
else
  echo "VERIFY=MISMATCH -> rollback"
  dd if=\$BAK of=\$DEV bs=4096 conv=notrunc 2>&1 | tail -1
  sync
  echo "after rollback: \$(md5sum \$DEV | cut -d' ' -f1)"
  echo "ROLLBACK_DONE"
fi
EOF
)
rcmd "$SCRIPT" 20

say "完成"
cat <<'EOF'
   ★ 下一步（顺序不能错）★

   1) 立刻 reboot bootloader（保住 frp 改动）

          adb reboot bootloader

   2) 进 fastboot 后确认解锁通道：

          fastboot flashing get_unlock_ability    # 期望 1
          fastboot flashing unlock                # 执行解锁

   3) 解锁成功后，★★★ 立刻刷回原厂 ABL ★★★

          ./flash-abl.sh --restore

      （工程版 ABL 有 flash: 命令，可以在这个阶段刷回；
        原厂 ABL 没有 flash: 命令，所以必须趁现在）

   4) 然后 reboot，Android 正常启动，且已解锁
EOF
