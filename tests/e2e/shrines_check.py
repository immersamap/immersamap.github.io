"""神社の地図（/shrines/）を確かめる（2026-12-24）。

    .venv/bin/python tests/e2e/shrines_check.py                              # 手元のファイル（file://）
    .venv/bin/python tests/e2e/shrines_check.py https://immersamap.github.io/  # 公開サイト
    --shots docs/test_results/YYYYMMDD  で画面写真を残す

テスト設計: docs/test_design/shrines.md
背景の地図（OpenStreetMap）は、画面写真を撮るページのほかは無地の絵に差し替える（配信元に負担をかけない）。
Wikipedia の API も、本物を見る 1 件（W0）のほかは差し替える。
"""
import base64
import io
import json
import re
import sys
import urllib.error
from pathlib import Path
from urllib.parse import unquote

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import build_shrines as bs  # noqa: E402
import check_shrine_sources as css  # noqa: E402

args = [a for a in sys.argv[1:] if not a.startswith("--")]
SHOTS = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else None
if SHOTS in args:
    args.remove(SHOTS)
BASE = args[0] if args else ROOT.as_uri() + "/"
LIVE = BASE.startswith("http")
URL = BASE + ("shrines/map/" if LIVE else "shrines/map/index.html")
TOP = BASE + ("shrines/" if LIVE else "shrines/index.html")  # トップ（2026-12-28 に地図を map/ へ移し、トップを作った）
TILES = "**/tile.openstreetmap.org/**"
WIKI_API = re.compile(r"https://ja\.wikipedia\.org/w/api\.php")
BLANK_TILE = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGN4eO8aAAU5ApbVcqvQAAAAAElFTkSuQmCC")
KYOTO = [35.0037, 135.7785]  # 八坂神社のあたり
TOKYO = {"latitude": 35.6812, "longitude": 139.7671}

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))


def shot(page, name, **kw):
    if SHOTS:
        page.screenshot(path=f"{SHOTS}_shrines_{name}.jpg", quality=80, **kw)


def wiki_body(text):
    return json.dumps({"query": {"pages": [{"title": "x", "extract": text}]}}, ensure_ascii=False)


def fake_geo(code=None, lat=None, lng=None):
    """navigator.geolocation を差し替える。呼ばれた回数を window.__geoCalls に残す"""
    if code:
        body = f"err({{code:{code}}})"
    else:
        body = f"ok({{coords:{{latitude:{lat},longitude:{lng},accuracy:20}}}})"
    return ("window.__geoCalls = 0; Object.defineProperty(navigator, 'geolocation', {value: {getCurrentPosition(ok, err) {"
            f" window.__geoCalls++; setTimeout(() => {body}, 50); }}}}, configurable: true}});")


