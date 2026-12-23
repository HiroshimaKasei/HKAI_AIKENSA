<div align="center">

**日本語** | [English](README.en.md)

<img src="assets/aikensa-logo.svg" alt="AIKENSA" width="96">

# AIKENSA — AI外観検査システム

</div>

> **ブランチ `agc`: AGC 検査機用。** AGC ウインドウシール(トレイ 5 本、PLC と Modbus TCP)の検査機向けのブランチです。
> 画面・メニュー・設定の形は main と同じで、検査の流れと検査の画面は AGC 用です(`docs/AGC_PLAN.md`)。
> **コミット・マージ・プッシュは必ずブランチ `agc` に行います。main には行いません。**

AGC ウインドウシールを、トレイ (5 本) ごとに 1 台のカメラと AI で検査するソフトウェアです。PLC が品番・ロット・
シリアルを送り、検査を指示します。AIKENSA は位置ごとに部品の有無と、シール / テープの端の位置を調べて、
なし / OK / NG を PLC に返します。以前の AGC 用プログラム (`AIKENSA_AGC`) を置き換えます。

![AGC 検査機の検査画面 (シミュレーション)](frontend/public/manual/agc/ja/w-inspection.jpg)

| PLC の指示 | AIKENSA がすること |
|---|---|
| 1 セット検査 | シールの端の位置を検査し、位置ごとの結果を返します |
| 2 テープ検査 | テープの端の位置を検査します。この結果をロットのカウントに入れ、MySQL に送ります |
| 3 再検査 | テープ検査と全く同じ検査です (カウントには入れません) |
| 5 PC 終了 | 設定 → AGC で ON にしたときだけ PC を終了します (最初はオフ) |

- **PLC には必ず答えを返します**: 検査できなかったとき、品番ファイルがないときは全位置 NG です。
- **品番は PLC が選びます**。画面で選ぶ操作と、日常点検はありません。
- **検査と設定の画面** (Web UI): 作業者用とエンジニア用。日本語・英語・インドネシア語
- **本体** (Python): カメラ、Modbus TCP サーバー、AI の判定、結果の保存 (この PC、MySQL)
- **ロック**: 設定や品番の画面はパスワードで守れます。ロック中も検査は続きます

説明書 (PDF): [作業者向け](frontend/public/manual/agc/aikensa-agc-manual-worker-ja.pdf) /
[エンジニア向け](frontend/public/manual/agc/aikensa-agc-manual-engineer-ja.pdf)。同じ内容を画面の右上の **説明書** でも読めます。

> 今の状態と次の作業: [docs/STATUS.md](docs/STATUS.md)

## 必要なもの (Windows 10 / 11)

