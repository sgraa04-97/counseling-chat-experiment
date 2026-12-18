"""負荷テスト A：本物のブラウザ（Chrome）を N 人分同時に動かし、同意 → 事前アンケート → チャット15回 → 事後アンケート → 終了 までを通す。

相手のアプリは LOAD_TEST_FAKE_LLM=1 で動かしておく（応答とイラストが偽物になり、API の費用がかからない）。
本番のアプリには絶対に向けない（参加者の記録が N 人分増え、本物の API も呼ばれる）。

使い方（README の「負荷テスト」を参照）:
    uv run --no-project --with playwright python loadtest/app_load.py https://xxxx.streamlit.app --users 10
    uv run --no-project --with playwright python loadtest/app_load.py http://localhost:8501 --users 2 --headed

結果は画面に要約を出し、1人ずつの詳細を loadtest/results/app_<日時>.json に保存する。
"""

import argparse
import asyncio
import json
import statistics
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from playwright.async_api import async_playwright

RESULTS_DIR = Path(__file__).parent / "results"

# アンケートの自由記述に入れる文（悩みの設問は50文字以上が必要）
SURVEY_TEXT = "これは負荷テスト用の回答です。部活の同期と意見が合わず、最近は話しかけづらくなっていて、どうしたらいいか迷っています。"
CHAT_TEXT = "負荷テストのメッセージです。最近、友だちとの関係で少し悩んでいます。"

# 1つの操作を待つ上限（秒）。偽物のイラストは判断＋描画で30秒ほど待つので、それより長くする
STEP_TIMEOUT = 180

# アンケートのフォーム（チャットの入力欄もフォームなので、それは除く）
SURVEY_FORM = "[data-testid='stForm']:not(.st-key-message_box *)"

# アンケートのフォームの文字（ページが変わったかを見る）。入力中だけ出る「Press ⌘+Enter to submit form」の案内は除く。
# 案内は送信ボタンを押すと消えるので、含めるとページが変わっていないのに変わったと見てしまう
SURVEY_FORM_TEXT = """() => {
    const form = document.querySelector('[data-testid="stForm"]:not(.st-key-message_box *)');
    if (!form) return null;
    const copy = form.cloneNode(true);
    copy.querySelectorAll('[data-testid="InputInstructions"]').forEach(e => e.remove());
    return copy.textContent;
}"""


def app_url(base):
    """Streamlit Community Cloud の URL は、アプリが iframe の中にあるので、中身を直接開く /~/+/ を付ける"""
    base = base.rstrip("/")
    if urlparse(base).hostname.endswith(".streamlit.app") and "/~/+" not in base:
        base += "/~/+/"
    return base


async def wait_app_idle(page):
    """Streamlit が再実行を終えるまで待つ（右上の「Running…」の表示が消えるまで）"""
    await page.wait_for_timeout(300)
    await page.wait_for_function(
        "() => !document.querySelector('[data-testid=\"stStatusWidget\"]')", timeout=STEP_TIMEOUT * 1000)


async def wait_page_settled(page, quiet_ms=1000):
    """画面の描き直しが終わるまで待つ。「Running…」の表示も、描き直す前の古い要素（data-stale）も無い状態が quiet_ms 続くまで。
    混んでいると描き直しが遅れ、途中で選択肢を押すと、描き終わったときに選んだ内容が消えるため"""
    await page.wait_for_function(
        """quiet => {
            const busy = document.querySelector('[data-testid="stStatusWidget"]') || document.querySelector('[data-stale="true"]');
            const now = performance.now();
            if (busy || !window.__settledSince) { window.__settledSince = busy ? null : now; return false; }
            return now - window.__settledSince >= quiet;
        }""", arg=quiet_ms, polling=200, timeout=STEP_TIMEOUT * 1000)
    await page.evaluate("() => { window.__settledSince = null; }")


async def fill_survey_form(form):
    """フォームの設問にすべて答える。何度呼んでも同じ答えになる（答えてある設問はそのままにする）"""
    # 選択肢は、どの設問も先頭を選ぶ
    for group in await form.locator("[role='radiogroup']").all():
        if not await group.locator("input:checked").count():
            await group.locator("label").first.click()
    # 複数選択は先頭だけチェックする
    checkboxes = await form.locator("[data-testid='stCheckbox']").all()
    if checkboxes and not await checkboxes[0].locator("input:checked").count():
        await checkboxes[0].locator("label").click()
    for box in await form.locator("textarea:not([disabled])").all():
        if await box.input_value() != SURVEY_TEXT:
            await box.fill(SURVEY_TEXT)
        # 欄から外れて値を確定させる（すぐ送信すると、入れた文がアプリに届く前に送られ、未回答になることがある）
        await box.blur()


