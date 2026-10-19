import os
from dotenv import load_dotenv

load_dotenv()

api_key = os.environ.get("ANTHROPIC_API_KEY")
if not api_key:
    raise RuntimeError("API キーが設定されていない．.env または環境変数を確認すること")

from langchain_anthropic import ChatAnthropic

model = ChatAnthropic(
    model="claude-sonnet-4-5",
    max_tokens=1000,
)

cbt = "「考え方の歪み（認知の誤り）」に注目し、その感情の原因を見立ててください。"
dbt = "「感情のコントロール」に注目し、その感情の原因を見立ててください。"
pct = "「自己理解」に注目し、その感情の原因を見立ててください。"
rt  = "「問題への対処・意思決定」に注目し、その感情の原因を見立ててください。"

def get_response(user_input,focus):
    prompt = f"""あなたはカウンセラーです。次の相談に共感的に返事してください。
    ただし、返事を書く前に、次の順で考えを書き出してください。

    ステップ1：相談者の感情を表す言葉を見つけてください。
    ステップ2：{focus}

    そのうえで、共感的な返事を書いてください。

    相談：{user_input}"""

    response = model.invoke(prompt)
    return response.content
