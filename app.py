#streamlitは送信ボタンを押すたびに１行目から実行される
import streamlit as st
import streamlit.components.v1 as components
from langchain_core.chat_history import InMemoryChatMessageHistory

import agent
from relation_view import estimate_height, to_html


def show_reply(method, reason, text):
    # ゴールと変更の根拠を小さく表示してから、返事を出す
    st.caption(f"目指すゴール：{method}" + (f" ／ 変更の根拠：{reason}" if reason else ""))
    st.write(text)


def current_relation_map(history):
    """履歴の最後の応答に残っている図（まだ無ければ空の図）"""
    messages = history.messages
    return (messages[-1].additional_kwargs.get("relation_map") if messages else None) or agent.empty_relation_map()


st.set_page_config(layout="wide")
# 図の列を画面に固定する（チャットをスクロールしても図が見えたままにする）
st.markdown("""<style>
[data-testid="stColumn"]:has(.st-key-relation_map) {
  position: sticky; top: 3.75rem; align-self: flex-start;
}
</style>""", unsafe_allow_html=True)
st.title("カウンセリングチャット")

# 初回だけ、このブラウザセッション用の空の会話履歴を用意する（図は履歴の応答に残る）
if "history" not in st.session_state:
    st.session_state.history = InMemoryChatMessageHistory()

chat_col, map_col = st.columns([3, 2])

# 入力欄は画面の下に固定される
user_input = st.chat_input("メッセージを入力")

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
                # 今の図に今回の発言から人物と言葉を足し、その図を踏まえて目指すゴールを決め、返事も作る
                reply = agent.respond(user_input, st.session_state.history)
            show_reply(reply.method, reply.reason, reply.text)

# チャットの処理（図の更新）が済んでから描く
with map_col, st.container(key="relation_map"):
    m = current_relation_map(st.session_state.history)
    components.html(to_html(m), height=estimate_height(m), scrolling=True)