async def survey_form_complete(form):
    """すべての選択肢の設問が選ばれ、すべての自由記述が埋まっているか"""
    for group in await form.locator("[role='radiogroup']").all():
        if not await group.locator("input:checked").count():
            return False
    for box in await form.locator("textarea:not([disabled])").all():
        if await box.input_value() != SURVEY_TEXT:
            return False
    return True


async def answer_survey_pages(page, title, log):
    """アンケートを最後のページまで答える。title の見出しが消えたら（次の画面に進んだら）終わり"""
    for page_no in range(1, 10):
        form = page.locator(SURVEY_FORM).first
        await form.wait_for(timeout=STEP_TIMEOUT * 1000)
        # 描き直しが終わってから答え、送る前に全部答えてあるかを確かめる（外れていたら答え直す）
        for _ in range(3):
            await wait_page_settled(page)
            await fill_survey_form(form)
            await page.wait_for_timeout(500)
            if await survey_form_complete(form):
                break
        before = await page.evaluate(f"() => ({SURVEY_FORM_TEXT})()")
        start = time.monotonic()
        await form.locator("[data-testid='stBaseButton-primaryFormSubmit']").click()
        # 次のページ（または次の画面）に変わるか、答えが足りないと出るまで待つ
        await page.wait_for_function(
            f"""([before, title]) => {{
                const heading = [...document.querySelectorAll('h1')].some(h => h.innerText.includes(title));
                const text = ({SURVEY_FORM_TEXT})();
                const alert = [...document.querySelectorAll('[data-testid="stAlert"]')]
                    .some(a => a.innerText.includes('まだ答えていない') || a.innerText.includes('足りない'));
                return !heading || (text !== null && text !== before) || alert;
            }}""", arg=[before, title], timeout=STEP_TIMEOUT * 1000)
        await wait_app_idle(page)
        log.append({"step": f"{title} p{page_no}", "seconds": round(time.monotonic() - start, 2)})
        if not await page.get_by_role("heading", name=title).count():
            return
        errors = await page.locator("[data-testid='stAlert']").all_inner_texts()
        if errors and any("まだ答えていない" in e or "足りない" in e for e in errors):
            raise RuntimeError(f"{title} p{page_no} で進めない: {errors}")
    raise RuntimeError(f"{title} が終わらない")


async def run_user(browser, url, user_no, start_delay, turns):
    """1人分を最後まで通す。かかった秒数と、起きたエラーを返す"""
    await asyncio.sleep(start_delay)
    result = {"user": user_no, "steps": [], "turns": [], "page_errors": [], "error": None, "group3": False}
    context = await browser.new_context(viewport={"width": 1280, "height": 800})
    page = await context.new_page()
    page.on("pageerror", lambda e: result["page_errors"].append(str(e)))
    started = time.monotonic()
    try:
        t = time.monotonic()
        await page.goto(url, timeout=STEP_TIMEOUT * 1000)
        await page.get_by_text("同意します").wait_for(timeout=STEP_TIMEOUT * 1000)
        result["steps"].append({"step": "最初の画面", "seconds": round(time.monotonic() - t, 2)})

        t = time.monotonic()
        await page.get_by_text("同意します").click()
        await page.get_by_role("button", name="同意して始める").click()
        await page.get_by_role("heading", name="事前アンケート").wait_for(timeout=STEP_TIMEOUT * 1000)
        await wait_app_idle(page)
        result["steps"].append({"step": "同意", "seconds": round(time.monotonic() - t, 2)})
        result["participant_url"] = page.url

        await answer_survey_pages(page, "事前アンケート", result["steps"])

        # チャット
        box = page.locator(".st-key-message_box textarea")
        finish = page.get_by_role("button", name="事後アンケートに進む")
        messages = page.locator(".st-key-messages [data-testid='stChatMessage']")
        await box.wait_for(timeout=STEP_TIMEOUT * 1000)
        for turn in range(1, turns + 1):
            n_messages = await messages.count()
            t = time.monotonic()
            await box.fill(f"{CHAT_TEXT}（{turn}回目）")
            await page.locator(".st-key-message_box").get_by_role("button", name="送信").click()
            # 自分の発言と返事の2つが会話に増え、入力欄が戻るまで待つ（最後のターンでは「事後アンケートに進む」が出る）
            await page.wait_for_function(
                """n => {
                    const count = document.querySelectorAll('.st-key-messages [data-testid="stChatMessage"]').length;
                    const box = document.querySelector('.st-key-message_box textarea');
                    const ready = box && !box.disabled && box.placeholder.startsWith('メッセージ');
                    const done = [...document.querySelectorAll('button')].some(b => b.innerText.includes('事後アンケートに進む'));
                    return count >= n + 2 && (ready || done);
                }""", arg=n_messages, timeout=STEP_TIMEOUT * 1000)
            result["turns"].append(round(time.monotonic() - t, 2))
            if await page.locator(".st-key-illustration img").count():
                result["group3"] = True
            if await finish.count():
                break

        t = time.monotonic()
        await finish.click()
        await page.get_by_role("heading", name="事後アンケート").wait_for(timeout=STEP_TIMEOUT * 1000)
        await wait_app_idle(page)
        result["steps"].append({"step": "チャット終了", "seconds": round(time.monotonic() - t, 2)})

        await answer_survey_pages(page, "事後アンケート", result["steps"])
        await page.get_by_role("heading", name="ご協力ありがとうございました").wait_for(timeout=STEP_TIMEOUT * 1000)
    except Exception as e:  # 1人が失敗しても、ほかの人は続ける
        result["error"] = f"{type(e).__name__}: {str(e).splitlines()[0]}"
        result["failed_at"] = page.url
        RESULTS_DIR.mkdir(exist_ok=True)
        await page.screenshot(path=RESULTS_DIR / f"failed_user{user_no}.png", full_page=True)
    result["total_seconds"] = round(time.monotonic() - started, 1)
    await context.close()
    status = "失敗 " + result["error"] if result["error"] else "完了"
    print(f"  user{user_no:02d}: {status}（{result['total_seconds']}秒、チャット{len(result['turns'])}回）", flush=True)
    return result


