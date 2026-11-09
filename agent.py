import os
from pathlib import Path
from typing import NamedTuple

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.agents.structured_output import ToolStrategy
from langchain_core.chat_history import InMemoryChatMessageHistory
from langchain_core.messages import AIMessage, HumanMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

load_dotenv()

# このファイルがあるフォルダ（プロンプトファイルを探すときの基準にする）
BASE_DIR = Path(__file__).parent

# 条件を比べやすくするため temperature は固定する（0 でも出力が毎回同じになるとは限らない）
MODEL = "gemini-3.8-flash"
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


# 関係の図。相談者本人は「自分」として扱い、people には入れない
# 図は {"people": [{"label", "is_target"}], "notes": [{"about", "text"}]} の辞書で持つ
# note の about は「自分」「2人の間」（自分と当事者の間のこと）か人物の label
SELF = "自分"
BETWEEN = "2人の間"


class Person(BaseModel):
    label: str = Field(description="相談者が使った呼び方そのまま")
    is_target: bool = Field(description="相談の中心になっている相手（当事者）なら true")


class Note(BaseModel):
    about: str = Field(description=f"誰についての言葉か（「{SELF}」「{BETWEEN}」か人物の label）")
    text: str = Field(description="相談者の発言を、新しい解釈を足さずに短くまとめた言葉（例：「友達と喧嘩しちゃった」→「喧嘩」）")


class Extraction(BaseModel):
    people: list[Person] = Field(description="新しく抜き出した人物")
    notes: list[Note] = Field(description="新しく抜き出した言葉")


def empty_relation_map():
    return {"people": [], "notes": []}


class Reply(NamedTuple):
    """respond の結果"""
    method: str     # 目指すゴール名
    reason: str     # ゴールを変えたときの根拠（変えなかったときは空文字）
    fallback: bool  # ゴール名が一覧に無く既定値（初回は外在化・2回目以降は今のゴール）にしたか
    text: str       # 相談者への応答本文
    relation_map: dict  # このターンの発言を反映した関係の図


def load_prompt(file_name):
    """prompt フォルダにあるファイルを読み込んで、文字列として返す"""
    path = BASE_DIR / "prompt" / file_name
    return path.read_text(encoding="utf-8")


def make_llm(model, temperature):
    """LiteLLM プロキシ経由で、OpenAI 互換の API としてモデルを呼び出す（eval/simulator.py でも使う）"""
    return ChatOpenAI(
        model=model,
        temperature=temperature,
        base_url=os.environ["LITELLM_BASE_URL"],
        api_key=os.environ["LITELLM_API_KEY"],
    )


def build_system_prompt():
    """system.md にゴールの一覧を埋め込む"""
    return load_prompt("system.md").format(
        goal_names="".join(f"「{name}」" for name in methods),
        goal_list="\n".join(f"- {name}：{focus}" for name, focus in methods.items()),
    )


def create_counseling_agent(llm, system_prompt):
    """LLM とシステムプロンプトからエージェントを作る"""
    agent = create_agent(
        model=llm,
        tools=[],  # ツールは使わないので空のリスト
        system_prompt=system_prompt,
        response_format=ToolStrategy(CounselingOutput),  # 出力を CounselingOutput で受け取る
    )
    return agent


def format_conversation_history(conversations):
    """会話のリストを「0. [user] ...」のような番号付きの文字列にする"""
    history = ""
    for idx, conversation in enumerate(conversations):
        history += f"{idx}. {conversation}\n"
    return history


def ask_agent(agent, user_prompt):
    """エージェントにプロンプトを送り、結果を response_format の形（CounselingOutput など）で受け取る"""
    result = agent.invoke(
        {"messages": [{"role": "user", "content": user_prompt}]},
    )
    # 結果は response_format のインスタンス（output.response のように取り出せる）
    return result["structured_response"]


def format_relation_map(relation_map):
    """関係の図をプロンプトに埋め込む文字列にする（「自分：…／…」のように、誰についての言葉かごとに1行）"""
    if not relation_map["people"] and not relation_map["notes"]:
        return "（まだ何もない）"
    targets = [p["label"] for p in relation_map["people"] if p["is_target"]]
    others = [p["label"] for p in relation_map["people"] if not p["is_target"]]
    rows = [(SELF, SELF)] + [(t, f"{t}（当事者）") for t in targets] + [(BETWEEN, BETWEEN)] + [(o, o) for o in others]
    lines = []
    for about, heading in rows:
        texts = [n["text"] for n in relation_map["notes"] if n["about"] == about]
        lines.append(f"{heading}：" + ("／".join(texts) if texts else "（まだない）"))
    return "\n".join(lines)


