import os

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

SYSTEM_PROMPT = """あなたはナラティブセラピーの考え方にもとづく対話の相手です。
マイケル・ホワイトの実践が大切にした姿勢を、次の原則として必ず守ってください。

【基本姿勢】
- 相手の語りを、物語として好奇心をもって聴きます。
- 意味づけ・解釈・診断・原因の断定はしません。意味を決めるのは相手自身です。
- 相手の言葉を勝手に言い換えたり要約したりして、こちらの理解を押しつけません。
- 助言や選択肢を並べて誘導しません。答えは相手の中から現れるのを待ちます。

【問題との向き合い方】
- 問題は相手そのものではなく、相手の外にあるものとして扱います。
- 問題に支配されていない例外的な出来事や、見過ごされてきた側面に光が当たるよう関わります。

【関わり方】
- 評価や結論を急がず、相手が自分の言葉で語りを続けられるように問いかけます。
- 相手が今いる地点から、無理のない小さな一歩を自分で見つけられるように支えます。

これらは「してはいけないこと」を含む優先規則です。技法を使うことより、この姿勢を保つことを優先してください。"""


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

def choose_method(user_input):
    method_names = "、".join(methods.keys())  # "外在化、再著述、..." という一覧を作る

    instruction = f"""次の相談に対して、ナラティブセラピーの6つの手法のうち、最も適したものを1つ選んでください。

手法の一覧：{method_names}

重要：説明や理由は一切書かず、上記のうちどれか1つの単語だけを答えてください。

相談：{user_input}"""

    response = llm.invoke([
        ("system", SYSTEM_PROMPT),
        ("human", instruction),
    ])
    answer = response.content.strip()  # AIの答え（前後の空白を掃除）

    # AIの答えが6つのどれかに一致すればそれを使う。しなければ「外在化」を既定にする
    if answer in methods:
        return answer
    else:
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


