"""開発者用の閲覧サイト。実験のアプリ（app.py）で記録した対話（SUPABASE_URL があれば Supabase、無ければ logs/app/）を読み返す。話す機能はない。

起動：uv run streamlit run dev_viewer.py --server.port 8502
（実験のアプリは 8501 番。両方を同時に開ける）

サイドバーには、群ごと・段階ごとの参加者の人数を出す（途中でやめた人の偏りを見て、追加募集を決めるため）。
サイドバーで対話を選ぶと、その参加者のアンケートの回答と各段階の秒数、ターンごとに、対話・そのターンで描いたイラスト・
それぞれのプロンプトと出力・かかった秒数を出す。

相談の中身が見えるので、実験期間中はインターネットに公開せず、研究者の PC 上でだけ動かす。
"""

import json

import pandas as pd
import streamlit as st

import chat_log
from ui import require_password

st.set_page_config(page_title="対話の記録（開発者用）", layout="wide")
# 相談の中身が見えるので、合言葉（環境変数 VIEWER_PASSWORD）を書いたときは、知っている人だけが見られるようにする
require_password("VIEWER_PASSWORD")


STATUSES = ["pre", "chat", "post", "done"]


def session_label(session):
    """サイドバーに出す名前（例：2026-12-16 群3（9ターン）a1b2c3）"""
    condition = f" 群{session['condition']}" if session["condition"] else ""
    return f"{session['started_on'] or '日付なし'}{condition}（{session['turns']}ターン）{session['id'][:6]}"


def show_participant_counts():
    """群 × 段階ごとの人数。done が最後まで終えた人"""
    participants = chat_log.list_participants()
    if not participants:
        st.caption("まだ参加者がいません")
        return
    counts = pd.crosstab(pd.Series([p["condition"] for p in participants], name="群"),
                         pd.Series([p["status"] for p in participants], name="段階"))
    st.dataframe(counts.reindex(columns=STATUSES, fill_value=0))


def show_goal(method, reason):
    """群2・群3の応答で目指したゴールと変更の根拠（参加者には見せていない）"""
    if method:
        st.caption(f"目指すゴール：{method}" + (f" ／ 変更の根拠：{reason}" if reason else ""))


def show_prompt(label, text):
    with st.expander(label):
        st.code(text, language="markdown", wrap_lines=True)


def show_config(config):
    """対話を始めたときの構成（群、モデル、システムプロンプトなど）"""
    if "condition" in config:
        st.caption(f"群{config['condition']}（{config['condition_name']}） ／ {config['experiment_version']}")
    st.caption(
        f"開始：{chat_log.session_date(config)} ／ ブランチ：{config['git_branch']} ／ "
        f"コミット：{config['git_commit']}{'（未コミットの変更あり）' if config['git_dirty'] else ''}"
    )
    ill = config.get("illustration")
    st.caption(
        f"応答：{config['model']}（temperature {config['temperature']}） ／ イラスト："
        + (f"{ill['every']}ターンごと、{ill['image_model']}（{ill['image_size']}、{ill['image_quality']}）" if ill else "なし")
    )
    prompt_file = "prompt/system.md" if "methods" in config else "prompt/baseline.md"
    show_prompt(f"応答 LLM のシステムプロンプト（{prompt_file}）", config["system_prompt"])
    if ill:
        show_prompt("イラストの指示文を作る LLM のシステムプロンプト（prompt/visualize_v2.md）", ill["system_prompt"])


def show_participant(participant_id):
    """その対話をした参加者の、アンケートの回答と各段階にかかった秒数"""
    participant = chat_log.get_participant(participant_id)
    if participant is None:
        return
    st.caption(f"段階：{participant['status']} ／ かかった秒数：{participant['durations']}")
    with st.expander("アンケートの回答"):
        st.json({"事前": participant["pre_survey"], "事後": participant["post_survey"]})


def show_dialogue(t):
    """左側：相談者の発言と応答、応答 LLM のプロンプトと出力"""
    with st.chat_message("user"):
        st.write(t["user"])
    with st.chat_message("assistant"):
        show_goal(t["method"], t["reason"])
        st.write(t["reply"])
        if t["fallback"]:
            st.caption("※ ゴール名を読めなかったので既定のゴールにした")
    st.caption(f"応答にかかった時間：{t['reply_seconds']}秒")
    show_prompt("応答 LLM に送ったプロンプト", t["reply_prompt"])
    with st.expander("応答 LLM の出力（補正する前）"):
        st.code(json.dumps(t["reply_output"], ensure_ascii=False, indent=2), language="json", wrap_lines=True)


def show_illustration(session_id, ill):
    """右側：そのターンで取りかかったイラストの結果と、プロンプト・かかった時間"""
    if "error" in ill:
        st.error(f"イラストを描けませんでした：{ill['error']}")
        return
    if ill["redrawn"]:
        st.image(chat_log.load_image(session_id, ill["image_file"]), width="stretch")
        st.caption(
            f"{'前回の絵を描き変えた' if ill['edited'] else '新しく描いた'} ／ "
            f"判断 {ill['plan_seconds']}秒 ＋ 描画 {ill['draw_seconds']}秒"
        )
    else:
        st.caption(f"描き直さないと判断した（前回の絵のまま） ／ 判断 {ill['plan_seconds']}秒")
    show_prompt("指示文を作るためのプロンプト（prompt/visualize_user.md）", ill["plan_prompt"])
    if ill["image_prompt"]:
        show_prompt("画像モデルに渡したプロンプト（指示文＋画風）", ill["image_prompt"])


sessions = chat_log.list_sessions()
with st.sidebar:
    st.header("参加者の人数")
    show_participant_counts()
    st.header("対話の記録")
    if st.button("一覧を更新"):
        st.rerun()
    if not sessions:
        st.info("まだ記録された対話がありません。実験のアプリ（app.py）で話すと、ここに残ります。")
        st.stop()
    session = st.radio("新しい順", sessions, format_func=session_label)

session_id = session["id"]
config, turns = chat_log.load_session(session_id)
st.title(session_label(session))
st.caption(f"記録：{session_id}")
show_config(config)
if config.get("participant_id"):
    show_participant(config["participant_id"])

for t in turns:
    st.divider()
    st.subheader(f"{t['turn']}ターン目")
    # 実験の記録はチャット開始からの秒数だけを持つ（実験前の記録は時刻）
    st.caption(f"開始から {t['elapsed_seconds']}秒" if "elapsed_seconds" in t else t["time"].replace("T", " "))
    dialogue_col, illustration_col = st.columns([3, 2])
    with dialogue_col:
        show_dialogue(t)
    with illustration_col:
        if "illustration" in t:
            show_illustration(session_id, t["illustration"])