def open_page(browser, query="", viewport=(1280, 800), wiki=None, real_tiles=False, tiles=None, init=None, routes=(), wait=1500):
    ctx = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]}, service_workers="block")
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.on("console", lambda m: page.errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
    if tiles:
        page.route(TILES, tiles)
    elif not real_tiles:
        page.route(TILES, lambda r: r.fulfill(status=200, body=BLANK_TILE, content_type="image/png"))
    page.route(WIKI_API, wiki or (lambda r: r.fulfill(status=200, body=wiki_body("これは試験の書き出しです。"), content_type="application/json")))
    for pattern, handler in routes:
        page.route(pattern, handler)
    if init:
        page.add_init_script(init)
    page.goto(URL + query)
    page.wait_for_function("window.__shrinesApi !== undefined", timeout=20000)
    page.wait_for_timeout(wait)
    return page


def view(page, lat, lng, zoom, wait=700):
    page.evaluate(f"void __shrinesApi.map.setView([{lat},{lng}],{zoom},{{animate:false}})")  # 戻り値（地図そのもの）を受け取らない
    page.wait_for_timeout(wait)


def zc(page):
    return page.evaluate("(() => { const m = __shrinesApi.map, c = m.getCenter(); return [m.getZoom(), +c.lat.toFixed(5), +c.lng.toFixed(5)]; })()")


def pick(page, expr, opt="{}"):
    """条件に合う説明つきの神社を選ぶ（地図は動かさない）"""
    page.evaluate(f"(() => {{ const r = __shrinesApi.MAIN.find({expr}); __shrinesApi.select({{main: r}}, {opt}); }})()")
    page.wait_for_timeout(500)


# ---------- データ・道具（ブラウザを使わない） ----------
def load_js(name):
    t = (ROOT / "shrines" / name).read_text(encoding="utf-8")
    return json.loads(t[t.index("=") + 1:t.rindex(";")])


def data_checks():
    main, minor, dei = load_js("main.js"), load_js("minor.js"), load_js("deities.js")
    rows = main["rows"]
    s, n, w, e = bs.JP_BOUNDS
    check("D1 説明つきの神社は 1 万社ほど・番号が重ならない・名前がある",
          9000 < len(rows) < 20000 and len({r[0] for r in rows}) == len(rows) and all(r[1] for r in rows), str(len(rows)))
    check("D2 座標はどれも日本の中", all(s <= r[2] <= n and w <= r[3] <= e for r in rows) and all(s <= r[1] <= n and w <= r[2] <= e for r in minor))
    check("D3 説明つきの神社は、祭神か記事か公式のご利益のどれかを持つ",
          all(r[4] or r[5] != 0 or str(r[0]) in dei["official"] for r in rows))
    check("D4 名前と場所だけの神社は 3 万か所より多い", len(minor) > 30000, str(len(minor)))
    check("D5 件数の覚え（meta）が中身と合う", main["meta"]["main"] == len(rows) and main["meta"]["minor"] == len(minor))
    ids = [b[0] for b in dei["benefits"]]
    check("D6 ご利益は 15 種類・番号が重ならない", len(ids) == 15 and len(set(ids)) == 15)
    gods = dei["deities"]
    check("D7 神様の表は 30 柱より多く、どれもご利益・説明・https の出典を持つ",
          len(gods) > 30 and all(g["benefits"] and g["desc"] and g["source"].startswith("https://") and g["source_name"] for g in gods), str(len(gods)))
    check("D8 神様のご利益は 15 種類のどれか", all(b in ids for g in gods for b in g["benefits"]))
    check("D9 祭神の名前の頭は、表の神様と同じ並び", [g["name"] for g in gods] == dei["names"][:len(gods)] and len(set(dei["names"])) == len(dei["names"]))
    check("D10 祭神の番号は名前の表の中", all(0 <= i < len(dei["names"]) for r in rows for i in r[4]))
    qs = {str(r[0]) for r in rows}
    off = dei["official"]
    check("D11 神社が掲げるご利益は、説明つきの神社のもので、https の出典と言葉を持つ",
          len(off) >= 30 and all(k in qs and v["source"].startswith("https://") and v["words"] and all(b in ids for b in v["benefits"]) for k, v in off.items()),
          str(len(off)))
    hachiman = next((i for i, g in enumerate(gods) if g["name"].startswith("八幡")), -1)
    cnt = sum(1 for r in rows if hachiman in r[4])
    check("D12 八幡神は応神天皇と同じ神様として数える（八幡神だけの 1,354 社より多い）", hachiman >= 0 and cnt > 1500, str(cnt))
    check("D13 同じ神様を 1 つの神社に 2 回出さない", all(len(set(r[4])) == len(r[4]) for r in rows))
    check("D14 所在地に昔の国・郡を出さない", not any(re.search(r"[国郡]$", r[6]) for r in rows))
    izumo = next((r for r in rows if r[1] == "出雲大社" and r[7] > 10), None)
    check("D15 出雲大社：大国主神・記事・文化財の印がある",
          izumo is not None and any(dei["names"][i].startswith("大国主") for i in izumo[4]) and izumo[5] != 0 and "国宝" in izumo[8])
    names = [(m[0], round(m[1], 3), round(m[2], 3)) for m in minor if m[0]]
    check("D16 名前と場所だけの神社に、同じ名前・同じ場所の重なりが無い", len(set(names)) == len(names), f"{len(names) - len(set(names))} 件")
    text = "".join((ROOT / "shrines" / f).read_text(encoding="utf-8") for f in ("main.js", "minor.js", "deities.js"))
    check("D17 データに <script が入っていない", "<script" not in text.lower())


def tool_checks():
    wd = {"Q1": {"q": "Q1", "name": "氷川神社", "lat": 35.0, "lng": 139.0}}
    osm = [
        {"name": "氷川神社", "lat": 35.001, "lng": 139.0, "wd": "", "area": True},     # 同じ名前が 110m → 外す
        {"name": "別の神社", "lat": 35.0, "lng": 139.0, "wd": "Q1", "area": False},      # wikidata のタグ → 外す
        {"name": "氷川神社", "lat": 35.02, "lng": 139.0, "wd": "", "area": False},      # 同じ名前でも 2km 先 → 残す
        {"name": "稲荷神社", "lat": 35.1, "lng": 139.1, "wd": "", "area": True},
        {"name": "稲荷神社", "lat": 35.1005, "lng": 139.1, "wd": "", "area": False},    # 同じ名前が 55m → 外す
        {"name": "", "lat": 35.1002, "lng": 139.1, "wd": "", "area": False},            # 名前なしが 22m → 外す
        {"name": "", "lat": 35.3, "lng": 139.3, "wd": "", "area": False},               # 名前なし・まわりに無い → 残す
        {"name": "", "lat": 35.0003, "lng": 139.0, "wd": "", "area": False},            # 名前なしが Wikidata の神社の 33m → 外す
    ]
    kept, stat = bs.merge(wd, osm)
    got = sorted((p["name"], p["lat"]) for p in kept)
    check("T1 同じ神社をまとめる（タグ・同じ名前が近く・名前なしが近く）", got == [("", 35.3), ("氷川神社", 35.02), ("稲荷神社", 35.1)], str(got))
    check("T2 日本の外の座標を外す", bs.in_japan(35, 139) and not bs.in_japan(37.5, 127.0 - 6) and not bs.in_japan(10, 139))
    check("T3 所在地は今の市区町村を先に選ぶ", bs.pick_place(["山城国", "東山区"]) == "東山区" and bs.pick_place(["愛宕郡"]) == "" and bs.pick_place(["九段北"]) == "九段北")

    # 取り寄せのやり直し（障害を差し込む）
    calls = {"n": 0}
    real_open, real_sleep = bs.urllib.request.urlopen, bs.time.sleep
    bs.time.sleep = lambda s: None

    class Res(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def flaky(req, timeout):
        calls["n"] += 1
        if calls["n"] < 3:
            raise urllib.error.HTTPError(req.full_url, 503, "busy", {}, None)
        return Res(b"ok")

    def down(req, timeout):
        calls["n"] += 1
        raise urllib.error.HTTPError(req.full_url, 500, "down", {}, None)

    def denied(req, timeout):
        calls["n"] += 1
        raise urllib.error.HTTPError(req.full_url, 403, "no", {}, None)

    try:
        bs.urllib.request.urlopen = flaky
        check("T4 503 が 2 回続いても、3 回目で取れる", bs.fetch("https://example.org/x") == "ok" and calls["n"] == 3, str(calls["n"]))
        calls["n"] = 0
        bs.urllib.request.urlopen = down
        try:
            bs.fetch("https://example.org/x")
            ok = False
        except urllib.error.HTTPError:
            ok = calls["n"] == bs.RETRIES
        check("T5 500 が続いたら、決めた回数でやめてエラーにする", ok, str(calls["n"]))
        calls["n"] = 0
        bs.urllib.request.urlopen = denied
        try:
            bs.fetch("https://example.org/x")
            ok = False
        except urllib.error.HTTPError:
            ok = calls["n"] == 1
        check("T6 403 はやり直さずにエラーにする", ok, str(calls["n"]))
    finally:
        bs.urllib.request.urlopen, bs.time.sleep = real_open, real_sleep

    # 表の誤りを見つける
    def table_error(row):
        real = bs.read_tsv
        base = {"qids": "Q1", "name": "試験の神", "kana": "しけん", "benefits": "en", "desc": "説明", "source_name": "試験", "source": "https://example.org/", "words": "縁結び"}
        bs.read_tsv = lambda path: [dict(base, **row), dict(base, qids="Q2", name="別の神")] if row.get("qids") != "dup" else [base, dict(base, name="別の神")]
        try:
            bs.load_deities({})
            return False
        except SystemExit:
            return True
        finally:
            bs.read_tsv = real

    check("T7 神様の表：無いご利益の種類を断る", table_error({"benefits": "love"}))
    check("T8 神様の表：https でない出典を断る", table_error({"source": "http://example.org/"}))
    check("T9 神様の表：同じ番号が 2 行にあるのを断る", table_error({"qids": "dup"}))
    check("T10 神様の表：説明・言葉が空なのを断る", table_error({"desc": ""}) and table_error({"words": ""}))
    check("T11 神様の表：正しい行は通る", not table_error({}))

    # 出典の確かめ
    sj = "<html><head><meta charset=\"Shift_JIS\"><script>var a='縁結び';</script></head><body><p>商売<b>繁昌</b>・家内　安全</p></body></html>".encode("cp932")
    t = css.text_of(sj)
    check("T12 出典の確かめ：Shift_JIS・タグ・空白をならして読む。script の中は読まない", "商売繁昌" in t and "家内安全" in t and "縁結び" not in t, t[:40])
    check("T13 出典の確かめ：全角・半角をそろえる", css.norm("ＡＢＣ　１２３") == "ABC123")

    # 取り損ねのとき書かない
    real_wd, real_osm = bs.load_wikidata, bs.load_osm
    before = (ROOT / "shrines" / "main.js").stat().st_mtime
    bs.load_wikidata = lambda refresh: ({}, {})
    bs.load_osm = lambda refresh: []
    try:
        bs.build(type("A", (), {"refresh": False, "top": 0})())
        ok = False
    except SystemExit:
        ok = (ROOT / "shrines" / "main.js").stat().st_mtime == before
    finally:
        bs.load_wikidata, bs.load_osm = real_wd, real_osm
    check("T14 取れた件数が少なすぎたら、ファイルを書かずに止まる", ok)


# ---------- 画面 ----------
def page_checks(browser):
    main, dei = load_js("main.js"), load_js("deities.js")
    rows, gods, names = main["rows"], dei["deities"], dei["names"]

    # P1 開いたとき
    page = open_page(browser, real_tiles=bool(SHOTS), wait=3000 if SHOTS else 1500)
    check("P1 開ける・エラーが出ない", not page.errors, str(page.errors[:2]))
    total = main["meta"]["main"] + main["meta"]["minor"]
    check("P2 上に全部の数が出る", page.inner_text("#total") == f"{total:,} か所", page.inner_text("#total"))
    check("P3 検索に出さない印（noindex）がある", page.get_attribute('meta[name="robots"]', "content") == "noindex")
    check("P4 ご利益のボタンは 15、神様は多い順に 12",
          page.locator("#benefits button").count() == 15 and page.locator("#gods button").count() == 12)
    top = sorted(range(len(gods)), key=lambda i: -sum(1 for r in rows if i in r[4]))[0]
    check("P5 神様の 1 番目は、祀る神社がいちばん多い神様", page.locator("#gods button").first.inner_text().startswith(gods[top]["name"]))
    z = zc(page)[0]
    shown = page.evaluate("__shrinesApi.shown")
    need = page.evaluate("__shrinesApi.minLinks(__shrinesApi.map.getZoom())")
    check("P6 引いたときは有名な神社だけ（200 より少ない）・案内が出る",
          0 < shown < 200 and need > 0 and "有名な神社だけ" in page.inner_text("#zoomhint"), f"zoom {z} shown {shown}")
    check("P7 説明・絞り込みの箱・候補は、開いたときは隠れている",
          not page.is_visible("#detail") and not page.is_visible("#filter") and not page.is_visible("#suggest") and not page.is_visible("#fit"))
    check("P8 開いただけでは、名前と場所だけの神社のデータを読まない", page.evaluate("__shrinesApi.state.minorState") == "none")
    shot(page, "01_top")

    # P9〜 拡大
    view(page, *KYOTO, 11)
    b = page.evaluate("(() => { const b = __shrinesApi.map.getBounds().pad(0.15); return [b.getSouth(), b.getNorth(), b.getWest(), b.getEast()]; })()")
    want = sum(1 for r in rows if b[0] <= r[2] <= b[1] and b[2] <= r[3] <= b[3])
    check("P9 ズーム 11 で、範囲の説明つきの神社が全部出る", page.evaluate("__shrinesApi.shown") == want and want > 100, f"{want}")
    check("P10 ズーム 11 では、名前と場所だけの神社はまだ出ない（案内を出す）",
          page.evaluate("__shrinesApi.small") == 0 and "さらに拡大" in page.inner_text("#zoomhint"))
    view(page, *KYOTO, 14, wait=2500)
    small = page.evaluate("__shrinesApi.small")
    check("P11 ズーム 14 で、名前と場所だけの神社も出る・案内は消える",
          small > 20 and page.evaluate("__shrinesApi.state.minorState") == "ready" and not page.is_visible("#zoomhint"), str(small))
    check("P12 件数の行に、両方の数が出る", "説明のある神社" in page.inner_text("#count") and f"名前と場所だけ {small:,} か所" in page.inner_text("#count"),
          page.inner_text("#count"))
    n_list = page.locator("#list button").count()
    links = page.evaluate("[...document.querySelectorAll('#list button')].map(b => __shrinesApi.MAIN.find(r => r[0] == b.dataset.q)[7])")
    check("P13 一覧は 40 社まで・有名な順", 0 < n_list <= 40 and links == sorted(links, reverse=True), f"{n_list}")
    if SHOTS:
        page.wait_for_timeout(2500)
    shot(page, "02_kyoto_zoom14")

    # P14〜 説明（吹き出し）
    pick(page, "r => r[1] === '八坂神社' && r[7] > 5")
    page.wait_for_timeout(600)
    check("P14 神社を選ぶと、点の上に吹き出しが出て、名前・所在地・文化財の印が入る",
          page.is_visible(".shrine-pop #detail") and page.inner_text("#d-title") == "八坂神社" and page.inner_text("#d-place") == "東山区"
          and "国宝" in page.inner_text("#d-her"))
    yasaka = next(r for r in rows if r[1] == "八坂神社" and r[7] > 5)
    li = page.locator("#d-godlist li")
    check("P15 祭神が全部並ぶ", li.count() == len(yasaka[4]) and all(names[i] in page.inner_text("#d-godlist") for i in yasaka[4]))
    known = [i for i in yasaka[4] if i < len(gods)]
    check("P16 表にある神様には、読み・ご利益の札・説明・出典のリンク（https・別の窓）が付く",
          known and page.locator("#d-godlist .tag").count() >= len(known)
          and all(h.startswith("https://") for h in page.evaluate("[...document.querySelectorAll('#d-godlist .gs a')].map(a => a.href)"))
          and page.evaluate("[...document.querySelectorAll('#d-godlist .gs a')].every(a => a.target === '_blank' && a.rel === 'noopener')")
          and gods[known[0]]["desc"] in page.inner_text("#d-godlist"))
    check("P17 「この神社のご利益とは限りません」と添える", page.is_visible("#d-godnote") and "限りません" in page.inner_text("#d-godnote"))
    check("P18 歴史に Wikipedia の書き出しが出て、「Wikipedia より」と添える",
          page.inner_text("#d-extract") == "これは試験の書き出しです。" and "Wikipedia より" in page.inner_text("#d-wp") and not page.is_visible("#d-load"))
    check("P19 行き方は Google マップ（その神社の座標）・Wikipedia は記事へ・文化庁のリンクが出る",
          page.get_attribute("#d-route", "href") == f"https://www.google.com/maps/dir/?api=1&destination={yasaka[2]},{yasaka[3]}"
          and page.get_attribute("#d-wiki", "href").startswith("https://ja.wikipedia.org/wiki/") and page.is_visible("#d-bunka"))
    check("P20 一覧のその神社に印が付く", page.locator('#list button[aria-current="true"]').count() == 1)
    check("P21 アドレスに神社の番号が残る", f"s={yasaka[0]}" in page.url, page.url)
    if SHOTS:
        page.wait_for_timeout(1500)
    shot(page, "03_detail")
    before = zc(page)
    page.evaluate("void __shrinesApi.map.setZoom(15, {animate:false})")
    page.wait_for_timeout(800)
    check("P22 吹き出しを開いたまま縮尺を変えても、吹き出しは閉じない", page.is_visible(".shrine-pop #detail") and zc(page)[0] == 15 and before[0] == 14)
    page.click(".shrine-pop .leaflet-popup-close-button")
    page.wait_for_timeout(400)
    check("P23 × で閉じると、説明・選んだ印・アドレスの番号が消える",
          not page.is_visible("#detail") and page.locator(".sel-ring").count() == 0 and "s=" not in page.url
          and page.evaluate("__shrinesApi.state.sel") is None)
    pick(page, "r => r[4].length === 0 && r[5] !== 0")
    check("P24 祭神の記録が無い神社は、そう書く（空の欄にしない）", page.is_visible("#d-nogods") and not page.is_visible("#d-godnote") and page.locator("#d-godlist li").count() == 0)
    pick(page, "r => r[4].length > 0 && r[5] === 0")
    check("P25 記事が無い神社は「歴史の説明がありません」・Wikipedia のリンクを出さない",
          "ありません" in page.inner_text("#d-nohist") and not page.is_visible("#d-wiki") and not page.is_visible("#d-wp") and not page.is_visible("#d-load"))
    page.evaluate("__shrinesApi.select({minor: ['試験の小さな神社', 35.0, 135.77]})")
    page.wait_for_timeout(400)
    check("P26 名前と場所だけの神社：名前と「名前と場所だけの記録」・行き方だけ",
          page.inner_text("#d-title") == "試験の小さな神社" and "名前と場所だけの記録" in page.inner_text("#d-nohist")
          and page.is_visible("#d-route") and not page.is_visible("#d-wiki") and not page.is_visible("#d-official") and "s=" not in page.url)
    page.evaluate("__shrinesApi.select({minor: ['', 35.0, 135.77]})")
    page.wait_for_timeout(300)
    check("P27 名前の無い神社は「神社（名前の記録なし）」と出す", page.inner_text("#d-title") == "神社（名前の記録なし）")
    off_q = next(iter(dei["official"]))
    pick(page, f"r => r[0] === {off_q}")
    o = dei["official"][off_q]
    check("P28 公式のご利益がある神社：「この神社が掲げるご利益」に言葉と出典（https）",
          page.is_visible("#d-official") and page.inner_text("#d-official-words") == o["words"] and page.get_attribute("#d-official-src", "href") == o["source"])
    # 悪い文字が入ったデータ
    page.evaluate("""__shrinesApi.select({main: [999999999, '<img src=x onerror="window.__x=1">', 35, 135.7, [], 0, '<i>p</i>', 1, ['<u>h</u>']]})""")
    page.wait_for_timeout(500)
    check("P29 名前・所在地・文化財にタグが入っていても、文字として出る（動かない）",
          page.evaluate("window.__x === undefined && document.querySelectorAll('#detail img, #detail i, #detail u').length === 0")
          and "<img" in page.inner_text("#d-title"))
    page.evaluate("__shrinesApi.select(null)")
    check("P30 ここまでエラーが出ていない", not page.errors, str(page.errors[:2]))
    page.context.close()

    # F ご利益・神様で絞る
    page = open_page(browser)
    view(page, *KYOTO, 12)
    before = zc(page)
    en = next(i for i, b in enumerate(dei["benefits"]) if b[0] == "en")
    page.locator("#benefits button").nth(en).click()
    page.wait_for_timeout(600)
    check("F1 ご利益を押しても地図は動かない", zc(page) == before, f"{before} → {zc(page)}")
    check("F2 押したボタンに印・絞り込みの箱と「地図で全部見る」が出る・アドレスに残る",
          page.locator('#benefits button[aria-pressed="true"]').count() == 1 and page.is_visible("#filter") and "縁結び" in page.inner_text("#f-title")
          and page.is_visible("#fit") and "b=en" in page.url)
    en_gods = {i for i, g in enumerate(gods) if "en" in g["benefits"]}
    en_off = {int(k) for k, v in dei["official"].items() if "en" in v["benefits"]}
    want_all = [r for r in rows if en_gods & set(r[4]) or r[0] in en_off]
    b = page.evaluate("(() => { const b = __shrinesApi.map.getBounds().pad(0.15); return [b.getSouth(), b.getNorth(), b.getWest(), b.getEast()]; })()")
    want = sum(1 for r in want_all if b[0] <= r[2] <= b[1] and b[2] <= r[3] <= b[3])
    check("F3 出るのは、縁結びの神様を祀る神社と、公式に縁結びを掲げる神社だけ", page.evaluate("__shrinesApi.shown") == want and want > 0, str(want))
    check("F4 件数は「この範囲に n 社（全国 N 社）」", f"全国 {len(want_all):,} 社" in page.inner_text("#count"), page.inner_text("#count"))
    check("F5 絞っているあいだ、名前と場所だけの神社は出さない", page.evaluate("(() => { __shrinesApi.map.setZoom(14, {animate:false}); return true; })()")
          and (page.wait_for_timeout(1500) or True) and page.evaluate("__shrinesApi.small") == 0 and not page.is_visible("#zoomhint"))
    shot(page, "04_benefit")
    page.click("#fit")
    page.wait_for_timeout(700)
    fit = page.evaluate("(() => { const b = __shrinesApi.map.getBounds(); return __shrinesApi.MAIN.filter(__shrinesApi.matches).every(r => b.contains([r[2], r[3]])); })()")
    check("F6 「地図で全部見る」で、当てはまる神社が全部入る", fit and page.evaluate("__shrinesApi.shown") == len(want_all))
    page.locator("#gods button").first.click()
    page.wait_for_timeout(600)
    g = gods[top]
    check("F7 神様を押すと、ご利益の絞り込みは外れ、神様の説明・読み・ご利益・出典が出る",
          page.locator('#benefits button[aria-pressed="true"]').count() == 0 and page.inner_text("#f-title") == g["name"] and page.inner_text("#f-kana") == g["kana"]
          and page.inner_text("#f-desc") == g["desc"] and page.locator("#f-ben .tag").count() == len(g["benefits"])
          and page.get_attribute("#f-src", "href") == g["source"] and g["source_name"] in page.inner_text("#f-src"))
    check("F8 出るのは、その神様を祀る神社だけ・アドレスに神様が残る",
          page.evaluate("__shrinesApi.MAIN.filter(__shrinesApi.matches).length") == sum(1 for r in rows if top in r[4]) and "g=" in page.url)
    shot(page, "05_deity")
    page.locator("#gods button").first.click()
    page.wait_for_timeout(400)
    check("F9 同じボタンをもう一度押すと、絞り込みをやめる",
          not page.is_visible("#filter") and not page.is_visible("#fit") and page.locator('#gods button[aria-pressed="true"]').count() == 0 and "g=" not in page.url)
    page.locator("#benefits button").nth(en).click()
    page.click("#f-clear")
    page.wait_for_timeout(300)
    check("F10 「絞り込みをやめる」で戻る", not page.is_visible("#filter") and page.evaluate("__shrinesApi.state.ben") is None)
    page.locator("#gods-more summary").click()
    check("F11 「すべての神様」を開くと、表の神様が全部並ぶ", page.locator("#gods-all button").count() == len(gods))
    # 当てはまる神社が無い範囲
    view(page, 30.0, 140.0, 12)  # 伊豆諸島の南の海の上（小笠原の父島には縁結びの神様を祀る神社があった）
    page.locator("#benefits button").nth(en).click()
    page.wait_for_timeout(500)
    check("F12 当てはまる神社が範囲に無いとき、理由と次の手を文で出す", page.is_visible("#empty") and "地図で全部見る" in page.inner_text("#empty")
          and page.locator("#list button").count() == 0)
    # 説明の中の神様の名前から絞る
    page.click("#f-clear")
    view(page, *KYOTO, 13)
    pick(page, "r => r[1] === '八坂神社' && r[7] > 5")
    page.locator("#d-godlist button.gn").first.click()
    page.wait_for_timeout(500)
    check("F13 説明の中の神様の名前を押すと、その神様で絞る（吹き出しはそのまま）",
          page.evaluate("__shrinesApi.state.god") is not None and page.is_visible(".shrine-pop #detail") and page.is_visible("#filter"))
    check("F14 ここまでエラーが出ていない", not page.errors, str(page.errors[:2]))
    page.context.close()

    # S 言葉で探す
    page = open_page(browser)
    page.fill("#q", "出雲")
    page.wait_for_timeout(1500)
    first = page.locator("#suggest button").first.inner_text()
    check("S1 「出雲」で候補が出て、有名な出雲大社が神社のいちばん上", page.is_visible("#suggest") and "出雲大社" in first, first)
    check("S2 言葉を打つと、名前と場所だけの神社のデータも読む", page.evaluate("__shrinesApi.state.minorState") == "ready")
    page.locator("#suggest button").first.click()
    page.wait_for_timeout(700)
    z = zc(page)
    check("S3 候補の神社を選ぶと、そこへ地図を移して（ズーム 15）説明を開く",
          z[0] == 15 and abs(z[1] - 35.40) < 0.03 and abs(z[2] - 132.685) < 0.03 and page.inner_text("#d-title") == "出雲大社" and not page.is_visible("#suggest"), str(z))
    shot(page, "06_search")
    page.fill("#q", "はちまん")
    page.wait_for_timeout(400)
    check("S4 神様は読み（ひらがな）でも当たる", "神様" in page.locator("#suggest button").first.inner_text() and "八幡" in page.locator("#suggest button").first.inner_text())
    page.fill("#q", "ハチマン")
    page.wait_for_timeout(300)
    check("S5 カタカナでも当たる", "八幡" in page.locator("#suggest button").first.inner_text())
    page.press("#q", "Enter")
    page.wait_for_timeout(500)
    check("S6 Enter でいちばん上の候補を選ぶ（神様なら絞る）", page.evaluate("__shrinesApi.state.god") is not None and not page.is_visible("#suggest"))
    page.fill("#q", "ぬぬぬぬ該当なし")
    page.wait_for_timeout(300)
    check("S7 当たらないときは、そう書く", "見つかりません" in page.inner_text("#suggest"))
    page.fill("#q", "")
    page.wait_for_timeout(200)
    check("S8 欄を空にすると候補が消える", not page.is_visible("#suggest"))
    page.fill("#q", "<img src=x onerror=window.__y=1>")
    page.wait_for_timeout(300)
    check("S9 打った言葉にタグがあっても動かない", page.evaluate("window.__y === undefined"))
    page.fill("#q", "出雲")
    page.press("#q", "Escape")
    check("S10 Esc で候補を閉じる", not page.is_visible("#suggest"))
    check("S11 ここまでエラーが出ていない", not page.errors, str(page.errors[:2]))
    page.context.close()

    # U アドレス
    page = open_page(browser, "?b=gaku")
    check("U1 ?b=gaku で開くと、学問・合格で絞ってある", page.evaluate("__shrinesApi.state.ben") == "gaku" and "学問" in page.inner_text("#f-title"))
    page.context.close()
    gname = gods[top]["name"]
    page = open_page(browser, "?g=" + gname)
    check("U2 ?g=神様 で開くと、その神様で絞ってある", page.inner_text("#f-title") == gname)
    page.context.close()
    izumo = next(r for r in rows if r[1] == "出雲大社" and r[7] > 10)
    page = open_page(browser, f"?s={izumo[0]}")
    z = zc(page)
    check("U3 ?s=番号 で開くと、その神社へ地図を合わせて説明を開く", z[0] == 15 and abs(z[1] - izumo[2]) < 0.03 and page.inner_text("#d-title") == "出雲大社", str(z))
    page.context.close()
    page = open_page(browser, "?b=zzz&g=%3Cb%3E&s=abc")
    check("U4 おかしな値は無視して、ふつうに開く", not page.is_visible("#filter") and not page.is_visible("#detail") and not page.errors, str(page.errors[:2]))
    page.context.close()

    # W Wikipedia が変なとき
    page = open_page(browser, wiki=lambda r: r.fulfill(status=500, body="x"))
    view(page, *KYOTO, 13)
    pick(page, "r => r[1] === '八坂神社' && r[7] > 5")
    page.wait_for_timeout(500)
    check("W1 Wikipedia が 500 のとき、「読み込めませんでした」と出し、祭神とリンクは使える",
          "読み込めませんでした" in page.inner_text("#d-nohist") and not page.is_visible("#d-load") and page.locator("#d-godlist li").count() > 0 and page.is_visible("#d-wiki"))
    page.context.close()
    page = open_page(browser, wiki=lambda r: r.fulfill(status=200, body="<html>busy</html>", content_type="text/html"))
    view(page, *KYOTO, 13)
    pick(page, "r => r[1] === '八坂神社' && r[7] > 5")
    page.wait_for_timeout(500)
    check("W2 返事が JSON でないとき（不正な応答）も、「読み込めませんでした」", "読み込めませんでした" in page.inner_text("#d-nohist") and not page.errors, str(page.errors[:2]))
    page.context.close()
    page = open_page(browser, wiki=lambda r: r.fulfill(status=200, body=json.dumps({"query": {"pages": [{"title": "x", "missing": True}]}}), content_type="application/json"))
    view(page, *KYOTO, 13)
    pick(page, "r => r[1] === '八坂神社' && r[7] > 5")
    page.wait_for_timeout(500)
    check("W3 記事が無い・書き出しが空のとき、そう書く", "空でした" in page.inner_text("#d-nohist") and not page.is_visible("#d-wp"))
    page.context.close()
    page = open_page(browser, wiki=lambda r: r.fulfill(status=200, body=wiki_body("<b>太字</b>" + "あ" * 500), content_type="application/json"))
    view(page, *KYOTO, 13)
    pick(page, "r => r[1] === '八坂神社' && r[7] > 5")
    page.wait_for_timeout(500)
    t = page.inner_text("#d-extract")
    check("W4 長い書き出しは 320 字で切る・タグは文字として出る", t.endswith("…") and len(t) == 321 and t.startswith("<b>") and page.locator("#d-extract b").count() == 0, str(len(t)))
    page.context.close()
    hold = []
    page = open_page(browser, wiki=lambda r: hold.append(r))  # 返事をしない
    view(page, *KYOTO, 13)
    pick(page, "r => r[1] === '八坂神社' && r[7] > 5")
    check("W5 返事を待つあいだ「読み込んでいます」と出し、祭神は先に読める", page.is_visible("#d-load") and page.locator("#d-godlist li").count() > 0)
    page.wait_for_timeout(8600)
    check("W6 8 秒たっても返事が無ければ、待つのをやめて「読み込めませんでした」", "読み込めませんでした" in page.inner_text("#d-nohist") and not page.is_visible("#d-load"))
    page.context.close()
    # 遅れて届いた前の神社の返事を出さない
    state = {"n": 0, "first": None}

    def slow_first(route):
        state["n"] += 1
        if state["n"] == 1:
            state["first"] = route
        else:
            route.fulfill(status=200, body=wiki_body("2 番目の神社の説明。"), content_type="application/json")

    page = open_page(browser, wiki=slow_first)
    view(page, *KYOTO, 13)
    pick(page, "r => r[1] === '八坂神社' && r[7] > 5")
    pick(page, "r => r[1] === '平安神宮'")
    page.wait_for_timeout(400)
    state["first"].fulfill(status=200, body=wiki_body("1 番目の神社の説明。"), content_type="application/json")
    page.wait_for_timeout(500)
    check("W7 前の神社の返事が遅れて届いても、今の神社の説明のまま", page.inner_text("#d-title") == "平安神宮" and page.inner_text("#d-extract") == "2 番目の神社の説明。")
    pick(page, "r => r[1] === '平安神宮'")
    check("W8 同じ記事は 2 度問い合わせない", state["n"] == 2 and page.inner_text("#d-extract") == "2 番目の神社の説明。", str(state["n"]))
    page.context.close()

    # G 現在地
    page = open_page(browser, init=fake_geo(lat=TOKYO["latitude"], lng=TOKYO["longitude"]))
    check("G1 開いただけでは位置情報を尋ねない", page.evaluate("window.__geoCalls") == 0)
    page.click("#locbtn")
    page.wait_for_timeout(700)
    z = zc(page)
    check("G2 現在地ボタンで、その場所へ（ズーム 14 以上）・青い印が出る",
          z[0] >= 14 and abs(z[1] - TOKYO["latitude"]) < 0.01 and abs(z[2] - TOKYO["longitude"]) < 0.01 and page.locator(".here").count() == 1
          and page.evaluate("window.__geoCalls") == 1, str(z))
    page.context.close()
    page = open_page(browser, init=fake_geo(code=1))
    before = zc(page)
    page.click("#locbtn")
    page.wait_for_timeout(400)
    check("G3 位置情報が断られたら、文で知らせて地図は動かさない", "許可されていません" in page.inner_text("#locmsg") and zc(page) == before)
    page.context.close()
    page = open_page(browser, init=fake_geo(code=3))
    page.click("#locbtn")
    page.wait_for_timeout(400)
    check("G4 時間切れのときも、文で知らせる", "分かりませんでした" in page.inner_text("#locmsg"))
    page.context.close()
    page = open_page(browser, init=fake_geo(lat=48.85, lng=2.35))
    before = zc(page)
    page.click("#locbtn")
    page.wait_for_timeout(400)
    check("G5 現在地が日本の外なら、動かさずに知らせる", "日本の外" in page.inner_text("#locmsg") and zc(page) == before)
    page.context.close()

    # E 地図・データが届かないとき
    page = open_page(browser, tiles=lambda r: r.abort(), wait=2500)
    check("E1 背景の地図が 1 枚も来ないとき、知らせて、点と一覧は使える",
          "背景の地図を読み込めません" in page.inner_text("#mapmsg") and page.evaluate("__shrinesApi.shown") > 0 and page.locator("#list button").count() > 0)
    page.context.close()
    page = open_page(browser, routes=[("**/leaflet.min.js", lambda r: r.abort())])
    check("E2 Leaflet が読めないとき、知らせて、一覧と絞り込みは使える",
          "地図を読み込めませんでした" in page.inner_text("#mapmsg") and page.locator("#list button").count() == 40 and not page.errors, str(page.errors[:2]))
    page.locator("#list button").first.click()
    page.wait_for_timeout(400)
    check("E3 地図が無くても、一覧から説明を開ける・× で閉じられる", page.is_visible("#panel > #detail") and page.inner_text("#d-title") != "")
    page.click("#d-close")
    check("E4 × で説明が消える", not page.is_visible("#detail"))
    page.locator("#benefits button").first.click()
    check("E5 地図が無くても、ご利益で一覧を絞れる", "全国" in page.inner_text("#count"))
    page.context.close()
    # minor.js の読み先を、無いファイルに替える（file:// では route が効かないので、script の src を書く所で替える）
    page = open_page(browser, init="(() => { const d = Object.getOwnPropertyDescriptor(HTMLScriptElement.prototype, 'src');"
                                   " Object.defineProperty(HTMLScriptElement.prototype, 'src', { get() { return d.get.call(this); },"
                                   " set(v) { d.set.call(this, /minor\\.js/.test(v) ? String(v).replace('minor.js', 'no-such-file.js') : v); } }); })();")
    view(page, *KYOTO, 14, wait=2000)
    check("E6 名前と場所だけの神社のデータが読めないとき、知らせて、説明のある神社は使える",
          page.evaluate("__shrinesApi.state.minorState") == "error" and "読み込めませんでした" in page.inner_text("#zoomhint") and page.evaluate("__shrinesApi.shown") > 0)
    page.context.close()

    # K 印の見やすさ（2026-12-25 オーナー指摘「マーカーが小さく、色の違いも分からない」）
    page = open_page(browser)
    big = page.evaluate("__shrinesApi.marks()")
    check("K1 説明のある神社の印は、引いた地図でも半径 10px 以上・朱の塗りに白い縁", len(big) > 0 and all(m[2] >= 10 and m[3] == "#D2382B" and m[4] == "#fff" for m in big),
          str(big[:1]))
    px = page.evaluate("""(() => { const m = __shrinesApi.map, k = __shrinesApi.marks()[0], c = document.querySelector('#map canvas');
        const q = m.latLngToContainerPoint([k[0], k[1]]), mr = m.getContainer().getBoundingClientRect(), cr = c.getBoundingClientRect();
        const sx = c.width / cr.width, u = k[2] / 10, ctx = c.getContext('2d');
        const at = (dx, dy) => [...ctx.getImageData(Math.round((mr.left + q.x + dx - cr.left) * sx), Math.round((mr.top + q.y + dy - cr.top) * sx), 1, 1).data];
        return [at(0, -4 * u), at(0, 7 * u)]; })()""")
    check("K2 印の中に白い鳥居が描かれている（上の横木は白、柱のあいだは朱）",
          px[0][0] > 235 and px[0][1] > 235 and px[0][2] > 235 and px[1][0] > 180 and px[1][1] < 90 and px[1][2] < 80, str(px))
    view(page, 35.0116, 135.7681, 14, wait=2500)
    mains, minors = page.evaluate("__shrinesApi.marks()"), page.evaluate("__shrinesApi.marks(true)")
    check("K3 名前と場所だけの神社の印は、紺の小さな丸で、説明のある神社の印の半分ほど（色・大きさ・形で見分けられる）",
          len(mains) > 0 and len(minors) > 0 and all(m[3] == "#2C3440" and m[2] <= 6 for m in minors) and min(m[2] for m in mains) >= 11
          and min(m[2] for m in mains) >= 1.8 * max(m[2] for m in minors), f"{mains[:1]} {minors[:1]}")
    pick_ben = page.evaluate("(() => { __shrinesApi.setFilter('en', null); return __shrinesApi.marks(); })()")
    check("K4 絞り込みに当たる印は、金の太い縁", len(pick_ben) > 0 and all(m[4] == "#FFD34D" for m in pick_ben), str(pick_ben[:1]))
    lg = page.locator("#legend li")
    check("K5 地図の右上に印の見方（鳥居の印＝説明あり、紺の丸＝名前と場所だけ）", page.is_visible("#legend") and lg.count() == 2
          and "説明あり" in lg.nth(0).inner_text() and "名前と場所だけ" in lg.nth(1).inner_text() and lg.locator("svg").count() == 2)
    lb, zb = page.locator("#legend").bounding_box(), page.locator(".leaflet-control-zoom").bounding_box()
    check("K6 印の見方は、地図の操作のボタンに重ならない・地図を押すじゃまをしない",
          lb["x"] > zb["x"] + zb["width"] and page.evaluate("getComputedStyle(document.getElementById('legend')).pointerEvents") == "none")
    check("K7 背景の地図の色を落としている（印が埋もれない）", "saturate" in page.evaluate("getComputedStyle(document.querySelector('#map .leaflet-tile-pane')).filter"))
    check("K8 エラーが出ていない", not page.errors, str(page.errors[:2]))
    page.context.close()

    # M スマホ
    page = open_page(browser, viewport=(390, 780), real_tiles=bool(SHOTS), wait=3000 if SHOTS else 1500)
    box_map, box_panel = page.locator("#mapbox").bounding_box(), page.locator("#panel").bounding_box()
    check("M1 スマホでは、地図が上・欄が下に並ぶ・横にはみ出さない",
          box_panel["y"] >= box_map["y"] + box_map["height"] - 1 and page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
    lb, mb = page.locator("#legend").bounding_box(), page.locator("#mapbox").bounding_box()
    check("K9 スマホでも印の見方が地図の中に収まる", page.is_visible("#legend") and lb["x"] >= mb["x"] and lb["x"] + lb["width"] <= mb["x"] + mb["width"] + 1
          and lb["width"] < mb["width"] * 0.62, str(lb))
    shot(page, "07_mobile_top")
    view(page, *KYOTO, 14, wait=2500 if SHOTS else 1200)
    h0 = page.locator("#mapbox").bounding_box()["height"]
    c0 = page.evaluate("(() => { const p = __shrinesApi.map.containerPointToLatLng([0, 0]); return [p.lat, p.lng]; })()")
    pick(page, "r => r[1] === '八坂神社' && r[7] > 5")
    page.wait_for_timeout(600)
    h1 = page.locator("#mapbox").bounding_box()["height"]
    pop = page.locator(".shrine-pop .leaflet-popup-content-wrapper").bounding_box()
    check("M2 スマホで説明を開くと地図が大きくなり、吹き出しが画面の幅に収まる", h1 > h0 and pop["x"] >= 0 and pop["x"] + pop["width"] <= 390, f"{h0} → {h1}")
    shot(page, "08_mobile_detail")
    page.click(".shrine-pop .leaflet-popup-close-button")
    page.wait_for_timeout(500)
    c1 = page.evaluate("(() => { const p = __shrinesApi.map.containerPointToLatLng([0, 0]); return [p.lat, p.lng]; })()")
    check("M3 閉じると地図の高さが戻る", abs(page.locator("#mapbox").bounding_box()["height"] - h0) < 1)
    check("M4 ボタンは指で押せる大きさ（高さ 34px 以上）",
          page.evaluate("[...document.querySelectorAll('#benefits button, #gods button')].every(b => b.getBoundingClientRect().height >= 34)"))
    check("M5 ここまでエラーが出ていない", not page.errors, str(page.errors[:2]))
    _ = c0, c1
    page.context.close()

    # W0 本物の Wikipedia（返事の形を 1 回見る）
    page = open_page(browser, wiki=lambda r: r.continue_())
    view(page, *KYOTO, 13)
    pick(page, "r => r[1] === '八坂神社' && r[7] > 5")
    try:
        page.wait_for_function("document.querySelector('#d-load').hidden", timeout=12000)
    except Exception:
        pass
    t = page.inner_text("#d-extract") if page.is_visible("#d-wp") else ""
    check("W0 本物の Wikipedia から、八坂神社の書き出しが出る", "八坂神社" in t and len(t) > 30, t[:40] or page.inner_text("#d-nohist"))
    page.context.close()


def release_checks():
    """まだ検索に出さない・どこからもリンクしない"""
    site = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    check("R1 サイトマップに載せていない", "/shrines/" not in site)
    linked = [str(p.relative_to(ROOT)) for p in ROOT.rglob("*.html")
              if not {"docs", "shrines", "tools", ".venv", "node_modules", "_site", ".claude"} & set(p.relative_to(ROOT).parts) and "/.cache/" not in p.as_posix()
              and re.search(r'href="[^"]*shrines/', p.read_text(encoding="utf-8", errors="ignore"))]
    check("R2 ほかのページからリンクしていない", not linked, str(linked[:3]))
    cfg = (ROOT / "_config.yml").read_text(encoding="utf-8")
    check("R3 配信から外していない（公開サイトで開ける）", "shrines" not in cfg)
    html = (ROOT / "shrines" / "map" / "index.html").read_text(encoding="utf-8")
    top = (ROOT / "shrines" / "index.html").read_text(encoding="utf-8")
    check("R4 出どころ（Wikidata・OpenStreetMap・Wikipedia）とご利益の断り書きが画面にある",
          all(w in html for w in ("Wikidata", "OpenStreetMap contributors", "Wikipedia", "一般に言われる", "限りません")))
    check("R5 ページの下からプライバシーポリシーへ行ける", (ROOT / "legal.html").exists() and '../legal.html#privacy' in html)
    legal = (ROOT / "legal.html").read_text(encoding="utf-8")
    check("R7 トップも地図も検索に出さない（noindex）。トップにもご利益の断り書きとプライバシーポリシーへのリンクがある",
          all('name="robots" content="noindex"' in h for h in (html, top)) and all(w in top for w in ("一般に言われる", "限りません", '../legal.html#privacy')))
    main, dei = load_js("main.js"), load_js("deities.js")
    nums = dict(re.findall(r'data-count="(\w+)">([\d,]+)<', top))
    check("R8 トップの数字が、データの件数と合う", nums == {"main": f"{main['meta']['main']:,}", "minor": f"{main['meta']['minor']:,}", "gods": str(len(dei["deities"]))}, str(nums))
    ben = re.findall(r'<a class="chip" href="map/\?b=(\w+)">([^<]+)</a>', top)
    gods = [unquote(g) for g in re.findall(r'<a class="chip" href="map/\?g=([^"]+)">', top)]
    check("R9 トップのご利益は表の 15 種類と同じ並び、神様はどれも表にある名前", [list(b) for b in ben] == dei["benefits"] and len(gods) >= 8 and all(g in [d["name"] for d in dei["deities"]] for g in gods), str(ben[:2]))
    check("R10 背景の絵の出どころが記録され（CC0）、ファイルがある", (lambda v: v["license"].startswith("cc0") and all((ROOT / f).exists() for f in v["files"]))(json.loads((ROOT / "tools" / "top_images.json").read_text(encoding="utf-8"))["shrines_top"]))
    check("R6 プライバシーポリシーに、このページの通信（Wikipedia・位置情報）が書いてある", legal.count("神社の地図") >= 2)


def top_checks(browser):
    """トップ（2026-12-28）。地図は map/ 。前のアドレスの絞り込みは地図へ送る"""
    print("== U トップ")

    def plain(url, viewport=(1280, 800), wait=800):
        ctx = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]}, service_workers="block")
        page = ctx.new_page()
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.route(re.compile(r"https://tile\.openstreetmap\.org/"), lambda r: r.fulfill(status=200, body=b"", content_type="image/png"))
        page.goto(url, wait_until="load")
        page.wait_for_timeout(wait)
        return page

    page = plain(TOP)
    img = page.evaluate("(() => { const i = document.querySelector('.photo img'); return [i.complete, i.naturalWidth]; })()")
    check("U1 トップが開く：見出し・背景の絵・「地図をひらく」が 2 つとも地図へ向く", "神社の地図" in page.text_content("header .brand") and img[0] and img[1] > 500
          and page.get_attribute("#open-map", "href") == "map/" and page.get_attribute("header .cta", "href") == "map/" and page.get_attribute("#go-near", "href") == "map/" and not page.errors, str(img))
    check("U2 ご利益 15・神様 8 以上の入口が出る", page.locator("#top-benefits a").count() == 15 and page.locator("#top-gods a").count() >= 8)
    if SHOTS:
        page.wait_for_timeout(1200)
        page.screenshot(path=f"{SHOTS}_shrines_20_top.jpg", quality=80, full_page=True)
    page.context.close()
    page = plain(TOP, viewport=(390, 844))
    check("U3 スマホ：横にはみ出さず、ボタンが押せる大きさ", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth") and page.evaluate("document.getElementById('open-map').getBoundingClientRect().height") >= 44
          and page.evaluate("Math.min(...[...document.querySelectorAll('#top-benefits a')].map(b => b.getBoundingClientRect().height))") >= 32 and not page.errors)
    page.context.close()
    page = plain(TOP + "?b=gaku", wait=3500)
    check("U4 前の地図のアドレス（/shrines/?b=gaku）は、地図へ送られて絞り込みが効く", "shrines/map/" in page.url and page.evaluate("__shrinesApi.state.ben") == "gaku" and not page.errors, page.url)
    page.context.close()
    page = plain(URL + "?b=en", wait=3500)
    check("U5 トップのご利益の行き先（map/?b=en）で、地図が縁結びで絞られて開く。地図の下からトップへ戻れる", page.evaluate("__shrinesApi.state.ben") == "en" and page.get_attribute("#note .back a", "href") == "../" and not page.errors)
    page.context.close()


if __name__ == "__main__":
    if not LIVE:
        data_checks()
        tool_checks()
        release_checks()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page_checks(browser)
        top_checks(browser)
        browser.close()
    bad = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(bad)}/{len(results)} PASS")
    for n in bad:
        print("  FAIL " + n)
    sys.exit(1 if bad else 0)
