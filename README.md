# MIRS2601 Voice LLM

Raspberry Piから音声または文字を送り、Jetsonで音声認識とローカルLLM処理を行い、
返答をRaspberry PiのスピーカーからVOICEVOXで再生するプロジェクトです。

```text
マイク/仮想テキスト
   │ Raspberry Pi: 録音・仮想入力
   │ HTTP over Tailscale/LAN
   ▼
Jetson: 音声認識(音声の場合) → llama.cpp LLM
   │ HTTP JSON response（認識テキスト、返答テキスト）
   ▼
Raspberry Pi: VOICEVOX Web APIで音声合成 → aplayで再生
```

## どの機器が何を担当するか

| 機器 | 担当 | 主なファイル |
|---|---|---|
| Raspberry Pi 4/5 | マイク録音、仮想入力、Jetsonへの送信、返答表示、VOICEVOX再生 | `raspi/` |
| Jetson | WAVの日本語音声認識、ローカルLLM推論、返答テキスト生成 | `jetson/` |

Raspberry Piは録音と再生に専念し、計算量の大きいASRとLLMをJetsonへ集約します。
音声は16 kHz、モノラル、16-bit PCMのWAVを想定しています。
5秒分はWAVヘッダーを除き約160 KBです。

## 通信仕様

現在はHTTPのリクエスト/レスポンス方式です。ストリーミングではなく、
JetsonでASRとLLMが終わった後に一度で返答します。

| 方向 | Endpoint | Content-Type | 内容 |
|---|---|---|---|
| Pi → Jetson | `POST /respond_text` | `application/json` | `{"text":"少し疲れたよ"}` |
| Pi → Jetson | `POST /respond_audio` | `application/octet-stream` | WAVファイルの生バイト列 |
| Jetson → Pi | 上記HTTPレスポンス | `application/json` | `{"status":"ok","asr_text":"認識文","reply":"返答"}` |
| Pi → Jetson | `GET /health` | — | Jetsonゲートウェイの状態 |

既定URLは`http://mirs-agx:18100`です。`mirs-agx`が名前解決できない場合は、
JetsonのLAN/Tailscale IPを`--jetson-url`で指定してください。

## リポジトリ構成

```text
raspi/
  raspi_voice_client.py  HTTP通信、VOICEVOX Web API、ALSA再生
  virtual_raspi.py       仮想テキスト/WAV、仮想Pi HTTP入力
  mic_capture.py         マイク録音とJetson送信
  tests/                 Raspberry Pi側のモックテスト
jetson/
  jetson_gateway.py      HTTP受信、ASR、llama-server連携
  requirements.txt       Jetson側ASR依存
  tests/                 Jetson側のモックテスト
pc/
  web_mic_test.py        PCブラウザー録音テスト用ローカルサーバー
  index.html             スペース長押し録音・Enter送信の画面
  pc_voice_test.py       固定テキストを使ったPC音声テスト
```

## Jetsonへの導入・起動

Jetsonでは既存のllama-server用起動スクリプトを使います。

```bash
cd ~/mirs_voice/jetson
./mirs.sh start
curl -fsS http://127.0.0.1:8080/health
```

このリポジトリをJetsonのホームへコピーした後、ASR依存を入れてゲートウェイを起動します。

```bash
cd ~/mirs2601-voice-llm
python3 -m pip install --user -r jetson/requirements.txt
python3 -m jetson.jetson_gateway --asr-model tiny --host 100.64.96.104 --port 18100
```

初回はASRモデルのダウンロードが必要です。`tiny`は容量を抑えたモデルです。
認識精度を優先する場合は、より多くの空き容量が必要な`small`を指定してください。
テキストだけを試す場合、ASRを読み込まないよう`--asr-model ""`を指定します。

Jetsonのストレージに空きがない場合は、パッケージとモデルをRAM上に置いて一時的に試せます。
再起動すると消えるため、継続利用する場合は通常のインストール方法を使ってください。

```bash
mkdir -p /dev/shm/mirs2601-asr-packages /dev/shm/mirs2601-asr-cache
python3 -m pip install --target=/dev/shm/mirs2601-asr-packages \
  --no-cache-dir -r jetson/requirements.txt
PYTHONPATH=/dev/shm/mirs2601-asr-packages \
HF_HOME=/dev/shm/mirs2601-asr-cache \
  python3 -m jetson.jetson_gateway \
  --asr-model tiny --host 100.64.96.104 --port 18100
```

### 声掛け方針を変更する

