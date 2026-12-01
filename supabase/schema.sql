-- チャット画面の対話の記録（chat_log.py の SupabaseStore）
-- Supabase の SQL Editor に貼り付けて、1回だけ実行する

create table if not exists chat_sessions (
  id         text primary key,          -- <開始日時>_<コミット>[-dirty]_<ランダム6文字>
  started_at timestamptz not null,
  config     jsonb not null             -- 対話を始めたときの構成（ローカルの config.json に当たる）
);

create table if not exists chat_turns (
  session_id text not null references chat_sessions (id) on delete cascade,
  turn       int  not null,
  record     jsonb not null,            -- 1ターン分（ローカルの turns.jsonl の1行に当たる）
  primary key (session_id, turn)
);

-- 相談の中身が入るので、RLS を有効にしてポリシーは作らない。
-- publishable キー（旧 anon キー）では読み書きできず、secret キー（アプリの Secrets にだけ置く）でだけ扱える
alter table chat_sessions enable row level security;
alter table chat_turns    enable row level security;

-- 新しいプロジェクトでは、SQL で作ったテーブルに API の権限が自動では付かないので、
-- secret キーが使う service_role にだけ、アプリが使う読み取りと追加を許す
grant select, insert on public.chat_sessions to service_role;
grant select, insert on public.chat_turns    to service_role;

-- イラストを置く非公開バケット（<セッション ID>/turnNN.png）
insert into storage.buckets (id, name, public)
values ('chat-images', 'chat-images', false)
on conflict (id) do nothing;
