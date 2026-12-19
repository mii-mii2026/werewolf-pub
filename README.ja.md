[English](README.md) | **日本語**

# LLM人狼（10人制）

ローカルの LLM とクラウドの LLM を混ぜた 10 人で、人狼ゲームを自動で1戦まわすスクリプトです。進行役（このスクリプト）が状態を全部管理し、各プレイヤーは「公開ログ＋自分だけが知っている情報」だけを見て発言・行動します。試合の様子は、ブラウザの観戦画面でリアルタイムに見られます。

- `werewolf10.py`：試合を1戦まわす本体
- `live_state.py`：観戦画面用の `live/state.json` を書き出す部品（`werewolf10.py` が使います）
- `live_server.py`、`live/live.html`：観戦画面（小さな HTTP サーバーと、1枚の HTML）
- `characters/`：10人の肖像画（AI 生成画。下の「肖像画について」を参照）

## 概要

- 席は **10**、役職は人狼2・狂人1・占い師1・騎士1・狩人1・霊能者1・村人3です。
- 主なルール
  - 初夜から襲撃があります。騎士の守護も初夜からで、同じ相手を2晩続けて守ることはできません。
  - 人狼の襲撃は、2人の人狼がそれぞれ独立に提案します（互いの提案は見えません）。一致すればその相手、食い違えばシード付きの抽選でどちらかに決まります。
  - 狩人は、襲撃と処刑のどちらで死んでも、生存者1人を道連れにできます。道連れで死んだ人の役職は公開されません。
  - 霊能者は、その日に処刑された人が人狼だったかどうかを、その夜に自分だけ知ります。
  - 狂人は、占いでも霊能でも「人間」と出ます。
  - 人狼が全滅すれば村人陣営の勝ち、人狼の数がそれ以外の生存者と同数以上になれば人狼側の勝ちです。
  - 議論の発言は1人100文字以内で頼み、ログには最大220文字までを残します。試合は最長8日で打ち切ります。
  - 応答が空だったときは、1回だけ再試行します。投票・襲撃などで名前が読み取れないとき（再試行しても空のときも含む）は、合法な選択肢からシード付きで抽選します。
- 出力：試合ごとに `werewolf10-log-<日時>.md` と `.json` を書きます（公開ログ、GM 記録、呼び出しごとの計測）。

## 必要なもの

- **Python 3**（標準ライブラリだけで動きます。追加のパッケージは要りません）。Python 3.12 で確認しています。それより古い版は未確認です（3.7 以上を想定）。
- **OpenAI 互換の chat/completions API を出す LLM サーバー**と、そこに読み込めるモデル。LM Studio のサーバー機能で使っています。MTP（投機的デコード）の有無はサーバー側の設定で、このスクリプトは関与しません。
- 任意（その席を使う場合だけ）
  - **Claude 席**：Claude Code の CLI（`claude` コマンド）と、そのログイン。`claude -p --model haiku --output-format json` をヘッドレス実行します。料金は Claude Code の契約に従います。
  - **Ember 席**：OpenRouter の API キー。

`claude` が見つからない、または `OPENROUTER_API_KEY` が設定されていないのに、その席を使う配役で起動すると、試合を始める前にエラーで止まります（何も呼び出しません）。

### 既定のキャラクターと担当モデル

| キャラクター | 性格（抜粋） | 既定の担当（表示名） |
|---|---|---|
| レン | 自信家で場を引っ張るリーダー気質 | haiku（Claude 席） |
| アキラ | 冷静で理詰め | Qwen3.6 35B |
| ミサキ | 直感派、明るい | Gemma |
| ケンジ | 寡黙で慎重 | Gemma31B |
| ユイ | 和ませ役 | Gemma |
| ハル | 素直で好奇心旺盛 | Ember（OpenRouter） |
| ソラ | おっとりした楽天家 | haiku（Claude 席） |
| リク | 体育会系で率直 | Qwen3.6 35B |
| ノア | 皮肉屋 | haiku（Claude 席） |
| ゴロウ | まとめ役 | Gemma31B |

既定の配役のまま動かすには、LLM サーバー（3種類のローカルモデル）、Claude CLI、OpenRouter の API キーがすべて要ります。LLM サーバーだけで試すときは、下の「開発モード」を使ってください。

## 環境変数

