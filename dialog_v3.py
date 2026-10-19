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

externalizing = "問題を本人の外にあるものとして扱い、その問題に本人が名前をつけられるように問いかけてください。解釈や決めつけはせず、本人の言葉を待ってください。"
reauthoring   = "問題に染まった語りとは別の、見過ごされてきた出来事や側面に本人が気づけるよう問いかけてください。物語の意味づけは本人に委ねてください。"
remembering   = "本人の人生にとって大切な人や存在について尋ね、その関わりが本人にとってどんな意味を持つかを本人が語れるよう問いかけてください。"
ceremony      = "本人が語った新しい語りを、支援者が聞き届けたことを本人に返してください。評価や助言ではなく、語りが受け取られたことを伝えてください。"
unique_outcome = "問題に支配されていない例外的な瞬間や、うまくいった経験に本人が目を向けられるよう問いかけてください。意味づけは本人に委ねてください。"
scaffolding   = "結論や答えを与えず、本人が今いる地点から次の小さな一歩を自分で見つけられるよう、段階的に問いかけてください。"

def get_response(user_input,focus):
    prompt = f"""あなたはカウンセラーです。次の相談に共感的に返事してください。
    ただし、返事を書く前に、次の順で考えを書き出してください。

    ステップ1：相談者の感情を表す言葉を見つけてください。
    ステップ2：{focus}

    そのうえで、共感的な返事を書いてください。

    相談：{user_input}"""

    response = model.invoke(prompt)
    return response.content
