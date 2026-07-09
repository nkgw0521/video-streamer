"""
video_streamer/server.py
HLS ストリーミングサーバー (Flask + FFmpeg)
"""

import os
import sys
import json
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path
from flask import Flask, jsonify, request, send_from_directory, Response, abort

# --------------------------------------------------------------------------
# 設定
# --------------------------------------------------------------------------
# PyInstaller (--onefile) では実行ファイル展開先が sys._MEIPASS になる。
# 通常実行時は __file__ の親ディレクトリを使う。
def _get_base() -> Path:
    if getattr(sys, "frozen", False):
        # PyInstaller で固めた実行ファイル: 一時展開先 (_MEIPASS) を基準にする
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent

_BASE      = _get_base()

# HLS/サムネイルの出力先は実行ファイルと同じディレクトリ配下にする
# (一時展開先は再起動のたびに消えるため、exe と同階層を使う)
def _get_output_base() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent

_OUT_BASE  = _get_output_base()
HLS_DIR    = _OUT_BASE / "static" / "hls"
THUMB_DIR  = _OUT_BASE / "static" / "thumbs"
HLS_DIR.mkdir(parents=True, exist_ok=True)
THUMB_DIR.mkdir(parents=True, exist_ok=True)

SUPPORTED_EXT = {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".ts", ".m2ts"}

app = Flask(__name__, static_folder=str(_BASE / "static"))

# アクティブな FFmpeg プロセス管理: { session_id: Popen }
_ffmpeg_procs: dict[str, subprocess.Popen] = {}
_lock = threading.Lock()

# サムネイル生成キュー (queue.Queue でスレッドセーフに管理)
import queue as _queue_mod
_thumb_queue: _queue_mod.Queue = _queue_mod.Queue()
_thumb_lock  = threading.Lock()   # enqueue の重複チェック用

# --------------------------------------------------------------------------
# ユーティリティ
# --------------------------------------------------------------------------

def find_ffmpeg() -> str:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FileNotFoundError("ffmpeg が見つかりません。PATH を確認してください。")
    return ffmpeg


