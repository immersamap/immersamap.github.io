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
import math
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
# 磐音の江戸は、城下町の図から外した別のページ（2026-12-28）。同じ部品（town.js）で動く
IWANE_URL = BASE + ("iwane/map/" if LIVE else "iwane/map/index.html")
IWANE_TOP = BASE + ("iwane/" if LIVE else "iwane/index.html")
HISTORY_TOP = BASE + ("history/" if LIVE else "history/index.html")
TILES = re.compile(r"https://(tile\.openstreetmap\.org|cyberjapandata\.gsi\.go\.jp)/")
BLANK_TILE = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGN4eO8aAAU5ApbVcqvQAAAAAElFTkSuQmCC")
SRC = json.loads((ROOT / "tools" / "history_towns.json").read_text(encoding="utf-8"))
KAWAGOE = SRC["towns"][0]
EDO = next(t for t in SRC["towns"] if t["id"] == "edo")
CLOSEUPS = [t for t in SRC["towns"] if t["id"] in ("nihonbashi", "ryogoku")]
IWANE = next(t for t in SRC["towns"] if t["id"] == "iwane")
SHOWN = [t for t in SRC["towns"] if t["id"] != "iwane"]  # 城下町の図の切り替えに出る町
AREA = {a["id"]: a["view"] for a in IWANE["areas"]}


def in_area(f, aid):
    (s_, w_), (n_, e_) = AREA[aid]
    return s_ <= f["at"][0] <= n_ and w_ <= f["at"][1] <= e_


CASTLES = [t for t in SRC["towns"] if t["id"] not in ("kawagoe", "edo", "nihonbashi", "ryogoku", "iwane")]
EPTS = [f for f in EDO["features"] if f["type"] == "point"]
EZU_LAYERS = ("machi_ezu", "buke_ezu", "ashi_ezu")      # 城下町の絵図の区画の字から描き直した広がり
MATSUE = next(t for t in SRC["towns"] if t["id"] == "matsue")
AIZU = next(t for t in SRC["towns"] if t["id"] == "aizu")
HIKONE = next(t for t in SRC["towns"] if t["id"] == "hikone")
POINTS = [f for f in KAWAGOE["features"] if f["type"] == "point"]
LOTS = [f for f in KAWAGOE["features"] if f["layer"] == "lot1873"]
BUKE = [f for f in KAWAGOE["features"] if f["layer"] == "samurai1694"]
ZONES = [f for f in KAWAGOE["features"] if f["layer"] == "buke1694"]
NLAYERS = len(KAWAGOE["layers"])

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
    # 「?town=iwane…」は磐音のページを開く（前のアドレスの転送を見るテストは old=True の名前で開く）
    m = re.match(r"\?town=iwane(?:&(.*))?$", query)
    page.goto(IWANE_URL + ("?" + m.group(1) if m.group(1) else "") if m else URL + query.replace("?old_town=", "?town="), wait_until="load")
    page.wait_for_timeout(wait if not real_tiles else 4000)
    return page


def area_m2(ring):
    s = 0
    for (a, b), (c, d) in zip(ring, ring[1:] + ring[:1]):
        s += (b * 90200) * (c * 111000) - (d * 90200) * (a * 111000)
    return abs(s) / 2


def inside(pt, ring):
    """点が面の中にあるか（線を横切る回数）"""
    n = False
    for (a, b), (c, d) in zip(ring, ring[1:] + ring[:1]):
        if (b > pt[1]) != (d > pt[1]) and pt[0] < a + (c - a) * (pt[1] - b) / (d - b):
            n = not n
    return n


def broken(change):
    """もとのデータを 1 か所こわして、道具が止まるか（SystemExit）を見る"""
    d = copy.deepcopy(SRC)
    change({f["id"]: f for f in d["towns"][0]["features"]} if change.__code__.co_varnames[:1] == ("by",) else d["towns"][0])
    try:
        bt.check(d)
    except SystemExit as e:
        return str(e)
    return None


