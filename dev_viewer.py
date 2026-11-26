"""開発者用の閲覧サイト。チャット画面（app.py）で記録した対話（logs/app/）を読み返す。話す機能はない。

起動：uv run streamlit run dev_viewer.py --server.port 8502
（チャット画面は 8501 番。両方を同時に開ける）

サイドバーで対話を選ぶと、ターンごとに、対話・そのターンで描いたイラスト・それぞれのプロンプトと出力・かかった秒数を出す。
"""

import json
from datetime import datetime

import streamlit as st

import chat_log
from ui import show_reply

st.set_page_config(page_title="対話の記録（開発者用）", layout="wide")


def session_label(session_dir):
    """サイドバーに出す名前（例：11/17 14:02（9ターン））"""
    started = datetime.strptime(session_dir.name[:15], "%Y%m%d-%H%M%S")
    with open(session_dir / "turns.jsonl") as f:
        n_turns = sum(1 for line in f if line.strip())
    return f"{started:%m/%d %H:%M}（{n_turns}ターン）"


def show_prompt(label, text):
    with st.expander(label):
        st.code(text, language="markdown", wrap_lines=True)


def show_config(config):
    """対話を始めたときの構成（モデル、システムプロンプトなど）"""
    ill = config["illustration"]
    st.caption(
        f"開始：{config['started_at'].replace('T', ' ')} ／ ブランチ：{config['git_branch']} ／ "
        f"コミット：{config['git_commit']}{'（未コミットの変更あり）' if config['git_dirty'] else ''}"
    )
    st.caption(
        f"応答：{config['model']}（temperature {config['temperature']}） ／ "
        f"イラスト：{ill['every']}ターンごと、{ill['image_model']}（{ill['image_size']}、{ill['image_quality']}）"
    )
    show_prompt("応答 LLM のシステムプロンプト（prompt/system.md）", config["system_prompt"])
    show_prompt("イラストの指示文を作る LLM のシステムプロンプト（prompt/visualize_v2.md）", ill["system_prompt"])


def show_dialogue(t):
    """左側：相談者の発言と応答、応答 LLM のプロンプトと出力"""
    with st.chat_message("user"):
        st.write(t["user"])
    with st.chat_message("assistant"):
        show_reply(t["method"], t["reason"], t["reply"])
        if t["fallback"]:
            st.caption("※ ゴール名を読めなかったので既定のゴールにした")
    st.caption(f"応答にかかった時間：{t['reply_seconds']}秒")
    show_prompt("応答 LLM に送ったプロンプト（prompt/user.md）", t["reply_prompt"])
    with st.expander("応答 LLM の出力（補正する前）"):
        st.code(json.dumps(t["reply_output"], ensure_ascii=False, indent=2), language="json", wrap_lines=True)


def show_illustration(session_dir, ill):
    """右側：そのターンで取りかかったイラストの結果と、プロンプト・かかった時間"""
    if "error" in ill:
        st.error(f"イラストを描けませんでした：{ill['error']}")
        return
    if ill["redrawn"]:
        st.image(str(session_dir / ill["image_file"]), width="stretch")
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
    st.header("対話の記録")
    if st.button("一覧を更新"):
        st.rerun()
    if not sessions:
        st.info("まだ記録された対話がありません。チャット画面（app.py）で話すと、ここに残ります。")
        st.stop()
    session_dir = st.radio("新しい順", sessions, format_func=session_label)

config, turns = chat_log.load_session(session_dir)
st.title(session_label(session_dir))
st.caption(f"記録：logs/app/{session_dir.name}")
show_config(config)

for t in turns:
    st.divider()
    st.subheader(f"{t['turn']}ターン目")
    st.caption(t["time"].replace("T", " "))
    dialogue_col, illustration_col = st.columns([3, 2])
    with dialogue_col:
        show_dialogue(t)
    with illustration_col:
        if "illustration" in t:
            show_illustration(session_dir, t["illustration"])
