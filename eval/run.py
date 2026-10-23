"""固定の相談ケースを dialog.py に流し、構成と出力をまとめて記録する。

使い方:
    uv run python eval/run.py --label "収束要件を追加"
    uv run python eval/run.py --repeat 3 --case friend_conflict

出力: logs/<日時>_<コミット>[-dirty]/
    config.json   … 実行時の構成（git 情報、モデル、システムプロンプト全文、手法の focus 文）
    git.diff      … 未コミットの差分（ある場合のみ）
    results.jsonl … 1行 = 1会話（ケース × 繰り返し）
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import dialog  # noqa: E402  (ROOT を path に足してから読み込む)


def git(*args):
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    return result.stdout.strip()


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def split_output(raw):
    # <notes> と <reply> を分けて取り出す。タグが無ければ全文を reply とみなす
    notes = re.search(r"<notes>(.*?)</notes>", raw, re.S)
    reply = re.search(r"<reply>(.*?)(?:</reply>|$)", raw, re.S)
    return (
        notes.group(1).strip() if notes else None,
        reply.group(1).strip() if reply else raw.strip(),
    )


def collect_config(label):
    return {
        "label": label,
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "git_commit": git("rev-parse", "--short", "HEAD"),
        "git_branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        "git_dirty": bool(git("status", "--porcelain", "--", "dialog.py")),
        "model": dialog.llm.model_name,
        "temperature": dialog.llm.temperature,
        "system_prompt_hash": sha(dialog.SYSTEM_PROMPT),
        "system_prompt": dialog.SYSTEM_PROMPT,
        "methods": dialog.methods,
    }


def run_case(case, repeat_index):
    # 会話ごとに新しい session_id を使い、履歴が混ざらないようにする
    session_id = f"eval-{uuid.uuid4()}"
    turns = []
    for user_input in case["turns"]:
        method_name = dialog.choose_method(user_input)
        raw = dialog.get_response(user_input, dialog.methods[method_name], session_id)
        notes, reply = split_output(raw)
        turns.append({
            "user": user_input,
            "method": method_name,
            "notes": notes,
            "reply": reply,
            "raw": raw,
        })
        print(f"  [{case['id']}#{repeat_index}] {method_name}: {reply.replace(chr(10), ' ')[:40]}…")
    return turns


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default="", help="この実行で何を変えたかのメモ")
    parser.add_argument("--repeat", type=int, default=1, help="各ケースの繰り返し回数")
    parser.add_argument("--case", action="append", help="実行するケース id（複数指定可、省略時は全件）")
    parser.add_argument("--cases-file", default=ROOT / "eval" / "cases.yaml", type=Path)
    args = parser.parse_args()

    cases = yaml.safe_load(args.cases_file.read_text())
    if args.case:
        cases = [c for c in cases if c["id"] in args.case]
    if not cases:
        sys.exit("実行するケースがありません")

    config = collect_config(args.label)
    run_name = datetime.now().strftime("%Y%m%d-%H%M%S") + f"_{config['git_commit']}"
    if config["git_dirty"]:
        run_name += "-dirty"
    out_dir = ROOT / "logs" / run_name
    out_dir.mkdir(parents=True)

    (out_dir / "config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2))
    diff = git("diff", "HEAD", "--", "dialog.py")
    if diff:
        (out_dir / "git.diff").write_text(diff + "\n")

    print(f"出力先: {out_dir.relative_to(ROOT)}")
    with open(out_dir / "results.jsonl", "w") as f:
        for case in cases:
            for i in range(args.repeat):
                record = {"case_id": case["id"], "repeat": i}
                try:
                    record["turns"] = run_case(case, i)
                except Exception as e:  # 1会話の失敗で全体を止めない
                    record["error"] = repr(e)
                    print(f"  [{case['id']}#{i}] エラー: {e!r}")
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
                f.flush()


if __name__ == "__main__":
    main()
