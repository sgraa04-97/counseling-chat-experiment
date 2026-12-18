"""閲覧サイトのデータ。記録（chat_log.py。Supabase かローカル）を読み、集計に使う表（pandas）にする。

読み込みは st.cache_data で CACHE_SECONDS 秒ためておき、それより古くなったら読み直す（「最新にする」ですぐ読み直せる）。
集計の表は、参加者1人 = 1行（participants_frame）。分析用の CSV もこの表から作る。
"""

import os
from urllib.parse import urlparse

import pandas as pd
import streamlit as st

import chat_log
import survey

CACHE_SECONDS = 60

# 群の名前（experiment.CONDITIONS の name と合わせる。閲覧サイトは LLM の設定なしで動かすため、experiment は読み込まない）
CONDITION_NAMES = {1: "ベースライン", 2: "ナラティブ", 3: "ナラティブ＋イラスト"}
STATUS_NAMES = {"pre": "事前アンケート", "chat": "チャット", "post": "事後アンケート", "done": "完了"}


def condition_label(condition):
    """表やグラフに出す群の名前（例：群3 ナラティブ＋イラスト）"""
    return f"群{condition} {CONDITION_NAMES.get(condition, '')}".strip()


def data_source():
    """今読んでいる記録の場所（サイドバーに出す）"""
    url = os.environ.get("SUPABASE_URL")
    if not url:
        return "ローカル（logs/app/）"
    return f"Supabase（{urlparse(url).hostname.split('.')[0]}）"


@st.cache_data(ttl=CACHE_SECONDS, show_spinner="記録を読んでいます…")
def load_records():
    """(参加者のリスト, 対話の一覧, 全ターンの集計用の項目) を読む"""
    return chat_log.list_participants(), chat_log.list_sessions(), chat_log.list_turn_stats()


@st.cache_data(ttl=CACHE_SECONDS, show_spinner="対話を読んでいます…")
def load_session(session_id):
    return chat_log.load_session(session_id)


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def load_image(session_id, image_file):
    return chat_log.load_image(session_id, image_file)


def reload():
    """ためておいた記録を捨てて、次に読むときに読み直させる"""
    st.cache_data.clear()


def turns_frame(turn_stats):
    """1ターン = 1行。発言は文字数だけにする（本文は集計に使わない）"""
    turns = pd.DataFrame(turn_stats, columns=["session_id", "turn", "reply_seconds", "user", "fallback",
                                              "redrawn", "illustration_error"])
    turns["user_chars"] = turns["user"].str.len()
    return turns.drop(columns="user")


def participants_frame(participants, turn_stats):
    """参加者1人 = 1行の表。アンケートの回答は pre_<項目>・post_<項目> の列に、チャットはターンを集計して入れる"""
    rows = []
    for p in participants:
        durations = p.get("durations") or {}
        row = {
            "id": p["id"],
            "condition": p["condition"],
            "群": condition_label(p["condition"]),
            "status": p["status"],
            "段階": STATUS_NAMES.get(p["status"], p["status"]),
            "started_on": p["started_on"],
            "experiment_version": p["experiment_version"],
            "is_demo": p.get("is_demo", False),
            "chat_session_id": p.get("chat_session_id"),
            "pre_seconds": durations.get("pre"),
            "chat_seconds": durations.get("chat"),
            "post_seconds": durations.get("post"),
            "resumed": durations.get("resumed", 0),
        }
        for prefix, answers in (("pre", p.get("pre_survey")), ("post", p.get("post_survey"))):
            for key, value in (answers or {}).items():
                row[f"{prefix}_{key}"] = value
        rows.append(row)
    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame

    turns = turns_frame(turn_stats)
    per_session = turns.groupby("session_id").agg(
        turns=("turn", "count"),
        reply_seconds_mean=("reply_seconds", "mean"),
        user_chars_mean=("user_chars", "mean"),
        fallbacks=("fallback", lambda s: int(s.fillna(False).astype(bool).sum())),
        illustrations=("redrawn", lambda s: int(s.fillna(False).astype(bool).sum())),
        illustration_errors=("illustration_error", lambda s: int(s.notna().sum())),
    )
    frame = frame.join(per_session, on="chat_session_id")
    frame["turns"] = frame["turns"].fillna(0).astype(int)
    frame["chat_minutes"] = frame["chat_seconds"] / 60
    return frame.sort_values(["condition", "started_on", "id"]).reset_index(drop=True)


def survey_items(kind):
    """アンケートの項目を種類ごとに返す。kind は scale・choice・text のどれか"""
    items = [("pre", item) for item in survey.PRE_ITEMS] + [("post", item) for item in survey.POST_ITEMS]
    return [(prefix, item) for prefix, item in items if item["type"] == kind]


def changed_scale_items():
    """事前と事後の両方で尋ねている評定の項目（変化を見られるもの）"""
    pre = {item["key"]: item for item in survey.PRE_ITEMS if item["type"] == "scale"}
    return [item for item in survey.POST_ITEMS if item["type"] == "scale" and item["key"] in pre]


def summarize(frame, column):
    """群ごとの人数・平均・標準偏差（値が無い人は数えない）"""
    summary = frame.dropna(subset=[column]).groupby("群")[column].agg(n="count", 平均="mean", 標準偏差="std")
    return summary.round(2)
