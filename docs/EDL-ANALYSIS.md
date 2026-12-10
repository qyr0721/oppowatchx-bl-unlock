# 为什么刷入海外版 ABL 后进不了 EDL —— 技术分析

> 结论先行：**「刷海外版 ABL 导致进不了 EDL」这个因果关系不成立。**
> EDL 的入口在 PBL，不在 ABL。刷 ABL 不改变设备的 EDL 能力。
> 进不去是时序和触发条件的问题，另有解释。

---

## 一、EDL 在哪一层

```
上电 / 复位
   │
   ├─ PBL（Primary Boot Loader，固化在 SoC 内 ROM）
   │    │  ★ EDL 入口在这一层
   │    │  检测条件：
   │    │    · USB D+ 与 GND 短接        → 强制进 Sahara
   │    │    · IMEM 中的 EDL cookie 匹配  → 进 Sahara
   │    │    · PMIC 按键状态符合条件
   │    │  满足 → USB 枚举 05C6:9008，等待 programmer
   │    ▼
   ├─ XBL（UEFI，在 xbl 分区）
   │    │  可从 uefiplat.cfg 读 DloadCookieAddr 写 cookie 后复位
   │    │  本设备：该配置未定义 → 这条路径不可用
   │    ▼
   ├─ ABL（fastboot，在 abl 分区）  ← 我们刷的就是这个
   │    │  本设备 OWWE231：无任何 EDL 命令
   │    ▼
   └─ kernel (boot / Android)
```

**ABL 只是被 XBL 加载的一个 payload。它坏了，PBL 和 XBL 依然完好。**

---

## 二、实证：ABL 里的 EDL 痕迹及为何用不上

### 关键词搜索

对 OWWE231 ABL（577,736 字节）和 OPWW234 原厂 ABL（454,856 字节）全文搜索：

```
edl 0 次   EDL 0 次   dload 0 次   Dload 0 次   sahara 0 次   Sahara 0 次
```

**只有 1 处 `Edl`**：

```
@0x68716  "Failed to WriteRecoveryMessageEdl: %r"
对应 VA 0x68640
```

### 这处 `WriteRecoveryMessageEdl` 是什么

它出现在 ABL 的 `LinuxLoaderEntry` 加载流程里（调用点 VA 0x565fc）：

```asm
0x565ac  mov   w8, #1
0x565b0  strb  w8, [x23, #0xeec]     ; 置标志
0x565b4  bl    #0x19028              ; WriteRecoveryMessage 实现
0x565b8  cbz   x0, #0x56604          ; 失败则跳过
...
0x565f4  adrp  x1, #0x68000
0x565fc  add   x1, x1, #0x640        ; "Failed to WriteRecoveryMessageEdl"
0x56600  bl    #0x56ef8              ; 打印（0x56ef8 → 0x1304 是打印转调）
```

`0x19028` 展开后：

```asm
0x19038  mov   w0, #0x800            ; 2048
0x19044  bl    #0x4ff8               ; 读块
0x19048  bl    #0x19628              ; 处理
0x190c8  bl    #0x3264               ; StrnCat —— 拼接命令字符串
0x190f0  add   x2, x2, #0x7eb        ; → 0x607eb = "boot-recovery"
```

**它在把 `boot-recovery` 之类的命令拼进 recovery message（BCB），写进 misc 分区。**

### 关键：BCB 命令只支持两种，没有 boot-edl

全文搜索 ABL 里的 BCB 命令字符串：

```
boot-recovery     2 次  @0x5f481, @0x607eb
boot-fastboot     2 次  @0x62856
boot-edl          0 次
bootonce-bootloader 0 次
```

**ABL 认得的 BCB 命令只有 `boot-recovery` 和 `boot-fastboot`。**

也就是说：即使把 `boot-edl` 写进 misc 分区的 BCB，ABL 也不会识别它 ——
没有任何代码把这个字符串映射到「进 EDL」的动作。

### reboot 命令只支持三种目标

```
reboot-bootloader    1 次
reboot-recovery      1 次
reboot-fastboot      1 次
reboot-edl           0 次
reboot-sahara        0 次
```

### oem 子命令共 11 个，无 EDL 相关

```
oem audio-framework          oem device-info
oem disable-charger-screen   oem enable-charger-screen
oem disable-ipc-logging      oem enable-ipc-logging
oem ipc-logging              oem off-mode-charge
oem select-display-panel     oem set-gpu-preemption
oem set-hw-fence-value
```

对比原厂（6 个），海外版多出的都是调试命令，**没有一个与 EDL 有关**。

### 小结

