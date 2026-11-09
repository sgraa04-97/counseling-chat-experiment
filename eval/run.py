"""固定の相談ケースを agent.py に流し、構成と出力をまとめて記録する。

使い方:
    uv run python eval/run.py --label "収束要件を追加"
    uv run python eval/run.py --repeat 3 --case haruto_adhd_sim

実行前に、基準の実行（既定は直近の実行）と条件を比べ、変わった条件が2つ以上なら止める。

出力: logs/<日時>_<コミット>[-dirty]/
    config.json   … 実行時の構成（git 情報、モデル、プロンプト全文、手法の focus 文、ケース定義、条件の指紋）
    git.diff      … 未コミットの差分（ある場合のみ）
    results.jsonl … 1行 = 1会話（ケース × 繰り返し）
"""

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import yaml
from langchain_core.chat_history import InMemoryChatMessageHistory

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "logs"
sys.path.insert(0, str(ROOT))

import agent  # noqa: E402  (ROOT を path に足してから読み込む)
from conditions import code_hash, diff_conditions, fingerprint  # noqa: E402
import simulator  # noqa: E402

CODE_FILES = [ROOT / "agent.py", ROOT / "eval" / "simulator.py"]
WATCHED = ["agent.py", "prompt", "eval"]  # 未コミットの変更を確かめる範囲


def git(*args):
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    return result.stdout.strip()


def collect_config(label, cases):
    config = {
        "label": label,
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "git_commit": git("rev-parse", "--short", "HEAD"),
        "git_branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        "git_dirty": bool(git("status", "--porcelain", "--", *WATCHED)),
        "model": agent.llm.model_name,
        "temperature": agent.llm.temperature,
        "system_prompt": agent.SYSTEM_PROMPT,  # prompt/system.md にゴールの一覧を埋めたもの
        "user_prompt_template": agent.USER_PROMPT_TEMPLATE,  # prompt/user.md（毎ターンの状況と出力の指示）
        "extract_prompt": agent.EXTRACT_PROMPT_TEMPLATE,  # prompt/extract.md（関係の図に載せる人物・関係の抜き出し）
        "methods": agent.methods,
        "simulator": {
            "model": simulator.SIM_MODEL,
            "temperature": simulator.SIM_TEMPERATURE,
            "prompt": simulator.SIM_PROMPT,
        },
        "cases": cases,
        "code_hashes": {p.name: code_hash(p) for p in CODE_FILES},
    }
    config["fingerprint"] = fingerprint(config)
    config["system_prompt_hash"] = config["fingerprint"]["system_prompt"]
    return config


def find_baseline(path):
    if path:
        return path
    runs = sorted(p for p in LOGS.iterdir() if (p / "config.json").exists()) if LOGS.exists() else []
    return runs[-1] if runs else None


def check_conditions(config, baseline, allow_multi):
    """基準と比べて変わった条件を表示し、config に記録する。2つ以上なら（allow_multi でなければ）止める"""
    if baseline is None:
        config["baseline"], config["changed"] = None, ["初回"]
        print("基準: なし（初回）")
        return
    base_cfg = json.loads((baseline / "config.json").read_text())
    config["baseline"] = baseline.name
    if "fingerprint" not in base_cfg:
        config["changed"] = ["基準に条件の記録なし"]
        print(f"基準: {baseline.name}（条件の記録がない古い実行なので、比較せずに実行します）")
        return

    changed, notes = diff_conditions(base_cfg["fingerprint"], config["fingerprint"])
    config["changed"] = changed
    print(f"基準: {baseline.name}")
    for note in notes:
        print(f"注意: {note}")
    if not changed:
        print("変わった条件: なし（同じ条件での再実行として記録します）")
        return
    print(f"変わった条件（{len(changed)}個）:")
    for c in changed:
        print(f"  - {c}")
    if len(changed) > 1 and not allow_multi:
        sys.exit("1回の実行で変える条件は1つにしてください。意図的なら --allow-multi を付けてください。")


def run_scripted(case, history, log):
    # 台本どおりに送る（ボットの返答には反応しない）
    return {"turns": [simulator.play_turn(u, history, log) for u in case["turns"]]}


def run_case(case, repeat_index):
    # 会話ごとに空の履歴から始め、履歴が混ざらないようにする
    history = InMemoryChatMessageHistory()

    def log(method_name, reply):
        print(f"  [{case['id']}#{repeat_index}] {method_name}: {reply.replace(chr(10), ' ')[:40]}…")

    if case.get("mode", "scripted") == "simulated":
        return simulator.run_simulated(case, history, log)
    return run_scripted(case, history, log)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default="", help="この実行で何を変えたかのメモ")
    parser.add_argument("--repeat", type=int, default=1, help="各ケースの繰り返し回数")
    parser.add_argument("--case", action="append", help="実行するケース id（複数指定可、省略時は全件）")
    parser.add_argument("--cases-file", default=ROOT / "eval" / "cases2.yml", type=Path)
    parser.add_argument("--baseline", type=Path, help="条件を比べる基準の実行（省略時は直近の実行）")
    parser.add_argument("--allow-multi", action="store_true", help="変わった条件が2つ以上でも実行する")
    parser.add_argument("--allow-dirty", action="store_true", help="未コミットの変更があっても実行する")
    args = parser.parse_args()

    cases = yaml.safe_load(args.cases_file.read_text())
    if args.case:
        cases = [c for c in cases if c["id"] in args.case]
    if not cases:
        sys.exit("実行するケースがありません")

    config = collect_config(args.label, cases)
    if config["git_dirty"] and not args.allow_dirty:
        sys.exit("agent.py か prompt/ か eval/ に未コミットの変更があります。コミットしてから実行してください"
                 "（意図的なら --allow-dirty）。")
    check_conditions(config, find_baseline(args.baseline), args.allow_multi)

    run_name = datetime.now().strftime("%Y%m%d-%H%M%S") + f"_{config['git_commit']}"
    if config["git_dirty"]:
        run_name += "-dirty"
    out_dir = LOGS / run_name
    out_dir.mkdir(parents=True)

    (out_dir / "config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2))
    diff = git("diff", "HEAD", "--", *WATCHED)
    if diff:
        (out_dir / "git.diff").write_text(diff + "\n")

    print(f"出力先: {out_dir.relative_to(ROOT)}")
    with open(out_dir / "results.jsonl", "w") as f:
        for case in cases:
            for i in range(args.repeat):
                record = {"case_id": case["id"], "repeat": i, "mode": case.get("mode", "scripted")}
                try:
                    record.update(run_case(case, i))
                except Exception as e:  # 1会話の失敗で全体を止めない
                    record["error"] = repr(e)
                    print(f"  [{case['id']}#{i}] エラー: {e!r}")
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
                f.flush()


if __name__ == "__main__":
    main()
