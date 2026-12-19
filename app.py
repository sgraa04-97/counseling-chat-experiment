"""ユーザ実験のアプリ。参加者は「説明と同意 → 事前アンケート → チャット → 事後アンケート → 終了」の順に進む。

どの画面を出すかは participants.status（pre / chat / post / done）で決める。
同意した時点で匿名 ID を作って群を割り当て、URL に ?pid=<匿名 ID> を付ける。リロードしても同じ ID で続きから再開できる。
3群の違いは experiment.CONDITIONS（応答関数とイラストの有無）だけで、画面・操作の流れ・記録は共通。

Streamlit は操作のたびに1行目から実行し直すので、会話履歴とイラストは st.session_state に持ち、毎回そこから描き直す。
チャット中にリロードしたときは、記録（chat_log.py）から会話履歴と最後のイラストを読み直す。

相談内容がサーバのログ（Streamlit Community Cloud では運営側の管理画面に残る）に出ないようにする。
- 相談内容や LLM の出力を print しない
- 例外は必ずこのファイルで捕まえ、ログには種類（APIError など）だけを出す（log_error）。
  Streamlit に例外を渡すと、メッセージとトレースバックがそのままログに出る。データベースのエラーには
  保存しようとした行の中身が入ることがあり、応答の検証エラーには LLM の出力が入ることがあるため
"""

import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import streamlit as st
from langchain_core.chat_history import InMemoryChatMessageHistory
from langchain_core.messages import AIMessage, HumanMessage

import chat_log
import experiment
import load_test
import survey
import visualizer
from privacy import mask
from ui import break_at_phrases, hide_header, load_text, phrases, pin_illustration_column, widen_page


GENERIC_ERROR = "うまく処理できませんでした。お手数ですが、ページを再読み込みしてください。"


def log_error(where, e):
    """例外の種類だけをログに出す（メッセージには相談内容が入ることがあるので出さない）"""
    print(f"[app] {where}: {type(e).__name__}")


# ---- 参加者と、段階ごとの経過時間 ----

def load_participant():
    """URL の ?pid= の参加者を返す。無い・見つからないときは None（同意画面から始める）"""
    pid = st.query_params.get("pid")
    if not pid:
        return None
    cached = st.session_state.get("participant")
    if cached and cached["id"] == pid:
        return cached
    try:
        uuid.UUID(pid)
        participant = chat_log.get_participant(pid)
    except ValueError:
        participant = None
    if participant is None:
        st.query_params.clear()
        return None
    # このブラウザセッションで初めて読んだ＝リロードや開き直しで再開した。分析のために回数だけ数える
    if participant["status"] != "done":
        durations = participant["durations"]
        participant = chat_log.update_participant(
            pid, durations={**durations, "resumed": durations.get("resumed", 0) + 1})
    st.session_state.participant = participant
    return participant


def stage_seconds(participant):
    """今の段階（status）に入ってからの秒数。初めて呼んだときに計り始める。
    リロードで再開したときは、記録済みの秒数（チャットならそのターンまで）から数え直す（リロード前後の空白は数えない）"""
    stage = (participant["id"], participant["status"])
    clock = st.session_state.get("clock")
    if clock is None or clock["stage"] != stage:
        clock = st.session_state.clock = {
            "stage": stage, "start": time.perf_counter(), "base": participant["durations"].get(stage[1], 0)}
    return round(clock["base"] + time.perf_counter() - clock["start"], 1)


def advance(participant, next_status, **fields):
    """今の段階にかかった秒数を記録して、次の段階に進める"""
    durations = {**participant["durations"], participant["status"]: stage_seconds(participant)}
    st.session_state.participant = chat_log.update_participant(
        participant["id"], status=next_status, durations=durations, **fields)


# ---- 1. 説明と同意 ----

def consent_page():
    st.markdown(phrases(load_text("consent.md", max_turns=experiment.MAX_TURNS)))
    agreed = st.checkbox(phrases("上の説明を読み、内容を理解したうえで、実験に参加することに同意します"))
    _, center, _ = st.columns([1, 1, 1])
    if center.button("同意して実験に進む", type="primary", disabled=not agreed, width="stretch"):
        # 割り当て済みの人数が一番少ない群に入れる
        condition = experiment.assign_condition(chat_log.condition_counts(experiment.IS_DEMO))
        participant = chat_log.create_participant(condition, experiment.EXPERIMENT_VERSION, experiment.IS_DEMO)
        st.session_state.participant = participant
        st.query_params["pid"] = participant["id"]
        st.rerun()


