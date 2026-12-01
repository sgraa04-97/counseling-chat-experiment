"""チャット画面（app.py）と開発者用の閲覧サイト（dev_viewer.py）で使う表示部品"""

import hmac
import os

import streamlit as st


def require_password(env_name):
    """環境変数 env_name に合言葉が設定されていれば、合っているまで先に進ませない。
    設定されていないとき（ローカル）は何もしない。通ったことはブラウザのセッションごとに覚える"""
    password = os.environ.get(env_name)
    if not password or st.session_state.get("authenticated"):
        return
    with st.form("password"):
        entered = st.text_input("合言葉", type="password")
        submitted = st.form_submit_button("入る")
    if submitted and hmac.compare_digest(entered.encode(), password.encode()):
        st.session_state.authenticated = True
        st.rerun()
    if submitted:
        st.error("合言葉が違います")
    st.stop()


def show_reply(method, reason, text):
    """ゴールと変更の根拠を小さく表示してから、返事を出す"""
    st.caption(f"目指すゴール：{method}" + (f" ／ 変更の根拠：{reason}" if reason else ""))
    st.write(text)


def pin_illustration_column():
    """イラストの列（st.container(key="illustration") を入れた列）を画面に固定する。
    チャットをスクロールしても、イラストが見えたままになる"""
    st.markdown("""<style>
[data-testid="stColumn"]:has(.st-key-illustration) {
  position: sticky; top: 3.75rem; align-self: flex-start;
}
</style>""", unsafe_allow_html=True)