- NVIDIA のグラフィックボード (AI の判定に使います) と新しいドライバー
- **Microsoft Visual C++ ランタイム** 14.40 以上 ([ダウンロード](https://aka.ms/vs/17/release/vc_redist.x64.exe))。古いとセットアップが知らせます
- Python 3.11 (64 ビット、python.org)。`uv` を入れるときに一度だけ使います。`uv` があれば不要です
- Node.js LTS (画面のビルドに使います)
- Git (インストールと自動更新に使います)
- 実際のカメラを使うとき: The Imaging Source の **IC4 GenTL driver for USB3Vision** (IC Imaging Control 4)

Windows の「ドキュメント」や「デスクトップ」の中ではなく、`C:\AIKENSA` などに入れてください。

## インストール

AGC 検査機の PC では、ブランチ **`agc`** を入れます。自動更新もこのブランチに付いていきます。

1. 旧 AGC のプログラムを終了し、Windows の起動時に自動で立ち上がらないようにします
   (同じカメラと Modbus のポート 502 を使うので、2 つ同時には動きません)。
2. ブランチ `agc` のコピーを作ります (フォルダーのコピーではなく `git clone`)。

   ```powershell
   git clone -b agc https://github.com/HiroshimaKasei/HKAI_AIKENSA.git C:\AIKENSA
   ```

3. **`bat\setup.bat`** をダブルクリックします。最後に `SETUP OK` またはエラーが出ます。ウィンドウは開いたままです。
4. **`bat\create-desktop-shortcut.bat`** をダブルクリックすると、デスクトップに **AIKENSA** のアイコンができます。
5. 管理者の PowerShell で一度だけ、PLC からの接続を許可します (Windows ファイアウォール、TCP 502)。

   ```powershell
   C:\AIKENSA\scripts\agc-firewall.ps1
   ```

6. 旧 AGC の品番と AI モデル (22 個) を取り込みます (`C:\AIKENSA_AGC` は旧 AGC のフォルダーに置き換えます)。旧 AGC のフォルダーは読むだけで、変更しません。
   1 つ目は確認だけ、2 つ目で取り込みます (`--results` を付けるとカウンターも引き継ぎます)。

   ```powershell
   C:\AIKENSA\backend\.venv\Scripts\python.exe -m aikensa agc import-legacy C:\AIKENSA_AGC
   ```

   ```powershell
   C:\AIKENSA\backend\.venv\Scripts\python.exe -m aikensa agc import-legacy C:\AIKENSA_AGC --apply
   ```

7. アイコンで起動します。最初の起動で、この PC は **AGC 検査機** になります。**セットアップ** の画面の順番に進めます:
   この PC の名前 → カメラ (検査カメラ) → PLC → AGC の品番と AI モデル → MySQL → ロック (パスワード)。
   - **設定 → AGC**: PLC の待ち受けアドレス (旧 AGC は 192.168.3.11) とポート 502。
   - **設定 → MySQL**: ログインと接続テスト。テーブルがないときは **設定 → AGC → テーブルを準備**。
   - **カメラの色**: 同じトレイを旧 AGC と **検査** の画面で見比べます。旧 AGC の色の赤と青が入れ替わっていたら、
     AI モデルの設定を変える必要があります (docs/AGC_PLAN.md の D)。
8. Windows のログオンで自動的に起動するには、下の `install-autostart.ps1` を使います。

確認の手順のすべては [docs/AGC_PLAN.md](docs/AGC_PLAN.md) の「D. On the machine」にあります。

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

起動のたびに、このフォルダーを GitHub の最新の状態に更新します (`scripts\update.ps1`)。必要なときは、本体と画面も作り直します。

- インターネットがないとき、またはこの PC でファイルを変更したときは、更新せずに今の版で起動します。何も消しません。
- GitHub につながらないときは約 1 分間試してから、オフラインのまま起動します (`.env` の `AIKENSA_UPDATE_WAIT_S`、秒)。検査結果もこの PC に残り、MySQL サーバーにつながると自動で送ります。
- 更新を止めるには、`.env` に `AIKENSA_AUTO_UPDATE=0` と書きます。記録は `data\logs\update.log` です。
- 画像、AI モデル、品番、校正、データベースは `data\` にあり、GitHub には入りません。

## ハードウェアなしで試す

```powershell
.\scripts\run.ps1 -Station agcdev
```

AGC 検査機を、カメラと PLC をまねる設定で起動します (Modbus は 127.0.0.1:15020)。ブラウザーで http://127.0.0.1:8000 を開き、
**I/O (PLC)** の **仮想 PLC** で品番・ロット・指示を書くと、トレイの検査が動きます。トレイの絵を使うデモは `scripts\agc_manual_scene.py` です (説明書の画像もこれで作ります)。最初に一度、旧 AGC から品番とモデルを取り込みます (`backend\.venv\Scripts\python.exe -m aikensa agc import-legacy <旧 AGC のフォルダー> -s agcdev --apply`)。`-Station dev` は main と同じ 2 カメラの号機です。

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
| [docs/AGC_PLAN.md](docs/AGC_PLAN.md) | AGC 検査機の計画、決めたこと、機械での確認の手順 |
| [docs/AGC_LEGACY_NOTES.md](docs/AGC_LEGACY_NOTES.md) | 以前の AGC 用プログラムの動き |
| [docs/DECISIONS.md](docs/DECISIONS.md) | 決めたことと理由 |
| [docs/WORKFLOW_DESIGN.md](docs/WORKFLOW_DESIGN.md) | 品番の追加と設定の流れ |
| [docs/ASSISTANT_PLAN.md](docs/ASSISTANT_PLAN.md) | AI アシスタントと MCP サーバー |
| [docs/LEGACY_NOTES.md](docs/LEGACY_NOTES.md) | 以前のプログラムの動き |
| [PROPOSAL.md](PROPOSAL.md) | 最初の計画 |
