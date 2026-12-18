-- ユーザ実験の記録（chat_log.py の SupabaseStore）
-- 新しく作った Supabase プロジェクト（本番用・開発用それぞれ。東京リージョン ap-northeast-1）の
-- SQL Editor に貼り付けて、1回だけ実行する。
-- 前の形（jsonb の列にまとめていた形）のテーブルがあるプロジェクトでは、先に drop_tables.sql を実行する。
--
-- 1つの列には1つの情報だけを入れる（jsonb のように、1つの列に複数の項目をまとめない）。
-- 一覧のように個数が決まらないもの（アンケートの回答、ゴールの一覧）は、別のテーブルに1行ずつ入れる。
--
-- 個人情報とチャット履歴を結び付けないため、どのテーブルにも氏名・メールアドレス・学籍番号・IP アドレスを入れない。
-- 時刻も残さず、日付（started_on）と経過秒数だけを残す（created_at のような列も作らない）。

create table if not exists participants (
  id                 uuid primary key,      -- 匿名 ID。同意した時点でアプリがランダムに作る
  condition          int  not null check (condition in (1, 2, 3)),
  status             text not null check (status in ('pre', 'chat', 'post', 'done')),
  chat_session_id    text,                  -- chat_sessions.id（チャットに進んだ時点で入る）
  started_on         date not null,         -- 参加した日付（時刻は残さない）
  experiment_version text not null,         -- どのバージョンのアプリで実施したか（例：exp-1）
  is_demo            boolean not null default false,  -- デモ（負荷テストなど、本物の参加者ではない）か
  pre_seconds        real,                  -- 事前アンケートにかかった秒数
  chat_seconds       real,                  -- チャットにかかった秒数（ターンごとに書き換える）
  post_seconds       real,                  -- 事後アンケートにかかった秒数
  resumed_count      int  not null default 0  -- リロードや開き直しで再開した回数
);

-- アンケートの回答。1行 = 1つの回答。設問は texts/pre_survey.md・post_survey.md の [key]
-- 複数選択の設問は、選んだ選択肢ごとに1行。答えなかった任意の設問は行を作らない
create table if not exists survey_answers (
  participant_id uuid not null references participants (id) on delete cascade,
  phase          text not null check (phase in ('pre', 'post')),  -- 事前か事後か
  question       text not null,             -- 設問の key（例：repair）
  answer         text not null,             -- 回答。5段階は点（"1"〜"5"）、選択は選んだ選択肢、自由記述は本文
  primary key (participant_id, phase, question, answer)
);

create table if not exists chat_sessions (
  id                                 text primary key,  -- 日時を含まないランダムな16文字
  participant_id                     uuid references participants (id) on delete cascade,
  condition                          int  not null,
  condition_name                     text not null,
  started_on                         date not null,
  experiment_version                 text not null,
  is_demo                            boolean not null default false,  -- デモ（負荷テストなど）か
  max_turns                          int  not null,
  git_commit                         text,
  git_branch                         text,
  git_dirty                          boolean,       -- agent.py などに未コミットの変更があったか
  model                              text not null, -- 応答 LLM
  temperature                        real,
  system_prompt                      text not null, -- 応答 LLM のシステムプロンプト全文
  user_prompt_template               text,          -- 群2・群3のユーザープロンプトのひな形（群1では空）
  illustration_every                 int,           -- 以下は群3だけ：何回話すごとにイラストに取りかかるか
  image_model                        text,
  image_size                         text,
  image_quality                      text,
  illustration_system_prompt         text,
  illustration_user_prompt_template  text
);

-- 群2・群3で使ったゴールの一覧。1行 = 1つのゴール
create table if not exists session_methods (
  session_id  text not null references chat_sessions (id) on delete cascade,
  position    int  not null,                -- 一覧の中の順番（0から）
  method      text not null,                -- ゴール名
  description text not null,                -- ゴールの説明
  primary key (session_id, position)
);

-- 1行 = 1ターン
create table if not exists chat_turns (
  session_id                text not null references chat_sessions (id) on delete cascade,
  turn                      int  not null,
  elapsed_seconds           real not null,  -- チャットを始めてから、このターンを終えるまでの秒数
  user_message              text not null,  -- 相談者の発言（メールアドレスと電話番号は伏せ字）
  reply                     text not null,  -- 応答
  method                    text not null,  -- 目指すゴール（群1では空文字）
  reason                    text not null,  -- ゴールを変えた根拠（変えなかったとき・群1では空文字）
  fallback                  boolean not null,  -- ゴール名が一覧に無く既定値にしたか
  reply_seconds             real not null,  -- 応答にかかった秒数
  reply_prompt              text not null,  -- 応答 LLM に送ったプロンプト
  output_next_goal          text,           -- 以下3つは群2・群3の LLM の出力そのまま（補正する前）
  output_goal_change_reason text,
  output_response           text,
  output_content            text,           -- 群1の LLM の出力そのまま
  illustration_redrawn      boolean,        -- 以下はイラストに取りかかったターンだけ：描き直したか
  illustration_edited       boolean,        -- 前回の画像を下敷きに編集したか
  image_file                text,           -- 描き直したときの画像（images/turnNN.png）
  illustration_plan_prompt  text,           -- 指示文を作る LLM に送ったプロンプト
  illustration_image_prompt text,           -- 画像モデルに渡した指示文
  illustration_plan_seconds real,
  illustration_draw_seconds real,
  illustration_error        text,           -- 描けなかったときのエラー
  primary key (session_id, turn)
);

-- is_demo の列が無かったころに作ったテーブルに、列を足す（新しく作ったテーブルでは何もしない）
alter table participants  add column if not exists is_demo boolean not null default false;
alter table chat_sessions add column if not exists is_demo boolean not null default false;

-- 相談の中身が入るので、RLS を有効にしてポリシーは作らない。
-- publishable キー（旧 anon キー）では読み書きできず、secret キー（アプリの Secrets にだけ置く）でだけ扱える
alter table participants    enable row level security;
alter table survey_answers  enable row level security;
alter table chat_sessions   enable row level security;
alter table session_methods enable row level security;
alter table chat_turns      enable row level security;

-- 新しいプロジェクトでは、SQL で作ったテーブルに API の権限が自動では付かないので、
-- secret キーが使う service_role にだけ、アプリが使う操作を許す
-- （参加者の行だけ進み具合を書き換え、アンケートの回答だけ送り直したときに消して入れ直す）
grant select, insert, update on public.participants    to service_role;
grant select, insert, delete on public.survey_answers  to service_role;
grant select, insert         on public.chat_sessions   to service_role;
grant select, insert         on public.session_methods to service_role;
grant select, insert         on public.chat_turns      to service_role;

-- イラストを置く非公開バケット（<セッション ID>/turnNN.png）。群3の参加者のイラストだけが入る
insert into storage.buckets (id, name, public)
values ('chat-images', 'chat-images', false)
on conflict (id) do nothing;
