#streamlitは送信ボタンを押すたびに１行目から実行される
import uuid

import streamlit as st
from dialog import choose_plan, get_response, methods, update_record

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
            # 【1段階目】方針係：会話全体の方針と小ゴールを決め、その手段となる手法を選ぶ
            policy, goal, method_name, _ = choose_plan(user_input, st.session_state.session_id)
            # 【2段階目】記録係：決まった方針を記録しておく（相談者には見せない）
            update_record(user_input, policy, goal, method_name, st.session_state.session_id)
            # 選ばれた手法の focus 文を取り出す
            focus = methods[method_name]
            # 【3段階目】発話係：全体方針と小ゴールと focus で返事を作る
            reply = get_response(user_input, policy, goal, focus, st.session_state.session_id)

        # 方針と手法を小さく表示
        caption = f"全体方針：{policy or '（なし）'} ／ 小ゴール：{goal or '（なし）'} ／ 手法：{method_name}"
        st.caption(caption)
        st.write(reply)

    # AIの返事も履歴に追加（方針と手法名も残す）
    st.session_state.messages.append(
        {"role": "assistant", "content": f"（{caption}）\n\n{reply}"}
    )