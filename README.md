# Video Streamer

PCの動画をローカルネットワーク経由でスマホのブラウザで視聴するツールです。

## 構成

```
video_streamer/
├── server.py        # Flask HLS ストリーミングサーバー
├── ui.py            # Tkinter ランチャー UI (PC操作用)
├── requirements.txt
└── static/
    ├── index.html   # スマホ向け Web プレイヤー
    └── hls/         # HLS セグメント一時保存 (自動生成)
```

## 依存ソフトウェア

### 1. FFmpeg のインストール

#### Windows

```powershell
# winget を使う場合 (Windows 10/11 推奨)
winget install Gyan.FFmpeg

# または Chocolatey
choco install ffmpeg

# または公式バイナリを手動で配置
# https://github.com/BtbN/FFmpeg-Builds/releases
# → ffmpeg-master-latest-win64-gpl.zip を展開し
#   bin/ フォルダを PATH に追加する
```

インストール確認:
```powershell
ffmpeg -version
ffprobe -version
```

#### Linux (Ubuntu / Debian)

```bash
sudo apt update
sudo apt install -y ffmpeg
```

#### Linux (Fedora / RHEL)

```bash
# RPM Fusion リポジトリが必要
sudo dnf install -y https://download1.rpmfusion.org/free/fedora/rpmfusion-free-release-$(rpm -E %fedora).noarch.rpm
sudo dnf install -y ffmpeg
```

### 2. Python パッケージのインストール

```bash
pip install -r requirements.txt
```

> `qrcode` と `Pillow` は QR コード表示に使います。
> インストールしなくても動作しますが、UI に QR コードが表示されません。

---

## 起動方法

### GUI ランチャーを使う場合 (推奨)

```bash
python ui.py
```

1. 「▶ サーバー起動」ボタンを押す
2. 表示された URL または QR コードをスマホで読み取る
3. ブラウザでフォルダを開き、動画ファイルをタップ
4. 終了時は「■ 停止」→ ウィンドウを閉じる

### コマンドラインのみで使う場合

```bash
python server.py --port 8765
```

スマホから `http://<PCのIPアドレス>:8765` にアクセスしてください。

---

## 動作の仕組み

```
スマホブラウザ
    ↓ (Wi-Fi)
Flask サーバー (server.py)
    ↓ subprocess
FFmpeg → HLS セグメント (.ts) + プレイリスト (.m3u8)
    ↓ 静的ファイル配信
HLS.js (スマホ側) → 順次再生
```

- 動画は再エンコードされます（変換しながら逐次配信 = Streaming Transcode）
- 対応形式: mp4 / mkv / avi / mov / wmv / flv / webm / ts / m2ts
- 既に H.264+AAC のファイルはコピーモードで高速に処理されます

## 注意事項

- ファイアウォールで 8765/tcp を許可してください
  - Windows: 「Windows Defender ファイアウォール」→ 受信の規則 → 新規ルール
  - Linux: `sudo ufw allow 8765/tcp`
- PC と スマホが **同じ Wi-Fi** に繋がっていることが必要です
- 外部ネットワークには公開されません（ローカル専用）

## ポート変更

```bash
python server.py --port 9000
python ui.py  # ui.py の PORT 変数を変更してください
```

## トラブルシューティング

| 症状 | 原因 / 対処 |
|------|------------|
| `ffmpeg が見つかりません` | FFmpeg の PATH を確認 / 再インストール |
| スマホからアクセスできない | ファイアウォール設定 / 同一 Wi-Fi か確認 |
| 映像が途切れる | `--crf 28` など品質を下げる / ネットワーク品質確認 |
| mkv が再生できない | FFmpeg がインコーディングに失敗している場合あり、ログを確認 |
