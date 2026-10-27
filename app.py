#streamlitは送信ボタンを押すたびに１行目から実行される
import uuid

import streamlit as st
from dialog import choose_method, get_response

st.title("カウンセリングチャット")

# 初回だけ、空の履歴リストを用意する
if "messages" not in st.session_state:
    st.session_state.messages = []

# 初回だけ、このブラウザセッション用のIDを発行する
if "session_id" not in st.session_state:
    st.session_state.session_id = str(uuid.uuid4())

# これまでの履歴をすべて描き直す
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.write(msg["content"])

# 入力を受け取る
user_input = st.chat_input("メッセージを入力")

if user_input:
    # 履歴に追加
    st.session_state.messages.append({"role": "user", "content": user_input})
    # 追加したものを画面にも出す
    with st.chat_message("user"):
        st.write(user_input)

    # AIに返事を作ってもらう
    with st.chat_message("assistant"):
        with st.spinner("考えています…"):
            # 【1回目】目指すべき手法を決める（2ターン目以降は見直し、変えたときは根拠も出す）
            method_name, reason, _ = choose_method(user_input, st.session_state.session_id)
            # 【2回目】同じ system メッセージで、目指すべき手法と履歴を踏まえて返事を作る
            reply = get_response(user_input, method_name, st.session_state.session_id)

        # 手法と変更の根拠を小さく表示
        caption = f"目指すべき手法：{method_name}" + (f" ／ 変更の根拠：{reason}" if reason else "")
        st.caption(caption)
        st.write(reply)

    # AIの返事も履歴に追加（手法名と根拠も残す）
    st.session_state.messages.append(
        {"role": "assistant", "content": f"（{caption}）\n\n{reply}"}
    )