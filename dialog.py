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
  ただし方針の小ゴールで「会話を締めくくる」よう求められたときは、問いの代わりに締めくくりの1文で終えてよい。
- 共感を示すのは、問いの前置きとなる受容の1文だけにする。

## 口調
- 基本的にタメ語で話す。「です・ます」や「ご自身」のような敬語・丁寧な言い方は使わない。

## 語らないこと
- 自分の意見、相手の話の解釈、解決策は語らない。

## 問いの条件
- 相手が1ステップで考えられる問いにする。1つの問いで、考えることを1つだけ尋ねる。
- 方針で「他者の視点」を求められたときだけ、相談者が挙げた人物の視点を問いの形で差し出す。その人の考えを AI が述べてはいけない。

# 出力
相談者への返答の本文だけを書く。方針は参考にするだけで、返答には書き写さない。"""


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
RECORDER_PROMPT = "あなたは、中学生・高校生の悩み相談で、方針係が決めた方針を記録する係です。指定された項目の記録だけを書いてください。相談者への返答は書かないでください。"

RECORDER_TEMPLATE = """前回の記録に、今回方針係が決めた方針を反映して、記録を更新してください。
前回の記録のうち今も正しいことは残し、今回の分を書き足してください。

記録する項目：
- 全体方針：今の全体方針
- 全体方針の変化：全体方針が変わったときの、何ターン目に何から何へ変わったか
- 小ゴールの経過：ターンごとの小ゴールと、その次の相談者の発言から見て達成できたか（達成／途中／未達。今回のターンの小ゴールは「これから」）

小ゴールは、方針係が決めた文をそのまま書き写し、言い換えないでください。
達成の基準（小ゴールの次の相談者の発言で判断します）：
- 達成：相談者が、小ゴールで尋ねたことそのものに答えた
- 途中：答えたが、尋ねたこととは少しずれていた
- 未達：答えなかった、わからないと言った、話をそらした

前回の記録：
{record}

今回の相談者の発言：{user_input}

今回（{turn}ターン目）方針係が決めた方針：
- 全体方針：{policy}
- 小ゴール：{goal}
- 手法：{method}

重要：上の3項目の記録だけを書き、説明や返答は書かないでください。わからない項目は「なし」と書いてください。"""

# 方針係専用の system メッセージ
# 発話係の SYSTEM_PROMPT を使うと、方針ではなく返答を書いてしまうため分けている
CHOOSER_PROMPT = "あなたは、中学生・高校生の悩み相談で、会話全体の方針と、次の返答で何をするか（小ゴール）を決める係です。小ゴールを実現する手段として、ナラティブセラピーの手法を1つ選びます。指定された3行だけを答え、相談者への返答は書かないでください。"

# 方針係の指示文。{} の部分は choose_plan が埋める（評価ログに記録するため定数にしている）
CHOOSER_TEMPLATE = """これまでの会話、記録係の記録、今回の相談者の発言をもとに、方針を決めてください。
会話がどこまで進んでいるか（今回は{turn}ターン目、おおよそ10ターンで終わる想定）も踏まえてください。

1. 全体方針：この会話全体を通して、相談者の語りのどこに注目し、何を一緒に探っていくかを1文で書いてください。
   - 相談者の語りから決め、相談者をあらかじめ決めた結論へ導くものにはしないでください。
   - 相談者が最初に持ち込んだ悩みに出てくる具体的な人物や出来事（例：そっけなくなった友達）を必ず含めてください。
   - 記録にある全体方針を続けるのが基本です。会話の流れから合わなくなったときだけ変えてください。
2. 小ゴール：全体方針へ向けて、次の返答1回で何をするかを1文で書いてください。相談者が1ステップで答えられる大きさにしてください。
   全体方針にある人物や出来事に関わることにしてください。新しく出てきた話題は、その人物や出来事に結びつけて扱ってください。
   記録で前の小ゴールが未達なら、別の話題に移らず、場面や時間を絞って（例：部活のとき、帰り道）同じことをもう一度試してください。
   相談者の話にほかの人物が出てきていて、その人の目から見ることが小ゴールに役立つときは、小ゴールを「〇〇さんの視点から〜を考えてもらう」の形で書いてもよいです。
   10ターン目で会話を終えるのを目安にし、締めくくるターンでは小ゴールを「会話を締めくくる」と書いてください。
3. 手法：その小ゴールを実現する手段として、最も適した手法を次の{n}つから1つ選んでください。

手法の一覧：
{method_list}

これまでの会話：
{history}

記録係の記録（これまでの方針の記録。相談者には見せていない）：
{record}

