import os
import re
from typing import NamedTuple

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage
from langchain_openai import ChatOpenAI

load_dotenv()


def make_llm(model, temperature):
    """LiteLLM プロキシ経由で、OpenAI 互換の API としてモデルを呼び出す（eval/simulator.py でも使う）"""
    return ChatOpenAI(
        model=model,
        temperature=temperature,
        base_url=os.environ["LITELLM_BASE_URL"],
        api_key=os.environ["LITELLM_API_KEY"],
    )


# 条件を比べやすくするため temperature は固定する（0 でも出力が毎回同じになるとは限らない）
llm = make_llm("gemini-3.5-flash-lite", temperature=0)

# 初回に、ゴールの判断と応答の生成を1回で行うためのプロンプト。{} の部分は respond が埋める
# {task} には FIRST_TURN_TEMPLATE を埋めたものが入る（2回目以降は NEXT_TURN_TEMPLATE だけを使う）
PROMPT = """
# 役割
あなたは、中学生・高校生の悩み相談に特化した対話型チャットボットです。

# 基本設計
- この対話は、あくまでカウンセリングの入り口です。悩みを解決しきることは目指しません。
- 対話は10ターンを目安に終えます。
- 会話の中で、下のゴールの一覧から「目指すゴール」を1つ定めます。相談者が対話の終わりまでにその状態にたどり着くことが、この対話のゴールです。
- ゴールは、毎ターン行う技法ではありません。対話全体を通して、相談者が最終的にたどり着く状態です。1回の問いでゴールに到達させようとせず、各ターンの問いは、相談者の今の語りから一歩ずつゴールに近づけるものにします。
- 毎ターン、まず目指すゴールを決め（2ターン目以降は見直し）、次にそれを踏まえて相談者への応答を書きます。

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

# ゴールの一覧
{method_list}

# 今回やること
{task}"""


# ゴール名 → focus 文（対話の終わりに相談者がたどり着く状態）。並び順もプロンプトに出る
methods = {
    "外在化": "相談者が、悩みを自分自身の性質や欠点ではなく、自分の外にあるものとして捉えている状態。その問題に自分の言葉で名前をつけ、問題と自分との関係を語れている。",
    "再著述": "相談者が、問題に染まった物語とは別の、自分が大切にしていることに沿ったもう一つの物語を、自分の言葉で語り始めている状態。",
    "リメンバリング": "相談者が、人生にとって大切な人や存在との関わりを思い出し、その関わりが自分にとってどんな意味を持つかを自分の言葉で語れている状態。",
    "例外探し": "相談者が、問題に支配されていなかった例外的な瞬間やうまくいった経験に気づき、それが自分にとってどんな意味を持つかを自分の言葉で語れている状態。",
}

# 初回の「今回やること」。{} の部分は respond が埋める
FIRST_TURN_TEMPLATE = """今回は最初の発言です。次の2つを順に行ってください。
1. 相談者の発言をもとに、この対話で目指すゴールをゴールの一覧から1つ選ぶ。各ゴールの説明を読み、対話の終わりまでに相談者がどの状態にたどり着くことを目指すのが最もふさわしいかで選ぶ。
2. 選んだゴールと、基本設計・基本理念・問いかけの要件を踏まえて、相談者への応答を書く。今回の応答は、ゴールそのものを今すぐ達成させるものではなく、ゴールに向けた最初の一歩にする。

今回の相談者の発言：{user_input}

重要：次の形式だけで書き、説明は書かないでください。応答にはゴール名やゴールの説明を書き写さないでください。
ゴール：（{method_names} のうちどれか1つ）
応答：（相談者への応答の本文）"""

