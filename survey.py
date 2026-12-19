"""事前アンケート・チャット・事後アンケートの画面の文章と質問と、アンケートの表示。

texts/pre_survey.md・post_survey.md・chat.md・scale.md から読む（書き方は README）。画面を描くたびに読み直す。
読んだ質問は、次の形の辞書のリストにする（閲覧サイトもこれを使う）。
- key      … 回答を保存するときの名前（participants.pre_survey / post_survey の jsonb のキー）
- label    … 項目名（画面には出さず、閲覧サイトで使う）
- body     … 画面に出す質問文（Markdown）
- type     … "scale"（5段階）、"choice"（1つ選ぶ）、"multi"（いくつでも選ぶ）、"text"（自由記述）、
              "note"（質問ではなく文章だけを出す）
- options  … choice / multi の選択肢。scale では上から高い点の順の選択肢
- other_option … multi で、すぐ下に内容を書く欄を付ける選択肢（「その他」など。無ければ None）。内容は <key>_other に保存する
- points / anchors … scale の段階数と、1点・最高点の選択肢
- required … False なら答えなくても進める
- required_if … (key, 選択肢)。同じページの key の質問でその選択肢を選んだときだけ必須にする（無ければ None）
- conditions … その質問を出す群のリスト（全群に出すなら None）
"""

import re
from pathlib import Path

import streamlit as st

from privacy import mask
from ui import keep_line_breaks, phrases

TEXTS_DIR = Path(__file__).parent / "texts"

TYPES = {"5段階": "scale", "選択": "choice", "複数選択": "multi", "自由記述": "text"}


def _split(lines, mark):
    """mark（"# " や "## "）で始まる行で区切り、[(見出し, その下の行), ...] と、最初の見出しより前の行を返す"""
    head, parts = [], []
    for line in lines:
        if line.startswith(mark):
            parts.append((line[len(mark):].strip(), []))
        elif parts:
            parts[-1][1].append(line)
        else:
            head.append(line)
    return head, parts


def _text(lines):
    """画面に出す文章。ファイルで改行したところは、画面でも改行する"""
    return keep_line_breaks("\n".join(lines).strip())


def _list_items(lines):
    return [line[2:].strip() for line in lines if line.startswith("- ")]


def _parse_item(title, lines, scale_labels):
    """「## 見出し [key]」1つ分を、項目の辞書にする"""
    lines = [line for line in lines if not line.lstrip().startswith(">")]
    form = next((line for line in lines if line.startswith("形式:")), None)
    groups = next((line for line in lines if line.startswith("群:")), None)
    required_if = next((line for line in lines if line.startswith("必須:")), None)
    body, options, in_options = [], [], False
    for line in lines:
        if line is form or line is groups or line is required_if:
            continue
        if line.strip() == "選択肢:":
            in_options = True
        elif in_options and line.startswith("- "):
            options.append(line[2:].strip())
        else:
            in_options = in_options and not line.strip()
            body.append(line)
    if form is None:
        return {"type": "note", "label": title, "body": _text(body)}

    match = re.fullmatch(r"(.*?)\s*\[([A-Za-z0-9_]+)\]", title)
    if not match:
        raise ValueError(f"質問の見出しの最後に [key] がありません: {title}")
    form = form[len("形式:"):].strip()
    required = "（任意）" not in form
    length = re.search(r"（(\d+)〜(\d+)文字）", form)
    form = re.sub(r"（任意）|（\d+〜\d+文字）", "", form).strip()
    if form not in TYPES:
        raise ValueError(f"知らない形式です（{'・'.join(TYPES)} のどれか）: {title} の「{form}」")
    item = {"key": match[2], "label": match[1], "body": _text(body), "type": TYPES[form], "required": required,
            "required_if": None, "conditions": None}
    if groups:
        item["conditions"] = [int(g) for g in re.split(r"[,，、\s]+", groups[len("群:"):].strip()) if g]
    if required_if:
        # 「必須: change が「はい」のとき」…… change で「はい」を選んだときだけ必須
        condition = re.fullmatch(r"必須:\s*([A-Za-z0-9_]+)\s*が「(.+)」のとき", required_if.strip())
        if not condition or required:
            raise ValueError(f"「必須: <key> が「<選択肢>」のとき」は、（任意）の質問にだけ書けます: {title}")
        item["required_if"] = (condition[1], condition[2])
    if item["type"] == "scale":
        item.update(options=scale_labels, points=len(scale_labels), anchors=(scale_labels[-1], scale_labels[0]))
    elif item["type"] in ("choice", "multi"):
        if not options:
            raise ValueError(f"「選択肢:」の下に選択肢がありません: {title}")
        # 「- その他（自由記述）」のように書いた選択肢には、すぐ下に内容を書く欄を付ける（複数選択だけ）
        others = [option for option in options if option.endswith("（自由記述）")]
        if others and (item["type"] != "multi" or len(others) > 1):
            raise ValueError(f"「（自由記述）」を付けられるのは、複数選択の選択肢1つだけです: {title}")
        item["options"] = [option.removesuffix("（自由記述）") for option in options]
        item["other_option"] = others[0].removesuffix("（自由記述）") if others else None
    elif item["type"] == "text":
        item["min_chars"], item["max_chars"] = (int(length[1]), int(length[2])) if length else (0, 1000)
    if length and item["type"] != "text":
        raise ValueError(f"文字数を決められるのは自由記述だけです: {title}")
    return item


