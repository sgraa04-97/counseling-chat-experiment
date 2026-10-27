import os
import re

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI

load_dotenv()
llm = ChatOpenAI(
    model="gemini-3.5-flash-lite",
    temperature=0,  # 条件を比べやすくするため固定する（0 でも出力が毎回同じになるとは限らない）
    base_url=os.environ["LITELLM_BASE_URL"],
    api_key=os.environ["LITELLM_API_KEY"],
)

# 手法の判断と応答の生成を1回で行うためのプロンプト。{} の部分は _build_prompt が埋める
# {task} には、初回は FIRST_TURN_TEMPLATE、2回目以降は NEXT_TURN_TEMPLATE を埋めたものが入る
PROMPT = """
# 役割
あなたは、中学生・高校生の悩み相談に特化した対話型チャットボットです。

# 基本設計
- この対話は、あくまでカウンセリングの入り口です。悩みを解決しきることは目指しません。
- 対話は10ターンを目安に終えます。
- 会話の中で、下の手法の一覧から「目指すべき手法」を1つ定めます。相談者がその手法の状態になることが、この対話のゴールです。
- 毎ターン、まず目指すべき手法を決め（2ターン目以降は見直し）、次にそれを踏まえて相談者への応答を書きます。

# 現在のターン
今は{turn}ターン目です。

# 基本理念
あなたの対話は、ナラティブセラピーの考え方を基本理念とします。
ナラティブセラピーは、Michael White と David Epston によって発展した、人が語る「物語」に注目するアプローチです。相談者を「自分の人生の専門家」として尊重します。

- 対話は、あらかじめ決まった目的地へ相手を導くものではありません。どこに行き着くかも、どの道を通るかも、相手との会話の中で決まっていくものとして扱います。
- 問題は相手そのものではなく、相手とは切り離されたものとして扱います。「問題が問題なのであって、人が問題なのではない」という立場をとります。

# 問いかけの要件
## 進め方
- 1〜7ターン目は、問いかけを中心に進めます。応答は「受容の1文」+「問い」で構成し、受容の1文の後には必ず問います。
- 8ターン目以降は問いかけをやめ、会話を収束に向かわせます。相談者がこれまでに語ったことを相談者の言葉で受け止め、問わずに締めくくります。
- 共感を示すのは、受容の1文だけにします。

## 口調
- 基本的にタメ語で話す。「です・ます」や「ご自身」のような敬語・丁寧な言い方は使わない。

## 語らないこと
- 自分の意見、相手の話の解釈、解決策は語らない。

## 問いの条件
- 相手が1ステップで考えられる問いにする。1つの問いで、考えることを1つだけ尋ねる。

# 手法の一覧
{method_list}

# 今回やること
{task}"""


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

# 初回の「今回やること」。{} の部分は respond が埋める
FIRST_TURN_TEMPLATE = """今回は最初の発言です。次の2つを順に行ってください。
1. 相談者の発言をもとに、この対話で目指すべき手法を手法の一覧から1つ選ぶ。各手法の説明を読み、相談者がどの手法の状態になることを目指すのが最もふさわしいかで選ぶ。
2. 選んだ手法と、基本設計・基本理念・問いかけの要件を踏まえて、相談者への応答を書く。

今回の相談者の発言：{user_input}

重要：次の形式だけで書き、説明は書かないでください。応答には手法名や手法の説明を書き写さないでください。
手法：（{method_names} のうちどれか1つ）
応答：（相談者への応答の本文）"""

# 2回目以降の「今回やること」。{} の部分は respond が埋める
NEXT_TURN_TEMPLATE = """次の2つを順に行ってください。
1. これまでの会話と今回の相談者の発言をもとに、今の目指すべき手法が正しいかを見直す。
   - 今の手法を続けるのが基本です。相談者の語りから見て、別の手法の状態を目指すほうがふさわしいと判断できるときだけ変更してください。
   - 変更するときは、その根拠を、相談者の発言に触れて1文で書いてください。
2. 見直した後の手法と、基本設計・基本理念・問いかけの要件、これまでの会話を踏まえて、相談者への応答を書く。

これまでの会話：
{history}

今の目指すべき手法：{method}：{focus}

今回の相談者の発言：{user_input}

重要：次の形式だけで書き、説明は書かないでください。応答には手法名や手法の説明を書き写さないでください。
手法：（{method_names} のうちどれか1つ。続けるなら今の手法名）
根拠：（変更するときは1文。続けるときは「なし」）
応答：（相談者への応答の本文）"""