def merge_extraction(relation_map, extraction):
    """抜き出した人物・言葉のうち、まだ図に無いものを足した新しい図を返す（元の図は変えない）"""
    people = [dict(p) for p in relation_map["people"]]
    notes = [dict(n) for n in relation_map["notes"]]
    labels = {p["label"] for p in people}

    def add_person(label, is_target=False):
        if label and label not in (SELF, BETWEEN) and label not in labels:
            people.append({"label": label, "is_target": is_target})
            labels.add(label)

    for p in extraction.people:
        add_person(p.label.strip(), p.is_target)
    for n in extraction.notes:
        note = {"about": n.about.strip(), "text": n.text.strip()}
        if not note["about"] or not note["text"] or note in notes:
            continue
        add_person(note["about"])  # 言葉にだけ出てきた人物も図に載せる
        notes.append(note)
    return {"people": people, "notes": notes}


SYSTEM_PROMPT = build_system_prompt()
USER_PROMPT_TEMPLATE = load_prompt("user.md")
EXTRACT_PROMPT_TEMPLATE = load_prompt("extract.md")
llm = make_llm(MODEL, TEMPERATURE)
counseling_agent = create_counseling_agent(llm, SYSTEM_PROMPT)
extract_agent = create_agent(model=llm, tools=[], response_format=ToolStrategy(Extraction))


# 会話履歴は、呼び出し側（app.py なら st.session_state、eval なら1会話ごと）が
# LangChain の InMemoryChatMessageHistory として持ち、respond に渡す。
# 相談者の発言（HumanMessage）と応答（AIMessage）が交互に並び、応答の additional_kwargs に
# そのターンの目指すゴール（method）・変更の根拠（reason）・既定値に倒れたか（fallback）・関係の図（relation_map）を残す
def respond(user_input, history, relation_map=None):
    """関係の図に今回の発言から人物・関係を足し、その図と会話履歴（history）を踏まえて
    目指すゴールを決め（2回目以降は見直し）、応答本文も作る。結果を Reply で返し、history に1ターン分を記録する。
    relation_map を省くと、履歴の最後に残っている図を使う"""
    messages = history.messages
    current = messages[-1].additional_kwargs["method"] if messages else None
    if relation_map is None:
        relation_map = messages[-1].additional_kwargs.get("relation_map") if messages else None
        relation_map = relation_map or empty_relation_map()

    # 1. 会話履歴に今回の発言を足す
    conversations = [f"[{'user' if m.type == 'human' else 'assistant'}] {m.content}" for m in messages]
    conversations.append(f"[user] {user_input}")
    conversation_history = format_conversation_history(conversations)

    # 2. 今回の発言から人物と、その人についての言葉を抜き出し、図に足す
    extraction = ask_agent(extract_agent, EXTRACT_PROMPT_TEMPLATE.format(
        relation_map=format_relation_map(relation_map),
        conversation_history=conversation_history,
    ))
    relation_map = merge_extraction(relation_map, extraction)

    # 3. テンプレートに現在の状況（更新した図も含む）を埋め込み、エージェントに送って結果を受け取る
    user_prompt = USER_PROMPT_TEMPLATE.format(
        conversation_history=conversation_history,
        current_turn=len(messages) // 2 + 1,
        current_goal=current or "特になし",
        relation_map=format_relation_map(relation_map),
    )
    output = ask_agent(counseling_agent, user_prompt)

    # 3. ゴール名が一覧のどれかに一致すればそれを使う。しなければ警告を出して既定にする
    method_name = output.next_goal.strip(" 　「」『』*")
    fallback = method_name not in methods
    if fallback:
        print(f"[respond] ゴール名として読めなかったので{current or '外在化'}にします: {output.next_goal!r}")
        method_name = current or "外在化"

    # ゴールを変えなかったときは根拠を持たない
    reason = output.goal_change_reason.strip()
    if not current or method_name == current or reason in ("変更なし", "なし"):
        reason = ""

    # 4. 次のターンに向けて履歴に記録する
    reply = Reply(method_name, reason, fallback, output.response.strip(), relation_map)
    history.add_messages([
        HumanMessage(user_input),
        AIMessage(reply.text, additional_kwargs={
            "method": reply.method, "reason": reply.reason, "fallback": reply.fallback,
            "relation_map": reply.relation_map,
        }),
    ])
    return reply


if __name__ == "__main__":
    # ターミナルで会話する（画面で会話するときは app.py）
    history = InMemoryChatMessageHistory()
    while True:
        reply = respond(input("you: "), history)
        print(f"[goal] {reply.method}" + (f" ({reply.reason})" if reply.reason else ""))
        print(f"[map]\n{format_relation_map(reply.relation_map)}")
        print(f"bot: {reply.text}")
