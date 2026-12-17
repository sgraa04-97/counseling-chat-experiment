"""対話ログから、相談者の語りをグラフィックファシリテーション風の1枚のイラストにする（app.py から使う）。

2段階で描く。
1. 返答用の LLM（agent.llm）に、対話ログと前回画像（あれば添付）を渡し、描き直すか（update）と画像の指示文（image_prompt）を返してもらう。
   システムプロンプトは prompt/visualize_v2.md（そのまま渡す）、毎ターンの対話ログと前回画像の有無は prompt/visualize_user.md に埋める。
2. 描き直すときは、指示文で画像モデル（IMAGE_MODEL）を直接呼ぶ。前回画像があれば、それを下敷きに編集する（images.edit）。
描き直さないときは、前回画像を維持する。
"""

import base64
import time
from typing import NamedTuple

from openai import OpenAI
from pydantic import BaseModel, Field

import agent
from agent import load_prompt

# 相談者の発言が何回目ごとにイラストを生成・更新するか（3 なら 3, 6, 9…回目の送信時）
ILLUSTRATION_EVERY = 3
# 画像を描くモデル
IMAGE_MODEL = "fake-load-test" if agent.load_test.ENABLED else "gpt-image-2.5-flare"
# 16:9 に一番近い横長のサイズ
IMAGE_SIZE = "1536x1024"
# 画質（low / medium / high / auto）
IMAGE_QUALITY = "auto"

SYSTEM_PROMPT = load_prompt("visualize_v2.md")
USER_PROMPT_TEMPLATE = load_prompt("visualize_user.md")


def extract_section(markdown, heading):
    """Markdown から「## heading」の見出しから次の「## 」見出しの手前までを、見出しごと取り出す"""
    start = markdown.index(f"## {heading}\n")
    end = markdown.find("\n## ", start + 1)
    return markdown[start:end if end != -1 else None].strip()


# 画像モデルに毎回そのまま付け足す画風の指定（prompt/visualize_v2.md の「## 画風」）。
# 更新時の指示文は差分しか書かないため、画風が画像モデルに届かず崩れるのを防ぐ。
# 「## 要素の配置」（上段・下段）は付けない。画像モデルが、まだ描かない段の空の枠まで用意してしまうため
STYLE = extract_section(SYSTEM_PROMPT, "画風")

# 画像モデルは LangChain を通さず、OpenAI クライアントで直接呼ぶ（接続先は返答用の LLM と同じ LiteLLM プロキシ）
client = OpenAI(**agent.litellm_settings())


class IllustrationPlan(BaseModel):
    update: bool = Field(description="新しく描く、または前回画像を更新するなら true。前回画像を維持するなら false")
    image_prompt: str = Field(description="画像生成モデルに渡す指示文。update が false なら空文字")


# 判断と指示文づくりは、返答用の LLM（agent.MODEL）に任せる
plan_agent = agent.create_structured_agent(agent.llm, SYSTEM_PROMPT, IllustrationPlan)


def format_conversation_log(messages):
    """LangChain の会話履歴を「相談者：…」「カウンセラー：…」の行にする"""
    return "\n".join(f"{'相談者' if m.type == 'human' else 'カウンセラー'}：{m.content}" for m in messages)


def plan_illustration(messages, previous_image=None):
    """返答用の LLM に、描き直すかどうかと画像の指示文を決めてもらう。
    (IllustrationPlan, 送ったユーザープロンプト) を返す"""
    user_text = USER_PROMPT_TEMPLATE.format(
        conversation_log=format_conversation_log(messages),
        previous_image="前回画像あり：添付した画像が，このチャットで直前に生成した画像です" if previous_image else "前回画像なし",
    )
    content = [{"type": "text", "text": user_text}]
    if previous_image:
        b64 = base64.b64encode(previous_image).decode()
        content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
    return agent.ask_agent(plan_agent, content), user_text


def draw(image_prompt, previous_image=None):
    """画像モデルに渡す指示文（画風の指定まで付けた全文）で画像モデルを呼び、PNG のバイト列を返す。
    前回画像があれば、それを下敷きに編集する"""
    if previous_image:
        result = client.images.edit(
            model=IMAGE_MODEL, image=("previous.png", previous_image, "image/png"),
            prompt=image_prompt, size=IMAGE_SIZE, quality=IMAGE_QUALITY,
        )
    else:
        result = client.images.generate(
            model=IMAGE_MODEL, prompt=image_prompt, size=IMAGE_SIZE, quality=IMAGE_QUALITY,
        )
    return base64.b64decode(result.data[0].b64_json)


class Illustration(NamedTuple):
    """update_illustration の結果。画像と、そのときのプロンプト（チャットの記録に残す）"""
    image: bytes | None  # 表示する画像（描き直さなかったときは前回の画像、まだ無ければ None）
    redrawn: bool        # 今回、新しく描いた・描き変えたか
    plan_prompt: str     # 指示文を作る LLM に送ったユーザープロンプト
    image_prompt: str    # 画像モデルに渡した指示文（画風の指定まで付けた全文）。描かなかったときは空文字
    edited: bool         # 前回画像を下敷きに編集したか（新規に生成したときは False）
    plan_seconds: float  # 指示文を作る LLM が答えるまでにかかった秒数
    draw_seconds: float  # 画像モデルが描き終わるまでにかかった秒数（描かなかったときは 0）


def update_illustration(messages, previous_image=None):
    """会話履歴（messages）から、イラストを生成・更新し、Illustration で返す。
    previous_image は前回の画像（PNG のバイト列）。描き直さないときは previous_image をそのまま返す"""
    start = time.perf_counter()
    plan, plan_prompt = plan_illustration(messages, previous_image)
    plan_seconds = time.perf_counter() - start
    # 前回画像が無いのに描かないと判断されたときも、まだ描くものが無いとみなしてそのままにする
    if not plan.update or not plan.image_prompt.strip():
        return Illustration(previous_image, False, plan_prompt, "", False, plan_seconds, 0.0)
    # 指示文の後ろには、いつも画風の指定（STYLE）を付け足す
    image_prompt = f"{plan.image_prompt}\n\n{STYLE}"
    start = time.perf_counter()
    image = draw(image_prompt, previous_image)
    return Illustration(image, True, plan_prompt, image_prompt, previous_image is not None,
                        plan_seconds, time.perf_counter() - start)


def fake_update_illustration(messages, previous_image=None):
    """負荷テスト用の偽物のイラスト（load_test.py）。本物の判断と描画にかかる時間だけ待ってから、いつも描き直した扱いで単色の画像を返す"""
    load_test = agent.load_test
    time.sleep(load_test.PLAN_SECONDS)
    time.sleep(load_test.DRAW_SECONDS)
    return Illustration(load_test.fake_png(), True, "（負荷テスト）", "（負荷テスト）", previous_image is not None,
                        load_test.PLAN_SECONDS, load_test.DRAW_SECONDS)


if agent.load_test.ENABLED:
    update_illustration = fake_update_illustration