# ---- 2. 事前アンケート ----

def pre_page(participant):
    stage_seconds(participant)
    answers = survey.show_survey(*survey.pre_page(participant["condition"]), f"pre_{participant['id']}")
    if answers:
        session_id = chat_log.start_session(participant["id"], participant["condition"])
        advance(participant, "chat", pre_survey=answers, chat_session_id=session_id)
        st.rerun()


# ---- 3. チャット ----

def restore_chat(session_id):
    """記録から、会話履歴と最後に描いたイラストを読み直す（リロードしたとき）。初めて開いたときは空"""
    history = InMemoryChatMessageHistory()
    image_file = None
    _, turns = chat_log.load_session(session_id)
    for t in turns:
        history.add_messages([
            HumanMessage(t["user"]),
            AIMessage(t["reply"], additional_kwargs={"method": t["method"], "reason": t["reason"],
                                                     "fallback": t["fallback"]}),
        ])
        if (t.get("illustration") or {}).get("redrawn"):
            image_file = t["illustration"]["image_file"]
    image = chat_log.load_image(session_id, image_file) if image_file else None
    return history, image


def load_history(session_id):
    """このチャットの会話履歴。st.session_state.illustration にも、表示中のイラストを入れておく。
    履歴はチャットの記録と組にして持つ（同じブラウザで別の参加者として始め直したときに混ざらないようにする）"""
    if st.session_state.get("history_session") != session_id:
        st.session_state.history, st.session_state.illustration = restore_chat(session_id)
        st.session_state.history_session = session_id
    return st.session_state.history


def start_illustration(history, user_input):
    """返事を待たずに、別のスレッドでイラストを描き始め、その Future を返す。
    respond が履歴を書き換える前に、これまでの履歴＋今回の発言をコピーして渡す。
    スレッドの中では API を呼ぶだけで、st.* や st.session_state には触らない"""
    executor = ThreadPoolExecutor(max_workers=1)
    future = executor.submit(visualizer.update_illustration, [*history.messages, HumanMessage(user_input)],
                             st.session_state.illustration)
    # 描き終わったらスレッドを片付ける（描いている途中の処理は止めない）
    executor.shutdown(wait=False)
    return future


def get_reply(condition, user_input, history):
    """群の応答関数で返事を作って表示し、(Reply, かかった秒数) を返す。作れなかったときの Reply は None"""
    reply = None
    with st.spinner("考えています…"):
        start = time.perf_counter()
        try:
            reply = condition.respond(user_input, history)
        except Exception as e:
            log_error("応答を作れませんでした", e)
        seconds = time.perf_counter() - start
    if reply:
        st.write(phrases(reply.text))
    else:
        st.error(phrases("うまく返事を作れませんでした。お手数ですが、もう一度送ってください。"))
    return reply, seconds


def show_illustration(image_future):
    """イラストの列。描いている途中なら描き終わるのを待ってから出し、(Illustration, エラー) を返す。
    描けなかったときは、前回の絵のままにして、エラー（repr。記録にだけ残す）を返す"""
    illustration = error = None
    st.subheader("振り返りのイラスト")
    if image_future:
        with st.spinner("イラストを描いています…"):
            try:
                illustration = image_future.result()
                st.session_state.illustration = illustration.image
            except Exception as e:
                error = repr(e)
                log_error("イラストを描けませんでした", e)
                st.error(phrases("イラストを描けませんでした。前の絵のまま続けます。"))
    if st.session_state.illustration:
        st.image(st.session_state.illustration, width="stretch")
    else:
        st.caption(phrases(f"{visualizer.ILLUSTRATION_EVERY}回話すごとに、ここにイラストが描かれます"))
    return illustration, error