# 2回目以降のプロンプト（memo_山本改.md の文面）。PROMPT は使わず、これだけを送る。{} の部分は respond が埋める
NEXT_TURN_TEMPLATE = """あなたは、中学生・高校生の悩み相談に特化した対話型チャットボットです。下記の「基本設計」「応答方針」「状況」を踏まえて，応答を生成してください．

--------

# 基本方針
- この対話は、あくまでカウンセリングの入り口です。悩みを解決しきることは目指しません
- 対話は，随時推定される「ゴール」を達成するために進めてください．相談者との対話の履歴を踏まえて，一歩ずつゴールに近づける対話を行ってください．
- ゴールの定義は「## ゴール一覧」に記した内容を参照してください
- 対話は10ターンを目安に終えてください
- 対話はナラティブセラピーの考えに基づいてください．なおナラティブセラピーの考え方は「## ナラティブセラピー」を参照してください

##  ゴール一覧
ゴールの種類は{method_names}です．以下，各ゴールの定義です．

{method_list}

## ナラティブセラピー
- ナラティブセラピーは、Michael White と David Epston によって発展した、人が語る「物語」に注目するアプローチです。相談者を「自分の人生の専門家」として尊重します
- ナラティブセラピーにおいて対話は、あらかじめ決まった目的地へ相手を導くものではありません。どこに行き着くかも、どの道を通るかも、相手との会話の中で決まっていくものとして扱います。
- ナラティブセラピーにおいて，相談者の問題は相手そのものではなく、相手とは切り離されたものとして扱います。「問題が問題なのであって、人が問題なのではない」という立場をとります。

## 応答の生成方法
次の手順に従って，応答を生成してください．

1. 「# 状況」に記載した「## 現在のターン」「## 現在のゴール」「## これまでの会話」をもとに，今目指しているゴールが正しいかを見直し，次のゴールを決める
   - 今のゴールを続けるのが基本です。ゴールが達成できていないと判断される場合は，現在のゴールを維持してください．相談者の語りを踏まえて、別のゴールを目指すほうがふさわしいと判断できるときだけゴールを変更してください．
   - 変更するときは、その根拠を、相談者の発言に触れて1文で説明してください
2. ステップ1で見直した「次のゴール」を踏まえて、相談者への応答を書く．その際，「## 制約条件」を満たすように応答を生成してください

## 制約条件
- 口調は基本的にタメ語で話してください．「です・ます」や「ご自身」のような敬語・丁寧な言い方は使わないでください
- 相談者に対して，セラピストであるあなた自身の意見は語らないでください
- 相談者に対して，相手の発言の解釈や問題の解決策，あなたの発言に対する補足説明は語らないでください
- 会話の1〜7ターン目は、問いかけを中心とした応答を生成してください。応答は「受容の1文」+「問い」で構成し、受容の1文の後に問いかけを入れるようにしてください
- 問いかけは相手が1ステップで考えられる問いにする。1つの問いで、考えることを1つだけ尋ねる。
- 会話の8ターン目以降は問いかけをやめ、会話を収束に向かわせる応答を生成してください．相談者がこれまでに語ったことを相談者の言葉で受け止め、問わずに締めくくります。
- 共感を示すのは、受容の1文だけにします。
- 相談者に示す応答の中に，「現在のゴール」や「次のゴール」などを含めないようにしてください
- 出力は「# 出力」のフォーマットに従ってください

-----------

# 状況
## 現在のターン
{turn}ターン目

## 現在のゴール
{method}

## これまでの会話（数字が大きいほど最近の発言です）
{history}

-----------


# 出力
## 次のゴール
%% ここに次のゴールを書いてください

## ゴールを変更した根拠
%% ゴールを変更した場合は，ここに変更の根拠を書いてください
%% 変更しなかった場合は，「変更なし」と書いてください

## 応答（相談者への応答の本文）
%% ここに実際に相談者に見せる返答を書いてください"""


class Reply(NamedTuple):
    """respond の結果。method, reason, fallback, text = respond(...) のように分けても受け取れる"""
    method: str     # 目指すゴール名
    reason: str     # ゴールを変えたときの根拠（変えなかったときは空文字）
    fallback: bool  # ゴール名が読めず既定値（初回は外在化・2回目以降は今のゴール）にしたか
    text: str       # 相談者への応答本文


# 会話履歴は、呼び出し側（app.py なら st.session_state、eval なら1会話ごと）が
# LangChain の InMemoryChatMessageHistory として持ち、respond に渡す。
# 相談者の発言（HumanMessage）と応答（AIMessage）が交互に並び、応答の additional_kwargs に
# そのターンの目指すゴール（method）・変更の根拠（reason）・既定値に倒れたか（fallback）を残す
# 先頭の _ は、このファイルの中だけで使うものという慣習


def _turns(history):
    # 履歴を (相談者の発言, 応答) の組の一覧にする
    messages = history.messages
    return list(zip(messages[::2], messages[1::2]))


