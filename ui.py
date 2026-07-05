"""
video_streamer/ui.py
Tkinter ランチャー UI
- サーバーの起動 / 停止
- IPアドレスとQRコード表示
- ログ表示
"""

import os
import sys
import socket
import threading
import subprocess
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox

try:
    import qrcode
    from PIL import ImageTk
    HAS_QR = True
except ImportError:
    HAS_QR = False

# --------------------------------------------------------------------------
# ネットワーク
# --------------------------------------------------------------------------

def get_local_ip() -> str:
    """ローカルネットワークの IP アドレスを取得する。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


# --------------------------------------------------------------------------
# サーバー管理
# --------------------------------------------------------------------------

class ServerManager:
    def __init__(self, port: int = 8765):
        self.port = port
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self, log_callback):
        if self.is_running:
            return
        server_script = Path(__file__).parent / "server.py"
        cmd = [sys.executable, str(server_script), "--port", str(self.port)]
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        self._thread = threading.Thread(
            target=self._read_output, args=(log_callback,), daemon=True
        )
        self._thread.start()

    def stop(self):
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._proc = None

    def _read_output(self, callback):
        if not self._proc:
            return
        for line in self._proc.stdout:
            callback(line.rstrip())


# --------------------------------------------------------------------------
# メインウィンドウ
# --------------------------------------------------------------------------

class App(tk.Tk):
    PORT = 8765

    def __init__(self):
        super().__init__()
        self.title("Video Streamer")
        self.resizable(False, False)
        self._mgr = ServerManager(self.PORT)
        self._ip = get_local_ip()
        self._url = f"http://{self._ip}:{self.PORT}"
        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---- UI 構築 ----
    def _build_ui(self):
        pad = {"padx": 12, "pady": 6}

        # --- タイトル ---
        tk.Label(self, text="📺 Video Streamer", font=("Segoe UI", 14, "bold")).pack(**pad)

        # --- IP / URL ---
        info_frame = ttk.LabelFrame(self, text="アクセス情報")
        info_frame.pack(fill="x", padx=12, pady=4)

        self._url_var = tk.StringVar(value=self._url)
        url_entry = ttk.Entry(info_frame, textvariable=self._url_var,
                              state="readonly", width=36, font=("Courier", 10))
        url_entry.pack(side="left", padx=8, pady=6)

        ttk.Button(info_frame, text="コピー", command=self._copy_url).pack(side="left", padx=4)
        ttk.Button(info_frame, text="ブラウザで開く", command=self._open_browser).pack(side="left", padx=4)

        # --- QR コード ---
        self._qr_label = tk.Label(self, text="[QR: qrcode + Pillow をインストールすると表示]",
                                  fg="gray", font=("Segoe UI", 9))
        self._qr_label.pack(pady=4)

        # --- 起動ボタン ---
        btn_frame = ttk.Frame(self)
        btn_frame.pack(pady=6)
        self._start_btn = ttk.Button(btn_frame, text="▶ サーバー起動",
                                     command=self._start, width=18)
        self._start_btn.pack(side="left", padx=4)
        self._stop_btn  = ttk.Button(btn_frame, text="■ 停止",
                                     command=self._stop, width=10, state="disabled")
        self._stop_btn.pack(side="left", padx=4)

        # --- ステータス ---
        self._status_var = tk.StringVar(value="停止中")
        status_lbl = tk.Label(self, textvariable=self._status_var,
                               font=("Segoe UI", 9), fg="gray")
        status_lbl.pack()
        self._status_lbl = status_lbl

        # --- ログ ---
        log_frame = ttk.LabelFrame(self, text="サーバーログ")
        log_frame.pack(fill="both", expand=True, padx=12, pady=6)
        self._log = scrolledtext.ScrolledText(log_frame, height=10, width=52,
                                              font=("Courier", 8), state="disabled",
                                              bg="#1a1a1a", fg="#aaffaa")
        self._log.pack(fill="both", expand=True, padx=4, pady=4)

        # QR 表示
        if HAS_QR:
            self._render_qr()

    # ---- QR ----
    def _render_qr(self):
        try:
            img = qrcode.make(self._url)
            img = img.resize((140, 140))
            self._qr_img = ImageTk.PhotoImage(img)
            self._qr_label.config(image=self._qr_img, text="")
        except Exception:
            pass

    # ---- ボタン操作 ----
    def _start(self):
        self._mgr.start(self._append_log)
        self._start_btn.config(state="disabled")
        self._stop_btn.config(state="normal")
        self._set_status("実行中 ✔", "green")
        self._append_log(f"[ui] サーバー起動: {self._url}")

    def _stop(self):
        self._mgr.stop()
        self._start_btn.config(state="normal")
        self._stop_btn.config(state="disabled")
        self._set_status("停止中", "gray")
        self._append_log("[ui] サーバー停止")

    def _copy_url(self):
        self.clipboard_clear()
        self.clipboard_append(self._url)
        self._append_log("[ui] URL をクリップボードにコピー")

    def _open_browser(self):
        webbrowser.open(self._url)

    def _set_status(self, msg, color="gray"):
        self._status_var.set(msg)
        self._status_lbl.config(fg=color)

    def _append_log(self, msg: str):
        def _do():
            self._log.config(state="normal")
            self._log.insert("end", msg + "\n")
            self._log.see("end")
            self._log.config(state="disabled")
        self.after(0, _do)

    # ---- 終了 ----
    def _on_close(self):
        if self._mgr.is_running:
            if not messagebox.askyesno("確認", "サーバーを停止して終了しますか？"):
                return
            self._mgr.stop()
        self.destroy()


# --------------------------------------------------------------------------

if __name__ == "__main__":
    app = App()
    app.mainloop()