def save_turn(participant, user_turn, user_input, reply, reply_seconds, illustration, illustration_error):
    """返事とイラストがそろったターンを記録する（時刻ではなく、チャットを始めてからの秒数を残す）。
    記録できたら True。参加者の行の秒数も書き換え、st.session_state.participant を新しくする"""
    elapsed = stage_seconds(participant)
    try:
        chat_log.append_turn(participant["chat_session_id"], user_turn, user_input, reply, reply_seconds, elapsed,
                             illustration, illustration_error)
    except Exception as e:
        log_error("ターンを記録できませんでした", e)
        return False
    try:
        st.session_state.participant = chat_log.update_participant(
            participant["id"], durations={**participant["durations"], "chat": elapsed})
    except Exception as e:
        # 秒数の途中経過は次のターンでまた書くので、書けなくても続ける
        log_error("チャットの秒数を記録できませんでした", e)
    return True


def finish_chat(participant):
    """「チャットを終える」を押したとき（ボタンの on_click。画面を描き直す前に呼ばれる）。
    on_click の中の例外も Streamlit に渡さず、ここで捕まえる"""
    try:
        advance(participant, "post")
    except Exception as e:
        log_error("チャットを終えられませんでした", e)
        st.session_state.finish_error = True


def show_finish_button(participant, n_turns):
    """MAX_TURNS 回やりとりしたら「事後アンケートに進む」を出す。それまでは、あと何回かを出す。
    参加者が途中でチャットを終えることはできない"""
    if st.session_state.pop("finish_error", False):
        st.error(phrases("うまく処理できませんでした。お手数ですが、もう一度「事後アンケートに進む」を押してください。"))
    if n_turns >= experiment.MAX_TURNS:
        # 画面の高さに収まるよう、ボタンと知らせは1行に並べる
        with st.container(horizontal=True, vertical_alignment="center"):
            st.button("事後アンケートに進む", type="primary", on_click=finish_chat, args=(participant,))
            st.markdown(phrases("チャットは終わりです。お疲れさまでした。"))
    else:
        st.caption(phrases(f"あと{experiment.MAX_TURNS - n_turns}回やりとりすると、チャットが終わります"))


def message_box(form_slot, waiting_area, closed):
    """入力欄と送信ボタン。送信されたら、その文章（前後の空白を除く）を返す。それ以外は None。
    Enter は改行で、送信は「送信」ボタンか ⌘+Enter（Windows は Ctrl+Enter）。日本語の変換を確定する Enter で送られないようにする。
    送信されたら、返事とイラストがそろって記録を書き終える（このスクリプトの実行が終わる）まで、押せない入力欄に差し替える。
    待つ間にもう一度送信されると実行がやり直され、このターンの記録が失われるため。
    差し替えは、フォームを入れた form_slot（st.empty）を空にして、押せない入力欄を waiting_area（st.empty）に出す形にする
    （フォームの入った st.empty の中身を、中に複数の要素がある入れ物に置き換えると、ブラウザ側の Streamlit がエラーで止まり画面が真っ白になる）。
    waiting_area はフォームを描いた直後に毎回空にする。空にしないと、前の実行で出した押せない入力欄が、
    この実行が終わるまで（群3ではイラストを出し終えるまで）フォームの下に残り、入力欄が2つ並んで見える"""
    placeholder = "チャットは終わりです" if closed else "メッセージを入力（Enter で改行）"
    # 送った文章を入力欄から消す。送信中は入力欄を画面から外すので、フォームの clear_on_submit では消えず、
    # 描き直したときに前の文章が戻ってしまう。そのため、描く前に中身を空にしておく
    if st.session_state.pop("message_sent", False):
        st.session_state.message_text = ""
    with form_slot.form("message_form", border=False):
        text = st.text_area("メッセージ", placeholder=placeholder, height=80, disabled=closed,
                            label_visibility="collapsed", key="message_text")
        with st.container(horizontal=True, horizontal_alignment="right"):
            sent = st.form_submit_button("送信", type="primary", disabled=closed)
    waiting_area.empty()
    text = (text or "").strip()
    if not (sent and text):
        return None
    st.session_state.message_sent = True
    form_slot.empty()
    with waiting_area.container():
        st.text_area("メッセージ", placeholder="返事を待っています…", height=80, disabled=True,
                     label_visibility="collapsed", key="message_text_waiting")
        with st.container(horizontal=True, horizontal_alignment="right"):
            st.button("送信", type="primary", disabled=True, key="message_send_waiting")
    return text


