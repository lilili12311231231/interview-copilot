"""Windows desktop launcher & control panel for 副屏面试助手.

Designed to be compiled with PyInstaller (`--noconsole --onefile --icon=assets/app.ico`)
into a lightweight, fast-starting `副屏面试助手.exe` placed in the project root.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import messagebox

VERSION = "1.1.0"

EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]


def resolve_app_dir() -> Path:
    if getattr(sys, "frozen", False):
        here = Path(sys.executable).resolve().parent
        for cand in (here, here.parent, here.parent.parent):
            if (cand / "app" / "__main__.py").exists() or (cand / "config.example.yaml").exists():
                return cand
        return here
    return Path(__file__).resolve().parent.parent


def read_port(app_dir: Path) -> int:
    cfg_path = app_dir / "config.yaml"
    if not cfg_path.exists():
        return 8777
    try:
        in_ui = False
        for line in cfg_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if not line.startswith((" ", "\t")):
                in_ui = s.startswith("ui:")
                continue
            if in_ui and s.startswith("port:"):
                val = s.split(":", 1)[1].split("#", 1)[0].strip()
                return int(val)
    except Exception:  # noqa: BLE001
        pass
    return 8777


def ensure_templates(app_dir: Path) -> None:
    pairs = [
        ("config.example.yaml", "config.yaml"),
        ("profile.example.md", "profile.md"),
    ]
    for src_name, dst_name in pairs:
        src = app_dir / src_name
        dst = app_dir / dst_name
        if src.exists() and not dst.exists():
            shutil.copy2(src, dst)


def find_python(app_dir: Path) -> str | None:
    if not getattr(sys, "frozen", False):
        return sys.executable
    # Check local venv first
    for rel in (
        ".venv/Scripts/pythonw.exe",
        ".venv/Scripts/python.exe",
        "venv/Scripts/pythonw.exe",
        "venv/Scripts/python.exe",
    ):
        p = app_dir / rel
        if p.exists():
            return str(p)
    for name in ("pythonw", "python"):
        found = shutil.which(name)
        if found and "WindowsApps" not in found:
            return found
    for name in ("pythonw", "python"):
        found = shutil.which(name)
        if found:
            return found
    return None


def is_port_open(port: int, host: str = "127.0.0.1") -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.4):
            return True
    except OSError:
        return False


def fetch_json(url: str, timeout: float = 1.5) -> dict | None:
    try:
        req = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:  # noqa: BLE001
        return None


def open_app_window(url: str, width: int = 1280, height: int = 820) -> None:
    for exe in EDGE_CANDIDATES:
        if os.path.exists(exe):
            try:
                subprocess.Popen(
                    [exe, f"--app={url}", f"--window-size={width},{height}"],
                    creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
                )
                return
            except Exception:  # noqa: BLE001
                pass
    webbrowser.open(url)


class DesktopApp:
    def __init__(self, app_dir: Path) -> None:
        self.app_dir = app_dir
        ensure_templates(app_dir)
        self.port = read_port(app_dir)
        self.proc: subprocess.Popen | None = None
        self.log_fp = None
        self.stopping = False
        self.primary_lan_url = ""
        self.opened_once = False

        self.root = tk.Tk()
        self.root.title(f"副屏面试助手 v{VERSION}")
        self.root.configure(bg="#070a0f")
        self.root.resizable(False, False)

        ico = app_dir / "assets" / "app.ico"
        if ico.exists():
            try:
                self.root.iconbitmap(str(ico))
            except Exception:  # noqa: BLE001
                pass

        # Center window on screen
        w, h = 400, 355
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.root.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.on_exit)
        self.root.after(120, self.start_backend)

    def _build_ui(self) -> None:
        bg = "#070a0f"
        card_bg = "#101722"
        fg = "#e8eef8"
        muted = "#8a9bb5"
        accent = "#2fd08c"

        wrap = tk.Frame(self.root, bg=bg, padx=20, pady=18)
        wrap.pack(fill="both", expand=True)

        # Header
        head = tk.Frame(wrap, bg=bg)
        head.pack(fill="x")
        tk.Label(
            head, text="副屏面试助手", bg=bg, fg=fg,
            font=("Microsoft YaHei UI", 15, "bold"),
        ).pack(side="left")
        tk.Label(
            head, text=f"v{VERSION}", bg="#132622", fg=accent,
            font=("Consolas", 10, "bold"), padx=8, pady=2,
        ).pack(side="right")

        # Status line
        self.status_var = tk.StringVar(value="● 正在启动本地服务…")
        self.status_lbl = tk.Label(
            wrap, textvariable=self.status_var, bg=bg, fg="#f5b961",
            font=("Microsoft YaHei UI", 10), anchor="w",
        )
        self.status_lbl.pack(fill="x", pady=(6, 12))

        # Phone LAN URL card
        card = tk.Frame(
            wrap, bg=card_bg, highlightbackground="#1e2a3d",
            highlightthickness=1, padx=14, pady=10,
        )
        card.pack(fill="x", pady=(0, 14))

        tk.Label(
            card, text="手机副屏地址（同 WiFi / 热点直连，无需 VPN）",
            bg=card_bg, fg=muted, font=("Microsoft YaHei UI", 9), anchor="w",
        ).pack(fill="x")

        url_row = tk.Frame(card, bg=card_bg)
        url_row.pack(fill="x", pady=(4, 0))
        self.url_var = tk.StringVar(value="等待服务就绪…")
        tk.Label(
            url_row, textvariable=self.url_var, bg=card_bg, fg="#7fd1ff",
            font=("Consolas", 12, "bold"), anchor="w",
        ).pack(side="left", fill="x", expand=True)
        self.copy_btn = tk.Button(
            url_row, text="复制", command=self.copy_lan_url,
            bg="#1b2740", fg="#cfe4ff", activebackground="#243556",
            activeforeground="#ffffff", relief="flat", padx=10, pady=2,
            font=("Microsoft YaHei UI", 9), cursor="hand2",
        )
        self.copy_btn.pack(side="right")

        # Action buttons
        btn_style = dict(
            relief="flat", cursor="hand2", font=("Microsoft YaHei UI", 10, "bold"),
            pady=8,
        )
        tk.Button(
            wrap, text="打开提词主窗口", command=self.open_main,
            bg=accent, fg="#06140e", activebackground="#3ee09d",
            activeforeground="#06140e", **btn_style,
        ).pack(fill="x", pady=(0, 8))

        tk.Button(
            wrap, text="手机扫码连接（二维码）", command=self.open_qr,
            bg="#172438", fg="#d8e8ff", activebackground="#223452",
            activeforeground="#ffffff", **btn_style,
        ).pack(fill="x", pady=(0, 8))

        row2 = tk.Frame(wrap, bg=bg)
        row2.pack(fill="x", pady=(2, 0))
        tk.Button(
            row2, text="打开软件目录", command=self.open_folder,
            bg="#121a26", fg="#a9bbd4", activebackground="#1b2638",
            activeforeground="#ffffff", relief="flat", cursor="hand2",
            font=("Microsoft YaHei UI", 9), pady=7,
        ).pack(side="left", fill="x", expand=True, padx=(0, 6))

        tk.Button(
            row2, text="退出并停止服务", command=self.on_exit,
            bg="#2b141a", fg="#ff9aa8", activebackground="#3f1c25",
            activeforeground="#ffffff", relief="flat", cursor="hand2",
            font=("Microsoft YaHei UI", 9, "bold"), pady=7,
        ).pack(side="right", fill="x", expand=True, padx=(6, 0))

    def start_backend(self) -> None:
        if is_port_open(self.port):
            self._set_status(f"● 已连接到运行中的服务 · 端口 {self.port}", "#2fd08c")
            threading.Thread(target=self._poll_ready, daemon=True).start()
            return

        py = find_python(self.app_dir)
        if not py:
            messagebox.showerror(
                "未找到 Python 环境",
                "请先安装 Python 3.10+ 或运行项目目录中的「一键安装.bat」。",
            )
            self.root.destroy()
            return

        logs_dir = self.app_dir / "logs"
        logs_dir.mkdir(exist_ok=True)
        self.log_fp = open(logs_dir / "desktop.log", "a", encoding="utf-8")
        self.log_fp.write(f"\n--- launch {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n")
        self.log_fp.flush()

        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self.proc = subprocess.Popen(
                [py, "-m", "app", "--port", str(self.port)],
                cwd=str(self.app_dir),
                env=env,
                stdout=self.log_fp,
                stderr=self.log_fp,
                creationflags=creationflags,
            )
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("启动失败", f"无法启动后端服务：{exc}")
            self.root.destroy()
            return

        threading.Thread(target=self._poll_ready, daemon=True).start()

    def _set_status(self, text: str, color: str) -> None:
        if not self.stopping:
            self.root.after(0, lambda: (self.status_var.set(text), self.status_lbl.config(fg=color)))

    def _poll_ready(self) -> None:
        base = f"http://127.0.0.1:{self.port}"
        for _ in range(90):
            if self.stopping:
                return
            if self.proc is not None and self.proc.poll() is not None:
                self._set_status("● 服务启动失败，请查看 logs/desktop.log", "#ff7a8a")
                return
            info = fetch_json(f"{base}/api/info", timeout=1.0)
            if info is not None:
                self._set_status(f"● 运行中 · 端口 {self.port} · 无需 VPN", "#2fd08c")
                self._refresh_net()
                if not self.opened_once:
                    self.opened_once = True
                    self.root.after(150, self.open_main)
                self._watch_loop()
                return
            time.sleep(0.5)
        self._set_status("● 启动超时，请查看 logs/desktop.log", "#ff7a8a")

    def _refresh_net(self) -> None:
        data = fetch_json(f"http://127.0.0.1:{self.port}/api/net", timeout=1.5)
        if not data:
            return
        urls = data.get("urls") or []
        if urls:
            self.primary_lan_url = urls[0]
            self.root.after(0, lambda u=urls[0]: self.url_var.set(u))
        else:
            self.primary_lan_url = f"http://127.0.0.1:{self.port}"
            self.root.after(0, lambda: self.url_var.set("未检测到局域网（仅本机可用）"))

    def _watch_loop(self) -> None:
        while not self.stopping:
            time.sleep(5.0)
            if self.proc is not None and self.proc.poll() is not None:
                self._set_status("● 后端服务已停止", "#ff7a8a")
                return
            self._refresh_net()

    def open_main(self) -> None:
        open_app_window(f"http://127.0.0.1:{self.port}", 1280, 820)

    def open_qr(self) -> None:
        open_app_window(f"http://127.0.0.1:{self.port}/net", 480, 720)

    def open_folder(self) -> None:
        try:
            os.startfile(str(self.app_dir))
        except Exception:  # noqa: BLE001
            pass

    def copy_lan_url(self) -> None:
        text = self.primary_lan_url or f"http://127.0.0.1:{self.port}"
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.copy_btn.config(text="已复制")
        self.root.after(1200, lambda: self.copy_btn.config(text="复制"))

    def on_exit(self) -> None:
        self.stopping = True
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=3)
            except Exception:  # noqa: BLE001
                try:
                    self.proc.kill()
                except Exception:  # noqa: BLE001
                    pass
        if self.log_fp is not None:
            try:
                self.log_fp.close()
            except Exception:  # noqa: BLE001
                pass
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    app_dir = resolve_app_dir()
    DesktopApp(app_dir).run()


if __name__ == "__main__":
    main()
