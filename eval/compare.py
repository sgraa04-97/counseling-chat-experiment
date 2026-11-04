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
import re
from collections import Counter
from pathlib import Path

from conditions import diff_conditions

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "logs"


def load_run(path):
    config = json.loads((path / "config.json").read_text())
    records = [json.loads(line) for line in (path / "results.jsonl").read_text().splitlines() if line]
    return config, {(r["case_id"], r["repeat"]): r for r in records}


def quote(text):
    return "\n".join("> " + line for line in (text or "（なし）").splitlines())


def ending(rec):
    # 相談者 LLM のケースの終わり方（台本ケースでは空文字）
    if not rec or not rec.get("end_reason"):
        return ""
    closing = f"（終わりの一言: {rec['closing']}）" if rec.get("closing") else ""
    return f"{rec['end_reason']}{closing}"


def turn_record(turn):
    # 記録係があった頃の実行の記録（さらに前の実行では notes）。今の実行には無い
    return turn.get("record") or turn.get("notes")


def conditions_section(a_name, a_cfg, b_name, b_cfg):
    lines = ["## 変わった条件", ""]
    if "fingerprint" not in a_cfg or "fingerprint" not in b_cfg:
        return lines + ["*条件の記録がない古い実行を含むため、比べられません（下の「構成の違い」を見てください）*", ""]
    changed, notes = diff_conditions(a_cfg["fingerprint"], b_cfg["fingerprint"])
    if b_cfg.get("baseline") != a_name:
        notes.append(f"B の基準は `{b_cfg.get('baseline')}` で、A と直接つながっていません")
    lines += [f"- {c}" for c in changed] or ["- なし（同じ条件での再実行）"]
    if len(changed) > 1:
        lines.append(f"\n⚠️ 条件が {len(changed)} 個変わっています。差がどの条件によるものか切り分けられません")
    lines += [f"\n注意: {n}" for n in notes]
    lines.append("")
    return lines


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

    # 実行のたびに並びが変わらないよう、A・B の手法の並び順で出す
    changed = [k for k in {**a_cfg["methods"], **b_cfg["methods"]}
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


def count_questions(text):
    return len(re.findall(r"[？?]", text or ""))


def summary_section(a_recs, b_recs, a_cfg, b_cfg):
    """会話の中身が条件ごとに変わる相談者 LLM のケースでも比べられる、集計の数字"""
    def stats(recs, mode):
        convs = [r for r in recs.values() if r.get("mode", "scripted") == mode and "turns" in r]
        replies = [t["reply"] for r in convs for t in r["turns"]]
        if not convs:
            return None
        s = {
            "会話数": len(convs),
            "平均ターン数": sum(len(r["turns"]) for r in convs) / len(convs),
            "返答1つあたりの「？」の数": sum(map(count_questions, replies)) / len(replies),
            "問いが2つ以上の返答": f"{sum(count_questions(x) >= 2 for x in replies)} / {len(replies)}",
            "返答の平均文字数": sum(len(x) for x in replies) / len(replies),
        }
        if mode == "simulated":
            ended = sum(r.get("end_reason") == "相談者が終了" for r in convs)
            s["相談者が自分で終えた会話"] = f"{ended} / {len(convs)}"
            s["無視した[終了]（min_turns 前）"] = sum(r.get("ignored_ends", 0) for r in convs)
        return s

    def fmt(v):
        return f"{v:.2f}" if isinstance(v, float) else str(v)

    lines = ["## 集計", ""]
    for mode, title in [("scripted", "台本ケース"), ("simulated", "相談者 LLM のケース")]:
        a, b = stats(a_recs, mode), stats(b_recs, mode)
        if not a and not b:
            continue
        lines += [f"### {title}", "", "| 指標 | A | B |", "|---|---|---|"]
        for key in (a or b):
            lines.append(f"| {key} | {fmt((a or {}).get(key, '-'))} | {fmt((b or {}).get(key, '-'))} |")
        lines.append("")
    lines += hidden_section(a_recs, b_recs, a_cfg, b_cfg)
    return lines


def revealed(rec, hidden):
    # opening を除いた相談者の発言（終わりの一言も含む）に、keywords のどれかが出たか
    said = " ".join([t["user"] for t in rec["turns"][1:]] + [rec.get("closing") or ""])
    return any(k in said for k in hidden["keywords"])


def hidden_section(a_recs, b_recs, a_cfg, b_cfg):
    cases = {c["id"]: c for cfg in (a_cfg, b_cfg) for c in cfg.get("cases", []) if c.get("hidden")}
    if not cases:
        return []
    lines = ["### 隠れた話を引き出せた会話の数", "",
             "相談者の発言に keywords のどれかが出た会話の数（部分一致なので目安）", "",
             "| ケース | 隠れた話 | A | B |", "|---|---|---|---|"]
    for case_id, case in sorted(cases.items()):
        for h in case["hidden"]:
            cells = []
            for recs in (a_recs, b_recs):
                convs = [r for (cid, _), r in recs.items() if cid == case_id and "turns" in r]
                cells.append(f"{sum(revealed(r, h) for r in convs)} / {len(convs)}" if convs else "-")
            lines.append(f"| {case_id} | {h['text']} | {cells[0]} | {cells[1]} |")
    lines.append("")
    return lines


def plan_label(turn):
    if "reason" in turn:
        return f"手法：{turn['method']}" + (f" ／ 変更の根拠：{turn['reason']}" if turn["reason"] else "")
    # 古いログでは、全体方針・小ゴールか方向性か手法名だけを出す
    if turn.get("policy") or turn.get("goal"):
        return f"全体方針：{turn.get('policy') or '（なし）'} ／ 小ゴール：{turn.get('goal') or '（なし）'} ／ 手法：{turn['method']}"
    if turn.get("direction"):
        return f"方向性：{turn['direction']} ／ 手法：{turn['method']}"
    return turn.get("method", "-")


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
            lines.append(f"#### ターン {i + 1}")
            # 相談者 LLM のケースでは A と B で相談者の発言が分かれるので、そのときは別々に出す
            if a.get("user") == b.get("user") or not a or not b:
                lines += [f"**相談者**: {a.get('user') or b.get('user')}", ""]
                a_user = b_user = []
            else:
                a_user, b_user = [f"相談者: {a['user']}", ""], [f"相談者: {b['user']}", ""]
            lines += [
                f"**A**（{plan_label(a)}）", *a_user,
                quote(a.get("reply")),
                "",
                f"**B**（{plan_label(b)}）", *b_user,
                quote(b.get("reply")),
                "",
            ]
            a_rec, b_rec = turn_record(a), turn_record(b)
            if a_rec or b_rec:
                lines += [
                    "<details><summary>記録</summary>",
                    "",
                    "A:", "```", a_rec or "（なし）", "```",
                    "B:", "```", b_rec or "（なし）", "```",
                    "</details>",
                    "",
                ]
        for side, rec in [("A", a_recs.get(key)), ("B", b_recs.get(key))]:
            if ending(rec):
                lines += [f"*{side} の終わり方: {ending(rec)}*", ""]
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
                f"### ターン {i + 1}（{plan_label(t)}）",
                f"**相談者**: {t['user']}",
                "",
                quote(t["reply"]),
                "",
            ]
            record = turn_record(t)
            if record:
                lines += ["<details><summary>記録</summary>", "", "```", record, "```", "</details>", ""]
        if ending(rec):
            lines += [f"*終わり方: {ending(rec)}*", ""]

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
    lines += conditions_section(a_path.name, a_cfg, b_path.name, b_cfg)
    lines += config_section(a_path.name, a_cfg, b_path.name, b_cfg)
    lines += method_section(a_recs, b_recs)
    lines += summary_section(a_recs, b_recs, a_cfg, b_cfg)
    lines += conversation_section(a_recs, b_recs)

    out = LOGS / f"compare_{a_path.name}__{b_path.name}.md"
    out.write_text("\n".join(lines))
    print(f"出力: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
