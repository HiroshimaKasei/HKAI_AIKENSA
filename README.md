<div align="center">

**日本語** | [English](README.en.md)

<img src="assets/aikensa-logo.svg" alt="AIKENSA" width="96">

# AIKENSA — AI外観検査システム

</div>

ウェザーストリップ / シール部品のクリップを、1〜8 台のカメラと AI で検査するソフトウェアです (このブランチは汎用版 `universal`: [計画](docs/UNIVERSAL_PLAN.md))。クリップの有無とピッチ、
半入れ、向き、型部やマーキングを確認し、OK / NG を判定します。品番ごとの設定で動くので、新しい品番は画面から追加できます。

以前の 7号機 と 2号機・3号機 の AIKENSA プログラムを、1 つにまとめたものです。

<img src="frontend/public/manual/ja/w-inspection-layout.jpg" alt="検査画面: 複数の部品を 1 回で検査" width="900">

- **検査と設定の画面** (Web UI): 作業者用とエンジニア用。日本語・英語・インドネシア語
- **検査ビルダー**: 大きな合成画像の中の複数の部品を、1 回の検査でまとめて判定します (縦・横・グリッドに配置)
- **本体** (Python): カメラ 1〜8 台 (カメラ構成ごとに 1 枚に合成)、PLC (SiO、Modbus TCP、SLMP。入力と出力の働きは画面で割り当て)、AI の判定、結果の保存 (この PC、MySQL)
- **エンジニアモード**: 設定・品番・キャリブレーションの画面をパスワードで守ります (設定 → ロック。最初はパスワードなし)。検査と日常点検は、ロック中もそのまま使えます
- **カメラの画質合わせ**: 同じ白い部分を使って、すべてのカメラの色と明るさをそろえます (設定 → 画質)
- **PC の間の共有**: 公開した AI モデルを各 PC が自動で受け取り、検査画像を 1 台の PC に集めます (設定 → モデル更新 / 画像の共有)
- **AI アシスタント「あい-ちゃん」**: 使い方や NG の理由を、文字や声で答えます。許可すると操作も頼めます (最初はオフ)
- **MCP サーバー**: AI エージェントから使うための入口 (最初はオフ)

> 今の状態と次の作業: [docs/STATUS.md](docs/STATUS.md)

## 画面

| 検査 | ダッシュボード |
|---|---|
| ![検査](docs/pictures/ja/w-inspection.jpg) | ![ダッシュボード](docs/pictures/ja/w-dashboard.jpg) |

| 検査ビルダー | カメラの台数とカメラ構成 |
|---|---|
| ![検査ビルダー](frontend/public/manual/ja/e-layouts.jpg) | ![カメラの台数とカメラ構成](frontend/public/manual/ja/e-camera-sets.jpg) |

| カメラの画質合わせ | PLC の入力と出力 |
|---|---|
| ![カメラの画質合わせ](frontend/public/manual/ja/e-settings-image.jpg) | ![PLC の入力と出力](frontend/public/manual/ja/e-settings-plc.jpg) |

## 必要なもの (Windows 10 / 11)

