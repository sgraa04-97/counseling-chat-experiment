# ナラティブセラピー型 悩み相談チャットボット

中学生・高校生の悩み相談に応じる対話型チャットボットです。ナラティブセラピーの考え方を基本理念とし、自分の意見や解決策は語らず、「受容の1文 + 問い」で相談者自身の語りを引き出します。対話は15ターンを目安に終え、カウンセリングの入り口として扱います。

- [セットアップ](#セットアップ)
- [使い方](#使い方)
- [仕組み](#仕組み)
- [ファイル構成](#ファイル構成)
- [Streamlit Community Cloud にデプロイする](#streamlit-community-cloud-にデプロイする)
- [プロンプト変更の効果を記録・比較する](#プロンプト変更の効果を記録比較する)
- [ブランチとコミットのルール](#ブランチとコミットのルール)

## セットアップ

Python 3.12 以上と [uv](https://docs.astral.sh/uv/) を使います。

```sh
uv sync
```

`.env` に LiteLLM の接続先を書きます（このファイルは git 管理外です）。

```
LITELLM_BASE_URL=<プロキシの URL>
LITELLM_API_KEY=<API キー>
```

## 使い方

| やりたいこと | コマンド |
|---|---|
| チャット画面を開く（8501 番） | `uv run streamlit run app.py` |
| ターミナルで会話する | `uv run python agent.py` |
| 記録した対話を読み返す（8502 番） | `uv run streamlit run dev_viewer.py --server.port 8502` |
| 評価ケースを流す | `uv run python eval/run.py --label "<変えたこと>"`（[詳しく](#プロンプト変更の効果を記録比較する)） |

### チャット画面

左にチャット、右に[振り返りのイラスト](#振り返りのイラスト)が出ます。イラストの列は画面に固定され、チャットをスクロールしても見えたままです。返答の上には、そのターンの目指すゴールと、変更したときはその根拠が表示されます。

会話履歴はブラウザのセッションごとにメモリ上（`InMemoryChatMessageHistory`）にあり、ページを再読み込みすると新しい対話になります。

### 対話の記録

最初の発言を送った時点で対話の記録を作り、ターンが終わるたびに追記します（`chat_log.py`）。保存先は、ローカルでは下の `logs/app/`、環境変数 `SUPABASE_URL` があるとき（Cloud）は Supabase です（[デプロイ](#streamlit-community-cloud-にデプロイする)）。途中でブラウザを閉じても、そこまでは残ります。ページを開いただけで話さなかったときは記録しません。

```
logs/app/<開始日時>_<コミット>[-dirty]_<ランダム6文字>/
  config.json        … 対話を始めたときの構成（git 情報、モデル、プロンプト全文、イラストの設定）
  turns.jsonl        … 1行 = 1ターン（下の表）
  images/turnNN.png  … そのターンで新しく描いた・描き変えたイラスト
```

| `turns.jsonl` の中身 | |
|---|---|
| 毎ターン | 相談者の発言、応答、ゴール、変更の根拠、既定値に倒れたか、時刻、応答 LLM に送ったプロンプトと出力（補正する前）、応答にかかった秒数 |
| イラストに取りかかったターン | 描き直したか、指示文を作るためのプロンプト、画像モデルに渡したプロンプト、画像ファイル名、判断と描画それぞれにかかった秒数、描けなかったときはそのエラー |

> [!IMPORTANT]
> `logs/app/` には相談の中身が入るので、`.gitignore` に入れて GitHub には上げません。

### 開発者用の閲覧サイト

記録した対話は、チャット画面とは別のサイト（`dev_viewer.py`）で読み返します。相談者が使うチャット画面には出さず、話す機能もありません。チャット画面と同時に開けます。

サイドバーで対話を選ぶと（新しい順。「一覧を更新」で読み直す）、その対話を始めたときの構成（ブランチ、コミット、モデル、システムプロンプト）と、ターンごとに次の内容が出ます。

- 左：相談者の発言と応答、目指すゴールと変更の根拠、応答にかかった秒数、応答 LLM に送ったプロンプトと出力
- 右：そのターンでイラストに取りかかったときは、描いた絵（または「描き直さないと判断した」「描けなかった」）、判断と描画にかかった秒数、指示文を作るためのプロンプト、画像モデルに渡したプロンプト

## 仕組み

LLM は LiteLLM プロキシ経由で、OpenAI 互換の API として呼び出しています。

| 用途 | モデル | 設定場所 |
|---|---|---|
| 応答・イラストの指示文 | `gemini-3.8-flash`（temperature 0） | `agent.py` の `MODEL` |
| イラストの描画 | `gpt-image-2.5-flare`（`1536x1024`） | `visualizer.py` の `IMAGE_MODEL` |
| 評価での相談者役 | `gemini-3.5-flash-lite`（temperature 0.7） | `eval/simulator.py` の `SIM_MODEL` |

### 応答の生成

1回の発話に対して、LangChain の `create_agent` で作ったエージェントを1回だけ呼び出し（`respond`）、ゴールの判断と応答の生成を同時に行います。

| 入力・出力 | 中身 |
|---|---|
| システムプロンプト | `prompt/system.md`。会話を通して固定 |
| 毎ターンのプロンプト | `prompt/user.md`。現在のターン・現在のゴール・これまでの会話を埋め込む |
| 出力 | 構造化出力 `CounselingOutput`（`next_goal` / `goal_change_reason` / `response`） |

**ゴールの判断**：ナラティブセラピーに基づく4つのゴールから1つ選びます。ゴールは毎ターン行う技法ではなく、対話の終わりまでに相談者がたどり着く状態です（例：外在化なら、悩みを自分の外にあるものとして捉え、名前をつけて語れている状態）。

- 外在化 / 再著述 / リメンバリング / 例外探し
- 初回は現在のゴールを「特になし」として選ばせる。2回目以降は今のゴールが正しいかを見直し、変更するときはその根拠も出す
- ゴール名が一覧に無いときは、初回は「外在化」、2回目以降は今のゴールを使う（既定値に倒れた、として記録する）

**応答の生成**：目指すゴールと履歴を踏まえ、ゴールに一歩ずつ近づける応答本文を作ります。

| ターン | 進め方 |
|---|---|
| 1〜12 | 問いかけを中心に進める |
| 13〜14 | 対話を振り返って収束に向かわせる |
| 15〜 | 問いかけをやめて会話を終える |

**履歴の持ち方**：

- LangChain の `InMemoryChatMessageHistory` で会話ごとに持ち、`respond` に渡す（チャット画面では `st.session_state`、評価では1会話ごとに新しく作る）
- 相談者の発言を `HumanMessage`、応答を `AIMessage` として記録し、そのターンの目指すゴール・変更の根拠・既定値に倒れたかを `AIMessage` の `additional_kwargs` に残す
- プロンプトにはチャットメッセージとしてではなく、「0. [user] …」「1. [assistant] …」の番号付きのテキストにして `prompt/user.md` に埋め込む

### 振り返りのイラスト

相談者の発言が3回目ごと（3, 6, 9…回目。`visualizer.py` の `ILLUSTRATION_EVERY`）に、相談者の考え・感情・対人関係・気づき・今後の方向性を、グラフィックファシリテーション風の横長の1枚絵にします（`visualizer.py`）。

- 発言を送った時点で、応答を待たずに応答づくりと並行して描く
- 材料は今回の発言までの対話ログ（今回の応答は含まない）

処理は2回の呼び出しに分けています。画像モデルは Responses API の `model` には指定できず、Gemini からは OpenAI の画像生成ツールを呼べないためです。

1. **判断**（`plan_illustration`）：返答用の LLM に、描き直すか（`update`）と画像の指示文（`image_prompt`）を決めてもらう
   - システムプロンプトは `prompt/visualize_v2.md` をそのまま渡す
   - 対話ログと前回画像の有無は `prompt/visualize_user.md` に埋めて送る。前回画像があれば入力画像として添付する
2. **描画**（`draw`）：描き直すときは、指示文で画像モデルを直接呼ぶ
   - 指示文の後ろには、`prompt/visualize_v2.md` の「## 画風」をいつもそのまま付け足す（更新時の指示文は差分しか書かないため、画風が画像モデルに届かず崩れるのを防ぐ）
   - 前回画像があれば、それを下敷きに編集する（`images.edit`）
   - 描き直さないと判断したときは、前回の画像をそのまま使う

表示中の画像は `st.session_state.illustration` に持ちます。描けなかったときは画面にエラーを出し、前回の画像のままにします。評価（`eval/`）では描きません。

## ファイル構成

**アプリ**

| パス | 内容 |
|---|---|
| `agent.py` | モデルの設定、4つのゴールの focus 文（到達状態の説明）、出力の形（`CounselingOutput`）、ゴールの判断・応答生成の処理（`respond`）。LiteLLM の接続先（`litellm_settings`）、LLM の作成（`make_llm`）、構造化出力で返すエージェントの作成と呼び出し（`create_structured_agent` / `ask_agent`）は `visualizer.py` や `eval/simulator.py` でも使う。直接実行するとターミナルで会話できる |
| `visualizer.py` | 対話ログから振り返りのイラストを生成・更新する（`update_illustration`）。画像と、そのときのプロンプトを `Illustration` で返す |
| `app.py` | Streamlit のチャット画面。`st.session_state` に持つ会話履歴から画面を描き直し、1ターンごとに `chat_log.py` で記録する |
| `chat_log.py` | チャット画面での対話を記録し、読み返すための読み込みもする。保存先はローカルのファイル（`logs/app/`）か Supabase |
| `dev_viewer.py` | 開発者用の閲覧サイト |
| `ui.py` | チャット画面と閲覧サイトで使う表示部品（ゴールの表示、イラストの列の固定、合言葉の入口） |

**プロンプト**

| パス | 内容 |
|---|---|
| `prompt/system.md` | システムプロンプト（基本方針・ゴール一覧・ナラティブセラピー・応答の生成方法・制約条件）。ゴール一覧の `{goal_names}` `{goal_list}` は `agent.py` の `methods` から埋める |
| `prompt/user.md` | 毎ターン送るプロンプト（現在のターン・現在のゴール・これまでの会話と、出力の指示） |
| `prompt/visualize_v2.md` | 振り返りのイラストを描き直すかどうかと、画像の指示文を返答用の LLM に決めてもらうシステムプロンプト |
| `prompt/visualize_user.md` | イラストの指示文を作る LLM に送るプロンプト（対話ログ全体と前回画像の有無） |
| `prompt/archive/` | 今は使っていない、これまでのプロンプト（`memo*.md`、イラスト用の旧版 `visualize.md`）。コードからは読み込まない |

**評価**

| パス | 内容 |
|---|---|
| `eval/cases2.yml` | 評価用の相談ケース（発話の台本、または相談者 LLM の設定）。`run.py` の既定 |
| `eval/cases.yaml` | 以前の相談ケース。`--cases-file eval/cases.yaml` で使える |
| `eval/run.py` | ケースを実際に流し、構成と出力を `logs/` に記録する。実行前に、変わった条件を基準の実行と比べる |
| `eval/simulator.py` | 相談者を演じる LLM。ボットの返答に応じて次の発言を作る |
| `eval/conditions.py` | 実験条件の指紋を作り、2回の実行で変わった条件を数える |
| `eval/compare.py` | 2回分の実行結果を並べた Markdown を作る（1回分だけの表示もできる） |

**記録・その他**

| パス | 内容 |
|---|---|
| `logs/` | 評価の実行ごとの記録（`run.py` が作る） |
| `logs/app/` | チャット画面での対話の記録（`chat_log.py` が作る）。git 管理外 |
| `supabase/schema.sql` | Cloud で記録に使う Supabase のテーブルとバケットを作る SQL |
| `メモ.md` | 対話設計の勉強会メモ |

## Streamlit Community Cloud にデプロイする

同じリポジトリの `main` から、チャット画面と閲覧サイトを別々のアプリとしてデプロイします。Cloud ではファイルに書いた記録が再起動で消え、2つのアプリは互いのファイルを読めないため、記録は Supabase に置きます。

| | チャット画面 | 閲覧サイト |
|---|---|---|
| Main file path | `app.py` | `dev_viewer.py` |
| 公開範囲 | 公開（URL を知っていれば開ける） | 非公開（研究室メンバーをメールで招待） |
| 入口 | 合言葉（`APP_PASSWORD`） | 合言葉（`VIEWER_PASSWORD`） |

### 1. Supabase を用意する

1. プロジェクトを東京リージョン（Northeast Asia (Tokyo)）に作る
2. SQL Editor で [`supabase/schema.sql`](supabase/schema.sql) を実行する（テーブル `chat_sessions` / `chat_turns` と、非公開バケット `chat-images` ができる）
3. Project Settings → API Keys の「Publishable and secret API keys」タブで secret キー（`sb_secret_…`）を作ってコピーし、Project URL（`https://xxxx.supabase.co`）も控える

テーブルは RLS を有効にしてポリシーを作っていないので、publishable キー（旧 `anon` キー）では読めません。secret キー（`sb_secret_…`）はすべてのデータを読み書きできるので、アプリの Secrets 以外には置かないでください。

### 2. アプリを作る

[share.streamlit.io](https://share.streamlit.io) で「Create app」から、このリポジトリ・`main`・Main file path を指定します。Advanced settings で Python 3.12 を選び、Secrets に次を書きます（最上位のキーは環境変数として渡され、`.env` と同じように読まれます）。

チャット画面：

```toml
LITELLM_BASE_URL = "<プロキシの URL>"
LITELLM_API_KEY = "<API キー>"
SUPABASE_URL = "<Project URL>"
SUPABASE_SECRET_KEY = "<secret キー（sb_secret_…）>"
APP_PASSWORD = "<参加者に伝える合言葉>"
```

閲覧サイト（LLM のキーは渡さない）：

```toml
SUPABASE_URL = "<Project URL>"
SUPABASE_SECRET_KEY = "<secret キー（sb_secret_…）>"
VIEWER_PASSWORD = "<研究室内の合言葉>"
```

リポジトリが private なので、アプリは非公開で作られます。チャット画面だけ、Settings → Sharing で公開に切り替えます。閲覧サイトは Sharing で研究室メンバーのメールアドレスを招待します。

### ローカルで Supabase に書いて試す

`.env` に `SUPABASE_URL` と `SUPABASE_SECRET_KEY` を足すと、ローカルでも Supabase に記録し、閲覧サイトも Supabase から読みます。消すと `logs/app/` に戻ります。合言葉（`APP_PASSWORD` / `VIEWER_PASSWORD`）も、書いたときだけ入口に出ます。

### 注意

- `main` に push すると、両方のアプリが自動で更新されます。実験中は `main` へのマージに気をつけてください
- 合言葉が漏れると、誰でも LLM・画像生成の料金を使えます。漏れたら Secrets で変えてください（アプリは自動で再起動します）
- 中高生の相談の中身を外部サービス（Streamlit・Supabase・LLM の提供元）に送ります。研究倫理審査や同意の取り方は、研究室で確認してください
- しばらく使われないアプリはスリープし、次に開いた人は起動を少し待ちます

## プロンプト変更の効果を記録・比較する

システムプロンプトや構成を変えたとき、同じ相談に対して挙動がどう変わったかを記録するための仕組みです。

### 1. 変更をコミットしてから実行する

```sh
git add agent.py prompt
git commit -m "システムプロンプトに収束要件を追加する"
uv run python eval/run.py --label "システムプロンプトに収束要件を追加する" --repeat 3
```

| オプション | 意味 |
|---|---|
| `--label` | この実行で何を変えたかのメモ |
| `--repeat N` | 各ケースを N 回ずつ実行する（LLM の出力は毎回揺れるので 3 回以上がおすすめ） |
| `--case ID` | 指定したケースだけを実行する（複数回指定できる） |
| `--cases-file PATH` | ケースのファイル（省略時は `eval/cases2.yml`） |
| `--baseline logs/<実行>` | 条件を比べる基準の実行（省略時は直近の実行） |
| `--allow-multi` | 変わった条件が2つ以上でも実行する |
| `--allow-dirty` | `agent.py`・`prompt/`・`eval/` に未コミットの変更があっても実行する |

結果は `logs/<日時>_<コミットID>[-dirty]/` に保存されます。

| ファイル | 内容 |
|---|---|
| `config.json` | ラベル、git のコミット、モデルと temperature、プロンプト全文（システムプロンプト・毎ターンのプロンプト・相談者）、ゴールの focus 文、ケース定義、条件の指紋（`fingerprint`）、基準の実行（`baseline`）と変わった条件（`changed`） |
| `git.diff` | `agent.py`・`prompt/`・`eval/` の未コミットの差分（`--allow-dirty` のときのみ） |
| `results.jsonl` | 1行 = 1会話。ターンごとに発話・選ばれたゴール（`method`）・変更の根拠（`reason`）・既定値に倒れたか（`method_fallback`）・応答（`reply`）を記録 |

### 1回の実行で変える条件は1つにする

`run.py` は実行前に、基準の実行と次の「条件」を比べ、変わったものを表示します。2つ以上変わっていたら止まります。変わった条件が0個のときは、同じ条件での再実行（ばらつきの確認）として記録します。

| 条件 | 中身 |
|---|---|
| `system_prompt` / `turn_prompt` | `prompt/system.md` にゴールの一覧を埋めたもの / `prompt/user.md` |
| `method:<ゴール名>` | ゴールごとの focus 文（ゴールごとに1つと数える） |
| `method_set` | ゴールの顔ぶれと並び順 |
| `bot_model` / `bot_temperature` | ボットのモデルと temperature |
| `sim_model` / `sim_temperature` / `sim_prompt` | 相談者 LLM のモデル・temperature・プロンプト |
| `case:<id>` | ケースの定義（両方の実行にあるケースだけ比べる） |
| `code` | `agent.py` と `eval/simulator.py` の、プロンプト以外の処理（コメントや docstring の変更は数えない） |

未コミットの変更があると実行しません。コミットしてから実行すれば「コミット1つ = 実験条件1つ」と対応し、後から `git show <コミットID>:prompt/system.md` で当時のコードを確認できます。

### 2. 結果を読む・比べる

```sh
uv run python eval/compare.py --latest           # 直近2回を比較（1回分しかなければその1回を表示）
uv run python eval/compare.py logs/<A> logs/<B>  # 指定した2回を比較
uv run python eval/compare.py logs/<実行>        # 指定した1回を表示
```

`logs/compare_<A>__<B>.md`（1回分の表示なら `logs/show_<実行>.md`）が作られます。VS Code で開いて `Cmd + Shift + V` を押すと、プレビューで読めます。比較の Markdown には次の内容が入ります。

- A と B で変わった条件（2つ以上なら ⚠️）
- 構成の違い（変わった項目に ⚠️）とシステムプロンプトの diff
- 選ばれたゴールの分布
- 集計：ターン数、返答1つあたりの「？」の数、返答の長さ、相談者が自分で会話を終えた割合（`[終了]` で終われた頃の実行のみ）、隠れた話を引き出せた会話の数
- ケース・ターンごとの返答の横並び（記録係があった頃の実行では、記録を折りたたみで表示）

### 結果を読むときの注意

- temperature はボットが 0、相談者 LLM が 0.7 です。0 でも出力は毎回同じになるとは限らないので、結果を比べるときは `--repeat` で複数回分を見てください。
- 相談者 LLM のケースでは、条件ごとに会話の中身が変わります。ターンごとの横並びより、集計の数字とゴールの分布で比べてください。
- 「隠れた話を引き出せた」は keywords の部分一致なので目安です。

### テストケースを追加する

`eval/cases2.yml` に、既存のブロックをコピーして追記します。`id` はほかのケースと重ならないようにし、インデントにはスペースを使います（タブは使えません）。ケースは2種類あります。

**台本ケース**：相談者の発話を順に並べます。ボットの返答には反応しません。

```yaml
- id: club_activity
  description: 部活での人間関係
  turns:
    - 部活の先輩に怒られてから、練習に行くのが怖い。
    - 先週の試合のあと、みんなの前で言われた。
```

**相談者 LLM のケース**：LLM が相談者を演じ、ボットの問いに答えます（`eval/simulator.py`）。相談者 LLM にはボットの返答だけを渡し、目指すゴールやその根拠は見せません。会話は `max_turns` に達するまで続き、相談者 LLM から会話を終えることはありません。

```yaml
- id: club_activity_sim
  mode: simulated
  description: 部活での人間関係（相談者 LLM）
  persona: 中学2年生。先輩に強く言われると黙ってしまう。
  opening: 部活の先輩に怒られてから、練習に行くのが怖い。   # 最初の発言は固定
  facts:                    # 聞かれたら答えてよい事実
    - 先週の試合のあと、みんなの前で言われた
  hidden:                   # 具体的に聞かれたときだけ話すこと
    - text: 同じ学年の友達が、あとで「気にしなくていいよ」と言ってくれた
      keywords: [友達, 気にしなくていい]   # 相談者の発言にどれかが出たら「引き出せた」と数える
  max_turns: 10             # ボットの返答の最大回数
```

## ブランチとコミットのルール

### ブランチ名

作業ごとに `main` からブランチを切り、`<種類>/<内容>` の形で名前を付けます。内容は英小文字の単語をハイフンでつなぎます。

| 種類 | 対象 | 例 |
|---|---|---|
| `prompt` | `prompt/` のプロンプト・`agent.py` のゴールの focus 文 | `prompt/goal-rewrite` |
| `eval` | 評価ケース（`eval/cases2.yml`）・相談者 LLM・評価スクリプト | `eval/mio-persona` |
| `app` | チャット画面（`app.py`）や処理の流れ（`agent.py`） | `app/history-display` |
| `docs` | README・メモ | `docs/branch-rules` |

作業が終わったら `main` にマージし、ブランチはローカルと GitHub の両方から削除します。

### コミット名

- 日本語で、「何を、どう変えたか」を1文で書きます。文末は「〜する」の形にそろえます。
  - 例：`手法の判断と応答生成を1回の LLM 呼び出しにまとめる`
  - 例：`評価ケースに成績と親のプレッシャーの相談を追加する`
- 1コミットで変える実験条件は1つにします（[1回の実行で変える条件は1つにする](#1回の実行で変える条件は1つにする)）。コミット名がそのまま、その実行で何を変えたかの記録になります。`run.py` の `--label` にも同じ文を使います。
- 実験ログ（`logs/`）は、条件を変えるコミットとは別のコミットにします。
  - 例：`実験ログを追加する`、`cases2.yml での実験ログを追加する`

### GitHub CLI の向き先

このリポジトリには `upstream`（旧リポジトリ `counseling-chat`）のリモートもあるため、`gh` が PR を旧リポジトリに作ろうとすることがあります。最初に一度、向き先を固定してください。

```sh
gh repo set-default sgraa04-97/counseling-chat-v2
```