# チャット画面で、会話の枠より上と下（見出し・説明・注意書き・入力欄・終了ボタンの場所・余白）が使う高さ
CHAT_FIXED_HEIGHT = "31rem"


def fit_chat_to_window():
    """チャット画面全体をブラウザの高さに収め、ページをスクロールさせない（会話の枠の中だけがスクロールする）。
    ページがスクロールしていると、送信して画面を描き直す間に一部の要素がいったん消えてページが縮み、表示位置が飛ぶため。
    会話の枠の高さを「画面の高さ − CHAT_FIXED_HEIGHT」にし、送信中に高さが変わる場所（入力欄・終了ボタン）は高さを保ち、イラストも画面の高さに収める"""
    st.markdown(f"""<style>
[data-testid="stMainBlockContainer"] {{ padding-top: 1rem; padding-bottom: 1rem; }}
/* 会話の枠を広く取るため、チャット画面の見出しは小さめにする */
[data-testid="stMainBlockContainer"] h1 {{ font-size: 1.75rem; padding-top: 0; }}
/* 外側の枠は flex-basis（flex: 0 0 480px）で高さが決まっているので、height と一緒に flex も上書きする */
[data-testid="stLayoutWrapper"]:has(> .st-key-messages), .st-key-messages {{
  height: max(14rem, calc(100vh - {CHAT_FIXED_HEIGHT})) !important;
  flex: 0 0 auto !important;
}}
.st-key-message_box {{ min-height: 9.5rem; }}
.st-key-finish_box {{ min-height: 2.5rem; }}
/* 群3のイラストも画面の高さに収める（縦に長くなってページがスクロールしないように） */
.st-key-illustration img {{ max-height: calc(100vh - 16rem); object-fit: contain; }}
</style>""", unsafe_allow_html=True)


def chat_page(participant):
    condition = experiment.CONDITIONS[participant["condition"]]
    stage_seconds(participant)
    history = load_history(participant["chat_session_id"])
    n_turns = sum(msg.type == "human" for msg in history.messages)

    pin_illustration_column()
    st.markdown(phrases(survey.chat_intro(experiment.MAX_TURNS)))
    st.warning(phrases("実名や学校名、連絡先など、個人を特定できる情報は書かないでください。"), icon=":material/info:")

    # チャットの列の幅は3群で同じにする（群1・群2はイラストの列を空けておく）
    chat_col, illustration_col = st.columns([3, 2])
    with chat_col:
        # 会話は高さを決めた枠の中に出し、新しい発言が来たら一番下まで送る（height は自動で送るのに要る。実際の高さは下の CSS）
        messages_area = st.container(height=480, autoscroll=True, key="messages")
        with st.container(key="message_box"):
            form_slot = st.empty()
            waiting_area = st.empty()
        # 終了ボタンの場所。実行し直すたびにいったん空にし、応答とイラストがそろって記録を書き終えてから出す
        # （応答を待つ間に押されて実行がやり直され、このターンの記録が失われるのを防ぐ）
        with st.container(key="finish_box"):
            finish_slot = st.empty()
    fit_chat_to_window()

    closed = n_turns >= experiment.MAX_TURNS
    user_input = message_box(form_slot, waiting_area, closed)
    # メールアドレスと電話番号は、LLM に送る前に伏せ字にする（画面にも伏せた形で出る）
    user_input = mask(user_input) if user_input else None
    user_turn = n_turns + 1

    # 群3だけ、相談者の発言が ILLUSTRATION_EVERY 回目ごと（3, 6, 9…回目）に、返事と並行してイラストを描く
    image_future = None
    if user_input and condition.illustration and user_turn % visualizer.ILLUSTRATION_EVERY == 0:
        image_future = start_illustration(history, user_input)

    reply = None
    with messages_area:
        for msg in history.messages:
            with st.chat_message("user" if msg.type == "human" else "assistant"):
                st.write(phrases(msg.content))
        # 前のターンで起きたことの知らせ（ターンの後に描き直すので、そのとき出したものはここで出し直す）
        for notice in st.session_state.pop("chat_notices", []):
            st.error(phrases(notice))
        if user_input:
            with st.chat_message("user"):
                st.write(phrases(user_input))
            with st.chat_message("assistant"):
                reply, reply_seconds = get_reply(condition, user_input, history)
            # イラストを描いている間は入力欄が使えないので、その理由を返事のすぐ下に出す（描き終わったら消す）
            wait_notice = st.empty()
            if image_future and reply:
                wait_notice.info(phrases("振り返りのイラストを描いています。描き終わると、次のメッセージを送れます。"),
                                 icon=":material/palette:")

    # 返事を見せてから、並行して描いていたイラストを受け取って出す
    # 返事を作れなかったときは、このターンは記録しないので、描いたイラストも使わない
    previous_illustration = st.session_state.illustration
    illustration = illustration_error = None
    # 最初の発言を送るまでは、イラストの列を出さない（チャットを始める前の画面は3群で同じにする）
    if condition.illustration and (n_turns or user_input):
        with illustration_col, st.container(key="illustration"):
            illustration, illustration_error = show_illustration(image_future if reply else None)
        if image_future and reply:
            wait_notice.empty()

    notices = []
    if user_input and not reply:
        notices.append("うまく返事を作れませんでした。お手数ですが、もう一度送ってください。")
    if reply:
        if save_turn(participant, user_turn, user_input, reply, reply_seconds, illustration, illustration_error):
            participant = st.session_state.participant
            n_turns = user_turn
            if illustration_error:
                notices.append("イラストを描けませんでした。前の絵のまま続けます。")
        else:
            # 記録できなかったターンは無かったことにする（画面と記録をそろえ、リロードしたときに食い違わないようにする）
            del history.messages[-2:]
            st.session_state.illustration = previous_illustration
            notices.append("うまく記録できませんでした。お手数ですが、同じ内容をもう一度送ってください。")

    with finish_slot.container():
        show_finish_button(participant, n_turns)

    # 送信したターンを終えたら描き直す。送信中は入力欄を押せない形に差し替えているので、描き直して入力欄を戻す
    # （最後のターンなら、入力欄を閉じた状態になる）。知らせは描き直した後に出す
    if user_input:
        st.session_state.chat_notices = notices
        st.rerun()