- NVIDIA のグラフィックボード (AI の判定に使います) と新しいドライバー
- **Microsoft Visual C++ ランタイム** 14.40 以上 ([ダウンロード](https://aka.ms/vs/17/release/vc_redist.x64.exe))。古いとセットアップが知らせます
- Python 3.11 (64 ビット、python.org)。`uv` を入れるときに一度だけ使います。`uv` があれば不要です
- Node.js LTS (画面のビルドに使います)
- Git (インストールと自動更新に使います)
- 実際のカメラを使うとき: The Imaging Source の **IC4 GenTL driver for USB3Vision** (IC Imaging Control 4)

Windows の「ドキュメント」や「デスクトップ」の中ではなく、`C:\AIKENSA` などに入れてください。

## インストール

1. 入れたい場所でコピーを作ります (フォルダーのコピーではなく `git clone`)。

   ```powershell
   git clone -b universal https://github.com/HiroshimaKasei/HKAI_AIKENSA.git C:\AIKENSA
   ```

   `-b universal` を付けないと、カメラ 2 台用の `main` が入ります。

2. **`bat\setup.bat`** をダブルクリックします。最後に `SETUP OK` またはエラーが出ます。ウィンドウは開いたままです。
3. **`bat\create-desktop-shortcut.bat`** をダブルクリックすると、デスクトップに **AIKENSA** のアイコンができます。
4. アイコンで起動し、**セットアップ** の画面の順番に進めます: この PC の名前 → GPU の確認 → カメラ → レンズ校正 → ホモグラフィ → 品番と AI モデル → ロック (パスワード、おすすめ)。カメラの台数 (1〜8、最初は 2) とカメラ構成は、**設定 → カメラ** で決めます。
5. 品番は、ほかの PC で作った **部品パッケージ (.zip)** を **品番・レシピ管理 → エクスポート / インポート** で入れます。

くわしい使い方は、画面の右上の **説明書** にあります (作業者用・エンジニア用)。

## 起動と終了

| `bat\` のファイル | すること |
|---|---|
| `AIKENSA.bat` | 本体と全画面のウィンドウを起動します (デスクトップのアイコンと同じ) |
| `AIKENSA-browser.bat` | 本体を起動し、ブラウザーで開きます |
| `setup.bat` | インストール / 更新 (NVIDIA がない PC では `setup.bat -Torch cpu`) |
| `create-desktop-shortcut.bat` | デスクトップのアイコンを作ります |
| `remove-desktop-shortcut.bat` | そのアイコンを消します |
| `reset-password.bat` | 忘れたエンジニアモードのパスワード (設定 → ロック) を消します |

- 終了は、画面の右上の **終了** を押します。一緒に開く黒いウィンドウは本体なので、閉じると AIKENSA が止まります。
- Windows のログオンで自動的に起動するには:

  ```powershell
  .\scripts\install-autostart.ps1
  ```

  確認だけなら `-WhatIf`、やめるときは `-Uninstall` を付けます。

## 自動更新

起動のたびに、このフォルダーを GitHub の同じブランチ (この版は `universal`) の最新の状態に更新します (`scripts\update.ps1`)。必要なときは、本体と画面も作り直します。

- インターネットがないとき、またはこの PC でファイルを変更したときは、更新せずに今の版で起動します。何も消しません。
- GitHub につながらないときは約 1 分間試してから、オフラインのまま起動します (`.env` の `AIKENSA_UPDATE_WAIT_S`、秒)。検査結果もこの PC に残り、MySQL サーバーにつながると自動で送ります。
- 更新を止めるには、`.env` に `AIKENSA_AUTO_UPDATE=0` と書きます。記録は `data\logs\update.log` です。
- 画像、AI モデル、品番、校正、データベースは `data\` にあり、GitHub には入りません。

## ハードウェアなしで試す

```powershell
.\scripts\run.ps1 -Station dev
```

カメラと PLC をまねる設定で起動します。ブラウザーで http://127.0.0.1:8000 を開きます。

`-Station devcalib` (カメラ 2 台) では校正の練習、`-Station dev8` ではカメラ 8 台・カメラ構成 2 つ、`-Station devrow` ではカメラ 8 台 1 列を試せます。最初に一度だけ、ボードの画像を作ります。

```powershell
backend\.venv\Scripts\python.exe -m aikensa calib synth-scene -s devcalib
```

```powershell
backend\.venv\Scripts\python.exe -m aikensa calib synth-scene -s dev8 --out samples/calib8
backend\.venv\Scripts\python.exe -m aikensa calib synth-scene -s devrow --out samples/calibrow
```

## 開発

```powershell
.\scripts\run.ps1 -Mode dev -Station dev
```

```powershell
.\scripts\check.ps1
```

1 つ目は、変更がすぐ反映される開発用の起動です。2 つ目は、すべてのテストと確認です。

| 文書 (多くは英語) | 内容 |
|---|---|
| [AGENTS.md](AGENTS.md) | 開発者と AI エージェントのためのガイド |
| [docs/STATUS.md](docs/STATUS.md) | 今の状態と次の作業 |
| [docs/DECISIONS.md](docs/DECISIONS.md) | 決めたことと理由 |
| [docs/UNIVERSAL_PLAN.md](docs/UNIVERSAL_PLAN.md) | 汎用版の計画 (カメラ構成、PLC、検査ビルダー、学習) |
| [docs/WORKFLOW_DESIGN.md](docs/WORKFLOW_DESIGN.md) | 品番の追加と設定の流れ |
| [docs/MODEL_UPDATE_PLAN.md](docs/MODEL_UPDATE_PLAN.md) | AI モデルと品番設定の配布 |
| [docs/IMAGE_SHARE.md](docs/IMAGE_SHARE.md) | 検査画像の共有 |
| [docs/RESULTS_SCHEMA.md](docs/RESULTS_SCHEMA.md) | 検査結果と MySQL の形式 |
| [docs/ASSISTANT_PLAN.md](docs/ASSISTANT_PLAN.md) | AI アシスタントと MCP サーバー |
| [docs/LEGACY_NOTES.md](docs/LEGACY_NOTES.md) | 以前のプログラムの動き |
| [PROPOSAL.md](PROPOSAL.md) | 最初の計画 |
