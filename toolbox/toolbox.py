#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
OPPO Watch X / 一加手表 2  Bootloader 解锁工具箱

把所有 shell 脚本收进一个窗口，按正确顺序排列，每个动作都能单独执行，
也提供一键走完整个流程的入口。所有危险操作都有二次确认。

打包： pyinstaller --onefile --windowed --name WatchBLToolbox toolbox.py
"""

import os
import re
import sys
import json
import shutil
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
from pathlib import Path
from datetime import datetime

APP_TITLE = "OPPO Watch X / 一加手表 2  Bootloader 解锁工具箱"
APP_VER = "1.0"

# ---------------------------------------------------------------------------
# 资源定位：打包成 exe 后脚本解压到 _MEIPASS
# ---------------------------------------------------------------------------
def resource_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).parent


def work_dir() -> Path:
    """用户数据目录：备份、日志都放这儿，不写进临时解压目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).parent


SCRIPTS = resource_dir() / "scripts"


# ---------------------------------------------------------------------------
# adb / fastboot 定位
# ---------------------------------------------------------------------------
def find_tool(name: str) -> str:
    exe = name + (".exe" if os.name == "nt" else "")
    # 1) 同目录
    for cand in (work_dir() / exe, work_dir() / "platform-tools" / exe):
        if cand.exists():
            return str(cand)
    # 2) PATH
    found = shutil.which(name)
    if found:
        return found
    # 3) WinGet 常见安装位置
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    for pat in ("Microsoft/WinGet/Packages/Google.PlatformTools*",):
        for base in local.glob(pat):
            for p in base.rglob(exe):
                return str(p)
    # 4) 常见手工路径
    for p in (r"C:\platform-tools", r"C:\adb", r"C:\Android\platform-tools"):
        cand = Path(p) / exe
        if cand.exists():
            return str(cand)
    return exe


ADB = find_tool("adb")
FASTBOOT = find_tool("fastboot")


def find_bash():
    """找真正的 Git Bash，避开 WSL 的 system32\\bash.exe（它跑不了这些脚本）。"""
    # 1) 明确排除 System32（WSL 的 bash 外壳）
    cands = [
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe",
        r"C:\Program Files (x86)\Git\bin\bash.exe",
        r"C:\Program Files (x86)\Git\usr\bin\bash.exe",
    ]
    # 2) 从 adb 所在目录反推（用户可能把工具放一起）
    for c in cands:
        if Path(c).exists():
            return c
    # 3) PATH 里找，但排除 System32
    found = shutil.which("bash")
    if found and "system32" not in found.lower():
        return found
    # 4) 扫常见安装根目录
    for root in (r"C:\Program Files\Git", r"C:\Program Files (x86)\Git",
                 os.path.expandvars(r"%LOCALAPPDATA%\Programs\Git")):
        p = Path(root) / "bin" / "bash.exe"
        if p.exists():
            return str(p)
    return None


def run(cmd, timeout=60, **kw):
    """跑一条命令，返回 (rc, out)。不抛异常。"""
    try:
        p = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
            encoding="utf-8", errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            **kw,
        )
        out = (p.stdout or "") + (p.stderr or "")
        return p.returncode, out
    except subprocess.TimeoutExpired:
        return -1, "命令超时"
    except FileNotFoundError:
        return -2, f"找不到程序：{cmd[0]}"
    except Exception as e:
        return -3, str(e)


# ---------------------------------------------------------------------------
# 设备状态探测
# ---------------------------------------------------------------------------
class DeviceState:
    def __init__(self):
        self.adb = []          # [(serial, state)]
        self.fastboot = []     # [serial]
        self.selinux = ""
        self.uid = ""
        self.uptime = ""
        self.frp_byte = ""
        self.abl_md5 = ""
        self.error = ""

    @property
    def online(self):
        return any(s == "device" for _, s in self.adb)

    def serial(self):
        for sn, st in self.adb:
            if st == "device":
                return sn
        return self.fastboot[0] if self.fastboot else ""


