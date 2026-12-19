"""研究者用の閲覧サイト。実験のアプリ（app.py）の記録（SUPABASE_URL があれば Supabase、無ければ logs/app/）を読み、
実験の結果のダッシュボードと、1人分の対話の記録を見る。話す機能はない。

起動：uv run streamlit run dev_viewer.py --server.port 8502
（実験のアプリは 8501 番。両方を同時に開ける）

- 実験の結果（viewer/results.py）：参加状況、アンケート・チャットの群ごとの集計、記録の状態、自由記述、分析用の CSV
- 対話の記録（viewer/transcripts.py）：ターンごとの発言と応答、イラスト、プロンプトと出力

記録は CACHE_SECONDS 秒ごとに読み直す（サイドバーの「最新にする」ですぐ読み直せる）。
相談の中身が見えるので、実験期間中はインターネットに公開せず、研究者の PC 上でだけ動かす。
"""

import streamlit as st
from dotenv import load_dotenv

# 接続先（SUPABASE_URL など）は .env から読む。読み込みより先に呼ぶ（chat_log が保存先を決めるときに使う）
load_dotenv()

from ui import require_password  # noqa: E402
from viewer import results, transcripts  # noqa: E402
from viewer.data import CACHE_SECONDS, data_source, reload  # noqa: E402

st.set_page_config(page_title="実験の記録（研究者用）", layout="wide")
# 相談の中身が見えるので、合言葉（環境変数 VIEWER_PASSWORD）を書いたときは、知っている人だけが見られるようにする
require_password("VIEWER_PASSWORD")

page = st.navigation([
    st.Page(results.render, title="実験の結果", icon=":material/monitoring:", url_path="results", default=True),
    st.Page(transcripts.render, title="対話の記録", icon=":material/forum:", url_path="transcripts"),
])
with st.sidebar:
    st.caption(f"記録：{data_source()}（{CACHE_SECONDS}秒ごとに読み直す）")
    if st.button("最新にする", icon=":material/refresh:"):
        reload()
page.run()