| 変数 | 既定値 | 内容 |
|---|---|---|
| `WEREWOLF_API_URL` | `http://localhost:1234/v1/chat/completions` | LLM サーバーのエンドポイント。**LM Studio のポート設定に合わせて変えてください**（LM Studio の標準は 1234。作者の環境では 8080 を使っています） |
| `WEREWOLF_MODEL_QWEN36` | `qwen3.6-35b-a3b` | 表示名「Qwen3.6 35B」の席のモデル ID |
| `WEREWOLF_MODEL_GEMMA` | `gemma-4-26b-a4b-it@q4_k_xl` | 表示名「Gemma」の席のモデル ID |
| `WEREWOLF_MODEL_GEMMA31B` | `gemma-4-31b-it-qat` | 表示名「Gemma31B」の席のモデル ID |
| `WEREWOLF_MODEL_27B` | `qwen3.8-27b-uncensored@q4_k_m` | 表示名「27B」のモデル ID（既定の配役では使っていません） |
| `OPENROUTER_API_KEY` | （なし） | Ember 席で使う OpenRouter の API キー。`Authorization: Bearer` ヘッダで送ります |
| `WEREWOLF_EMBER_MODEL` | `meta/muse-ember-1.1:free` | Ember 席の OpenRouter モデル ID |
| `WEREWOLF_CLAUDE_CMD` | `claude` | Claude 席で使う CLI（PATH 上の名前か、フルパス） |
| `WEREWOLF_LOG_DIR` | `.`（カレントフォルダ） | md／json ログの出力先フォルダ（無ければ作ります） |
| `LIVE` | `1` | `0` にすると、観戦画面への書き出し（`live/state.json`）だけを止めます |

モデル ID は、LLM サーバーに表示される名前（LM Studio なら、モデル一覧や `/v1/models` に出る ID）に合わせてください。既定値は作者の環境の例で、あなたの環境ではまず一致しません。

## 動かし方

1. LLM サーバーを起動し、使うモデルを読み込みます。
2. 環境変数を設定します（例は Windows の PowerShell と、macOS／Linux のシェル）。

   ```powershell
   $env:WEREWOLF_API_URL = "http://localhost:1234/v1/chat/completions"
   $env:WEREWOLF_MODEL_QWEN36 = "（LLM サーバーのモデル ID）"
   $env:OPENROUTER_API_KEY = "（OpenRouter の API キー）"
   ```

   ```sh
   export WEREWOLF_API_URL=http://localhost:1234/v1/chat/completions
   export WEREWOLF_MODEL_QWEN36="（LLM サーバーのモデル ID）"
   export OPENROUTER_API_KEY="（OpenRouter の API キー）"
   ```

3. 試合を1戦まわします（Windows では `python3` の代わりに `python` のことがあります）。

   ```
   python3 werewolf10.py [seed] [全席のモデル] [--guest ember:名前] [--random-cast] [--peaceful-night1]
   ```

   - `seed`：乱数のシード（省略すると 42）。役職の割り当て、発言の順番、抽選がこれで決まります。
   - `全席のモデル`（**開発モード**）：指定すると、10席すべてをこのモデル1つで動かします。LLM サーバー1つだけで試すときに使います。`python3 werewolf10.py 42 （モデルID）`
   - `--guest ember:名前`：1席だけ Ember に差し替えます（既存のプレイヤー名を1人だけ）。
   - `--random-cast`：キャラクター（名前と性格）は固定のまま、担当モデルだけを seed で抽選して入れ替えます（開発モードのときは効きません）。
   - `--peaceful-night1`：初夜を平和にします（襲撃・守護なし、占いだけ）。
   - `-h`／`--help`：使い方を表示します。
4. 終わると、md と json のログが出力先に書かれ、標準出力にも md の内容が出ます。

LLM サーバーへは、環境のプロキシ設定を使わずに直接つなぎます。OpenRouter へは、環境のプロキシ設定（`https_proxy` など）に従います。

## キャラクターとモデルの差し替え方