def data_checks():
    print("== D データと道具")
    towns = bt.check(copy.deepcopy(SRC))
    check("D1 もとのデータが検査を通る（川越・江戸・日本橋・両国・磐音の江戸と 9 つの城）", [t["id"] for t in towns] == ["kawagoe", "edo", "nihonbashi", "ryogoku", "iwane", "osaka", "nagoya", "kanazawa", "himeji", "matsumoto", "hikone", "matsue", "kumamoto", "aizu"])
    js = (ROOT / "history" / "town" / "towns.js").read_text(encoding="utf-8")
    body = json.loads(js[js.index("window.HISTORY_TOWNS = ") + len("window.HISTORY_TOWNS = "):].rstrip().rstrip(";"))
    ijs = (ROOT / "iwane" / "towns.js").read_text(encoding="utf-8")
    ibody = json.loads(ijs[ijs.index("window.HISTORY_TOWNS = ") + len("window.HISTORY_TOWNS = "):].rstrip().rstrip(";"))
    check("D2 towns.js（城下町の図）と iwane/towns.js（磐音の江戸）が、もとのデータと同じ（作り直し忘れがない）", body == [t for t in towns if t["id"] != "iwane"] and ibody == [t for t in towns if t["id"] == "iwane"])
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
    check("D11 出どころが無い", broken(lambda by: by["bank_w_outer"].pop("src")))
    check("D12 出どころが http", broken(lambda by: by["otemon"]["src"].update(url="http://example.com/")))
    check("D13 目安なのに「目安」と書いていない", broken(lambda by: by["outline"].update(name="城の範囲", text="線。")))
    check("D14 座標が町の外", broken(lambda by: by["otemon"].update(at=[34.0, 135.0])))
    check("D15 層が無い", broken(lambda by: by["otemon"].update(layer="nai")))
    check("D16 説明が長すぎる", broken(lambda by: by["otemon"].update(text="あ" * 201)))
    check("D17 id が重なる", broken(lambda by: by["goten"].update(id="otemon")))
    check("D18 印の字が決めた字でない", broken(lambda by: by["otemon"].update(mark="<b>")))
    check("D19 線が 1 点だけ", broken(lambda by: by["town_kaji"].update(path=[[35.92, 139.4828]])))
    check("D20 使っていない層がある", broken(lambda t: t["layers"].append({"id": "extra", "name": "余り"})))
    check("D22 区画が 2 点だけ", broken(lambda by: by["lot_w01"].update(ring=by["lot_w01"]["ring"][:2])))
    check("D23 区画の座標が町の外", broken(lambda by: by["bk_w1"].update(ring=[[34.0, 135.0], [34.0, 135.001], [34.001, 135.0]])))
    check("D24 区画が目安なのに「目安」と書いていない", broken(lambda by: by["lot_e01"].update(text="明治 6 年の持ち主。")))
    print("== D 鍛冶町の地所と武家屋敷の並び")
    w = [f for f in LOTS if f["id"].startswith("lot_w")]
    e = [f for f in LOTS if f["id"].startswith("lot_e")]
    check("D25 鍛冶町の地所は 21（図の「屋敷二十一ヶ所」。西 10・東 11）", len(LOTS) == 21 and len(w) == 10 and len(e) == 11, f"{len(w)} + {len(e)}")
    owners = {f["name"] for f in LOTS}
    check("D26 表の持ち主は 20 人（裏地だけの 1 人を足すと図の「持主二十一人」）", len(owners) == 20, str(len(owners)))
    st = next(f for f in fs if f["id"] == "town_kaji")["path"]
    lng = sum(p[1] for p in st) / len(st)
    mid = lambda f: sum(p[1] for p in f["ring"]) / len(f["ring"])
    check("D27 西の地所は通りの西、東の地所は通りの東にある", all(mid(f) < lng for f in w) and all(mid(f) > lng for f in e))
    lat = lambda f: (min(p[0] for p in f["ring"]), max(p[0] for p in f["ring"]))
    # 通りは少し斜めなので、緯度の幅でなく、通り側の角どうし（前の北の角と次の南の角）の離れで見る
    gaps = [(((b["ring"][0][0] - a["ring"][1][0]) * 111000) ** 2 + ((b["ring"][0][1] - a["ring"][1][1]) * 90200) ** 2) ** 0.5 for side in (w, e) for a, b in zip(side, side[1:])]
    check("D28 地所は南から順に、すき間も重なりもなく並ぶ（1m 以内）", max(gaps) < 1.0, f"最大 {max(gaps):.2f}m")
    ext = [(lat(side[-1])[1] - lat(side[0])[0]) * 111000 for side in (w, e)]
    check("D29 並べた長さが図の合計（西 59 間 2 尺＝約 108m・東 64 間 3 尺＝約 117m）と合う", abs(ext[0] - 107.9) < 3 and abs(ext[1] - 117.3) < 3, f"西 {ext[0]:.1f}m・東 {ext[1]:.1f}m")
    klen = sum((((c - a) * 111000) ** 2 + ((d - b) * 90200) ** 2) ** 0.5 for (a, b), (c, d) in zip(st, st[1:]))
    check("D30 鍛冶町の通りの長さが図と同じくらい（105〜125m）", 105 < klen < 125, f"{klen:.0f}m")
    check("D31 どの地所にも明治 6 年・間口・目安と書いてある", all("明治 6 年（1873年）" in f["text"] and "間口" in f["text"] and f.get("approx") for f in LOTS))
    check("D32 武家屋敷の並びは 14 区画（西 7・東 7）で、どれも元禄 7 年・目安と書いてある", len(BUKE) == 14 and all("元禄 7 年（1694年" in f["text"] and f.get("approx") for f in BUKE))
    check("D33 読めなかった区画は「読めず」と書いてある（名前を作っていない）", sum(1 for f in BUKE if "読めず" in f["name"]) == 5)
    check("D34 出どころは図書館のデジタルアーカイブ（図の名前つき）", all("川越市立図書館デジタルアーカイブ" in f["src"]["name"] for f in LOTS + BUKE))
    print("== D 武家屋敷の一帯")
    z = {f["id"]: f for f in ZONES}
    check("D35 武家屋敷の一帯は 3 か所で、どれも名前に（目安）、説明に元禄 7 年と書いてある", len(ZONES) == 3 and all(f.get("approx") and "（目安）" in f["name"] and "元禄 7 年（1694年）" in f["text"] and "目安" in f["text"] for f in ZONES))
    check("D36 今も残る武家屋敷（永島家住宅）が、南大手門の南の一帯の中にある", inside(next(f for f in fs if f["id"] == "nagashima")["at"], z["zone_s"]["ring"]))
    mid = lambda f: [sum(p[0] for p in f["ring"]) / len(f["ring"]), sum(p[1] for p in f["ring"]) / len(f["ring"])]
    check("D37 名前を読んだ 14 区画が、蓮馨寺の南の一帯の中にある", all(inside(mid(f), z["zone_r"]["ring"]) for f in BUKE))
    out = next(f for f in fs if f["id"] == "outline")["ring"]
    check("D38 一帯は城の範囲と重ならない（角が城の中に入らない）", not any(inside(p, out) for f in ZONES for p in f["ring"]))
    streets = [p for f in fs if f["layer"] == "town" and f["type"] == "line" for p in f["path"]]
    hit = [f["name"] for f in ZONES if any(inside(p, f["ring"]) for p in streets)]
    check("D39 一帯は町人の町の通りにかからない", not hit, str(hit))
    check("D40 一帯が 2 点だけ", broken(lambda by: by["zone_n"].update(ring=by["zone_n"]["ring"][:2])))
    check("D41 一帯の名前から（目安）を消すと止まる", broken(lambda by: by["zone_s"].update(name="武家屋敷の一帯", text="元禄の図。")))
    print("== D 江戸")
    ef = EDO["features"]
    check("D42 江戸：堀・門・屋敷・街道・寺社がそろっている", {l["id"] for l in EDO["layers"]} == {"moat", "gate", "samurai", "town", "temple"} and len(ef) == 70, str(len(ef)))
    check("D43 江戸：場所の出どころは OpenStreetMap の点・面か Wikipedia の記事", all(re.match(r"https://www\.openstreetmap\.org/(node|way|relation)/\d+$|https://ja\.wikipedia\.org/wiki/\S+$", f["src"]["url"]) for f in ef))
    moats = [f for f in ef if f["layer"] == "moat"]
    check("D44 江戸：堀は 18、どれも皇居のまわり（外堀は北西）にあり、広さが 0 でない", len(moats) == 18 and all(35.67 < p[0] < 35.705 and 139.73 < p[1] < 139.765 for f in moats for p in f["ring"]) and min(area_m2(f["ring"]) for f in moats) > 500,
          f"{len(moats)}・最小 {round(min(area_m2(f['ring']) for f in moats))} ㎡")
    nb = next(f for f in ef if f["id"] == "t_nihonbashi")["at"]
    tk, nk = (next(f for f in ef if f["id"] == i)["path"] for i in ("t_tokaido", "t_nakasendo"))
    check("D45 江戸：東海道は日本橋から南へ、中山道は日本橋から北へのびる", tk[-1] == nb and nk[0] == nb and tk[0][0] < nb[0] < nk[-1][0] and all(a[0] < b[0] for a, b in zip(tk, tk[1:])) and all(a[0] < b[0] for a, b in zip(nk, nk[1:])))
    check("D46 江戸：目安のものは無い（今ある物の場所だけ）", not any(f.get("approx") for f in ef))
    check("D47 町ごとの縮尺が 12〜19 の外だと止まる", broken(lambda t: t.update(label_zoom=30)))
    print("== D 9 つの城")
    osm = re.compile(r"https://www\.openstreetmap\.org/(node|way|relation)/\d+$")
    # 絵図から描き直した広がり（松江）は、出どころが絵図の所蔵先（D100 で見る）
    check("D48 城：どの印・面も、出どころが OpenStreetMap の点・面そのもの（絵図から描き直した広がりを除く）", all(osm.match(f["src"]["url"]) for t in CASTLES for f in t["features"] if f["layer"] not in EZU_LAYERS))
    check("D49 城：どの町にも堀と城の建物があり、出典に Wikipedia の城の記事がある", all({"moat", "gate"} <= {l["id"] for l in t["layers"]} and any("ja.wikipedia.org/wiki/" in x["url"] for x in t["sources"]) for t in CASTLES))
    check("D50 城：天守（か天守台）の印がある町は 8（金沢は無い）", sorted(t["id"] for t in CASTLES if not any(f.get("mark") == "天" for f in t["features"])) == ["kanazawa"])
    check("D51 城：堀の面は広さが 0 でなく、町の範囲から 2km 以内", all(area_m2(f["ring"]) > 200 for t in CASTLES for f in t["features"] if f["layer"] == "moat"))
    check("D52 城：建物かあとかを説明で言い分けている（跡は「今は建物が無く」）", all(("今は建物が無く" in f["text"]) == ("跡" in f["name"] or "あと" in f["name"]) for t in CASTLES for f in t["features"] if f["layer"] == "gate"))
    print("== D 日本橋と両国")
    nb, ry = CLOSEUPS
    shops = [f for f in nb["features"] if f["layer"] == "shop"]
    check("D53 日本橋：店は 11、どれも場所の出どころが OpenStreetMap の点・面で、印の字が「店」", len(shops) == 11 and all(osm.match(f["src"]["url"]) and f["mark"] == "店" for f in shops), str(len(shops)))
    check("D54 日本橋：どの店の説明にも、創業の年か年号がある", all(re.search(r"\d{4}年|天保年間", f["text"]) for f in shops), str([f["name"] for f in shops if not re.search(r"\d{4}年|天保年間", f["text"])]))
    check("D55 日本橋：店の記事が出典に 1 つずつある（店の数より多い）", sum("ja.wikipedia.org" in x["url"] for x in nb["sources"]) >= len(shops))
    check("D56 両国：橋 3・寺 1・屋敷のあとと人の場所 6 以上、印に目安のものは無い", sum(f.get("mark") == "橋" for f in ry["features"]) == 3 and sum(f["layer"] == "temple" for f in ry["features"]) == 1 and sum(f["layer"] == "samurai" for f in ry["features"]) >= 6 and not any(f.get("approx") for f in ry["features"] if f["type"] == "point"))
    check("D57 日本橋・両国：点の場所の出どころは OpenStreetMap、線は江戸の図と同じ出どころ", all(osm.match(f["src"]["url"]) or f["type"] == "line" or f["id"] == "p_nihonbashi" for t in CLOSEUPS for f in t["features"] if f["layer"] not in ("kirie1852", "machi1852", "buke1852")))
    check("D58 印の字に無いもの（「薬」）だと止まる", broken(lambda t: next(f for f in t["features"] if f["type"] == "point").update(mark="薬")))
    print("== D 切絵図の屋敷（両国）")
    kz = {f["id"]: f for f in ry["features"] if f["layer"] == "kirie1852"}
    check("D59 切絵図：区画は 25（屋敷 24 と御竹蔵）、どれも面で、目安の印つき、名前に年と「目安」", len(kz) == 25 and all(f["type"] == "area" and f.get("approx") and "嘉永 5 年・目安" in f["name"] for f in kz.values()), str(len(kz)))
    check("D60 切絵図：出どころは国立国会図書館デジタルコレクションの本所絵図、説明に「測量した図ではない」", all(f["src"]["url"] == "https://dl.ndl.go.jp/pid/1286679" and "測量した図ではない" in f["text"] and "1852年" in f["text"] for f in kz.values()))
    # 今も残る場所（OpenStreetMap の面の真ん中）が、読んだ区画の中に入るか
    check("D61 切絵図：津軽越中守の上屋敷の中に、今の緑町公園が入る", inside([35.69633, 139.80068], kz["k_tsugaru1"]["ring"]))
    check("D62 切絵図：松平伯耆守の下屋敷の中に、今の旧安田庭園が入る", inside([35.69838, 139.79383], kz["k_hoki"]["ring"]))
    check("D63 切絵図：御竹蔵の中に、今の江戸東京博物館と横網町公園が入る", inside([35.69644, 139.79608], kz["k_takegura"]["ring"]) and inside([35.69941, 139.79606], kz["k_takegura"]["ring"]))
    def cen(r):
        # 面の重心。角の平均だと、L 字形（小笠原加賀守）で欠けた角の側に寄り、隣の区画に入る
        A = cx = cy = 0
        for (a, b), (c, d) in zip(r, r[1:] + r[:1]):
            k = a * d - c * b
            A += k
            cx += (a + c) * k
            cy += (b + d) * k
        return [cx / (3 * A), cy / (3 * A)]
    over = [(a, b) for a in kz for b in kz if a != b and inside(cen(kz[a]["ring"]), kz[b]["ring"])]
    check("D64 切絵図：区画どうしが重ならない（重心が自分の中にあり、別の区画に入らない）、広さは 2,000〜200,000 ㎡", not over and all(inside(cen(f["ring"]), f["ring"]) for f in kz.values()) and all(2000 < area_m2(f["ring"]) < 200000 for f in kz.values()), str(over))
    check("D65 切絵図：屋敷の種類は上 4・中 4・下 8・印なし 8", [sum(k in f["name"] for f in kz.values()) for k in ("の上屋敷", "の中屋敷", "の下屋敷", "の屋敷（")] == [4, 4, 8, 8])
    unsure = [f for f in kz.values() if "？" in f["name"]]
    check("D68 切絵図：読みの確かでない 3 つは、名前に「？」と「読みは確かでない」、説明にどの字かがある。ほかの区画には無い", len(unsure) == 3 and all("読みは確かでない）" in f["name"] and "読みが確かでないのは、" in f["text"] for f in unsure) and not any("確かでない" in f["name"] + f["text"] for f in kz.values() if "？" not in f["name"]), str([f["name"] for f in unsure]))
    def kirie_broken(change):
        d = copy.deepcopy(SRC)
        change(next(f for t in d["towns"] if t["id"] == "ryogoku" for f in t["features"] if f["id"] == "k_kuroda"))
        try:
            bt.check(d)
        except SystemExit:
            return True
        return False
    check("D66 切絵図の区画の名前と説明から「目安」の字を消すと止まる", kirie_broken(lambda f: f.update(name="黒田豊前守の下屋敷", text="切絵図にある区画。")))
    check("D67 切絵図の区画の出どころを http にすると止まる", kirie_broken(lambda f: f.update(src={"url": "http://dl.ndl.go.jp/pid/1286679", "name": "x"})))
    print("== D 小説の舞台（磐音の江戸）")
    fic = [f for f in IWANE["features"] if f["layer"] == "iwane"]
    check("D69 小説：小説の中の場所は 14（両国 9・神田 4・日本橋 1）、どれも目安の印つきで、名前に「小説の中の場所・目安」、説明に「架空の場所」", len(fic) == 14 and sum(in_area(f, "ryogoku") for f in fic) == 9 and sum(in_area(f, "kanda") for f in fic) == 4 and sum(in_area(f, "shiro") for f in fic) == 1 and all(f.get("approx") and "（小説の中の場所・目安）" in f["name"] and "架空の場所で、印は目安です。" in f["text"] and f["mark"] == "磐" for f in fic), str(len(fic)))
    check("D70 小説：どの場所の説明にも設定の出どころ（付録の地図・関連の地図・神保小路）が書いてあり、出どころに地図と Wikipedia", all((("付録の地図" in f["text"] and "付録" in f["src"]["name"]) or (("関連の地図" in f["text"] or "神保小路" in f["text"]) and "小説の関連の江戸の地図" in f["src"]["name"])) and "Wikipedia" in f["src"]["name"] for f in fic))
    check("D71 小説：実在の場所の層（橋・寺・切絵図・堀）に、小説の中の場所が混ざっていない", not any("小説の中の場所" in f["name"] for f in IWANE["features"] if f["layer"] != "iwane") and not any(f["mark"] == "磐" for t in SRC["towns"] for f in t["features"] if f["type"] == "point" and f["layer"] != "iwane"))
    cn, cs = (next(f for f in IWANE["features"] if f["id"] == i)["path"] for i in ("c_rokken_n", "c_rokken_s"))
    canal = cn + cs[1:]
    check("D72 小説：六間堀の線（北と南の 2 本がつながる）は、竪川（北緯 35.692）から小名木川（35.684）まで南へ続き、清澄通りより西にある", cn[-1] == cs[0] and abs(canal[0][0] - 35.692) < 0.0005 and abs(canal[-1][0] - 35.684) < 0.0005 and all(a[0] > b[0] for a, b in zip(canal, canal[1:])) and all(139.795 < p[1] < 139.7975 for p in canal))
    def to_line(pt):
        return min(math.hypot((pt[0] - q[0]) * 111000, (pt[1] - q[1]) * 90500) for q in canal)
    by = {f["id"]: f for f in IWANE["features"]}
    check("D73 小説：北之橋・猿子橋は六間堀の線の上、宮戸川・金兵衛長屋は堀から 60m 以内", to_line(by["b_kitano"]["at"]) < 5 and to_line(by["b_saruko"]["at"]) < 5 and to_line(by["i_miyatogawa"]["at"]) < 60 and to_line(by["i_kinbei"]["at"]) < 60)
    check("D74 小説：今津屋は両国橋の西、金的銀的は東にある", by["i_imazuya"]["at"][1] < by["b_ryogoku"]["at"][1] < by["i_kinteki"]["at"][1])
    # 町家と武家地の広がり（切絵図の色分けから）
    fz = {f["id"]: f for f in IWANE["features"] if f["id"] in ("z_machi_f", "z_buke_f")}

    def inzf(pt, f):
        return sum(inside(pt, r) for r in f["rings"]) % 2 == 1
    check("D85 深川の広がり：磐音の図に町家と武家地の面があり、名前に深川・嘉永 5 年・目安、出どころは国立国会図書館の深川絵図。両国の図には無い",
          len(fz) == 2 and all(f["approx"] and "深川（嘉永 5 年・目安）" in f["name"] and "目安" in f["text"] and f["src"]["url"] == "https://dl.ndl.go.jp/pid/1286680" for f in fz.values())
          and not any(f["id"].endswith("_f") for f in CLOSEUPS[1]["features"]))
    allf = [p for f in fz.values() for r in f["rings"] for p in r]
    check("D86 深川の広がり：竪川（35.692）から小名木川（35.684）の間、川沿いの道から大横川の間に収まる", all(35.6838 <= p[0] <= 35.6921 and 139.7905 <= p[1] <= 139.8096 for p in allf), str([min(p[0] for p in allf), max(p[0] for p in allf), min(p[1] for p in allf), max(p[1] for p in allf)]))
    byi = {f["id"]: f for f in IWANE["features"]}
    check("D87 深川の広がり：六間湯・唐傘長屋（六間堀の東の町）は町家の面の中。六間堀の線の上（北之橋）は、どちらの面でもない", inzf(byi["i_rokkenyu"]["at"], fz["z_machi_f"]) and inzf(byi["i_karakasa"]["at"], fz["z_machi_f"]) and not inzf(byi["b_kitano"]["at"], fz["z_machi_f"]) and not inzf(byi["b_kitano"]["at"], fz["z_buke_f"]))
    check("D88 深川の広がり：町家は武家地より狭く、六間堀のまわり（東経 139.795〜139.799）に町家の輪が 5 つ以上ある", sum(area_m2(r) for r in fz["z_machi_f"]["rings"]) < sum(area_m2(r) for r in fz["z_buke_f"]["rings"]) and sum(1 for r in fz["z_machi_f"]["rings"] if 139.795 < sum(p[1] for p in r) / len(r) < 139.799) >= 5)
    sz = {f["id"]: f for f in IWANE["features"] if f["id"] in ("z_machi_s", "z_buke_s")}
    check("D89 駿河台の広がり：面が 2 つ。名前に江戸末期・目安、説明に「100m ほどずれる」、出どころは駿河台小川町絵図。年を決めつけていない", len(sz) == 2 and all(f["approx"] and "（江戸末期・目安）" in f["name"] and "100m ほどずれる" in f["text"] and "嘉永 5 年" not in f["name"] + f["text"] and f["src"]["url"] == "https://dl.ndl.go.jp/pid/1286659" for f in sz.values()))
    spts = [p for f in sz.values() for r in f["rings"] for p in r]
    check("D90 駿河台の広がり：面が神田川と日本橋川の間に収まる（異常：式が飛んだ座標を見つける）", all(35.6880 <= p[0] <= 35.7030 and 139.7435 <= p[1] <= 139.7705 for p in spts), str([p for p in spts if not (35.6880 <= p[0] <= 35.7030 and 139.7435 <= p[1] <= 139.7705)][:3]))
    check("D91 駿河台の広がり：今も場所の分かる所で確かめる。小栗上野介の屋敷跡（駿河台）は武家地、内神田（三河町）と九段下（飯田町）は町家、城の中（一橋家の屋敷跡）はどちらでもない", inzf([35.69773, 139.76256], sz["z_buke_s"]) and inzf([35.6915, 139.7668], sz["z_machi_s"]) and inzf([35.6965, 139.7510], sz["z_machi_s"]) and not inzf([35.69054, 139.75907], sz["z_buke_s"]) and not inzf([35.69054, 139.75907], sz["z_machi_s"]))
    nz5 = {f["id"]: f for f in IWANE["features"] if f["id"] in ("z_machi_n", "z_buke_n", "z_buke_d", "z_machi_m", "z_buke_m")}
    pid = {"z_machi_n": "1286645", "z_buke_n": "1286645", "z_buke_d": "1286656", "z_machi_m": "1286660", "z_buke_m": "1286660"}
    yr = {"z_machi_n": "嘉永 3 年", "z_buke_n": "嘉永 3 年", "z_buke_d": "嘉永 2 年", "z_machi_m": "嘉永 2 年", "z_buke_m": "嘉永 2 年"}
    check("D92 日本橋・大名小路の広がり：面が 5 つ。名前に図の年と目安、説明に「ずれることがあります」「目安」、出どころは図ごとの国立国会図書館のページ。別の図の年（嘉永 5 年）を付けていない",
          len(nz5) == 5 and all(f["approx"] and f"（{yr[i]}・目安）" in f["name"] and "ずれることがあります" in f["text"] and "目安" in f["text"] and yr[i] in f["text"] and "嘉永 5 年" not in f["name"] + f["text"]
                                and f["src"]["url"] == "https://dl.ndl.go.jp/pid/" + pid[i] and f["layer"] == ("machi1852" if "machi" in i else "buke1852") for i, f in nz5.items()))
    npts = [p for f in nz5.values() for r in f["rings"] for p in r]
    box = lambda p: 35.6700 <= p[0] <= 35.6990 and 139.7540 <= p[1] <= 139.7910   # noqa: E731
    check("D93 日本橋・大名小路の広がり：面が、桜田門〜隅田川・神田川〜霊岸島の間に収まる（異常：式が飛んだ座標を見つける）", all(box(p) for p in npts), str([p for p in npts if not box(p)][:3]))
    check("D94 日本橋北の広がり：今も場所の分かる所で確かめる。福徳神社・お玉ヶ池跡・末廣神社（元吉原）は町家、牢屋敷のあと（十思公園）・久松警察署・水天宮（浜町と蛎殻町）は武家地、日本橋の橋の上はどちらでもない",
          all(inzf(p, nz5["z_machi_n"]) and not inzf(p, nz5["z_buke_n"]) for p in ([35.68722, 139.77442], [35.69393, 139.77597], [35.68686, 139.78405]))
          and all(inzf(p, nz5["z_buke_n"]) and not inzf(p, nz5["z_machi_n"]) for p in ([35.69112, 139.77763], [35.68835, 139.78475], [35.6838, 139.7851]))
          and not any(inzf([35.68407, 139.7745], f) for f in nz5.values()))
    check("D95 大名小路の広がり：将門塚（大手町）・東京駅の丸の内の駅舎・三菱一号館は武家地、皇居の本丸はどの面でもない。この図に町家の面は無い",
          all(inzf(p, nz5["z_buke_d"]) for p in ([35.68722, 139.76278], [35.6812, 139.7660], [35.6783, 139.7632])) and not any(inzf([35.6869, 139.7565], f) for f in nz5.values()) and "z_machi_d" not in {f["id"] for f in IWANE["features"]})
    check("D96 日本橋南の広がり：日本橋髙島屋（通二丁目）は町家、越前堀児童公園（霊岸島の松平越前守の屋敷）は武家地",
          inzf([35.6809, 139.7733], nz5["z_machi_m"]) and not inzf([35.6809, 139.7733], nz5["z_buke_m"]) and inzf([35.6762, 139.7822], nz5["z_buke_m"]) and not inzf([35.6762, 139.7822], nz5["z_machi_m"]))
    check("D97 図の重なり：日本橋北の図の西の端（三河町のあたり）は、先に載せた駿河台小川町絵図と重ならないよう除いてある（東経 139.768 より西に輪が無い）。駿河台の面は前のまま内神田（三河町）が町家",
          all(p[1] >= 139.768 for i in ("z_machi_n", "z_buke_n") for r in nz5[i]["rings"] for p in r) and inzf([35.6915, 139.7668], sz["z_machi_s"]))
    ap = subprocess.run([sys.executable, str(ROOT / "tools" / "kirie_zones_apply.py"), "--check"], capture_output=True, text=True, timeout=60)
    check("D98 面の輪は、道具が切絵図・城下町の絵図から取り出した結果（tools/kirie_zones_*.json・ezu_zones_*.json）と同じ（手で直していない）。磐音 9・松江 3・会津若松 1・彦根 2 の 15 面", ap.returncode == 0 and "15 つの面" in ap.stdout, (ap.stdout + ap.stderr).strip()[:200])
    with tempfile.TemporaryDirectory() as td:
        # 異常：面の輪を 1 点だけ手で動かしたデータ／面を 1 つ消したデータ
        raw = (ROOT / "tools" / "history_towns.json").read_text(encoding="utf-8")
        first = json.dumps(nz5["z_buke_d"]["rings"][0][0])
        moved = Path(td) / "moved.json"
        moved.write_text(raw.replace("[" + first + ",", "[[35.0, 139.0],", 1), encoding="utf-8")
        r1 = subprocess.run([sys.executable, str(ROOT / "tools" / "kirie_zones_apply.py"), "--check", "--src", str(moved)], capture_output=True, text=True, timeout=60)
        gone = Path(td) / "gone.json"
        gone.write_text(raw.replace('"id": "z_machi_m"', '"id": "z_machi_x"', 1), encoding="utf-8")
        r2 = subprocess.run([sys.executable, str(ROOT / "tools" / "kirie_zones_apply.py"), "--check", "--src", str(gone)], capture_output=True, text=True, timeout=60)
    check("D99 異常：輪を 1 点だけ手で動かすと、確かめがその面の名前を挙げて止まる。面が無いデータも、無い面の名前を挙げて止まる",
          r1.returncode != 0 and "z_buke_d" in r1.stderr and r2.returncode != 0 and "z_machi_m" in r2.stderr, (r1.stderr + " / " + r2.stderr).strip()[:200])
    # 松江：正保の絵図の区画の字（町屋・侍町・足軽町）から描き直した広がり
    mz = {f["id"]: f for f in MATSUE["features"] if f["layer"] in EZU_LAYERS}
    check("D100 松江の広がり：町家・武家地・足軽町の面が 1 つずつあり、名前に正保年間・目安、説明に絵図の字（町屋・侍町・足軽町）と目安、出どころは国立公文書館の絵図",
          sorted(mz) == ["z_ashi_e", "z_buke_e", "z_machi_e"] and all(f["approx"] and "（正保年間・目安）" in f["name"] and "目安" in f["text"] and "1644〜1648年" in f["text"]
                                                                  and f["src"]["url"] == "https://www.digital.archives.go.jp/item/697863" for f in mz.values())
          and all(w in mz[i]["text"] for i, w in (("z_machi_e", "「町屋」"), ("z_buke_e", "「侍町」"), ("z_ashi_e", "「足軽町」")))
          and [mz[i]["layer"] for i in ("z_machi_e", "z_buke_e", "z_ashi_e")] == list(EZU_LAYERS))
    ma = {i: sum(area_m2(r) for r in f["rings"]) for i, f in mz.items()}
    check("D101 松江の広がり：輪の数と広さがそれらしい（町家 30〜70 個・15〜35 万㎡、武家地 30〜70 個・60〜110 万㎡、足軽町 15〜40 個・8〜20 万㎡。武家地がいちばん広い）",
          all(lo <= len(mz[i]["rings"]) <= hi and a0 < ma[i] < a1 for i, lo, hi, a0, a1 in (("z_machi_e", 30, 70, 1.5e5, 3.5e5), ("z_buke_e", 30, 70, 6e5, 1.1e6), ("z_ashi_e", 15, 40, 8e4, 2e5))), str({i: (len(mz[i]["rings"]), round(ma[i])) for i in mz}))

    def only(pt, fid):
        return [i for i, f in mz.items() if inzf(pt, f)] == [fid]
    check("D102 松江の広がり：今の町名で確かめる。片原町・和多見町は町家、母衣町・外中原町・殿町は武家地、雑賀町は足軽町（どれも 1 つの面だけ）",
          only([35.46975, 133.05005], "z_machi_e") and only([35.46595, 133.05736], "z_machi_e") and only([35.4709, 133.0563], "z_buke_e") and only([35.47041, 133.04448], "z_buke_e")
          and only([35.4720, 133.0545], "z_buke_e") and only([35.45718, 133.05939], "z_ashi_e"))
    mpts = [f for f in MATSUE["features"] if f["type"] == "point" and f["layer"] == "gate"]
    check("D103 松江の広がり：城の中（天守・櫓・門の印）と宍道湖・大橋川の中は、どの面でもない", len(mpts) >= 8 and not any(inzf(f["at"], z) for f in mpts for z in mz.values())
          and not any(inzf(p, z) for p in ([35.465, 133.045], [35.4673, 133.0560]) for z in mz.values()))
    moat_pts = [p for f in MATSUE["features"] if f["layer"] == "moat" for p in (f.get("ring") or [q for r in f["rings"] for q in r])]
    over = sum(any(inzf(p, z) for z in mz.values()) for p in moat_pts)
    check("D104 松江の広がり：今も水のある堀の線の点のうち、面にかかるのは 5% 未満（区画が堀をまたいでいない）", len(moat_pts) > 100 and over / len(moat_pts) < 0.05, f"{over}/{len(moat_pts)}")
    mall = [p for f in mz.values() for r in f["rings"] for p in r]
    check("D105 松江の広がり：北田川の南（35.480）から雑賀町の南（35.454）、四十間堀の西の侍町（133.042）から東の沼の岸（133.068。光の橋のあたり）の間に収まる", all(35.454 <= p[0] <= 35.480 and 133.042 <= p[1] <= 133.068 for p in mall), str([min(p[0] for p in mall), max(p[0] for p in mall), min(p[1] for p in mall), max(p[1] for p in mall)]))
    check("D106 松江：範囲のボタンは 2 つ（城のまわり・白潟と雑賀町）。足軽町の面はあとの範囲に入る。「この図について」に絵図の年・字を読んだこと・ずれの大きさ・載せていないことがある",
          [a["id"] for a in MATSUE["areas"]] == ["shiro", "shirakata"] and all(MATSUE["areas"][1]["view"][0][0] <= p[0] <= MATSUE["areas"][1]["view"][1][0] for r in mz["z_ashi_e"]["rings"] for p in r)
          and all(w in "".join(MATSUE["about"]) for w in ("1644〜1648年", "字を 1 つずつ読んで", "中ほどで 35m", "120m", "絵そのものは載せていません", "目安")))
    check("D107 絵図の広がりは、絵図を読んだ町（松江・会津若松・彦根）だけにある。会津若松は武家地だけ（図に町家が無い）", sorted({t["id"] for t in SRC["towns"] for l in t["layers"] if l["id"] in EZU_LAYERS}) == ["aizu", "hikone", "matsue"]
          and [l["id"] for l in AIZU["layers"] if l["id"] in EZU_LAYERS] == ["buke_ezu"])
    # 会津若松：図の中の凡例（侍屋舗 黄色・小路 白色）から描き直した武家地
    az = next(f for f in AIZU["features"] if f["id"] == "z_buke_e")
    ap_ = {f["id"]: f["at"] for f in AIZU["features"] if f["type"] == "point"}
    check("D110 会津若松の広がり：武家地の面が 1 つ。名前に目安、説明に図の中の字（侍屋舗 黄色・小路 白色）・年が書かれていないこと・目安、出どころは国立国会図書館の図",
          az["layer"] == "buke_ezu" and az["approx"] and "目安）" in az["name"] and all(w in az["text"] for w in ("「侍屋舗 黄色・小路 白色」", "年は書かれていません", "町家は描かれていません", "目安"))
          and az["src"]["url"] == "https://dl.ndl.go.jp/pid/1286459" and not any(f["layer"] in ("machi_ezu", "ashi_ezu") for f in AIZU["features"]))
    aa = sum(area_m2(r) for r in az["rings"])
    apts = [p for r in az["rings"] for p in r]
    check("D111 会津若松の広がり：輪 40〜70 個・90〜150 万㎡。外堀の中（北緯 37.484〜37.5015、東経 139.917〜139.942）に収まる", 40 <= len(az["rings"]) <= 70 and 9e5 < aa < 1.5e6
          and all(37.484 <= p[0] <= 37.5015 and 139.917 <= p[1] <= 139.942 for p in apts), f"{len(az['rings'])} {aa:.0f} {min(p[0] for p in apts)} {max(p[0] for p in apts)} {min(p[1] for p in apts)} {max(p[1] for p in apts)}")
    check("D112 会津若松の広がり：別の資料で確かめる。西郷邸跡・大老 田中玄宰屋敷跡・日新館の天文台跡は武家地の中、商人司 簗田家屋敷跡（外堀の外の町）と甲賀町口門跡は外、城の建物の印はどれも外",
          inzf(ap_["y_n979970530"], az) and inzf(ap_["y_n11047794040"], az) and inzf([37.48942, 139.92425], az) and not inzf(ap_["y_n5093692651"], az) and not inzf(ap_["g_n3725652524"], az)
          and not any(inzf(f["at"], az) for f in AIZU["features"] if f["type"] == "point" and f["layer"] == "gate"))
    amo = [p for f in AIZU["features"] if f["layer"] == "moat" for p in (f.get("ring") or [q for r in f["rings"] for q in r])]
    aov = sum(inzf(p, az) for p in amo)
    check("D113 会津若松の広がり：今も水のある堀の線の点のうち、面にかかるのは 20% 未満（本丸の南で少しかかる。図の説明に書いてある）", len(amo) >= 20 and aov / len(amo) < 0.2 and "本丸の南では今の堀に少しかかります" in az["text"], f"{aov}/{len(amo)}")
    check("D114 会津若松：範囲のボタンは 2 つ（城のまわり・外堀の中の全体）で、面はあとの範囲に全部入る。「この図について」に、凡例の字・基準の数・ずれ・載せていないことがある",
          [a["id"] for a in AIZU["areas"]] == ["shiro", "kaku"] and all(AIZU["areas"][1]["view"][0][0] <= p[0] <= AIZU["areas"][1]["view"][1][0] and AIZU["areas"][1]["view"][0][1] <= p[1] <= AIZU["areas"][1]["view"][1][1] for p in apts)
          and all(w in "".join(AIZU["about"]) for w in ("侍屋舗 黄色・小路 白色", "26 か所", "中ほどで 15m", "73m", "絵そのものは載せていません", "町家は描かれていません")))
    # 彦根：模式図（江州彦根図）から描き直した町家・武家地。ずれが大きいことを書いて出す（オーナー指示）
    hz = {f["id"]: f for f in HIKONE["features"] if f["layer"] in EZU_LAYERS}
    hp = {f["id"]: f["at"] for f in HIKONE["features"] if f["type"] == "point"}
    check("D115 彦根の広がり：町家と武家地の面が 1 つずつ（足軽町の層は無い）。名前に「大まかな目安」、説明に模式図であること・年が書かれていないこと・100m 以上ずれること、出どころは国立国会図書館の図",
          sorted(hz) == ["z_buke_e", "z_machi_e"] and [l["id"] for l in HIKONE["layers"] if l["id"] in EZU_LAYERS] == ["machi_ezu", "buke_ezu"]
          and all(f["approx"] and "大まかな目安）" in f["name"] and all(w in f["text"] for w in ("「江州彦根図」", "年は書かれていません", "模式図", "100m 以上ずれることがあります", "大まかな目安")) and f["src"]["url"] == "https://dl.ndl.go.jp/pid/1286380" for f in hz.values())
          and "「町屋」" in hz["z_machi_e"]["text"] and "「屋敷」「屋布」「家中」" in hz["z_buke_e"]["text"])
    hm, hb = hz["z_machi_e"]["rings"], hz["z_buke_e"]["rings"]
    hpts = [p for r in hm + hb for p in r]
    check("D116 彦根の広がり：町家の輪 16 個・10〜20 万㎡、武家地の輪 5 個・3〜6 万㎡。芹川と中堀の間（北緯 35.265〜35.2765、東経 136.242〜136.257）に収まる",
          len(hm) == 16 and 1e5 < sum(area_m2(r) for r in hm) < 2e5 and len(hb) == 5 and 3e4 < sum(area_m2(r) for r in hb) < 6e4
          and all(35.265 <= p[0] <= 35.2765 and 136.242 <= p[1] <= 136.257 for p in hpts), f"{len(hm)} {sum(area_m2(r) for r in hm):.0f} {len(hb)} {sum(area_m2(r) for r in hb):.0f}")
    hmo = [p for f in HIKONE["features"] if f["layer"] == "moat" for p in (f.get("ring") or [q for r in f["rings"] for q in r])]
    check("D117 彦根の広がり：今も水のある堀の線の点は、どの面にもかからない。城の建物・門の印もどの面の外。足軽組屋敷（善利組）の印は武家地の面の中で、町家の面の外",
          len(hmo) >= 100 and not any(inzf(p, f) for p in hmo for f in hz.values())
          and not any(inzf(f["at"], z) for f in HIKONE["features"] if f["type"] == "point" and f["layer"] == "gate" for z in hz.values())
          and inzf(hp["y_n13410180776"], hz["z_buke_e"]) and not inzf(hp["y_n13410180776"], hz["z_machi_e"]))
    check("D118 彦根：範囲のボタンは 2 つ（城のまわり・本町・芹橋のあたり）で、面はあとの範囲に全部入る。開いてすぐ見える紹介文に 100m 以上ずれること、「この図について」に、100m 以上ずれること・模式図・基準の数・1 つ抜きのずれ・載せていない区画がある",
          [a["id"] for a in HIKONE["areas"]] == ["shiro", "machi"] and all(HIKONE["areas"][1]["view"][0][0] <= p[0] <= HIKONE["areas"][1]["view"][1][0] and HIKONE["areas"][1]["view"][0][1] <= p[1] <= HIKONE["areas"][1]["view"][1][1] for p in hpts)
          and all(w in "".join(HIKONE["about"]) for w in ("100m 以上ずれることがあります", "模式図", "測量された地図ではありません", "9 か所", "中ほどで 168m", "247m", "絵そのものは載せていません", "中堀の内側の区画は", "大まかな目安"))
          and "場所は 100m 以上ずれることがあります" in HIKONE["intro"])
    hs = subprocess.run(["python3", str(ROOT / "tools" / "ezu_zones.py"), "hikone"], capture_output=True, text=True, cwd=ROOT, timeout=300) if (ROOT / "tools" / ".cache" / "ezu" / "hikone.jpg").exists() else None
    check("D119 彦根：道具を流し直すと、「この図について」に書いたずれ（中ほど 168・いちばん大きい 247）と同じ数が出る（絵の控えがある所だけ）", hs is None or (hs.returncode == 0 and "中ほど 168 いちばん大きい 247" in hs.stdout), "" if hs is None else (hs.stdout + hs.stderr)[-200:])

    def mz_broken(change):
        d = copy.deepcopy(SRC)
        change(next(f for f in next(t for t in d["towns"] if t["id"] == "matsue")["features"] if f["id"] == "z_ashi_e"))
        try:
            bt.check(d)
        except SystemExit as e:
            return str(e)
        return None
    check("D108 異常（松江）：広がりから「目安」の字を消す・輪を空にする・輪を図の範囲の外へ動かすと止まる",
          mz_broken(lambda f: f.update(name="足軽町の広がり", text="足軽の町。")) and mz_broken(lambda f: f.update(rings=[])) and mz_broken(lambda f: f["rings"].__setitem__(0, [[36.0, 133.0], [36.0, 133.1], [36.1, 133.1]])))
    ez = subprocess.run(["python3", str(ROOT / "tools" / "ezu_zones.py"), "nosuch"], capture_output=True, text=True, timeout=60)
    check("D109 異常：絵図の道具は、知らない図の名前を渡すと、使える図の名前を挙げて止まる（何も書かない）", ez.returncode != 0 and "matsue" in (ez.stdout + ez.stderr) and not (ROOT / "tools" / "ezu_zones_nosuch.json").exists(), (ez.stdout + ez.stderr).strip()[:200])
    def inz(pt, f):
        return sum(inside(pt, r) for r in f["rings"]) % 2 == 1
    ryz = {f["id"]: f for f in CLOSEUPS[1]["features"]}
    zm, zb = ryz["z_machi"], ryz["z_buke"]
    check("D77 広がり：町家と武家地の面が両国と磐音の江戸にあり、名前に嘉永 5 年と「目安」、出どころは国立国会図書館の本所絵図", all(f["approx"] and "嘉永 5 年・目安" in f["name"] and "目安" in f["text"] and f["src"]["url"] == "https://dl.ndl.go.jp/pid/1286679" for f in (zm, zb))
          and [f for f in IWANE["features"] if f["id"] in ("z_machi", "z_buke")] == [zm, zb])
    am, ab = (sum(area_m2(r) for r in f["rings"]) for f in (zm, zb))
    check("D78 広がり：輪の数と広さがそれらしい（町家 20〜60 個・10〜25 万㎡、武家地 30〜80 個・70〜120 万㎡。武家地のほうが広い）", 20 <= len(zm["rings"]) <= 60 and 30 <= len(zb["rings"]) <= 80 and 1e5 < am < 2.5e5 and 7e5 < ab < 1.2e6, f"{len(zm['rings'])} {am:.0f} {len(zb['rings'])} {ab:.0f}")
    check("D79 広がり：今も残る場所で確かめる。緑町公園（津軽家の上屋敷）と江戸東京博物館（御竹蔵）は武家地の中で、町家の中ではない。隅田川の中はどちらでもない", all(inz(p, zb) and not inz(p, zm) for p in ([35.69633, 139.80068], [35.69644, 139.79608])) and not inz([35.6975, 139.790], zb) and not inz([35.6975, 139.790], zm))
    check("D80 広がり：竪川の北岸の並び（相生町・緑町）は町家で、武家地ではない", inz([35.6920, 139.8000], zm) and not inz([35.6920, 139.8000], zb))
    cen2 = lambda r: [sum(p[0] for p in r) / len(r), sum(p[1] for p in r) / len(r)]
    kin = [f["id"] for f in CLOSEUPS[1]["features"] if f["layer"] == "kirie1852" and not inz(cen2(f["ring"]), zb)]
    check("D81 広がり：名前を読んだ 25 区画のうち 23 以上が、武家地の面の中にある（別々に作った 2 つが合う）", len(kin) <= 2, str(kin))
    def zone_broken(change):
        d = copy.deepcopy(SRC)
        change(next(f for f in next(t for t in d["towns"] if t["id"] == "ryogoku")["features"] if f["id"] == "z_machi"))
        try:
            bt.check(d)
        except SystemExit as e:
            return str(e)
        return None
    check("D82 広がりの輪が 2 点だけだと止まる", zone_broken(lambda f: f["rings"].__setitem__(0, f["rings"][0][:2])))
    check("D83 ring と rings の両方がある・どちらも無い・rings が空だと止まる", zone_broken(lambda f: f.update(ring=f["rings"][0])) and zone_broken(lambda f: f.pop("rings")) and zone_broken(lambda f: f.update(rings=[])))
    check("D84 広がりの名前と説明から「目安」の字を消すと止まる", zone_broken(lambda f: f.update(name="町家の広がり", text="町人の町。")))
    check("D75 小説：切絵図の区画は両国の図と同じ 25", sum(f["layer"] == "kirie1852" for f in IWANE["features"]) == 25)
    def iw_broken(change):
        d = copy.deepcopy(SRC)
        change(next(f for t in d["towns"] if t["id"] == "iwane" for f in t["features"] if f["id"] == "i_imazuya"))
        try:
            bt.check(d)
        except SystemExit:
            return True
        return False
    check("D76 小説の中の場所から「目安」の字を消すと止まる", iw_broken(lambda f: f.update(name="今津屋", text="両替商。")))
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
    check("P3 印の見方が層の数（10 行）ある", page.locator("#legend button").count() == NLAYERS == 10)
    vis = page.evaluate("__townApi.visible()")
    check("P4 はじめは全部の層が出ている", all(vis.values()) and len(vis) == NLAYERS, str(vis))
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
    page.click('#bg button[data-bg="photo"]')
    page.wait_for_timeout(600)
    check("P26 背景を今の写真に替えられる（背景は今の地図・今の写真の 2 つだけ）", page.evaluate("__townApi.bg()") == "photo" and any("seamlessphoto" in u for u in page.tile_urls) and page.locator("#bg button[data-bg]").count() == 2
          and page.get_attribute('#bg button[data-bg="photo"]', "aria-pressed") == "true" and page.get_attribute('#bg button[data-bg="now"]', "aria-pressed") == "false")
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

    lot_checks(browser)

    page = open_page(browser, "?bg=photo")
    check("P32 アドレスの bg=photo で今の写真が開く", page.evaluate("__townApi.bg()") == "photo" and any("seamlessphoto" in u for u in page.tile_urls))
    page.context.close()
    page = open_page(browser, "?bg=1960")
    check("P32b 前にあった bg=1960（やめた背景）は今の地図になり、昔の写真を読みに行かない", page.evaluate("__townApi.bg()") == "now" and not any("ort_old10" in u or "gazo1" in u for u in page.tile_urls) and not page.errors)
    page.context.close()
    page = open_page(browser, "?bg=nai&town=kawagoe")
    check("P33 知らない背景は今の地図になる", page.evaluate("__townApi.bg()") == "now" and page.locator("#mapmsg").is_hidden())
    page.context.close()


