"""诊断版：检查运行环境，把结果写到 exe 同目录的 diagnose.txt。

用 console 模式打包，这样错误直接可见。
"""
import os
import sys
import tempfile
import traceback
from pathlib import Path


def main():
    exe_dir = Path(sys.executable).parent
    out = exe_dir / "diagnose.txt"
    lines = []

    def w(s=""):
        lines.append(str(s))
        try:
            print(s)
        except Exception:
            pass

    w("=" * 60)
    w("WatchBLToolbox 环境诊断")
    w("=" * 60)
    w(f"frozen        : {getattr(sys, 'frozen', False)}")
    w(f"executable    : {sys.executable}")
    w(f"exe 所在目录  : {exe_dir}")
    w(f"当前工作目录  : {os.getcwd()}")
    w(f"_MEIPASS      : {getattr(sys, '_MEIPASS', '(无)')}")
    w(f"Python        : {sys.version}")
    w()

    # 1. 临时目录可写性
    w("[1] 临时目录检查")
    td = tempfile.gettempdir()
    w(f"    gettempdir() : {td}")
    w(f"    TEMP         : {os.environ.get('TEMP', '(未设置)')}")
    w(f"    TMP          : {os.environ.get('TMP', '(未设置)')}")
    w(f"    目录存在     : {Path(td).exists()}")
    try:
        t = Path(td) / f"_wbl_test_{os.getpid()}"
        t.mkdir(parents=True, exist_ok=True)
        (t / "x.txt").write_text("ok", encoding="utf-8")
        t2 = (t / "x.txt").read_text(encoding="utf-8")
        w(f"    可创建/写入  : 是（读回 '{t2}'）")
        import shutil
        shutil.rmtree(t, ignore_errors=True)
    except Exception as e:
        w(f"    可创建/写入  : 否 —— {e}")
    w()

    # 2. exe 目录可写性（onedir / runtime-tmpdir 需要）
    w("[2] exe 目录可写性")
    try:
        t = exe_dir / f"_wbl_test_{os.getpid()}.txt"
        t.write_text("ok", encoding="utf-8")
        t.unlink()
        w("    可写 : 是")
    except Exception as e:
        w(f"    可写 : 否 —— {e}")
    w()

    # 3. tkinter 可用性
    w("[3] tkinter 检查")
    try:
        import tkinter as tk
        w(f"    import  : OK（Tk {tk.TkVersion}）")
        try:
            r = tk.Tk()
            w(f"    创建窗口: OK（屏幕 {r.winfo_screenwidth()}x{r.winfo_screenheight()}）")
            r.destroy()
        except Exception as e:
            w(f"    创建窗口: 失败 —— {type(e).__name__}: {e}")
    except Exception as e:
        w(f"    import  : 失败 —— {e}")
    w()

    # 4. 内嵌资源
    w("[4] 内嵌脚本检查")
    base = Path(getattr(sys, "_MEIPASS", exe_dir))
    sd = base / "scripts"
    w(f"    scripts 目录: {sd}")
    w(f"    存在        : {sd.exists()}")
    if sd.exists():
        for f in sorted(sd.glob("*.sh")):
            w(f"      {f.name:<26} {f.stat().st_size:>7} 字节")
    w()

    # 5. adb / fastboot / bash
    w("[5] 外部工具")
    import shutil as sh
    for tool in ("adb", "fastboot"):
        w(f"    {tool:<9}: {sh.which(tool) or '未找到'}")
    bash = None
    for c in (r"C:\Program Files\Git\bin\bash.exe",
              r"C:\Program Files\Git\usr\bin\bash.exe"):
        if Path(c).exists():
            bash = c
            break
    w(f"    bash     : {bash or '未找到 Git Bash'}")
    w()

    w("=" * 60)
    w("诊断完成")
    w("=" * 60)

    text = "\n".join(lines) + "\n"
    try:
        out.write_text(text, encoding="utf-8")
        print(f"\n结果已写入: {out}")
    except Exception as e:
        print(f"\n写入 {out} 失败: {e}")

    try:
        input("\n按回车关闭...")
    except Exception:
        pass


if __name__ == "__main__":
    try:
        main()
    except Exception:
        tb = traceback.format_exc()
        try:
            (Path(sys.executable).parent / "diagnose-crash.txt").write_text(
                tb, encoding="utf-8")
        except Exception:
            pass
        print(tb)
        try:
            input("按回车关闭...")
        except Exception:
            pass