# ---- 4. 事後アンケート ----

def post_page(participant):
    stage_seconds(participant)
    answers = survey.show_survey(*survey.post_page(participant["condition"]), f"post_{participant['id']}")
    if answers:
        advance(participant, "done", post_survey=answers)
        st.rerun()


# ---- 5. 終了 ----

def done_page(participant):
    st.title(phrases("ご協力ありがとうございました"))
    st.markdown(phrases("以上で実験は終わりです。下の完了コードを控えて、参加確認フォームに入力してください。"))
    st.subheader("完了コード")
    st.code(experiment.COMPLETION_CODE or "（完了コードが設定されていません）", language=None)
    if experiment.CONFIRMATION_FORM_URL:
        st.link_button("参加確認フォームを開く", experiment.CONFIRMATION_FORM_URL, type="primary")
    st.caption(phrases("参加確認フォームでお聞きするメールアドレスは、この実験の回答やチャットの内容とは結び付けずに管理します。"))


PAGES = {"pre": pre_page, "chat": chat_page, "post": post_page, "done": done_page}

# 想定外の例外も Streamlit に渡さない（渡すとメッセージとトレースバックがログに出る）。
# st.rerun() と st.stop() の例外は BaseException なので、ここでは捕まえずにそのまま通す
try:
    participant = load_participant()
    in_chat = participant is not None and participant["status"] == "chat"
    st.set_page_config(page_title="悩み相談チャットの実験", layout="wide" if in_chat else "centered")
    hide_header()
    break_at_phrases()
    if load_test.ENABLED:
        # 本番で誤って偽物のまま動かしていても気付けるよう、どの画面にも出す（レイアウトを崩さないよう右上に重ねる）
        st.markdown('<div style="position:fixed;top:0.5rem;right:0.5rem;z-index:999999;background:#d93025;color:#fff;'
                    'padding:0.3rem 0.8rem;border-radius:0.4rem;font-weight:bold">負荷テスト中：応答とイラストは偽物です</div>',
                    unsafe_allow_html=True)
    if not in_chat:
        widen_page()
    if participant is None:
        consent_page()
    else:
        PAGES[participant["status"]](participant)
except Exception as e:
    log_error("処理を続けられませんでした", e)
    st.error(phrases(GENERIC_ERROR))
