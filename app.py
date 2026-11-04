#streamlitは送信ボタンを押すたびに１行目から実行される
import streamlit as st
from langchain_core.chat_history import InMemoryChatMessageHistory

import dialog


def show_reply(method, reason, text):
    # ゴールと変更の根拠を小さく表示してから、返事を出す
    st.caption(f"目指すゴール：{method}" + (f" ／ 変更の根拠：{reason}" if reason else ""))
    st.write(text)


st.title("カウンセリングチャット")

# 初回だけ、このブラウザセッション用の空の会話履歴を用意する
if "history" not in st.session_state:
    st.session_state.history = InMemoryChatMessageHistory()

# これまでの履歴をすべて描き直す
for msg in st.session_state.history.messages:
    if msg.type == "human":
        with st.chat_message("user"):
            st.write(msg.content)
    else:
        with st.chat_message("assistant"):
            show_reply(msg.additional_kwargs["method"], msg.additional_kwargs["reason"], msg.content)

# 入力を受け取る
user_input = st.chat_input("メッセージを入力")

if user_input:
    # 入力を画面に出す（履歴には respond が記録する）
    with st.chat_message("user"):
        st.write(user_input)

    # AIに返事を作ってもらう
    with st.chat_message("assistant"):
        with st.spinner("考えています…"):
            # 1回の呼び出しで、目指すゴールを決め（2ターン目以降は見直し、変えたときは根拠も出す）返事も作る
            reply = dialog.respond(user_input, st.session_state.history)
        show_reply(reply.method, reply.reason, reply.text)
