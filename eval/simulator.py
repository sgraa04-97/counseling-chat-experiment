"""LLM に相談者を演じさせ、ボットの返答に応じて次の発言を作る。

cases2.yml の mode: simulated のケースで使う。相談者 LLM に渡すのはボットの返答だけで、
目指すゴールやその根拠は見せない。
"""

import agent

SIM_MODEL = "gemini-3.5-flash-lite"
SIM_TEMPERATURE = 0.7  # 0 にすると毎回同じ相談者になり、--repeat の意味が薄れるため少し揺らす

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

# これまでの会話
{transcript}

相談相手の最後の発言に、あなたとして返してください。発言だけを出力してください。"""

sim_llm = agent.make_llm(SIM_MODEL, SIM_TEMPERATURE)


def _bullets(items):
    return "\n".join(f"- {item}" for item in items) or "（なし）"


def next_utterance(case, turns):
    """これまでのターンを踏まえた相談者の次の発言を返す"""
    transcript = "\n".join(f"あなた：{t['user']}\n相談相手：{t['reply']}" for t in turns)
    prompt = SIM_PROMPT.format(
        persona=case["persona"],
        facts=_bullets(case.get("facts", [])),
        hidden=_bullets(h["text"] for h in case.get("hidden", [])),
        transcript=transcript,
    )
    return sim_llm.invoke([("human", prompt)]).content.strip()


def play_turn(user_input, history, log):
    """相談者の発言1つに対してゴールの判断と返答を行い、1ターン分の記録を返す（台本ケースでも使う）"""
    reply = agent.respond(user_input, history)
    log(reply.method, reply.text)
    return {
        "user": user_input,
        "method": reply.method,
        "reason": reply.reason,
        "method_fallback": reply.fallback,
        "reply": reply.text,
        "relation_map": reply.relation_map,
    }


def run_simulated(case, history, log):
    """opening から始め、max_turns に達するまで会話する（相談者からは会話を終えない）"""
    turns = []
    user_input = case["opening"]
    while True:
        turns.append(play_turn(user_input, history, log))
        if len(turns) >= case.get("max_turns", 10):
            break
        user_input = next_utterance(case, turns)
    return {"turns": turns}
