-- 記録のテーブルをすべて消す（開発用）。中の記録も消え、元に戻せない。
-- 前の形（jsonb の列にまとめていた形）のテーブルを作り直すときに、schema.sql の前に1回だけ実行する。
-- 本番の実験を始めた後のプロジェクトでは実行しない。
-- ストレージ（chat-images）の画像は消えないので、要らなければダッシュボードから手で消す。

drop table if exists chat_turns      cascade;
drop table if exists session_methods cascade;
drop table if exists chat_sessions   cascade;
drop table if exists survey_answers  cascade;
drop table if exists participants    cascade;