- **担当モデル**：まずは環境変数（`WEREWOLF_MODEL_*`）でモデル ID を変えるのが簡単です。席ごとの割り当てそのものを変えるときは、`werewolf10.py` の `PLAYERS`（各行の2番目）を書き換えます。`"haiku"` は Claude 席、`"ember"` は Ember 席を意味する特別な値で、それ以外は LLM サーバーにそのまま送るモデル ID です。
- **キャラクターの名前と性格**：`PLAYERS` の各行の1番目（名前）と3番目（性格）を書き換えます。性格の文はそのままシステムプロンプトに入ります。名前を変えたら、肖像画の対応表 `PORTRAITS`（名前 → `characters/` の画像ファイル名）も合わせてください。
- **上限トークン数**：モデルごとに `BUDGETS` で、議論（discussion）と行動（action）を別々に決められます（既定はどちらも 4096）。表に無いモデルには 4096 が使われます。Claude 席は CLI に上限を渡す手段が無いので、この値は記録用です。
- **表示名**：観戦画面とログに出るモデル名は `short()` が決めます。新しいモデル ID を足したときは、ここに表示名を足さないと、ID の最後の `/` より後ろの先頭 24 文字が表示されます。

## 観戦画面の使い方

1. 試合と別の端末（ターミナル）で、観戦サーバーを起動します。

   ```
   python3 live_server.py              # http://127.0.0.1:8899/
   python3 live_server.py 9000         # ポートだけ変える
   python3 live_server.py --port 9000 --host 0.0.0.0   # 同じネットワークの他の端末から見る場合
   ```

   `--root`（既定はこのファイルの場所）、`--live-dir`（既定は `<root>/live`）、`--characters`（既定は `<root>/characters`）でフォルダを変えられます。
2. ブラウザで表示された URL を開きます。約1.5秒ごとに `state.json` を読み直して、画面が更新されます。試合を先に始めても、後から始めても構いません。`state.json` が無いあいだは「まだ試合が始まっていません」と表示されます。
3. 画面の見方
   - 左：村人の一覧（肖像画、名前、担当モデル）。死亡した人は灰色になり、名前に † が付きます。いま考えている人は金色の枠で光り、「〇〇が発言を考え中…（経過 N 秒）」が出ます。性格は、肖像画にマウスを乗せると表示されます。
   - 右：時系列のログ（発言の吹き出し、朝の発表、投票、処刑）。
   - **ネタバレ表示**（既定は OFF）：ON にすると、役職と夜の行動（襲撃・守護・占いの選択）と勝者が表示されます。
   - **自動スクロール**（既定は ON）：OFF にすると、新しい発言が来たときに「新しい発言があります ↓」のボタンが出ます。
   - 2つの切り替えの状態は、ブラウザに保存されます。
4. 試合が途中で異常終了した場合は、「試合は途中で終了しました」と表示されます。
5. 肖像画が見つからないときは、名前の頭文字が表示されます。

### 注意：state.json にはネタバレが平文で入っています

ネタバレ表示を OFF にしていても、`live/state.json` には**全員の役職（`roles`）と夜の行動の選択（`night_actions`）がそのまま入っています**。画面で隠しているだけです。`--host 0.0.0.0` で起動すると、同じネットワークの誰でも `http://<このPC>:<ポート>/state.json` を開いて読めます。配信や対戦の観戦に使うときは気をつけてください。

## 肖像画について

`characters/` の 10 点の肖像画（`ren.webp` など）は、**Meta AI で生成・編集した画像**です。各画像には、生成元が埋め込んだ来歴情報（C2PA の署名と、XMP の `DigitalSourceType = trainedAlgorithmicMedia`）がそのまま残っています。C2PA の記録では、6 点が「生成（created）」、`gorou.webp`・`noa.webp`・`riku.webp`・`yui.webp` の 4 点が「元の画像を編集したもの（edited）」です（`yui.webp` は、元画像も Meta AI で生成したものと記録されています）。

肖像画を生成したときにサービスが返した記録（スナップショット ID、画像の URL など）は、このリポジトリには含めていません。

## ライセンス

- コード（`werewolf10.py`、`live_state.py`、`live_server.py`、`live/live.html`）は **Apache License 2.0** です。全文は `LICENSE` にあります。
- 肖像画（`characters/`）は、コードのライセンス（Apache License 2.0）の対象外です。肖像画の権利は **みー** が保持します（© みー）。利用は **個人利用のみ** とし、GitHub 上での閲覧・フォークを除き、再配布・改変・商用利用はできません。
- このリポジトリには LLM のモデル本体は含まれていません。各モデルは、それぞれの提供元のライセンス・利用規約に従ってください。
- Claude は Anthropic の、OpenRouter はその運営者の商標・サービスです。
