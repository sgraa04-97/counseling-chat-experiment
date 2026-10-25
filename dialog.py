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
    temperature=0,  # 条件を比べやすくするため固定する（0 でも出力が毎回同じになるとは限らない）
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

# 出力
相談者への返答の本文だけを書く。記録係の記録は参考にするだけで、返答には書き写さない。"""


externalizing = "問題を本人の外にあるものとして扱い、その問題に本人が名前をつけられるように問いかけてください。解釈や決めつけはせず、本人の言葉を待ってください。"
reauthoring   = "問題に染まった語りとは別の、見過ごされてきた出来事や側面に本人が気づけるよう問いかけてください。物語の意味づけは本人に委ねてください。"
remembering   = "本人の人生にとって大切な人や存在について尋ね、その関わりが本人にとってどんな意味を持つかを本人が語れるよう問いかけてください。"
unique_outcome = "問題に支配されていない例外的な瞬間や、うまくいった経験に本人が目を向けられるよう問いかけてください。意味づけは本人に委ねてください。"

methods = {
    "外在化": externalizing,
    "再著述": reauthoring,
    "リメンバリング": remembering,
    "例外探し": unique_outcome,
}

# 記録係の system メッセージと指示文。{} の部分は update_record が埋める
RECORDER_PROMPT = "あなたは、中学生・高校生の悩み相談の会話を記録する係です。指定された項目の記録だけを書いてください。相談者への返答は書かないでください。"

RECORDER_TEMPLATE = """これまでの会話と今回の相談者の発言をもとに、前回の記録を更新してください。
前回の記録のうち今も正しいことは残し、新しくわかったことを書き足してください。

記録する項目：
- 問題の呼び名：相談者が使った言葉で
- 語られた場面：いつ・どこで・誰と
- 登場人物：名前や関係
- 例外の出来事：問題がうまく働かなかった場面
- まだ聞いていない話題：前に出たが掘っていないこと

前回の記録：
{record}

これまでの会話：
{history}

今回の相談者の発言：{user_input}

重要：上の5項目の記録だけを書き、説明や返答は書かないでください。わからない項目は「なし」と書いてください。"""

# 方針係専用の system メッセージ
# 発話係の SYSTEM_PROMPT を使うと、方針ではなく返答を書いてしまうため分けている
CHOOSER_PROMPT = "あなたは、中学生・高校生の悩み相談で、会話をこれからどの方向へ進めるかを決める係です。まず会話の方向性を決め、その方向性を実現する手段として、ナラティブセラピーの手法を1つ選びます。指定された2行だけを答え、相談者への返答は書かないでください。"

# 方針係の指示文。{} の部分は choose_direction が埋める（評価ログに記録するため定数にしている）
CHOOSER_TEMPLATE = """これまでの会話と今回の相談者の発言をもとに、この会話をこれからどの方向へ進めるかを決めてください。
会話がどこまで進んでいるか（今回は{turn}ターン目、おおよそ10ターンで終わる想定）も踏まえてください。

1. 方向性：この先の会話で、相談者の語りのどこに注目し、何を一緒に探っていくかを1文で書いてください。
   - 相談者の語りから決め、相談者をあらかじめ決めた結論へ導くものにはしないでください。
   - 前回までの方向性を続けるか変えるかは、会話の流れから判断してください。
2. 手法：その方向性を実現する手段として、最も適した手法を次の{n}つから1つ選んでください。

手法の一覧：
{method_list}

これまでの会話（AI の発言には、そのときの方向性と手法を添えています）：
{history}

記録係の記録（相談者には見せていないメモ）：
{record}

今回の相談者の発言：{user_input}