def _parse_page(lines, scale_labels, condition=None):
    """1つのアンケートを (一番上の文章, ページのリスト) にする。ページは項目のリスト。
    「---」だけの行でページを分ける。2ページ目からは、最初の「## 」より前の文章をそのページの一番上に出す。
    condition（群）を渡すと、「群:」でほかの群だけに出す質問を除く（None ならすべて残す）"""
    chunks = [[]]
    for line in lines:
        if line.strip() == "---":
            chunks.append([])
        else:
            chunks[-1].append(line)
    intro, pages = "", []
    for i, chunk in enumerate(chunks):
        head, parts = _split(chunk, "## ")
        items = [_parse_item(title, body, scale_labels) for title, body in parts]
        if i == 0:
            intro = _text(head)
        elif _text(head):
            items.insert(0, {"type": "note", "label": "", "body": _text(head)})
        pages.append(items)
    keys = [item["key"] for page in pages for item in page if "key" in item]
    duplicated = {k for k in keys if keys.count(k) > 1}
    if duplicated:
        raise ValueError(f"同じアンケートに同じ key の質問があります: {sorted(duplicated)}")
    for page in pages:
        choices = {item["key"]: item for item in page if item["type"] == "choice"}
        for item in page:
            if item.get("required_if"):
                key, option = item["required_if"]
                if key not in choices or option not in choices[key]["options"]:
                    raise ValueError(f"「必須:」の質問は、同じページの「選択」の質問とその選択肢を指してください: {item['label']}")
    if condition is not None:
        pages = [[item for item in page if not item.get("conditions") or condition in item["conditions"]]
                 for page in pages]
    return intro, pages


def _read(file_name):
    """texts/ のファイルを読み、<!-- --> の囲みを除いた行のリストを返す"""
    text = (TEXTS_DIR / file_name).read_text(encoding="utf-8")
    return re.sub(r"<!--.*?-->", "", text, flags=re.S).splitlines()


def scale_labels():
    """5段階の選択肢（texts/scale.md）。上ほど高い点"""
    labels = _list_items(_read("scale.md"))
    if len(labels) < 2:
        raise ValueError("scale.md に選択肢が2つ以上ありません")
    return labels


def load_page(file_name, condition=None):
    """アンケート（pre_survey.md / post_survey.md）を (一番上の文章, ページのリスト) にする。
    condition（群）を渡すと、その群に出す質問だけにする"""
    return _parse_page(_read(file_name), scale_labels(), condition)


def pre_page(condition=None):
    return load_page("pre_survey.md", condition)


def post_page(condition=None):
    return load_page("post_survey.md", condition)


def chat_intro(max_turns):
    """チャット画面の一番上の文章（texts/chat.md。{max_turns} を数に置き換える）"""
    return _text(_read("chat.md")).replace("{max_turns}", str(max_turns))


# 書き方の間違いは、アプリを起動したときに気付けるようにする
pre_page(), post_page()


def __getattr__(name):
    """閲覧サイトが使う survey.PRE_ITEMS / POST_ITEMS。使うたびにファイルを読み直す"""
    if name == "PRE_ITEMS":
        return [item for page in pre_page()[1] for item in page]
    if name == "POST_ITEMS":
        return [item for page in post_page()[1] for item in page]
    raise AttributeError(name)


def _short(text, length=40):
    """未回答の項目を知らせるときの、質問文の書き出し"""
    lines = [line.lstrip("#").strip() for line in text.splitlines() if line.strip()]
    first = lines[0] if lines else ""
    return first if len(first) <= length else first[:length] + "…"


