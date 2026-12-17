"""負荷テストの設定。環境変数 LOAD_TEST_FAKE_LLM=1 のときだけ、応答とイラストを偽物にする（本物の API を呼ばない）。

偽物の応答とイラストは、本物にかかる時間だけ待ってから、決まった文と画像を返す。
アプリの画面・操作の流れ・記録（Supabase への書き込み、画像のアップロード）は本物のまま動くので、
LLM の費用をかけずに「同時に何人まで耐えるか」を測れる（loadtest/app_load.py）。

偽物で動いているときは、全画面の右上に「負荷テスト中」と出し（app.py）、記録の実施バージョンを load-test にする（experiment.py）。
本番のアプリの Secrets には、LOAD_TEST_FAKE_LLM を書かない。
"""

import os
import struct
import zlib

ENABLED = os.environ.get("LOAD_TEST_FAKE_LLM") == "1"

# 偽物が待つ秒数。本物のおおよその時間に合わせる
REPLY_SECONDS = float(os.environ.get("LOAD_TEST_REPLY_SECONDS", "5"))   # 応答
PLAN_SECONDS = float(os.environ.get("LOAD_TEST_PLAN_SECONDS", "4"))     # イラストを描き直すかの判断
DRAW_SECONDS = float(os.environ.get("LOAD_TEST_DRAW_SECONDS", "30"))    # 画像の生成

FAKE_REPLY = "（負荷テスト用の偽物の応答です）話してくれてありがとう。そのとき、どんな気持ちだったのかな？"


def fake_png(width=1536, height=1024, color=(230, 236, 245)):
    """単色の PNG のバイト列（偽物のイラスト）。本物と同じ大きさにして、送受信と保存の重さもそろえる"""
    row = b"\x00" + bytes(color) * width
    raw = zlib.compress(row * height, 9)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")
