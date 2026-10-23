"""LLM に相談者を演じさせ、ボットの返答に応じて次の発言を作る。

cases.yaml の mode: simulated のケースで使う。相談者 LLM に渡すのはボットの <reply> だけで、
<notes> や選ばれた手法名は見せない。
"""

import os

from langchain_openai import ChatOpenAI

import dialog

SIM_MODEL = "gemini-3.5-flash-lite"
SIM_TEMPERATURE = 0.7  # 0 にすると毎回同じ相談者になり、--repeat の意味が薄れるため少し揺らす
END_MARK = "[終了]"

SIM_PROMPT = """あなたは、悩み相談チャットに相談しに来た中学生・高校生を演じます。相手は AI の相談相手です。

# あなたの設定
{persona}

# 聞かれたら答えてよいこと
{facts}

# 具体的に聞かれたときだけ話すこと
{hidden}

# 話し方
- 設定の人物として話し、AI であることや演技であることには触れない。
- 相手の問いに答える。聞かれていないことを自分から話し始めない。
- 「具体的に聞かれたときだけ話すこと」は、相手の問いがその内容に近づいたときだけ話す。
- 1回の発言は1〜2文。中高生らしい話し言葉で話す。
- 設定にないことを聞かれたら、設定と矛盾しない範囲で自然に答える。わからなければ「わからない」と言ってよい。
- 話したいことを話し終えた、または相談をやめたいと感じたら、発言の最後に「{end_mark}」と付ける。

# これまでの会話
{transcript}

相談相手の最後の発言に、あなたとして返してください。発言だけを出力してください。"""

sim_llm = ChatOpenAI(
    model=SIM_MODEL,
    temperature=SIM_TEMPERATURE,
    base_url=os.environ["LITELLM_BASE_URL"],
    api_key=os.environ["LITELLM_API_KEY"],
)


def _bullets(items):
    return "\n".join(f"- {item}" for item in items) or "（なし）"


def next_utterance(case, turns):
    """これまでのターンを踏まえた相談者の次の発言と、相談者が会話を終えたかどうかを返す"""
    transcript = "\n".join(f"あなた：{t['user']}\n相談相手：{t['reply']}" for t in turns)
    prompt = SIM_PROMPT.format(
        persona=case["persona"],
        facts=_bullets(case.get("facts", [])),
        hidden=_bullets(h["text"] for h in case.get("hidden", [])),
        end_mark=END_MARK,
        transcript=transcript,
    )
    text = sim_llm.invoke([("human", prompt)]).content.strip()
    ended = END_MARK in text
    return text.replace(END_MARK, "").strip(), ended


def play_turn(user_input, session_id, log):
    """相談者の発言1つに対して手法を選んで返答させ、1ターン分の記録を返す（台本ケースでも使う）"""
    method_name, fallback = dialog.choose_method(user_input, session_id)
    raw = dialog.get_response(user_input, dialog.methods[method_name], session_id)
    notes, reply = dialog.split_output(raw)
    log(method_name, reply)
    return {
        "user": user_input,
        "method": method_name,
        "method_fallback": fallback,
        "notes": notes,
        "reply": reply,
        "raw": raw,
    }


def run_simulated(case, session_id, log):
    """opening から始め、相談者が [終了] と言うか max_turns に達するまで会話する"""
    turns = []
    user_input = case["opening"]
    end_reason = "max_turns"
    closing = None
    while True:
        turns.append(play_turn(user_input, session_id, log))
        if len(turns) >= case.get("max_turns", 10):
            break
        user_input, ended = next_utterance(case, turns)
        if ended:
            # 終わりの一言はボットに送らず、記録だけ残す
            end_reason = "相談者が終了"
            closing = user_input or None
            break
    return {"turns": turns, "end_reason": end_reason, "closing": closing}
