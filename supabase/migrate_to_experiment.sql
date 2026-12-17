-- 実験前（v2）から使っている Supabase プロジェクトを、実験のアプリで使えるようにする（開発用）
-- SQL Editor に貼り付けて、1回だけ実行する。新しく作ったプロジェクトには schema.sql を使う。
-- これまでの記録は残す（started_at はそのまま残し、日付だけを started_on に写す）。

create table if not exists participants (
  id                 uuid primary key,
  condition          int  not null check (condition in (1, 2, 3)),
  status             text not null check (status in ('pre', 'chat', 'post', 'done')),
  pre_survey         jsonb,
  post_survey        jsonb,
  chat_session_id    text,
  started_on         date not null,
  durations          jsonb not null default '{}',
  experiment_version text not null
);
alter table participants enable row level security;
grant select, insert, update on public.participants to service_role;

alter table chat_sessions add column if not exists participant_id uuid references participants (id) on delete cascade;
alter table chat_sessions add column if not exists condition int;
alter table chat_sessions add column if not exists started_on date;
-- 実験のアプリは時刻を書かないので、空でも入れられるようにする
alter table chat_sessions alter column started_at drop not null;
update chat_sessions set started_on = (started_at at time zone 'Asia/Tokyo')::date
where started_on is null and started_at is not null;
