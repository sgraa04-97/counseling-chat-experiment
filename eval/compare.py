"""2つの実行結果を並べた Markdown を作る。1つだけ渡すとその実行の中身を読みやすくする。

使い方:
    uv run python eval/compare.py logs/<実行A> logs/<実行B>
    uv run python eval/compare.py logs/<実行>   # 1回分だけ表示
    uv run python eval/compare.py --latest      # 直近2回を比較（1回しか無ければその1回を表示）

出力: logs/compare_<A>__<B>.md または logs/show_<実行>.md
"""

import argparse
import difflib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "logs"


def load_run(path):
    config = json.loads((path / "config.json").read_text())
    records = [json.loads(line) for line in (path / "results.jsonl").read_text().splitlines() if line]
    return config, {(r["case_id"], r["repeat"]): r for r in records}


def quote(text):
    return "\n".join("> " + line for line in (text or "（なし）").splitlines())


def config_section(a_name, a_cfg, b_name, b_cfg):
    lines = ["## 構成の違い", ""]
    for key in ["label", "git_commit", "git_dirty", "model", "temperature", "system_prompt_hash"]:
        mark = "" if a_cfg.get(key) == b_cfg.get(key) else " ⚠️"
        lines.append(f"- **{key}**: `{a_cfg.get(key)}` → `{b_cfg.get(key)}`{mark}")
    lines.append("")

    prompt_diff = list(difflib.unified_diff(
        a_cfg["system_prompt"].splitlines(), b_cfg["system_prompt"].splitlines(),
        fromfile=a_name, tofile=b_name, lineterm="",
    ))
    lines += ["### システムプロンプトの差分", "", "```diff", *(prompt_diff or ["（変更なし）"]), "```", ""]

    changed = [k for k in a_cfg["methods"].keys() | b_cfg["methods"].keys()
               if a_cfg["methods"].get(k) != b_cfg["methods"].get(k)]
    if changed:
        lines.append("### focus 文が変わった手法")
        lines += [f"- {k}" for k in changed]
        lines.append("")
    return lines


def method_section(a_recs, b_recs):
    def count(recs):
        return Counter(t["method"] for r in recs.values() for t in r.get("turns", []))

    def fallbacks(recs):
        # method_fallback を記録する前のログでは「記録なし」とする
        turns = [t for r in recs.values() for t in r.get("turns", [])]
        if not any("method_fallback" in t for t in turns):
            return "記録なし"
        return sum(1 for t in turns if t.get("method_fallback"))

    a_count, b_count = count(a_recs), count(b_recs)
    lines = ["## 選ばれた手法の分布", "", "| 手法 | A | B |", "|---|---|---|"]
    for m in sorted(a_count.keys() | b_count.keys()):
        lines.append(f"| {m} | {a_count[m]} | {b_count[m]} |")
    lines.append(f"| （うち既定値の外在化） | {fallbacks(a_recs)} | {fallbacks(b_recs)} |")
    lines.append("")
    return lines


def conversation_section(a_recs, b_recs):
    lines = ["## 会話ごとの比較", ""]
    for key in sorted(a_recs.keys() | b_recs.keys()):
        case_id, repeat = key
        lines += [f"### {case_id} #{repeat}", ""]
        a_turns = a_recs.get(key, {}).get("turns", [])
        b_turns = b_recs.get(key, {}).get("turns", [])
        for side, rec in [("A", a_recs.get(key)), ("B", b_recs.get(key))]:
            if rec is None:
                lines += [f"*{side} にはこの会話がありません*", ""]
            elif "error" in rec:
                lines += [f"*{side} はエラー: `{rec['error']}`*", ""]

        for i in range(max(len(a_turns), len(b_turns))):
            a = a_turns[i] if i < len(a_turns) else {}
            b = b_turns[i] if i < len(b_turns) else {}
            lines += [
                f"#### ターン {i + 1}",
                f"**相談者**: {a.get('user') or b.get('user')}",
                "",
                f"**A**（{a.get('method', '-')}）",
                quote(a.get("reply")),
                "",
                f"**B**（{b.get('method', '-')}）",
                quote(b.get("reply")),
                "",
            ]
            if a.get("notes") or b.get("notes"):
                lines += [
                    "<details><summary>notes</summary>",
                    "",
                    "A:", "```", a.get("notes") or "（なし）", "```",
                    "B:", "```", b.get("notes") or "（なし）", "```",
                    "</details>",
                    "",
                ]
    return lines


def show_run(path):
    config, records = load_run(path)
    lines = [f"# 実行: `{path.name}`", ""]
    for key in ["label", "timestamp", "git_commit", "git_dirty", "model", "temperature", "system_prompt_hash"]:
        lines.append(f"- **{key}**: `{config.get(key)}`")
    lines += ["", "<details><summary>システムプロンプト</summary>", "", "```", config["system_prompt"], "```", "</details>", ""]

    for (case_id, repeat), rec in sorted(records.items()):
        lines += [f"## {case_id} #{repeat}", ""]
        if "error" in rec:
            lines += [f"*エラー: `{rec['error']}`*", ""]
        for i, t in enumerate(rec.get("turns", [])):
            lines += [
                f"### ターン {i + 1}（{t['method']}）",
                f"**相談者**: {t['user']}",
                "",
                quote(t["reply"]),
                "",
            ]
            if t.get("notes"):
                lines += ["<details><summary>notes</summary>", "", "```", t["notes"], "```", "</details>", ""]

    out = LOGS / f"show_{path.name}.md"
    out.write_text("\n".join(lines))
    print(f"出力: {out.relative_to(ROOT)}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("runs", nargs="*", type=Path, help="比較する2つ（または表示する1つ）の実行ディレクトリ")
    parser.add_argument("--latest", action="store_true", help="直近2回の実行を比較する")
    args = parser.parse_args()

    if args.latest:
        runs = sorted(p for p in LOGS.iterdir() if (p / "results.jsonl").exists())[-2:]
    else:
        runs = args.runs
    if len(runs) == 1:
        show_run(runs[0])
        return
    if len(runs) != 2:
        parser.error("実行ディレクトリを1つか2つ指定してください")

    a_path, b_path = runs
    a_cfg, a_recs = load_run(a_path)
    b_cfg, b_recs = load_run(b_path)

    lines = [f"# 比較: A = `{a_path.name}` / B = `{b_path.name}`", ""]
    lines += config_section(a_path.name, a_cfg, b_path.name, b_cfg)
    lines += method_section(a_recs, b_recs)
    lines += conversation_section(a_recs, b_recs)

    out = LOGS / f"compare_{a_path.name}__{b_path.name}.md"
    out.write_text("\n".join(lines))
    print(f"出力: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
