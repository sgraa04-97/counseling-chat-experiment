#streamlitは送信ボタンを押すたびに１行目から実行される
import streamlit as st
from dialog_v2 import get_response

st.title("カウンセリングチャット")
#サイドバーで見たての方針を選ぶ
from dialog import cbt, dbt, pct, rt

focus_options = {
    "CBT（考え方の歪み）": cbt,
    "DBT（感情のコントロール）": dbt,
    "PCT（自己理解）": pct,
    "RT（問題への対処）": rt,
}
selected_label = st.sidebar.radio("見立ての方針を選んでください", list(focus_options.keys()))
focus = focus_options[selected_label]

# 初回だけ、空の履歴リストを用意する
if "messages" not in st.session_state:
    st.session_state.messages = []

# これまでの履歴をすべて描き直す
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.text(msg["content"])

# 入力を受け取る
user_input = st.chat_input("メッセージを入力")

if user_input:
    # 履歴に追加
    st.session_state.messages.append({"role": "user", "content": user_input})
    # 追加したものを画面にも出す
    with st.chat_message("user"):
        st.text(user_input)

    # AIに返事を作ってもらう
    with st.chat_message("assistant"):
        with st.spinner("考えています…"):
            reply = get_response(user_input, focus)
        st.text(reply)
    # AIの返事も履歴に追加
    st.session_state.messages.append({"role": "assistant", "content": reply})