"""関係の図を、グラフィックレコーディング風のノート（HTML）にする（app.py から使う）。

上段の左に「自分」、右に「当事者」、中段に「2人の間のこと」の枠を置き、話に出てきたほかの人物の枠は下段に足していく。
それぞれの枠に、相談者の発言を短くまとめた言葉を箇条書きにする。見た目は明るい紙のノートに手描きの枠と似顔絵風のイラスト。
"""

import math
from html import escape

from agent import BETWEEN, SELF

# 枠の種類ごとの色（枠線・見出しタグ, 枠の背景, 髪, 服）
STYLES = {
    "self": ("#E8963A", "#FFF4E3", "#5A3E2B", "#F6B26B"),
    "target": ("#D9667A", "#FFEFF1", "#2F2A33", "#E99AA8"),
    "between": ("#5FA36B", "#EFF8EC", None, None),
    "other": ("#5B8DD6", "#EEF4FF", None, None),
}
# ほかの人物は1人ずつ髪と服の色を変える
OTHER_COLORS = [("#7A5230", "#9DBCE8"), ("#3B3B3B", "#A7D7C5"), ("#B5651D", "#C9B6E4"), ("#4A3B2F", "#F3C98B")]


def _face(hair, shirt, size):
    """丸い顔・髪・目・ほほ・にっこり口の、性別を想定しない似顔絵"""
    line = "#5B4636"
    return f"""<svg class="face" width="{size}" height="{size}" viewBox="0 0 80 80" aria-hidden="true">
  <path d="M16,80 C16,60 64,60 64,80 Z" fill="{shirt}" stroke="{line}" stroke-width="1.6"/>
  <rect x="35" y="50" width="10" height="9" rx="3" fill="#FFE1C8" stroke="{line}" stroke-width="1.4"/>
  <circle cx="40" cy="35" r="18" fill="#FFE6D2" stroke="{line}" stroke-width="1.8"/>
  <path d="M21,36 C19,15 61,13 59,36 C55,27 47,23 41,25 C35,27 26,27 21,36 Z" fill="{hair}" stroke="{line}" stroke-width="1.4"/>
  <ellipse cx="33.5" cy="37" rx="1.9" ry="2.5" fill="{line}"/>
  <ellipse cx="46.5" cy="37" rx="1.9" ry="2.5" fill="{line}"/>
  <circle cx="29" cy="43" r="3.2" fill="#F7A8A8" opacity="0.6"/>
  <circle cx="51" cy="43" r="3.2" fill="#F7A8A8" opacity="0.6"/>
  <path d="M35.5,44.5 Q40,49 44.5,44.5" fill="none" stroke="{line}" stroke-width="1.8" stroke-linecap="round"/>
</svg>"""


def _items(notes, about):
    """about についての言葉を箇条書きにする。まだ無ければ「（まだ）」とうっすら出す"""
    items = [f"<li>{escape(n['text'])}</li>" for n in notes if n["about"] == about]
    return f"<ul>{''.join(items)}</ul>" if items else '<p class="empty">（まだ）</p>'


def _card(kind, tag, body, name="", hair=None, shirt=None, face_size=58):
    """手描き風の枠。name があれば似顔絵と呼び方を添える。ほかの人物は hair・shirt で色を変える"""
    color, bg, default_hair, default_shirt = STYLES[kind]
    who = ""
    if name:
        face = _face(hair or default_hair, shirt or default_shirt, face_size)
        who = f'<div class="who">{face}<span class="name">{escape(name)}</span></div>'
    return f"""<section class="card {kind}" style="--c:{color};--bg:{bg}">
  <div class="tag">{escape(tag)}</div>{who}{body}
</section>"""


