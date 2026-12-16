# 悩み相談チャットボットのユーザ実験アプリ

ナラティブセラピーの考え方に基づく悩み相談チャットボットを、参加者に使ってもらうためのアプリです。3つの群を1つのアプリで切り替え、説明と同意・事前アンケート・チャット・事後アンケートまでを通して行います。参加者の個人情報とチャット履歴は、システムの中で一度も結び付かない形で保存します（連結不可能匿名化）。

| 群 | 応答 | 振り返りのイラスト |
|---|---|---|
| 1 | ベースライン（`prompt/baseline.md` と会話履歴をそのまま送る） | なし |
| 2 | ナラティブセラピー型（ゴールを判断しながら「受容の1文 + 問い」で語りを引き出す） | なし |
| 3 | ナラティブセラピー型 | あり |

- [セットアップ](#セットアップ)
- [使い方](#使い方)
- [実験の流れ](#実験の流れ)
- [記録](#記録)
- [個人情報を残さないための処理](#個人情報を残さないための処理)
- [応答とイラストの仕組み](#応答とイラストの仕組み)
- [ファイル構成](#ファイル構成)
- [Supabase を用意する](#supabase-を用意する)
- [Streamlit Community Cloud にデプロイする](#streamlit-community-cloud-にデプロイする)
- [ブランチとコミットのルール](#ブランチとコミットのルール)

## セットアップ

Python 3.12 以上と [uv](https://docs.astral.sh/uv/) を使います。

```sh
uv sync
```

`.env` に接続先と実験の設定を書きます（このファイルは git 管理外です）。

```
LITELLM_BASE_URL=<プロキシの URL>
LITELLM_API_KEY=<API キー>
SUPABASE_URL=https://<プロジェクト ID>.supabase.co
SUPABASE_SECRET_KEY=<secret キー（sb_secret_…）>
COMPLETION_CODE=<全員共通の完了コード>
CONFIRMATION_FORM_URL=<参加確認フォームの URL>
```

`SUPABASE_URL` は、ダッシュボードのページの URL（`https://supabase.com/dashboard/project/…`）ではなく、API の URL（`https://<プロジェクト ID>.supabase.co`）です。`SUPABASE_URL` を書かないと、記録はローカルの `logs/app/` に保存されます。

## 使い方

| やりたいこと | コマンド |
|---|---|
| 実験のアプリを開く（8501 番） | `uv run streamlit run app.py` |
| 特定の群で試す | `ASSIGN_CONDITIONS=3 uv run streamlit run app.py` |
| 記録を読み返す（8502 番） | `uv run streamlit run dev_viewer.py --server.port 8502` |
| ターミナルで群2・群3の応答と会話する（記録しない） | `uv run python agent.py` |

### 開発者用の閲覧サイト

記録は、実験のアプリとは別のサイト（`dev_viewer.py`）で読み返します。相談の中身が見えるので、実験期間中はインターネットに公開せず、研究者の PC 上でだけ動かします。環境変数 `VIEWER_PASSWORD` を書くと、合言葉の入口が出ます。

- サイドバーの上：群ごと・段階ごとの参加者の人数（`done` が最後まで終えた人）。途中でやめた人の偏りを見て、追加募集を決めるのに使う
- 対話を選ぶと（新しい日付順。「一覧を更新」で読み直す）：その対話を始めたときの構成（群、コミット、モデル、システムプロンプト）、参加者のアンケートの回答と各段階の秒数、ターンごとに次の内容
  - 左：相談者の発言と応答、目指すゴールと変更の根拠（参加者には見せていない）、応答にかかった秒数、応答 LLM に送ったプロンプトと出力
  - 右：そのターンでイラストに取りかかったときは、描いた絵（または「描き直さないと判断した」「描けなかった」）、判断と描画にかかった秒数、それぞれのプロンプト

## 実験の流れ

参加者は全員同じ URL を開き、次の順に進みます。どの画面を出すかは `participants.status`（`pre` → `chat` → `post` → `done`）で決めます。

1. **説明と同意**（`texts/consent.md`）：同意した時点で匿名 ID を作り、群を割り当て、URL に `?pid=<匿名 ID>` を付ける
2. **事前アンケート**（`survey.py` の `PRE_ITEMS`）：必須の項目にすべて答えるまで進めない
3. **チャット**（`texts/chat_instructions.md`）：`MIN_TURNS` 回やりとりすると「チャットを終える」を押せるようになり、`MAX_TURNS` 回で入力欄が閉じる。群3だけ右にイラストが出る（チャットの列の幅は3群で同じ）
4. **事後アンケート**（`survey.py` の `POST_ITEMS`）
5. **終了**：全員共通の完了コード（`COMPLETION_CODE`）と、参加確認フォームへのリンク（`CONFIRMATION_FORM_URL`）を出す

- どの画面でも、一番下に相談窓口（`texts/support.md`）を出す（3群とも同じ）
- リロードしても、URL の `?pid=` から同じ ID で続きを再開する。チャット中なら、記録から会話履歴と最後のイラストを読み直す
- `status = done` の ID で開き直すと、終了画面だけが出る

### 群の割り当て

同意した時点で、各群の割り当て済みの人数（途中でやめた人も含む）を数え、一番少ない群に入れます（同じ人数ならランダム）。途中でやめた人が出て偏ったときは、環境変数 `ASSIGN_CONDITIONS`（例：`3`、`2,3`）で割り当てる群を絞って追加で募集します。同時に同意した2人が同じ群に入ることはあり得ます。

### 実験の前に決めて書き換えるもの

| 何を | どこで |
|---|---|
| 説明文・教示文・学内の相談窓口（`【要記入】` の箇所） | `texts/` |
| アンケートの項目（属性以外は仮） | `survey.py` |
| ベースラインのプロンプト（空にするとシステムプロンプトなし） | `prompt/baseline.md` |
| チャットの終わり方（`MIN_TURNS` / `MAX_TURNS`） | `experiment.py` |
| 完了コード・参加確認フォームの URL | Secrets / `.env` の `COMPLETION_CODE` / `CONFIRMATION_FORM_URL` |
| 実施バージョン（本番の途中でプロンプトや画面を変えたら上げる） | `experiment.py` の `EXPERIMENT_VERSION` |

## 記録

記録は `chat_log.py` が書きます。保存先は、`SUPABASE_URL` があれば Supabase、無ければローカルの `logs/app/` です。どのテーブルにも氏名・メールアドレス・学籍番号・時刻は入れません。

| 記録 | 作るとき | 中身 |
|---|---|---|
| `participants` | 同意したとき | 匿名 ID、群、段階（`status`）、事前・事後アンケートの回答、チャットの記録の ID、参加した日付、各段階にかかった秒数（`durations`）、実施バージョン |
| `chat_sessions` | 事前アンケートを終えてチャットに進んだとき | 対話を始めたときの構成（群、コミット、モデル、プロンプト全文、群3ではイラストの設定） |
| `chat_turns` | ターンが終わるたび | 1行 = 1ターン（下の表） |
| `chat-images`（ストレージ） | 群3でイラストを描き直したとき | `<セッション ID>/turnNN.png` |

| `chat_turns` の中身 | |
|---|---|
| 毎ターン | 相談者の発言（メールアドレスと電話番号は伏せ字）、応答、ゴール、変更の根拠、既定値に倒れたか（群1では空）、チャット開始からの経過秒数、応答 LLM に送ったプロンプトと出力（補正する前）、応答にかかった秒数 |
| イラストに取りかかったターン | 描き直したか、指示文を作るためのプロンプト、画像モデルに渡したプロンプト、画像ファイル名、判断と描画それぞれにかかった秒数、描けなかったときはそのエラー |

ローカルに保存するときは、次の形になります。`logs/app/` には相談の中身が入るので、`.gitignore` に入れて GitHub には上げません。

```
logs/app/participants/<匿名 ID>.json … participants の1行
logs/app/<セッション ID>/
  config.json        … chat_sessions の config
  turns.jsonl        … chat_turns（1行 = 1ターン）
  images/turnNN.png  … chat-images
```

## 個人情報を残さないための処理

- アプリには氏名・メールアドレス・学籍番号を入力させない。メールアドレスは、終了画面からリンクする別のフォームで完了コードと一緒に集める。完了コードは全員共通にする（1人ずつ違うコードにすると、コードから匿名 ID をたどれてしまう）
- 参加者の発言と自由記述は、メールアドレスと電話番号の形をした文字列を伏せ字にしてから LLM に送り、保存する（`privacy.py`）。実名や学校名は機械的には見分けられないので、画面の注意書きで「書かないでください」と伝える
- 時刻は残さず、日付と経過秒数だけを残す。セッション ID も日時を含まないランダムな16文字。各段階の秒数（`durations`）は、リロードした場合はその前後の空白を数えず、再開した回数を `resumed` に残す
- 相談内容と LLM の出力を `print` しない。例外はすべて `app.py` で捕まえ、ログには種類だけを出す（`log_error`）。Streamlit に例外を渡すと、メッセージとトレースバックがそのままログに出るため（データベースのエラーには保存しようとした行の中身が、応答の検証エラーには LLM の出力が入ることがある）。`app.py` に例外を捕まえない処理を足さないでください
- ターンを記録できなかったときは、そのターンを画面からも消し、参加者に送り直してもらう（画面と記録を食い違わせない）
- 想定外のエラーでも、参加者の画面には一般的なメッセージだけを出す（`.streamlit/config.toml` の `client.showErrorDetails = "none"`）。この設定は画面に出すものを絞るだけで、詳しい内容はログ側に出るので、ログの対策は上の `log_error` で行う

## 応答とイラストの仕組み

LLM は LiteLLM プロキシ経由で、OpenAI 互換の API として呼び出しています。

| 用途 | モデル | 設定場所 |
|---|---|---|
| 応答・イラストの指示文 | `gemini-3.8-flash`（temperature 0） | `agent.py` の `MODEL` |
| イラストの描画 | `gpt-image-2.5-flare`（`1536x1024`） | `visualizer.py` の `IMAGE_MODEL` |

### ベースライン（群1）

`respond_baseline` は、`prompt/baseline.md` をシステムプロンプトにし、会話履歴をそのままチャットメッセージとして送ります。ゴールの判断はせず、返り値は群2・群3と同じ `Reply` の形です（ゴールと根拠は空）。

### ナラティブセラピー型（群2・群3）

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

- LangChain の `InMemoryChatMessageHistory` で持ち、`st.session_state` に置いて応答関数に渡す
- 相談者の発言を `HumanMessage`、応答を `AIMessage` として記録し、そのターンの目指すゴール・変更の根拠・既定値に倒れたかを `AIMessage` の `additional_kwargs` に残す
- プロンプトにはチャットメッセージとしてではなく、「0. [user] …」「1. [assistant] …」の番号付きのテキストにして `prompt/user.md` に埋め込む

### 振り返りのイラスト（群3）

相談者の発言が3回目ごと（3, 6, 9…回目。`visualizer.py` の `ILLUSTRATION_EVERY`）に、相談者の考え・感情・対人関係・気づき・今後の方向性を、グラフィックファシリテーション風の横長の1枚絵にします（`visualizer.py`）。

- 発言を送った時点で、応答を待たずに応答づくりと並行して描く。描いている間は次の発言を送れない
- 材料は今回の発言までの対話ログ（今回の応答は含まない）

処理は2回の呼び出しに分けています。画像モデルは Responses API の `model` には指定できず、Gemini からは OpenAI の画像生成ツールを呼べないためです。

1. **判断**（`plan_illustration`）：返答用の LLM に、描き直すか（`update`）と画像の指示文（`image_prompt`）を決めてもらう
   - システムプロンプトは `prompt/visualize_v2.md` をそのまま渡す
   - 対話ログと前回画像の有無は `prompt/visualize_user.md` に埋めて送る。前回画像があれば入力画像として添付する
2. **描画**（`draw`）：描き直すときは、指示文で画像モデルを直接呼ぶ
   - 指示文の後ろには、`prompt/visualize_v2.md` の「## 画風」をいつもそのまま付け足す（更新時の指示文は差分しか書かないため、画風が画像モデルに届かず崩れるのを防ぐ）
   - 前回画像があれば、それを下敷きに編集する（`images.edit`）
   - 描き直さないと判断したときは、前回の画像をそのまま使う

描けなかったときは画面にエラーを出し、前回の画像のままにします。

## ファイル構成

**アプリ**

| パス | 内容 |
|---|---|
| `app.py` | 実験のアプリ。`participants.status` で同意・事前アンケート・チャット・事後アンケート・終了の画面を切り替える |
| `experiment.py` | 群ごとの設定（応答関数、イラストの有無）、チャットの終わり方、完了コード、群の割り当て、実施バージョン |
| `agent.py` | 応答の生成。ベースライン（`respond_baseline`）とナラティブセラピー型（`respond`）、4つのゴールの focus 文、LiteLLM の接続先と LLM の作成。直接実行するとターミナルで会話できる |
| `visualizer.py` | 対話ログから振り返りのイラストを生成・更新する（`update_illustration`） |
| `survey.py` | 事前・事後アンケートの項目と、フォームでの表示 |
| `privacy.py` | メールアドレスと電話番号を伏せ字にする |
| `chat_log.py` | 参加者と対話を記録し、読み返すための読み込みもする。保存先は Supabase かローカルのファイル（`logs/app/`） |
| `dev_viewer.py` | 開発者用の閲覧サイト |
| `ui.py` | アプリと閲覧サイトで使う表示部品（画面の文章の読み込み、相談窓口、イラストの列の固定、合言葉の入口） |
| `texts/` | 画面に出す文章（同意の説明 `consent.md`、チャットの教示文 `chat_instructions.md`、相談窓口 `support.md`） |
| `.streamlit/config.toml` | Streamlit の設定（エラーの詳細を画面に出さない） |

**プロンプト**

| パス | 内容 |
|---|---|
| `prompt/baseline.md` | 群1のシステムプロンプト。空にするとシステムプロンプトを付けずに呼ぶ |
| `prompt/system.md` | 群2・群3のシステムプロンプト（基本方針・ゴール一覧・ナラティブセラピー・応答の生成方法・制約条件）。ゴール一覧の `{goal_names}` `{goal_list}` は `agent.py` の `methods` から埋める |
| `prompt/user.md` | 群2・群3で毎ターン送るプロンプト（現在のターン・現在のゴール・これまでの会話と、出力の指示） |
| `prompt/visualize_v2.md` | イラストを描き直すかどうかと、画像の指示文を返答用の LLM に決めてもらうシステムプロンプト |
| `prompt/visualize_user.md` | イラストの指示文を作る LLM に送るプロンプト（対話ログ全体と前回画像の有無） |

**Supabase**

| パス | 内容 |
|---|---|
| `supabase/schema.sql` | テーブル（`participants` / `chat_sessions` / `chat_turns`）と非公開バケット（`chat-images`）を作る SQL（新しいプロジェクト用） |
| `supabase/migrate_to_experiment.sql` | 実験前（v2）から使っているプロジェクトを、実験のアプリで使えるようにする SQL |

## Supabase を用意する

試運転のデータが本番に混ざらないよう、プロジェクトは本番用と開発用に分けます。

1. プロジェクトを東京リージョン（Northeast Asia (Tokyo)）に作る。作成時の設定は次のとおりにする
   - Enable Data API：ON（アプリはこの API で読み書きする）
   - Grant API access to new tables automatically：OFF（必要な権限は `schema.sql` で secret キーにだけ付ける）
   - Enable RLS on new tables automatically：ON
2. SQL Editor で [`supabase/schema.sql`](supabase/schema.sql) を実行する。実験前から使っているプロジェクトには、代わりに [`supabase/migrate_to_experiment.sql`](supabase/migrate_to_experiment.sql) を実行する
3. Project Settings → API Keys の「Publishable and secret API keys」タブで secret キー（`sb_secret_…`）を作ってコピーし、Project URL（`https://<プロジェクト ID>.supabase.co`）も控える
4. ダッシュボードにログインできるのは研究者だけにし、二段階認証を設定する

テーブルは RLS を有効にしてポリシーを作っていないので、publishable キー（旧 `anon` キー）では読めません。secret キーはすべてのデータを読み書きできるので、アプリの Secrets と研究者の `.env` 以外には置かないでください。

テストで作った参加者は、`participants` の行を消すと、ひも付いた `chat_sessions` と `chat_turns` も一緒に消えます。ストレージの画像は自動では消えないので、手で消してください。

## Streamlit Community Cloud にデプロイする

実験のアプリ（`app.py`）だけをデプロイします。閲覧サイトはデプロイせず、研究者の PC で動かします。

[share.streamlit.io](https://share.streamlit.io) で「Create app」から、このリポジトリ・`main`・Main file path `app.py` を指定します。Advanced settings で Python 3.12 を選び、Secrets に次を書きます（最上位のキーは環境変数として渡され、`.env` と同じように読まれます）。

```toml
LITELLM_BASE_URL = "<プロキシの URL>"
LITELLM_API_KEY = "<API キー>"
SUPABASE_URL = "https://<プロジェクト ID>.supabase.co"
SUPABASE_SECRET_KEY = "<secret キー（sb_secret_…）>"
COMPLETION_CODE = "<全員共通の完了コード>"
CONFIRMATION_FORM_URL = "<参加確認フォームの URL>"
```

リポジトリが private なので、アプリは非公開で作られます。Settings → Sharing で公開に切り替えます。

### 注意

- `main` に push すると、アプリが自動で更新されます。実験中は `main` へのマージに気をつけてください
- 合言葉の入口が無いので、URL を知っていれば誰でも始められ、LLM・画像生成の料金を使えます。URL は参加者にだけ送ってください
- アプリは国外のサーバで動き、標準出力・エラー出力（`print` や捕まえていない例外）が管理画面のログに残ります。ログの保持期間と運営側がどこまで見られるかは Streamlit（Snowflake）の規約で確認し、倫理審査の書類と同意書に「アプリは国外のサーバで動くが、保存は国内の Supabase だけ」と書いてください
- しばらく使われないアプリはスリープし、次に開いた人は起動を少し待ちます

## ブランチとコミットのルール

### ブランチ名

作業ごとに `main` からブランチを切り、`<種類>/<内容>` の形で名前を付けます。内容は英小文字の単語をハイフンでつなぎます。

| 種類 | 対象 | 例 |
|---|---|---|
| `prompt` | `prompt/` のプロンプト・`agent.py` のゴールの focus 文 | `prompt/goal-rewrite` |
| `app` | アプリの画面や処理の流れ、記録 | `app/history-display` |
| `docs` | README・`texts/` の文章 | `docs/consent-text` |

作業が終わったら `main` にマージし、ブランチはローカルと GitHub の両方から削除します。

### コミット名

日本語で、「何を、どう変えたか」を1文で書きます。文末は「〜する」の形にそろえます。

- 例：`手法の判断と応答生成を1回の LLM 呼び出しにまとめる`
- 例：`チャットの終わり方をターン数で区切るようにする`

本番の実験を始めた後にプロンプトや画面を変えたときは、同じコミットで `experiment.py` の `EXPERIMENT_VERSION` も上げます。
