"""実験のアプリ（app.py）の参加者と対話を記録し、開発者用の閲覧サイト（dev_viewer.py）で読み返す。

1人の参加者のチャットを、1つのセッション ID にまとめて残す。
ID は日時を含まないランダムな16文字（ID から参加した時刻をたどれないようにする）。
参加者ごとの進み具合とアンケートの回答は participants に残す。

個人情報とチャット履歴を結び付けないため、どこにも時刻を残さない。
日付（started_on）と、各段階・各ターンの経過秒数だけを残す。

保存先は環境変数で切り替える。
- SUPABASE_URL が無いとき（ローカル）：ファイルに書く
    logs/app/participants/<匿名 ID>.json … participants の1行に当たる
    logs/app/<セッション ID>/
        config.json        … 対話を始めたときの構成（群、git 情報、モデル、プロンプト全文、群3ではイラストの設定）
        turns.jsonl        … 1行 = 1ターン。ターンが終わるたびに追記する
                              （発言・応答・ゴール、チャット開始からの経過秒数、応答 LLM へのプロンプトと出力、
                               イラストのプロンプト、かかった秒数）
        images/turnNN.png  … そのターンで新しく描いた・描き変えたイラスト
- SUPABASE_URL があるとき：Supabase に書く（テーブルの定義は supabase/schema.sql）
    table participants（id, condition, status, pre_survey, post_survey, chat_session_id, started_on, durations, experiment_version）
    table chat_sessions（id, participant_id, condition, started_on, config）… config.json に当たる
    table chat_turns（session_id, turn, record）  … turns.jsonl の1行に当たる
    storage chat-images/<セッション ID>/turnNN.png

相談の中身が入るので、logs/app/ は .gitignore に入れ、GitHub には上げない。
Supabase のテーブルは RLS を有効にしてポリシーを作らず、secret キー（SUPABASE_SECRET_KEY）でだけ読み書きする。
"""

import json
import os
import secrets
import subprocess
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from privacy import mask

ROOT = Path(__file__).resolve().parent
APP_LOGS = ROOT / "logs" / "app"
PARTICIPANTS_DIR = APP_LOGS / "participants"
# Cloud のサーバーは UTC なので、日付は日本時間で作る
TZ = ZoneInfo("Asia/Tokyo")
IMAGE_BUCKET = "chat-images"


def today():
    """日本時間の今日の日付（"2026-12-16"）。時刻は残さない"""
    return datetime.now(TZ).date().isoformat()


def git(*args):
    """git の出力を返す。git が無い・失敗したとき（Cloud など）は空文字"""
    try:
        result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    except OSError:
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def collect_config(condition):
    """対話を始めたときの構成。あとで「どの条件で話したか」を確かめられるようにする"""
    # 記録するときだけ読み込む（閲覧サイトは LLM の設定なしで動かせるようにする）
    import experiment

    return {
        "started_on": today(),
        "git_commit": git("rev-parse", "--short", "HEAD"),
        "git_branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        "git_dirty": bool(git("status", "--porcelain", "--", "agent.py", "visualizer.py", "experiment.py", "prompt")),
        **experiment.condition_config(condition),
    }


def session_date(config):
    """対話を始めた日付。実験前の記録（started_at に時刻まで持っていたもの）は、その日付部分を使う"""
    return config.get("started_on") or config.get("started_at", "")[:10] or None


class FileStore:
    """ローカルの logs/app/ に書く"""

    def create_session(self, session_id, participant_id, config):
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
        for p in APP_LOGS.iterdir():
            turns_file = p / "turns.jsonl"
            if turns_file.exists():
                config = json.loads((p / "config.json").read_text())
                with open(turns_file) as f:
                    n_turns = sum(1 for line in f if line.strip())
                sessions.append({"id": p.name, "turns": n_turns, "started_on": session_date(config),
                                 "condition": config.get("condition")})
        return sessions

    def load_session(self, session_id):
        session_dir = APP_LOGS / session_id
        config = json.loads((session_dir / "config.json").read_text())
        turns_file = session_dir / "turns.jsonl"
        # まだ1ターンも話していないときは、turns.jsonl が無い
        if not turns_file.exists():
            return config, []
        with open(turns_file) as f:
            turns = [json.loads(line) for line in f if line.strip()]
        return config, turns

    def load_image(self, session_id, image_file):
        return (APP_LOGS / session_id / image_file).read_bytes()

    def insert_participant(self, participant):
        PARTICIPANTS_DIR.mkdir(parents=True, exist_ok=True)
        self._write_participant(participant)

    def get_participant(self, participant_id):
        path = PARTICIPANTS_DIR / f"{participant_id}.json"
        return json.loads(path.read_text()) if path.exists() else None

    def update_participant(self, participant_id, fields):
        participant = self.get_participant(participant_id) | fields
        self._write_participant(participant)
        return participant

    def list_participants(self):
        if not PARTICIPANTS_DIR.exists():
            return []
        return [json.loads(p.read_text()) for p in PARTICIPANTS_DIR.glob("*.json")]

    def _write_participant(self, participant):
        (PARTICIPANTS_DIR / f"{participant['id']}.json").write_text(json.dumps(participant, ensure_ascii=False, indent=2))


