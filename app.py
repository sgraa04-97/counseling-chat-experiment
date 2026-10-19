#streamlitは送信ボタンを押すたびに１行目から実行される
import streamlit as st

st.title("カウンセリングチャット")

# 初回だけ、空の履歴リストを用意する
if "messages" not in st.session_state:
    st.session_state.messages = []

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