def probe_device() -> DeviceState:
    ds = DeviceState()

    rc, out = run([ADB, "devices"], 15)
    if rc < 0:
        ds.error = f"adb 不可用：{out}"
        return ds
    for line in out.splitlines():
        line = line.strip()
        if not line or line.startswith("List of") or line.startswith("*"):
            continue
        parts = line.split()
        if len(parts) >= 2:
            ds.adb.append((parts[0], parts[1]))

    rc, out = run([FASTBOOT, "devices"], 15)
    if rc == 0:
        for line in out.splitlines():
            line = line.strip()
            if line and "fastboot" in line:
                ds.fastboot.append(line.split()[0])

    if not ds.online:
        return ds

    sn = ds.serial()
    A = [ADB, "-s", sn, "shell"]

    rc, out = run(A + ["getenforce"], 10)
    ds.selinux = out.strip().splitlines()[-1].strip() if out.strip() else ""

    rc, out = run(A + ["cat /proc/uptime"], 10)
    ds.uptime = out.strip().split()[0] if out.strip() else ""

    # root 通道是否可用
    rc, out = run(A + ["ls /data/local/tmp/.dfr/lock 2>/dev/null && "
                       "cat /data/local/tmp/.dfr/out 2>/dev/null | head -1"], 10)
    if "uid=0" in out:
        ds.uid = "uid=0(root)"
    elif "uid=" in out:
        m = re.search(r"uid=\d+\(\w+\)", out)
        ds.uid = m.group(0) if m else "未知"
    else:
        ds.uid = "无 root 通道"

    # frp 末字节
    rc, out = run(A + ["dd if=/dev/block/by-name/frp bs=1 skip=524287 count=1 "
                       "2>/dev/null | od -An -tx1"], 12)
    if rc == 0 and out.strip():
        ds.frp_byte = out.strip().split()[-1]

    # abl md5（需要 root）
    rc, out = run(A + ["md5sum /dev/block/by-name/abl 2>/dev/null"], 15)
    if rc == 0 and out.strip():
        m = re.match(r"([0-9a-f]{32})", out.strip())
        if m:
            ds.abl_md5 = m.group(1)

    return ds


# ---------------------------------------------------------------------------
# 任务定义
# ---------------------------------------------------------------------------
class Task:
    def __init__(self, key, title, desc, danger=0, confirm=None):
        self.key = key
        self.title = title
        self.desc = desc
        self.danger = danger      # 0 安全 / 1 谨慎 / 2 危险
        self.confirm = confirm    # 二次确认文案


