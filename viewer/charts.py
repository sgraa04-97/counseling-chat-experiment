"""閲覧サイトのグラフ（Altair）。

群の色は、検証済みの既定パレットの先頭3色（青・オレンジ・アクア）を群1〜3に固定で割り当てる。
この3色はどの組み合わせでも色覚の違いを問わず見分けられるが、オレンジとアクアは明るい背景との
コントラストが 3:1 に届かないので、グラフには必ず数値の表を添え、群の名前は軸のラベルにも書く。
ダークテーマでは、同じ色相を暗い背景向けに調整した色を使う。
"""

import altair as alt
import pandas as pd
import streamlit as st

from viewer.data import condition_label

# 群 → (明るい背景の色, 暗い背景の色)
GROUP_COLORS = {1: ("#257de0", "#338ced"), 2: ("#f47230", "#e76624"), 3: ("#00b894", "#00a888")}
# 平均と標準偏差の印、0 の基準線は、文字と同じ色にする（群の色は使わない）
INK = {"light": "#191919", "dark": "#efefef"}
MUTED = {"light": "#9c9c9c", "dark": "#666666"}
ROW_HEIGHT = 56


def _mode():
    theme = getattr(st.context, "theme", None)
    return "dark" if theme is not None and theme.type == "dark" else "light"


def _group_scale(groups):
    """群の名前 → 色。表示する群が減っても、各群の色は変えない（色は群に付いていて、並び順には付いていない）"""
    index = 0 if _mode() == "light" else 1
    conditions = sorted(GROUP_COLORS)
    return alt.Scale(domain=[condition_label(c) for c in conditions],
                     range=[GROUP_COLORS[c][index] for c in conditions])


def _jitter(ids):
    """点が重ならないよう、行ごとに縦方向へずらす量。ID から決めるので、読み直しても位置が変わらない"""
    return ids.map(lambda i: (int(i.replace("-", "")[:8], 16) % 1000) / 1000 * 0.6 - 0.3)


def strip_chart(frame, column, title, domain=None, zero_line=False, integer=False):
    """群ごとに、1人1点の点と、平均（縦線）±標準偏差（横線）を描く。値が無い人は描かない。
    domain は (最小, 最大)。評定のように取りうる範囲が決まっているときに渡す（端の点が切れないよう半目盛り広げる）。
    integer なら、目盛りを整数だけにする"""
    data = frame.dropna(subset=[column])[["id", "群", column]].copy()
    if data.empty:
        st.caption(f"{title}：まだデータがありません")
        return
    data["jitter"] = _jitter(data["id"])
    data["ID"] = data["id"].str[:6]
    groups = sorted(data["群"].unique())
    summary = data.groupby("群")[column].agg(平均="mean", 標準偏差="std", n="count").reset_index()
    summary["標準偏差"] = summary["標準偏差"].fillna(0)
    summary["下"] = summary["平均"] - summary["標準偏差"]
    summary["上"] = summary["平均"] + summary["標準偏差"]

    mode = _mode()
    if domain:
        low, high = domain
        x_scale = alt.Scale(domain=[low - 0.5, high + 0.5], nice=False)
        axis = alt.Axis(values=list(range(low, high + 1)))
    else:
        x_scale = alt.Scale(zero=False, nice=True, padding=16)
        axis = alt.Axis(tickMinStep=1, format="d") if integer else alt.Axis()
    axis.gridColor, axis.gridOpacity, axis.domain = MUTED[mode], 0.3, False
    y = alt.Y("群:N", title=None, sort=groups, axis=alt.Axis(labelLimit=200, ticks=False, domain=False, labelPadding=12))
    x = alt.X(f"{column}:Q", title=title, scale=x_scale, axis=axis)

    points = alt.Chart(data).mark_circle(size=80, opacity=0.75, stroke="white", strokeWidth=1).encode(
        x=x, y=y, yOffset=alt.YOffset("jitter:Q", scale=alt.Scale(domain=[-0.5, 0.5])),
        color=alt.Color("群:N", scale=_group_scale(groups), legend=None),
        tooltip=[alt.Tooltip("群:N"), alt.Tooltip(f"{column}:Q", title=title, format=".1f"), alt.Tooltip("ID:N")],
    )
    spread = alt.Chart(summary).mark_rule(strokeWidth=2, color=INK[mode], opacity=0.6).encode(
        x=alt.X("下:Q", scale=x_scale), x2="上:Q", y=y)
    mean = alt.Chart(summary).mark_tick(thickness=4, size=32, color=INK[mode], opacity=1).encode(
        x=alt.X("平均:Q", scale=x_scale), y=y,
        tooltip=[alt.Tooltip("群:N"), alt.Tooltip("平均:Q", format=".2f"), alt.Tooltip("標準偏差:Q", format=".2f"),
                 alt.Tooltip("n:Q", title="人数")],
    )
    layers = [points, spread, mean]
    if zero_line:
        layers.insert(0, alt.Chart(pd.DataFrame({"zero": [0]})).mark_rule(
            color=MUTED[mode], strokeDash=[4, 4]).encode(x=alt.X("zero:Q", scale=x_scale)))
    chart = alt.layer(*layers).properties(height=ROW_HEIGHT * len(groups)).configure_view(stroke=None)
    st.altair_chart(chart, width="stretch")

