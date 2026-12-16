"""事前・事後アンケートの項目と、その表示（app.py から使う）。

項目は辞書のリストで書く。
- key      … 回答を保存するときの名前（participants.pre_survey / post_survey の jsonb のキー）
- label    … 画面に出す質問文
- type     … "choice"（選択肢から1つ）、"scale"（1〜N の評定）、"text"（自由記述）
- options  … choice の選択肢
- points / anchors … scale の段階数と、両端の言葉
- required … False なら答えなくても進める（省略時は True）

同じ大学の少人数から個人が特定されないよう、属性は幅を持たせて尋ねる（年齢は2歳刻みなど）。
"""

import streamlit as st

from privacy import mask

# TODO: 属性以外の項目は仮。使う尺度が決まったら差し替える
PRE_ITEMS = [
    {"key": "age", "label": "年齢", "type": "choice",
     "options": ["18〜19歳", "20〜21歳", "22〜23歳", "24歳以上"]},
    {"key": "gender", "label": "性別", "type": "choice",
     "options": ["女性", "男性", "その他", "答えたくない"]},
    {"key": "grade", "label": "学年", "type": "choice",
     "options": ["1年", "2年", "3年", "4年以上", "大学院"]},
    {"key": "worry", "label": "（仮）いま抱えている悩みは、どのくらい気になっていますか", "type": "scale",
     "points": 7, "anchors": ("まったく気にならない", "とても気になる")},
]

POST_ITEMS = [
    {"key": "talk_easily", "label": "（仮）チャットでは、話したいことを話しやすかった", "type": "scale",
     "points": 7, "anchors": ("まったくあてはまらない", "とてもあてはまる")},
    {"key": "organized", "label": "（仮）チャットを通して、悩みについての考えが整理された", "type": "scale",
     "points": 7, "anchors": ("まったくあてはまらない", "とてもあてはまる")},
    {"key": "worry", "label": "（仮）いま抱えている悩みは、どのくらい気になっていますか", "type": "scale",
     "points": 7, "anchors": ("まったく気にならない", "とても気になる")},
    {"key": "comment", "label": "チャットについて感じたことがあれば、自由に書いてください（任意）", "type": "text",
     "required": False},
]


def _ask(item, key):
    """1項目を表示して、今の回答（未回答なら None）を返す"""
    if item["type"] == "choice":
        return st.radio(item["label"], item["options"], index=None, key=key)
    if item["type"] == "scale":
        low, high = item["anchors"]
        return st.radio(item["label"], list(range(1, item["points"] + 1)), index=None, horizontal=True, key=key,
                        captions=[low] + [""] * (item["points"] - 2) + [high])
    if item["type"] == "text":
        return st.text_area(item["label"], max_chars=1000, key=key).strip() or None
    raise ValueError(f"知らない項目の種類です: {item['type']}")


def show_survey(items, form_key):
    """アンケートをフォームで表示する。送信され、必須の項目にすべて答えていれば回答の辞書を返す。
    それ以外は None（未回答の項目があれば、その旨を表示する）"""
    with st.form(form_key):
        answers = {item["key"]: _ask(item, f"{form_key}_{item['key']}") for item in items}
        submitted = st.form_submit_button("回答を送信して次へ", type="primary")
    if not submitted:
        return None
    missing = [item["label"] for item in items if item.get("required", True) and answers[item["key"]] is None]
    if missing:
        st.error("まだ答えていない項目があります：\n\n" + "\n".join(f"- {label}" for label in missing))
        return None
    # 自由記述にも連絡先が書かれうるので、保存する前に伏せ字にする
    text_keys = {item["key"] for item in items if item["type"] == "text"}
    return {k: mask(v) if k in text_keys and v else v for k, v in answers.items()}