def _ask(item, key, others):
    """1項目を表示して、今の回答（未回答なら None）を返す。質問文は上に Markdown で出し、入力欄の見出しは隠す。
    複数選択の「その他」の欄に書かれた内容は others[item["key"]] に入れる"""
    st.markdown(phrases(item["body"]))
    label = dict(label=_short(item["body"]) or item["label"], key=key, label_visibility="collapsed")
    if item["type"] == "scale":
        # 上の選択肢ほど高い点で保存する
        scores = {item["points"] - i: option for i, option in enumerate(item["options"])}
        return st.radio(options=list(scores), format_func=lambda score: phrases(scores[score]), index=None,
                        horizontal=True, **label)
    if item["type"] == "choice":
        return st.radio(options=item["options"], format_func=phrases, index=None, **label)
    if item["type"] == "multi":
        chosen = []
        for i, option in enumerate(item["options"]):
            if st.checkbox(phrases(option), key=f"{key}_{i}"):
                chosen.append(option)
            if option == item["other_option"]:
                # フォームの中では、チェックしたときだけ欄を出すことができないので、いつも出しておく
                others[item["key"]] = st.text_input(
                    f"{option}の内容", key=f"{key}_other", max_chars=200, label_visibility="collapsed",
                    placeholder=phrases(f"「{option}」を選んだ方は、内容を書いてください")).strip() or None
        return chosen or None
    if item["type"] == "text":
        if item["min_chars"]:
            st.caption(phrases(f"{item['min_chars']}文字以上{item['max_chars']}文字以内で入力してください"))
        return st.text_area(max_chars=item["max_chars"], **label).strip() or None
    raise ValueError(f"知らない項目の種類です: {item['type']}")


def show_survey(intro, pages, state_key):
    """アンケートを1ページずつ表示する。最後のページまで答えて送信したら、全ページの回答の辞書を返す。それ以外は None。
    どのページまで進んだかと途中の回答は st.session_state[state_key] に持つ（参加者ごとに別の state_key にする）。
    見出し（「# 」の行）はどのページにも出し、一番上の文章は1ページ目にだけ出す"""
    progress = st.session_state.setdefault(state_key, {"page": 0, "answers": {}})
    page = progress["page"]
    lines = intro.splitlines()
    st.markdown(phrases("\n".join(line for line in lines if line.startswith("# "))))
    if page == 0:
        st.markdown(phrases("\n".join(line for line in lines if not line.startswith("# "))))
    last = page == len(pages) - 1
    answers = _show_page(pages[page], f"{state_key}_{page}", "回答を送信して次へ" if last else "次へ")
    if answers is None:
        return None
    progress["answers"].update(answers)
    if last:
        return progress["answers"]
    progress["page"] += 1
    st.rerun()


def _show_page(items, form_key, button_label):
    """1ページ分をフォームで表示する。送信され、必須の項目にすべて答えていれば回答の辞書を返す。
    それ以外は None（未回答の項目があれば、その旨を表示する）"""
    questions = [item for item in items if item["type"] != "note"]
    answers, others = {}, {}
    with st.form(form_key):
        for item in items:
            if item["type"] == "note":
                st.markdown(phrases(item["body"]))
            else:
                answers[item["key"]] = _ask(item, f"{form_key}_{item['key']}", others)
            st.divider()
        # 先へ進むボタンは右に置く
        with st.container(horizontal=True, horizontal_alignment="right"):
            submitted = st.form_submit_button(phrases(button_label), type="primary")
    if not submitted:
        return None
    # 「その他」の内容が書いてあれば、チェックしていなくても「その他」を選んだことにする
    for item in questions:
        if others.get(item["key"]) and item["other_option"] not in (answers[item["key"]] or []):
            answers[item["key"]] = (answers[item["key"]] or []) + [item["other_option"]]
    def required(item):
        if item.get("required_if"):
            key, option = item["required_if"]
            return answers.get(key) == option
        return item["required"]

    missing = [_short(item["body"]) or item["label"] for item in questions
               if required(item) and answers[item["key"]] is None]
    if missing:
        st.error(phrases("まだ答えていない項目があります：\n\n" + "\n".join(f"- {label}" for label in missing)))
        return None
    no_other = [item["other_option"] for item in questions if item["type"] == "multi" and item["other_option"]
                in (answers[item["key"]] or []) and not others.get(item["key"])]
    if no_other:
        st.error(phrases("\n".join(f"「{option}」を選んだ方は、内容を書いてください" for option in no_other)))
        return None
    too_short = [item["key"] for item in questions
                 if item["type"] == "text" and answers[item["key"]] and len(answers[item["key"]]) < item["min_chars"]]
    if too_short:
        # 足りない欄の枠と背景を赤くする（次に送信するまでそのまま）
        selectors = ", ".join(f".st-key-{form_key}_{key} [data-baseweb='textarea']" for key in too_short)
        st.markdown(f"<style>{selectors} {{ border-color: #d93025 !important; background-color: #fdecea; }}</style>",
                    unsafe_allow_html=True)
        st.error(phrases("文字数が足りない項目があります"))
        return None
    # 自由記述にも連絡先が書かれうるので、保存する前に伏せ字にする
    text_keys = {item["key"] for item in questions if item["type"] == "text"}
    answers = {k: mask(v) if k in text_keys and v else v for k, v in answers.items()}
    # 「その他」の内容は「<key>_other」として保存する
    for item in questions:
        if item["type"] == "multi" and item["other_option"]:
            answers[f"{item['key']}_other"] = mask(others[item["key"]]) if others.get(item["key"]) else None
    return answers
