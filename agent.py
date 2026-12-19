"""チャットボットの応答を作る。

- respond_baseline … 群1（ベースライン）。prompt/baseline.md と会話履歴をそのまま送る
- respond          … 群2・群3（ナラティブセラピー型）。1回の呼び出しで、目指すゴールの判断と応答の生成を行う
LLM は LiteLLM プロキシ経由で、OpenAI 互換の API として呼ぶ（visualizer.py もここの接続先と LLM を使う）。
直接実行すると、ターミナルで respond と会話できる（記録はしない）。
"""

import os
import time
from pathlib import Path
from typing import NamedTuple

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.agents.structured_output import ToolStrategy
from langchain_core.chat_history import InMemoryChatMessageHistory
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

load_dotenv()

# 負荷テストのときは応答を偽物にする（load_test.py）。.env を読んだ後に読み込む
import load_test  # noqa: E402

# このファイルがあるフォルダ（プロンプトファイルを探すときの基準にする）
BASE_DIR = Path(__file__).parent

# 参加者ごとの応答のばらつきを抑えるため temperature は固定する（0 でも出力が毎回同じになるとは限らない）
# 負荷テストで偽物にしているときは、記録の model を見て本物と区別できるようにする
MODEL = "fake-load-test" if load_test.ENABLED else "gemini-3.8-flash"
TEMPERATURE = 0

# ゴール名 → focus 文（対話の終わりに相談者がたどり着く状態）。並び順もプロンプトに出る
methods = {
    "外在化": "相談者が、悩みを自分自身の性質や欠点ではなく、自分の外にあるものとして捉えている状態。その問題に自分の言葉で名前をつけ、問題と自分との関係を語れている。",
    "再著述": "相談者が、問題に染まった物語とは別の、自分が大切にしていることに沿ったもう一つの物語を、自分の言葉で語り始めている状態。",
    "リメンバリング": "相談者が、人生にとって大切な人や存在との関わりを思い出し、その関わりが自分にとってどんな意味を持つかを自分の言葉で語れている状態。",
    "例外探し": "相談者が、問題に支配されていなかった例外的な瞬間やうまくいった経験に気づき、それが自分にとってどんな意味を持つかを自分の言葉で語れている状態。",
}


# LLM に返してもらう出力の形
# ここに書いた description は LLM にも渡されるので、何を書くべきかの説明になる
class CounselingOutput(BaseModel):
    next_goal: str = Field(
        description=f"次のゴール（{'・'.join(methods)} のいずれか）",
    )
    goal_change_reason: str = Field(
        description="ゴールを変更した場合はその根拠を1文で。変更しなかった場合は「変更なし」",
    )
    response: str = Field(description="相談者に実際に見せる返答の本文")


class Reply(NamedTuple):
    """respond の結果。reply.method のように名前で取り出す"""
    method: str     # 目指すゴール名
    reason: str     # ゴールを変えたときの根拠（変えなかったときは空文字）
    fallback: bool  # ゴール名が一覧に無く既定値（初回は外在化・2回目以降は今のゴール）にしたか
    text: str       # 相談者への応答本文
    prompt: str     # LLM に送ったユーザープロンプト（prompt/user.md に今の状況を埋めたもの）
    output: dict    # LLM の出力そのまま（CounselingOutput。ゴール名の補正や根拠の整理をする前）


def load_prompt(file_name):
    """prompt フォルダにあるファイルを読み込んで、文字列として返す"""
    path = BASE_DIR / "prompt" / file_name
    return path.read_text(encoding="utf-8")


def litellm_settings():
    """LiteLLM プロキシの接続先（.env から読む）。ChatOpenAI にも OpenAI クライアントにもそのまま渡せる"""
    if load_test.ENABLED:
        # 偽物のときは API を呼ばないので、接続先が無くても動くようにする
        return {"base_url": os.environ.get("LITELLM_BASE_URL", "http://localhost"),
                "api_key": os.environ.get("LITELLM_API_KEY", "load-test")}
    return {"base_url": os.environ["LITELLM_BASE_URL"], "api_key": os.environ["LITELLM_API_KEY"]}


def make_llm(model, temperature):
    """LiteLLM プロキシ経由で、OpenAI 互換の API としてモデルを呼び出す"""
    return ChatOpenAI(model=model, temperature=temperature, **litellm_settings())


def build_system_prompt():
    """system.md にゴールの一覧を埋め込む"""
    return load_prompt("system.md").format(
        goal_names="".join(f"「{name}」" for name in methods),
        goal_list="\n".join(f"- {name}：{focus}" for name, focus in methods.items()),
    )


def create_structured_agent(llm, system_prompt, output_schema):
    """LLM とシステムプロンプトから、出力を output_schema の形で返すエージェントを作る（visualizer.py でも使う）"""
    return create_agent(
        model=llm,
        tools=[],  # ツールは使わないので空のリスト
        system_prompt=system_prompt,
        response_format=ToolStrategy(output_schema),
    )


def format_conversation_history(conversations):
    """会話のリストを「0. [user] ...」のような番号付きの文字列にする"""
    return "".join(f"{idx}. {conversation}\n" for idx, conversation in enumerate(conversations))


def ask_agent(agent, content):
    """エージェントに1つのユーザーメッセージを送り、構造化出力（output_schema のインスタンス）を受け取る。
    content は文字列か、画像を添付するときは OpenAI 形式のパーツのリスト"""
    result = agent.invoke({"messages": [{"role": "user", "content": content}]})
    return result["structured_response"]


