# OPPO Watch X / 一加手表 2 Bootloader 解锁（未成功）

---

## 原理

Android 设备解锁 BL 的标准流程：拿到 `unlock token`，进入 fastboot，执行 `flashing unlock`。

- **`unlock token`**：整条引导链没有发现任何令牌校验。解锁动作本身不要求任何凭证：

  ```text
  flashing unlock

    → 写 DeviceInfo+0xd（一个字节）

    → VBRwDeviceState(op=WRITE, buf, len)

    → TEE 内部的密钥完成落盘
  ```

  调用方拿不到也不需要拿任何令牌。`unlock token` 在这台设备上根本不存在。
- **进入 fastboot**：`adb reboot bootloader`。
- **`flashing unlock`**：这是唯一的、真正的难题——国行固件把这条命令删了。

### ABL fastboot 命令表对比

对比海外版 ABL 发现国行固件删掉了一整批命令：

| 命令 | 国行 | 海外 |
|:---|:---:|:---:|
| `flashing unlock` | ❌ | ✅ |
| `flashing lock` | ❌ | ✅ |
| `flashing get_unlock_ability` | ❌ | ✅ |
| `flashing avb_custom_key` | ❌ | ✅ |
| `flash:` | ❌ | ✅ |
| `erase:` | ❌ | ✅ |
| `set_active` | ❌ | ✅ |
| `download:` | ✅ | ✅ |
| `getvar:` | ✅ | ✅ |
| `reboot` | ✅ | ✅ |
| `oem device-info` | ✅ | ✅ |
| `oem enable/disable-charger-screen` | ✅ | ✅ |
| `oem off-mode-charge` | ✅ | ✅ |
| `oem select-display-panel` | ✅ | ✅ |

其中包含 `flashing unlock` 和 `flash`。

实测也印证了这一点：

```text
国行：  fastboot flashing unlock  → FAILED (remote: 'unknown command')
海外：  fastboot flashing unlock  → OKAY
```

由此我们不难看出：**当前唯一的障碍就是国行删掉了 `flashing unlock`。那么我们可以把海外版 ABL 刷进去，用它的命令解锁 bootloader，再刷回原 ABL。**

但「刷进去」这三个字，前提是它能通过验证。所以我们还得确认一件事——海外版 ABL 到底能不能在国行设备上引导。

### 可行性：海外版 ABL 能在国行设备上引导

我们逐项比对了 MBN 验签所需的全部字段：

| 检查项 | 国行 | 海外 |
|:---|:---|:---|
| `sw_id` | `0x1c` | `0x1c` |
| `oem_id` | `0x51` | `0x51` |
| `flags` | `0x02` | `0x02` |
| `soc_vers` | `0x0009005` | `0x0009005` |
| `p_paddr` | `0x9fa00000` | `0x9fa00000` |
| 证书链（6 张） | OPPO CA | OPPO CA，尾部 944 字节逐字节相同 |
| 分段哈希自洽 | 通过 | 通过 |
| ECDSA 签名 | `ecdsa-with-SHA384` | 同 |

36 个头部字段全部一致。因此我们得出结论：**两台表是同平台产品，硬件一样，启动链一样，签名密钥也一样。** 而且国行 XBL 里的 PIL 配置项 `[ABL]` 没有定义 `ResvMemoryStart`/`ResvMemorySize`，加载范围完全由 ELF 自己决定，所以海外版镜像那个略大的 `p_memsz` 不会成为障碍。

验证机制本身是「证书链 + 每段哈希自洽」，不是「整图摘要比对某个写死的常量」。只要是用同一套密钥签出来的镜像，就能过验签。**这两点合起来，海外版 ABL 刷进国行设备，跑起来没有问题。**

### 解锁动作到底做了什么

我们一路反汇编追下去，`flashing unlock` 最终落到的是：

```text
frp 分区最后一字节 bit0

  → ABL 启动时读入 IsAllowUnlock（全局 0x8aa58）

  → worker 0x53da0 判定

  → 写 DeviceInfo+0xd（is_unlocked）

  → ReadWriteDeviceInfo(WRITE)

  → Verified Boot 协议 → Keymaster TA → RPMB
```

注意最后一步的参数：`VBRwDeviceState(op, buf, len)`——只有操作类型、缓冲区指针、长度三个东西，**没有密钥、没有令牌、没有任何凭证**。真正的 HMAC 密钥在 TEE 内部，ABL 根本碰不到它，也不需要碰。

所以整条链就卡在一个 `IsAllowUnlock` 上。它的来源是 `frp` 分区的最后一字节，这一位默认是 0，ABL 看到 0 就会打印 `Flashing Unlock is not allowed` 然后返回。我们只需要在进 fastboot 之前把它置成 1。

---

## 解锁步骤

### ① 临时 root

先拿到 root，我们才有权限去改 `frp`、刷 `abl`。方案是 DirtyFrag（Dirty-Pipe 变种）改写 `/system/lib/liblog.so` 页缓存，植入 448 字节 ARM payload，按 `/proc/self/cmdline` 分流到 `vold` / `init` / `hal_wifi_default` / `installd` 四个域，分别完成「绑 loop0」「挂 vendor_file」「加载内核模块」「提供 uid=0 通道」。`dfselperm.ko` 把 `selinux_state.enforcing` 清零。