def to_html(relation_map):
    notes = relation_map["notes"]
    targets = [p["label"] for p in relation_map["people"] if p["is_target"]]
    others = [p["label"] for p in relation_map["people"] if not p["is_target"]]

    self_card = _card("self", "自分のこと", _items(notes, SELF), SELF)
    if targets:
        target_cards = "".join(_card("target", f"{t}のこと", _items(notes, t), t) for t in targets)
    else:
        target_cards = _card("target", "相手のこと", '<p class="empty">（まだ）</p>')
    pair = f"{SELF} と {'・'.join(targets)} の間のこと" if targets else "2人の間のこと"
    between_card = _card("between", pair, _items(notes, BETWEEN))

    # 話に出てきたほかの人物は、1人ずつ枠を足していく
    other_cards = "".join(
        _card("other", f"{label}のこと", _items(notes, label), label, *OTHER_COLORS[i % len(OTHER_COLORS)], face_size=44)
        for i, label in enumerate(others)
    )
    others_block = f'<div class="others">{other_cards}</div>' if others else ""

    return f"""<!doctype html>
<html><head><meta charset="utf-8">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Zen+Maru+Gothic:wght@500;700&display=swap" rel="stylesheet">
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: transparent; }}
  .paper {{
    font-family: "Zen Maru Gothic", "Hiragino Maru Gothic ProN", "Hiragino Sans", sans-serif;
    color: #4A4038; padding: 28px 16px 18px; border-radius: 14px;
    background-color: #FFFCF4;
    background-image: repeating-linear-gradient(transparent 0 27px, #F1E9DB 27px 28px);
    border: 2px solid #EADFCF;
  }}
  .top {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; align-items: start; }}
  .targets {{ display: flex; flex-direction: column; gap: 24px; }}
  .arrows {{ display: grid; grid-template-columns: 1fr 1fr; text-align: center; font-size: 22px;
             color: #B3A493; line-height: 1; margin: 8px 0 18px; }}
  .card {{
    position: relative; background: var(--bg); border: 2.5px solid var(--c);
    border-radius: 255px 18px 225px 18px / 18px 225px 18px 255px;
    padding: 22px 13px 12px;
  }}
  .card.between {{ width: 82%; margin: 0 auto; border-style: dashed; padding-top: 20px; }}
  .others {{ display: grid; grid-template-columns: 1fr 1fr; gap: 26px 14px; margin-top: 30px; }}
  .card.other .who .name {{ font-size: 14px; }}
  .tag {{
    position: absolute; top: -14px; left: 12px; background: var(--c); color: white;
    font-weight: 700; font-size: 13px; padding: 3px 12px; border-radius: 12px 4px 12px 4px;
    transform: rotate(-2deg); white-space: nowrap; max-width: calc(100% - 16px); overflow: hidden;
    text-overflow: ellipsis; box-shadow: 1px 2px 0 rgba(0,0,0,0.08);
  }}
  .card.between .tag {{ left: 50%; transform: translateX(-50%) rotate(-1.5deg); }}
  .who {{ display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }}
  .who .name {{ font-weight: 700; font-size: 15px; }}
  ul {{ margin: 0; padding: 0; list-style: none; }}
  li {{ position: relative; padding-left: 17px; margin: 3px 0; font-size: 13.5px; line-height: 1.55; }}
  li::before {{ content: "✎"; position: absolute; left: 0; top: 1px; color: var(--c); font-size: 12px; }}
  .empty {{ margin: 2px 0; font-size: 13px; color: #B3A797; }}
</style></head>
<body><div class="paper">
  <div class="top">
    <div>{self_card}</div>
    <div class="targets">{target_cards}</div>
  </div>
  <div class="arrows"><span>↘</span><span>↙</span></div>
  {between_card}
  {others_block}
</div></body></html>"""


def estimate_height(relation_map):
    """components.html に渡す高さの目安（枠の幅から、1行に入る文字数を大まかに見積もって数える）"""
    notes = relation_map["notes"]
    targets = [p["label"] for p in relation_map["people"] if p["is_target"]]
    others = [p["label"] for p in relation_map["people"] if not p["is_target"]]

    def lines(about, per_line=11):
        return sum(math.ceil(len(n["text"]) / per_line) for n in notes if n["about"] == about) or 1

    top = max(lines(SELF), sum(lines(t) + 4 for t in targets) - 4 if targets else 1)
    between = lines(BETWEEN, 20)
    # ほかの人物の枠は2列に並ぶので、2人ずつ高いほうを足す
    rows = [max(lines(o) for o in others[i:i + 2]) + 4 for i in range(0, len(others), 2)]
    return 300 + 24 * (top + between + sum(rows))
