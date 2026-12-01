"""チャット画面（app.py）での対話を記録し、開発者用の閲覧サイト（dev_viewer.py）で読み返す。

1回の対話（画面を開いてから閉じるまで）を、1つのセッション ID にまとめて残す。
ID は「<開始日時>_<コミット>[-dirty]_<ランダム6文字>」（同時に始めた対話どうしで重ならないようにする）。

保存先は環境変数で切り替える。
- SUPABASE_URL が無いとき（ローカル）：ファイルに書く
    logs/app/<セッション ID>/
        config.json        … 対話を始めたときの構成（git 情報、モデル、プロンプト全文、イラストの設定）
        turns.jsonl        … 1行 = 1ターン。ターンが終わるたびに追記する
                              （発言・応答・ゴール、応答 LLM へのプロンプトと出力、イラストのプロンプト、かかった秒数）
        images/turnNN.png  … そのターンで新しく描いた・描き変えたイラスト
- SUPABASE_URL があるとき（Streamlit Community Cloud）：Supabase に書く
    table chat_sessions（id, started_at, config）… config.json に当たる
    table chat_turns（session_id, turn, record）  … turns.jsonl の1行に当たる
    storage chat-images/<セッション ID>/turnNN.png

相談の中身が入るので、logs/app/ は .gitignore に入れ、GitHub には上げない。
Supabase のテーブルは RLS を有効にしてポリシーを作らず、service_role キー（SUPABASE_SERVICE_KEY）でだけ読み書きする。
"""

import json
import os
import secrets
import subprocess
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
APP_LOGS = ROOT / "logs" / "app"
# Cloud のサーバーは UTC なので、日時は日本時間で作る
TZ = ZoneInfo("Asia/Tokyo")
IMAGE_BUCKET = "chat-images"


def now():
    return datetime.now(TZ)


def git(*args):
    """git の出力を返す。git が無い・失敗したとき（Cloud など）は空文字"""
    try:
        result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    except OSError:
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def collect_config():
    """対話を始めたときの構成。あとで「どの条件で話したか」を確かめられるようにする"""
    # 記録するときだけ読み込む（閲覧サイトは LLM の設定なしで動かせるようにする）
    import agent
    import visualizer

    return {
        "started_at": now().isoformat(timespec="seconds"),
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


def session_started(session_id):
    """セッション ID の先頭の日時（例：20261201-140230）を datetime にする"""
    return datetime.strptime(session_id[:15], "%Y%m%d-%H%M%S")


class FileStore:
    """ローカルの logs/app/ に書く"""

    def create_session(self, session_id, config):
        session_dir = APP_LOGS / session_id
        (session_dir / "images").mkdir(parents=True)
        (session_dir / "config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2))

    def save_image(self, session_id, image_file, image):
        (APP_LOGS / session_id / image_file).write_bytes(image)

    def add_turn(self, session_id, record):
        with open(APP_LOGS / session_id / "turns.jsonl", "a") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def list_sessions(self):
        if not APP_LOGS.exists():
            return []
        sessions = []
        for p in sorted(APP_LOGS.iterdir(), reverse=True):
            turns_file = p / "turns.jsonl"
            if turns_file.exists():
                with open(turns_file) as f:
                    sessions.append((p.name, sum(1 for line in f if line.strip())))
        return sessions

    def load_session(self, session_id):
        session_dir = APP_LOGS / session_id
        config = json.loads((session_dir / "config.json").read_text())
        with open(session_dir / "turns.jsonl") as f:
            turns = [json.loads(line) for line in f if line.strip()]
        return config, turns

    def load_image(self, session_id, image_file):
        return (APP_LOGS / session_id / image_file).read_bytes()


class SupabaseStore:
    """Supabase のテーブル（chat_sessions / chat_turns）とストレージ（chat-images）に書く"""

    def __init__(self, url, key):
        from supabase import create_client

        self.client = create_client(url, key)

    def create_session(self, session_id, config):
        self.client.table("chat_sessions").insert(
            {"id": session_id, "started_at": config["started_at"], "config": config}
        ).execute()

    def save_image(self, session_id, image_file, image):
        # image_file は "images/turnNN.png"。バケットには <セッション ID>/turnNN.png で置く
        self.client.storage.from_(IMAGE_BUCKET).upload(
            f"{session_id}/{Path(image_file).name}", image, {"content-type": "image/png"}
        )

    def add_turn(self, session_id, record):
        self.client.table("chat_turns").insert(
            {"session_id": session_id, "turn": record["turn"], "record": record}
        ).execute()

    def list_sessions(self):
        rows = (
            self.client.table("chat_sessions")
            .select("id, chat_turns(count)")
            .order("id", desc=True)
            .execute()
            .data
        )
        # 1ターンも話していないもの（作った直後に落ちたなど）は除く
        sessions = [(r["id"], r["chat_turns"][0]["count"]) for r in rows]
        return [s for s in sessions if s[1] > 0]

    def load_session(self, session_id):
        config = (
            self.client.table("chat_sessions").select("config").eq("id", session_id).single().execute().data["config"]
        )
        rows = (
            self.client.table("chat_turns").select("record").eq("session_id", session_id).order("turn").execute().data
        )
        return config, [r["record"] for r in rows]

    def load_image(self, session_id, image_file):
        return self.client.storage.from_(IMAGE_BUCKET).download(f"{session_id}/{Path(image_file).name}")


_store = None


def store():
    """保存先。SUPABASE_URL があれば Supabase、無ければローカルのファイル。最初に呼ばれたときに1回だけ作る"""
    global _store
    if _store is None:
        url = os.environ.get("SUPABASE_URL")
        _store = SupabaseStore(url, os.environ["SUPABASE_SERVICE_KEY"]) if url else FileStore()
    return _store


def start_session():
    """新しい対話を作って config を書き、セッション ID を返す"""
    config = collect_config()
    session_id = now().strftime("%Y%m%d-%H%M%S") + f"_{config['git_commit'] or 'nogit'}"
    if config["git_dirty"]:
        session_id += "-dirty"
    session_id += f"_{secrets.token_hex(3)}"
    store().create_session(session_id, config)
    return session_id


def append_turn(session_id, turn, user_input, reply, reply_seconds, illustration=None, illustration_error=None):
    """1ターン分を記録する。イラストに取りかかったターンは、その結果（illustration）か、
    描けなかったときのエラー（illustration_error）も残す。新しく描いた画像も保存する"""
    record = {
        "turn": turn,
        "time": now().isoformat(timespec="seconds"),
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
            store().save_image(session_id, image_file, illustration.image)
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
    store().add_turn(session_id, record)


def list_sessions():
    """記録した対話を、新しい順に [(セッション ID, ターン数)] で返す（1ターンも話していないものは除く）"""
    return store().list_sessions()


def load_session(session_id):
    """(config, ターンのリスト) を返す"""
    return store().load_session(session_id)


def load_image(session_id, image_file):
    """記録したイラストの PNG のバイト列"""
    return store().load_image(session_id, image_file)