ABL 里有一套 recovery message 机制，但它只能让设备下次启动进 **recovery** 或 **fastboot**，
不能进 **EDL**。`WriteRecoveryMessageEdl` 这个函数名暗示 AOSP 侧有进 EDL 的意图，
但本设备的 ABL 没有实现对应的 BCB 命令解析。

---

## 三、实证：XBL 的软件 EDL 路径在本机不可用

XBL 里有两套 EDL 相关机制，都被裁掉了。

### 3.1 shell 的 `edl` 命令无条件返回 EFI_UNSUPPORTED

XBL 内嵌 UEFI Shell 的命令表里确实有 `edl`：

```
RVA 0x19111  "edl;"
RVA 0x19116  " Enter edl storage mode if supported"
```

命令表项（模块 MZ@0x502fe0，每项 32 字节）：

```
@0x51c640  handler   0xf1e8
@0x51c648  名称      0x19111  "edl;"
@0x51c650  帮助      0x19116  " Enter edl storage mode if supported"
@0x51c658  保留      0x0
```

**handler 的反汇编：**

```asm
0xf1e8  stp   x29, x30, [sp, #-0x10]!
0xf1f0  adrp  x0, #0x1b000
0xf1f4  adrp  x1, #0x18000
0xf1f8  add   x0, x0, #0xa8           ; 命令上下文 0x1b0a8
0xf1fc  add   x1, x1, #0x187          ; "UsbfnMsdApp"
0xf200  mov   x2, xzr
0xf204  bl    #0x10684                ; 执行 UsbfnMsdApp
0xf208  mov   x0, #-0x7ffffffffffffffd ; 0x8000000000000003
0xf210  ret                            ; EFI_UNSUPPORTED
```

**`0x10684` 的返回值被直接丢弃，handler 固定返回 `EFI_UNSUPPORTED`。**

也就是说：这条命令无论设备处于什么状态、传什么参数，都不会真正执行。

帮助文本里那句 **"if supported"** 是准确的 —— 本设备就是 not supported。

### 3.2 工厂菜单的 "EDL Mode" 走同一条路

工厂菜单配置（XBL 内嵌 cfg）：

```
Label = "MassStorage".App = UsbfnMsdApp.Arg = "MassStorage"
Label = "EDL Mode".App = Cmd.Arg = "edl"
```

注意区别：
- **MassStorage** → `App = UsbfnMsdApp`（直接调 App，可用）
- **EDL Mode** → `App = Cmd.Arg = "edl"`（走 shell 命令，即上面那个返回 UNSUPPORTED 的）

**所以就算能进工厂菜单，选 "EDL Mode" 也不会进 EDL。**

### 3.3 写 cookie 的路径同样缺配置

XBL 里有 `EDLCookieAddr`、`DloadCookieAddr`、`DloadCookieValue` 这些字符串，
全文搜 `Dload` **只有 4 处命中，全是错误消息**：

```
DloadCookieAddr not found in uefiplat.cfg
DloadCookieValue not found in uefiplat.cfg
```

扫 XBL 内嵌的 cfg 明文，全部段名：

```
[VersionNum] [GPT] [PIL] [IMAGE_LOAD_INFO_REGION] [RETAIL] [AUTO]
[CORE_MODEM] [CORE_ADSP] [SLPI] [CDSP] [SPSS] [ABL] [ImageFv]
[PlatformCommon] [PlatformMTP] [PlatformQRD] [PlatformIDP] [PlatformWDP]
[BATTERY_PROFILE] [Bds] [QcomBds]
```

**没有 [Dload] 段，没有 cookie 地址定义。**

`EDLCookieAddr` 出现在一条 ASSERT 字符串里（`EDLCookieAddr.IoLibArm.c.(Address & 1) == 0`），
只是断言标签，不是可用的功能配置。

### 3.4 小结

| 层 | 机制 | 本机状态 |
|---|---|---|
| PBL | D+ 短接 / IMEM cookie / 按键 | **唯一入口，硬件决定** |
| XBL | shell `edl` 命令 | 固定返回 EFI_UNSUPPORTED |
| XBL | 工厂菜单 EDL Mode | 依赖上面的命令，同样不可用 |
| XBL | 写 cookie 到 IMEM | cfg 无地址定义 |
| ABL | `reboot edl` | 不存在 |
| ABL | BCB `boot-edl` | 不识别 |
| ABL | `WriteRecoveryMessageEdl` | 只打印错误 |

**三层软件 EDL 入口全部被裁掉。这台设备只能靠硬件强制。**

---

## 四、实证：ABL 里的 EDL 痕迹及为何用不上

