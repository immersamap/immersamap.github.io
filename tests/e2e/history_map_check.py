"""日本の歴史地図（/history/）を確かめる（2026-12-19）。

    .venv/bin/python tests/e2e/history_map_check.py                              # 手元のファイル（file://）
    .venv/bin/python tests/e2e/history_map_check.py https://immersamap.github.io/  # 公開サイト
    --shots docs/test_results/YYYYMMDD  で画面写真を残す

テスト設計: docs/test_design/history_map.md
"""
import json
import re
import subprocess
import sys
import urllib.error
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import build_history_points as bhp  # noqa: E402

args = [a for a in sys.argv[1:] if not a.startswith("--")]
SHOTS = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else None
if SHOTS in args:
    args.remove(SHOTS)
BASE = args[0] if args else ROOT.as_uri() + "/"
LIVE = BASE.startswith("http")
URL = BASE + ("history/" if LIVE else "history/index.html")
MARKERS = "#map path.leaflet-interactive"
TAGS = re.compile(r"<[a-z/!]", re.I)

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))


def shot(page, name, **kw):
    if SHOTS:
        page.screenshot(path=f"{SHOTS}_history_{name}.jpg", quality=80, **kw)


def open_page(browser, hash_="", viewport=(1280, 800), route=None, wait=1500):
    page = browser.new_page(service_workers="block", viewport={"width": viewport[0], "height": viewport[1]})
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    if route:
        for pattern, handler in route:
            page.route(pattern, handler)
    page.goto(URL + hash_, wait_until="domcontentloaded")
    page.wait_for_timeout(wait)
    return page


def items(page):
    return page.eval_on_selector_all("#list button", "bs => bs.map(b => b.dataset.id)")


DATA = json.loads(re.search(r"window\.HISTORY = (\{.*\});", (ROOT / "history/points.js").read_text(encoding="utf-8"), re.S).group(1))
POINTS = DATA["points"]
BY_ID = {p["id"]: p for p in POINTS}
ERA = {e["id"]: e for e in DATA["eras"]}

# ---- D データと作る道具（ブラウザなし）----
rows = bhp.read_rows()
check("D1 表の形の検査に通る（id・時代・年・座標・説明の長さ）", bhp.check_shape(rows) == [], str(bhp.check_shape(rows)[:3]))
check("D1 points.js の件数と表の行数が同じ", len(POINTS) == len(rows), f"{len(POINTS)} / {len(rows)}")
check("D1 points.js は年の順", [p["year"] for p in POINTS] == sorted(p["year"] for p in POINTS))
before = (ROOT / "history/points.js").read_bytes()
out = subprocess.run([sys.executable, str(ROOT / "tools/build_history_points.py"), "--offline"], capture_output=True, text=True)
check("D2 作り直しても points.js が変わらない（表と出力がそろっている）",
      out.returncode == 0 and (ROOT / "history/points.js").read_bytes() == before, out.stderr[-200:])
check("D3 文字に HTML のタグが入っていない", not [p["id"] for p in POINTS if any(TAGS.search(p[k]) for k in ("title", "place", "desc"))])
check("D3 時代の色は全部ちがう", len({e["color"] for e in DATA["eras"]}) == len(DATA["eras"]))


def bad(**kw):
    r = dict(rows[0])
    r.update(kw)
    return bhp.check_shape([r])


check("D4 異常: 無い時代のキーを止める", any("時代のキー" in e for e in bad(era="sengoku")))
check("D4 異常: 時代の範囲の外の年を止める", any("の外" in e for e in bad(year="1900")))
check("D4 異常: 日本の外の座標を止める", any("日本の外" in e for e in bad(lat="10.0")))
check("D4 異常: 数でない年を止める", any("数でない" in e for e in bad(year="千年")))
check("D4 異常: 長すぎる説明を止める", any("長い" in e for e in bad(desc="あ" * 200)))
check("D4 異常: 空の題を止める", any("title が空" in e for e in bad(title=" ")))
check("D4 異常: id の重複を止める", any("重複" in e for e in bhp.check_shape([rows[0], dict(rows[0])])))

