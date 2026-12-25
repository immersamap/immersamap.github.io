"""城下町の図（/history/town/）を確かめる（2026-12-25）。

    .venv/bin/python tests/e2e/history_town_check.py                              # 手元のファイル（file://）
    .venv/bin/python tests/e2e/history_town_check.py https://immersamap.github.io/  # 公開サイト
    --shots docs/test_results/YYYYMMDD  で画面写真を残す

テスト設計: docs/test_design/history_town.md
背景の地図（OpenStreetMap・国土地理院）は、画面写真を撮るページのほかは無地の絵に差し替える（配信元に負担をかけない）。
"""
import base64
import copy
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import build_history_towns as bt  # noqa: E402

args = [a for a in sys.argv[1:] if not a.startswith("--")]
SHOTS = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else None
if SHOTS in args:
    args.remove(SHOTS)
BASE = args[0] if args else ROOT.as_uri() + "/"
LIVE = BASE.startswith("http")
URL = BASE + ("history/town/" if LIVE else "history/town/index.html")
TILES = re.compile(r"https://(tile\.openstreetmap\.org|cyberjapandata\.gsi\.go\.jp)/")
BLANK_TILE = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGN4eO8aAAU5ApbVcqvQAAAAAElFTkSuQmCC")
SRC = json.loads((ROOT / "tools" / "history_towns.json").read_text(encoding="utf-8"))
KAWAGOE = SRC["towns"][0]
POINTS = [f for f in KAWAGOE["features"] if f["type"] == "point"]

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))


def shot(page, name, **kw):
    if SHOTS:
        page.screenshot(path=f"{SHOTS}_history_town_{name}.jpg", quality=80, **kw)