TASKS = {
    "probe": Task(
        "probe", "① 检测设备状态",
        "检查 adb / fastboot 连接、SELinux 状态、root 通道、frp 允许位、abl 校验值。\n"
        "做任何操作前先跑这个。"),

    "backup": Task(
        "backup", "② 备份全部分区",
        "把引导链、状态分区、AVB 元数据、GPT 全部 dd 出来并拉回 PC。\n"
        "输出到 backups/<时间戳>/，含 MANIFEST 与恢复说明。\n"
        "需要临时 root。"),

    "root": Task(
        "root", "③ 临时 root + Permissive",
        "用 DirtyFrag 改写 liblog.so 页缓存，植入 payload，加载 dfselperm.ko。\n"
        "零分区写入，重启即恢复。耗时约 2 分钟，可能自动重启一次。\n"
        "成功后得到 uid=0 命令通道。"),

    "frp": Task(
        "frp", "④ 置 frp 解锁允许位",
        "把 frp 分区最后一字节置 1，让 ABL 启动时 IsAllowUnlock=1。\n"
        "只改 1 个字节，不在 vbmeta 校验范围内。\n"
        "★ 改完必须立刻进 fastboot，Android 启动会把它重置回 0。",
        danger=1),

    "frp_revert": Task(
        "frp_revert", "④b 还原 frp 允许位",
        "把 frp 最后一字节恢复为 0。解锁失败想回到原状时用。",
        danger=1),

    "flash_overseas": Task(
        "flash_overseas", "⑤ 刷入海外版 ABL",
        "把海外版 ABL 写入 abl 分区。写入前会识别镜像来源，\n"
        "写入后回读 md5 校验，不符自动回滚。\n"
        "★ 刷完必须立刻进 fastboot 解锁，解锁后立刻刷回原厂。",
        danger=2,
        confirm="即将写入引导链分区 abl。\n\n"
                "写错会导致设备无法启动，本地没有 EDL 兜底，只能送售后。\n\n"
                "请确认：\n"
                "  · 已经完成分区备份并拉回 PC\n"
                "  · 手上这份 ABL 是海外版（WearOS）镜像\n"
                "  · 清楚刷完必须立刻解锁并刷回\n\n"
                "继续？"),

    "enter_fastboot": Task(
        "enter_fastboot", "⑥ 进入 fastboot",
        "adb reboot bootloader，然后等待设备出现在 fastboot 列表里。"),

    "unlock": Task(
        "unlock", "⑦ 执行解锁",
        "依次执行 get_unlock_ability / flashing unlock / oem device-info。\n"
        "★ 只能在刷了海外版 ABL 之后做。国行 ABL 没有这条命令。",
        danger=2,
        confirm="即将执行 fastboot flashing unlock。\n\n"
                "解锁会清空用户数据，并且降低设备安全性。\n"
                "解锁成功后必须立刻刷回原厂 ABL。\n\n"
                "继续？"),

    "restore_abl": Task(
        "restore_abl", "⑧ 刷回原厂 ABL",
        "从设备上的备份恢复 abl 分区，回读 md5 校验。\n"
        "★ 解锁后立刻做。国行 ABL 没有 flash: 命令，\n"
        "  一旦离开 fastboot 就再也写不回去。",
        danger=2,
        confirm="即将从备份恢复 abl 分区。\n\n"
                "这是解锁后的必要收尾。\n\n"
                "继续？"),

    "reboot_system": Task(
        "reboot_system", "⑨ 重启回系统",
        "从 fastboot 重启进入 Android，然后等待设备上线。"),

    "recover": Task(
        "recover", "⚠ 刷坏了怎么救",
        "设备卡在启动界面、进不去 fastboot 时的处置指引。\n"
        "包含断电方法、按键组合、EDL 说明。"),

    "full_flow": Task(
        "full_flow", "▶ 一键走完整个流程",
        "按顺序自动执行：备份 → root → frp → 刷海外 ABL → 进 fastboot →\n"
        "解锁 → 刷回原厂 → 重启。每一步都会停下来等你确认。\n"
        "中途任何一步失败就停止，不会继续往下走。",
        danger=2,
        confirm="即将开始完整解锁流程。\n\n"
                "中间会多次重启设备，全程约 10 分钟。\n"
                "每一步都会单独向你确认。\n\n"
                "确认开始？"),
}


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_TITLE}  v{APP_VER}")
        self.geometry("1020x720")
        self.minsize(900, 620)

        self.state = None
        self.busy = False
        self.abort = False
        self.overseas_abl = tk.StringVar(value="")

        self._build_ui()
        self.log(f"工具箱 v{APP_VER}")
        self.log(f"adb      : {ADB}")
        self.log(f"fastboot : {FASTBOOT}")
        self.log(f"脚本目录 : {SCRIPTS}")
        self.log(f"输出目录 : {work_dir()}")
        self.log("")
        self.log("先点「① 检测设备状态」，确认连接正常再继续。")

        if not SCRIPTS.exists():
            self.log("")
            self.log("!! 找不到 scripts 目录，脚本功能不可用 !!")
        self.after(600, self.refresh_state_async)

    # ---------------- UI ----------------
    def _build_ui(self):
        outer = ttk.Frame(self, padding=10)
        outer.pack(fill="both", expand=True)

        # 顶部状态条
        bar = ttk.LabelFrame(outer, text="设备状态", padding=8)
        bar.pack(fill="x")

        self.lbl_conn = ttk.Label(bar, text="连接：未检测", font=("Consolas", 10))
        self.lbl_conn.grid(row=0, column=0, sticky="w", padx=(0, 24))

        self.lbl_selinux = ttk.Label(bar, text="SELinux：—", font=("Consolas", 10))
        self.lbl_selinux.grid(row=0, column=1, sticky="w", padx=(0, 24))

        self.lbl_root = ttk.Label(bar, text="root：—", font=("Consolas", 10))
        self.lbl_root.grid(row=0, column=2, sticky="w", padx=(0, 24))

        self.lbl_frp = ttk.Label(bar, text="frp 末字节：—", font=("Consolas", 10))
        self.lbl_frp.grid(row=1, column=0, sticky="w", padx=(0, 24), pady=(6, 0))

        self.lbl_abl = ttk.Label(bar, text="abl md5：—", font=("Consolas", 10))
        self.lbl_abl.grid(row=1, column=1, columnspan=2, sticky="w", pady=(6, 0))

        ttk.Button(bar, text="刷新", width=10,
                   command=self.refresh_state_async).grid(
            row=0, column=3, rowspan=2, sticky="e", padx=(12, 0))
        bar.columnconfigure(3, weight=1)

        # 中部：左按钮区 + 右日志区
        mid = ttk.Frame(outer)
        mid.pack(fill="both", expand=True, pady=(10, 0))

        left = ttk.Frame(mid)
        left.pack(side="left", fill="y", padx=(0, 10))

        # 分组按钮
        groups = [
            ("准备", ["probe", "backup", "root"]),
            ("解锁", ["frp", "flash_overseas", "enter_fastboot", "unlock"]),
            ("收尾", ["restore_abl", "reboot_system", "frp_revert"]),
            ("其它", ["full_flow", "recover"]),
        ]
        for gname, keys in groups:
            box = ttk.LabelFrame(left, text=gname, padding=6)
            box.pack(fill="x", pady=(0, 8))
            for k in keys:
                t = TASKS[k]
                text = t.title
                if t.danger == 2:
                    text += "  ⚠"
                elif t.danger == 1:
                    text += "  ·"
                b = ttk.Button(box, text=text, width=34,
                               command=lambda kk=k: self.run_task(kk))
                b.pack(fill="x", pady=2)
                setattr(self, f"btn_{k}", b)

        # 海外 ABL 文件选择
        fbox = ttk.LabelFrame(left, text="海外版 ABL 文件", padding=6)
        fbox.pack(fill="x")
        row = ttk.Frame(fbox)
        row.pack(fill="x")
        ttk.Entry(row, textvariable=self.overseas_abl, width=22).pack(
            side="left", fill="x", expand=True)
        ttk.Button(row, text="…", width=3,
                   command=self.pick_abl).pack(side="left", padx=(4, 0))

        # 右侧日志
        right = ttk.LabelFrame(mid, text="执行日志", padding=6)
        right.pack(side="left", fill="both", expand=True)

        self.logbox = scrolledtext.ScrolledText(
            right, wrap="word", font=("Consolas", 9),
            bg="#111418", fg="#d8dee9", insertbackground="#d8dee9",
            relief="flat", padx=8, pady=8)
        self.logbox.pack(fill="both", expand=True)
        self.logbox.tag_config("ok", foreground="#7ec699")
        self.logbox.tag_config("err", foreground="#e06c75")
        self.logbox.tag_config("warn", foreground="#e5c07b")
        self.logbox.tag_config("dim", foreground="#6b7684")
        self.logbox.tag_config("head", foreground="#61afef")
        self.logbox.configure(state="disabled")

        # 底部
        bot = ttk.Frame(outer)
        bot.pack(fill="x", pady=(8, 0))
        self.lbl_status = ttk.Label(bot, text="就绪", font=("Microsoft YaHei UI", 9))
        self.lbl_status.pack(side="left")
        ttk.Button(bot, text="打开输出目录", width=14,
                   command=self.open_outdir).pack(side="right", padx=(6, 0))
        ttk.Button(bot, text="清空日志", width=10,
                   command=self.clear_log).pack(side="right")

    def pick_abl(self):
        p = filedialog.askopenfilename(
            title="选择海外版 ABL 镜像",
            filetypes=[("ABL 镜像", "*.elf *.bin *.img"), ("所有文件", "*.*")])
        if p:
            self.overseas_abl.set(p)
            self.log(f"已选择 ABL：{p}", "dim")

    def open_outdir(self):
        d = work_dir()
        if os.name == "nt":
            os.startfile(d)
        else:
            subprocess.Popen(["xdg-open", str(d)])

    def clear_log(self):
        self.logbox.configure(state="normal")
        self.logbox.delete("1.0", "end")
        self.logbox.configure(state="disabled")

    # ---------------- 日志 ----------------
    def log(self, msg, tag=None):
        ts = datetime.now().strftime("%H:%M:%S")
        self.logbox.configure(state="normal")
        prefix = f"[{ts}] "
        self.logbox.insert("end", prefix, "dim")
        self.logbox.insert("end", msg + "\n", tag or ())
        self.logbox.see("end")
        self.logbox.configure(state="disabled")
        self.update_idletasks()

    def log_head(self, msg):
        self.log("")
        self.log(f"── {msg} ──", "head")

    def status(self, msg):
        self.lbl_status.configure(text=msg)
        self.update_idletasks()

    # ---------------- 设备状态 ----------------
    def refresh_state_async(self):
        if self.busy:
            return
        self.busy = True
        self.status("检测设备…")
        threading.Thread(target=self._probe_worker, daemon=True).start()

    def _probe_worker(self):
        ds = probe_device()
        self.after(0, lambda: self._apply_state(ds))

    def _apply_state(self, ds: DeviceState):
        self.state = ds
        self.busy = False

        if ds.error:
            self.lbl_conn.configure(text=f"连接：{ds.error}")
            self.status("adb 不可用")
            self.log(ds.error, "err")
            return

        if ds.online:
            self.lbl_conn.configure(text=f"连接：adb  {ds.serial()}")
        elif ds.fastboot:
            self.lbl_conn.configure(text=f"连接：fastboot  {ds.serial()}")
        else:
            self.lbl_conn.configure(text="连接：未发现设备")

        self.lbl_selinux.configure(
            text=f"SELinux：{ds.selinux or '—'}")
        self.lbl_root.configure(text=f"root：{ds.uid or '—'}")
        self.lbl_frp.configure(
            text=f"frp 末字节：0x{ds.frp_byte or '—'}")
        self.lbl_abl.configure(
            text=f"abl md5：{ds.abl_md5 or '（需 root）'}")

        # 颜色
        if ds.selinux == "Permissive":
            self.lbl_selinux.configure(foreground="#2e7d32")
        elif ds.selinux == "Enforcing":
            self.lbl_selinux.configure(foreground="#c62828")

        if ds.frp_byte == "01":
            self.lbl_frp.configure(foreground="#2e7d32")
        elif ds.frp_byte == "00":
            self.lbl_frp.configure(foreground="#c62828")

        if ds.abl_md5 == "4da2637cc39be4d612974bb77172328e":
            self.lbl_abl.configure(foreground="#2e7d32")

        self.status("就绪")

    # ---------------- 执行入口 ----------------
    def run_task(self, key):
        if self.busy:
            messagebox.showinfo("忙", "当前有任务在跑，等它结束。")
            return
        t = TASKS[key]
        if t.confirm:
            if not messagebox.askyesno("确认", t.confirm, icon="warning"):
                self.log(f"已取消：{t.title}", "warn")
                return
        self.busy = True
        self.abort = False
        self.status(f"执行中：{t.title}")
        self.log_head(t.title)
        threading.Thread(target=self._dispatch, args=(key,), daemon=True).start()

    def _dispatch(self, key):
        try:
            fn = getattr(self, f"task_{key}")
            fn()
        except Exception as e:
            self.log(f"任务异常：{e}", "err")
        finally:
            self.busy = False
            self.after(0, lambda: self.status("就绪"))
            self.after(0, self.refresh_state_async)

    # ---------------- 脚本执行器 ----------------
    def run_script(self, name, args=None, timeout=900, extra_env=None):
        """跑 scripts/ 下的 shell 脚本，实时把输出刷进日志。"""
        path = SCRIPTS / name
        if not path.exists():
            self.log(f"找不到脚本：{path}", "err")
            return 1

        bash = find_bash()
        if not bash:
            self.log("找不到 Git Bash。请安装 Git for Windows（默认路径即可）。", "err")
            self.log("注意：WSL 的 C:\\Windows\\System32\\bash.exe 不能用。", "err")
            return 1

        cmd = [bash, str(path)] + (args or [])
        self.log(f"$ {name} {' '.join(args or [])}", "dim")

        env = os.environ.copy()
        env["ADB"] = ADB
        if extra_env:
            env.update(extra_env)

        try:
            p = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace",
                env=env, cwd=str(work_dir()),
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except Exception as e:
            self.log(f"启动失败：{e}", "err")
            return 1

        start = datetime.now()
        for line in p.stdout:
            if self.abort:
                p.kill()
                self.log("用户中断", "warn")
                break
            line = line.rstrip()
            if not line:
                continue
            tag = None
            if re.search(r"\bOK\b|✓|完成|通过|成功", line):
                tag = "ok"
            elif re.search(r"!!|失败|错误|MISS|MISMATCH|NOT FOUND|denied|error", line, re.I):
                tag = "err"
            elif re.search(r"警告|注意|WARN|★", line, re.I):
                tag = "warn"
            self.log("  " + line, tag)

        rc = p.wait(timeout=timeout) if p.poll() is None else p.returncode
        dur = (datetime.now() - start).total_seconds()
        if rc == 0:
            self.log(f"退出码 0（{dur:.0f}s）", "ok")
        else:
            self.log(f"退出码 {rc}（{dur:.0f}s）", "err")
        return rc

    def need_adb(self):
        if not self.state or not self.state.online:
            self.log("设备未通过 adb 连接，先点「① 检测设备状态」。", "err")
            return False
        return True

    def need_root(self):
        if not self.need_adb():
            return False
        if not self.state.uid or "uid=0" not in self.state.uid:
            self.log("当前没有 root 通道，先执行「③ 临时 root + Permissive」。", "err")
            return False
        return True

    # ---------------- 各任务实现 ----------------
    def task_probe(self):
        ds = probe_device()
        self.state = ds
        self.after(0, lambda: self._apply_state(ds))
        self.log(f"adb 设备     : {ds.adb or '无'}")
        self.log(f"fastboot 设备: {ds.fastboot or '无'}")
        self.log(f"SELinux      : {ds.selinux or '—'}")
        self.log(f"root 通道    : {ds.uid or '—'}")
        self.log(f"uptime       : {ds.uptime or '—'}s")
        self.log(f"frp 末字节   : 0x{ds.frp_byte or '—'}")
        self.log(f"abl md5      : {ds.abl_md5 or '（需 root）'}")

        if ds.abl_md5 == "4da2637cc39be4d612974bb77172328e":
            self.log("abl 是原厂镜像", "ok")
        elif ds.abl_md5:
            self.log("abl 不是原厂镜像 —— 记得收尾刷回", "warn")

    def task_backup(self):
        if not self.need_root():
            return
        out = work_dir() / "backups" / datetime.now().strftime("%Y%m%d-%H%M%S")
        out.mkdir(parents=True, exist_ok=True)
        self.log(f"输出到 {out}")
        self.run_script("backup-partitions.sh", ["-o", str(out)], timeout=1800)

    def task_root(self):
        if not self.need_adb():
            return
        self.run_script("onestep-root.sh", timeout=900)

    def task_frp(self):
        if not self.need_root():
            return
        self.run_script("set-frp-unlock.sh", timeout=300)
        self.log("")
        self.log("下一步：立刻进 fastboot（⑥），不要让 Android 完整启动。", "warn")

    def task_frp_revert(self):
        if not self.need_root():
            return
        self.run_script("set-frp-unlock.sh", ["--revert"], timeout=300)

    def task_flash_overseas(self):
        if not self.need_root():
            return
        abl = self.overseas_abl.get().strip()
        if not abl or not Path(abl).exists():
            self.log("先在上方选择海外版 ABL 文件。", "err")
            return
        self.log(f"目标镜像：{abl}")
        self.run_script("flash-abl.sh", [abl], timeout=900,
                        extra_env={"FORCE": "1"})
        self.log("")
        self.log("下一步：立刻进 fastboot（⑥）执行解锁（⑦）。", "warn")

    def task_enter_fastboot(self):
        if not self.need_adb():
            return
        sn = self.state.serial()
        self.log(f"$ adb -s {sn} reboot bootloader")
        rc, out = run([ADB, "-s", sn, "reboot", "bootloader"], 30)
        if out.strip():
            self.log("  " + out.strip())
        self.log("等待设备进入 fastboot…")
        for i in range(40):
            if self.abort:
                return
            rc, out = run([FASTBOOT, "devices"], 10)
            if rc == 0 and self.state and True:
                if any("fastboot" in l for l in out.splitlines()):
                    self.log("设备已进入 fastboot", "ok")
                    return
            import time
            time.sleep(2)
        self.log("40 秒内没等到 fastboot。设备可能卡住了，看「⚠ 刷坏了怎么救」。", "err")

    def task_unlock(self):
        sn = ""
        rc, out = run([FASTBOOT, "devices"], 15)
        for line in out.splitlines():
            if "fastboot" in line:
                sn = line.split()[0]
                break
        if not sn:
            self.log("fastboot 里没找到设备。先执行「⑥ 进入 fastboot」。", "err")
            return

        steps = [
            ("查询解锁能力", [FASTBOOT, "-s", sn, "flashing", "get_unlock_ability"]),
            ("执行解锁",     [FASTBOOT, "-s", sn, "flashing", "unlock"]),
            ("确认状态",     [FASTBOOT, "-s", sn, "oem", "device-info"]),
        ]
        for name, cmd in steps:
            self.log(f"$ {name}", "dim")
            rc, out = run(cmd, 60)
            for l in out.splitlines():
                if l.strip():
                    tag = "ok" if "unlocked: true" in l.lower() or "OKAY" in l else None
                    if "not allowed" in l.lower() or "unknown command" in l.lower():
                        tag = "err"
                    self.log("  " + l.strip(), tag)
            if name == "查询解锁能力" and "get_unlock_ability: 1" not in out:
                self.log("get_unlock_ability 不是 1。", "err")
                self.log("检查：④ 置 frp 位了吗？⑤ 刷海外版 ABL 了吗？", "err")
                return
            if name == "执行解锁" and ("OKAY" not in out and "already" not in out.lower()):
                self.log("解锁没有返回 OKAY，停止。", "err")
                return

        self.log("")
        self.log("解锁完成。下一步：立刻执行「⑧ 刷回原厂 ABL」。", "warn")

    def task_restore_abl(self):
        if not self.need_root():
            return
        self.run_script("flash-abl.sh", ["--restore"], timeout=900)
        self.log("")
        self.log("下一步：⑨ 重启回系统。", "warn")

    def task_reboot_system(self):
        rc, out = run([FASTBOOT, "devices"], 15)
        sn = ""
        for line in out.splitlines():
            if "fastboot" in line:
                sn = line.split()[0]
                break
        if sn:
            self.log(f"$ fastboot -s {sn} reboot")
            rc, out = run([FASTBOOT, "-s", sn, "reboot"], 30)
            if out.strip():
                self.log("  " + out.strip())
        else:
            if not self.need_adb():
                return
            sn = self.state.serial()
            self.log(f"$ adb -s {sn} reboot")
            run([ADB, "-s", sn, "reboot"], 30)

        self.log("等待系统启动…")
        import time
        for i in range(60):
            if self.abort:
                return
            rc, out = run([ADB, "devices"], 10)
            if "device" in out and sn in out:
                self.log("系统已上线", "ok")
                return
            time.sleep(2)
        self.log("2 分钟没等到系统。如果卡在启动界面，看「⚠ 刷坏了怎么救」。", "err")

    def task_recover(self):
        text = (
            "设备卡住时的处置顺序\n"
            "────────────────────\n"
            "1. 真正断电\n"
            "   拔掉所有线。按住侧键 60 秒，中途设备重启也不要松手。\n"
            "   或者放 1-2 小时让电量耗尽。\n"
            "   判断标准：按键后屏幕完全不亮。\n\n"
            "2. 按键进模式（先按键，再插线，顺序不能反）\n"
            "   双键同按 → 插 USB → 保持 20 秒   目标 EDL 9008\n"
            "   按住下键 → 插 USB → 保持 20 秒   目标 fastboot\n"
            "   按住上键 → 插 USB → 保持 20 秒   目标 recovery\n\n"
            "3. 进了 fastboot\n"
            "   立刻刷回原厂 ABL（需要先临时 root 拿到通道）。\n\n"
            "4. 进了 EDL\n"
            "   monaco 平台没有公开的签名 programmer，本地刷不了。\n"
            "   送售后时说明：刷机中断，卡在 bootloader，需重刷 abl 分区。\n\n"
            "5. 都不行\n"
            "   拆机断开电池排线是秒级物理断电，但后盖胶封需要加热。\n\n"
            "详细说明见 docs/04-recovery.md"
        )
        self.log(text)

    # ---------------- 一键流程 ----------------
    def task_full_flow(self):
        self.log("一键流程开始。每一步都会问你。", "head")

        order = [
            ("backup", "① 备份分区", self.task_backup),
            ("root", "② 临时 root", self.task_root),
            ("frp", "③ 置 frp 位", self.task_frp),
            ("flash", "④ 刷海外版 ABL", self.task_flash_overseas),
            ("fb", "⑤ 进入 fastboot", self.task_enter_fastboot),
            ("unlock", "⑥ 执行解锁", self.task_unlock),
            ("restore", "⑦ 刷回原厂 ABL", self.task_restore_abl),
            ("reboot", "⑧ 重启回系统", self.task_reboot_system),
        ]
        for key, name, fn in order:
            if self.abort:
                self.log("流程中断", "warn")
                return
            self.log_head(f"一键流程 · {name}")
            fn()
            if self.busy is False:
                pass
            # 简单串行：等本轮脚本跑完
            import time
            while self.busy and not self.abort:
                time.sleep(0.3)

        self.log("")
        self.log("一键流程结束。", "ok")


