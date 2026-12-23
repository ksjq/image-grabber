# -*- coding: utf-8 -*-
"""图片抓取管理器 - 安装 / 升级 / 卸载向导。

设计要点：
  - 安装目录可选（默认 %LOCALAPPDATA%\\图片抓取管理器）
  - installed.json 记录安装路径+版本；升级时覆盖原目录的 exe，不另装一份
  - 重复安装检测：已装则提示版本，提供「升级 / 重装 / 卸载 / 取消」
  - 更新只替换主程序 exe，保留数据（图库/数据库/配置/浏览器登录态）
  - 一键卸载：删程序+快捷方式+注册表项，数据可选保留
  - 无需管理员权限（全部装在用户目录 HKCU）
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox

APP_NAME = "图片抓取管理器"
MAIN_EXE = "图片抓取管理器.exe"
UNINSTALL_EXE = "uninst.exe"      # 独立卸载程序（装在安装目录里，可直接双击）
MARKER = "installed.json"


def main_exe_running() -> bool:
    """检测主程序是否正在运行（用 tasklist，避免依赖 psutil）。"""
    try:
        out = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {MAIN_EXE}"],
            capture_output=True, text=True, timeout=8).stdout
        return MAIN_EXE.lower() in out.lower()
    except Exception:
        return False


def stop_main_exe():
    """结束运行中的主程序（仅在用户确认后调用）。"""
    _powershell(f'Get-Process -Name "{os.path.splitext(MAIN_EXE)[0]}" '
                f'-ErrorAction SilentlyContinue | Stop-Process -Force')
    time.sleep(1.0)


def chromium_available():
    """检测本机是否有可用的 Chromium 系浏览器（Edge/Chrome/Chromium/Brave）。

    独立窗口与抖音/快手/B站采集都需要 Chromium 系浏览器；
    都没有时程序会自动改用系统浏览器打开主界面（功能不受影响）。
    """
    try:
        import browser_env
        return bool(browser_env.available())
    except Exception:
        return False
POINTER_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), APP_NAME)
POINTER_FILE = os.path.join(POINTER_DIR, "install_location.txt")
UNINSTALL_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\ImageGrabber"


def app_version():
    try:
        import version
        return version.VERSION
    except Exception:
        return "1.0.0"


def default_install_dir():
    return os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), APP_NAME)


def read_pointer():
    """读取已安装路径（全局指针）。"""
    try:
        if os.path.exists(POINTER_FILE):
            p = open(POINTER_FILE, encoding="utf-8").read().strip()
            if p and os.path.isdir(p):
                return p
    except Exception:
        pass
    return ""


def write_pointer(path):
    try:
        os.makedirs(POINTER_DIR, exist_ok=True)
        with open(POINTER_FILE, "w", encoding="utf-8") as fh:
            fh.write(path)
    except Exception:
        pass


def read_marker(install_dir):
    """读取安装目录的版本标记。"""
    try:
        p = os.path.join(install_dir, MARKER)
        if os.path.exists(p):
            return json.load(open(p, encoding="utf-8"))
    except Exception:
        pass
    return None


def write_marker(install_dir, ver):
    try:
        with open(os.path.join(install_dir, MARKER), "w", encoding="utf-8") as fh:
            json.dump({"version": ver, "install_dir": install_dir}, fh,
                      ensure_ascii=False, indent=2)
    except Exception:
        pass


def find_source_file(name: str) -> str:
    """安装器同级的文件（主程序 / 独立卸载程序）。"""
    here = os.path.dirname(os.path.abspath(sys.argv[0]))
    cand = os.path.join(here, name)
    if os.path.exists(cand):
        return cand
    # 源码运行：dist/ 目录
    cand = os.path.join(os.path.dirname(here), "dist", name)
    return cand if os.path.exists(cand) else ""


def find_source_exe():
    """安装器同级的主程序 exe。"""
    return find_source_file(MAIN_EXE)


def find_source_uninstaller():
    """安装器同级的独立卸载程序 uninst.exe。"""
    return find_source_file(UNINSTALL_EXE)


def find_install_dir() -> str:
    """安装目录：优先全局指针，其次当前 exe 所在目录。

    独立卸载程序（uninst.exe）就装在安装目录里，指针丢失时用它兜底。
    """
    d = read_pointer()
    if d and os.path.isdir(d):
        return d
    here = os.path.dirname(os.path.abspath(sys.argv[0]))
    if os.path.isfile(os.path.join(here, MAIN_EXE)):
        return here
    return ""


def _powershell(script):
    """调用 PowerShell（隐藏窗口）。"""
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=0x08000000, timeout=20)
    except Exception:
        pass


def _desktop_dir():
    return os.path.join(os.environ.get("USERPROFILE", ""), "Desktop")


def _startmenu_dir():
    return os.path.join(os.environ.get("APPDATA", ""),
                        "Microsoft", "Windows", "Start Menu", "Programs")


def _make_shortcut(lnk: str, target: str, workdir: str):
    """建一个 .lnk（PowerShell COM，无需第三方库）。"""
    ps = (f'$ws=New-Object -ComObject WScript.Shell;'
          f'$s=$ws.CreateShortcut({_ps_quote(lnk)});'
          f'$s.TargetPath={_ps_quote(target)};'
          f'$s.WorkingDirectory={_ps_quote(workdir)};'
          f'$s.IconLocation={_ps_quote(target + ",0")};'
          f'$s.Description={_ps_quote(APP_NAME)};$s.Save()')
    _powershell(ps)


def create_shortcuts(install_dir, exe_path):
    """创建桌面 + 开始菜单快捷方式（主程序 + 独立卸载程序）。"""
    targets = []
    if os.path.isdir(_desktop_dir()):
        targets.append(os.path.join(_desktop_dir(), f"{APP_NAME}.lnk"))
    if os.path.isdir(_startmenu_dir()):
        targets.append(os.path.join(_startmenu_dir(), f"{APP_NAME}.lnk"))
    for lnk in targets:
        _make_shortcut(lnk, exe_path, install_dir)


def create_uninstall_shortcut(install_dir, uninst_path):
    """桌面上的「卸载 XXX」快捷方式（指向安装目录里的 uninst.exe）。"""
    if not os.path.isdir(_desktop_dir()):
        return
    lnk = os.path.join(_desktop_dir(), f"卸载 {APP_NAME}.lnk")
    _make_shortcut(lnk, uninst_path, install_dir)


def remove_shortcuts():
    for lnk in (os.path.join(_desktop_dir(), f"{APP_NAME}.lnk"),
                os.path.join(_startmenu_dir(), f"{APP_NAME}.lnk"),
                os.path.join(_desktop_dir(), f"卸载 {APP_NAME}.lnk"),
                os.path.join(_startmenu_dir(), f"卸载 {APP_NAME}.lnk")):
        try:
            if os.path.exists(lnk):
                os.remove(lnk)
        except Exception:
            pass


def _ps_quote(s: str) -> str:
    """PowerShell 单引号字符串字面量（内部单引号写成两个，反斜杠无需转义）。"""
    return "'" + str(s).replace("'", "''") + "'"


def write_uninstall_reg(install_dir, ver):
    """写 HKCU 卸载项，让「设置 → 应用」能识别。

    UninstallString 指向安装目录里的独立卸载程序 uninst.exe
    （以前这里写的是主程序 + --uninstall，但主程序不认识这个参数，
      而且引号转义写错导致该值为空，「设置 → 应用 → 卸载」点了没反应）。
    """
    uninst = os.path.join(install_dir, UNINSTALL_EXE)
    ps = (
        f'New-Item -Path "HKCU:\\{UNINSTALL_KEY}" -Force | Out-Null;'
        f'Set-ItemProperty -Path "HKCU:\\{UNINSTALL_KEY}" -Name "DisplayName" -Value {_ps_quote(APP_NAME)};'
        f'Set-ItemProperty -Path "HKCU:\\{UNINSTALL_KEY}" -Name "DisplayVersion" -Value {_ps_quote(ver)};'
        f'Set-ItemProperty -Path "HKCU:\\{UNINSTALL_KEY}" -Name "Publisher" -Value {_ps_quote(APP_NAME)};'
        f'Set-ItemProperty -Path "HKCU:\\{UNINSTALL_KEY}" -Name "InstallLocation" -Value {_ps_quote(install_dir)};'
        f'Set-ItemProperty -Path "HKCU:\\{UNINSTALL_KEY}" -Name "UninstallString" '
        f'-Value {_ps_quote(chr(34) + uninst + chr(34) + " --uninstall")};'
        f'Set-ItemProperty -Path "HKCU:\\{UNINSTALL_KEY}" -Name "NoModify" -Value 1;'
        f'Set-ItemProperty -Path "HKCU:\\{UNINSTALL_KEY}" -Name "NoRepair" -Value 1'
    )
    _powershell(ps)


def remove_uninstall_reg():
    _powershell(f'Remove-Item -Path "HKCU:\\{UNINSTALL_KEY}" -Recurse -Force')


def _schedule_self_delete(install_dir: str, remove_dir: bool = False):
    """卸载程序正在运行，Windows 不允许删自己 → 交给临时 bat 在退出后删。

    remove_dir=True 时连安装目录一起清掉（先删 exe 再 rmdir）。
    """
    try:
        import tempfile
        bat = os.path.join(tempfile.gettempdir(), "_ig_uninst_cleanup.bat")
        uninst = os.path.join(install_dir, UNINSTALL_EXE)
        lines = ["@echo off", "ping -n 3 127.0.0.1 >nul",
                 f'del /f /q "{uninst}" >NUL']
        if remove_dir:
            lines.append(f'rmdir /s /q "{install_dir}" >NUL')
        with open(bat, "w", encoding="gbk", errors="ignore") as fh:
            fh.write("\r\n".join(lines) + "\r\n")
        subprocess.Popen(["cmd", "/c", "start", "", "/min", bat],
                         creationflags=0x08000000)
    except Exception:
        pass


class InstallerApp:
    def __init__(self, root, mode: str = "install"):
        self.root = root
        self.mode = mode
        root.title(f"{APP_NAME} 安装程序" if mode == "install" else f"{APP_NAME} 卸载程序")
        root.geometry("560x360")
        root.resizable(False, False)

        self.src_exe = find_source_exe()
        self.src_uninst = find_source_uninstaller()
        self.installed_dir = read_pointer() or find_install_dir()
        self.installed_ver = ""
        if self.installed_dir:
            mk = read_marker(self.installed_dir)
            if mk:
                self.installed_ver = str(mk.get("version", ""))
        self.new_ver = app_version()

        # 状态
        self.lbl_status = tk.Label(root, text="", font=("Microsoft YaHei UI", 12, "bold"), fg="#2563eb")
        self.lbl_status.pack(anchor="w", padx=20, pady=(18, 4))
        self.lbl_info = tk.Label(root, text="", font=("Microsoft YaHei UI", 10), fg="#555",
                                 justify="left", wraplength=520)
        self.lbl_info.pack(anchor="w", padx=20, pady=(0, 10))

        # 目录选择
        frm = tk.Frame(root)
        frm.pack(fill="x", padx=20)
        tk.Label(frm, text="安装目录：", font=("Microsoft YaHei UI", 10)).pack(side="left")
        self.dir_var = tk.StringVar(value=self.installed_dir or default_install_dir())
        self.entry_dir = tk.Entry(frm, textvariable=self.dir_var, font=("Consolas", 10), width=42)
        self.entry_dir.pack(side="left", padx=6)
        self.btn_browse = tk.Button(frm, text="浏览…", command=self.browse)
        self.btn_browse.pack(side="left")

        self.lbl_data = tk.Label(root, text="", font=("Microsoft YaHei UI", 9), fg="#888",
                                 justify="left", wraplength=520)
        self.lbl_data.pack(anchor="w", padx=20, pady=(12, 0))

        # 按钮区
        frm_btn = tk.Frame(root)
        frm_btn.pack(fill="x", padx=20, pady=18)
        self.btn_main = tk.Button(frm_btn, text="安装", command=self.on_install,
                                  bg="#2563eb", fg="white", font=("Microsoft YaHei UI", 10, "bold"),
                                  width=14, height=2)
        self.btn_main.pack(side="left", padx=(0, 8))
        self.btn_uninstall = tk.Button(frm_btn, text="卸载", command=self.on_uninstall,
                                       font=("Microsoft YaHei UI", 10), width=10, height=2)
        self.btn_uninstall.pack(side="left", padx=4)
        tk.Button(frm_btn, text="取消", command=root.quit,
                  font=("Microsoft YaHei UI", 10), width=10, height=2).pack(side="right")

        # 进度条（安装/卸载步骤可视化）
        from tkinter import ttk
        self.progress_frame = tk.Frame(root)
        self.progress_frame.pack(fill="x", padx=20, pady=(2, 0))
        self.progress_var = tk.DoubleVar(value=0)
        self.pbar = ttk.Progressbar(self.progress_frame, variable=self.progress_var,
                                    maximum=100, length=520, mode="determinate")
        self.pbar.pack(fill="x")
        self.lbl_progress = tk.Label(self.progress_frame, text="",
                                     font=("Microsoft YaHei UI", 9), fg="#666")
        self.lbl_progress.pack(anchor="w", pady=(3, 0))
        self.progress_frame.pack_forget()  # 默认隐藏

        self.lbl_result = tk.Label(root, text="", font=("Microsoft YaHei UI", 10), fg="#059669")
        self.lbl_result.pack(anchor="w", padx=20, pady=(4, 0))

        self._refresh()

    def set_progress(self, pct, text=""):
        """更新进度条（在 GUI 线程直接调用，各省时步骤间 root.update 刷新）。"""
        self.progress_frame.pack(fill="x", padx=20, pady=(2, 0))
        self.progress_var.set(pct)
        self.lbl_progress.config(text=text)
        self.root.update_idletasks()

    def hide_progress(self):
        self.progress_frame.pack_forget()

    def _refresh(self):
        if self.mode == "uninstall":
            # 独立卸载程序：只留「卸载 / 取消」
            self.btn_main.pack_forget()
            if self.installed_dir:
                self.lbl_status.config(text=f"检测到已安装版本 v{self.installed_ver}")
                self.lbl_info.config(text=f"安装位置：{self.installed_dir}\n"
                                         "点「卸载」开始，可选择是否保留数据。")
                self.lbl_data.config(text="数据（图库/配置/登录态）默认保留；"
                                          "选「否」会连同数据一起删除。")
            else:
                self.lbl_status.config(text="未检测到已安装的程序")
                self.lbl_info.config(text="没有找到已安装的图片抓取管理器。")
                self.btn_uninstall.config(state="disabled")
            return
        if self.installed_dir:
            self.lbl_status.config(text=f"检测到已安装版本 v{self.installed_ver}")
            self.lbl_info.config(
                text=f"安装位置：{self.installed_dir}\n新版本：v{self.new_ver}\n"
                     "升级会覆盖原程序，图库/配置/登录态全部保留。")
            self.btn_main.config(text=f"升级到 v{self.new_ver}")
            self.btn_uninstall.config(state="normal")
            self.lbl_data.config(text="提示：更换安装目录后点「升级」将安装到新目录；保持原目录则原地覆盖。")
        else:
            self.lbl_status.config(text=f"准备安装 v{self.new_ver}")
            self.lbl_info.config(text="选择安装目录后点「安装」。无需管理员权限，数据全部保存在本地。\n启动后弹出独立应用窗口（无地址栏），关闭窗口即退出。")
            self.btn_main.config(text="安装")
            self.btn_uninstall.config(state="disabled")
            self.lbl_data.config(text="数据（图库/配置/登录态）保存在安装目录，卸载时可选择保留。")
        if not self.src_exe:
            self.lbl_result.config(text="⚠ 未找到主程序 exe，请把安装器和 图片抓取管理器.exe 放同一目录", fg="#dc2626")
            self.btn_main.config(state="disabled")

    def browse(self):
        d = filedialog.askdirectory(title="选择安装目录", initialdir=self.dir_var.get())
        if d:
            self.dir_var.set(os.path.normpath(d))

    def on_install(self):
        target = os.path.normpath(self.dir_var.get().strip())
        if not target:
            return messagebox.showerror("错误", "请选择安装目录")
        if not self.src_exe:
            return messagebox.showerror("错误", "未找到主程序 exe")
        # 若指向已装目录且版本相同→提示
        mk = read_marker(target)
        if mk and str(mk.get("version", "")) == self.new_ver:
            if not messagebox.askyesno("重复安装", f"该目录已安装 v{self.new_ver}。是否重新安装（覆盖）？"):
                return

        # 覆盖前：若旧程序正在运行，先征询用户（不擅自杀进程）
        if main_exe_running():
            old_ver = (mk or {}).get("version", "旧版本")
            choice = messagebox.askyesnocancel(
                "程序正在运行",
                f"检测到「{APP_NAME}」正在运行（当前 v{old_ver}）。\n\n"
                f"要安装 v{self.new_ver}，需要先结束它。\n\n"
                "【是】结束程序并立即完成更新\n"
                "【否】稍后更新（请先手动关闭程序，再运行安装器）\n"
                "【取消】退出安装")
            if choice is None:
                return  # 取消
            if choice is False:
                self.lbl_result.config(
                    text="已取消：请先关闭正在运行的程序，再重新运行安装器", fg="#d97706")
                return
            # 用户同意 → 结束进程
            stop_main_exe()

        try:
            self.set_progress(5, "准备安装目录…")
            # 复制主程序（最耗时，97MB）+ 独立卸载程序
            self.set_progress(15, "正在复制主程序（约 97MB），请稍候…")
            exe_dst, uninst_dst = copy_program_files(self.src_exe, self.src_uninst, target)
            self.set_progress(70, "写入版本信息…")
            write_marker(target, self.new_ver)
            write_pointer(target)
            # 空配置模板仅首次创建，升级不覆盖用户已填的配置
            self.set_progress(78, "检查配置文件…")
            for cfg in ("api_keys.json", "proxy.json"):
                if not os.path.exists(os.path.join(target, cfg)):
                    src_cfg = os.path.join(os.path.dirname(self.src_exe), cfg)
                    if os.path.exists(src_cfg):
                        shutil.copy2(src_cfg, os.path.join(target, cfg))
            self.set_progress(88, "创建快捷方式…")
            create_shortcuts(target, exe_dst)
            if self.src_uninst and os.path.exists(uninst_dst):
                create_uninstall_shortcut(target, uninst_dst)
            self.set_progress(95, "注册卸载信息…")
            write_uninstall_reg(target, self.new_ver)
            self.set_progress(100, "安装完成")
            self.installed_dir = target
            self.installed_ver = self.new_ver
            self._refresh()
            self.lbl_result.config(
                text=f"✓ 安装完成：{exe_dst}\n双击即弹出独立窗口（无地址栏）", fg="#059669")
            browser_note = ("独立窗口已就绪。" if chromium_available() else
                            "未检测到 Chromium 系浏览器：程序会自动改用系统浏览器打开（主界面功能不受影响）。")
            uninst_note = (f"\n卸载：可直接双击安装目录里的 {UNINSTALL_EXE}，"
                           f"或用桌面上的「卸载 {APP_NAME}」快捷方式。"
                           if (self.src_uninst and os.path.exists(uninst_dst)) else "")
            messagebox.showinfo("完成",
                f"安装完成！\n\n{exe_dst}\n\n"
                f"双击桌面快捷方式即弹出独立应用窗口。\n{browser_note}\n\n"
                "提示：抖音/快手/B站博主批量需要 Chromium 系浏览器（Edge/Chrome/Chromium/Brave 任一）。"
                + uninst_note)
        except Exception as e:
            self.hide_progress()
            messagebox.showerror("安装失败", str(e))

    def on_uninstall(self):
        target = self.installed_dir or read_pointer() or find_install_dir()
        if not target or not os.path.isdir(target):
            messagebox.showinfo("提示", "未检测到已安装的程序")
            return
        keep = messagebox.askyesnocancel(
            "一键卸载",
            f"将卸载：{target}\n\n"
            "【是】卸载程序但保留数据（图库/配置/登录态）\n"
            "【否】卸载并删除全部数据\n"
            "【取消】不卸载")
        if keep is None:
            return
        try:
            self.set_progress(10, "结束正在运行的程序…")
            exe = os.path.join(target, MAIN_EXE)
            # 结束可能运行的进程
            _powershell(f'Get-Process -Name "{os.path.splitext(MAIN_EXE)[0]}" -ErrorAction SilentlyContinue | Stop-Process -Force')
            self.set_progress(35, "移除快捷方式…")
            remove_shortcuts()
            self.set_progress(55, "清理注册信息…")
            remove_uninstall_reg()
            self.set_progress(70, "删除程序文件…" if keep else "删除程序与数据…")
            if keep:
                # 保留数据：只删程序文件与标记，保留 gallery/db/配置/profile
                for f in (MAIN_EXE, MARKER):
                    p = os.path.join(target, f)
                    if os.path.exists(p):
                        os.remove(p)
            else:
                shutil.rmtree(target, ignore_errors=True)
            # 卸载程序自己正在运行，删不掉 → 交给临时 bat 在进程退出后删
            _schedule_self_delete(target, remove_dir=not keep)
            self.set_progress(90, "清理安装记录…")
            # 清指针
            try:
                if os.path.exists(POINTER_FILE):
                    os.remove(POINTER_FILE)
            except Exception:
                pass
            self.set_progress(100, "卸载完成")
            self.installed_dir = ""
            self.installed_ver = ""
            self.dir_var.set(default_install_dir())
            self._refresh()
            msg = "✓ 已卸载（数据已保留）" if keep else "✓ 已卸载（含全部数据）"
            self.lbl_result.config(text=msg, fg="#059669")
            messagebox.showinfo("完成", msg)
        except Exception as e:
            self.hide_progress()
            messagebox.showerror("卸载失败", str(e))


def copy_program_files(src_exe: str, src_uninst: str, target: str):
    """把主程序 + 独立卸载程序复制到安装目录。

    返回 (exe_dst, uninst_dst)；独立卸载程序找不到时 uninst_dst 为空串。
    """
    os.makedirs(target, exist_ok=True)
    exe_dst = os.path.join(target, MAIN_EXE)
    shutil.copy2(src_exe, exe_dst)
    uninst_dst = ""
    if src_uninst and os.path.exists(src_uninst):
        uninst_dst = os.path.join(target, UNINSTALL_EXE)
        shutil.copy2(src_uninst, uninst_dst)
    return exe_dst, uninst_dst


def run_uninstall() -> int:
    """独立卸载流程。

    两处共用：
      - 安装目录里的 uninst.exe（双击即用）
      - 安装器.exe --uninstall（注册表「设置 → 应用 → 卸载」入口）
    """
    root = tk.Tk()
    app = InstallerApp(root, mode="uninstall")
    root.deiconify()
    root.update_idletasks()
    app.on_uninstall()
    root.mainloop()
    return 0


def main():
    # 支持命令行 --uninstall（用于「设置→应用」卸载入口）
    if "--uninstall" in sys.argv:
        return run_uninstall()

    root = tk.Tk()
    InstallerApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