def open_page(browser, query="", viewport=(1280, 800), real_tiles=False, tiles=None, init=None, routes=(), wait=1200):
    ctx = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]}, service_workers="block")
    page = ctx.new_page()
    page.errors = []
    page.tile_urls = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.on("console", lambda m: page.errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
    page.on("request", lambda r: page.tile_urls.append(r.url) if TILES.match(r.url) else None)
    if tiles:
        page.route(TILES, tiles)
    elif not real_tiles:
        page.route(TILES, lambda r: r.fulfill(status=200, body=BLANK_TILE, content_type="image/png"))
    for pattern, handler in routes:
        page.route(pattern, handler)
    if init:
        page.add_init_script(init)
    page.goto(URL + query, wait_until="load")
    page.wait_for_timeout(wait if not real_tiles else 4000)
    return page


def area_m2(ring):
    s = 0
    for (a, b), (c, d) in zip(ring, ring[1:] + ring[:1]):
        s += (b * 90200) * (c * 111000) - (d * 90200) * (a * 111000)
    return abs(s) / 2


def broken(change):
    """もとのデータを 1 か所こわして、道具が止まるか（SystemExit）を見る"""
    d = copy.deepcopy(SRC)
    change(d["towns"][0])
    try:
        bt.check(d)
    except SystemExit as e:
        return str(e)
    return None


def data_checks():
    print("== D データと道具")
    towns = bt.check(copy.deepcopy(SRC))
    check("D1 もとのデータが検査を通る", len(towns) == 1 and towns[0]["id"] == "kawagoe")
    js = (ROOT / "history" / "town" / "towns.js").read_text(encoding="utf-8")
    body = json.loads(js[js.index("window.HISTORY_TOWNS = ") + len("window.HISTORY_TOWNS = "):].rstrip().rstrip(";"))
    check("D2 towns.js がもとのデータと同じ（作り直し忘れがない）", body == towns)
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "build_history_towns.py")], capture_output=True, text=True, timeout=60, cwd=tmp)
    check("D3 道具をそのまま流すと終了コード 0", r.returncode == 0, r.stdout.strip() or r.stderr.strip())
    fs = KAWAGOE["features"]
    check("D4 どの印・線にも出どころ（https）がある", all(f["src"]["url"].startswith("https://") and f["src"]["name"] for f in fs))
    check("D5 目安のものは名前か説明に「目安」と書いてある", all("目安" in f["name"] + f["text"] for f in fs if f.get("approx")))
    ring = next(f for f in fs if f["id"] == "outline")["ring"]
    a = area_m2(ring)
    check("D6 城の範囲の広さが記録（約 32.6 万㎡）と同じ桁", 200000 < a < 400000, f"{round(a)} ㎡")
    names = {f["name"] for f in fs if f["layer"] == "town" and f["type"] == "line"}
    want = {"本町", "南町", "喜多町", "高沢町", "江戸町", "鍛冶町", "多賀町", "志義町", "志多町", "上松江町"}
    check("D7 十ヵ町が 10 そろっている", names == want, "・".join(sorted(want - names)))
    check("D8 西大手門が本町の東の端にある（50m 以内）", abs(next(f for f in fs if f["id"] == "otemon")["at"][1] - next(f for f in fs if f["id"] == "town_honmachi")["path"][-1][1]) * 90200 < 50)
    check("D9 説明は 200 字まで", max(len(f["text"]) for f in fs) <= 200)
    check("D10 書き出しに < がそのまま入らない", "<" not in js.split("\n", 1)[1])
    print("== D 異常系（こわしたデータで道具が止まる）")
    check("D11 出どころが無い", broken(lambda t: t["features"][3].pop("src")))
    check("D12 出どころが http", broken(lambda t: t["features"][3]["src"].update(url="http://example.com/")))
    check("D13 目安なのに「目安」と書いていない", broken(lambda t: t["features"][0].update(name="城の範囲", text="線。")))
    check("D14 座標が町の外", broken(lambda t: t["features"][10].update(at=[34.0, 135.0])))
    check("D15 層が無い", broken(lambda t: t["features"][10].update(layer="nai")))
    check("D16 説明が長すぎる", broken(lambda t: t["features"][10].update(text="あ" * 201)))
    check("D17 id が重なる", broken(lambda t: t["features"][11].update(id=t["features"][10]["id"])))
    check("D18 印の字が決めた字でない", broken(lambda t: t["features"][10].update(mark="<b>")))
    check("D19 線が 1 点だけ", broken(lambda t: t["features"][1].update(path=[[35.92, 139.49]])))
    check("D20 使っていない層がある", broken(lambda t: t["layers"].append({"id": "extra", "name": "余り"})))
    check("D21 町が 1 つも無い", broken(lambda t: None) is None and _empty())


def _empty():
    try:
        bt.check({"towns": []})
    except SystemExit:
        return True
    return False


