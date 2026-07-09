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

        if getattr(sys, "frozen", False):
            # PyInstaller 実行ファイル (--onefile) の場合、
            # sys.executable はこの exe 自身を指す。
            # server.py のパスを引数として渡しても、exe はそれを解釈できず
            # 通常通り Tkinter UI を起動してしまう (= ウィンドウが二重に開く原因)。
            # そのため「--server-mode」フラグを渡し、exe 自身にサーバー専用モードで
            # 再起動させる。このフラグは main.py 側で判定する。
            cmd = [sys.executable, "--server-mode", "--port", str(self.port)]
        else:
            # 通常の Python 実行 (python ui.py)
            server_script = Path(__file__).resolve().parent / "server.py"
            cmd = [sys.executable, str(server_script), "--port", str(self.port)]

        # Windows で余計なコンソールウィンドウが出ないようにする
        creationflags = 0
        if sys.platform == "win32":
            creationflags = subprocess.CREATE_NO_WINDOW

        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            creationflags=creationflags,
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

def _run_server_mode():
    """
    --server-mode で起動されたときのエントリポイント。
    PyInstaller (--onefile) の exe は sys.executable が自分自身を指すため、
    「サブプロセスとして自分自身を起動し、このフラグで分岐する」ことで
    server.py 相当の処理だけを実行する (Tkinter UI は起動しない)。
    """
    import argparse

    # windowed (console=False) ビルドでは sys.stdout / sys.stderr が None になる。
    # subprocess.PIPE で親プロセスに出力を送るため、None の場合はダミーに差し替える。
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = sys.stdout

    parser = argparse.ArgumentParser()
    parser.add_argument("--server-mode", action="store_true")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    import server  # server.py の Flask app をそのまま使う
    print(f"[server] http://0.0.0.0:{args.port}  (スマホからは PC の IP でアクセス)")
    server.app.run(host="0.0.0.0", port=args.port, threaded=True)


if __name__ == "__main__":
    if "--server-mode" in sys.argv:
        _run_server_mode()
    else:
        app = App()
        app.mainloop()
