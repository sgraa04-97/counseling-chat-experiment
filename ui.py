"""チャット画面（app.py）と開発者用の閲覧サイト（dev_viewer.py）で使う表示部品"""

import streamlit as st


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
