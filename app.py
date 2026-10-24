#streamlitは送信ボタンを押すたびに１行目から実行される
import uuid

import streamlit as st
from dialog import choose_method, get_response, methods, update_record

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
            # 【1段階目】記録係：これまでの会話を記録にまとめる（相談者には見せない）
            record = update_record(user_input, st.session_state.session_id)
            # 【2段階目】方針係：どの手法が適切か選ぶ
            method_name, _ = choose_method(user_input, record, st.session_state.session_id)
            # 選ばれた手法の focus 文を取り出す
            focus = methods[method_name]
            # 【3段階目】発話係：その focus と記録で返事を作る
            reply = get_response(user_input, focus, record, st.session_state.session_id)

        st.caption(f"今回の手法：{method_name}")  # どの手法を選んだかを小さく表示
        st.write(reply)

    # AIの返事も履歴に追加（手法名も残す）
    st.session_state.messages.append(
        {"role": "assistant", "content": f"（{method_name}）\n\n{reply}"}
    )