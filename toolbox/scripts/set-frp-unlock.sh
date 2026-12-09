#!/usr/bin/env bash
# ============================================================================
#  set-frp-unlock.sh —— 把 frp 分区的 OEM_UNLOCK_ALLOWED 位置 1
#
#  作用：让 ABL 启动时把 IsAllowUnlock 设为 1，从而放行 flashing unlock
#  风险：极低。frp 不在 vbmeta 校验范围内，只改最后 1 个字节
#  可逆：有备份即可 dd 刷回
#
#  重要：Android 启动时会把这个字节重置回 0
#        → 必须在改完之后「立刻」reboot bootloader，不能让 Android 完整启动
#
#  用法：
#     ./set-frp-unlock.sh            # 置 1
#     ./set-frp-unlock.sh --revert   # 恢复 0
# ============================================================================
set -u

ADB="${ADB:-adb}"
SERIAL=""
REVERT=0
while [ $# -gt 0 ]; do
  case "$1" in
    -s) SERIAL="$2"; shift 2 ;;
    --revert) REVERT=1; shift ;;
    -h|--help) sed -n '2,18p' "$0"; exit 0 ;;
    *) echo "unknown: $1"; exit 1 ;;
  esac
done
ADB_ARGS=""; [ -n "$SERIAL" ] && ADB_ARGS="-s $SERIAL"

say() { printf '\n\033[1;36m== %s ==\033[0m\n' "$*"; }
ok()  { printf '   \033[1;32m%s\033[0m\n' "$*"; }
bad() { printf '   \033[1;31m%s\033[0m\n' "$*"; }

# root 通道执行器
rcmd() {
  local cmd="$1"
  $ADB $ADB_ARGS shell "rm -f /data/local/tmp/.dfr/cmd /data/local/tmp/.dfr/out" >/dev/null 2>&1
  # 用 base64 传递命令，避免引号问题
  local b
  b=$(printf '%s' "$cmd" | base64 | tr -d '\n')
  $ADB $ADB_ARGS shell "echo '$b' | base64 -d > /data/local/tmp/.dfr/cmd" >/dev/null 2>&1
  sleep "${2:-6}"
  $ADB $ADB_ARGS shell 'cat /data/local/tmp/.dfr/out' 2>&1
}

DEV=/dev/block/by-name/frp
LAST=524287          # 分区 524288 字节，最后一字节
BK=/data/local/tmp/.dfr/frp_original.img

say "检查设备"
ST=$($ADB $ADB_ARGS get-state 2>/dev/null || true)
[ "$ST" = "device" ] && ok "adb 在线" || { bad "设备未连接"; exit 1; }
ENF=$($ADB $ADB_ARGS shell getenforce 2>&1 | tr -d ' \r')
ok "getenforce = $ENF"

say "确认 root 通道"
WHO=$(rcmd 'id' 6)
if echo "$WHO" | grep -q 'uid=0'; then
  ok "uid=0"
else
  bad "无 root 通道，请先运行 onestep-root.sh"
  echo "$WHO"
  exit 1
fi

say "备份 frp（若尚未备份）"
OUT=$(rcmd "if [ -f $BK ]; then echo EXISTS; else dd if=$DEV of=$BK bs=4096 2>/dev/null; chmod 666 $BK; echo CREATED; fi" 8)
echo "$OUT"
MD5=$(rcmd "md5sum $BK" 4 | awk '{print $1}')
ok "备份 md5 = $MD5"

if [ "$REVERT" = "1" ]; then
  say "恢复 frp 最后一字节为 00"
  rcmd "printf '\000' | dd of=$DEV bs=1 seek=$LAST count=1 conv=notrunc 2>/dev/null; sync" 6 >/dev/null
else
  say "设置 frp 最后一字节为 01（OEM_UNLOCK_ALLOWED=1）"
  rcmd "printf '\001' | dd of=$DEV bs=1 seek=$LAST count=1 conv=notrunc 2>/dev/null; sync" 6 >/dev/null
fi

say "回读验证"
VAL=$(rcmd "dd if=$DEV bs=1 skip=$LAST count=1 2>/dev/null | od -An -tx1" 5 | tr -d ' \r\n')
if [ "$REVERT" = "1" ]; then
  [ "$VAL" = "00" ] && ok "frp[0x7ffff] = 0x00 ✓" || bad "frp[0x7ffff] = $VAL（期望 00）"
else
  [ "$VAL" = "01" ] && ok "frp[0x7ffff] = 0x01 ✓" || bad "frp[0x7ffff] = $VAL（期望 01）"
fi

say "差异确认（应恰好 1 字节）"
DIFF=$(rcmd "cmp -l $BK $DEV 2>/dev/null | head -3" 5)
echo "$DIFF"

say "完成"
if [ "$REVERT" != "1" ]; then
  cat <<'EOF'
   ★ 重要提醒 ★

   Android 启动时会把这一位重置回 0。
   所以下一步必须「立刻」reboot bootloader：

       adb reboot bootloader

   不能让 Android 完整启动，否则改动会失效。
EOF
fi