def lot_checks(browser):
    print("== L 地所と屋敷の区画")
    page = open_page(browser)
    fill = "[...document.querySelectorAll('#map path.leaflet-interactive')].filter(p => p.getAttribute('fill') === '%s').length"
    check("L1 鍛冶町の地所が 21、武家屋敷が 14 描かれる", page.evaluate(fill % "#F2A93B") == 21 and page.evaluate(fill % "#4FA873") == 14)
    sw = page.evaluate("['lot1873', 'samurai1694', 'castle'].map(i => { const e = document.querySelector('#legend button[data-layer=\"' + i + '\"] .sw > span'); const s = getComputedStyle(e); return s.borderTopColor + '|' + s.borderTopStyle; })")
    check("L2 印の見方で、地所・屋敷・城の範囲が色と線の種類で分かれている", len(set(sw)) == 3 and sw[2].endswith("dashed") and sw[0].endswith("solid"), str(sw))
    page.evaluate("void __townApi.focus('lot_w05', 19)")
    page.wait_for_timeout(500)
    f = next(x for x in LOTS if x["id"] == "lot_w05")
    ring = page.evaluate("id => __townApi.ringPx(id)", "lot_w05")
    cx, cy = sum(p[0] for p in ring) / 4, sum(p[1] for p in ring) / 4
    box = page.evaluate("(() => { const b = document.getElementById('map').getBoundingClientRect(); return [b.left, b.top]; })()")
    page.mouse.move(box[0] + cx, box[1] + cy)
    page.wait_for_timeout(300)
    check("L3 地所に指を合わせると持ち主の名前が出る", page.locator("#map .leaflet-tooltip.tl", has_text=f["name"]).count() == 1)
    c0 = page.evaluate("__townApi.center()")
    page.mouse.click(box[0] + cx, box[1] + cy)
    check("L4 地所を押すと、持ち主・間口・出どころ・「目安」の札が出る", page.text_content("#d-name") == f["name"] == "星野三郎兵衛" and "間口 6 間 3 尺" in page.text_content("#d-text")
          and page.locator("#d-approx").is_visible() and "鍛冶町図" in page.text_content("#d-src") and page.evaluate("__townApi.selected()") == "lot_w05")
    red = "[...document.querySelectorAll('#map path.leaflet-interactive')].filter(p => p.getAttribute('stroke') === '#B8001F').length"
    check("L5 選んだ地所だけ枠が赤く太くなり、地図は動かない", page.evaluate(red) == 1 and page.evaluate("__townApi.center()") == c0)
    page.evaluate("__townApi.open('lot_e03')")
    check("L6 別の地所を選ぶと、前の枠は戻る", page.evaluate(red) == 1 and page.text_content("#d-name") == "山崎善助")
    page.evaluate("__townApi.open('otemon')")
    check("L7 印を選ぶと、地所の枠は戻る", page.evaluate(red) == 0 and page.locator("#map .tm.on").count() == 1)
    page.evaluate("__townApi.open('lot_e03')")
    page.click('#legend button[data-layer="lot1873"]')
    check("L8 地所の層を消すと 21 が消え、説明も閉じる。屋敷の層は残る", page.evaluate(fill % "#F2A93B") == 0 and page.locator("#detail").is_hidden() and page.evaluate(fill % "#4FA873") == 14)
    page.click('#legend button[data-layer="lot1873"]')
    check("L9 戻すと 21 が戻り、赤い枠は残っていない", page.evaluate(fill % "#F2A93B") == 21 and page.evaluate(red) == 0)
    shot_page = None
    page.evaluate("__townApi.open('bk_e7')")
    check("L10 武家屋敷の区画を選ぶと、名前・元禄 7 年・「目安」の札が出る", page.text_content("#d-name") == "服部小藤次" and "元禄 7 年（1694年" in page.text_content("#d-text") and page.locator("#d-approx").is_visible()
          and "柳沢侯時代川越図" in page.text_content("#d-src"))
    page.evaluate("__townApi.open('bk_e3')")
    check("L11 読めなかった区画は「読めず」と出る", page.text_content("#d-name") == "読めず" and "読めない" in page.text_content("#d-text"))
    zf = "[...document.querySelectorAll('#map path.leaflet-interactive')].filter(p => p.getAttribute('fill') === '#6BBF8A').length"
    check("L13 武家屋敷の一帯が 3 つ、点線で描かれる", page.evaluate(zf) == 3 and page.evaluate("[...document.querySelectorAll('#map path.leaflet-interactive')].filter(p => p.getAttribute('fill') === '#6BBF8A' && p.getAttribute('stroke-dasharray')).length") == 3)
    page.evaluate("void __townApi.focus('nagashima', 16)")
    page.wait_for_timeout(500)
    check("L14 一帯の名前が地図に出ている（縮尺 16）", page.locator("#map .leaflet-tooltip.tl-zone").count() == 3 and page.locator("#map .leaflet-tooltip.tl-zone").first.text_content() == "武家屋敷の一帯")
    ov = page.evaluate("""(() => { const r = [...document.querySelectorAll('#map .leaflet-tooltip.tl')].map(e => [e.textContent, e.getBoundingClientRect()]);
      const out = []; r.forEach(([n, a], i) => r.slice(i + 1).forEach(([m, b]) => { if ((n === '武家屋敷の一帯') !== (m === '武家屋敷の一帯') && a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom) out.push(n + '×' + m); })); return out; })()""")
    check("L14b 一帯の名前が、通りの名前と重ならない（縮尺 16）", not ov, str(ov))
    page.locator("#map .leaflet-tooltip.tl-zone").nth(1).click()
    check("L15 一帯の名前を押すと、説明と「目安」の札が出て、枠が赤くなる", page.text_content("#d-name") == "武家屋敷の一帯：南大手門の南（目安）" and page.locator("#d-approx").is_visible() and page.evaluate(red) == 1
          and "柳沢侯時代川越図" in page.text_content("#d-src"))
    page.locator('#map .leaflet-marker-icon[title^="永島家住宅"]').click()
    check("L16 一帯の中の印（永島家住宅）は、今までどおり押せる", page.evaluate("__townApi.selected()") == "nagashima" and page.evaluate(red) == 0)
    page.evaluate("void __townApi.focus('bk_e5', 19)")
    page.wait_for_timeout(500)
    r2 = page.evaluate("id => __townApi.ringPx(id)", "bk_e6")
    page.mouse.click(box[0] + sum(p[0] for p in r2) / 4, box[1] + sum(p[1] for p in r2) / 4)
    check("L17 一帯の中の区画を押すと、一帯でなく区画の説明が出る", page.evaluate("__townApi.selected()") == "bk_e6" and page.text_content("#d-name") == "名倉新兵衛")
    page.click('#legend button[data-layer="buke1694"]')
    page.wait_for_timeout(400)   # Leaflet は名前の札を 0.2 秒かけて消す
    check("L18 一帯の層を消すと面も名前も消え、区画は残る", page.evaluate(zf) == 0 and page.locator("#map .leaflet-tooltip.tl-zone").count() == 0 and page.evaluate(fill % "#4FA873") == 14)
    page.click('#legend button[data-layer="buke1694"]')
    check("L19 戻すと 3 つ戻る", page.evaluate(zf) == 3 and page.locator("#map .leaflet-tooltip.tl-zone").count() == 3)
    check("L12 画面の誤りが出ていない", not page.errors, "; ".join(page.errors[:3]))
    page.context.close()


