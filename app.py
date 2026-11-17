"""Streamlit のチャット画面。左にチャット、右に振り返りのイラスト（visualizer.py）を出す。

Streamlit は送信ボタンを押すたびに1行目から実行し直すので、会話履歴とイラストは st.session_state に持ち、
毎回そこから画面を描き直す。
"""

from concurrent.futures import ThreadPoolExecutor

import streamlit as st
from langchain_core.chat_history import InMemoryChatMessageHistory
from langchain_core.messages import HumanMessage

import agent
import visualizer


def show_reply(method, reason, text):
    """ゴールと変更の根拠を小さく表示してから、返事を出す"""
    st.caption(f"目指すゴール：{method}" + (f" ／ 変更の根拠：{reason}" if reason else ""))
    st.write(text)


st.set_page_config(layout="wide")
# イラストの列を画面に固定する（チャットをスクロールしてもイラストが見えたままにする）
st.markdown("""<style>
[data-testid="stColumn"]:has(.st-key-illustration) {
  position: sticky; top: 3.75rem; align-self: flex-start;
}
</style>""", unsafe_allow_html=True)
st.title("カウンセリングチャット")

# 初回だけ、このブラウザセッション用の空の会話履歴を用意する
if "history" not in st.session_state:
    st.session_state.history = InMemoryChatMessageHistory()
# 振り返りのイラスト（PNG のバイト列）。まだ無ければ None
if "illustration" not in st.session_state:
    st.session_state.illustration = None

chat_col, illustration_col = st.columns([3, 2])

# 入力欄は画面の下に固定される
user_input = st.chat_input("メッセージを入力")

# 相談者の発言が ILLUSTRATION_EVERY 回目ごと（3, 6, 9…回目）に、送信された時点で
# 返事を待たずにイラストを描き始める（返事づくりと並行して進む）
# respond が履歴を書き換える前に、これまでの履歴＋今回の発言をコピーして渡す
# スレッドの中では API を呼ぶだけで、st.* や st.session_state には触らない
image_future = None
user_turn = sum(msg.type == "human" for msg in st.session_state.history.messages) + 1
if user_input and user_turn % visualizer.ILLUSTRATION_EVERY == 0:
    executor = ThreadPoolExecutor(max_workers=1)
    image_future = executor.submit(
        visualizer.update_illustration,
        [*st.session_state.history.messages, HumanMessage(user_input)],
        st.session_state.illustration,
    )
    # 描き終わったらスレッドを片付ける（描いている途中の処理は止めない）
    executor.shutdown(wait=False)

with chat_col:
    # これまでの履歴をすべて描き直す
    for msg in st.session_state.history.messages:
        if msg.type == "human":
            with st.chat_message("user"):
                st.write(msg.content)
        else:
            with st.chat_message("assistant"):
                show_reply(msg.additional_kwargs["method"], msg.additional_kwargs["reason"], msg.content)

    if user_input:
        # 入力を画面に出す（履歴には respond が記録する）
        with st.chat_message("user"):
            st.write(user_input)

        # AIに返事を作ってもらう
        with st.chat_message("assistant"):
            with st.spinner("考えています…"):
                # 1回の呼び出しで、目指すゴールを決め（2ターン目以降は見直し、変えたときは根拠も出す）返事も作る
                reply = agent.respond(user_input, st.session_state.history)
            show_reply(reply.method, reply.reason, reply.text)

# 返事を見せてから、並行して描いていたイラストを受け取って出す
with illustration_col, st.container(key="illustration"):
    st.subheader("振り返りのイラスト")
    if image_future:
        # 今回の発言までの対話ログをもとに生成・更新したもの（新しい情報が無ければ前回の画像のまま）
        with st.spinner("イラストを描いています…"):
            st.session_state.illustration = image_future.result()
    if st.session_state.illustration:
        st.image(st.session_state.illustration, width="stretch")
    else:
        st.caption(f"{visualizer.ILLUSTRATION_EVERY}回話すごとに、ここにイラストが描かれます")