def page_checks(browser):
    print("== P 画面")
    page = open_page(browser)
    check("P1 開ける・題と時代が出る", page.text_content("#title") == KAWAGOE["title"] and page.text_content("#era") == KAWAGOE["era"])
    check("P2 検索に出さない印（noindex）がある", page.get_attribute('meta[name="robots"]', "content") == "noindex")
    check("P3 印の見方が 7 行ある", page.locator("#legend button").count() == len(KAWAGOE["layers"]))
    vis = page.evaluate("__townApi.visible()")
    check("P4 はじめは全部の層が出ている", all(vis.values()) and len(vis) == 7, str(vis))
    n = page.locator("#map .tm").count()
    check("P5 印の数がデータと同じ", n == len(POINTS), f"{n} / {len(POINTS)}")
    kinds = page.evaluate("[...new Set([...document.querySelectorAll('#map .tm')].map(e => e.className.replace('tm ', '')))]")
    check("P6 印が 5 種類（門など・寺・社・武家・町）に分かれている", sorted(kinds) == ["tm-gate", "tm-samurai", "tm-shrine", "tm-temple", "tm-town"], str(kinds))
    styles = page.evaluate("""[...document.querySelectorAll('#map .tm')].reduce((o, e) => { const s = getComputedStyle(e); o[e.className] = s.backgroundColor + '|' + s.borderRadius + '|' + s.transform; return o; }, {})""")
    check("P7 種類ごとに色か形が違う", len(set(styles.values())) == 5, str(styles))
    box = page.evaluate("(() => { const b = document.getElementById('map').getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom]; })()")
    # 開いたときは城と町人の町に合わせる（離れた喜多院・妙養寺などは動かして見る。仕様 3.2）
    CORE = [f for f in POINTS if f["layer"] in ("gate", "town", "samurai")]
    inside = page.evaluate("ids => ids.map(i => __townApi.px(i))", [f["id"] for f in CORE])
    w, h = box[2] - box[0], box[3] - box[1]
    check("P8 開いたとき城・町・武家屋敷の印が全部、地図の中にある", all(0 <= x <= w and 0 <= y <= h for x, y in inside))
    check("P8a 開いたときの縮尺は 16（通りの名前が読める大きさ）", page.evaluate("__townApi.zoom()") == 16)
    near = [(a["name"], b["name"]) for i, (a, pa) in enumerate(zip(CORE, inside)) for b, pb in list(zip(CORE, inside))[i + 1:] if abs(pa[0] - pb[0]) < 14 and abs(pa[1] - pb[1]) < 14]
    check("P8b はじめの縮尺で、印どうしが半分以上重ならない", not near, str(near))
    lg = page.evaluate("(() => { const r = document.getElementById('legendbox').getBoundingClientRect(), b = document.getElementById('bg').getBoundingClientRect(), m = document.getElementById('map').getBoundingClientRect(); return [r.left - m.left, r.bottom - m.top, b.right - m.left, b.bottom - m.top]; })()")
    check("P8c 印が、印の見方・背景の切り替えの下に隠れない", not any((x > lg[0] - 12 and y < lg[1] + 12) or (x < lg[2] + 12 and y < lg[3] + 12) for x, y in inside))
    check("P9 はじめの縮尺で通りの名前が出て、印の名前は出ない", (lambda s: "town_honmachi" in s and "otemon" not in s)(page.evaluate("__townApi.labelsShown()")), f"zoom {page.evaluate('__townApi.zoom()')}")
    check("P10 説明ははじめ閉じている", page.locator("#detail").is_hidden() and page.locator("#hint").is_visible())

    page.evaluate("__townApi.open('otemon')")
    f = next(x for x in POINTS if x["id"] == "otemon")
    check("P11 印を選ぶと名前・説明・出どころが出る", page.locator("#detail").is_visible() and page.text_content("#d-name") == f["name"] and page.text_content("#d-text") == f["text"]
          and page.get_attribute("#d-src", "href") == f["src"]["url"])
    check("P12 出どころは別の画面で開く", page.get_attribute("#d-src", "target") == "_blank" and page.get_attribute("#d-src", "rel") == "noopener")
    check("P13 目安でないものに「目安」の札は出ない", page.locator("#d-approx").is_hidden())
    check("P14 選んだ印に枠が付く", page.locator("#map .tm.on").count() == 1)
    page.evaluate("__townApi.open('outline')")
    check("P15 城の範囲には「場所は目安です」の札が出る", page.locator("#d-approx").is_visible() and page.locator("#map .tm.on").count() == 0)
    page.click("#d-close")
    check("P16 × で説明が消え、案内が戻る", page.locator("#detail").is_hidden() and page.locator("#hint").is_visible())

    # 実際に印を押す（道具の口でなく画面から）
    page.locator('#map .leaflet-marker-icon[title="富士見櫓跡"]').click()
    check("P17 地図の印を押すと説明が出る", page.text_content("#d-name") == "富士見櫓跡" and page.evaluate("__townApi.selected()") == "fujimi")
    c0 = page.evaluate("__townApi.center()")
    page.mouse.click(box[2] - 120, box[3] - 200)   # 右下の、印も説明の箱も無い所
    check("P18 地図の何もない所を押すと説明が閉じる", page.locator("#detail").is_hidden())
    check("P19 印を押しても地図は動かない", page.evaluate("__townApi.center()") == c0)

    page.evaluate("__townApi.open('yojuin')")
    page.click('#legend button[data-layer="temple"]')
    check("P20 層を消すと印が消え、開いていた説明も閉じる", page.locator("#map .tm-temple").count() == 0 and page.locator("#map .tm-shrine").count() == 0
          and page.locator("#detail").is_hidden() and page.get_attribute('#legend button[data-layer="temple"]', "aria-pressed") == "false")
    check("P21 ほかの層は残る", page.locator("#map .tm-gate").count() == sum(1 for x in POINTS if x["layer"] == "gate"))
    page.click('#legend button[data-layer="temple"]')
    check("P22 もう一度押すと戻る", page.locator("#map .tm-temple").count() + page.locator("#map .tm-shrine").count() == sum(1 for x in POINTS if x["layer"] == "temple")
          and page.get_attribute('#legend button[data-layer="temple"]', "aria-pressed") == "true")
    page.click('#legend button[data-layer="town"]')
    check("P23 町の層を消すと通りの名前も消える", "town_honmachi" not in page.evaluate("__townApi.labelsShown()"))
    page.click('#legend button[data-layer="town"]')
    check("P24 戻すと通りの名前も戻る", "town_honmachi" in page.evaluate("__townApi.labelsShown()"))

    page.evaluate("void __townApi.setZoom(17)")
    page.wait_for_timeout(500)
    check("P25 拡大（17）すると印の名前も出る", "otemon" in page.evaluate("__townApi.labelsShown()"))

    page.tile_urls.clear()
    page.click('#bg button[data-bg="1960"]')
    page.wait_for_timeout(600)
    check("P26 背景を 1960年代の写真に替えられる", page.evaluate("__townApi.bg()") == "1960" and any("ort_old10" in u for u in page.tile_urls)
          and page.get_attribute('#bg button[data-bg="1960"]', "aria-pressed") == "true" and page.get_attribute('#bg button[data-bg="now"]', "aria-pressed") == "false")
    check("P27 写真の出どころ（国土地理院）が出る", "国土地理院" in page.text_content("#map .leaflet-control-attribution"))
    check("P28 背景を替えても印は残る", page.locator("#map .tm").count() == len(POINTS))
    page.click('#bg button[data-bg="now"]')
    page.wait_for_timeout(300)
    check("P29 今の地図に戻せる・出どころが OpenStreetMap になる", "OpenStreetMap" in page.text_content("#map .leaflet-control-attribution") and "国土地理院" not in page.text_content("#map .leaflet-control-attribution"))
    page.click("#about summary")
    check("P30 「この図について」に限界と出典が出る", page.locator("#aboutlist li").count() == len(KAWAGOE["about"]) and page.locator("#sources a").count() == len(KAWAGOE["sources"])
          and "絵図を重ねたものではありません" in page.text_content("#aboutlist"))
    check("P31 画面の誤りが出ていない", not page.errors, "; ".join(page.errors[:3]))
    page.context.close()

    page = open_page(browser, "?bg=1970")
    check("P32 アドレスの bg=1970 で 1970年代の写真が開く", page.evaluate("__townApi.bg()") == "1970" and any("gazo1" in u for u in page.tile_urls))
    page.context.close()
    page = open_page(browser, "?bg=nai&town=kawagoe")
    check("P33 知らない背景は今の地図になる", page.evaluate("__townApi.bg()") == "now" and page.locator("#mapmsg").is_hidden())
    page.context.close()


