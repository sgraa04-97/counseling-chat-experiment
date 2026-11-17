"""チャット画面（app.py）での対話を記録し、開発者用の閲覧サイト（dev_viewer.py）で読み返す。

1回の対話（画面を開いてから閉じるまで）を、1つのフォルダに残す。
    logs/app/<開始日時>_<コミット>[-dirty]/
        config.json        … 対話を始めたときの構成（git 情報、モデル、プロンプト全文、イラストの設定）
        turns.jsonl        … 1行 = 1ターン。ターンが終わるたびに追記する
                              （発言・応答・ゴール、応答 LLM へのプロンプトと出力、イラストのプロンプト、かかった秒数）
        images/turnNN.png  … そのターンで新しく描いた・描き変えたイラスト

相談の中身が入るので、logs/app/ は .gitignore に入れ、GitHub には上げない。
"""

import json
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_LOGS = ROOT / "logs" / "app"


def git(*args):
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    return result.stdout.strip()


def collect_config():
    """対話を始めたときの構成。あとで「どの条件で話したか」を確かめられるようにする"""
    # 記録するときだけ読み込む（閲覧サイトは LLM の設定なしで動かせるようにする）
    import agent
    import visualizer

    return {
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "git_commit": git("rev-parse", "--short", "HEAD"),
        "git_branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        "git_dirty": bool(git("status", "--porcelain", "--", "agent.py", "visualizer.py", "prompt")),
        "model": agent.llm.model_name,
        "temperature": agent.llm.temperature,
        "system_prompt": agent.SYSTEM_PROMPT,
        "user_prompt_template": agent.USER_PROMPT_TEMPLATE,
        "methods": agent.methods,
        "illustration": {
            "every": visualizer.ILLUSTRATION_EVERY,
            "image_model": visualizer.IMAGE_MODEL,
            "image_size": visualizer.IMAGE_SIZE,
            "image_quality": visualizer.IMAGE_QUALITY,
            "system_prompt": visualizer.SYSTEM_PROMPT,
            "user_prompt_template": visualizer.USER_PROMPT_TEMPLATE,
        },
    }


def start_session():
    """新しい対話のフォルダを作り、config.json を書いて、フォルダのパスを返す"""
    config = collect_config()
    name = datetime.now().strftime("%Y%m%d-%H%M%S") + f"_{config['git_commit']}"
    if config["git_dirty"]:
        name += "-dirty"
    session_dir = APP_LOGS / name
    (session_dir / "images").mkdir(parents=True)
    (session_dir / "config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2))
    return session_dir


def append_turn(session_dir, turn, user_input, reply, reply_seconds, illustration=None, illustration_error=None):
    """1ターン分を追記する。イラストに取りかかったターンは、その結果（illustration）か、
    描けなかったときのエラー（illustration_error）も残す。新しく描いた画像は images/ に保存する"""
    record = {
        "turn": turn,
        "time": datetime.now().isoformat(timespec="seconds"),
        "user": user_input,
        "reply": reply.text,
        "method": reply.method,
        "reason": reply.reason,
        "fallback": reply.fallback,
        "reply_seconds": round(reply_seconds, 1),
        "reply_prompt": reply.prompt,
        "reply_output": reply.output,
    }
    if illustration:
        image_file = None
        if illustration.redrawn:
            image_file = f"images/turn{turn:02d}.png"
            (session_dir / image_file).write_bytes(illustration.image)
        record["illustration"] = {
            "redrawn": illustration.redrawn,
            "edited": illustration.edited,
            "image_file": image_file,
            "plan_prompt": illustration.plan_prompt,
            "image_prompt": illustration.image_prompt,
            "plan_seconds": round(illustration.plan_seconds, 1),
            "draw_seconds": round(illustration.draw_seconds, 1),
        }
    elif illustration_error:
        record["illustration"] = {"error": illustration_error}
    with open(session_dir / "turns.jsonl", "a") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def list_sessions():
    """記録した対話のフォルダを、新しい順に返す（1ターンも話していないものは除く）"""
    if not APP_LOGS.exists():
        return []
    return sorted((p for p in APP_LOGS.iterdir() if (p / "turns.jsonl").exists()), reverse=True)


def load_session(session_dir):
    """(config, ターンのリスト) を返す"""
    config = json.loads((session_dir / "config.json").read_text())
    with open(session_dir / "turns.jsonl") as f:
        turns = [json.loads(line) for line in f if line.strip()]
    return config, turns