```bash
./scripts/onestep-root.sh
```

脚本自包含（38 个块以 `base64` 内嵌），跑完拿到：

```text
getenforce        Permissive
root 通道         uid=0(root)  context=u:r:su:s0
```

### ② 刷入海外版 ABL

```bash
# 先置 frp 允许位
./scripts/set-frp-unlock.sh

# 写入海外版 ABL
./scripts/flash-abl.sh overseas_abl.elf
```

脚本写入前会识别镜像来源，写入后回读 `md5` 校验，不符自动回滚。

### ③ 进入 fastboot 解锁

```bash
adb reboot bootloader

fastboot flashing get_unlock_ability    # 预期 1
fastboot flashing unlock                # 执行解锁
fastboot oem device-info                # 预期 Device unlocked: true
```

实测输出：

```text
get_unlock_ability: 1
OKAY [  0.075s]
Device unlocked: true
Device already : unlocked!        ← 重复执行时的幂等提示
```

~~### ④ 立刻刷回原厂 ABL~~

~~证据（来自Antigravity）：~~
~~Ran find code references to flashing unlock handlers~~
~~Ran locate flashing unlock handler function address~~
~~Ran disassemble flashing unlock handler and command table~~
~~Ran disassemble SetDeviceUnlock at 0x53da0~~
~~Ran disassemble unlock post-actions and reboot logic~~
~~Ran verify 0x9890, 0x54468, and rest of 0x19f18~~
~~Ran verify RebootDevice callers and critical partition check~~
~~Ran check IsCriticalPartition logic at 0x53568~~
~~Ran dump CriticalPartitions list from 0x6d370~~

~~对 ABL_OWWE231.elf 进行了反汇编核实，结论非常明确：~~

~~**解锁后会不会立即执行重启？**~~
~~**不会。解锁完成后会直接返回 `OKAY` 并停留在 Fastboot，不会立即重启。**~~

~~反汇编证据如下：~~
~~- `flashing unlock` 对应的入口函数为 `0x51430`，直接调用 `SetDeviceUnlock(1)`（`0x53da0`）。~~
~~- 在 `0x53da0` 中：~~
~~  1. 校验 `IsUnlocked()` 与 `IsAllowUnlock`（未通过则报 `Flashing Unlock is not allowed`）。~~
~~  2. 调用 `0x19f18(0, 1)` 将解锁状态写入 `devinfo`，并将 `recovery\n--wipe_data\n--reason=MasterClearConfirm\n--locale=en_US\n` 写入 `misc` 分区（**此函数内不触发重启**）。~~
~~  3. 写入成功后，在 `0x53e70` 发送 `FastbootOkay("")`，接着在 `0x53e80` 调用 `0x95c4`：~~
~~     - 若返回非 0，则直接跳转到 `0x53e58` 返回，**跳过** `0x53ea8` 处的 `RebootDevice(1)`（`0x1da10`）。~~
~~     - 而 **`0x95c4` 内部直接硬编码 `mov w0, #1; ret`（恒返回 1）**。~~
~~- 因此 `0x53ea8` 的重启分支永远不会被执行，解锁后设备会继续停留在 Fastboot。~~

~~`./scripts/flash-abl.sh --restore`~~  
~~`fastboot reboot`~~

~~这一步不能省，原因是两个系统的差异决定了海外版 ABL 引导不了国行设备：~~

~~| | 国行 ColorOS | 海外 WearOS |~~
~~|---|---|---|~~
~~| 系统分区 | 单槽 `swap` | `swap_a` / `vbmeta_a` |~~
~~| 启动分区 | `boot` | 额外需要 `init_boot` |~~
~~| 启动配置 | 无 | 需要 `#BOOTCONFIG` |~~
~~| 板级数据 | 12 处使用 `oplusreserve` | 不使用 |~~

~~海外版 ABL 加载时找不到 `init_boot` 和 `BOOTCONFIG`，启动流程会停在中途。而 OPPO Watch 似乎阉割了 fastboot 模式的进入方式，导致重启后 `abl` 分区就再也无法写入，只能前往售后 EDL 救砖。~~

~~所以刷回必须在 fastboot 内完成。解锁状态存在 RPMB，与 ABL 无关，EDL 刷机不影响解锁状态。~~

**已证明 `flash:` 命令调用的 Critical Partition 校验函数，直接报错 `Flashing is not allowed for Critical Partitions`，拒绝刷入。因此方案失败。除非接受必须前往售后进行救砖的事实。**

---

## 图形化工具箱

不想敲命令的话，用 [`toolbox/WatchBLToolbox.exe`](toolbox/) —— 双击运行，
所有步骤都做成按钮，带状态检测、二次确认、自动回滚。

详见 [`toolbox/README.md`](toolbox/README.md)。

---

## 免责声明

本项目仅供**学习与研究**使用，用于理解 Android 设备的启动链、引导程序验证机制
与内核安全机制。

使用者应确保对自己操作的设备拥有合法所有权。因使用本项目内容导致的任何后果
——包括但不限于设备无法启动、数据丢失、保修失效、硬件损坏——**均由使用者自行承担**，
作者不承担任何责任。

请务必在操作前完成分区备份，并充分理解每一步的作用与风险。如果你不确定某个步骤
的后果，请不要执行它。
