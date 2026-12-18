"""実験の結果のページ。参加状況、アンケート、チャット、記録の状態、自由記述を群ごとに並べる。

アンケートとチャットの集計は、最後まで終えた人（status = done）だけで行う。
ここでは平均と標準偏差を見るだけで、検定はしない（分析は「分析用の CSV」を使って別に行う）。
"""

import pandas as pd
import streamlit as st

from viewer import charts
from viewer.data import STATUS_NAMES, changed_scale_items, load_records, participants_frame, summarize, survey_items


def show_progress(frame):
    """参加状況：人数のタイルと、群 × 今いる段階の人数"""
    done = frame["status"].eq("done")
    total = len(frame)
    cols = st.columns(4)
    cols[0].metric("同意した人", total)
    cols[1].metric("最後まで終えた人", int(done.sum()))
    cols[2].metric("終えていない人", int((~done).sum()), help="途中でやめた人と、いま参加している人")
    cols[3].metric("終えた割合", f"{done.mean():.0%}" if total else "—")

    table = pd.crosstab(frame["群"], frame["段階"]).reindex(columns=list(STATUS_NAMES.values()), fill_value=0)
    table["合計"] = table.sum(axis=1)
    st.caption("群ごとの、いま止まっている段階（「完了」が最後まで終えた人）")
    st.dataframe(table, width="stretch")


def show_scale_items(done):
    """評定の項目：群ごとに1人1点と平均±標準偏差。事前と事後の両方で尋ねた項目は、変化（事後 − 事前）も出す"""
    st.subheader("アンケート（評定）")
    for prefix, item in survey_items("scale"):
        column = f"{prefix}_{item['key']}"
        if column not in done:
            continue
        low, high = item["anchors"]
        label = f"{'事前' if prefix == 'pre' else '事後'}：{item['label']}"
        st.markdown(f"**{label}**")
        st.caption(f"1 = {low} ／ {item['points']} = {high}")
        charts.strip_chart(done, column, "回答", domain=(1, item["points"]))
        with st.expander("数値で見る"):
            st.dataframe(summarize(done, column), width="stretch")

    for item in changed_scale_items():
        pre, post = f"pre_{item['key']}", f"post_{item['key']}"
        if pre not in done or post not in done:
            continue
        column = f"change_{item['key']}"
        done = done.assign(**{column: done[post] - done[pre]})
        span = item["points"] - 1
        st.markdown(f"**変化（事後 − 事前）：{item['label']}**")
        st.caption("0 より右なら、事後のほうが大きい値に答えた")
        charts.strip_chart(done, column, "事後 − 事前", domain=(-span, span), zero_line=True)
        with st.expander("数値で見る"):
            st.dataframe(summarize(done, column), width="stretch")


def show_demographics(done):
    """属性：群ごとの人数の表（少人数なので、グラフにはしない）"""
    st.subheader("属性")
    items = [(prefix, item) for prefix, item in survey_items("choice") if f"{prefix}_{item['key']}" in done]
    for col, (prefix, item) in zip(st.columns(len(items) or 1), items):
        column = f"{prefix}_{item['key']}"
        table = pd.crosstab(done["群"], done[column]).reindex(columns=item["options"], fill_value=0)
        with col:
            st.markdown(f"**{item['label']}**")
            st.dataframe(table.T, width="stretch")


def show_chat(done):
    """チャット：ターン数、時間、応答の待ち時間、発言の長さ"""
    st.subheader("チャット")
    # (列, 名前, 整数か)
    metrics = [
        ("turns", "やりとりの回数", True),
        ("chat_minutes", "チャットにかかった時間（分）", False),
        ("reply_seconds_mean", "応答を待った時間の平均（秒）", False),
        ("user_chars_mean", "1回の発言の平均文字数", False),
    ]
    for column, title, integer in metrics:
        st.markdown(f"**{title}**")
        charts.strip_chart(done, column, title, integer=integer)
    with st.expander("数値で見る"):
        st.dataframe(pd.concat({title: summarize(done, column) for column, title, _ in metrics}, axis=1),
                     width="stretch")


def show_record_health(frame):
    """記録の状態：応答やイラストの失敗、リロードの回数（全参加者）"""
    st.caption("ゴール名を読めなかった応答（群2・群3）、描けなかったイラスト（群3）、リロードして再開した人の数。"
               "多ければプロンプトや接続を見直す")
    health = frame.groupby("群").agg(
        参加者=("id", "count"),
        ターン=("turns", "sum"),
        ゴール名を読めなかった応答=("fallbacks", "sum"),
        描いたイラスト=("illustrations", "sum"),
        描けなかったイラスト=("illustration_errors", "sum"),
        再開した人=("resumed", lambda s: int((s > 0).sum())),
    )
    st.dataframe(health.fillna(0).astype(int), width="stretch")


def show_comments(done):
    """自由記述：群ごとの一覧"""
    st.subheader("自由記述")
    for prefix, item in survey_items("text"):
        column = f"{prefix}_{item['key']}"
        if column not in done:
            continue
        st.markdown(f"**{item['label']}**")
        answers = done.dropna(subset=[column])[["群", column]].rename(columns={column: "回答"})
        if answers.empty:
            st.caption("まだ回答がありません")
        else:
            st.dataframe(answers, hide_index=True, width="stretch")


def render():
    participants, _, turn_stats = load_records()
    st.title("実験の結果")
    frame = participants_frame(participants, turn_stats)
    if frame.empty:
        st.info("まだ参加者がいません。実験のアプリ（app.py）で同意すると、ここに出ます。")
        return

    with st.sidebar:
        show_demo = st.toggle("デモの記録だけを見る", help="負荷テストなどの、本物の参加者ではない記録（is_demo）")
    frame = frame[frame["is_demo"].eq(show_demo)]
    versions = sorted(frame["experiment_version"].unique())
    with st.sidebar:
        chosen = st.multiselect("実施バージョン", versions, default=versions,
                                help="experiment.py の EXPERIMENT_VERSION。途中でアプリを変えたときに分けて見る")
    frame = frame[frame["experiment_version"].isin(chosen)]
    if frame.empty:
        st.info("選んだ条件の参加者がいません")
        return
    done = frame[frame["status"].eq("done")]

    st.header("参加状況")
    show_progress(frame)
    st.download_button(
        "分析用の CSV をダウンロード（参加者1人 = 1行）", frame.to_csv(index=False).encode("utf-8-sig"),
        file_name="participants.csv", mime="text/csv", icon=":material/download:",
        help="匿名 ID・群・段階・各段階の秒数・アンケートの回答・チャットの集計。相談の本文は含まない",
    )

    st.header("結果（最後まで終えた人）")
    if done.empty:
        st.info("最後まで終えた人がまだいません")
    else:
        st.caption("人数：" + "、".join(f"{g} {n}人" for g, n in done["群"].value_counts().sort_index().items())
                   + "。点が1人、縦線が平均、横線が ±標準偏差。点にマウスを乗せると値が出る")
        show_scale_items(done)
        show_demographics(done)
        show_chat(done)
        show_comments(done)

    st.header("記録の状態")
    show_record_health(frame)