def abnormal_checks(browser):
    print("== E 異常系")
    page = open_page(browser, "?town=edo")
    check("E1 無い町を頼むと、お知らせを出して川越を開く", page.locator("#mapmsg").is_visible() and "まだありません" in page.text_content("#mapmsg") and page.evaluate("__townApi.town()") == "kawagoe")
    page.context.close()

    page = open_page(browser, init="Object.defineProperty(window, 'HISTORY_TOWNS', { get() { return undefined; }, set() {} });")
    check("E2 データが読めないとき、お知らせが出る（誤りで止まらない）", page.locator("#mapmsg").is_visible() and "読み込めません" in page.text_content("#mapmsg") and not page.errors, "; ".join(page.errors[:2]))
    page.context.close()

    page = open_page(browser, routes=[(re.compile(r"cdnjs\.cloudflare\.com/.*leaflet.*\.js"), lambda r: r.abort())])
    check("E3 地図の部品が読めないとき、お知らせが出て、説明は読める", page.locator("#mapmsg").is_visible() and "地図の部品" in page.text_content("#mapmsg")
          and page.text_content("#title") == KAWAGOE["title"] and page.locator("#legend button").count() == 7 and not page.errors, "; ".join(page.errors[:2]))
    page.context.close()

    hits = []
    page = open_page(browser, tiles=lambda r: (hits.append(1), r.abort()))
    page.evaluate("__townApi.open('goten')")
    check("E4 背景の絵が 1 枚も来なくても、印と説明は使える", len(hits) > 0 and page.locator("#map .tm").count() == len(POINTS) and page.text_content("#d-name") == "本丸御殿")
    page.click('#bg button[data-bg="photo"]')
    page.wait_for_timeout(300)
    check("E5 そのまま背景を替えても止まらない", page.evaluate("__townApi.bg()") == "photo" and not page.errors, "; ".join(page.errors[:2]))
    page.context.close()

    evil = """(() => { let v; Object.defineProperty(window, 'HISTORY_TOWNS', { get() { return v; }, set(x) {
      x[0].title = '<img src=x onerror="window.__xss=1">題';
      x[0].about[0] = '<b id="xss-about">太字</b>';
      x[0].layers[0].name = '<i id="xss-layer">層</i>';
      x[0].features[9].name = '<img src=x onerror="window.__xss=2">門';
      x[0].features[9].text = '<script>window.__xss=3</scr' + 'ipt>文';
      v = x; } }); })();"""
    page = open_page(browser, init=evil)
    fid = KAWAGOE["features"][9]["id"]
    page.evaluate("id => __townApi.open(id)", fid)
    page.evaluate("void __townApi.setZoom(17)")
    page.wait_for_timeout(500)
    check("E6 データの中の HTML は字として出る（動かない）", page.evaluate("window.__xss") is None and page.locator("#xss-about").count() == 0 and page.locator("#xss-layer").count() == 0
          and page.locator("#map img[src='x']").count() == 0 and "<img" in page.text_content("#d-name") and "<img" in page.text_content("#title"))
    page.context.close()

    page = open_page(browser)
    for _ in range(3):
        page.click('#legend button[data-layer="gate"]')
        page.click('#bg button[data-bg="1960"]')
        page.click('#bg button[data-bg="now"]')
    check("E7 層と背景を続けて切り替えても、印の数がおかしくならない", page.locator("#map .tm").count() == len(POINTS) - sum(1 for x in POINTS if x["layer"] == "gate")
          and page.locator("#map .leaflet-tile-pane .leaflet-layer").count() == 1 and not page.errors)
    page.context.close()