def _format_history(turns, user_input):
    # これまでの会話と今回の相談者の発言を「1. （相談者）…」「2. （AI）…」の番号付きの一覧に直す
    lines = []
    for user, ai in turns:
        lines += [f"（相談者）{user.content}", f"（AI）{ai.content}"]
    lines.append(f"（相談者）{user_input}")
    return "\n".join(f"{i}. {line}" for i, line in enumerate(lines, 1))


def _build_prompt(user_input, turns, current):
    # 初回は PROMPT に FIRST_TURN_TEMPLATE を埋めたもの、2回目以降は NEXT_TURN_TEMPLATE を使う
    method_list = "\n".join(f"- {name}：{focus}" for name, focus in methods.items())  # ゴール名と focus 文の一覧
    turn = len(turns) + 1
    if current is None:
        task = FIRST_TURN_TEMPLATE.format(user_input=user_input, method_names="、".join(methods))
        return PROMPT.format(turn=turn, method_list=method_list, task=task)
    return NEXT_TURN_TEMPLATE.format(
        method_names="".join(f"「{name}」" for name in methods),
        method_list=method_list,
        turn=turn,
        method=current,
        history=_format_history(turns, user_input),
    )


def _read_line(answer, label):
    # 初回の「ゴール：…」の行から中身を取り出す。見つからなければ空文字
    match = re.search(rf"^\W*{label}\W*[:：](.*)$", answer, re.MULTILINE)
    return match.group(1).strip(" 　「」『』*") if match else ""


def _read_reply(answer):
    # 初回の「応答：」から最後までを応答本文として取り出す。見つからなければゴールの行を除いた残りを使う
    match = re.search(r"^\W*応答\W*[:：](.*)", answer, re.MULTILINE | re.DOTALL)
    if match:
        return match.group(1).strip()
    print(f"[respond] 応答の行が見つからなかったので、ゴール以外の行を応答にします: {answer[:80]!r}")
    lines = [l for l in answer.splitlines() if not re.match(r"^\W*ゴール\W*[:：]", l)]
    return "\n".join(lines).strip()


def _read_section(answer, heading):
    # 2回目以降の「## 次のゴール」のような見出しから、次の見出しまでの中身を取り出す。見つからなければ空文字
    match = re.search(rf"^#+\s*{heading}.*?$(.*?)(?=^#+\s|\Z)", answer, re.MULTILINE | re.DOTALL)
    return match.group(1).strip() if match else ""


def _parse(answer, current):
    # LLM の答えから (ゴール名, 根拠, 応答本文) を取り出す。初回と2回目以降で出力の形式が違う
    if current is None:
        return _read_line(answer, "ゴール"), "", _read_reply(answer)
    text = _read_section(answer, "応答")
    if not text:
        print(f"[respond] 応答の見出しが見つからなかったので、答え全体を応答にします: {answer[:80]!r}")
        text = answer
    method_name = _read_section(answer, "次のゴール").strip(" 　「」『』*")
    reason = _read_section(answer, "ゴールを変更した根拠")
    return method_name, reason, text


def respond(user_input, history):
    """これまでの会話履歴（history）を踏まえ、1回の呼び出しで目指すゴールを決め（2回目以降は見直し）、応答本文も作る。
    結果を Reply で返し、history に1ターン分を記録する"""
    turns = _turns(history)
    current = turns[-1][1].additional_kwargs["method"] if turns else None

    # プロンプトを1つのメッセージにまとめて送る
    prompt = _build_prompt(user_input, turns, current)
    print(prompt)
    answer = llm.invoke([("human", prompt)]).content.strip()  # AIの答え（前後の空白を掃除）

    # ゴール名が一覧のどれかに一致すればそれを使う。しなければ警告を出して既定にする
    method_name, reason, text = _parse(answer, current)
    fallback = method_name not in methods
    if fallback:
        method_name = current or "外在化"
        print(f"[respond] ゴール名として読めなかったので{method_name}にします: {answer[:80]!r}")

    # ゴールを変えなかったときは根拠を持たない
    if not current or method_name == current or reason in ("変更なし", "なし"):
        reason = ""

    reply = Reply(method_name, reason, fallback, text)
    history.add_messages([
        HumanMessage(user_input),
        AIMessage(reply.text, additional_kwargs={"method": reply.method, "reason": reply.reason, "fallback": reply.fallback}),
    ])
    return reply