| 能力 | 由谁决定 | 刷 ABL 是否影响 |
|---|---|---|
| 进 EDL（9008） | **PBL** | 不影响 |
| XBL 软件 EDL（cookie） | XBL + uefiplat.cfg | 不影响 |
| 进 fastboot | ABL | **影响** |
| 执行 flashing unlock | ABL | **影响** |
| 加载 Android | ABL + 分区布局 | **影响** |

刷 ABL 只改变后三项。EDL 能力从头到尾没被碰过。

---

## 五、那为什么确实进不去 EDL

真实原因是时序和触发条件，与 ABL 无关。

### 原因 1：PBL 的检测窗口极短

PBL 从上电到移交 XBL 只有**几百毫秒**。按键检测就在这个窗口内。

设备只要有电，插上 USB 或按电源键就立刻从 PBL 开始跑。等手指按下去，窗口早过了。

### 原因 2：卡死的 ABL 让人误判设备状态

现象：「按哪个键都进警告页面，然后进系统卡死」

这其实说明 **PBL 和 XBL 全都正常工作** —— 它们成功加载并启动了 ABL。
卡死发生在 ABL 尝试加载 Android 的阶段。

问题在于：设备每次都正常跑到 ABL，从不给 PBL 留按键机会。

### 原因 3：ABL 卡死走不到「自动进 fastboot」分支

ABL 里有两条会自动进 fastboot 的判定：

```
"No bootable slots found enter fastboot mode"       VA 0xf778
"Non Multi-slot: Unbootable entering fastboot mode" VA 0xf7bc
```

反汇编这段判定（VA 0xf720 起）：

```asm
0xf724  ldrb  w8, [x19]           ; 读标志
0xf72c  str   w9, [x19, #0x438]   ; boot state = 3
0xf730  cbz   w8, #0xf780         ; 标志为 0 → 走单槽分支
0xf774  → 打印 "No bootable slots found"
0xf7b8  → 打印 "Non Multi-slot: Unbootable"
```

**要走到这里，ABL 必须先把启动流程跑完并判定 slot 不可用。**

而 OWWE231 是 WearOS 的引导程序，加载流程要求 `init_boot`、`#BOOTCONFIG` 等分区。
国行设备没有这些分区，ABL 在**加载阶段**就撞错（空指针或无限重试），
根本走不到 `unbootable → fastboot` 这个判定。

**这就是死结：卡在加载，而进 fastboot 需要加载流程先结束。**

---

## 六、可执行方案

### 方案 A：D+ 短接（最可靠，需拆机）

PBL 检测 USB D+ 与 GND 短接时强制进 Sahara，完全不依赖软件。

```
拆开后盖 → 找到 USB 数据线 D+ 焊盘 / 测试点
→ 短接 D+ 与 GND
→ 插 USB
→ PC 出现 QUSB_BULK (VID_05C6&PID_9008)
→ 松开短接
```

进 EDL 后本地仍然刷不了（需要 OPPO 签名的 firehose programmer），
但能证明 PBL 完好，售后用 programmer 几分钟就能恢复。

### 方案 B：真断电 + 双键 + 插线

关键在「先按键，后插线」，以及设备必须**真正断电**。

```
1) 拔掉所有线
2) 让电量彻底耗尽（1–2 小时），或长按侧键 60 秒以上
   判断标准：按键后屏幕完全不亮
3) 按住双键不放
4) 保持按住，插入 USB
5) 继续按住 20 秒
```

**「按键不亮」这个状态是前提。** 设备只要有电，插线瞬间 PBL 就跑过去了。

### 方案 C：放弃 EDL，想办法进 fastboot（更实际）

**救砖根本不需要 EDL。** 只要能进 fastboot，就能刷回原厂 ABL。

但当前 ABL 卡死在加载阶段，按键进不去 fastboot。

除非：
- ABL 的按键检测事件（`Creating fastboot menu keys detect event`）能被执行到
- 而它排在加载流程的某个位置，卡死点之前还是之后，无法静态确定

**实际价值最高的做法：反复尝试不同按键组合和时长，观察是否有一次能停在 fastboot（不显示警告页、USB 枚举 VID_22D9&PID_2024）。**

---

## 七、需要更正的一个说法

之前文档里写过「`VBRwDeviceState(op, buf, len)` 只有三个参数，所以不需要令牌」。
这个推论过头了 —— ABL 侧的接口不带令牌，不等于 TEE 内部不校验。
本次只反汇编了 ABL，没有覆盖 Keymaster TA 的实现。

**准确表述：ABL 侧的调用不携带令牌；TEE 内部是否校验密钥或状态机，本分析未覆盖。**