def mobile_checks(browser):
    print("== M スマホ")
    page = open_page(browser, viewport=(390, 844))
    check("M1 横にはみ出さない", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
    m = page.evaluate("(() => { const a = document.getElementById('mapbox').getBoundingClientRect(), b = document.getElementById('legendbox').getBoundingClientRect(); return [a.bottom, b.top, b.bottom, b.width]; })()")
    check("M2 印の見方は地図のすぐ下にあり、地図を隠さない", m[1] >= m[0] - 1 and m[2] <= 844 + 1, str([round(v) for v in m]))
    check("M3 印の見方のボタンは指で押せる大きさ（36px 以上）", page.evaluate("Math.min(...[...document.querySelectorAll('#legend button')].map(b => b.getBoundingClientRect().height))") >= 36)
    b = page.evaluate("(() => { const r = document.getElementById('bg').getBoundingClientRect(), m = document.getElementById('map').getBoundingClientRect(); return [r.left, r.right, m.right, r.bottom - r.top]; })()")
    check("M4 背景の切り替えが地図の幅に収まる", b[0] >= 0 and b[1] <= b[2], str([round(v) for v in b]))
    pts = page.evaluate("ids => ids.map(i => __townApi.px(i))", [f["id"] for f in POINTS if f["layer"] in ("gate", "town", "samurai")])
    check("M4b 印が背景の切り替えの下に隠れない", not any(y < b[3] + 10 + 12 for x, y in pts), str(min(y for x, y in pts)))
    page.evaluate("void __townApi.focus('goten', 16)")
    page.wait_for_timeout(400)
    page.locator('#map .leaflet-marker-icon[title="本丸御殿"]').click()
    page.wait_for_timeout(300)
    d = page.evaluate("(() => { const r = document.getElementById('detail').getBoundingClientRect(), m = document.getElementById('mapbox').getBoundingClientRect(), z = document.querySelector('.leaflet-control-zoom').getBoundingClientRect(); return [r.top, r.bottom, m.top, m.bottom, r.right, z.left, window.scrollY]; })()")
    check("M5 印を押すと説明が地図の下の端に出る（画面は動かない・拡大ボタンを隠さない）", d[0] >= d[2] and d[1] <= d[3] and d[4] <= d[5] and d[6] == 0, str([round(v) for v in d]))
    shot(page, "06_mobile_detail")
    check("M6 画面の誤りが出ていない", not page.errors, "; ".join(page.errors[:3]))
    page.context.close()


def release_checks():
    print("== R 公開のしかた")
    sm = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    check("R1 サイトマップに載せていない", "history/town" not in sm)
    linked = []
    for p in ROOT.rglob("*.html"):
        rel = p.relative_to(ROOT).as_posix()
        if rel.startswith(("docs/", "tools/", ".venv/", "node_modules/", ".claude/", "history/town/")) or "/.cache/" in rel:
            continue
        t = p.read_text(encoding="utf-8", errors="replace")
        if re.search(r'href="[^"]*history/town|href="(\.\./)*town/', t):
            linked.append(rel)
    check("R2 ほかのページからリンクしていない", not linked, ", ".join(linked))
    html = (ROOT / "history" / "town" / "index.html").read_text(encoding="utf-8")
    check("R3 使うファイルがある（towns.js・town.js・town.css・favicon）", all((ROOT / "history" / "town" / n).exists() for n in ("towns.js", "town.js", "town.css")) and (ROOT / "favicon.png").exists()
          and 'href="../../favicon.png"' in html and 'href="../map/"' in html)
    cfg = (ROOT / "_config.yml").read_text(encoding="utf-8")
    check("R4 配信から外していない（_config.yml の exclude に無い）", "history/town" not in cfg)


def shots(browser):
    if not SHOTS:
        return
    print("== 画面写真（本物の背景）")
    page = open_page(browser, real_tiles=True)
    shot(page, "01_top")
    page.evaluate("__townApi.open('nakanomon')")
    shot(page, "02_detail")
    page.click("#d-close")
    page.evaluate("void __townApi.focus('nakanomon', 17)")
    page.wait_for_timeout(3500)
    shot(page, "03_zoom17")
    page.click('#bg button[data-bg="1960"]')
    page.wait_for_timeout(4000)
    shot(page, "04_1960_zoom17")
    page.evaluate("void __townApi.focus('fudanotsuji', 16)")
    page.wait_for_timeout(4000)
    shot(page, "05_1960")
    page.context.close()


def main():
    if not LIVE:
        data_checks()
        release_checks()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page_checks(browser)
        abnormal_checks(browser)
        mobile_checks(browser)
        shots(browser)
        browser.close()
    bad = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(bad)}/{len(results)} PASS")
    if bad:
        print("FAIL: " + " / ".join(bad))
        sys.exit(1)


if __name__ == "__main__":
    main()