def percentile(values, p):
    values = sorted(values)
    return values[min(len(values) - 1, round(p / 100 * (len(values) - 1)))]


def summarize(results, users):
    done = [r for r in results if not r["error"]]
    turns = [s for r in results for s in r["turns"]]
    print(f"\n完了 {len(done)}/{users} 人（群3 を引いた人 {sum(r['group3'] for r in results)} 人）")
    if turns:
        print(f"チャット1回の待ち時間（送信 → 返事）: 中央値 {statistics.median(turns):.1f}秒 / "
              f"95% {percentile(turns, 95):.1f}秒 / 最大 {max(turns):.1f}秒（{len(turns)}回）")
    steps = {}
    for r in results:
        for s in r["steps"]:
            steps.setdefault(s["step"], []).append(s["seconds"])
    for name, values in steps.items():
        print(f"  {name}: 中央値 {statistics.median(values):.1f}秒 / 最大 {max(values):.1f}秒")
    errors = [r for r in results if r["error"]]
    for r in errors:
        print(f"  失敗 user{r['user']:02d}: {r['error']}")
    page_errors = sum(len(r["page_errors"]) for r in results)
    if page_errors:
        print(f"ブラウザの JavaScript エラー: {page_errors}件（詳細は JSON）")


async def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("url", help="負荷テスト用のアプリの URL（本番には向けない）")
    parser.add_argument("--users", type=int, default=10, help="同時に動かす人数")
    parser.add_argument("--ramp", type=float, default=20, help="全員が始めるまでの秒数（この間に均等にずらして始める）")
    parser.add_argument("--turns", type=int, default=15, help="チャットで送る回数の上限")
    parser.add_argument("--headed", action="store_true", help="ブラウザの画面を出す（少人数で動きを見るとき）")
    args = parser.parse_args()

    url = app_url(args.url)
    print(f"{url} に {args.users} 人（{args.ramp:.0f}秒かけて順に開始）")
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome", headless=not args.headed)
        delays = [i * args.ramp / max(1, args.users - 1) if args.users > 1 else 0 for i in range(args.users)]
        results = await asyncio.gather(*(run_user(browser, url, i + 1, d, args.turns) for i, d in enumerate(delays)))
        await browser.close()

    summarize(results, args.users)
    RESULTS_DIR.mkdir(exist_ok=True)
    path = RESULTS_DIR / f"app_{datetime.now():%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps({"url": url, "users": args.users, "results": results}, ensure_ascii=False, indent=2))
    print(f"詳細: {path}")


if __name__ == "__main__":
    asyncio.run(main())
