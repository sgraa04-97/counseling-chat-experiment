"""ユーザ実験の設定：3つの群、チャットの終わり方、完了コード、群の割り当て。

群どうしの違いは「応答の作り方（プロンプト）」と「イラストの有無」だけにし、
画面・操作の流れ・記録の処理は3群で共通にする（app.py は CONDITIONS を見て切り替えるだけ）。
"""

import os
import random
from typing import Callable, NamedTuple

import agent
import visualizer

# どのバージョンのアプリで実施したか。participants と chat_sessions の config に残す。
# 本番の途中でプロンプトや画面を変えたら上げる
# 負荷テストで応答を偽物にしているときは load-test にして、本番の記録と分ける
EXPERIMENT_VERSION = "load-test" if agent.load_test.ENABLED else "exp-1"

# デモ（負荷テストなど、本物の参加者ではない記録）か。participants と chat_sessions の is_demo に残す。
# 群の割り当てと閲覧サイトの結果では、デモと本物を混ぜない
IS_DEMO = agent.load_test.ENABLED


class Condition(NamedTuple):
    name: str            # 記録と閲覧サイトに出す名前（参加者には見せない）
    respond: Callable    # 応答関数。(user_input, history) -> agent.Reply
    illustration: bool   # 振り返りのイラストを描くか


CONDITIONS = {
    1: Condition("ベースライン", agent.respond_baseline, False),
    2: Condition("ナラティブ", agent.respond, False),
    3: Condition("ナラティブ＋イラスト", agent.respond, True),
}

# チャットの終わり方（ターン数で区切る。時間で区切ると、イラストを描く間入力できない群3だけ話せる回数が減るため）
# MAX_TURNS 回話すと入力できなくなり、「事後アンケートに進む」が出る（それまでは参加者からチャットを終えられない）
MAX_TURNS = 15

# 終了画面に出す、全員共通の完了コードと参加確認フォームの URL（Secrets / .env に書く）
COMPLETION_CODE = os.environ.get("COMPLETION_CODE", "")
CONFIRMATION_FORM_URL = os.environ.get("CONFIRMATION_FORM_URL", "")


def assignable_conditions():
    """割り当てる候補の群。環境変数 ASSIGN_CONDITIONS（例："3" や "2,3"）で絞れる。
    途中でやめた人が出て群の人数に偏りが出たとき、追加募集の間だけ特定の群に入れるのに使う"""
    value = os.environ.get("ASSIGN_CONDITIONS", "").strip()
    if not value:
        return list(CONDITIONS)
    conditions = [int(c) for c in value.split(",")]
    unknown = set(conditions) - set(CONDITIONS)
    if unknown:
        raise ValueError(f"ASSIGN_CONDITIONS に無い群があります: {sorted(unknown)}")
    return conditions


def assign_condition(counts):
    """割り当て済みの人数（{群: 人数}）が一番少ない群を返す。同じ人数の群が複数あるときはランダムに選ぶ"""
    candidates = assignable_conditions()
    fewest = min(counts.get(c, 0) for c in candidates)
    return random.choice([c for c in candidates if counts.get(c, 0) == fewest])


def condition_config(condition):
    """その群で実際に使う設定。chat_sessions の config に残す（群1・群2にはイラストの設定を入れない）"""
    c = CONDITIONS[condition]
    config = {
        "experiment_version": EXPERIMENT_VERSION,
        "is_demo": IS_DEMO,
        "condition": condition,
        "condition_name": c.name,
        "max_turns": MAX_TURNS,
        "model": agent.llm.model_name,
        "temperature": agent.llm.temperature,
    }
    if c.respond is agent.respond_baseline:
        config["system_prompt"] = agent.BASELINE_SYSTEM_PROMPT
    else:
        config |= {
            "system_prompt": agent.SYSTEM_PROMPT,
            "user_prompt_template": agent.USER_PROMPT_TEMPLATE,
            "methods": agent.methods,
        }
    if c.illustration:
        config["illustration"] = {
            "every": visualizer.ILLUSTRATION_EVERY,
            "image_model": visualizer.IMAGE_MODEL,
            "image_size": visualizer.IMAGE_SIZE,
            "image_quality": visualizer.IMAGE_QUALITY,
            "system_prompt": visualizer.SYSTEM_PROMPT,
            "user_prompt_template": visualizer.USER_PROMPT_TEMPLATE,
        }
    return config
