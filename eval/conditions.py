"""実験条件の「指紋」を作り、2回の実行で何が変わったかを数える。

run.py（実行前のチェック）と compare.py（比較の見出し）の両方から使う。
指紋は「条件名 → 値または hash」の辞書で、config.json の fingerprint に保存する。
"""

import ast
import hashlib
import json

# コードの hash から外すモジュール直下の名前（プロンプトや設定は別の条件として数えるため）
PROMPT_NAMES = {
    "SYSTEM_PROMPT", "PROMPT", "FIRST_PLAN_TEMPLATE", "NEXT_PLAN_TEMPLATE", "RESPONSE_TEMPLATE",
    "FIRST_TURN_TEMPLATE", "NEXT_TURN_TEMPLATE", "methods", "llm",
    "SIM_PROMPT", "SIM_MODEL", "SIM_TEMPERATURE", "sim_llm",
}


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def code_hash(path):
    """プロンプト・設定の代入と docstring・コメントを除いたコードの hash。
    文面だけの変更はここに入らず、処理の変更だけが「code」として数えられる"""
    tree = ast.parse(path.read_text())

    def keep(node):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = {t.id for t in targets if isinstance(t, ast.Name)}
            if names & PROMPT_NAMES:
                return False
            # focus 文のような、文字列だけを代入している行
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                return False
        return True

    tree.body = [n for n in tree.body if keep(n)]
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if (isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                and body and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str)):
            node.body = body[1:] or [ast.Pass()]
    return sha(ast.dump(tree))


def fingerprint(config):
    fp = {
        "system_prompt": sha(config["system_prompt"]),
        "method_set": "、".join(config["methods"]),  # 並び順も選ばれやすさに効くので順番ごと比べる
        "bot_model": config["model"],
        "bot_temperature": config["temperature"],
        "sim_model": config["simulator"]["model"],
        "sim_temperature": config["simulator"]["temperature"],
        "sim_prompt": sha(config["simulator"]["prompt"]),
        "code": sha(json.dumps(config["code_hashes"], sort_keys=True)),
    }
    # LLM を1つの system メッセージに統一してからの実行にだけある条件
    # （両方にある条件だけ比べるので、統一前の実行と比べるときは数えない）
    if "response_template" in config:
        fp["plan_prompt"] = sha(config["first_plan_template"] + config["next_plan_template"])
        fp["response_prompt"] = sha(config["response_template"])
    # 手法の判断と応答生成を1回の呼び出しにまとめてからの実行にだけある条件
    if "first_turn_template" in config:
        fp["turn_prompt"] = sha(config["first_turn_template"] + config["next_turn_template"])
    for name, focus in config["methods"].items():
        fp[f"method:{name}"] = sha(focus)
    for case in config["cases"]:
        fp[f"case:{case['id']}"] = sha(json.dumps(case, ensure_ascii=False, sort_keys=True))
    return fp


def diff_conditions(old, new):
    """変わった条件の説明の一覧と、注意書きの一覧を返す。
    ケースは両方にあるものだけで比べる（--case で絞ったときに「消えた」と数えないため）"""
    changed, notes = [], []
    old_cases = {k for k in old if k.startswith("case:")}
    new_cases = {k for k in new if k.startswith("case:")}
    if old_cases != new_cases:
        notes.append("ケースの一覧が基準と違います（共通するケースだけで比べています）")

    # 両方にある条件だけを比べる。手法の追加・削除は method_set の変化として1つに数える
    for key in sorted(old.keys() & new.keys()):
        if old[key] == new[key]:
            continue
        if key in ("method_set", "bot_model", "bot_temperature", "sim_model", "sim_temperature"):
            changed.append(f"{key}: {old[key]} → {new[key]}")
        else:
            changed.append(key)
    return changed, notes