def edo_checks(browser):
    print("== T 町の切り替えと江戸")
    page = open_page(browser)
    links = page.evaluate("[...document.querySelectorAll('#towns a')].map(a => [a.textContent, a.getAttribute('href'), a.getAttribute('aria-current')])")
    check("T1 川越の画面に町の切り替え（川越・江戸）があり、川越が選ばれている", page.locator("#towns").is_visible() and links[:2] == [["川越", "?town=kawagoe", "page"], ["江戸", "?town=edo", None]] and [x[0] for x in links] == [t["name"] for t in SHOWN] and "磐音の江戸" not in [x[0] for x in links], str(links))
    page.click('#towns a[href="?town=edo"]')
    page.wait_for_timeout(1200)
    check("T2 江戸を押すと江戸の図が開く", page.evaluate("__townApi.town()") == "edo" and page.text_content("#title") == EDO["title"] and page.get_attribute('#towns a[aria-current="page"]', "href") == "?town=edo"
          and page.locator("#mapmsg").is_hidden())
    check("T3 印の見方が江戸の層（5 行）になる", page.locator("#legend button").count() == 5 and "今も水のある堀" in page.text_content("#legend"))
    check("T4 印の数がデータと同じ・堀が 18 描かれる", page.locator("#map .tm").count() == len(EPTS)
          and page.evaluate("[...document.querySelectorAll('#map path.leaflet-interactive')].filter(p => p.getAttribute('fill') === '#4FA3D9').length") == 18)
    check("T5 開いたときの縮尺は 14", page.evaluate("__townApi.zoom()") == 14)
    (s, w), (n, e) = EDO["view"]
    core = [f for f in EPTS if s <= f["at"][0] <= n and w <= f["at"][1] <= e]
    px = page.evaluate("ids => ids.map(i => __townApi.px(i))", [f["id"] for f in core])
    box = page.evaluate("(() => { const b = document.getElementById('map').getBoundingClientRect(); return [b.width, b.height]; })()")
    check("T6 開いたとき、範囲の中の印が全部、地図の中にある", all(0 <= x <= box[0] and 0 <= y <= box[1] for x, y in px))
    near = [(a["name"], b["name"]) for i, (a, pa) in enumerate(zip(core, px)) for b, pb in list(zip(core, px))[i + 1:] if abs(pa[0] - pb[0]) < 14 and abs(pa[1] - pb[1]) < 14]
    check("T7 開いたときの縮尺で、印どうしが半分以上重ならない", not near, str(near))
    lg = page.evaluate("(() => { const r = document.getElementById('legendbox').getBoundingClientRect(), b = document.getElementById('bg').getBoundingClientRect(), m = document.getElementById('map').getBoundingClientRect(); return [r.left - m.left, r.bottom - m.top, b.right - m.left, b.bottom - m.top]; })()")
    hid = [f["name"] for f, (x, y) in zip(core, px) if (x > lg[0] - 12 and y < lg[1] + 12) or (x < lg[2] + 12 and y < lg[3] + 12)]
    check("T8 印が、印の見方・背景の切り替えの下に隠れない", not hid, str(hid))
    shown = page.evaluate("__townApi.labelsShown()")
    check("T9 開いたときに街道の名前が出て、印の名前は出ない", "t_tokaido" in shown and "t_nakasendo" in shown and "g_ote" not in shown)
    page.evaluate("void __townApi.focus('g_ote', 16)")
    page.wait_for_timeout(500)
    check("T10 拡大（16）すると印の名前も出る", "g_ote" in page.evaluate("__townApi.labelsShown()"))
    page.locator('#map .leaflet-marker-icon[title="大手門"]').click()
    f = next(x for x in EPTS if x["id"] == "g_ote")
    check("T11 門を押すと説明と出どころ（OpenStreetMap）が出て、目安の札は出ない", page.text_content("#d-name") == "大手門" and page.text_content("#d-text") == f["text"] and "openstreetmap.org/way/" in page.get_attribute("#d-src", "href")
          and page.locator("#d-approx").is_hidden())
    page.evaluate("__townApi.open('moat_5415355')")
    check("T12 堀を選ぶと名前が出て、枠が赤くなる", page.text_content("#d-name") == "桜田濠" and page.evaluate("[...document.querySelectorAll('#map path.leaflet-interactive')].filter(p => p.getAttribute('stroke') === '#B8001F').length") == 1)
    page.click('#legend button[data-layer="moat"]')
    check("T13 堀の層を消すと 18 が消え、説明も閉じる", page.evaluate("[...document.querySelectorAll('#map path.leaflet-interactive')].filter(p => p.getAttribute('fill') === '#4FA3D9').length") == 0 and page.locator("#detail").is_hidden())
    page.click('#bg button[data-bg="photo"]')
    page.wait_for_timeout(300)
    check("T14 背景を替えると、町の切り替えの行き先にも背景が引き継がれる", page.evaluate("__townApi.bg()") == "photo" and page.get_attribute('#towns a[href^="?town=kawagoe"]', "href") == "?town=kawagoe&bg=photo")
    check("T15 画面の誤りが出ていない", not page.errors, "; ".join(page.errors[:3]))
    page.context.close()

    page = open_page(browser, "?town=edo&bg=photo")
    check("T16 アドレスで江戸と背景を一度に選べる", page.evaluate("__townApi.town()") == "edo" and page.evaluate("__townApi.bg()") == "photo" and page.get_attribute('#towns a[href^="?town=kawagoe"]', "href") == "?town=kawagoe&bg=photo")
    page.context.close()

    page = open_page(browser, "?town=edo", viewport=(390, 844))
    check("T17 スマホ：横にはみ出さず、町の切り替えが指で押せる大きさ（36px 以上）", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
          and page.evaluate("Math.min(...[...document.querySelectorAll('#towns a')].map(b => b.getBoundingClientRect().height))") >= 36 and not page.errors)
    mp = page.evaluate("ids => ids.map(i => __townApi.px(i))", [f["id"] for f in EPTS])
    mb = page.evaluate("(() => { const b = document.getElementById('map').getBoundingClientRect(); return [b.width, b.height]; })()")
    vis = [(f, q) for f, q in zip(EPTS, mp) if 0 <= q[0] <= mb[0] and 0 <= q[1] <= mb[1]]
    mnear = [(a["name"], b["name"]) for i, (a, pa) in enumerate(vis) for b, pb in vis[i + 1:] if abs(pa[0] - pb[0]) < 14 and abs(pa[1] - pb[1]) < 14]
    check("T17b スマホ：縮尺 14 で開き、見えている印が重ならない", page.evaluate("__townApi.zoom()") == 14 and len(vis) >= 15 and not mnear, f"{len(vis)} 個 {mnear}")
    page.context.close()

    page = open_page(browser, init="(() => { let v; Object.defineProperty(window, 'HISTORY_TOWNS', { get() { return v; }, set(x) { v = x.slice(0, 1); } }); })();")
    check("T18 町が 1 つだけのときは、町の切り替えを出さない", page.locator("#towns").is_hidden() and page.evaluate("__townApi.town()") == "kawagoe")
    page.context.close()