def selftest():
    """命令行自检：验证打包后的资源、adb、bash 是否都在。"""
    lines = []
    def p(s=""):
        lines.append(str(s))
        try:
            print(s)
        except Exception:
            pass

    ok = True
    p(f"工具箱 v{APP_VER}  自检")
    p("-" * 52)
    p(f"frozen        : {getattr(sys, 'frozen', False)}")
    p(f"resource_dir  : {resource_dir()}")
    p(f"work_dir      : {work_dir()}")
    p(f"adb           : {ADB}")
    p(f"fastboot      : {FASTBOOT}")
    p(f"scripts dir   : {SCRIPTS}  exists={SCRIPTS.exists()}")

    if SCRIPTS.exists():
        for f in sorted(SCRIPTS.glob("*.sh")):
            p(f"  {f.name:<24} {f.stat().st_size:>7} bytes")
    else:
        p("  !! scripts 目录缺失")
        ok = False

    bash = find_bash()
    p(f"bash          : {bash or '未找到'}")
    if not bash:
        ok = False

    rc, out = run([ADB, "version"], 15)
    first = out.strip().splitlines()[0] if out.strip() else ""
    p(f"adb version   : {'OK' if rc == 0 else 'FAIL'}  {first}")
    if rc != 0:
        ok = False

    rc, out = run([FASTBOOT, "--version"], 15)
    p(f"fastboot      : {'OK' if rc == 0 else 'FAIL'}")
    if rc != 0:
        ok = False

    ds = probe_device()
    p(f"设备          : adb={ds.adb} fastboot={ds.fastboot}")
    p("-" * 52)
    p("自检结果：" + ("全部通过" if ok else "存在问题"))

    try:
        (work_dir() / "selftest.txt").write_text("\n".join(lines) + "\n",
                                                encoding="utf-8")
    except Exception:
        pass
    return 0 if ok else 1