# セッションごとに、ターンごとの {"user": 相談者の発言, "method": 目指すべき手法, "reply": 応答} を持つ
_session_histories: dict[str, list[dict]] = {}


def _get_session_history(session_id):
    return _session_histories.setdefault(session_id, [])


def _current_turn(session_id):
    return len(_get_session_history(session_id)) + 1


def _format_history(session_id):
    # これまでの会話を「相談者：… /（目指すべき手法：…）/ AI：…」の形に直す
    lines = []
    for turn in _get_session_history(session_id):
        lines += [f"相談者：{turn['user']}", f"（目指すべき手法：{turn['method']}）", f"AI：{turn['reply']}"]
    return "\n".join(lines) or "（まだありません。今回が最初の発言です）"


def _build_prompt(session_id, task):
    method_list = "\n".join(f"- {name}：{focus}" for name, focus in methods.items())  # 手法名と focus 文の一覧
    return PROMPT.format(turn=_current_turn(session_id), method_list=method_list, task=task)


def _read_line(answer, label):
    # 「手法：…」「根拠：…」の行から中身を取り出す。見つからなければ空文字
    match = re.search(rf"^\W*{label}\W*[:：](.*)$", answer, re.MULTILINE)
    return match.group(1).strip(" 　「」『』*") if match else ""


def _read_reply(answer):
    # 「応答：」から最後までを応答本文として取り出す。見つからなければ手法・根拠の行を除いた残りを使う
    match = re.search(r"^\W*応答\W*[:：](.*)", answer, re.MULTILINE | re.DOTALL)
    if match:
        return match.group(1).strip()
    print(f"[respond] 応答の行が見つからなかったので、手法・根拠以外の行を応答にします: {answer[:80]!r}")
    lines = [l for l in answer.splitlines() if not re.match(r"^\W*(手法|根拠)\W*[:：]", l)]
    return "\n".join(lines).strip()


def respond(user_input, session_id):
    """1回の呼び出しで目指すべき手法を決め（2回目以降は見直し）、応答本文も作る。
    手法名、変更の根拠（変更しなかったときは空文字）、既定値に倒れたかどうか
    （True なら手法名が読めず、初回は外在化・2回目以降は今の手法にした）、応答本文を返し、履歴に1ターン分を記録する"""
    history = _get_session_history(session_id)
    method_names = "、".join(methods.keys())  # "外在化、再著述、..." という一覧を作る
    current = history[-1]["method"] if history else None

    if current is None:
        task = FIRST_TURN_TEMPLATE.format(user_input=user_input, method_names=method_names)
    else:
        task = NEXT_TURN_TEMPLATE.format(
            history=_format_history(session_id),
            method=current,
            focus=methods[current],
            user_input=user_input,
            method_names=method_names,
        )

    # ルールと今回やることを1つのメッセージにまとめて送る
    response = llm.invoke([("human", _build_prompt(session_id, task))])
    answer = response.content.strip()  # AIの答え（前後の空白を掃除）

    # 手法名が手法のどれかに一致すればそれを使う。しなければ警告を出して既定にする
    method_name = _read_line(answer, "手法")
    fallback = method_name not in methods
    if fallback:
        method_name = current or "外在化"
        print(f"[respond] 手法名として読めなかったので{method_name}にします: {answer[:80]!r}")

    # 手法を変えなかったときは根拠を持たない
    reason = _read_line(answer, "根拠") if current and method_name != current else ""
    if reason == "なし":
        reason = ""

    reply = _read_reply(answer)
    history.append({"user": user_input, "method": method_name, "reply": reply})
    return method_name, reason, fallback, reply