def castle_checks(browser):
    print("== C 9 つの城")
    for t in CASTLES:
        page = open_page(browser, "?town=" + t["id"])
        pts = [f for f in t["features"] if f["type"] == "point"]
        moats = [f for f in t["features"] if f["layer"] == "moat"]
        ok = (page.evaluate("__townApi.town()") == t["id"] and page.text_content("#title") == t["title"] and page.locator("#legend button").count() == len(t["layers"]) and page.locator("#map .tm").count() == len(pts)
              and page.evaluate("[...document.querySelectorAll('#map path.leaflet-interactive')].filter(p => p.getAttribute('fill') === '#4FA3D9').length") == len(moats) and page.locator("#mapmsg").is_hidden()
              and page.get_attribute('#towns a[aria-current="page"]', "href").startswith("?town=" + t["id"]) and not page.errors)
        check(f"C {t['name']}：開ける・題・印の見方・印と堀の数が合い、誤りが出ない", ok, f"印 {len(pts)}・堀 {len(moats)} {page.errors[:1]}")
        px = page.evaluate("ids => ids.map(i => __townApi.px(i))", [f["id"] for f in pts])
        box = page.evaluate("(() => { const b = document.getElementById('map').getBoundingClientRect(); return [b.width, b.height]; })()")
        vis = [(f, q) for f, q in zip(pts, px) if 0 <= q[0] <= box[0] and 0 <= q[1] <= box[1]]
        near = [(a["name"], b["name"]) for i, (a, pa) in enumerate(vis) for b, pb in vis[i + 1:] if abs(pa[0] - pb[0]) < 14 and abs(pa[1] - pb[1]) < 14]
        lg = page.evaluate("(() => { const r = document.getElementById('legendbox').getBoundingClientRect(), b = document.getElementById('bg').getBoundingClientRect(), m = document.getElementById('map').getBoundingClientRect(); return [r.left - m.left, r.bottom - m.top, b.right - m.left, b.bottom - m.top]; })()")
        hid = [f["name"] for f, (x, y) in vis if (x > lg[0] - 12 and y < lg[1] + 12) or (x < lg[2] + 12 and y < lg[3] + 12)]
        gate = [f for f, q in vis if f["layer"] == "gate"]
        check(f"C {t['name']}：縮尺 16 か 17 で開き、城の印が 4 つ以上見え、印が重ならず、部品に隠れない", page.evaluate("__townApi.zoom()") in (16, 17) and len(gate) >= 4 and not near and not hid, f"見える印 {len(vis)} 重なり {near} 隠れ {hid}")
        f = pts[0]
        page.evaluate("id => __townApi.open(id)", f["id"])
        check(f"C {t['name']}：印を選ぶと説明と出どころ（OpenStreetMap）が出る", page.text_content("#d-name") == f["name"] and "openstreetmap.org" in page.get_attribute("#d-src", "href") and page.locator("#d-approx").is_hidden())
        page.context.close()
    page = open_page(browser, "?town=himeji", viewport=(390, 844))
    check("C スマホ（姫路）：横にはみ出さず、町の切り替えが折り返して収まる", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth") and page.locator("#towns a").count() == len(SHOWN) and not page.errors)
    page.context.close()


def closeup_checks(browser):
    print("== N 日本橋と両国")
    for t in CLOSEUPS:
        page = open_page(browser, "?town=" + t["id"])
        pts = [f for f in t["features"] if f["type"] == "point"]
        ok = (page.evaluate("__townApi.town()") == t["id"] and page.text_content("#title") == t["title"] and page.locator("#legend button").count() == len(t["layers"]) and page.locator("#map .tm").count() == len(pts)
              and page.locator("#mapmsg").is_hidden() and not page.errors)
        check(f"N {t['name']}：開ける・題・印の見方・印の数が合い、誤りが出ない", ok, f"印 {len(pts)} {page.errors[:1]}")
        px = page.evaluate("ids => ids.map(i => __townApi.px(i))", [f["id"] for f in pts])
        box = page.evaluate("(() => { const b = document.getElementById('map').getBoundingClientRect(); return [b.width, b.height]; })()")
        out = [f["name"] for f, q in zip(pts, px) if not (0 <= q[0] <= box[0] and 0 <= q[1] <= box[1])]
        near = [(a["name"], b["name"]) for i, (a, pa) in enumerate(zip(pts, px)) for b, pb in list(zip(pts, px))[i + 1:] if abs(pa[0] - pb[0]) < 14 and abs(pa[1] - pb[1]) < 14]
        lg = page.evaluate("(() => { const r = document.getElementById('legendbox').getBoundingClientRect(), b = document.getElementById('bg').getBoundingClientRect(), m = document.getElementById('map').getBoundingClientRect(); return [r.left - m.left, r.bottom - m.top, b.right - m.left, b.bottom - m.top]; })()")
        hid = [f["name"] for f, (x, y) in zip(pts, px) if (x > lg[0] - 12 and y < lg[1] + 12) or (x < lg[2] + 12 and y < lg[3] + 12)]
        check(f"N {t['name']}：開いたとき、印が全部地図の中にあり、重ならず、部品に隠れない", not out and not near and not hid, f"外 {out} 重なり {near} 隠れ {hid}")
        page.context.close()
    page = open_page(browser, "?town=nihonbashi")
    shop = page.evaluate("(() => { const e = document.querySelector('#map .tm-shop'), g = document.querySelector('#map .tm-town'); const a = getComputedStyle(e), b = getComputedStyle(g); return [document.querySelectorAll('#map .tm-shop').length, a.backgroundColor !== b.backgroundColor, a.borderTopLeftRadius !== a.borderBottomLeftRadius, document.querySelectorAll('#legend .tm-shop').length]; })()")
    check("N 店の印は 11、町の印と色が違い、上だけ丸い形で、印の見方にも出る", shop == [11, True, True, 1], str(shop))
    sw = page.evaluate("[...document.querySelectorAll('#legend button')].map(b => [b.querySelectorAll('.sw-line').length, b.querySelectorAll('.tm').length])")
    check("N 印の見方：線と印の両方がある層（街道と町の場所）は、線と印の両方を出す", sw[0] == [1, 1] and sw[1] == [0, 1], str(sw))
    page.goto(page.url.replace("town=nihonbashi", "town=ryogoku"))
    page.wait_for_function("window.__townApi && __townApi.town() === 'ryogoku'")
    sw = page.evaluate("(() => { const b = document.querySelector('#legend button[data-layer=\"town\"]'); return [b.querySelectorAll('.sw-line').length, b.querySelectorAll('.tm').length]; })()")
    check("N 印の見方：線の無い層（両国の橋と町の場所）に、線の見本を出さない", sw == [0, 1], str(sw))
    page.goto(page.url.replace("ryogoku", "nihonbashi"))
    page.wait_for_function("window.__townApi && __townApi.town() === 'nihonbashi'")
    page.evaluate("__townApi.open('s_senbikiya')")
    check("N 店を選ぶと、創業の年と「今の総本店で、始めた場所ではありません」が出る", "1834年" in page.text_content("#d-text") and "始めた場所ではありません" in page.text_content("#d-text") and "openstreetmap.org" in page.get_attribute("#d-src", "href"))
    page.evaluate("__townApi.toggle('shop')")
    page.wait_for_timeout(400)
    check("N 店の層を消すと店の印が消え、ほかの印は残る", page.locator("#map .tm-shop").count() == 0 and page.locator("#map .tm-town").count() >= 4)
    page.context.close()
    page = open_page(browser, "?town=edo")
    check("N 江戸：足した 3 つ（井伊家・上杉家の上屋敷跡、伝馬町牢屋敷跡）が出て、説明に日本橋・両国の図の案内がある", page.locator("#map .tm").count() == len(EPTS) and all(any(f["id"] == i for f in EPTS) for i in ("y_ii", "y_uesugi", "t_tenma")) and "日本橋" in page.text_content("#about"), str(page.locator("#map .tm").count()))
    page.context.close()


def kirie_checks(browser):
    print("== K 切絵図の屋敷（両国）")
    ry = CLOSEUPS[1]
    kz = [f for f in ry["features"] if f["layer"] == "kirie1852"]
    page = open_page(browser, "?town=ryogoku")
    n = "[...document.querySelectorAll('#map path.leaflet-interactive')].filter(p => p.getAttribute('fill') === '#B79BE0')"
    check("K1 紫の点線の区画が 25 出て、印の見方に「切絵図の屋敷と蔵（嘉永 5 年・目安）」がある", page.evaluate(n + ".length") == 25 and page.evaluate(n + ".every(p => p.getAttribute('stroke-dasharray'))") and "切絵図の屋敷と蔵（嘉永 5 年・目安）" in page.locator('#legend button[data-layer="kirie1852"]').text_content())
    page.evaluate("__townApi.open('k_tsugaru1')")
    check("K2 区画を選ぶと、名前・年・「目安」の札・国立国会図書館の出どころが出て、線が赤くなる", page.text_content("#d-name") == "津軽越中守の上屋敷（嘉永 5 年・目安）" and page.locator("#d-approx").is_visible() and "dl.ndl.go.jp/pid/1286679" in page.get_attribute("#d-src", "href") and "緑町公園" in page.text_content("#d-text")
          and page.evaluate("[...document.querySelectorAll('#map path.leaflet-interactive')].filter(p => p.getAttribute('stroke') === '#B8001F').length") == 1)
    page.evaluate("__townApi.open('k_makino')")
    check("K8 読みの確かでない区画を選ぶと、名前に「？」と注が出て、説明にどの字かが出る", page.text_content("#d-name") == "牧野剛太郎？の屋敷（嘉永 5 年・目安・読みは確かでない）" and "下の名の 1 字目" in page.text_content("#d-text") and page.locator("#d-approx").is_visible())
    check("K9 「この図について」に、「？」の付く 3 つは読みが確かでないとある", "名前に「？」の付く 3 つは、字の読みが確かではありません" in page.text_content("#about"))
    box = page.evaluate("ids => ids.map(i => __townApi.ringPx(i))", [f["id"] for f in kz])
    size = page.evaluate("(() => { const b = document.getElementById('map').getBoundingClientRect(); return [b.width, b.height]; })()")
    small = [f["name"] for f, r in zip(kz, box) if max(p[0] for p in r) - min(p[0] for p in r) < 12 or max(p[1] for p in r) - min(p[1] for p in r) < 12]
    out = [f["name"] for f, r in zip(kz, box) if not all(0 <= p[0] <= size[0] and 0 <= p[1] <= size[1] for p in r)]
    check("K3 開いたとき、どの区画も地図の中にあり、押せる大きさ（12px 以上）", not small and not out, f"小 {small} 外 {out}")
    page.evaluate("__townApi.toggle('kirie1852')")
    page.wait_for_timeout(400)
    check("K4 層を消すと区画が消え、橋・寺・屋敷のあとの印は残る", page.evaluate(n + ".length") == 0 and page.locator("#map .tm").count() == 12)
    check("K5 「この図について」に、絵図を重ねていないこと・測量図でないこと・小さな屋敷は読んでいないことがある", all(w in page.text_content("#about") for w in ("絵図そのものは重ねていません", "測量した図ではありません", "読み取っていません")))
    check("K6 国立国会図書館の画像を読み込んでいない（絵図の絵は出さない）", not any("ndl.go.jp" in u for u in page.evaluate("[...document.images].map(i => i.src).concat(performance.getEntriesByType('resource').map(r => r.name))")))
    page.context.close()
    page = open_page(browser, "?town=ryogoku", viewport=(390, 844))
    page.evaluate("__townApi.open('k_hoki')")
    check("K7 スマホ：区画を選べて、横にはみ出さない", page.text_content("#d-name").startswith("松平伯耆守の下屋敷") and page.evaluate("document.documentElement.scrollWidth <= window.innerWidth") and not page.errors)
    page.context.close()


def iwane_checks(browser):
    print("== W 小説の舞台（磐音の江戸）")
    t = IWANE
    allp = [f for f in t["features"] if f["type"] == "point"]
    # 開いたときの範囲（両国・深川）の印。図は 1 つで、神田の印は同じ図の西にある
    pts = [f for f in allp if in_area(f, "ryogoku")]
    page = open_page(browser, "?town=iwane")
    check("W1 開ける：題と見出しが磐音の江戸・町の切り替えは出ない・印の見方の最初が小説の層", page.text_content("#title") == t["title"] and page.locator("#towns").is_hidden() and page.text_content("#top .brand").startswith("居眠り磐音の江戸") and page.title().endswith("｜居眠り磐音の江戸（試作）") and "小説『居眠り磐音』の中の場所（架空・目安）" in page.locator("#legend button").first.text_content() and not page.errors)
    st = page.evaluate("(() => { const a = getComputedStyle(document.querySelector('#map .tm-iwane')), others = [...document.querySelectorAll('#map .tm:not(.tm-iwane)')].map(e => getComputedStyle(e).backgroundColor); return [document.querySelectorAll('#map .tm-iwane').length, others.length > 0 && others.every(c => c !== a.backgroundColor), a.borderTopLeftRadius !== a.borderTopRightRadius, document.querySelectorAll('#map .tm').length]; })()")
    check("W2 小説の印は 14、実在の場所の印と色も形も違う。印は全部で " + str(len(allp)), st == [14, True, True, len(allp)], str(st))
    px = page.evaluate("ids => ids.map(i => __townApi.px(i))", [f["id"] for f in pts])
    box = page.evaluate("(() => { const b = document.getElementById('map').getBoundingClientRect(); return [b.width, b.height]; })()")
    out = [f["name"] for f, q in zip(pts, px) if not (0 <= q[0] <= box[0] and 0 <= q[1] <= box[1])]
    near = [(a["name"], b["name"]) for i, (a, pa) in enumerate(zip(pts, px)) for b, pb in list(zip(pts, px))[i + 1:] if abs(pa[0] - pb[0]) < 16 and abs(pa[1] - pb[1]) < 16]
    lg = page.evaluate("(() => { const r = document.getElementById('legendbox').getBoundingClientRect(), b = document.getElementById('bg').getBoundingClientRect(), m = document.getElementById('map').getBoundingClientRect(); return [r.left - m.left, r.bottom - m.top, b.right - m.left, b.bottom - m.top]; })()")
    hid = [f["name"] for f, (x, y) in zip(pts, px) if (x > lg[0] - 12 and y < lg[1] + 12) or (x < lg[2] + 12 and y < lg[3] + 12)]
    check("W3 開いたとき（両国・深川）、その範囲の印が全部地図の中にあり、重ならず、部品に隠れない", not out and not near and not hid, f"外 {out} 重なり {near} 隠れ {hid}")
    page.evaluate("__townApi.open('i_kinbei')")
    hide = page.evaluate("""ids => { const m = document.getElementById('map').getBoundingClientRect(), d = document.getElementById('detail').getBoundingClientRect(); return ids.filter(i => { const p = __townApi.px(i); return p[0] + m.left > d.left - 10 && p[0] + m.left < d.right + 10 && p[1] + m.top > d.top - 10; }); }""", [f["id"] for f in pts if f["layer"] == "iwane"])
    check("W4b 説明の箱を開いても、小説の印はどれも箱の下に隠れない", not hide, str(hide))
    check("W4 小説の場所を選ぶと、「小説の中の場所・目安」の名前、目安の札、架空と書いた説明、出どころが出る", page.text_content("#d-name") == "金兵衛長屋（小説の中の場所・目安）" and page.locator("#d-approx").is_visible() and "架空の場所で、印は目安です。" in page.text_content("#d-text") and "付録" in page.text_content("#d-src"))
    canal = page.evaluate("[...document.querySelectorAll('#map path.leaflet-interactive')].filter(p => p.getAttribute('stroke') === '#2F7FB8' && p.getAttribute('stroke-dasharray')).length")
    check("W5 埋められた堀が水色の破線 3 本（六間堀の北・南、浜町川）で出て、名前の札が出る", canal == 3 and page.locator("#map .tl-canal").count() == 3 and page.locator("#map .tl-canal").first.text_content() == "六間堀")
    tips = page.evaluate("""ids => { const m = document.getElementById('map').getBoundingClientRect(); const ts = [...document.querySelectorAll('#map .tl-canal')].map(e => e.getBoundingClientRect()); return ids.filter(i => { const p = __townApi.px(i); return ts.some(r => p[0] + m.left > r.left - 10 && p[0] + m.left < r.right + 10 && p[1] + m.top > r.top - 10 && p[1] + m.top < r.bottom + 10); }); }""", [f["id"] for f in pts])
    check("W5b 六間堀の名前の札が、印にかぶらない", not tips, str(tips))
    page.evaluate("__townApi.toggle('iwane')")
    page.wait_for_timeout(400)
    check("W6 小説の層を消すと、小説の印だけ消える（橋・寺・堀・切絵図は残る）", page.locator("#map .tm-iwane").count() == 0 and page.locator("#map .tm").count() == len(allp) - 14 and page.locator("#map .tl-canal").count() == 3)
    check("W7 「この図について」に、架空であること・付録の地図の絵を写していないこと・まだ載せていない場所がある", all(w in page.text_content("#about") for w in ("実在したものではありません", "付録の地図の絵は写していません", "まだ載せていない場所")))
    page.context.close()
    page = open_page(browser, "?town=ryogoku")
    check("W8 両国の図（史実）には、小説の印が出ない", page.locator("#map .tm-iwane").count() == 0 and "居眠り磐音" not in page.text_content("#legend"))
    page.context.close()
    page = open_page(browser, "?town=iwane", viewport=(390, 844))
    page.evaluate("__townApi.open('i_imazuya')")
    check("W9 スマホ：小説の場所を選べて、横にはみ出さない", page.text_content("#d-name").startswith("今津屋") and page.evaluate("document.documentElement.scrollWidth <= window.innerWidth") and not page.errors)
    page.context.close()


def zone_checks(browser):
    print("== Z 町家と武家地の広がり")
    cnt = "(c => [...document.querySelectorAll('#map path.leaflet-interactive')].filter(p => p.getAttribute('fill') === c).length)"
    top = """id => { const f = HISTORY_TOWNS.find(t => t.id === __townApi.town()).features.find(x => x.id === id); const la = f.ring.reduce((s, p) => s + p[0], 0) / f.ring.length, lo = f.ring.reduce((s, p) => s + p[1], 0) / f.ring.length;
      const m = document.getElementById('map').getBoundingClientRect(); const c = __townApi.llPx([la, lo]); const e = document.elementFromPoint(c[0] + m.left, c[1] + m.top); return e && e.getAttribute('fill'); }"""
    for tid in ("ryogoku", "iwane"):
        page = open_page(browser, "?town=" + tid)
        # 面の数は町ごと。磐音の図は切絵図 6 枚ぶん（本所・深川・駿河台小川町・日本橋北・大名小路・日本橋南）で、
        # 大名小路の図には町家が無いので、町家 5・武家地 6。両国は本所絵図だけ
        nm, nb = (5, 6) if tid == "iwane" else (1, 1)
        # 磐音の図は年の違う図が混ざるので、層の名前は「幕末の図」。年は面ごとの名前と説明に書く
        era = "幕末の図" if tid == "iwane" else "嘉永 5 年"
        check(f"Z1 {tid}：橙の面（町家 {nm}）と緑の面（武家地 {nb}）が出て、印の見方に色の見本つきで並ぶ", page.evaluate(cnt + "('#F29A2E')") == nm and page.evaluate(cnt + "('#7CC796')") == nb
              and page.locator('#legend button[data-layer="machi1852"] .sw-machi').count() == 1 and page.locator('#legend button[data-layer="buke1852"] .sw-buke').count() == 1
              and page.text_content('#legend button[data-layer="machi1852"]').strip() == f"町家（{era}・目安）" and page.text_content('#legend button[data-layer="buke1852"]').strip() == f"武家地（{era}・目安）")
        check(f"Z2 {tid}：名前を読んだ区画（紫）は広がりの上にあり、押すと区画が選ばれる", page.evaluate(top, "k_tsugaru1") == "#B79BE0")
        page.evaluate("__townApi.toggle('buke1852')"); page.evaluate("__townApi.toggle('buke1852')"); page.wait_for_timeout(300)
        check(f"Z3 {tid}：広がりを消して出し直しても、区画の上にかぶさらない", page.evaluate(top, "k_tsugaru1") == "#B79BE0" and page.evaluate(cnt + "('#7CC796')") == nb)
        page.evaluate("__townApi.open('z_machi')")
        check(f"Z4 {tid}：町家の面を選ぶと、凡例の色から取り出したこと・目安・出どころが出る", "町家" in page.text_content("#d-name") and "凡例" in page.text_content("#d-text") and "目安" in page.text_content("#d-text") and page.locator("#d-approx").is_visible() and "dl.ndl.go.jp/pid/1286679" in page.get_attribute("#d-src", "href"))
        page.evaluate("__townApi.toggle('machi1852')"); page.wait_for_timeout(300)
        check(f"Z5 {tid}：町家の層を消すと橙の面と説明が消え、武家地と区画は残る", page.evaluate(cnt + "('#F29A2E')") == 0 and page.locator("#detail").is_hidden() and page.evaluate(cnt + "('#7CC796')") == nb and page.evaluate(cnt + "('#B79BE0')") == 25)
        check(f"Z6 {tid}：「この図について」に、色分けから機械で取り出したこと・目安・取り出していないものがある", all(w in page.text_content("#about") for w in ("凡例：灰色＝町家", "機械で見分け", "目安", "取り出していません")) and not page.errors, str(page.errors[:1]))
        page.context.close()
    page = open_page(browser, "?town=ryogoku", viewport=(390, 844))
    check("Z7 スマホ：印の見方に 2 つの広がりが並び、横にはみ出さない", page.locator("#legend .sw-machi, #legend .sw-buke").count() == 2 and page.evaluate("document.documentElement.scrollWidth <= window.innerWidth") and not page.errors)
    page.context.close()
    for tid in ("kawagoe", "edo", "osaka"):
        page = open_page(browser, "?town=" + tid)
        check(f"Z8 {tid}：切絵図も城下町の絵図も読んでいない町には、広がりの面も層も出ない", page.evaluate(cnt + "('#F29A2E')") == 0 and page.evaluate(cnt + "('#8FB3E8')") == 0
              and page.locator('#legend button[data-layer="machi1852"], #legend button[data-layer="buke1852"], #legend button[data-layer="machi_ezu"], #legend button[data-layer="buke_ezu"], #legend button[data-layer="ashi_ezu"]').count() == 0)
        page.context.close()
    # 松江：正保の絵図の区画の字から描き直した広がり（町家・武家地・足軽町）
    page = open_page(browser, "?town=matsue")
    check("Z9 松江：橙（町家）・緑（武家地）・青の点線（足軽町）の面が 1 つずつ出て、印の見方に色の見本つきで並ぶ", page.evaluate(cnt + "('#F29A2E')") == 1 and page.evaluate(cnt + "('#7CC796')") == 1 and page.evaluate(cnt + "('#8FB3E8')") == 1
          and [page.text_content(f'#legend button[data-layer="{i}"]').strip() for i in EZU_LAYERS] == ["町家（正保の絵図・目安）", "武家地（正保の絵図・目安）", "足軽町（正保の絵図・目安）"]
          and all(page.locator(f'#legend button[data-layer="{i}"] .{c}').count() == 1 for i, c in zip(EZU_LAYERS, ("sw-machi", "sw-buke", "sw-ashi"))))
    check("Z10 松江：見本は 3 つとも見分けられる（足軽町の見本は点線の枠で、色も武家地と違う）", page.evaluate("""(() => { const g = c => getComputedStyle(document.querySelector('#legend .' + c));
        return g('sw-ashi').borderTopStyle === 'dashed' && g('sw-buke').borderTopStyle === 'solid' && new Set(['sw-machi', 'sw-buke', 'sw-ashi'].map(c => g(c).backgroundColor)).size === 3; })()"""))
    hit = """pt => { const m = document.getElementById('map').getBoundingClientRect(); const c = __townApi.llPx(pt); const e = document.elementFromPoint(c[0] + m.left, c[1] + m.top); return e && e.getAttribute('fill'); }"""
    check("Z11 松江：開いたときの範囲で、母衣町は緑・片原町は橙の面の上。城の印は面の上にあって押せる", page.evaluate(hit, [35.4709, 133.0563]) == "#7CC796" and page.evaluate(hit, [35.46975, 133.05005]) == "#F29A2E"
          and page.evaluate("""(() => { const p = __townApi.px('g_n4167479766'), m = document.getElementById('map').getBoundingClientRect(); const e = document.elementFromPoint(p[0] + m.left, p[1] + m.top); return !!(e && e.closest('.tm')); })()"""))
    page.evaluate("__townApi.open('z_buke_e')")
    check("Z12 松江：武家地の面を選ぶと、絵図の字（侍町）・年・目安・出どころ（国立公文書館）が出る", "武家地" in page.text_content("#d-name") and all(w in page.text_content("#d-text") for w in ("「侍町」", "1644〜1648年", "目安")) and page.locator("#d-approx").is_visible()
          and page.get_attribute("#d-src", "href") == "https://www.digital.archives.go.jp/item/697863")
    page.evaluate("__townApi.toggle('buke_ezu')"); page.wait_for_timeout(300)
    check("Z13 松江：武家地の層を消すと緑の面と説明が消え、町家・足軽町・堀・城の印は残る", page.evaluate(cnt + "('#7CC796')") == 0 and page.locator("#detail").is_hidden() and page.evaluate(cnt + "('#F29A2E')") == 1 and page.evaluate(cnt + "('#8FB3E8')") == 1
          and page.evaluate(cnt + "('#4FA3D9')") == sum(f["layer"] == "moat" for f in MATSUE["features"]) and page.locator("#map .tm").count() == sum(f["type"] == "point" for f in MATSUE["features"]))
    page.evaluate("__townApi.toggle('buke_ezu')"); page.wait_for_timeout(300)
    page.evaluate("document.getElementById('ovl-on').click()")
    page.wait_for_timeout(300)
    off = page.evaluate("""(() => [...document.querySelectorAll('#map path.leaflet-interactive')].filter(p => ['#F29A2E', '#7CC796', '#8FB3E8'].includes(p.getAttribute('fill')) && p.getBoundingClientRect().width > 0 && getComputedStyle(p.closest('.leaflet-pane')).display !== 'none' && getComputedStyle(p.closest('.leaflet-pane')).visibility !== 'hidden' && getComputedStyle(p.closest('.leaflet-pane')).opacity !== '0').length)()""")
    check("Z14 松江：「昔の図を出す」を外すと、広がりの面も一緒に消える", off == 0, f"残り {off}")
    page.context.close()
    page = open_page(browser, "?town=matsue")
    z0 = page.evaluate("__townApi.zoom()")
    page.click('#areas button[data-area="shirakata"]'); page.wait_for_timeout(600)
    check("Z15 松江：「白潟・雑賀町」を押すと地図が動き、雑賀町は青い面（足軽町）・和多見町は橙の面の上。面の名前の札（足軽町）が出る", page.get_attribute('#areas button[data-area="shirakata"]', "aria-pressed") == "true"
          and page.evaluate(hit, [35.45718, 133.05939]) == "#8FB3E8" and page.evaluate(hit, [35.46595, 133.05736]) == "#F29A2E" and page.locator("#map .fl-ashi").count() >= 1 and not page.errors, f"縮尺 {z0}→{page.evaluate('__townApi.zoom()')} {page.errors[:1]}")
    page.click("#about summary")
    check("Z16 松江：「この図について」に、絵図の年・字を読んで決めたこと・ずれの大きさ・絵を載せていないことがある", all(w in page.text_content("#about") for w in ("1644〜1648年", "字を 1 つずつ読んで", "中ほどで 35m", "絵そのものは載せていません"))
          and "digital.archives.go.jp/item/697863" in page.inner_html("#sources"))
    page.context.close()
    # 会津若松：武家地だけ
    page = open_page(browser, "?town=aizu")
    check("Z18 会津若松：緑の面（武家地）が 1 つ出て、橙・青の面は無い。印の見方に「武家地（江戸時代の絵図・目安）」が色の見本つきで並ぶ", page.evaluate(cnt + "('#7CC796')") == 1 and page.evaluate(cnt + "('#F29A2E')") == 0 and page.evaluate(cnt + "('#8FB3E8')") == 0
          and page.text_content('#legend button[data-layer="buke_ezu"]').strip() == "武家地（江戸時代の絵図・目安）" and page.locator('#legend button[data-layer="buke_ezu"] .sw-buke').count() == 1
          and page.locator('#legend button[data-layer="machi_ezu"], #legend button[data-layer="ashi_ezu"]').count() == 0)
    check("Z19 会津若松：屋敷のあとの印（西郷邸跡）は面の上にあって押せる", page.evaluate("""(() => { const p = __townApi.px('y_n979970530'), m = document.getElementById('map').getBoundingClientRect(); const e = document.elementFromPoint(p[0] + m.left, p[1] + m.top); return !!(e && e.closest('.tm')); })()"""))
    page.evaluate("__townApi.open('z_buke_e')")
    check("Z20 会津若松：面を選ぶと、図の中の字・目安・出どころ（国立国会図書館）が出る", "武家地" in page.text_content("#d-name") and "「侍屋舗 黄色・小路 白色」" in page.text_content("#d-text") and page.locator("#d-approx").is_visible()
          and page.get_attribute("#d-src", "href") == "https://dl.ndl.go.jp/pid/1286459")
    page.evaluate("__townApi.close && __townApi.close()")
    z0 = page.evaluate("__townApi.zoom()")
    page.click('#areas button[data-area="kaku"]'); page.wait_for_timeout(600)
    check("Z21 会津若松：「外堀の中の全体」を押すと地図が引き、西の端（日新館の天文台跡）も東の端（田中玄宰屋敷跡の東）も緑の面の上に見える", page.evaluate("__townApi.zoom()") < z0
          and page.evaluate(hit, [37.48942, 139.92425]) == "#7CC796" and page.evaluate(hit, [37.4899, 139.9375]) == "#7CC796" and not page.errors, f"{z0}→{page.evaluate('__townApi.zoom()')} {page.errors[:1]}")
    page.context.close()
    # 彦根：町家と武家地。ずれが大きいことを画面でも言う
    page = open_page(browser, "?town=hikone")
    check("Z22 彦根：橙（町家）と緑（武家地）の面が 1 つずつ出て、青は無い。印の見方に「町家（江戸時代の絵図・大まかな目安）」「武家地（江戸時代の絵図・大まかな目安）」が色の見本つきで並ぶ", page.evaluate(cnt + "('#F29A2E')") == 1 and page.evaluate(cnt + "('#7CC796')") == 1 and page.evaluate(cnt + "('#8FB3E8')") == 0
          and page.text_content('#legend button[data-layer="machi_ezu"]').strip() == "町家（江戸時代の絵図・大まかな目安）" and page.text_content('#legend button[data-layer="buke_ezu"]').strip() == "武家地（江戸時代の絵図・大まかな目安）"
          and page.locator('#legend button[data-layer="machi_ezu"] .sw-machi').count() == 1 and page.locator('#legend button[data-layer="buke_ezu"] .sw-buke').count() == 1 and page.locator('#legend button[data-layer="ashi_ezu"]').count() == 0)
    page.evaluate("__townApi.open('z_machi_e')")
    check("Z23 彦根：町家の面を選ぶと、模式図であること・100m 以上ずれること・目安・出どころ（国立国会図書館）が出る", "町家" in page.text_content("#d-name") and "模式図" in page.text_content("#d-text") and "100m 以上ずれることがあります" in page.text_content("#d-text")
          and page.locator("#d-approx").is_visible() and page.get_attribute("#d-src", "href") == "https://dl.ndl.go.jp/pid/1286380")
    page.evaluate("__townApi.close && __townApi.close()")
    c0 = page.evaluate("__townApi.center()")
    page.click('#areas button[data-area="machi"]'); page.wait_for_timeout(600)
    c1 = page.evaluate("__townApi.center()")
    check("Z24 彦根：「本町・芹橋のあたり」を押すと地図が南西へ動き、足軽組屋敷（善利組）の印が緑の面の上で押せる。エラーなし", c1[0] < c0[0] - 0.002 and c1[1] < c0[1] - 0.001
          and page.evaluate(hit, [35.2690, 136.2478]) == "#7CC796"
          and page.evaluate("""(() => { const p = __townApi.px('y_n13410180776'), m = document.getElementById('map').getBoundingClientRect(); const e = document.elementFromPoint(p[0] + m.left, p[1] + m.top); return !!(e && e.closest('.tm')); })()""") and not page.errors, f"{c0}→{c1} {page.errors[:1]}")
    page.context.close()
    page = open_page(browser, "?town=hikone", viewport=(390, 844))
    check("Z25 スマホ（彦根）：印の見方に 2 つの広がりが並び、範囲のボタンが 2 つ出て、横にはみ出さない", page.locator("#legend .sw-machi, #legend .sw-buke").count() == 2 and page.locator("#areas button").count() == 2
          and page.evaluate("document.documentElement.scrollWidth <= window.innerWidth") and not page.errors)
    page.context.close()
    page = open_page(browser, "?town=matsue", viewport=(390, 844))
    check("Z17 スマホ（松江）：印の見方に 3 つの広がりが並び、範囲のボタンが出て、横にはみ出さない", page.locator("#legend .sw-machi, #legend .sw-buke, #legend .sw-ashi").count() == 3 and page.locator("#areas button").count() == 2
          and page.evaluate("document.documentElement.scrollWidth <= window.innerWidth") and not page.errors)
    page.context.close()


def shiro_checks(browser):
    print("== S 磐音の江戸：範囲（日本橋・江戸城）へ動かす")
    t = IWANE
    pts = [f for f in t["features"] if f["type"] == "point" and in_area(f, "shiro")]
    moats = [f for f in t["features"] if f["layer"] == "moat"]
    check("S0 データ：堀は今も水のあるものだけで、出どころは OpenStreetMap。表神保小路は目安つきで、出どころに切絵図", len(moats) == 11 and all(f["src"]["url"].startswith("https://www.openstreetmap.org/") for f in moats) and next(f for f in t["features"] if f["id"] == "t_jinbo").get("approx") and "目安" in next(f for f in t["features"] if f["id"] == "t_jinbo")["name"] and "dl.ndl.go.jp/pid/1286659" in next(f for f in t["features"] if f["id"] == "t_jinbo")["src"]["url"])
    page = open_page(browser, "?town=iwane")
    page.click('#areas button[data-area="shiro"]')
    c1 = page.evaluate("[__townApi.center(), __townApi.zoom(), __townApi.area()]")
    check("S1 ボタンを押すと日本橋・江戸城へ動く。印は 15（小説は若狭屋の 1）", page.get_attribute('#areas button[data-area="shiro"]', "aria-pressed") == "true" and page.get_attribute('#areas button[data-area="ryogoku"]', "aria-pressed") == "false" and c1[2] == "shiro" and AREA["shiro"][0][1] < c1[0][1] < AREA["shiro"][1][1] and len(pts) == 15 and [f["id"] for f in pts if f["layer"] == "iwane"] == ["i_wakasaya"], f"{c1} {len(pts)}")
    px = page.evaluate("ids => ids.map(i => __townApi.px(i))", [f["id"] for f in pts])
    box = page.evaluate("(() => { const b = document.getElementById('map').getBoundingClientRect(); return [b.width, b.height]; })()")
    out = [f["name"] for f, q in zip(pts, px) if not (0 <= q[0] <= box[0] and 0 <= q[1] <= box[1])]
    near = [(a["name"], b["name"]) for i, (a, pa) in enumerate(zip(pts, px)) for b, pb in list(zip(pts, px))[i + 1:] if abs(pa[0] - pb[0]) < 16 and abs(pa[1] - pb[1]) < 16]
    lg = page.evaluate("(() => { const r = document.getElementById('legendbox').getBoundingClientRect(), b = document.getElementById('bg').getBoundingClientRect(), m = document.getElementById('map').getBoundingClientRect(); return [r.left - m.left, r.bottom - m.top, b.right - m.left, b.bottom - m.top]; })()")
    hid = [f["name"] for f, (x, y) in zip(pts, px) if (x > lg[0] - 12 and y < lg[1] + 12) or (x < lg[2] + 12 and y < lg[3] + 12)]
    check("S2 その範囲の印が全部地図の中にあり、重ならず、部品に隠れない", not out and not near and not hid, f"外 {out} 重なり {near} 隠れ {hid}")
    shown = page.evaluate("__townApi.labelsShown()")
    check("S3 その範囲の印の名前が全部出ている", all(f["id"] in shown for f in pts), str([f["id"] for f in pts if f["id"] not in shown]))
    m = page.evaluate("(() => { const r = document.getElementById('map').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })()")
    tips = [x for x in page.evaluate("[...document.querySelectorAll('#map .leaflet-tooltip.tl')].map(e => { const r = e.getBoundingClientRect(); return [e.textContent, r.left, r.top, r.right, r.bottom]; })") if x[3] > m[0] and x[1] < m[2] and x[4] > m[1] and x[2] < m[3]]
    hit = [(a[0], b[0]) for i, a in enumerate(tips) for b in tips[i + 1:] if a[1] < b[3] - 2 and b[1] < a[3] - 2 and a[2] < b[4] - 2 and b[2] < a[4] - 2]
    pxs = {f["name"].replace("（小説の中の場所・目安）", ""): q for f, q in zip(pts, px)}
    cover = [(t2[0], n) for t2 in tips for n, q in pxs.items() if n != t2[0] and t2[1] + 2 < q[0] + m[0] < t2[3] - 2 and t2[2] + 2 < q[1] + m[1] < t2[4] - 2]
    # 地図の右上には隣の範囲（両国）が入る。印の見方の下を見るのは、この範囲の印の札だけ（両国の札は両国の範囲のテストで見る）
    under = [t2[0] for t2 in tips if t2[0] in pxs and t2[3] > lg[0] + m[0] and t2[2] < lg[1] + m[1]]
    check("S4 名前の札どうしが重ならず、ほかの印を隠さず、この範囲の札が印の見方の下に入らない", not hit and not cover and not under, f"{hit} {cover} {under}")
    n_moat = "[...document.querySelectorAll('#map path.leaflet-interactive')].filter(p => p.getAttribute('fill') === '#4FA3D9').length"
    n0 = page.evaluate(n_moat)
    row = page.locator('#legend button[data-layer="moat"]')
    check("S5 今も水のある堀が 11 面出て、印の見方に「今も水のある堀」の行がある", n0 == 11 and row.count() == 1 and "今も水のある堀" in row.text_content(), str(n0))
    page.evaluate("__townApi.toggle('moat')")
    page.wait_for_timeout(400)
    check("S6 堀の層を消すと堀だけ消え、門や小説の印は残る", page.evaluate(n_moat) == 0 and page.locator("#map .tm-iwane").count() == 14 and page.locator("#map .tm").count() == len([f for f in t["features"] if f["type"] == "point"]))
    page.evaluate("__townApi.toggle('moat')")
    page.evaluate("__townApi.open('i_wakasaya')")
    hide = page.evaluate("""ids => { const m = document.getElementById('map').getBoundingClientRect(), d = document.getElementById('detail').getBoundingClientRect(); return ids.filter(i => { const p = __townApi.px(i); return p[0] + m.left > d.left - 10 && p[0] + m.left < d.right + 10 && p[1] + m.top > d.top - 10; }); }""", ["i_wakasaya"])
    check("S7 若狭屋を選ぶと、名前に「小説の中の場所・目安」、説明に魚河岸と架空。印は説明の箱に隠れない", page.text_content("#d-name") == "若狭屋（小説の中の場所・目安）" and "魚河岸" in page.text_content("#d-text") and "架空の場所で、印は目安です。" in page.text_content("#d-text") and not hide and not page.errors, str(hide))
    page.close()
    page = open_page(browser, "?town=iwane&area=shiro")
    c2 = page.evaluate("[__townApi.center(), __townApi.zoom(), __townApi.area()]")
    check("S8 アドレスに area=shiro を付けると、日本橋・江戸城から開く（ボタンと同じ場所）", c2[2] == "shiro" and abs(c2[0][0] - c1[0][0]) < 0.0006 and abs(c2[0][1] - c1[0][1]) < 0.0006 and c2[1] == c1[1], str(c2))
    page.close()
    page = open_page(browser, "?town=iwane&area=kanda")
    lab = page.evaluate("[...document.querySelectorAll('#map .leaflet-tooltip')].map(e => e.textContent)")
    check("S9 神田の範囲に、表神保小路の線の名前が出る", "表神保小路（目安）" in lab, str(lab)[:200])
    page.close()
    page = open_page(browser, "?town=iwane&area=shiro", viewport=(390, 844))
    check("S10 スマホ：範囲のボタンが 3 つ並んでも横にはみ出さない", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth") and page.locator("#areas button").count() == 3 and not page.errors)
    page.context.close()


def kanda_checks(browser):
    print("== G 磐音の江戸：範囲（神田・駿河台）へ動かす")
    t = IWANE
    pts = [f for f in t["features"] if f["type"] == "point" and in_area(f, "kanda")]
    page = open_page(browser, "?town=iwane")
    btn = page.evaluate("[...document.querySelectorAll('#areas button')].map(b => [b.dataset.area, b.textContent, b.getAttribute('aria-pressed'), b.getBoundingClientRect().height])")
    check("G1 図は 1 つ。説明の下に範囲のボタン（両国・深川／神田・駿河台／日本橋・江戸城）が出て、開いたときは両国・深川が選ばれている", [x[:3] for x in btn] == [["ryogoku", "両国・深川", "true"], ["kanda", "神田・駿河台", "false"], ["shiro", "日本橋・江戸城", "false"]] and all(x[3] >= 36 for x in btn) and page.locator("#towns").is_hidden() and page.evaluate("__townApi.area()") == "ryogoku", str(btn))
    page.click('#areas button[data-area="kanda"]')
    c1 = page.evaluate("[__townApi.center(), __townApi.zoom(), __townApi.area()]")
    check("G2 ボタンを押すと神田へ動き、ボタンの選びが替わる。神田の印は 10（小説 4）", page.get_attribute('#areas button[data-area="kanda"]', "aria-pressed") == "true" and page.get_attribute('#areas button[data-area="ryogoku"]', "aria-pressed") == "false" and c1[2] == "kanda" and AREA["kanda"][0][1] < c1[0][1] < AREA["kanda"][1][1] and len(pts) == 10 and sum(f["layer"] == "iwane" for f in pts) == 4, str(c1))
    px = page.evaluate("ids => ids.map(i => __townApi.px(i))", [f["id"] for f in pts])
    box = page.evaluate("(() => { const b = document.getElementById('map').getBoundingClientRect(); return [b.width, b.height]; })()")
    out = [f["name"] for f, q in zip(pts, px) if not (0 <= q[0] <= box[0] and 0 <= q[1] <= box[1])]
    near = [(a["name"], b["name"]) for i, (a, pa) in enumerate(zip(pts, px)) for b, pb in list(zip(pts, px))[i + 1:] if abs(pa[0] - pb[0]) < 16 and abs(pa[1] - pb[1]) < 16]
    lg = page.evaluate("(() => { const r = document.getElementById('legendbox').getBoundingClientRect(), b = document.getElementById('bg').getBoundingClientRect(), m = document.getElementById('map').getBoundingClientRect(); return [r.left - m.left, r.bottom - m.top, b.right - m.left, b.bottom - m.top]; })()")
    hid = [f["name"] for f, (x, y) in zip(pts, px) if (x > lg[0] - 12 and y < lg[1] + 12) or (x < lg[2] + 12 and y < lg[3] + 12)]
    check("G3 神田へ動かしたとき、その範囲の印が全部地図の中にあり、重ならず、部品に隠れない", not out and not near and not hid, f"外 {out} 重なり {near} 隠れ {hid}")
    shown = page.evaluate("__townApi.labelsShown()")
    check("G4 神田の印の名前が全部出ている", all(f["id"] in shown for f in pts), str([f["id"] for f in pts if f["id"] not in shown]))
    m = page.evaluate("(() => { const r = document.getElementById('map').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })()")
    tips = [x for x in page.evaluate("[...document.querySelectorAll('#map .leaflet-tooltip.tl')].map(e => { const r = e.getBoundingClientRect(); return [e.textContent, r.left, r.top, r.right, r.bottom]; })") if x[3] > m[0] and x[1] < m[2] and x[4] > m[1] and x[2] < m[3]]
    hit = [(a[0], b[0]) for i, a in enumerate(tips) for b in tips[i + 1:] if a[1] < b[3] - 2 and b[1] < a[3] - 2 and a[2] < b[4] - 2 and b[2] < a[4] - 2]
    pxs = {f["name"].replace("（小説の中の場所・目安）", ""): q for f, q in zip(pts, px)}
    cover = [(t2[0], n) for t2 in tips for n, q in pxs.items() if n != t2[0] and t2[1] + 2 < q[0] + m[0] < t2[3] - 2 and t2[2] + 2 < q[1] + m[1] < t2[4] - 2]
    under = [t2[0] for t2 in tips if t2[3] > lg[0] + m[0] and t2[2] < lg[1] + m[1]]
    check("G5 名前の札どうしが重ならず、ほかの印を隠さず、印の見方の下に入らない", not hit and not cover and not under, f"{hit} {cover} {under}")
    page.evaluate("__townApi.open('i_sasaki')")
    hide = page.evaluate("""ids => { const m = document.getElementById('map').getBoundingClientRect(), d = document.getElementById('detail').getBoundingClientRect(); return ids.filter(i => { const p = __townApi.px(i); return p[0] + m.left > d.left - 10 && p[0] + m.left < d.right + 10 && p[1] + m.top > d.top - 10; }); }""", [f["id"] for f in pts if f["layer"] == "iwane"])
    check("G6 佐々木道場を選ぶと、名前に「小説の中の場所・目安」、説明に神保小路と架空、出どころに関連の地図。小説の印は説明の箱に隠れない", page.text_content("#d-name") == "佐々木道場（小説の中の場所・目安）" and "神保小路" in page.text_content("#d-text") and "架空の場所で、印は目安です。" in page.text_content("#d-text") and "関連の江戸の地図" in page.text_content("#d-src") and not hide, str(hide))
    page.click('#areas button[data-area="ryogoku"]')
    c0 = page.evaluate("[__townApi.center(), __townApi.area()]")
    check("G7 両国・深川のボタンで戻れる。説明の箱は閉じる。誤りが出ていない", c0[1] == "ryogoku" and AREA["ryogoku"][0][1] < c0[0][1] < AREA["ryogoku"][1][1] and not page.locator("#detail").is_visible() and not page.errors, str(c0))
    page.close()
    page = open_page(browser, "?town=iwane&area=kanda")
    c2 = page.evaluate("[__townApi.center(), __townApi.zoom(), __townApi.area()]")
    check("G8 アドレスに area=kanda を付けると、神田から開く（ボタンと同じ場所）", c2[2] == "kanda" and abs(c2[0][0] - c1[0][0]) < 0.0006 and abs(c2[0][1] - c1[0][1]) < 0.0006 and c2[1] == c1[1] and page.get_attribute('#areas button[data-area="kanda"]', "aria-pressed") == "true", str(c2))
    page.close()
    page = open_page(browser, "?old_town=iwane_kanda", wait=2500)
    check("G9 前に分けていたアドレス（城下町の図の town=iwane_kanda）は、磐音のページの神田へ送られる（お知らせは出ない）", page.evaluate("[__townApi.town(), __townApi.area()]") == ["iwane", "kanda"] and "iwane/map/" in page.url and not page.locator("#mapmsg").is_visible() and not page.errors, page.url)
    page.close()
    page = open_page(browser, "?town=iwane&area=%3Cb%3Enone")
    check("G10 異常系：無い範囲を頼むと、最初の範囲（両国・深川）を開き、誤りで止まらない", page.evaluate("__townApi.area()") == "ryogoku" and page.locator("#map .tm").count() > 0 and not page.errors)
    page.close()
    page = open_page(browser, "?town=kawagoe")
    check("G11 範囲の無い町（川越）には、範囲のボタンが出ない", not page.locator("#areas").is_visible() and page.evaluate("__townApi.area()") is None)
    page.close()
    page = open_page(browser, "?town=iwane", viewport=(390, 844))
    check("G12 スマホ：範囲のボタンが横にはみ出さず、押すと神田へ動く", page.evaluate("document.documentElement.scrollWidth <= innerWidth") and page.evaluate("__townApi.goArea('kanda')") and page.evaluate("__townApi.area()") == "kanda")
    page.close()


def name_checks(browser):
    print("== A 押さなくても名前が分かる")
    page = open_page(browser, "?town=iwane")
    pts = [f for f in IWANE["features"] if f["type"] == "point"]
    shown = page.evaluate("__townApi.labelsShown()")
    check("A1 磐音の江戸：開いたときから、印の名前が全部出ている（宮戸川・金兵衛長屋・今津屋も）", all(f["id"] in shown for f in pts), str([f["id"] for f in pts if f["id"] not in shown]))
    tips = page.evaluate("[...document.querySelectorAll('#map .leaflet-tooltip.tl')].map(e => { const r = e.getBoundingClientRect(); return [e.textContent, r.left, r.top, r.right, r.bottom]; })")
    names = [t[0] for t in tips]
    check("A2 小説の場所の名前の札は短い名前（「鰻処 宮戸川」）で、断り書きは印の見方と説明に残る", "鰻処 宮戸川" in names and "金兵衛長屋" in names and "今津屋" in names and not any("小説の中の場所" in n for n in names)
          and "架空" in page.text_content('#legend button[data-layer="iwane"]'))
    hit = [(a[0], b[0]) for i, a in enumerate(tips) for b in tips[i + 1:] if a[1] < b[3] - 2 and b[1] < a[3] - 2 and a[2] < b[4] - 2 and b[2] < a[4] - 2 and "六間堀" not in (a[0], b[0])]
    check("A3 印の名前の札どうしが重ならない", not hit, str(hit))
    m = page.evaluate("(() => { const r = document.getElementById('map').getBoundingClientRect(); return [r.left, r.top]; })()")
    px = {f["name"].replace("（小説の中の場所・目安）", ""): page.evaluate("i => __townApi.px(i)", f["id"]) for f in pts}
    cover = [(t[0], n) for t in tips for n, p in px.items() if n != t[0] and t[1] + 2 < p[0] + m[0] < t[3] - 2 and t[2] + 2 < p[1] + m[1] < t[4] - 2]
    check("A4 名前の札が、ほかの印の真ん中を隠さない", not cover, str(cover))
    lg = page.evaluate("(() => { const r = document.getElementById('legendbox').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })()")
    under = [t[0] for t in tips if t[1] < lg[2] and lg[0] < t[3] and t[2] < lg[3] and lg[1] < t[4]]
    check("A5 名前の札が、印の見方の下に入らない", not under, str(under))
    page.context.close()

    page = open_page(browser, "?town=ryogoku")
    page.evaluate("void __townApi.focus('k_tsugaru1', 16)")
    page.wait_for_timeout(500)
    fit = dict(page.evaluate("__townApi.fitShown()"))
    check("A6 両国（縮尺 16）：屋敷の中に名前（御竹蔵・津軽越中守）、広がりの中に「町家」「武家地」が書かれる", fit.get("k_takegura") == "御竹蔵" and fit.get("k_tsugaru1") == "津軽越中守" and "町家" in fit.values() and "武家地" in fit.values(), str(fit)[:200])
    box = page.evaluate("""() => [...document.querySelectorAll('#map .fl')].filter(e => getComputedStyle(e).opacity === '1').map(e => { const r = e.getBoundingClientRect(); const p = document.elementFromPoint((r.left + r.right) / 2, (r.top + r.bottom) / 2); return [e.textContent, getComputedStyle(e).pointerEvents, !!(p && (p.tagName === 'path' || p.closest('.tm, .leaflet-tooltip, #legendbox, #bg, .leaflet-control')))]; })""")
    check("A7 面の名前は押すじゃまをしない（下の面や印が押せる）", box and all(b[1] == "none" and b[2] for b in box), str([b for b in box if not (b[1] == "none" and b[2])][:3]))
    check("A8 読みの確かでない区画は、名前にも「？」が付いたまま", all("？" in v for k, v in fit.items() if k in ("k_makino", "k_kutsuki", "k_uemura")))
    page.evaluate("__townApi.toggle('kirie1852')")
    page.wait_for_timeout(300)
    fit2 = dict(page.evaluate("__townApi.fitShown()"))
    check("A9 区画の層を消すと区画の名前も消え、広がりの名前は残る", not any(k.startswith("k_") for k in fit2) and "武家地" in fit2.values())
    page.evaluate("__townApi.toggle('kirie1852')")
    page.evaluate("__townApi.setZoom(13)")
    page.wait_for_timeout(500)
    check("A10 引いて面が小さくなると、収まらない名前は出さない", not page.evaluate("__townApi.fitShown()") and not page.errors, str(page.errors[:1]))
    page.context.close()


def overlay_checks(browser):
    print("== O 昔の図の出し入れと濃さ")
    vis = "['overlayPane', 'markerPane', 'tooltipPane'].map(n => { const p = document.querySelector('#map .leaflet-' + n.replace('Pane', '-pane')); const c = getComputedStyle(p); return [c.visibility, c.opacity]; })"
    page = open_page(browser, "?town=ryogoku")
    check("O1 はじめは昔の図が出ていて、濃さ 100%。部品は背景の切り替えの右にある", page.evaluate("__townApi.overlay()") == [True, 100] and page.is_checked("#ovl-on") and page.text_content("#ovl-val") == "100%" and page.evaluate(vis) == [["visible", "1"]] * 3
          and page.evaluate("document.getElementById('bg').contains(document.getElementById('ovl'))"))
    page.uncheck("#ovl-on")
    hit = page.evaluate("(() => { const p = __townApi.px('r_ekoin'), m = document.getElementById('map').getBoundingClientRect(); const e = document.elementFromPoint(p[0] + m.left, p[1] + m.top); return !!(e && e.closest('.tm')); })()")
    check("O2 「昔の図を出す」を外すと、線・面・印・名前の札が全部見えなくなり、押せなくなる。背景の地図は残る", page.evaluate(vis) == [["hidden", "1"]] * 3 and not hit and page.locator("#map .leaflet-tile-pane img").count() > 0 and page.is_disabled("#ovl-op"))
    check("O3 消している間、印の見方が薄くなる（層ごとの出し入れの状態は変わらない）", page.evaluate("document.getElementById('legendbox').classList.contains('off')") and page.locator('#legend button[aria-pressed="true"]').count() == len(CLOSEUPS[1]["layers"]))
    page.check("#ovl-on")
    hit = page.evaluate("(() => { const p = __townApi.px('r_ekoin'), m = document.getElementById('map').getBoundingClientRect(); const e = document.elementFromPoint(p[0] + m.left, p[1] + m.top); return !!(e && e.closest('.tm')); })()")
    check("O4 もう一度入れると元どおり出て、押せる", page.evaluate(vis) == [["visible", "1"]] * 3 and hit and not page.is_disabled("#ovl-op"))
    page.fill("#ovl-op", "40")
    check("O5 濃さを 40% にすると、昔の図が薄くなり、数字も 40% になる", page.evaluate(vis) == [["visible", "0.4"]] * 3 and page.text_content("#ovl-val") == "40%" and page.evaluate("__townApi.overlay()") == [True, 40])
    page.evaluate("__townApi.open('k_tsugaru1')")
    check("O6 薄くしても、区画を選んで説明を出せる", page.text_content("#d-name").startswith("津軽越中守の上屋敷"))
    page.uncheck("#ovl-on")
    check("O7 説明を出したまま昔の図を消すと、説明も閉じる", page.locator("#detail").is_hidden())
    page.check("#ovl-on")
    page.click('#bg button[data-bg="photo"]')
    page.wait_for_timeout(400)
    check("O8 背景を今の写真に替えても、濃さ 40% のまま", page.evaluate("__townApi.overlay()") == [True, 40] and page.evaluate(vis) == [["visible", "0.4"]] * 3)
    page.evaluate("__townApi.toggle('kirie1852')")
    page.wait_for_timeout(400)
    check("O9 層ごとの出し入れ（印の見方）も今までどおり使える", page.evaluate("[...document.querySelectorAll('#map path.leaflet-interactive')].filter(p => p.getAttribute('fill') === '#B79BE0').length") == 0 and page.locator("#map .tm").count() == 12)
    check("O10 決まりの外の値（0・300・字・負の数）を入れても 10〜100% に収まり（数でなければ 100%）、誤りが出ない", [page.evaluate("v => { __townApi.setOverlay(true, v); return __townApi.overlay()[1]; }", v) for v in (0, 300, "abc", -5)] == [10, 100, 100, 10] and not page.errors, str(page.errors[:1]))
    page.context.close()
    page = open_page(browser, "?town=ryogoku", viewport=(390, 844))
    page.uncheck("#ovl-on")
    check("O11 スマホ：部品が折り返して収まり、横にはみ出さず、消せる", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth") and page.evaluate("(() => { const r = document.getElementById('ovl').getBoundingClientRect(); return r.left >= 0 && r.right <= window.innerWidth; })()") and page.evaluate("getComputedStyle(document.querySelector('#map .leaflet-marker-pane')).visibility") == "hidden")
    page.context.close()


def jpeg_size(path):
    """jpg の幅と高さ（SOF の印を読む。Pillow を入れずに済ませる）"""
    b = Path(path).read_bytes()
    i = 2
    while i < len(b):
        if b[i] != 0xFF:
            raise ValueError("jpg でない")
        m, n = b[i + 1], int.from_bytes(b[i + 2:i + 4], "big")
        if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(b[i + 7:i + 9], "big"), int.from_bytes(b[i + 5:i + 7], "big")
        i += 2 + n
    raise ValueError("大きさが読めない")


def sky_data_checks():
    print("== Y 空からの想像図：データと道具")
    k = IWANE["sky"][0]
    check("Y-D1 想像図があるのは磐音の江戸だけで、城下町の図のデータ（history/town/towns.js）には入らない", [t["id"] for t in SRC["towns"] if t.get("sky")] == ["iwane"] and '"sky"' not in (ROOT / "history" / "town" / "towns.js").read_text(encoding="utf-8") and '"sky"' in (ROOT / "iwane" / "towns.js").read_text(encoding="utf-8"))
    img = ROOT / "iwane" / k["image"]
    w, h = jpeg_size(img)
    (s_, w_), (n_, e_) = k["bounds"]
    my = lambda lat: math.asinh(math.tan(math.radians(lat)))
    want = (my(n_) - my(s_)) / math.radians(e_ - w_)
    check("Y-D2 絵は jpg で 2MB より小さく、縦横の比が範囲（地図の上の形）と 1% より合う", img.suffix == ".jpg" and img.stat().st_size < 2_000_000 and abs(h / w - want) / want < 0.01, f"{w}×{h} {img.stat().st_size} バイト・比 {h / w:.4f} / {want:.4f}")
    src = json.loads((ROOT / "tools" / "sky_images.json").read_text(encoding="utf-8"))[k["id"]]
    check("Y-D3 出どころの控えに、作った日・モデル・材料・指示の文・絵のファイルがあり、絵を置く範囲がデータと同じ。材料に測量図の出どころ（農研機構）がある", all(src.get(x) for x in ("made", "model", "inputs", "prompt", "files")) and src["image_bounds"] == k["bounds"] and src["files"] == ["iwane/" + k["image"]]
          and any("農研機構" in i["from"] for i in src["inputs"]) and "農研機構農業環境研究部門" in k["credit"] and any("habs.rad.naro.go.jp" in x["url"] for x in IWANE["sources"]))
    check("Y-D4 断り書きと「この図について」に、想像図であること・写真でないこと・建物は作り物であることが書いてある", "想像図" in k["note"] and "実際のものではありません" in k["note"] and "AI" in k["note"] and any("写真ではありません" in a and "作り物" in a and "根拠がありません" in a for a in IWANE["about"]))

    def bad(change):
        d = copy.deepcopy(SRC)
        t = next(x for x in d["towns"] if x["id"] == "iwane")
        change(t)
        try:
            bt.check(d)
        except SystemExit as e:
            return str(e)
        return None
    cases = {
        "断り書きから「想像図」を消す": lambda t: t["sky"][0].update(note="きれいな絵です。実際のものではありません。"),
        "断り書きから「実際のものではありません」を消す": lambda t: t["sky"][0].update(note="空からの想像図です。"),
        "「この図について」の説明を消す": lambda t: t.update(about=[a for a in t["about"] if "想像図" not in a]),
        "範囲を町の外にする": lambda t: t["sky"][0].update(bounds=[[36.5, 139.78], [36.6, 139.80]]),
        "範囲の南北を逆にする": lambda t: t["sky"][0].update(bounds=[[35.6975, 139.785], [35.683, 139.803]]),
        "無い絵を書く": lambda t: t["sky"][0].update(image="images/none.jpg"),
        "フォルダの外の絵を書く": lambda t: t["sky"][0].update(image="../history/top.jpg"),
        "無い層を引っこめる": lambda t: t["sky"][0].update(hide=["nothing"]),
        "無い範囲を書く": lambda t: t["sky"][0].update(area="nowhere"),
        "材料と作り方（credit）を消す": lambda t: t["sky"][0].pop("credit"),
        "絵を置く範囲を控えと違える": lambda t: t["sky"][0].update(bounds=[[35.677, 139.751], [35.7018, 139.8065]]),
        "出どころの控えに無い id にする": lambda t: t["sky"][0].update(id="other_sky"),
    }
    got = {n: bad(c) for n, c in cases.items()}
    check("Y-D5 こわしたデータ（" + "・".join(cases) + "）で道具が止まる", all(got.values()), str([n for n, v in got.items() if not v]))
    check("Y-D6 こわしていないデータは通る", bad(lambda t: None) is None)


def sky_checks(browser):
    print("== Y 空からの想像図（磐音の江戸）")
    k = IWANE["sky"][0]
    img_state = "(() => { const i = document.querySelector('#map img.skyimg'); if (!i) return null; const r = i.getBoundingClientRect(), m = document.getElementById('map').getBoundingClientRect(); return { w: i.naturalWidth, h: i.naturalHeight, op: getComputedStyle(i).opacity, box: [r.left - m.left, r.top - m.top, r.right - m.left, r.bottom - m.top], z: getComputedStyle(i.closest('.leaflet-pane')).zIndex, pe: getComputedStyle(i.closest('.leaflet-pane')).pointerEvents }; })()"
    pressed = "(() => { const o = {}; document.querySelectorAll('#legend button').forEach(b => { o[b.dataset.layer] = b.getAttribute('aria-pressed') === 'true'; }); return o; })()"
    page = open_page(browser, "?town=iwane")
    got = []
    page.on("request", lambda r: got.append(r.url) if k["image"].split("/")[-1] in r.url else None)
    check("Y1 はじめは想像図が出ていない：ボタンは背景の切り替えの並びにあって押されていない・断り書きと濃さは隠れている・絵はまだ読み込まない", page.evaluate("__townApi.sky()") == [False, 100, False] and page.get_attribute("#sky-on", "aria-pressed") == "false" and page.text_content("#sky-on") == "空からの想像図"
          and page.evaluate("document.getElementById('bg').contains(document.getElementById('sky'))") and page.locator("#skynote").is_hidden() and page.locator("#sky-opl").is_hidden() and page.evaluate(img_state) is None and not got)
    before = page.evaluate(pressed)
    page.click("#sky-on")
    page.wait_for_function("__townApi.sky()[2]", timeout=20000)
    page.wait_for_timeout(500)
    st = page.evaluate(img_state)
    want = page.evaluate("b => [__townApi.llPx([b[1][0], b[0][1]]), __townApi.llPx([b[0][0], b[1][1]])].flat()", k["bounds"])
    check("Y2 押すと絵が出る：本物の大きさ（3072×1715）で読めていて、地図の上の場所が範囲の四すみと 2px より合う", st and [st["w"], st["h"]] == [3072, 1715] and all(abs(a - b) < 2 for a, b in zip(st["box"], want)) and len(got) == 1, f"{st} / {want}")
    note = page.text_content("#skynote")
    check("Y3 出している間、断り書き（想像図・AI で描いた絵・実際のものではない）が地図の上に出たままになり、ボタンは押された形・濃さの部品が出る", page.locator("#skynote").is_visible() and note == k["note"] and "想像図" in note and "AI" in note and "実際のものではありません" in note
          and page.get_attribute("#sky-on", "aria-pressed") == "true" and page.locator("#sky-opl").is_visible())
    vis = page.evaluate("__townApi.visible()")
    now = page.evaluate(pressed)
    check("Y4 絵にかぶる面（町家・武家地・切絵図の屋敷・今も水のある堀）は引っこみ、印の見方のボタンも外れた形になる。小説の印・橋・埋められた堀の線の層は出たまま", all(not vis[i] and not now[i] for i in k["hide"]) and all(vis[i] and now[i] for i in vis if i not in k["hide"]), f"{vis}")
    check("Y5 絵は背景の上・面や印の下に重なり、押す邪魔をしない（絵の上の小説の印を押して説明が出る）", st["z"] == "250" and st["pe"] == "none"
          and page.evaluate("(() => { const p = __townApi.px('i_kinbei'), m = document.getElementById('map').getBoundingClientRect(); const e = document.elementFromPoint(p[0] + m.left, p[1] + m.top); return !!(e && e.closest('.tm')); })()")
          and page.evaluate("__townApi.open('i_kinbei')") and page.text_content("#d-name").startswith("金兵衛長屋"))
    page.evaluate("document.getElementById('d-close').click()")
    rects = page.evaluate("(() => { const m = document.getElementById('map').getBoundingClientRect(); const r = id => { const b = document.getElementById(id).getBoundingClientRect(); return [b.left - m.left, b.top - m.top, b.right - m.left, b.bottom - m.top]; }; return [r('skynote'), r('bg'), r('legendbox'), [0, 0, m.width, m.height]]; })()")
    nt, bgr, lg, mp = rects
    cut = lambda a, b: a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
    inview = [f for f in IWANE["features"] if f["type"] == "point"]
    under = [f["name"] for f, q in zip(inview, page.evaluate("ids => ids.map(i => __townApi.px(i))", [f["id"] for f in inview])) if nt[0] - 10 < q[0] < nt[2] + 10 and nt[1] - 10 < q[1] < nt[3] + 10]
    check("Y6 断り書きは地図の中に収まり、背景の切り替え・印の見方と重ならず、印を隠さない。濃さの部品を足した背景の切り替えも、印の見方の下にもぐらない", nt[0] >= 0 and nt[2] <= mp[2] and nt[3] <= mp[3] and not cut(nt, bgr) and not cut(nt, lg) and not cut(bgr, lg) and not under, f"{rects} 隠れ {under}")
    bar = page.evaluate("ids => { const m = document.getElementById('map').getBoundingClientRect(), b = document.getElementById('bg').getBoundingClientRect(); return ids.filter(i => { const p = __townApi.px(i); return p[0] + m.left < b.right + 10 && p[1] + m.top < b.bottom + 10; }); }", [f["id"] for f in inview if in_area(f, "ryogoku")])
    check("Y6b 想像図を出して部品が 2 段になっても、両国・深川の印は背景の切り替えの下に隠れない", not bar, str(bar))
    page.fill("#sky-op", "50")
    check("Y7 絵の濃さを 50% にすると絵が薄くなり、数字も 50% になる。印や面の濃さ（昔の図の濃さ）は変わらない", page.evaluate(img_state)["op"] == "0.5" and page.text_content("#sky-val") == "50%" and page.evaluate("__townApi.sky()")[:2] == [True, 50] and page.evaluate("__townApi.overlay()") == [True, 100])
    check("Y8 決まりの外の濃さ（0・300・字・負の数）を入れても 30〜100% に収まり（数でなければ 100%）、誤りが出ない", [page.evaluate("v => { __townApi.setSky(true, v); return __townApi.sky()[1]; }", v) for v in (0, 300, "abc", -5)] == [30, 100, 100, 30] and not page.errors, str(page.errors[:1]))
    page.uncheck("#ovl-on")
    check("Y9 「昔の図を出す」を外しても絵は残る（絵だけを見られる）。断り書きも残る", page.evaluate(img_state) is not None and page.locator("#skynote").is_visible() and page.evaluate("getComputedStyle(document.querySelector('#map .leaflet-marker-pane')).visibility") == "hidden")
    page.check("#ovl-on")
    page.click('#bg button[data-bg="photo"]')
    page.wait_for_timeout(300)
    check("Y10 背景を今の写真に替えても絵は出たまま", page.evaluate("__townApi.sky()[0]") and page.evaluate(img_state) is not None and page.evaluate("__townApi.bg()") == "photo")
    page.evaluate("__townApi.setSky(true); __townApi.setSky(true)")
    page.click("#sky-on")
    page.wait_for_timeout(400)
    check("Y11 開いたまま何度呼ばれても、消すと元どおり：絵と断り書きが消え、引っこめた面が戻り、ボタンも戻る", page.evaluate(img_state) is None and page.locator("#skynote").is_hidden() and page.locator("#sky-opl").is_hidden() and page.get_attribute("#sky-on", "aria-pressed") == "false"
          and page.evaluate(pressed) == before and all(page.evaluate("__townApi.visible()").values()))
    page.evaluate("__townApi.toggle('machi1852')")
    page.click("#sky-on")
    page.click("#sky-on")
    page.wait_for_timeout(300)
    v2 = page.evaluate("__townApi.visible()")
    check("Y12 自分で消しておいた層（町家）は、想像図を出して消しても勝手に戻らない。ほかは戻る", not v2["machi1852"] and all(v for i, v in v2.items() if i != "machi1852"), str(v2))
    page.evaluate("__townApi.toggle('machi1852')")
    page.click("#sky-on")
    for aid in ("kanda", "shiro", "ryogoku"):
        page.click(f'#areas button[data-area="{aid}"]')
        page.wait_for_timeout(400)
        st = page.evaluate(img_state)
        box = page.evaluate("(() => { const m = document.getElementById('map').getBoundingClientRect(); return [m.width, m.height]; })()")
        seen = st and max(0, min(st["box"][2], box[0]) - max(st["box"][0], 0)) * max(0, min(st["box"][3], box[1]) - max(st["box"][1], 0)) / (box[0] * box[1])
        check(f"Y13 出したまま範囲（{aid}）へ動いても、想像図は出たままで、その範囲の画面の 4 割より多くを絵が覆う（付録の地図に無い北と東のはしは絵が無い）。断り書きも出たまま", page.evaluate("__townApi.sky()[0]") and page.locator("#skynote").is_visible() and page.evaluate("__townApi.area()") == aid and seen and seen > 0.4, f"{seen}")
    page.click('#areas button[data-area="kanda"]')
    page.click("#sky-on")
    page.wait_for_timeout(300)
    check("Y14 別の範囲（神田・駿河台）で消すと、引っこめた面がそこでも戻る", page.evaluate("__townApi.sky()[0]") is False and all(page.evaluate("__townApi.visible()").values()))
    c1 = page.evaluate("__townApi.center()")
    page.click("#sky-on")
    page.wait_for_timeout(300)
    check("Y15 絵が画面に見えているときは、出し入れしても地図を動かさない（どの範囲でも）", page.evaluate("__townApi.center()") == c1 and page.evaluate("__townApi.sky()[0]") and not page.errors, str(page.errors[:1]))
    page.context.close()

    page = open_page(browser, "?town=iwane&sky=1")
    page.wait_for_function("__townApi.sky()[2]", timeout=20000)
    check("Y16 アドレスに sky=1 を付けて開くと、はじめから想像図が出て、断り書きも出る", page.evaluate("__townApi.sky()[0]") and page.locator("#skynote").is_visible() and page.evaluate(img_state) is not None and not page.errors, str(page.errors[:1]))
    page.context.close()

    for q in ("?town=ryogoku", "?town=matsue", "?town=ryogoku&sky=1"):
        page = open_page(browser, q)
        check(f"Y17 城下町の図（{q}）には想像図のボタンも断り書きも無く、呼んでも何も起きない", page.locator("#sky-on").count() == 0 and page.locator("#skynote").count() == 0 and page.evaluate("__townApi.setSky(true)") is False and page.evaluate("document.querySelector('#map img.skyimg')") is None and not page.errors, str(page.errors[:1]))
        page.context.close()

    print("== Y 異常系")
    page = open_page(browser, "?town=iwane")
    before = page.evaluate(pressed)
    page.evaluate("window.HISTORY_TOWNS[0].sky[0].image = 'images/none.jpg'")
    page.click("#sky-on")
    page.wait_for_timeout(1500)
    check("Y-E1 絵を読めないとき：お知らせが出て、想像図は消えた形に戻り、断り書きは出ず、引っこめた面も戻る。画面は動き続ける", page.locator("#mapmsg").is_visible() and "想像図の絵を読み込めませんでした" in page.text_content("#mapmsg") and page.evaluate("__townApi.sky()[0]") is False
          and page.locator("#skynote").is_hidden() and page.get_attribute("#sky-on", "aria-pressed") == "false" and page.evaluate(pressed) == before and page.evaluate("__townApi.open('i_kinbei')"))
    page.evaluate("window.HISTORY_TOWNS[0].sky[0].image = %s" % json.dumps(k["image"]))
    page.context.close()
    page = open_page(browser, "?town=iwane")
    page.evaluate("window.HISTORY_TOWNS[0].sky[0].image = 'images/none.jpg'")
    page.click("#sky-on")
    page.wait_for_timeout(1200)
    page.click("#sky-on")
    page.wait_for_timeout(1200)
    check("Y-E2 読めないまま何度押しても、面が消えたままにならず、誤りで止まらない", all(page.evaluate("__townApi.visible()").values()) and page.evaluate("__townApi.sky()[0]") is False and not page.errors, str(page.errors[:1]))
    page.context.close()

    page = open_page(browser, "?town=iwane", viewport=(390, 844))
    page.click("#sky-on")
    page.wait_for_function("__townApi.sky()[2]", timeout=20000)
    page.wait_for_timeout(400)
    r = page.evaluate("(() => { const m = document.getElementById('map').getBoundingClientRect(); const f = id => { const b = document.getElementById(id).getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom]; }; return [f('skynote'), f('bg'), f('sky'), [m.left, m.top, m.right, m.bottom], window.innerWidth, document.documentElement.scrollWidth]; })()")
    check("Y-M1 スマホ：ボタンと濃さが折り返して収まり、断り書きは背景の切り替えの下に出て重ならず、横にはみ出さない", r[5] <= r[4] and r[2][0] >= 0 and r[2][2] <= r[4] and r[0][0] >= 0 and r[0][2] <= r[4] and r[0][1] >= r[1][3] and r[0][3] <= r[3][3] and page.locator("#skynote").is_visible(), str(r))
    page.context.close()

def abnormal_checks(browser):
    print("== E 異常系")
    page = open_page(browser, "?town=nai")
    check("E1 無い町を頼むと、お知らせを出して川越を開く", page.locator("#mapmsg").is_visible() and "まだありません" in page.text_content("#mapmsg") and page.evaluate("__townApi.town()") == "kawagoe")
    page.context.close()

    page = open_page(browser, init="Object.defineProperty(window, 'HISTORY_TOWNS', { get() { return undefined; }, set() {} });")
    check("E2 データが読めないとき、お知らせが出る（誤りで止まらない）", page.locator("#mapmsg").is_visible() and "読み込めません" in page.text_content("#mapmsg") and not page.errors, "; ".join(page.errors[:2]))
    page.context.close()

    page = open_page(browser, routes=[(re.compile(r"cdnjs\.cloudflare\.com/.*leaflet.*\.js"), lambda r: r.abort())])
    check("E3 地図の部品が読めないとき、お知らせが出て、説明は読める", page.locator("#mapmsg").is_visible() and "地図の部品" in page.text_content("#mapmsg")
          and page.text_content("#title") == KAWAGOE["title"] and page.locator("#legend button").count() == NLAYERS and not page.errors, "; ".join(page.errors[:2]))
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
        page.click('#bg button[data-bg="photo"]')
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
    # 2026-12-28 オーナー：歴史のトップから入れるようにする。磐音のトップからは史実の両国の図へ行ける
    # 磐音の地図は、城下町の図の部品（town.css・town.js）を読むので名前が挙がる
    check("R2 リンクしているのは、歴史のトップと磐音のトップだけ（ImmersaMap のトップ・サイトマップには無い）", sorted(linked) == ["history/index.html", "iwane/index.html", "iwane/map/index.html"]
          and 'href="../../history/town/town.css"' in (ROOT / "iwane" / "map" / "index.html").read_text(encoding="utf-8") and not re.search(r'<a [^>]*href="[^"]*town/', (ROOT / "iwane" / "map" / "index.html").read_text(encoding="utf-8")), ", ".join(linked))
    html = (ROOT / "history" / "town" / "index.html").read_text(encoding="utf-8")
    check("R3 使うファイルがある（towns.js・town.js・town.css・favicon）", all((ROOT / "history" / "town" / n).exists() for n in ("towns.js", "town.js", "town.css")) and (ROOT / "favicon.png").exists()
          and 'href="../../favicon.png"' in html and 'id="tohistory" href="../"' in html and 'name="robots" content="noindex"' in html)
    cfg = (ROOT / "_config.yml").read_text(encoding="utf-8")
    check("R4 配信から外していない（_config.yml の exclude に無い）", "history/town" not in cfg)


def split_checks(browser):
    """磐音の江戸を城下町の図から外して専用のトップを作った・歴史のトップに城下町の入口（2026-12-28）"""
    print("== X 磐音の江戸のページ分け・歴史のトップの入口")
    built = (ROOT / "history" / "town" / "towns.js").read_text(encoding="utf-8")
    iw = (ROOT / "iwane" / "towns.js").read_text(encoding="utf-8")
    check("X1 城下町の図のデータに磐音の江戸が無く、磐音のデータは磐音の江戸だけ", '"id":"iwane"' not in built and "居眠り磐音" not in built and iw.count('"areas":') == 1 and '"id":"iwane"' in iw and '"id":"kawagoe"' not in iw)
    sm = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    top = (ROOT / "iwane" / "index.html").read_text(encoding="utf-8")
    mp = (ROOT / "iwane" / "map" / "index.html").read_text(encoding="utf-8")
    check("X2 磐音のトップと地図は検索に出さない（noindex・サイトマップに無い）。配信からは外していない", all('name="robots" content="noindex"' in h for h in (top, mp)) and "iwane" not in sm and "iwane" not in (ROOT / "_config.yml").read_text(encoding="utf-8"))
    others = [p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*.html") if not {"docs", "tools", ".venv", "node_modules", "_site", ".claude", "iwane"} & set(p.relative_to(ROOT).parts)
              and re.search(r'href="[^"]*iwane/', p.read_text(encoding="utf-8", errors="ignore"))]
    check("X3 磐音のページへは、ほかのページからリンクしていない", not others, str(others))
    check("X4 磐音のトップに、非公式・架空・絵は写していないの断り書きがある", all(w in top for w in ("作者・出版社とは関係のない", "実在したものではありません", "絵は写していません", "目安")))
    check("X5 背景の絵の出どころが記録され（CC0）、ファイルがある", all((ROOT / f).exists() and v["license"].startswith("cc0") for v in json.loads((ROOT / "tools" / "top_images.json").read_text(encoding="utf-8")).values() for f in v["files"]))

    def plain(url, viewport=(1280, 800)):
        ctx = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]}, service_workers="block")
        page = ctx.new_page()
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.route(TILES, lambda r: r.fulfill(status=200, body=BLANK_TILE, content_type="image/png"))
        page.goto(url, wait_until="load")
        page.wait_for_timeout(800)
        return page

    page = plain(IWANE_TOP)
    cards = page.evaluate("[...document.querySelectorAll('#top-areas a')].map(a => [a.getAttribute('href'), a.querySelector('b').textContent])")
    fic = [f["name"].split("（")[0] for f in IWANE["features"] if f["layer"] == "iwane"]
    check("X6 磐音のトップ：範囲のカードがデータの範囲と同じで、小説の場所の名前と数がデータと合う", cards == [["map/?area=" + a["id"], a["name"]] for a in IWANE["areas"]]
          and page.text_content("#top-fiction") == "・".join(fic) and page.text_content('[data-count="fiction"]') == str(len(fic)) and page.text_content('[data-count="areas"]') == str(len(IWANE["areas"])) and not page.errors, str(cards))
    page.wait_for_timeout(1200 if SHOTS else 0)
    shot(page, "46_iwane_top", full_page=True)
    img = page.evaluate("(() => { const i = document.querySelector('.photo img'); return [i.complete, i.naturalWidth]; })()")
    check("X7 磐音のトップ：背景の絵が出て、「地図をひらく」が 2 つとも地図へ向く", img[0] and img[1] > 500 and page.get_attribute("#open-map", "href") == "map/" and page.get_attribute("header .cta", "href") == "map/", str(img))
    if LIVE:
        page.click('#top-areas a[href="map/?area=kanda"]')
    else:
        page.goto(IWANE_URL + "?area=kanda", wait_until="load")  # file:// では map/ がフォルダの一覧になるので、同じ行き先を直に開く
    page.wait_for_timeout(1500)
    check("X8 範囲のカードの行き先で、磐音の地図がその範囲で開く", page.evaluate("[__townApi.town(), __townApi.area()]") == ["iwane", "kanda"] and page.get_attribute("#tohistory", "href") == "../" and not page.errors, str(page.errors))
    page.context.close()
    page = plain(IWANE_TOP, viewport=(390, 844))
    check("X9 スマホ：磐音のトップが横にはみ出さず、ボタンが押せる大きさ", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth") and page.evaluate("document.getElementById('open-map').getBoundingClientRect().height") >= 44 and not page.errors)
    page.context.close()

    page = open_page(browser, "?old_town=iwane&area=shiro", wait=2500)
    check("X10 城下町の図の前のアドレス（town=iwane&area=shiro）は、磐音のページの同じ範囲へ送られる", "iwane/map/" in page.url and page.evaluate("[__townApi.town(), __townApi.area()]") == ["iwane", "shiro"] and not page.locator("#mapmsg").is_visible() and not page.errors, page.url)
    page.context.close()
    page = open_page(browser, "?town=kawagoe")
    check("X11 城下町の図：切り替え・印の見方・説明のどこにも磐音が出ない。見出しから歴史のトップへ戻れる", "磐音" not in page.text_content("#card") + page.text_content("#legend") and page.get_attribute("#tohistory", "href") == "../" and page.title().endswith("｜城下町の図（試作）"))
    page.context.close()

    page = plain(HISTORY_TOP)
    chips = page.evaluate("[...document.querySelectorAll('#top-towns a')].map(a => [a.getAttribute('href'), a.textContent])")
    check("X12 歴史のトップ：城下町の図の入口が、図にある町と同じ並びで出る（磐音は無い）", chips == [["town/?town=" + t["id"], t["name"]] for t in SHOWN] and page.locator("#top-towns-box").is_visible() and not page.errors, str(chips[:3]))
    page.wait_for_timeout(1200 if SHOTS else 0)
    page.evaluate("document.getElementById('top-towns-box').scrollIntoView({ block: 'center' })")
    shot(page, "47_history_top_towns")
    if LIVE:
        page.click('#top-towns a[href="town/?town=matsue"]')
        page.wait_for_timeout(2000)
        check("X13 歴史のトップの町を押すと、その町の図が開く", page.evaluate("__townApi.town()") == "matsue" and not page.errors)
    page.context.close()
    page = plain(HISTORY_TOP, viewport=(390, 844))
    check("X14 スマホ：歴史のトップが横にはみ出さず、町の入口が押せる大きさ", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth") and page.evaluate("Math.min(...[...document.querySelectorAll('#top-towns a')].map(b => b.getBoundingClientRect().height))") >= 32 and not page.errors)
    page.context.close()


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
    page.click('#bg button[data-bg="photo"]')
    page.wait_for_timeout(4000)
    shot(page, "04_photo_zoom17")
    page.evaluate("void __townApi.focus('fudanotsuji', 16)")
    page.wait_for_timeout(4000)
    shot(page, "05_photo")
    page.evaluate("void __townApi.focus('lot_e06', 19)")
    page.click('#bg button[data-bg="now"]')
    page.wait_for_timeout(4000)
    page.evaluate("__townApi.open('lot_w05')")
    shot(page, "07_lots")
    page.click("#d-close")
    page.evaluate("void __townApi.focus('bk_e5', 18)")
    page.wait_for_timeout(4000)
    page.evaluate("__townApi.open('bk_e7')")
    shot(page, "08_samurai1694")
    page.click("#d-close")
    page.evaluate("void __townApi.focus('zone_s', 16)")
    page.wait_for_timeout(4000)
    page.evaluate("__townApi.open('zone_s')")
    shot(page, "10_buke_zone")
    page.evaluate("void __townApi.focus('zone_n', 17)")
    page.wait_for_timeout(4000)
    page.evaluate("__townApi.open('zone_n')")
    shot(page, "11_buke_zone_north")
    page.context.close()
    page = open_page(browser, "?town=edo", real_tiles=True)
    shot(page, "12_edo_top")
    page.evaluate("void __townApi.focus('g_ote', 16)")
    page.wait_for_timeout(4000)
    page.evaluate("__townApi.open('g_tenshu')")
    shot(page, "13_edo_castle")
    page.click("#d-close")
    page.evaluate("void __townApi.focus('t_nihonbashi', 16)")
    page.wait_for_timeout(4000)
    page.evaluate("__townApi.open('t_nihonbashi')")
    shot(page, "14_edo_nihonbashi")
    page.context.close()
    for t in CASTLES + CLOSEUPS:
        page = open_page(browser, "?town=" + t["id"], real_tiles=True)
        shot(page, ("21_" if t in CLOSEUPS else "20_") + t["id"])
        page.context.close()
    page = open_page(browser, "?town=iwane", real_tiles=True)
    shot(page, "23_iwane")
    page.evaluate("__townApi.open('i_miyatogawa')")
    page.wait_for_timeout(800)
    shot(page, "24_iwane_open")
    page.context.close()
    page = open_page(browser, "?town=iwane&area=kanda", real_tiles=True)
    shot(page, "32_iwane_kanda")
    page.evaluate("__townApi.open('i_sasaki')")
    page.wait_for_timeout(800)
    shot(page, "33_iwane_kanda_open")
    page.context.close()
    page = open_page(browser, "?town=iwane&area=shiro", real_tiles=True)
    shot(page, "34_iwane_shiro")
    page.evaluate("__townApi.open('i_wakasaya')")
    page.wait_for_timeout(800)
    shot(page, "35_iwane_shiro_open")
    page.context.close()
    for fid, name in (("b_nihonbashi", "36_iwane_zones_nihonbashi"), ("i_imazuya", "37_iwane_zones_hamacho"), ("p_kitamachi", "38_iwane_zones_daimyo")):
        # 足した面を拡大して、道で区切られた区画が今の道・堀とどのくらい合うかを見る
        page = open_page(browser, "?town=iwane&area=shiro", real_tiles=True)
        page.evaluate(f"void __townApi.focus('{fid}', 16)")
        page.wait_for_timeout(4000)
        shot(page, name)
        page.context.close()
    for area, name in (("shiro", "39_matsue_zones"), ("shirakata", "40_matsue_zones_shirakata")):
        # 松江：絵図から描き直した区画が、今の道・堀とどのくらい合うかを見る
        page = open_page(browser, "?town=matsue", real_tiles=True)
        page.click(f'#areas button[data-area="{area}"]')
        page.wait_for_timeout(4000)
        shot(page, name)
        page.context.close()
    for area, name in (("shiro", "42_aizu_zones"), ("kaku", "43_aizu_zones_all")):
        # 会津若松：絵図から描き直した区画が、今の道・堀とどのくらい合うかを見る
        page = open_page(browser, "?town=aizu", real_tiles=True)
        page.click(f'#areas button[data-area="{area}"]')
        page.wait_for_timeout(4000)
        shot(page, name)
        page.context.close()
    for area, name in (("shiro", "44_hikone_zones"), ("machi", "45_hikone_zones_all")):
        # 彦根：模式図から描き直した区画が、今の道・堀とどのくらい合うかを見る
        page = open_page(browser, "?town=hikone", real_tiles=True)
        page.click(f'#areas button[data-area="{area}"]')
        page.wait_for_timeout(4000)
        shot(page, name)
        page.context.close()
    # 空からの想像図：出したところ（全体）・寄ったところ・スマホ
    page = open_page(browser, "?town=iwane&sky=1", real_tiles=True)
    page.wait_for_function("__townApi.sky()[2]", timeout=30000)
    page.wait_for_timeout(1500)
    shot(page, "49_iwane_sky")
    page.evaluate("void __townApi.focus('i_kinbei', 16)")
    page.wait_for_timeout(4000)
    shot(page, "50_iwane_sky_zoom")
    page.click('#areas button[data-area="shiro"]')
    page.wait_for_timeout(4000)
    shot(page, "53_iwane_sky_shiro")
    page.click('#areas button[data-area="kanda"]')
    page.wait_for_timeout(4000)
    shot(page, "54_iwane_sky_kanda")
    page.context.close()
    page = open_page(browser, "?town=iwane&sky=1", real_tiles=True, viewport=(390, 844))
    page.wait_for_function("__townApi.sky()[2]", timeout=30000)
    page.wait_for_timeout(1500)
    shot(page, "51_iwane_sky_mobile")
    page.context.close()
    page = open_page(browser, "?town=matsue", real_tiles=True)
    page.evaluate("__townApi.open('z_ashi_e')")
    page.wait_for_timeout(2500)
    shot(page, "41_matsue_zone_open")
    page.context.close()
    page = open_page(browser, "?town=ryogoku", real_tiles=True)
    page.evaluate("__townApi.setZoom(16)")
    page.evaluate("__townApi.open('k_tsugaru1')")
    page.wait_for_timeout(1500)
    shot(page, "22_ryogoku_kirie")
    page.context.close()
    page = open_page(browser, "?town=edo", real_tiles=True, viewport=(390, 844))
    shot(page, "15_edo_mobile")
    page.context.close()
    page = open_page(browser, real_tiles=True, viewport=(390, 844))
    page.evaluate("void __townApi.focus('lot_e06', 18)")
    page.wait_for_timeout(4000)
    page.evaluate("__townApi.open('lot_e11')")
    shot(page, "09_mobile_lots")
    page.context.close()


def main():
    if not LIVE:
        data_checks()
        sky_data_checks()
        release_checks()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page_checks(browser)
        edo_checks(browser)
        castle_checks(browser)
        closeup_checks(browser)
        kirie_checks(browser)
        iwane_checks(browser)
        kanda_checks(browser)
        shiro_checks(browser)
        overlay_checks(browser)
        sky_checks(browser)
        zone_checks(browser)
        name_checks(browser)
        abnormal_checks(browser)
        mobile_checks(browser)
        split_checks(browser)
        shots(browser)
        browser.close()
    bad = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(bad)}/{len(results)} PASS")
    if bad:
        print("FAIL: " + " / ".join(bad))
        sys.exit(1)


if __name__ == "__main__":
    main()
