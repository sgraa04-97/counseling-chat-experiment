"""実験のアプリ（app.py）の参加者と対話を記録し、研究者用の閲覧サイト（dev_viewer.py）で読み返す。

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
- SUPABASE_URL があるとき：Supabase に書く（テーブルの定義は supabase/schema.sql）。1つの列には1つの情報だけを入れる
    table participants     … 参加者の進み具合（participants/<匿名 ID>.json の、アンケートの回答以外）
    table survey_answers   … アンケートの回答。1行 = 1つの回答
    table chat_sessions    … config.json に当たる（ゴールの一覧以外）
    table session_methods  … config.json のゴールの一覧。1行 = 1つのゴール
    table chat_turns       … turns.jsonl の1行に当たる
    storage chat-images/<セッション ID>/turnNN.png
  アプリと閲覧サイトは、どちらの保存先でもローカルの記録と同じ形の辞書で扱う（SupabaseStore が読み書きのときに変換する）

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

    def list_turn_stats(self):
        stats = []
        for session in self.list_sessions():
            _, turns = self.load_session(session["id"])
            stats += [turn_stats(session["id"], t) for t in turns]
        return stats

    def _write_participant(self, participant):
        (PARTICIPANTS_DIR / f"{participant['id']}.json").write_text(json.dumps(participant, ensure_ascii=False, indent=2))


def turn_stats(session_id, record):
    """1ターンの記録から、集計に使う項目だけを取り出す（ローカルの記録用。Supabase では TURN_STAT_COLUMNS の列だけを読む）"""
    illustration = record.get("illustration") or {}
    return {"session_id": session_id, "turn": record["turn"], "reply_seconds": record["reply_seconds"],
            "user": record["user"], "fallback": record["fallback"], "redrawn": illustration.get("redrawn"),
            "illustration_error": illustration.get("error")}


# ---- Supabase の列と、アプリの中で使う辞書との対応 ----
# Supabase では1つの列に1つの情報だけを入れる。アプリと閲覧サイトは、ローカルの記録と同じ形の辞書
# （participant["durations"]、participant["pre_survey"]、config、ターンの record）で扱うので、読み書きのときに変換する

# participants["durations"] のキー → participants の列
DURATION_COLUMNS = {"pre": "pre_seconds", "chat": "chat_seconds", "post": "post_seconds", "resumed": "resumed_count"}
SURVEY_PHASES = ("pre", "post")

# config のキー → chat_sessions の列（config["illustration"] と config["methods"] は別に扱う）
SESSION_COLUMNS = ["participant_id", "condition", "condition_name", "started_on", "experiment_version", "is_demo",
                   "max_turns",
                   "git_commit", "git_branch", "git_dirty", "model", "temperature", "system_prompt",
                   "user_prompt_template"]
# config["illustration"] のキー → chat_sessions の列
SESSION_ILLUSTRATION_COLUMNS = {
    "every": "illustration_every", "image_model": "image_model", "image_size": "image_size",
    "image_quality": "image_quality", "system_prompt": "illustration_system_prompt",
    "user_prompt_template": "illustration_user_prompt_template",
}

# record のキー → chat_turns の列（record["reply_output"] と record["illustration"] は別に扱う）
TURN_COLUMNS = {"turn": "turn", "elapsed_seconds": "elapsed_seconds", "user": "user_message", "reply": "reply",
                "method": "method", "reason": "reason", "fallback": "fallback", "reply_seconds": "reply_seconds",
                "reply_prompt": "reply_prompt"}
# record["reply_output"]（LLM の出力そのまま）のキー → chat_turns の列
TURN_OUTPUT_COLUMNS = {"next_goal": "output_next_goal", "goal_change_reason": "output_goal_change_reason",
                       "response": "output_response", "content": "output_content"}
# record["illustration"] のキー → chat_turns の列
TURN_ILLUSTRATION_COLUMNS = {
    "redrawn": "illustration_redrawn", "edited": "illustration_edited", "image_file": "image_file",
    "plan_prompt": "illustration_plan_prompt", "image_prompt": "illustration_image_prompt",
    "plan_seconds": "illustration_plan_seconds", "draw_seconds": "illustration_draw_seconds",
    "error": "illustration_error",
}

# ターンの集計に使う列（turn_stats と同じ名前で読む）。毎ターンの行にはプロンプトが入って大きいので、一覧ではこれだけを読む
TURN_STAT_COLUMNS = {"reply_seconds": "reply_seconds", "user": "user_message", "fallback": "fallback",
                     "redrawn": "illustration_redrawn", "illustration_error": "illustration_error"}


def participant_row(fields):
    """参加者の辞書（の一部）を、participants の列の辞書にする。アンケートの回答は含めない（survey_answers に入れる）"""
    row = {k: v for k, v in fields.items() if k not in ("durations", *(f"{p}_survey" for p in SURVEY_PHASES))}
    if "durations" in fields:
        row |= {column: fields["durations"].get(key) for key, column in DURATION_COLUMNS.items()}
        row["resumed_count"] = row["resumed_count"] or 0
    return row


def answer_rows(participant_id, phase, answers):
    """アンケートの回答の辞書を、survey_answers の行のリストにする（複数選択は選んだ選択肢ごとに1行、未回答は行を作らない）"""
    rows = []
    for question, value in answers.items():
        for v in value if isinstance(value, list) else [value]:
            if v is not None:
                rows.append({"participant_id": participant_id, "phase": phase, "question": question, "answer": str(v)})
    return rows


def survey_answers(rows, phase):
    """survey_answers の行を、アンケートの回答の辞書に戻す（5段階は数、複数選択はリスト）。回答が無ければ None"""
    import survey

    types = {item["key"]: item["type"] for item in (survey.PRE_ITEMS if phase == "pre" else survey.POST_ITEMS)
             if "key" in item}
    answers = {}
    for r in rows:
        kind = types.get(r["question"])
        if kind == "multi":
            answers.setdefault(r["question"], []).append(r["answer"])
        else:
            answers[r["question"]] = int(r["answer"]) if kind == "scale" else r["answer"]
    return answers or None


def participant_from_row(row, answers):
    """participants の行と、その人の survey_answers の行から、参加者の辞書を作る"""
    participant = {k: v for k, v in row.items() if k not in DURATION_COLUMNS.values()}
    participant["durations"] = {key: row[column] for key, column in DURATION_COLUMNS.items() if row[column] is not None}
    for phase in SURVEY_PHASES:
        participant[f"{phase}_survey"] = survey_answers([a for a in answers if a["phase"] == phase], phase)
    return participant


def session_row(session_id, config):
    """config を chat_sessions の列の辞書にする（ゴールの一覧は session_methods に入れる）"""
    row = {"id": session_id, **{column: config.get(column) for column in SESSION_COLUMNS}}
    illustration = config.get("illustration") or {}
    row |= {column: illustration.get(key) for key, column in SESSION_ILLUSTRATION_COLUMNS.items()}
    return row


def config_from_row(row, method_rows):
    """chat_sessions の行と session_methods の行から、config を作る"""
    config = {column: row[column] for column in SESSION_COLUMNS if row[column] is not None}
    if row["illustration_every"] is not None:
        config["illustration"] = {key: row[column] for key, column in SESSION_ILLUSTRATION_COLUMNS.items()}
    if method_rows:
        config["methods"] = {m["method"]: m["description"] for m in sorted(method_rows, key=lambda m: m["position"])}
    return config


def turn_row(session_id, record):
    """ターンの record を chat_turns の列の辞書にする"""
    row = {"session_id": session_id, **{column: record[key] for key, column in TURN_COLUMNS.items()}}
    output = record.get("reply_output") or {}
    for key, column in TURN_OUTPUT_COLUMNS.items():
        value = output.get(key)
        # 群1の出力（content）は、まれに文字列ではなくパーツのリストで返るので、そのときは JSON の文字列にする
        row[column] = value if value is None or isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    illustration = record.get("illustration") or {}
    row |= {column: illustration.get(key) for key, column in TURN_ILLUSTRATION_COLUMNS.items()}
    return row


def record_from_row(row):
    """chat_turns の行から、ターンの record を作る"""
    record = {key: row[column] for key, column in TURN_COLUMNS.items()}
    record["reply_output"] = {key: row[column] for key, column in TURN_OUTPUT_COLUMNS.items() if row[column] is not None}
    illustration = {key: row[column] for key, column in TURN_ILLUSTRATION_COLUMNS.items() if row[column] is not None}
    if illustration:
        if "error" not in illustration:
            illustration.setdefault("image_file", None)
        record["illustration"] = illustration
    return record


class SupabaseStore:
    """Supabase のテーブル（participants / survey_answers / chat_sessions / session_methods / chat_turns）と
    ストレージ（chat-images）に書く。テーブルの定義は supabase/schema.sql"""

    # Supabase（PostgREST）が1回で返す行数の上限
    PAGE_SIZE = 1000

    def __init__(self, url, key):
        from supabase import create_client

        self.client = create_client(url, key)

    def create_session(self, session_id, participant_id, config):
        self.client.table("chat_sessions").insert(session_row(session_id, config)).execute()
        methods = [{"session_id": session_id, "position": i, "method": method, "description": description}
                   for i, (method, description) in enumerate((config.get("methods") or {}).items())]
        if methods:
            self.client.table("session_methods").insert(methods).execute()

    def save_image(self, session_id, image_file, image):
        # image_file は "images/turnNN.png"。バケットには <セッション ID>/turnNN.png で置く
        self.client.storage.from_(IMAGE_BUCKET).upload(
            # 記録に失敗して同じターンを送り直したときに、同じ名前で置き直せるよう上書きを許す
            f"{session_id}/{Path(image_file).name}", image, {"content-type": "image/png", "upsert": "true"}
        )

    def add_turn(self, session_id, record):
        self.client.table("chat_turns").insert(turn_row(session_id, record)).execute()

    def _select_all(self, table, columns, order):
        """表の全行を読む。1回で返る行数に上限があるので、主キーの列（order）の順に PAGE_SIZE 行ずつ読む
        （主キーの順なら、読んでいる途中に行が増えても、ページの境目で重なったり抜けたりしない）"""
        rows = []
        while True:
            query = self.client.table(table).select(columns)
            for column in order:
                query = query.order(column)
            page = query.range(len(rows), len(rows) + self.PAGE_SIZE - 1).execute().data
            rows += page
            if len(page) < self.PAGE_SIZE:
                return rows

    def list_sessions(self):
        rows = self._select_all("chat_sessions", "id, started_on, condition, chat_turns(count)", ["id"])
        return [{"id": r["id"], "turns": r["chat_turns"][0]["count"], "started_on": r["started_on"],
                 "condition": r["condition"]} for r in rows]

    def load_session(self, session_id):
        row = self.client.table("chat_sessions").select("*").eq("id", session_id).single().execute().data
        methods = self.client.table("session_methods").select("*").eq("session_id", session_id).execute().data
        rows = self.client.table("chat_turns").select("*").eq("session_id", session_id).order("turn").execute().data
        return config_from_row(row, methods), [record_from_row(r) for r in rows]

    def load_image(self, session_id, image_file):
        return self.client.storage.from_(IMAGE_BUCKET).download(f"{session_id}/{Path(image_file).name}")

    def insert_participant(self, participant):
        self.client.table("participants").insert(participant_row(participant)).execute()
        self._save_answers(participant["id"], participant)

    def get_participant(self, participant_id):
        rows = self.client.table("participants").select("*").eq("id", participant_id).execute().data
        if not rows:
            return None
        answers = self.client.table("survey_answers").select("*").eq("participant_id", participant_id).execute().data
        return participant_from_row(rows[0], answers)

    def update_participant(self, participant_id, fields):
        # 回答を先に書く（参加者の段階を進めた後に回答を書けないと、回答の無いまま次の段階に進んでしまうため）
        self._save_answers(participant_id, fields)
        row = participant_row(fields)
        if row:
            self.client.table("participants").update(row).eq("id", participant_id).execute()
        return self.get_participant(participant_id)

    def _save_answers(self, participant_id, fields):
        """fields に pre_survey / post_survey があれば、その段階の回答を消して入れ直す（送り直したときに古い回答を残さない）"""
        for phase in SURVEY_PHASES:
            answers = fields.get(f"{phase}_survey")
            if not answers:
                continue
            self.client.table("survey_answers").delete().eq("participant_id", participant_id).eq("phase", phase).execute()
            rows = answer_rows(participant_id, phase, answers)
            if rows:
                self.client.table("survey_answers").insert(rows).execute()

    def list_participants(self):
        participants = self._select_all("participants", "*", ["id"])
        answers = {}
        for a in self._select_all("survey_answers", "*", ["participant_id", "phase", "question", "answer"]):
            answers.setdefault(a["participant_id"], []).append(a)
        return [participant_from_row(p, answers.get(p["id"], [])) for p in participants]

    def list_turn_stats(self):
        columns = ", ".join(["session_id", "turn", *(f"{name}:{column}" for name, column in TURN_STAT_COLUMNS.items())])
        return self._select_all("chat_turns", columns, ["session_id", "turn"])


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


def create_participant(condition, experiment_version, is_demo=False):
    """同意した参加者を、ランダムな匿名 ID で作って返す。氏名・メールアドレス・時刻は持たない。
    is_demo は、負荷テストなどの本物の参加者ではない記録か"""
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
        "is_demo": is_demo,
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


def list_turn_stats():
    """全ターンの、集計に使う項目（turn_stats の形）。プロンプトや応答の本文は含まない"""
    return store().list_turn_stats()


def condition_counts(is_demo=False):
    """群ごとの、割り当て済みの人数（途中でやめた人も含む）。本物の参加者はデモを数えず、デモはデモだけを数える
    （同じ Supabase に負荷テストの記録が残っていても、本物の参加者の割り当てが偏らないように）"""
    return Counter(p["condition"] for p in list_participants() if p.get("is_demo", False) == is_demo)