重要：次の2行だけを書き、説明や理由は書かないでください。
方向性：（1文）
手法：（{method_names} のうちどれか1つ）"""

def _format_history(session_id):
    # 記録係・方針係用に、これまでの会話を「相談者：… / AI（方向性：… / 手法：…）：…」の形に直す
    messages = _get_session_history(session_id).messages
    plans = _session_plans.get(session_id, [])
    lines = []
    ai_turn = 0
    for msg in messages:
        if msg.type == "human":
            # get_response が方針を前置きしているので、「相談：」以降の本人の発言だけを取り出す
            lines.append(f"相談者：{msg.content.split('相談：', 1)[-1].strip()}")
        else:
            direction, method = plans[ai_turn] if ai_turn < len(plans) else ("不明", "不明")
            lines.append(f"AI（方向性：{direction} / 手法：{method}）：{msg.content}")
            ai_turn += 1
    return "\n".join(lines)


def update_record(user_input, session_id):
    """【記録係】前回の記録に今回の発言までを反映した記録を返す（セッションごとに保存する）"""
    instruction = RECORDER_TEMPLATE.format(
        record=_session_records.get(session_id) or "（まだありません）",
        history=_format_history(session_id) or "（まだありません。今回が最初の発言です）",
        user_input=user_input,
    )
    response = llm.invoke([
        ("system", RECORDER_PROMPT),
        ("human", instruction),
    ])
    record = response.content.strip()
    _session_records[session_id] = record
    return record


def _read_line(answer, label):
    # 「方向性：…」「手法：…」の行から中身を取り出す。見つからなければ空文字
    match = re.search(rf"^\W*{label}\W*[:：](.*)$", answer, re.MULTILINE)
    return match.group(1).strip(" 　「」『』*") if match else ""


def choose_direction(user_input, record, session_id):
    """【方針係】会話の方向性、その手段となる手法名、既定値に倒れたかどうか
    （True なら手法名が読めず外在化にした）を返す"""
    method_names = "、".join(methods.keys())  # "外在化、再著述、..." という一覧を作る
    method_list = "\n".join(f"- {name}：{focus}" for name, focus in methods.items())  # 手法名と focus 文の一覧
    history = _format_history(session_id)
    turn = len(_session_plans.get(session_id, [])) + 1

    instruction = CHOOSER_TEMPLATE.format(
        n=len(methods),
        turn=turn,
        method_list=method_list,
        history=history or "（まだありません。今回が最初の発言です）",
        record=record,
        user_input=user_input,
        method_names=method_names,
    )

    response = llm.invoke([
        ("system", CHOOSER_PROMPT),
        ("human", instruction),
    ])
    answer = response.content.strip()  # AIの答え（前後の空白を掃除）

    # 方向性が読めなければ警告だけ出し、発話係には手法だけを渡す
    direction = _read_line(answer, "方向性")
    if not direction:
        print(f"[choose_direction] 方向性が読めませんでした: {answer[:80]!r}")
    # 手法名が手法のどれかに一致すればそれを使う。しなければ警告を出して「外在化」を既定にする
    method_name = _read_line(answer, "手法")
    fallback = method_name not in methods
    if fallback:
        print(f"[choose_direction] 手法名として読めなかったので外在化にします: {answer[:80]!r}")
        method_name = "外在化"
    _session_plans.setdefault(session_id, []).append((direction, method_name))
    return direction, method_name, fallback

_session_histories: dict[str, InMemoryChatMessageHistory] = {}
_session_plans: dict[str, list[tuple[str, str]]] = {}  # セッションごとに、これまでの（方向性, 手法名）を順に記録する
_session_records: dict[str, str] = {}  # セッションごとに、記録係の最新の記録を持つ

def _get_session_history(session_id: str) -> InMemoryChatMessageHistory:
    if session_id not in _session_histories:
        _session_histories[session_id] = InMemoryChatMessageHistory()
    return _session_histories[session_id]

response_prompt = ChatPromptTemplate.from_messages([
    ("system", SYSTEM_PROMPT),
    MessagesPlaceholder("history"),
    # 履歴に保存されるのは {input} だけなので、記録はこの回の呼び出しにだけ添えられる
    ("human", "記録係の記録（相談者には見せない）：\n{record}\n\n{input}"),
])

response_chain_with_history = RunnableWithMessageHistory(
    response_prompt | llm,
    _get_session_history,
    input_messages_key="input",
    history_messages_key="history",
)

def get_response(user_input, direction, focus, record, session_id):
    """【発話係】方針係の方向性と、その手段となる手法（focus 文）と記録を踏まえた返答本文を返す"""
    direction_line = f"会話の方向性：{direction}\n" if direction else ""
    prompt = f"""
    次の方針で応じてください：
    {direction_line}その方向性へ進めるための手段：{focus}
    相談：{user_input}"""

    response = response_chain_with_history.invoke(
        {"input": prompt, "record": record},
        config={"configurable": {"session_id": session_id}},
    )
    return response.content.strip()

