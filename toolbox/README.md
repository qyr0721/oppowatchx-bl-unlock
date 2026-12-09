# WatchBLToolbox —— 图形化工具箱

把仓库里的四个 shell 脚本收进一个窗口，按正确顺序排列。双击运行，不用记命令。

```
toolbox/
├── toolbox.py                     # 主程序
├── WatchBLToolbox.exe             # 打包好的单文件（13 MB）
├── build.bat                      # 重新打包用
└── scripts/                       # 被打进 exe 的脚本
    ├── onestep-root.sh
    ├── set-frp-unlock.sh
    ├── flash-abl.sh
    └── backup-partitions.sh
```

---

## 运行环境

| 项目 | 要求 |
|---|---|
| 系统 | Windows 10 / 11 |
| Git Bash | 必需（脚本靠它执行），默认装在 `C:\Program Files\Git` |
| adb / fastboot | 必需，放在 exe 同目录、`platform-tools/` 或 PATH 里都行 |
| 驱动 | 设备能被 Windows 识别成 adb 接口 |

exe 会自动找 adb、fastboot、Git Bash，找不到会在日志里说明。

**注意：不能用 WSL 的 `C:\Windows\System32\bash.exe`** —— 工具箱会自动跳过它，只认 Git Bash。

---

## 界面

```
┌─ 设备状态 ─────────────────────────────────────────────┐
│ 连接：adb  f531cb83     SELinux：Permissive    root：uid=0(root) │
│ frp 末字节：0x01        abl md5：4da2637c...                    │
└────────────────────────────────────────────────────────┘

┌─ 准备 ────────┐  ┌─ 执行日志 ──────────────────────────┐
│ ① 检测设备状态 │  │ [22:15:03] 工具箱 v1.0               │
│ ② 备份全部分区 │  │ [22:15:03] adb: ...\adb.exe          │
│ ③ 临时 root    │  │ [22:15:04] 先点「① 检测设备状态」     │
├─ 解锁 ────────┤  │ [22:15:20] ── ③ 临时 root ──         │
│ ④ 置 frp 位   │  │ [22:15:21] $ onestep-root.sh         │
│ ⑤ 刷海外 ABL  │  │ [22:15:22]   0/7 前置检查             │
│ ⑥ 进 fastboot │  │ [22:15:24]   设备已连接               │
│ ⑦ 执行解锁    │  │ ...                                  │
├─ 收尾 ────────┤  │                                      │
│ ⑧ 刷回原厂    │  │                                      │
│ ⑨ 重启回系统  │  │                                      │
│ ④b 还原 frp   │  │                                      │
├─ 其它 ────────┤  │                                      │
│ ▶ 一键全流程  │  │                                      │
│ ⚠ 刷坏了怎么救│  │                                      │
└───────────────┘  └──────────────────────────────────────┘
```

---

## 各选项说明

### 准备

**① 检测设备状态**
检查 adb / fastboot 连接、SELinux、root 通道、frp 允许位、abl 校验值。**做任何事之前先点这个。**

顶部状态栏会实时显示，颜色表示状态：绿色正常、红色需要注意。

**② 备份全部分区**
把引导链、状态分区、AVB 元数据、GPT 全部 dd 出来拉回 PC。输出到 `backups/<时间戳>/`，带 MANIFEST 和恢复说明。

需要 root。**这一步做完再往下走。**

**③ 临时 root + Permissive**
用 DirtyFrag 改写 `liblog.so` 页缓存，植入 payload，加载 `dfselperm.ko`。零分区写入，重启即恢复。约 2 分钟，可能自动重启一次。

### 解锁

**④ 置 frp 解锁允许位**
把 frp 最后一字节置 1。只改 1 个字节，不在 vbmeta 校验范围内。

**改完必须立刻点 ⑥ 进 fastboot**，Android 启动会把它重置回 0。

**④b 还原 frp 允许位**
解锁失败想回原状时用。

**⑤ 刷入海外版 ABL**
先在上方选文件，再点这个按钮。写入前会识别镜像来源，写入后回读 md5 校验，不符自动回滚。

二次确认会列出三条必须满足的前提。

**⑥ 进入 fastboot**
`adb reboot bootloader`，然后等设备出现在 fastboot 列表。

**⑦ 执行解锁**
依次跑 `get_unlock_ability` / `flashing unlock` / `oem device-info`。

如果 `get_unlock_ability` 不是 1，会停下来提示检查 ④ 和 ⑤。

### 收尾

**⑧ 刷回原厂 ABL**
从设备上的备份恢复，回读 md5 校验。

**解锁后立刻做。** 国行 ABL 没有 `flash:` 命令，一旦离开 fastboot 就再也写不回去。

**⑨ 重启回系统**
从 fastboot 重启进 Android，等设备上线。

### 其它

**▶ 一键走完整个流程**
按顺序自动执行，每一步都停下来确认。中途失败就停，不继续往下走。

**⚠ 刷坏了怎么救**
弹出处置指引：断电方法、按键组合、EDL 说明。

---

## 安全设计

| 设计 | 说明 |
|---|---|
| 前置检查 | 每个需要 root 的按钮会先检查通道，没有就提示先跑 ③ |
| 二次确认 | 写 abl、解锁、刷回、一键流程都要点「是」 |
| 自动回滚 | 刷 abl 后回读 md5，不符立即恢复备份 |
| 状态颜色 | 顶部状态栏用颜色标出异常项 |
| 日志留痕 | 所有输出带时间戳，方便回看 |

---

## 自己重新打包

改完 `toolbox.py` 后运行 `build.bat`：

```bat
pip install pyinstaller
pyinstaller --onefile --windowed --name WatchBLToolbox ^
            --add-data "scripts;scripts" --clean --noconfirm toolbox.py
```

产物在 `dist\WatchBLToolbox.exe`。

自检（不开窗口）：

```bat
set WBL_SELFTEST=1
WatchBLToolbox.exe
```

结果写到 `selftest.txt`。

---

## 出问题时

**双击闪退**
先看 exe 同目录有没有 `crash.log`。有的话里面是完整堆栈。

**找不到 adb**
把 `adb.exe` 和 `fastboot.exe` 放到 exe 同目录，或建个 `platform-tools/` 文件夹放进去。

**找不到 bash**
装 [Git for Windows](https://git-scm.com/download/win)，默认路径就行。WSL 的 bash 不能用。

**按钮点了没反应**
先点「① 检测设备状态」。日志里会写为什么没继续。
