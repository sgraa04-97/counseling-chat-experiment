"""対話ログから、相談者の語りをグラフィックファシリテーション風の1枚のイラストにする（app.py から使う）。

2段階で描く。
1. 返答用の LLM（agent.llm）に、対話ログと前回画像（あれば添付）を渡し、描き直すか（update）と画像の指示文（image_prompt）を返してもらう。
   システムプロンプトは prompt/visualize.md（そのまま渡す）、毎ターンの対話ログと前回画像の有無は prompt/visualize_user.md に埋める。
2. 描き直すときは、指示文で画像モデル（IMAGE_MODEL）を直接呼ぶ。前回画像があれば、それを下敷きに編集する（images.edit）。
描き直さないときは、前回画像を維持する。
"""

import base64
import os

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.agents.structured_output import ToolStrategy
from openai import OpenAI
from pydantic import BaseModel, Field

import agent
from agent import load_prompt

load_dotenv()

# 画像を描くモデル
IMAGE_MODEL = "gemini-3.1-flash-image"
# 16:9 に一番近い横長のサイズ
IMAGE_SIZE = "1536x1024"
# 画質（low / medium / high / auto）
IMAGE_QUALITY = "medium"

SYSTEM_PROMPT = load_prompt("visualize.md")
USER_PROMPT_TEMPLATE = load_prompt("visualize_user.md")

client = OpenAI(base_url=os.environ["LITELLM_BASE_URL"], api_key=os.environ["LITELLM_API_KEY"])


class IllustrationPlan(BaseModel):
    update: bool = Field(description="新しく描く、または前回画像を更新するなら true。前回画像を維持するなら false")
    image_prompt: str = Field(description="画像生成モデルに渡す指示文。update が false なら空文字")


# 判断と指示文づくりは、返答用の LLM（agent.MODEL）に任せる
plan_agent = create_agent(
    model=agent.llm,
    tools=[],
    system_prompt=SYSTEM_PROMPT,
    response_format=ToolStrategy(IllustrationPlan),
)


def format_conversation_log(messages):
    """LangChain の会話履歴を「相談者：…」「カウンセラー：…」の行にする"""
    return "\n".join(f"{'相談者' if m.type == 'human' else 'カウンセラー'}：{m.content}" for m in messages)


def plan_illustration(messages, previous_image=None):
    """返答用の LLM に、描き直すかどうかと画像の指示文を決めてもらう（IllustrationPlan で返す）"""
    user_text = USER_PROMPT_TEMPLATE.format(
        conversation_log=format_conversation_log(messages),
        previous_image="前回画像あり：添付した画像が，このチャットで直前に生成した画像です" if previous_image else "前回画像なし",
    )
    content = [{"type": "text", "text": user_text}]
    if previous_image:
        b64 = base64.b64encode(previous_image).decode()
        content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
    result = plan_agent.invoke({"messages": [{"role": "user", "content": content}]})
    return result["structured_response"]


def draw(image_prompt, previous_image=None):
    """指示文で画像モデルを呼び、PNG のバイト列を返す。前回画像があれば、それを下敷きに編集する"""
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


def update_illustration(messages, previous_image=None):
    """会話履歴（messages）から、イラストを生成・更新する。
    previous_image は前回の画像（PNG のバイト列）。描き直さないときは previous_image をそのまま返す。
    戻り値は (画像のバイト列か None, 新しく生成したか)"""
    plan = plan_illustration(messages, previous_image)
    # 前回画像が無いのに描かないと判断されたときも、まだ描くものが無いとみなしてそのままにする
    if not plan.update or not plan.image_prompt.strip():
        return previous_image, False
    return draw(plan.image_prompt, previous_image), True