SYSTEM_PROMPT = build_system_prompt()
USER_PROMPT_TEMPLATE = load_prompt("user.md")
llm = make_llm(MODEL, TEMPERATURE)
counseling_agent = create_structured_agent(llm, SYSTEM_PROMPT, CounselingOutput)


# 会話履歴は、呼び出し側（app.py なら st.session_state）が
# LangChain の InMemoryChatMessageHistory として持ち、respond に渡す。
# 相談者の発言（HumanMessage）と応答（AIMessage）が交互に並び、応答の additional_kwargs に
# そのターンの目指すゴール（method）・変更の根拠（reason）・既定値に倒れたか（fallback）を残す
def respond(user_input, history):
    """これまでの会話履歴（history）を踏まえ、1回の呼び出しで目指すゴールを決め（2回目以降は見直し）、応答本文も作る。
    結果を Reply で返し、history に1ターン分を記録する"""
    messages = history.messages
    current = messages[-1].additional_kwargs["method"] if messages else None

    # 1. 会話履歴に今回の発言を足して、テンプレートに現在の状況を埋め込む
    conversations = [f"[{'user' if m.type == 'human' else 'assistant'}] {m.content}" for m in messages]
    conversations.append(f"[user] {user_input}")
    user_prompt = USER_PROMPT_TEMPLATE.format(
        conversation_history=format_conversation_history(conversations),
        current_turn=len(messages) // 2 + 1,
        current_goal=current or "特になし",
    )

    # 2. エージェントに送って、結果を受け取る
    output = ask_agent(counseling_agent, user_prompt)

    # 3. ゴール名が一覧のどれかに一致すればそれを使う。しなければ警告を出して既定にする
    method_name = output.next_goal.strip(" 　「」『』*")
    fallback = method_name not in methods
    if fallback:
        # LLM の出力は相談内容を含みうるので、サーバのログには出さない（記録の fallback と reply_output に残る）
        print(f"[respond] ゴール名として読めなかったので{current or '外在化'}にします")
        method_name = current or "外在化"

    # ゴールを変えなかったときは根拠を持たない
    reason = output.goal_change_reason.strip()
    if not current or method_name == current or reason in ("変更なし", "なし"):
        reason = ""

    # 4. 次のターンに向けて履歴に記録する
    reply = Reply(method_name, reason, fallback, output.response.strip(), user_prompt, output.model_dump())
    history.add_messages([
        HumanMessage(user_input),
        AIMessage(reply.text, additional_kwargs={"method": reply.method, "reason": reply.reason, "fallback": reply.fallback}),
    ])
    return reply


# 実験のベースライン（群1）のシステムプロンプト。空にすると、システムプロンプトを付けずに呼ぶ。
# {current_turn} は、呼ぶたびに今のターン数（1から）に置き換える（対話を15ターンで締めくくれるように）
BASELINE_SYSTEM_PROMPT = load_prompt("baseline.md").strip()


def respond_baseline(user_input, history):
    """ベースライン（群1）：ゴールの判断はせず、システムプロンプト（prompt/baseline.md）と会話履歴を
    そのままチャットメッセージとして LLM に送る。返り値は respond と同じ Reply（method と reason は空）"""
    current_turn = len(history.messages) // 2 + 1
    system_prompt = BASELINE_SYSTEM_PROMPT.replace("{current_turn}", str(current_turn))
    messages = [SystemMessage(system_prompt)] if system_prompt else []
    # additional_kwargs（ゴールなど）は API に送らないよう、本文だけのメッセージに作り直す
    messages += [HumanMessage(m.content) if m.type == "human" else AIMessage(m.content) for m in history.messages]
    messages.append(HumanMessage(user_input))

    result = llm.invoke(messages)
    # 記録用に、送ったメッセージを「[system] …」「[user] …」の形で1つの文字列にする
    prompt = "\n\n".join(f"[{'user' if m.type == 'human' else 'assistant' if m.type == 'ai' else 'system'}] {m.content}"
                         for m in messages)
    reply = Reply("", "", False, result.text.strip(), prompt, {"content": result.content})
    history.add_messages([
        HumanMessage(user_input),
        AIMessage(reply.text, additional_kwargs={"method": "", "reason": "", "fallback": False}),
    ])
    return reply


def fake_respond(user_input, history, baseline=False):
    """負荷テスト用の偽物の応答（load_test.py）。本物にかかる時間だけ待ってから、決まった文を返す"""
    time.sleep(load_test.REPLY_SECONDS)
    method = "" if baseline else "外在化"
    reply = Reply(method, "", False, load_test.FAKE_REPLY, "（負荷テスト）",
                  {"content": load_test.FAKE_REPLY} if baseline else
                  {"next_goal": method, "goal_change_reason": "変更なし", "response": load_test.FAKE_REPLY})
    history.add_messages([
        HumanMessage(user_input),
        AIMessage(reply.text, additional_kwargs={"method": reply.method, "reason": "", "fallback": False}),
    ])
    return reply


if load_test.ENABLED:
    respond = fake_respond
    respond_baseline = lambda user_input, history: fake_respond(user_input, history, baseline=True)  # noqa: E731


if __name__ == "__main__":
    # ターミナルで会話する（画面で会話するときは app.py）
    history = InMemoryChatMessageHistory()
    while True:
        reply = respond(input("you: "), history)
        print(f"[goal] {reply.method}" + (f" ({reply.reason})" if reply.reason else ""))
        print(f"bot: {reply.text}")
