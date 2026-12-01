"""Streamlit のチャット画面。左にチャット、右に振り返りのイラスト（visualizer.py）を出す。

Streamlit は送信ボタンを押すたびに1行目から実行し直すので、会話履歴とイラストは st.session_state に持ち、
毎回そこから画面を描き直す。
対話は1ターンごとに chat_log.py で記録し（ローカルでは logs/app/、Cloud では Supabase）、開発者用の閲覧サイト（dev_viewer.py）で読み返せる。
"""

import time
from concurrent.futures import ThreadPoolExecutor

import streamlit as st
from langchain_core.chat_history import InMemoryChatMessageHistory
from langchain_core.messages import HumanMessage

import agent
import chat_log
import visualizer
from ui import pin_illustration_column, require_password, show_reply

st.set_page_config(page_title="カウンセリングチャット", layout="wide")
# 公開アプリなので、合言葉（Secrets の APP_PASSWORD）を知っている人だけが使えるようにする
require_password("APP_PASSWORD")
pin_illustration_column()
st.title("カウンセリングチャット")

# 初回だけ、このブラウザセッション用の空の会話履歴を用意する
if "history" not in st.session_state:
    st.session_state.history = InMemoryChatMessageHistory()
# 振り返りのイラスト（PNG のバイト列）。まだ無ければ None
if "illustration" not in st.session_state:
    st.session_state.illustration = None
# この対話の記録のセッション ID。最初の発言を送ったときに作る（開いただけの画面は記録しない）
if "log_id" not in st.session_state:
    st.session_state.log_id = None

chat_col, illustration_col = st.columns([3, 2])

# 入力欄は画面の下に固定される
# 送信したら、返事とイラストがそろって記録を書き終える（このスクリプトの実行が終わる）まで入力できなくする。
# 途中で次の発言を送ると Streamlit が実行をやり直し、描いていたイラストとこのターンの記録が失われるため
user_input = st.chat_input("メッセージを入力", submit_mode="disable")
if user_input and st.session_state.log_id is None:
    st.session_state.log_id = chat_log.start_session()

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
                start = time.perf_counter()
                reply = agent.respond(user_input, st.session_state.history)
                reply_seconds = time.perf_counter() - start
            show_reply(reply.method, reply.reason, reply.text)

        # イラストを描いている間は入力欄が使えないので、その理由を返事のすぐ下に出す（描き終わったら消す）
        wait_notice = st.empty()
        if image_future:
            wait_notice.info("振り返りのイラストを描いています。描き終わると、次のメッセージを送れます。",
                             icon=":material/palette:")

# 返事を見せてから、並行して描いていたイラストを受け取って出す
illustration = illustration_error = None
with illustration_col, st.container(key="illustration"):
    st.subheader("振り返りのイラスト")
    if image_future:
        # 今回の発言までの対話ログをもとに生成・更新したもの（新しい情報が無ければ前回の画像のまま）
        # 描けなかったときも、前回の画像のままにして、このターンの記録は残す
        with st.spinner("イラストを描いています…"):
            try:
                illustration = image_future.result()
                st.session_state.illustration = illustration.image
            except Exception as e:
                illustration_error = repr(e)
                print(f"[app] イラストを描けませんでした: {illustration_error}")
                st.error(f"イラストを描けませんでした：{e}")
        wait_notice.empty()
    if st.session_state.illustration:
        st.image(st.session_state.illustration, width="stretch")
    else:
        st.caption(f"{visualizer.ILLUSTRATION_EVERY}回話すごとに、ここにイラストが描かれます")

# 返事とイラストがそろってから、このターンを記録する
if user_input:
    chat_log.append_turn(st.session_state.log_id, user_turn, user_input, reply, reply_seconds,
                         illustration, illustration_error)
