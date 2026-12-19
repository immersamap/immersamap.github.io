"""日本の歴史地図（トップ /history/ と地図 /history/map/）を確かめる（2026-12-19）。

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
URL = BASE + ("history/map/" if LIVE else "history/map/index.html")
TOP = BASE + ("history/" if LIVE else "history/index.html")
TOKYO = {"latitude": 35.6812, "longitude": 139.7671}  # 東京駅
MARKERS = "#map path.leaflet-interactive"
TAGS = re.compile(r"<[a-z/!]", re.I)

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))


def shot(page, name, **kw):
    if SHOTS:
        page.screenshot(path=f"{SHOTS}_history_{name}.jpg", quality=80, **kw)


def fake_geo(code=None, lat=None, lng=None):
    """navigator.geolocation を差し替える（code があればそのエラー、無ければその位置を返す）。"""
    if code == "none":
        return "delete Navigator.prototype.geolocation;"
    body = (f"err({{code: {code}, message: 'x'}})" if code
            else f"ok({{coords: {{latitude: {lat}, longitude: {lng}, accuracy: 50}}}})")
    return ("Object.defineProperty(Navigator.prototype, 'geolocation', {get() { return {getCurrentPosition(ok, err) {"
            f"window.__geoCalls = (window.__geoCalls || 0) + 1; setTimeout(() => {body}, 50); }}}} }}}});")


def open_page(browser, hash_="", viewport=(1280, 800), route=None, wait=1500, geo=None, init=None, url=None):
    """geo: 位置を許可して渡す（dict）。init: ページより先に流すスクリプト（位置の差し替えなど）。"""
    ctx = {"service_workers": "block", "viewport": {"width": viewport[0], "height": viewport[1]}}
    if geo:
        ctx.update(geolocation=geo, permissions=["geolocation"])
    page = browser.new_context(**ctx).new_page()
    if init:
        page.add_init_script(init)
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    if route:
        for pattern, handler in route:
            page.route(pattern, handler)
    page.goto((url or URL) + hash_, wait_until="domcontentloaded")
    page.wait_for_timeout(wait)
    return page


def items(page):
    return page.eval_on_selector_all("#list button", "bs => bs.map(b => b.dataset.id)")


DATA = json.loads(re.search(r"window\.HISTORY = (\{.*\});", (ROOT / "history/points.js").read_text(encoding="utf-8"), re.S).group(1))
POINTS = DATA["points"]
BY_ID = {p["id"]: p for p in POINTS}
ERA = {e["id"]: e for e in DATA["eras"]}
CATS = [c["id"] for c in DATA["cats"]]


def zoom_center(page):
    return page.evaluate("[HISTORY_MAP.map.getZoom(), HISTORY_MAP.map.getCenter().lat, HISTORY_MAP.map.getCenter().lng]")


def near(zc, lat, lng, tol=0.02):
    return abs(zc[1] - lat) < tol and abs(zc[2] - lng) < tol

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
check("D4 異常: 無い種類を止める", any("種類" in e for e in bad(cats="castle,zoo")))
check("D4 異常: 種類が空・重複なら止める", any("種類" in e for e in bad(cats="")) and any("種類" in e for e in bad(cats="castle,castle")))
check("D4 どの点にも種類がある・種類はどれも点を持つ", all(p["cats"] for p in POINTS) and all(any(c in p["cats"] for p in POINTS) for c in CATS))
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

    def fake_api_year(endpoint, params):
        if endpoint == bhp.API:
            return fake_api(endpoint, params)
        return {"entities": {"Q1": {"claims": {
            "P625": [{"rank": "normal", "mainsnak": {"datavalue": {"value": {"latitude": 35.0, "longitude": 135.0}}}}],
            "P571": [{"rank": "normal", "mainsnak": {"datavalue": {"value": {"time": "+1346-00-00T00:00:00Z"}}}}]}}}}
    bhp.api = fake_api_year
    r = dict(rows[0], cats="castle", year="1597", lat="35.0", lng="135.0")
    e, w, _ = bhp.check_wiki([r])
    check("D5 城の年が Wikidata の創設と 15 年より離れたら警告", not e and any("創設" in x for x in w), str(w))

    # --fill: 空の座標を Wikidata で埋めて表に書き戻す（表は写しで試す）
    import tempfile
    bhp.api = fake_api
    orig_src = bhp.SRC
    with tempfile.TemporaryDirectory() as td:
        bhp.SRC = Path(td) / "t.tsv"
        rs = [dict(rows[0], lat="", lng=""), dict(rows[1])]
        bhp.fill(rs)
        back = bhp.read_rows()
        check("D7 --fill で空の座標を埋めて表に書く（ほかの行は変えない）",
              back[0]["lat"] == "35.00000" and back[0]["lng"] == "135.00000" and back[1] == rows[1], str(back[0]["lat"]))
        try:
            bhp.fill([dict(rows[0], lat="", lng="", coord_article="")])
            check("D7 異常: coord_article が無いと埋めずに止まる", False)
        except SystemExit:
            check("D7 異常: coord_article が無いと埋めずに止まる", True)
        try:
            bhp.fill([dict(rows[0], lat="", lng="", coord_article="無い記事")])
            check("D7 異常: 記事が無いと止まる", False)
        except SystemExit as ex:
            check("D7 異常: 記事が無いと止まる", "埋められなかった" in str(ex), str(ex))
    bhp.SRC = orig_src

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
    # 種類の名前（「城・城跡」）でも当たる（2026-12-19 種類を足した）
    hay = {p["id"]: p["title"] + p["place"] + p["desc"] + ("城・城跡" if "castle" in p["cats"] else "") for p in POINTS}
    check("H3 「城」で当てはまる出来事だけ（種類の名前も含む）", ids and sorted(ids) == sorted(i for i in hay if "城" in hay[i]), str(len(ids)))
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
        right = page.evaluate("Math.max(...[...document.querySelectorAll('#panel *')].filter(e => !e.closest('#eras, #cats') || e.id === 'eras' || e.id === 'cats').map(e => e.getBoundingClientRect().right))")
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

    # ---- C 種類で絞る ----
    def ids_with(fn):
        return [p["id"] for p in POINTS if fn(p)]

    def pressed(page, sel):
        return page.eval_on_selector_all(sel + " button[aria-pressed=true]", "bs => bs.map(b => b.dataset.cat || b.dataset.era)")

    page = open_page(browser)
    check("C1 最初は種類「すべて」が押されている", pressed(page, "#cats") == ["all"])
    page.click('#cats button[data-cat="castle"]')
    page.wait_for_timeout(300)
    check("C1 全部のときに「城・城跡」を押すと城だけ", items(page) == ids_with(lambda p: "castle" in p["cats"]) and pressed(page, "#cats") == ["castle"], str(len(items(page))))
    check("C1 地図の点も城だけ", page.locator(MARKERS).count() == len(ids_with(lambda p: "castle" in p["cats"])))
    check("C1 アドレスに ?cat=castle", page.evaluate("location.search") == "?cat=castle")
    page.click('#cats button[data-cat="battle"]')
    page.wait_for_timeout(300)
    check("C2 「古戦場」を足すと城か古戦場のどちらか", items(page) == ids_with(lambda p: {"castle", "battle"} & set(p["cats"])) and sorted(pressed(page, "#cats")) == ["battle", "castle"])
    page.click('#cats button[data-cat="castle"]')
    page.wait_for_timeout(300)
    check("C2 もう一度押すと外れる（古戦場だけ）", items(page) == ids_with(lambda p: "battle" in p["cats"]))
    page.click('#cats button[data-cat="battle"]')
    page.wait_for_timeout(300)
    check("C2 全部外すと「すべて」に戻る", len(items(page)) == len(POINTS) and pressed(page, "#cats") == ["all"] and page.evaluate("location.search") == "")
    page.fill("#q", "古戦場")
    page.wait_for_timeout(500)
    check("C3 言葉で種類の名前も探せる", set(ids_with(lambda p: "battle" in p["cats"])) <= set(items(page)))
    page.close()
    page = open_page(browser, url=URL + "?cat=castle,temple&era=edo")
    want = ids_with(lambda p: p["era"] == "edo" and {"castle", "temple"} & set(p["cats"]))
    check("C4 ?cat=castle,temple&era=edo で開くと、その絞り込みで出る", items(page) == want and sorted(pressed(page, "#cats")) == ["castle", "temple"]
          and pressed(page, "#eras") == ["edo"], f"{len(items(page))}/{len(want)}")
    page.close()
    page = open_page(browser, url=URL + "?cat=zoo&era=<b>")
    check("C4 異常: 知らない種類・時代は無視して全部で開く", len(items(page)) == len(POINTS) and not page.errors)
    shot(page, "cat_all")
    page.close()

    # ---- G 現在地 ----
    page = open_page(browser, geo=TOKYO, wait=2500)
    zc = zoom_center(page)
    check("G1 開くと現在地を出し、その近く（ズーム 10）へ寄る", zc[0] == 10 and near(zc, TOKYO["latitude"], TOKYO["longitude"])
          and page.locator("#map path.here-dot").count() == 1, str(zc))
    check("G1 点は全部出ている（種類も時代も「すべて」）", page.locator(MARKERS).count() == len(POINTS) + 1)  # +1 は現在地の点
    page.click('#list button[data-id="edojo"]')
    page.wait_for_timeout(1200)
    d = page.inner_text("#d-dist")
    check("G1 説明に現在地からの距離が出る", page.locator("#d-dist").is_visible() and re.search(r"現在地から 約[0-9.]+ km", d), d)
    shot(page, "geo_tokyo")
    page.mouse.move(400, 400)
    page.mouse.down()
    page.mouse.move(700, 600, steps=5)
    page.mouse.up()
    page.evaluate("HISTORY_MAP.map.setZoom(6, {animate: false})")
    page.click("#locbtn")
    page.wait_for_timeout(1200)
    zc = zoom_center(page)
    check("G2 地図を動かしても、現在地ボタンで現在地へ戻る（ズーム 10 以上）", zc[0] >= 10 and near(zc, TOKYO["latitude"], TOKYO["longitude"]), str(zc))
    check("G2 現在地ボタンはキーボードでも押せる（role=button・名前付き）", page.get_attribute("#locbtn", "role") == "button" and page.get_attribute("#locbtn", "aria-label") == "現在地を表示")
    page.close()

    page = open_page(browser, "#p=dejima", geo=TOKYO, wait=2500)
    zc = zoom_center(page)
    check("G3 共有アドレス（#p=）で開いたときは、現在地へ動かず出来事の場所のまま", near(zc, BY_ID["dejima"]["lat"], BY_ID["dejima"]["lng"])
          and page.locator("#map path.here-dot").count() == 1, str(zc))
    page.close()
    page = open_page(browser, url=URL + "?cat=castle&era=asuka", geo=TOKYO, wait=2500)
    zc = zoom_center(page)
    only = [p for p in POINTS if p["era"] == "asuka" and "castle" in p["cats"]]
    inside = page.evaluate("pts => pts.every(p => HISTORY_MAP.map.getBounds().contains([p[0], p[1]]))", [[p["lat"], p["lng"]] for p in only])
    check("G3 絞り込みのアドレスで開いたときは、点に合わせたまま（現在地へ動かない）",
          only and inside and not near(zc, TOKYO["latitude"], TOKYO["longitude"], 1.0), str(zc))
    page.close()

    page = open_page(browser, geo={"latitude": 48.8566, "longitude": 2.3522}, wait=2500)
    zc = zoom_center(page)
    check("G4 異常: 日本の外なら地図は動かさず、知らせる", zc[0] <= 6 and 25 < zc[1] < 45 and "日本の外" in page.inner_text("#locmsg"), str(zc))
    page.close()

    for code, word in ((1, "許可されていません"), (3, "時間がかかりすぎ"), (2, "分かりませんでした")):
        page = open_page(browser, init=fake_geo(code), wait=1500)
        calls = page.evaluate("window.__geoCalls || 0")
        silent = page.locator("#locmsg").is_hidden() and page.evaluate("HISTORY_MAP.map.getZoom()") <= 6
        page.click("#locbtn")
        page.wait_for_timeout(400)
        check(f"G5 異常: 現在地のエラー {code}：開いたときは黙って全体のまま、ボタンでは理由を出す",
              calls == 1 and silent and word in page.inner_text("#locmsg") and not page.errors, page.inner_text("#locmsg"))
        if code == 1:
            shot(page, "geo_denied")
        page.close()
    page = open_page(browser, init=fake_geo("none"))
    check("G6 異常: 位置の仕組みが無い端末でも開ける", page.evaluate("'geolocation' in navigator") is False and not page.errors and len(items(page)) == len(POINTS))
    page.click("#locbtn")
    page.wait_for_timeout(300)
    check("G6 異常: ボタンを押すと「使えません」と出す", "使えません" in page.inner_text("#locmsg"))
    page.close()
    page = open_page(browser, init=fake_geo(lat=35.6812, lng=139.7671), wait=300)
    page.mouse.move(400, 400)
    page.mouse.wheel(0, 300)
    page.wait_for_timeout(1200)
    check("G7 現在地が届く前に人が地図を動かしたら、勝手に寄らない", page.evaluate("HISTORY_MAP.state.here") is not None
          and page.evaluate("HISTORY_MAP.map.getZoom()") < 10, str(zoom_center(page)))
    page.close()

    # ---- T トップページ ----
    page = open_page(browser, url=TOP)
    check("T1 トップ：noindex・題", page.get_attribute('meta[name="robots"]', "content") == "noindex" and page.title().startswith("日本の歴史地図"))
    cnt = {k: page.inner_text(f'[data-count="{k}"]') for k in CATS + ["all"]}
    check("T1 種類ごとの件数がデータと合う", all(cnt[k] == str(len([p for p in POINTS if k in p["cats"]])) for k in CATS) and cnt["all"] == str(len(POINTS)), str(cnt))
    hrefs = page.eval_on_selector_all(".cards a", "as => as.map(a => a.getAttribute('href'))")
    check("T1 種類のカードは地図の ?cat= へ", hrefs == [f"map/?cat={c}" for c in CATS], str(hrefs))
    eras = page.eval_on_selector_all("#eras a", "as => as.map(a => [a.dataset.era, a.querySelector('.n').textContent])")
    used = [e["id"] for e in DATA["eras"] if any(p["era"] == e["id"] for p in POINTS)]
    check("T1 時代の一覧は件数つきで、地図の ?era= へ", [e[0] for e in eras] == used
          and all(n == f"{len([p for p in POINTS if p['era'] == e])} か所" for e, n in eras), str(eras[:3]))
    picks = page.eval_on_selector_all(".picks a", "as => as.map(a => a.getAttribute('href'))")
    check("T1 「まずはここから」は実在する出来事へ", picks and all(h.startswith("map/#p=") and h[7:] in BY_ID for h in picks), str(picks))
    check("T1 トップのエラーが無い", not page.errors, str(page.errors))
    shot(page, "top_pc", full_page=True)
    if LIVE:
        page.click('.cards a[data-cat="castle"]')
    else:  # file:// はフォルダへのリンクを開けないので index.html を付けて開く
        page.goto(URL + "?cat=castle", wait_until="domcontentloaded")
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(800)
    check("T2 カードから地図へ行くと城で絞られている", page.evaluate("location.search") == "?cat=castle"
          and len(items(page)) == len([p for p in POINTS if "castle" in p["cats"]]))
    page.close()
    for w, h_ in ((390, 844), (320, 640)):
        page = open_page(browser, url=TOP, viewport=(w, h_))
        sw = page.evaluate("document.documentElement.scrollWidth")
        right = page.evaluate("Math.max(...[...document.querySelectorAll('body *')].map(e => e.getBoundingClientRect().right))")
        check(f"T3 トップ 幅{w}: 横にはみ出さない", sw <= w and right <= w + 0.5, f"{sw} {right:.1f}")
        if w == 390:
            shot(page, "top_sp", full_page=True)
        page.close()
    page = open_page(browser, url=TOP, route=[("**/points.js", lambda r: r.abort())])
    check("T4 異常: データが読めなくても、カードと地図へのリンクは使える（件数は「–」）",
          page.inner_text('[data-count="castle"]') == "–" and page.locator("#eras-fallback a").is_visible()
          and page.locator(".cards a").count() == len(CATS) and not page.errors, str(page.errors))
    page.close()
    page = open_page(browser, url=TOP, hash_="#p=dejima")
    # file:// はフォルダ（map/）を開けないので、送り先のアドレスまでを見る。公開サイトでは出島の説明まで見る
    sent = "/history/map/" in page.url and page.url.endswith("#p=dejima")
    check("T5 前のアドレス（/history/#p=…）で開くと地図へ送り、その出来事を出す",
          sent and (not LIVE or page.inner_text("#d-title") == "出島"), page.url)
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