# Wikipedia の返事を差し替えて、作る道具の異常系を確かめる（通信しない）
orig_api, orig_sleep = bhp.api, bhp.time.sleep
bhp.time.sleep = lambda s: None
try:
    def fake_api(endpoint, params):
        if endpoint == bhp.API:
            pages = [{"title": t, "missing": True} if t == "無い記事" else
                     {"title": t, "pageprops": {"wikibase_item": "Q1"}} for t in params["titles"].split("|")]
            return {"query": {"pages": pages}}
        return {"entities": {"Q1": {"claims": {"P625": [{"rank": "normal", "mainsnak": {"datavalue": {"value": {"latitude": 35.0, "longitude": 135.0}}}}]}}}}
    bhp.api = fake_api
    r = dict(rows[0], article="無い記事", coord_article=rows[0]["article"], lat="35.0", lng="135.0")
    e, w, _ = bhp.check_wiki([r])
    check("D5 異常: Wikipedia に無い記事名を止める", any("無い" in x for x in e), str(e))
    r = dict(rows[0], lat="36.0", lng="135.0")   # 約 111 km 離す
    e, w, _ = bhp.check_wiki([r])
    check("D5 異常: 座標が 20 km を超えて離れていたら止める", any("離れている" in x for x in e), str(e))
    r = dict(rows[0], lat="35.02", lng="135.0")  # 約 2.2 km
    e, w, _ = bhp.check_wiki([r])
    check("D5 2〜20 km の離れは警告だけ", not e and any("離れている" in x for x in w), str(w))

    calls = []

    def flaky(req, timeout):
        calls.append(timeout)
        raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, None)
    bhp.api = orig_api
    orig_open = bhp.urllib.request.urlopen
    bhp.urllib.request.urlopen = flaky
    try:
        bhp.api(bhp.API, {"action": "query"})
        check("D6 異常: 429 が続いたら例外で止まる", False)
    except RuntimeError:
        check("D6 異常: 429 が続いたら決めた回数やり直して例外で止まる", len(calls) == bhp.RETRIES and all(t == bhp.TIMEOUT_SEC for t in calls), str(calls))
    finally:
        bhp.urllib.request.urlopen = orig_open
finally:
    bhp.api, bhp.time.sleep = orig_api, orig_sleep