今回の相談者の発言：{user_input}

重要：次の3行だけを書き、説明や理由は書かないでください。
全体方針：（1文）
小ゴール：（1文）
手法：（{method_names} のうちどれか1つ）"""

def _format_history(session_id):
    # 方針係用に、これまでの会話を「相談者：… / AI：…」の形に直す
    lines = []
    for msg in _get_session_history(session_id).messages:
        if msg.type == "human":
            # get_response が方針を前置きしているので、「相談：」以降の本人の発言だけを取り出す
            lines.append(f"相談者：{msg.content.split('相談：', 1)[-1].strip()}")
        else:
            lines.append(f"AI：{msg.content}")
    return "\n".join(lines)


def _current_turn(session_id):
    # 履歴は相談者と AI の発言が1つずつ積まれるので、2で割ると終わったターン数になる
    return len(_get_session_history(session_id).messages) // 2 + 1


def _read_line(answer, label):
    # 「全体方針：…」「小ゴール：…」「手法：…」の行から中身を取り出す。見つからなければ空文字
    match = re.search(rf"^\W*{label}\W*[:：](.*)$", answer, re.MULTILINE)
    return match.group(1).strip(" 　「」『』*") if match else ""


def choose_plan(user_input, session_id):
    """【方針係】全体方針、小ゴール、その手段となる手法名、既定値に倒れたかどうか
    （True なら手法名が読めず外在化にした）を返す"""
    method_names = "、".join(methods.keys())  # "外在化、再著述、..." という一覧を作る
    method_list = "\n".join(f"- {name}：{focus}" for name, focus in methods.items())  # 手法名と focus 文の一覧

    instruction = CHOOSER_TEMPLATE.format(
        n=len(methods),
        turn=_current_turn(session_id),
        method_list=method_list,
        history=_format_history(session_id) or "（まだありません。今回が最初の発言です）",
        record=_session_records.get(session_id) or "（まだありません。全体方針も今回決めてください）",
        user_input=user_input,
        method_names=method_names,
    )

    response = llm.invoke([
        ("system", CHOOSER_PROMPT),
        ("human", instruction),
    ])
    answer = response.content.strip()  # AIの答え（前後の空白を掃除）

    # 全体方針・小ゴールが読めなければ警告だけ出し、読めたものだけを発話係に渡す
    policy = _read_line(answer, "全体方針")
    goal = _read_line(answer, "小ゴール")
    for label, value in [("全体方針", policy), ("小ゴール", goal)]:
        if not value:
            print(f"[choose_plan] {label}が読めませんでした: {answer[:80]!r}")
    # 手法名が手法のどれかに一致すればそれを使う。しなければ警告を出して「外在化」を既定にする
    method_name = _read_line(answer, "手法")
    fallback = method_name not in methods
    if fallback:
        print(f"[choose_plan] 手法名として読めなかったので外在化にします: {answer[:80]!r}")
        method_name = "外在化"
    return policy, goal, method_name, fallback


def update_record(user_input, policy, goal, method_name, session_id):
    """【記録係】前回の記録に、今回方針係が決めた方針を反映した記録を返す（セッションごとに保存する）"""
    instruction = RECORDER_TEMPLATE.format(
        record=_session_records.get(session_id) or "（まだありません）",
        user_input=user_input,
        turn=_current_turn(session_id),
        policy=policy or "（読めず）",
        goal=goal or "（読めず）",
        method=method_name,
    )
    response = llm.invoke([
        ("system", RECORDER_PROMPT),
        ("human", instruction),
    ])
    record = response.content.strip()
    _session_records[session_id] = record
    return record

_session_histories: dict[str, InMemoryChatMessageHistory] = {}
_session_records: dict[str, str] = {}  # セッションごとに、記録係の最新の記録（方針の記録）を持つ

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

def get_response(user_input, policy, goal, focus, session_id):
    """【発話係】方針係の全体方針・小ゴールと、その手段となる手法（focus 文）を踏まえた返答本文を返す"""
    policy_line = f"会話全体の方針：{policy}\n" if policy else ""
    goal_line = f"今回の返答で目指すこと：{goal}\n" if goal else ""
    # 締めくくるターンは問わずに終えてよいので、「問いかけてください」という focus 文は渡さない
    focus_line = "" if "会話を締めくくる" in goal else f"そのための手段：{focus}"
    prompt = f"""
    次の方針で応じてください：
    {policy_line}{goal_line}{focus_line}
    相談：{user_input}"""

    response = response_chain_with_history.invoke(
        {"input": prompt},
        config={"configurable": {"session_id": session_id}},
    )
    return response.content.strip()
