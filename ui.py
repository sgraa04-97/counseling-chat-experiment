"""実験のアプリ（app.py）と開発者用の閲覧サイト（dev_viewer.py）で使う表示部品"""

import hmac
import os
from pathlib import Path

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


TEXTS_DIR = Path(__file__).parent / "texts"


def keep_line_breaks(text):
    """ファイルで改行したところを、画面でも改行する（Markdown では、ふつうの改行は無視されて行がつながるため）。
    空行は、これまでどおり段落の区切りになる"""
    lines = text.split("\n")
    return "\n".join(line + "  " if line.strip() and i + 1 < len(lines) and lines[i + 1].strip()
                     and not line.startswith("#") else line for i, line in enumerate(lines))


def load_text(file_name, **values):
    """texts/ にある画面の文章（Markdown）を読み、{名前} を values で埋める"""
    text = keep_line_breaks((TEXTS_DIR / file_name).read_text(encoding="utf-8"))
    return text.format(**values) if values else text


def hide_header():
    """画面の上の白い帯（Streamlit のヘッダー。メニューと実行中の表示がある）を消し、上の余白を詰める。
    参加者にはメニューは要らず、スクロールしたときに帯が見出しに重なって見えるため。
    入力欄の英語の案内も消す"""
    st.markdown("""<style>
[data-testid="stHeader"] { display: none; }
[data-testid="stMainBlockContainer"] { padding-top: 2rem; }
/* 入力欄の右下の案内のうち、英語の「Press ⌘+Enter to submit form」だけを消し、文字数（入力に合わせて変わる）は残す。
   案内は span が並んだもので、2つあるときは1つ目が英語、2つ目が文字数（前に「•」が付く） */
[data-testid="InputInstructions"] > span:first-child:not(:last-child) { display: none; }
[data-testid="InputInstructions"] > span::before { content: none !important; }
</style>""", unsafe_allow_html=True)


def widen_page():
    """layout="centered" の画面の横幅（標準は 46rem）を広げる。参加者は PC で答えるので、行の折り返しを減らす。
    事前アンケートの一番長い行（43文字）が、フォームの枠の中で1行に収まる幅にしている"""
    st.markdown("<style>[data-testid='stMainBlockContainer'] { max-width: 52rem; }</style>", unsafe_allow_html=True)


def pin_illustration_column():
    """イラストの列（st.container(key="illustration") を入れた列）を画面に固定する。
    チャットをスクロールしても、イラストが見えたままになる"""
    st.markdown("""<style>
[data-testid="stColumn"]:has(.st-key-illustration) {
  position: sticky; top: 1rem; align-self: flex-start;
}
</style>""", unsafe_allow_html=True)