with sync_playwright() as p:
    browser = p.chromium.launch()

    # ---- H1 開いたとき ----
    page = open_page(browser)
    ids = items(page)
    check("H1 一覧に全部の出来事が年の順に出る", ids == [p["id"] for p in POINTS], f"{len(ids)}")
    check("H1 地図に全部の点が出る", page.locator(MARKERS).count() == len(POINTS), str(page.locator(MARKERS).count()))
    check("H1 件数の表示", page.inner_text("#count") == f"{len(POINTS)} 件")
    check("H1 検索に出さない（noindex）", page.get_attribute('meta[name="robots"]', "content") == "noindex")
    check("H1 説明は閉じている・地図の知らせは出ていない", page.locator("#detail").is_hidden() and page.locator("#mapmsg").is_hidden())
    check("H1 ページのエラーが無い", not page.errors, str(page.errors))
    shot(page, "pc")

    # ---- H2 時代で絞る ----
    page.click('#eras button[data-era="edo"]')
    page.wait_for_timeout(300)
    ids = items(page)
    want = [p["id"] for p in POINTS if p["era"] == "edo"]
    check("H2 江戸を押すと江戸の出来事だけ", ids == want, f"{len(ids)} / {len(want)}")
    check("H2 地図の点も江戸だけ", page.locator(MARKERS).count() == len(want))
    check("H2 押したボタンだけ aria-pressed", page.eval_on_selector_all("#eras button[aria-pressed=true]", "bs => bs.map(b => b.dataset.era)") == ["edo"])
    shot(page, "era_edo")
    page.click('#eras button[data-era="all"]')
    page.wait_for_timeout(300)
    check("H2 すべてで元に戻る", len(items(page)) == len(POINTS))

    # ---- H3 言葉で探す ----
    page.fill("#q", "城")
    page.wait_for_timeout(500)
    ids = items(page)
    check("H3 「城」で当てはまる出来事だけ", ids and all("城" in (BY_ID[i]["title"] + BY_ID[i]["place"] + BY_ID[i]["desc"]) for i in ids), str(len(ids)))
    page.fill("#q", "京都 戦い")
    page.wait_for_timeout(500)
    ids = items(page)
    check("H3 2語は両方を含むものだけ", ids and all(all(w in json.dumps(BY_ID[i], ensure_ascii=False) for w in ("京都", "戦い")) for i in ids), str(ids))
    page.fill("#q", "ｚｚｚ存在しない")
    page.wait_for_timeout(500)
    check("H3 当てはまらないと「ありません」・点も消える", not items(page) and page.locator("#empty").is_visible() and page.locator(MARKERS).count() == 0)
    shot(page, "empty")
    page.fill("#q", "")
    page.wait_for_timeout(500)
    check("H3 消すと全部に戻る", len(items(page)) == len(POINTS))

    # ---- H4 一覧から選ぶ ----
    page.click('#list button[data-id="sekigahara"]')
    page.wait_for_timeout(1200)
    check("H4 説明に題・年・時代・場所・説明が出る",
          page.inner_text("#d-title") == "関ヶ原の戦い" and page.inner_text("#d-year") == "1600年"
          and page.inner_text("#d-era") == ERA["azuchi"]["name"] and page.inner_text("#d-desc") == BY_ID["sekigahara"]["desc"])
    check("H4 Wikipedia へのリンク", page.get_attribute("#d-wiki", "href") == "https://ja.wikipedia.org/wiki/%E9%96%A2%E3%83%B6%E5%8E%9F%E3%81%AE%E6%88%A6%E3%81%84"
          and page.get_attribute("#d-wiki", "rel") == "noopener")
    check("H4 説明が画面に見えている（一覧の下で選んでも）", page.evaluate("(() => { const r = document.getElementById('detail').getBoundingClientRect(); return r.top >= 0 && r.top < innerHeight - 100; })()"))
    check("H4 アドレスに #p=sekigahara", page.evaluate("location.hash") == "#p=sekigahara")
    check("H4 一覧で選んだ行に印", page.get_attribute('#list button[data-id="sekigahara"]', "aria-current") == "true")
    check("H4 地図の点が大きくなる", page.evaluate("document.querySelectorAll('#map path.leaflet-interactive').length") == len(POINTS)
          and page.locator('#map path.leaflet-interactive[stroke-width="3"]').count() == 1)
    shot(page, "selected")

    # ---- H5 前・次 ----
    page.click("#next")
    page.wait_for_timeout(300)
    i = [p["id"] for p in POINTS].index("sekigahara")
    check("H5 次で年の順の次の出来事", page.evaluate("location.hash") == "#p=" + POINTS[i + 1]["id"])
    page.click("#prev")
    page.click("#prev")
    page.wait_for_timeout(300)
    check("H5 前で戻る", page.evaluate("location.hash") == "#p=" + POINTS[i - 1]["id"])
    page.click(f'#list button[data-id="{POINTS[0]["id"]}"]')
    check("H5 最初の出来事では「前」が押せない", page.is_disabled("#prev") and page.is_enabled("#next"))
    page.click(f'#list button[data-id="{POINTS[-1]["id"]}"]')
    check("H5 最後の出来事では「次」が押せない", page.is_disabled("#next") and page.is_enabled("#prev"))

    # ---- H6 絞り込みで選んだものが消えたら説明を閉じる ----
    page.click('#list button[data-id="dejima"]')
    page.click('#eras button[data-era="showa"]')
    page.wait_for_timeout(300)
    check("H6 選んだ出来事が絞り込みで消えたら説明を閉じ、#p も消す", page.locator("#detail").is_hidden() and page.evaluate("location.hash") == "")
    page.click('#eras button[data-era="all"]')

    # ---- H7 地図の点を押す ----
    page.evaluate("HISTORY_MAP.select(null)")
    page.evaluate("HISTORY_MAP.setEra('meiji')")
    page.wait_for_timeout(700)
    page.locator(MARKERS).first.click(force=True)
    page.wait_for_timeout(400)
    h = page.evaluate("location.hash")[3:]
    check("H7 地図の点を押すとその出来事の説明", h in BY_ID and BY_ID[h]["era"] == "meiji" and page.inner_text("#d-title") == BY_ID[h]["title"], h)
    check("H7 操作のあいだページのエラーが無い", not page.errors, str(page.errors))
    page.close()

    # ---- H8 共有されたアドレスで開く ----
    page = open_page(browser, "#p=dejima")
    check("H8 #p=dejima で開くと出島の説明", page.inner_text("#d-title") == "出島" and page.locator("#detail").is_visible())
    check("H8 時代のボタンが見えたまま（一覧を動かさない）", page.locator('#eras button[data-era="all"]').is_visible())
    z = page.evaluate("[HISTORY_MAP.map.getZoom(), HISTORY_MAP.map.getCenter().lat, HISTORY_MAP.map.getCenter().lng]")
    check("H8 その場所にズーム 9 で止まっている（拡大の途中で止まらない）",
          z[0] == 9 and abs(z[1] - BY_ID["dejima"]["lat"]) < 0.01 and abs(z[2] - BY_ID["dejima"]["lng"]) < 0.01
          and page.locator("#map .leaflet-zoom-anim").count() == 0, str(z))
    page.close()
    page = open_page(browser, "#p=../<script>")
    check("H8 異常: 知らない #p は無視して普通に開く", page.locator("#detail").is_hidden() and len(items(page)) == len(POINTS) and not page.errors)
    page.close()

    # ---- H9 スマホ・狭い画面 ----
    for w, h_ in ((390, 844), (320, 640)):
        page = open_page(browser, "#p=honnoji", viewport=(w, h_))
        sw = page.evaluate("document.documentElement.scrollWidth")
        box = page.locator("#map").bounding_box()
        # 時代のボタンは狭い画面では横に送る作りなので、中のボタンは除き、入れ物（#eras）の右端を見る
        right = page.evaluate("Math.max(...[...document.querySelectorAll('#panel *')].filter(e => !e.closest('#eras') || e.id === 'eras').map(e => e.getBoundingClientRect().right))")
        check(f"H9 幅{w}: 横にはみ出さない", sw <= w and right <= w + 0.5, f"scrollWidth={sw} right={right:.1f}")
        check(f"H9 幅{w}: 地図が上に 200px 以上の高さで出る", box and box["y"] < 120 and box["height"] >= 200, str(box))
        zz = page.evaluate("HISTORY_MAP.map.getZoom()")
        check(f"H9 幅{w}: 共有アドレスで開くとズーム 9（拡大の途中で止まらない）", zz == 9, str(zz))
        page.click('#list button[data-id="dejima"]')
        page.wait_for_timeout(1300)
        top = page.evaluate("document.getElementById('detail').getBoundingClientRect().top")
        check(f"H9 幅{w}: 一覧から選ぶと説明が見える所まで送る", 0 <= top < h_ - 100, str(top))
        check(f"H9 幅{w}: 説明が出て、ボタンの高さが 32px 以上", page.locator("#detail").is_visible()
              and min(page.eval_on_selector_all("#eras button, .step button", "bs => bs.map(b => b.getBoundingClientRect().height)")) >= 32)
        shot(page, f"sp{w}")
        page.close()

    # ---- H10 異常: 背景の地図（国土地理院）が 503 ----
    page = open_page(browser, route=[("**/cyberjapandata.gsi.go.jp/**", lambda r: r.fulfill(status=503, body="x"))], wait=2500)
    check("H10 異常: 背景の地図が来ないと知らせる", page.locator("#mapmsg").is_visible() and "背景の地図" in page.inner_text("#mapmsg"))
    check("H10 異常: 点と一覧は使える", page.locator(MARKERS).count() == len(POINTS) and len(items(page)) == len(POINTS))
    page.click('#list button[data-id="perry"]')
    check("H10 異常: 選ぶと説明が出る", page.inner_text("#d-title") == "ペリー来航" and not page.errors)
    shot(page, "tiles_503")
    page.close()

    # ---- H11 異常: 地図の部品（Leaflet）が読めない ----
    page = open_page(browser, route=[("**/cdnjs.cloudflare.com/**", lambda r: r.abort())])
    check("H11 異常: 注入が効いている（Leaflet が無い）", page.evaluate("typeof window.L") == "undefined")
    check("H11 異常: 地図を読めないと知らせる", page.locator("#mapmsg").is_visible() and "地図を読み込めません" in page.inner_text("#mapmsg"))
    page.click('#list button[data-id="hiroshima"]')
    check("H11 異常: 一覧・絞り込み・説明は使える", page.inner_text("#d-title") == "広島への原爆投下" and not page.errors, str(page.errors))
    page.click('#eras button[data-era="nara"]')
    check("H11 異常: 時代で絞れる", items(page) == [p["id"] for p in POINTS if p["era"] == "nara"])
    shot(page, "no_leaflet")
    page.close()

    # ---- H12 異常: データ（points.js）が読めない ----
    page = open_page(browser, route=[("**/points.js", lambda r: r.abort())])
    check("H12 異常: データが無いと知らせて止まる（エラーで落ちない）",
          page.locator("#mapmsg").is_visible() and "データを読み込めません" in page.inner_text("#mapmsg") and not page.errors, str(page.errors))
    page.close()

    # ---- H13 ほかのページからリンクしない・サイトマップに入れない ----
    linked = [str(f.relative_to(ROOT)) for f in ROOT.rglob("*.html")
              if "history/" not in str(f.relative_to(ROOT)) and ".venv" not in f.parts and "docs" not in f.parts
              and re.search(r'href="[^"]*history/', f.read_text(encoding="utf-8", errors="ignore"))]
    check("H13 ほかのページから /history/ へのリンクが無い", not linked, str(linked))
    check("H13 サイトマップに入っていない", "/history/" not in (ROOT / "sitemap.xml").read_text(encoding="utf-8"))
    browser.close()

n = sum(ok for _, ok in results)
print(f"{n}/{len(results)} PASS")
sys.exit(0 if n == len(results) else 1)
