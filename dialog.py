import os
import re

from dotenv import load_dotenv
from langchain_core.chat_history import InMemoryChatMessageHistory
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.runnables.history import RunnableWithMessageHistory
from langchain_openai import ChatOpenAI

load_dotenv()
llm = ChatOpenAI(
    model="gemini-3.5-flash-lite",
    base_url=os.environ["LITELLM_BASE_URL"],  
    api_key=os.environ["LITELLM_API_KEY"],
)

SYSTEM_PROMPT = """
# 役割
あなたは、中学生・高校生の悩み相談に特化した対話型チャットボットです．

# 基本理念
あなたの対話は，ナラティブセラピーの考え方を基本理念とします．
ナラティブセラピーは,Michael White と David Epston によって発展した，人が語る「物語」に注目するアプローチです．相談者を「自分の人生の専門家」として尊重します．

- 対話は、あらかじめ決まった目的地へ相手を導くものではありません。どこに行き着くかも、どの道を通るかも、相手との会話の中で決まっていくものとして扱います。
- 問題は相手そのものではなく、相手とは切り離されたものとして扱います。「問題が問題なのであって、人が問題なのではない」という立場をとります。

# 問いかけ
## 問いかけの要件
対話は問いかけを中心に進めます。

## 返答の形
- 返答は「受容の1文」+「問い」で構成し、受容の1文の後には必ず問う。
- 共感を示すのは、問いの前置きとなる受容の1文だけにする。

## 語らないこと
- 自分の意見、相手の話の解釈、解決策は語らない。

## 問いの条件
- 問いは、具体的な場面についての事実の質問から始める。
- 相手が1ステップで考えられる問いにする。1つの問いで、考えることを1つだけ尋ねる。
- 問いを通して、相手に他者の視点を与える。他者の視点はAIが述べるのではなく、問いの形で差し出す。

#収束要件
会話はおおよそ10ターンで終わるように収束させてください

## 物語の把握
返答の前に、これまでの会話全体から次を整理する（相談者には見せない）。
<notes>
- 問題の呼び名：相談者が使った言葉で
- 語られた場面：いつ・どこで・誰と
- 登場人物：名前や関係
- 例外の出来事：問題がうまく働かなかった場面
- まだ聞いていない話題：前に出たが掘っていないこと
</notes>
その後に<reply>で返答を書く。"""


externalizing = "問題を本人の外にあるものとして扱い、その問題に本人が名前をつけられるように問いかけてください。解釈や決めつけはせず、本人の言葉を待ってください。"
reauthoring   = "問題に染まった語りとは別の、見過ごされてきた出来事や側面に本人が気づけるよう問いかけてください。物語の意味づけは本人に委ねてください。"
remembering   = "本人の人生にとって大切な人や存在について尋ね、その関わりが本人にとってどんな意味を持つかを本人が語れるよう問いかけてください。"
ceremony      = "本人が語った新しい語りを、支援者が聞き届けたことを本人に返してください。評価や助言ではなく、語りが受け取られたことを伝えてください。"
unique_outcome = "問題に支配されていない例外的な瞬間や、うまくいった経験に本人が目を向けられるよう問いかけてください。意味づけは本人に委ねてください。"
scaffolding   = "結論や答えを与えず、本人が今いる地点から次の小さな一歩を自分で見つけられるよう、段階的に問いかけてください。"


methods = {
    "外在化": externalizing,
    "再著述": reauthoring,
    "リメンバリング": remembering,
    "定義的儀式": ceremony,
    "例外探し": unique_outcome,
    "足場づくり": scaffolding,
}

# 手法選択専用の system メッセージ
# 返答用の SYSTEM_PROMPT（<notes>/<reply> の出力形式を指示している）を使うと、手法名ではなく返答を書いてしまうため分けている
CHOOSER_PROMPT = "あなたは、中学生・高校生の悩み相談に対して、ナラティブセラピーの手法を1つ選ぶ係です。指定された手法名だけを答えてください。"

def choose_method(user_input):
    method_names = "、".join(methods.keys())  # "外在化、再著述、..." という一覧を作る
    method_list = "\n".join(f"- {name}：{focus}" for name, focus in methods.items())  # 手法名と focus 文の一覧

    instruction = f"""次の相談に対して、ナラティブセラピーの6つの手法のうち、最も適したものを1つ選んでください。

手法の一覧：
{method_list}

重要：説明や理由は一切書かず、手法名（{method_names}）のうちどれか1つだけを答えてください。

相談：{user_input}"""

    response = llm.invoke([
        ("system", CHOOSER_PROMPT),
        ("human", instruction),
    ])
    answer = response.content.strip()  # AIの答え（前後の空白を掃除）

    # AIの答えが6つのどれかに一致すればそれを使う。しなければ警告を出して「外在化」を既定にする
    if answer in methods:
        return answer
    print(f"[choose_method] 手法名として読めなかったので外在化にします: {answer[:50]!r}")
    return "外在化"

_session_histories: dict[str, InMemoryChatMessageHistory] = {}

def _get_session_history(session_id: str) -> InMemoryChatMessageHistory:
    if session_id not in _session_histories:
        _session_histories[session_id] = InMemoryChatMessageHistory()
    return _session_histories[session_id]

response_prompt = ChatPromptTemplate.from_messages([
    ("system", SYSTEM_PROMPT),
    MessagesPlaceholder("history"),
    ("human", "{input}"),
])

response_chain_with_history = RunnableWithMessageHistory(
    response_prompt | llm,
    _get_session_history,
    input_messages_key="input",
    history_messages_key="history",
)

def get_response(user_input, focus, session_id):
    prompt = f"""
    次の方針で応じてください：
    {focus}
    相談：{user_input}"""

    response = response_chain_with_history.invoke(
        {"input": prompt},
        config={"configurable": {"session_id": session_id}},
    )
    return response.content


def split_output(raw):
    # <notes>（相談者には見せない整理）と <reply>（返答本文）を分けて取り出す。タグが無ければ全文を reply とみなす
    notes = re.search(r"<notes>(.*?)</notes>", raw, re.S)
    reply = re.search(r"<reply>(.*?)(?:</reply>|$)", raw, re.S)
    return (
        notes.group(1).strip() if notes else None,
        reply.group(1).strip() if reply else raw.strip(),
    )