Jetsonの返答方針は`jetson/jetson_gateway.py`冒頭の`SYSTEM_PROMPT`で設定します。
疲れやストレスの話が出たときは、セルフチェックを第一候補にせず、まず休憩を勧めます。
軽い疲れや気分転換を望んでいる場合は、ミニゲームを休憩の選択肢として提案します。
セルフチェックは本人が希望した場合や、継続するストレスを振り返りたい場合に任意で案内し、
押しつけたり効果を断定したりしません。返答は読み上げやすいよう
合計60文字以内・最大2文を目安にします。
出力が途中で切れた場合は未完の文を除き、完全文がなければ「短く答えられませんでした。」を返します。
設定を変更したら、Jetsonのゲートウェイを再起動してください。

## Raspberry Piで仮想データを試す

PiまたはUbuntu PCから、仮想テキストをJetsonへ送ります。

```bash
cd ~/mirs2601-voice-llm
python3 -m raspi.virtual_raspi \
  --jetson-url http://mirs-agx:18100 \
  --text "少し疲れたよ"
```

ASRテキストとLLM返答が表示され、VOICEVOX音声がPiの既定スピーカーから再生されます。
音を出さず通信とテキストだけ確認するには`--no-speak`を付けます。

WAVファイルを送る例：

```bash
python3 -m raspi.virtual_raspi \
  --jetson-url http://mirs-agx:18100 \
  --audio-file virtual.wav
```

Piへの仮想入力HTTPサーバーを起動すると、HTML画面からテキストを送信できます。
返答はPiのブラウザーに30秒間表示し、音声合成は行いません。

```bash
python3 -m raspi.virtual_raspi \
  --serve --no-speak \
  --jetson-url http://100.64.96.104:18100 \
  --host 127.0.0.1 --port 18200
```

Piのブラウザーで`http://127.0.0.1:18200`を開きます。別のPCのブラウザーから見る場合は、
`--host 0.0.0.0`で起動し、`http://<PiのIPアドレス>:18200`を開いてください。
同じLAN/Tailscaleなど信頼できるネットワーク内だけで使用します。

コマンドラインからのテストもできます。

```bash
curl -X POST http://127.0.0.1:18200/virtual_text \
  -H 'Content-Type: application/json' \
  -d '{"text":"少し疲れたよ"}'
```

### Windows PCからJetsonとPiのテストサーバーをまとめて起動する

Windows PCにOpenSSH Clientがあり、PCからJetsonとPiへSSH接続できる状態で、
リポジトリのルートからPowerShellで実行します。
PiのTailscale IPは、実行前に環境変数へ設定するか、スクリプト引数で渡してください。

```powershell
$env:MIRS2601_RASPI_HOST = "<PiのTailscale IP>"
powershell.exe -ExecutionPolicy Bypass -File .\scripts\start-test-servers.ps1
```

Jetsonのllama-server（未起動の場合）、Jetsonゲートウェイ、Piのテキスト送信画面サーバーを順に起動します。
すでに応答しているサーバーは重複起動しません。SSH認証は通常どおり求められます。
Jetsonの既定アドレスは現在のTailscale IP `100.64.96.104`です。変わった場合は
`-JetsonHost`と`-RaspberryPiHost`で指定できます。

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start-test-servers.ps1 `
  -JetsonHost 100.64.96.104 -RaspberryPiHost "<PiのTailscale IP>"
```

接続せずに実行内容を確認する場合は`-DryRun`を付けます。

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start-test-servers.ps1 -DryRun
```

起動後、同じTailscaleネットワーク上のブラウザーで
`http://<PiのTailscale IP>:18200/`を開きます。Pi側サーバーは`--no-speak`で起動します。
ログはJetsonの`~/mirs_logs/jetson-gateway-autostart.log`と
Piの`~/mirs_logs/raspi-text-server-autostart.log`、ブラウザーの
`~/mirs_logs/raspi-chromium-autostart.log`に出力されます。
このコマンドはPCから実行したときにサーバーを起動するもので、Jetson/Piの電源投入時に
自動起動するsystemd設定ではありません。JetsonのASR依存パッケージは`/dev/shm`上にあるため、
Jetsonを再起動してそれらが消えた場合は、上記スクリプトが表示する案内に従ってREADMEの
ASR依存セットアップを再実行してください。