def get_video_info(path: str) -> dict:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {}
    cmd = [
        ffprobe, "-v", "quiet",
        "-print_format", "json",
        "-show_format", "-show_streams",
        path,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        return json.loads(result.stdout)
    except Exception:
        return {}


def session_id_from_path(video_path: str) -> str:
    return Path(video_path).stem.replace(" ", "_")[:32]


def thumb_id_from_path(video_path: str) -> str:
    """サムネイルIDを生成 (パスのハッシュ + ファイル名)"""
    import hashlib
    h = hashlib.md5(video_path.encode()).hexdigest()[:8]
    stem = Path(video_path).stem.replace(" ", "_")[:24]
    return f"{h}_{stem}"


def cleanup_session(sid: str):
    with _lock:
        proc = _ffmpeg_procs.pop(sid, None)
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    seg_dir = HLS_DIR / sid
    if seg_dir.exists():
        shutil.rmtree(seg_dir, ignore_errors=True)


def start_hls_transcode(video_path: str, sid: str) -> None:
    seg_dir = HLS_DIR / sid
    seg_dir.mkdir(parents=True, exist_ok=True)

    ffmpeg = find_ffmpeg()
    info   = get_video_info(video_path)

    video_codec = "libx264"
    audio_codec = "aac"
    try:
        for stream in info.get("streams", []):
            if stream.get("codec_type") == "video":
                if stream.get("codec_name") in ("h264",):
                    video_codec = "copy"
            if stream.get("codec_type") == "audio":
                if stream.get("codec_name") in ("aac",):
                    audio_codec = "copy"
    except Exception:
        pass

    cmd = [ffmpeg, "-y", "-i", video_path, "-c:v", video_codec, "-c:a", audio_codec]
    if video_codec != "copy":
        cmd += ["-preset", "veryfast", "-crf", "23", "-profile:v", "high", "-level", "4.0"]
    if audio_codec != "copy":
        cmd += ["-b:a", "128k", "-ar", "44100"]
    cmd += [
        "-f", "hls",
        "-hls_time", "4",
        "-hls_list_size", "0",
        "-hls_segment_filename", str(seg_dir / "seg%05d.ts"),
        str(seg_dir / "index.m3u8"),
    ]

    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    with _lock:
        _ffmpeg_procs[sid] = proc

    def _log_stderr(p):
        for line in p.stderr:
            print(f"[ffmpeg/{sid}] {line.rstrip()}", flush=True)
    threading.Thread(target=_log_stderr, args=(proc,), daemon=True).start()


# --------------------------------------------------------------------------
# サムネイル生成ワーカー
# --------------------------------------------------------------------------

def _thumb_worker():
    """バックグラウンドでサムネイルを順次生成するワーカースレッド"""
    while True:
        try:
            video_path, tid = _thumb_queue.get(block=True, timeout=1)
        except _queue_mod.Empty:
            continue
        thumb_path = THUMB_DIR / f"{tid}.jpg"
        if thumb_path.exists():
            _thumb_queue.task_done()
            continue
        try:
            ffmpeg = find_ffmpeg()
            info = get_video_info(video_path)
            duration = float(info.get("format", {}).get("duration", 10))
            seek = min(duration * 0.1, 10.0)
            cmd = [
                ffmpeg, "-y",
                "-ss", str(seek),
                "-i", video_path,
                "-vframes", "1",
                "-vf", "scale=320:-1",
                "-q:v", "5",
                str(thumb_path),
            ]
            subprocess.run(cmd, capture_output=True, timeout=30)
            print(f"[thumb] generated: {tid}", flush=True)
        except Exception as e:
            print(f"[thumb] error {tid}: {e}", flush=True)
        finally:
            _thumb_queue.task_done()

threading.Thread(target=_thumb_worker, daemon=True).start()


def enqueue_thumbs(files: list[dict]):
    """ファイル一覧をサムネイルキューに追加する (重複チェック付き)"""
    with _thumb_lock:
        # 現在キューにある path を取得
        queued = set()
        for item in list(_thumb_queue.queue):
            queued.add(item[0])
        for f in files:
            tid = thumb_id_from_path(f["path"])
            if not (THUMB_DIR / f"{tid}.jpg").exists() and f["path"] not in queued:
                _thumb_queue.put((f["path"], tid))


# --------------------------------------------------------------------------
# API エンドポイント
# --------------------------------------------------------------------------

def _get_windows_drives() -> list:
    drives = []
    if sys.platform == "win32":
        import ctypes
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        for i in range(26):
            if bitmask & (1 << i):
                drives.append(chr(65 + i) + ":\\")
    return drives


@app.route("/api/browse")
def browse():
    dir_path = request.args.get("dir", "")

    if not dir_path:
        if sys.platform == "win32":
            drives = _get_windows_drives()
            return jsonify({
                "current": "",
                "parent": None,
                "drives": [{"name": d, "path": d} for d in drives],
                "dirs": [],
                "files": [],
            })
        else:
            dir_path = str(Path.home())

    target = Path(dir_path)
    if not target.is_dir():
        return jsonify({"error": "ディレクトリが見つかりません"}), 404

    dirs  = []
    files = []
    try:
        for item in sorted(target.iterdir()):
            if item.name.startswith("."):
                continue
            if item.is_dir():
                dirs.append({"name": item.name, "path": str(item)})
            elif item.suffix.lower() in SUPPORTED_EXT:
                size_mb = round(item.stat().st_size / (1024 * 1024), 1)
                tid = thumb_id_from_path(str(item))
                files.append({
                    "name":    item.name,
                    "path":    str(item),
                    "size_mb": size_mb,
                    "thumb_id": tid,
                    "thumb_ready": (THUMB_DIR / f"{tid}.jpg").exists(),
                })
    except PermissionError:
        return jsonify({"error": "アクセス権限がありません"}), 403

    # バックグラウンドでサムネイル生成をキューイング
    enqueue_thumbs(files)

    parent = str(target.parent) if target.parent != target else None
    return jsonify({
        "current": str(target),
        "parent":  parent,
        "drives":  [],
        "dirs":    dirs,
        "files":   files,
    })


@app.route("/api/thumb/<tid>")
def get_thumb(tid: str):
    """サムネイル画像を返す。未生成なら 404。"""
    # tid はハッシュ+ファイル名のみ。パストラバーサル対策
    if "/" in tid or "\\" in tid or ".." in tid:
        abort(400)
    thumb_path = THUMB_DIR / f"{tid}.jpg"
    if not thumb_path.exists():
        abort(404)
    return send_from_directory(str(THUMB_DIR), f"{tid}.jpg", mimetype="image/jpeg")


@app.route("/api/thumb/status")
def thumb_status():
    """指定した thumb_id リストの生成済み状況を返す。"""
    ids = request.args.get("ids", "").split(",")
    result = {}
    for tid in ids:
        if tid:
            result[tid] = (THUMB_DIR / f"{tid}.jpg").exists()
    return jsonify(result)


@app.route("/api/stream/start", methods=["POST"])
def stream_start():
    data       = request.get_json(force=True)
    video_path = data.get("path", "")

    if not video_path or not Path(video_path).is_file():
        return jsonify({"error": "ファイルが見つかりません"}), 404
    if Path(video_path).suffix.lower() not in SUPPORTED_EXT:
        return jsonify({"error": "対応していない形式です"}), 400

    sid = session_id_from_path(video_path)
    if sid in _ffmpeg_procs:
        cleanup_session(sid)

    try:
        start_hls_transcode(video_path, sid)
    except FileNotFoundError as e:
        return jsonify({"error": str(e)}), 500

    m3u8_path = HLS_DIR / sid / "index.m3u8"
    for _ in range(20):
        if m3u8_path.exists() and m3u8_path.stat().st_size > 0:
            break
        time.sleep(0.5)
    else:
        cleanup_session(sid)
        return jsonify({"error": "トランスコード開始タイムアウト"}), 500

    return jsonify({"session_id": sid, "playlist_url": f"/static/hls/{sid}/index.m3u8"})


@app.route("/api/stream/stop", methods=["POST"])
def stream_stop():
    data = request.get_json(force=True)
    sid  = data.get("session_id", "")
    if sid:
        cleanup_session(sid)
    return jsonify({"status": "stopped"})


@app.route("/api/stream/status/<sid>")
def stream_status(sid: str):
    with _lock:
        proc = _ffmpeg_procs.get(sid)
    m3u8_path = HLS_DIR / sid / "index.m3u8"
    seg_count = len(list((HLS_DIR / sid).glob("*.ts"))) if (HLS_DIR / sid).exists() else 0
    if proc is None:
        status = "not_started"
    elif proc.poll() is None:
        status = "running"
    else:
        status = "finished" if proc.returncode == 0 else "error"
    return jsonify({"status": status, "segments": seg_count, "playlist_ready": m3u8_path.exists()})


@app.route("/")
def index():
    return send_from_directory(str(_BASE / "static"), "index.html")


# --------------------------------------------------------------------------
# シグナルハンドラ
# --------------------------------------------------------------------------
def _shutdown(signum, frame):
    print("\n[server] シャットダウン中...")
    for sid in list(_ffmpeg_procs.keys()):
        cleanup_session(sid)
    sys.exit(0)

signal.signal(signal.SIGINT,  _shutdown)
signal.signal(signal.SIGTERM, _shutdown)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Video Streamer Server")
    parser.add_argument("--host",  default="0.0.0.0")
    parser.add_argument("--port",  type=int, default=8765)
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()
    print(f"[server] http://{args.host}:{args.port}  (スマホからは PC の IP でアクセス)")
    app.run(host=args.host, port=args.port, debug=args.debug, threaded=True)