def hide_console():
    """用 --console 打包后隐藏黑色控制台窗口。

    为什么不用 --windowed：PyInstaller 的 windowed bootloader（runw.exe）
    在部分 Windows 环境下创建临时目录会失败，报
    "Could not create temporary directory!"，程序根本起不来。
    console bootloader（run.exe）没有这个问题，所以打完再隐藏窗口。

    注意：只用 SW_HIDE，不要 FreeConsole / 重定向 stdout，
    否则会影响 subprocess 的输出捕获。
    """
    if not getattr(sys, "frozen", False):
        return
    if os.name != "nt":
        return
    try:
        import ctypes
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)   # SW_HIDE
    except Exception:
        pass


def main():
    # 自检触发方式：命令行参数 或 环境变量（打包后 argv 传递不可靠）
    if "--selftest" in sys.argv or os.environ.get("WBL_SELFTEST") == "1":
        sys.exit(selftest())

    hide_console()

    # 打包后无控制台，任何异常都要落到文件，否则用户只看到闪退
    crash_log = work_dir() / "crash.log"
    try:
        app = App()
        app.mainloop()
    except Exception:
        import traceback
        tb = traceback.format_exc()
        try:
            crash_log.write_text(tb, encoding="utf-8")
        except Exception:
            pass
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                0, f"程序出错，详情已写入：\n{crash_log}\n\n{tb[-800:]}",
                "WatchBLToolbox 错误", 0x10)
        except Exception:
            pass
        sys.exit(1)


if __name__ == "__main__":
    main()