テストを終えたら、PowerShellから次のコマンドでJetsonのゲートウェイとllama-server、
Piのテキスト画面サーバーを停止できます。機器の電源は切りません。

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\stop-test-servers.ps1
```

Jetsonのポート18100/8080、Piのポート18200を確認し、想定したプロセスだけにSIGTERMを送ります。
Piのテスト用Chromiumキオスク画面も起動・停止します。Jetsonの別サービス（例：ポート8000）は停止しません。
サーバーを頻繁に使うなら起動したままでも構いませんが、
使わない間はJetsonのGPUメモリを空けるため停止するのがおすすめです。次回は起動コマンドを再実行してください。

## Raspberry Piの実マイク

```bash
sudo apt install -y alsa-utils
arecord -l
python3 -m raspi.mic_capture \
  --jetson-url http://mirs-agx:18100 \
  --device default --duration 5
```

録音後、WAVをJetsonへ送り、ASR/LLMの結果をPiでVOICEVOX再生します。
音声デバイスが`default`でない場合は`arecord -l`で確認して指定します。

## Windows PCからJetsonへ実リクエストする

JetsonとPCが同じTailscale/LAN上にあり、Jetsonでゲートウェイが起動している状態で、
PCスピーカーからLLM応答を再生できます。PowerShellから実行します。

Jetson側（別のSSHターミナル）：

```bash
cd ~/mirs2601-voice-llm
python3 -m jetson.jetson_gateway \
  --asr-model "" --host 100.64.96.104 --port 18100
```

`100.64.96.104`は現在確認したJetsonのTailscale IPです。変わった場合は
`tailscale ip -4`で確認し、`--host`とPC側URLの両方を更新してください。

PC側：

```powershell
cd "C:\path\to\mirs2601-voice-llm"
python -m pc.pc_voice_test
```

既定で「こんにちは。今日は製品検査の業務を行いました。だいぶ疲れたよ～」をJetsonへ送り、
返答を端末表示してからVOICEVOX音声をWindowsスピーカーで再生します。
文章を変える場合は`--text "..."`、JetsonのIPを変える場合は
`--jetson-url http://<JetsonのTailscale IP>:18100`を指定します。

## PCのマイクで録音してJetsonへ送る

Jetson側でASRを有効にしてゲートウェイを起動します。初回はASRモデルのダウンロードが必要です。

```bash
cd ~/mirs2601-voice-llm
python3 -m pip install --user -r jetson/requirements.txt
python3 -m jetson.jetson_gateway \
  --asr-model tiny --host 100.64.96.104 --port 18100
```

Windows PCで録音画面のローカルサーバーを起動します。

```powershell
cd "C:\path\to\mirs2601-voice-llm"
python -m pc.web_mic_test --jetson-url http://100.64.96.104:18100
```

ブラウザーで`http://127.0.0.1:8765`を開き、マイクの使用を許可してください。
録音ボタンをクリックして録音を始め、もう一度クリックして停止します。
Spaceを押している間に話し、Spaceを離して停止する方法も使えます。
停止後に「Jetsonへ送信」ボタンまたはEnterで送信します。Jetsonが音声認識とLLM処理を行い、
認識文と返答を画面に表示した後、VOICEVOX音声をWindows PCのスピーカーで再生します。
画面上部にJetson接続状態とASRの有効/無効が表示されます。ASRの初回利用ではJetsonに
`faster-whisper`とモデルが必要で、モデル取得に空き容量とインターネット接続が必要です。
空き容量が限られる場合は`tiny`を使い、インストール前にJetsonの空き容量を確認してください。

この録音画面はPC上のlocalhostだけで待ち受けます。Jetsonへの通信はTailscale上のHTTPです。

## テスト

リポジトリのルートで実行します。

```bash
python3 -m pip install pytest
python3 -m pytest pc/tests raspi/tests jetson/tests -q
```

現在の自動テストは通信とLLMの呼び出しをモックし、物理マイク、実Pi、
Jetson上のASRモデル、スピーカーそのものはモックテスト対象外です。

## 音声・ネットワーク上の注意

- `/respond_audio`と`/respond_text`は現在HTTPで、認証もありません。
  信頼できるLAN/Tailscale内だけで使用し、ルーターのポートを開放しないでください。
- 音声入力はPiからJetsonへ送られ、Jetson上でASRされます。
- VOICEVOX Web APIを使う場合、**返答テキスト**は外部サービスへ送られます。
  マイク音声そのものはVOICEVOXへ送信されません。
- VOICEVOX Web APIは非公式サービスです。利用規約、レート制限、音声クレジットを確認してください。
- 既存の`~/mirs_voice/jetson/mirs.sh`やLLMモデルはJetson側に別途必要です。

## ライセンス

オリジナルのプロジェクトファイルには同梱の`LICENSE`が適用されます。
第三者ライブラリ、モデル、VOICEVOXサービス等には適用されず、提供元の規約に従います。
