"""負荷テスト B：本物の LLM と画像の API（LiteLLM プロキシ）に、N 人分の会話を同時に送り、待ち時間と失敗（429 など）を数える。

アプリと同じ関数（agent.respond と visualizer.update_illustration）を、アプリと同じ形で呼ぶ：
1人あたり --turns 回送り、3回目ごとに返事と並行してイラストを描く（群3と同じ。いちばん重い）。
本物の API を呼ぶので費用がかかる。呼ぶ回数は、始める前に表示して確認を求める。

使い方（README の「負荷テスト」を参照）:
    uv run python loadtest/llm_load.py --users 10
    uv run python loadtest/llm_load.py --users 20 --turns 3

結果は画面に要約を出し、1回ずつの詳細を loadtest/results/llm_<日時>.json に保存する。
"""

import argparse
import json
import os
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
if os.environ.get("LOAD_TEST_FAKE_LLM") == "1":
    sys.exit("LOAD_TEST_FAKE_LLM=1 だと偽物の API を測ってしまいます。外してから実行してください。")

from langchain_core.chat_history import InMemoryChatMessageHistory  # noqa: E402
from langchain_core.messages import HumanMessage  # noqa: E402

import agent  # noqa: E402
import visualizer  # noqa: E402

RESULTS_DIR = Path(__file__).parent / "results"

MESSAGES = [
    "部活の同期と意見が合わなくて、最近話しかけづらくなっています。",
    "前に練習のやり方で言い合いになってから、なんとなく避けられている気がします。",
    "本当は仲直りしたいけど、自分から話しかけるのが怖いです。",
    "向こうがどう思っているのか分からなくて、ずっと考えてしまいます。",
    "周りの部員にも気を使わせている気がして、申し訳ないです。",
    "どう声をかければいいのか、少し整理できてきた気がします。",
]

print_lock = threading.Lock()


def kind_of_error(e):
    """失敗の種類。429（混みすぎ・上限）、時間切れ、それ以外に分ける"""
    text = f"{type(e).__name__} {e}"
    if "429" in text or "RateLimit" in text or "rate limit" in text.lower():
        return "429"
    if "Timeout" in text or "timed out" in text.lower():
        return "timeout"
    return "other"


def timed(fn, *args):
    """fn を呼び、(結果, 秒数, エラー) を返す"""
    start = time.perf_counter()
    try:
        return fn(*args), time.perf_counter() - start, None
    except Exception as e:
        return None, time.perf_counter() - start, e


def run_user(user_no, start_delay, turns):
    """1人分の会話を送る。1回ずつの呼び出しの結果を返す"""
    time.sleep(start_delay)
    history = InMemoryChatMessageHistory()
    previous_image = None
    calls = []
    for turn in range(1, turns + 1):
        text = MESSAGES[(turn - 1) % len(MESSAGES)]
        image_future = None
        if turn % visualizer.ILLUSTRATION_EVERY == 0:
            executor = ThreadPoolExecutor(max_workers=1)
            image_future = executor.submit(timed, visualizer.update_illustration,
                                           [*history.messages, HumanMessage(text)], previous_image)
            executor.shutdown(wait=False)
        reply, seconds, error = timed(agent.respond, text, history)
        calls.append({"user": user_no, "turn": turn, "kind": "reply", "seconds": round(seconds, 2),
                      "error": None if error is None else kind_of_error(error),
                      "detail": None if error is None else f"{type(error).__name__}: {str(error)[:300]}"})
        if image_future:
            illustration, seconds, error = image_future.result()
            call = {"user": user_no, "turn": turn, "kind": "illustration", "seconds": round(seconds, 2),
                    "error": None if error is None else kind_of_error(error),
                    "detail": None if error is None else f"{type(error).__name__}: {str(error)[:300]}"}
            if illustration:
                previous_image = illustration.image
                call.update(redrawn=illustration.redrawn, plan_seconds=round(illustration.plan_seconds, 2),
                            draw_seconds=round(illustration.draw_seconds or 0, 2))
            calls.append(call)
        with print_lock:
            last = calls[-1]
            print(f"  user{user_no:02d} {turn}回目 {last['kind']}: "
                  f"{'失敗 ' + last['error'] if last['error'] else 'OK'}（{last['seconds']}秒）", flush=True)
        if reply is None:
            break  # 返事が来なければ、アプリでも先へ進めない
    return calls


def summarize(calls):
    for kind, name in [("reply", "返事"), ("illustration", "イラスト（判断＋描画）")]:
        rows = [c for c in calls if c["kind"] == kind]
        if not rows:
            continue
        ok = [c["seconds"] for c in rows if not c["error"]]
        errors = {}
        for c in rows:
            if c["error"]:
                errors[c["error"]] = errors.get(c["error"], 0) + 1
        line = f"{name}: 成功 {len(ok)}/{len(rows)}"
        if ok:
            line += f"、中央値 {statistics.median(ok):.1f}秒 / 最大 {max(ok):.1f}秒"
        if errors:
            line += "、失敗 " + "、".join(f"{k} {v}回" for k, v in errors.items())
        print(line)
        draws = [c["draw_seconds"] for c in rows if c.get("redrawn") and c.get("draw_seconds")]
        if draws:
            print(f"  うち描画: 中央値 {statistics.median(draws):.1f}秒 / 最大 {max(draws):.1f}秒（描き直し {len(draws)}回）")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--users", type=int, default=10, help="同時に会話する人数")
    parser.add_argument("--turns", type=int, default=3, help="1人が送る回数（3回目ごとにイラストも描く）")
    parser.add_argument("--ramp", type=float, default=5, help="全員が始めるまでの秒数")
    parser.add_argument("--yes", action="store_true", help="確認を聞かずに始める")
    args = parser.parse_args()

    n_images = args.users * (args.turns // visualizer.ILLUSTRATION_EVERY)
    print(f"返事のモデル {agent.MODEL}、画像のモデル {visualizer.IMAGE_MODEL}")
    print(f"{args.users}人 × {args.turns}回：返事 {args.users * args.turns}回、"
          f"イラストの判断 {n_images}回、画像の生成 最大{n_images}回（本物の API。費用がかかります）")
    if not args.yes and input("始めますか？ [y/N] ").strip().lower() != "y":
        return

    delays = [i * args.ramp / max(1, args.users - 1) if args.users > 1 else 0 for i in range(args.users)]
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.users) as pool:
        results = list(pool.map(run_user, range(1, args.users + 1), delays, [args.turns] * args.users))
    calls = [c for user_calls in results for c in user_calls]

    print(f"\n{args.users}人、全体 {time.perf_counter() - started:.0f}秒")
    summarize(calls)
    RESULTS_DIR.mkdir(exist_ok=True)
    path = RESULTS_DIR / f"llm_{datetime.now():%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps({"users": args.users, "turns": args.turns, "model": agent.MODEL,
                                "image_model": visualizer.IMAGE_MODEL, "calls": calls}, ensure_ascii=False, indent=2))
    print(f"詳細: {path}")


if __name__ == "__main__":
    main()