class SupabaseStore:
    """Supabase のテーブル（chat_sessions / chat_turns）とストレージ（chat-images）に書く"""

    def __init__(self, url, key):
        from supabase import create_client

        self.client = create_client(url, key)

    def create_session(self, session_id, participant_id, config):
        self.client.table("chat_sessions").insert({
            "id": session_id, "participant_id": participant_id, "condition": config["condition"],
            "started_on": config["started_on"], "config": config,
        }).execute()

    def save_image(self, session_id, image_file, image):
        # image_file は "images/turnNN.png"。バケットには <セッション ID>/turnNN.png で置く
        self.client.storage.from_(IMAGE_BUCKET).upload(
            # 記録に失敗して同じターンを送り直したときに、同じ名前で置き直せるよう上書きを許す
            f"{session_id}/{Path(image_file).name}", image, {"content-type": "image/png", "upsert": "true"}
        )

    def add_turn(self, session_id, record):
        self.client.table("chat_turns").insert(
            {"session_id": session_id, "turn": record["turn"], "record": record}
        ).execute()

    def list_sessions(self):
        rows = self.client.table("chat_sessions").select("id, started_on, condition, chat_turns(count)").execute().data
        return [{"id": r["id"], "turns": r["chat_turns"][0]["count"], "started_on": r["started_on"],
                 "condition": r["condition"]} for r in rows]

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

    def insert_participant(self, participant):
        self.client.table("participants").insert(participant).execute()

    def get_participant(self, participant_id):
        rows = self.client.table("participants").select("*").eq("id", participant_id).execute().data
        return rows[0] if rows else None

    def update_participant(self, participant_id, fields):
        return self.client.table("participants").update(fields).eq("id", participant_id).execute().data[0]

    def list_participants(self):
        return self.client.table("participants").select("*").execute().data


_store = None


def store():
    """保存先。SUPABASE_URL があれば Supabase、無ければローカルのファイル。最初に呼ばれたときに1回だけ作る"""
    global _store
    if _store is None:
        url = os.environ.get("SUPABASE_URL")
        _store = SupabaseStore(url, os.environ["SUPABASE_SECRET_KEY"]) if url else FileStore()
    return _store


def start_session(participant_id, condition):
    """参加者のチャットの記録を作って config を書き、セッション ID を返す"""
    config = collect_config(condition)
    config["participant_id"] = participant_id
    session_id = secrets.token_hex(8)
    store().create_session(session_id, participant_id, config)
    return session_id


def append_turn(session_id, turn, user_input, reply, reply_seconds, elapsed_seconds,
                illustration=None, illustration_error=None):
    """1ターン分を記録する。elapsed_seconds はチャットを始めてから、このターンを終えるまでの秒数（時刻は残さない）。
    イラストに取りかかったターンは、その結果（illustration）か、描けなかったときのエラー（illustration_error）も残す。
    新しく描いた画像も保存する"""
    record = {
        "turn": turn,
        "elapsed_seconds": round(elapsed_seconds, 1),
        # app.py で LLM に送る前にも伏せているが、記録の手前でもう一度伏せる
        "user": mask(user_input),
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
    """記録した対話を、新しい日付順に [{"id", "turns", "started_on", "condition"}] で返す。
    1ターンも話していないもの（チャットの画面を開いただけ、など）は除く"""
    sessions = [s for s in store().list_sessions() if s["turns"] > 0]
    return sorted(sessions, key=lambda s: (s["started_on"] or "", s["id"]), reverse=True)


def load_session(session_id):
    """(config, ターンのリスト) を返す"""
    return store().load_session(session_id)


def load_image(session_id, image_file):
    """記録したイラストの PNG のバイト列"""
    return store().load_image(session_id, image_file)


def create_participant(condition, experiment_version):
    """同意した参加者を、ランダムな匿名 ID で作って返す。氏名・メールアドレス・時刻は持たない"""
    participant = {
        "id": str(uuid.uuid4()),
        "condition": condition,
        "status": "pre",
        "pre_survey": None,
        "post_survey": None,
        "chat_session_id": None,
        "started_on": today(),
        "durations": {},
        "experiment_version": experiment_version,
    }
    store().insert_participant(participant)
    return participant


def get_participant(participant_id):
    """参加者の行（辞書）。見つからなければ None"""
    return store().get_participant(participant_id)


def update_participant(participant_id, **fields):
    """参加者の行の一部を書き換え、書き換えた後の行を返す"""
    return store().update_participant(participant_id, fields)


def list_participants():
    return store().list_participants()


def condition_counts():
    """群ごとの、割り当て済みの人数（途中でやめた人も含む）"""
    return Counter(p["condition"] for p in list_participants())
