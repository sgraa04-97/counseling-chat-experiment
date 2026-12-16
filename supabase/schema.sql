-- ユーザ実験の記録（chat_log.py の SupabaseStore）
-- 新しく作った Supabase プロジェクト（本番用・開発用それぞれ。東京リージョン ap-northeast-1）の
-- SQL Editor に貼り付けて、1回だけ実行する。
-- 実験前から使っているプロジェクトには、代わりに migrate_to_experiment.sql を実行する。
--
-- 個人情報とチャット履歴を結び付けないため、どのテーブルにも氏名・メールアドレス・学籍番号・IP アドレスを入れない。
-- 時刻も残さず、日付（started_on）と経過秒数だけを残す（created_at のような列も作らない）。

create table if not exists participants (
  id                 uuid primary key,      -- 匿名 ID。同意した時点でアプリがランダムに作る
  condition          int  not null check (condition in (1, 2, 3)),
  status             text not null check (status in ('pre', 'chat', 'post', 'done')),
  pre_survey         jsonb,                 -- 事前アンケートの回答（属性を含む）
  post_survey        jsonb,                 -- 事後アンケートの回答
  chat_session_id    text,                  -- chat_sessions.id（チャットに進んだ時点で入る）
  started_on         date not null,         -- 参加した日付（時刻は残さない）
  durations          jsonb not null default '{}',  -- 各段階にかかった秒数 {"pre", "chat", "post"} と再開した回数 "resumed"
  experiment_version text not null          -- どのバージョンのアプリで実施したか（例：exp-1）
);

create table if not exists chat_sessions (
  id             text primary key,          -- 日時を含まないランダムな16文字
  participant_id uuid references participants (id) on delete cascade,
  condition      int,
  started_on     date,
  config         jsonb not null             -- 対話を始めたときの構成（ローカルの config.json に当たる）
);

create table if not exists chat_turns (
  session_id text not null references chat_sessions (id) on delete cascade,
  turn       int  not null,
  record     jsonb not null,                -- 1ターン分（ローカルの turns.jsonl の1行に当たる）
  primary key (session_id, turn)
);

-- 相談の中身が入るので、RLS を有効にしてポリシーは作らない。
-- publishable キー（旧 anon キー）では読み書きできず、secret キー（アプリの Secrets にだけ置く）でだけ扱える
alter table participants  enable row level security;
alter table chat_sessions enable row level security;
alter table chat_turns    enable row level security;

-- 新しいプロジェクトでは、SQL で作ったテーブルに API の権限が自動では付かないので、
-- secret キーが使う service_role にだけ、アプリが使う操作を許す（参加者の行だけ、進み具合を書き換える）
grant select, insert, update on public.participants  to service_role;
grant select, insert         on public.chat_sessions to service_role;
grant select, insert         on public.chat_turns    to service_role;

-- イラストを置く非公開バケット（<セッション ID>/turnNN.png）。群3の参加者のイラストだけが入る
insert into storage.buckets (id, name, public)
values ('chat-images', 'chat-images', false)
on conflict (id) do nothing;
