"""日本の歴史地図（トップ /history/ と地図 /history/map/）を確かめる（2026-12-19）。

    .venv/bin/python tests/e2e/history_map_check.py                              # 手元のファイル（file://）
    .venv/bin/python tests/e2e/history_map_check.py https://immersamap.github.io/  # 公開サイト
    --shots docs/test_results/YYYYMMDD  で画面写真を残す

テスト設計: docs/test_design/history_map.md
背景の地図（OpenStreetMap）は、画面写真を撮るページのほかは無地の絵に差し替える（配信元に負担をかけない。利用方針）。
"""
import base64
import json
import math
import re
import subprocess
import sys
import tempfile
import unicodedata
import urllib.error
import urllib.parse
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import build_history_castles as bhc  # noqa: E402
import build_history_points as bhp  # noqa: E402
import build_history_scenes as bhs  # noqa: E402

args = [a for a in sys.argv[1:] if not a.startswith("--")]
SHOTS = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else None
if SHOTS in args:
    args.remove(SHOTS)
BASE = args[0] if args else ROOT.as_uri() + "/"
LIVE = BASE.startswith("http")
URL = BASE + ("history/map/" if LIVE else "history/map/index.html")
TOP = BASE + ("history/" if LIVE else "history/index.html")
TOKYO = {"latitude": 35.6812, "longitude": 139.7671}  # 東京駅
TILES = "**/tile.openstreetmap.org/**"
TAGS = re.compile(r"<[a-z/!]", re.I)
PICK_ZOOM = 12
WIKI_API = re.compile(r"https://(ja\.wikipedia|commons\.wikimedia)\.org/w/api\.php")
NO_IMAGE = json.dumps({"query": {"pages": [{"title": "x"}]}})
BLANK_TILE = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGN4eO8aAAU5ApbVcqvQAAAAAElFTkSuQmCC")  # 1x1 の薄い灰色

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


def open_page(browser, hash_="", viewport=(1280, 800), route=None, wait=2000, geo=None, init=None, url=None, real_tiles=False):
    """geo: 位置を許可して渡す（dict）。init: ページより先に流すスクリプト。real_tiles: 本物の背景の地図を読む（画面写真用）。"""
    ctx = {"service_workers": "block", "viewport": {"width": viewport[0], "height": viewport[1]}}
    if geo:
        ctx.update(geolocation=geo, permissions=["geolocation"])
    page = browser.new_context(**ctx).new_page()
    if init:
        page.add_init_script(init)
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    if not real_tiles:
        page.route(TILES, lambda r: r.fulfill(status=200, body=BLANK_TILE, content_type="image/png"))
    # 説明の画像の問い合わせ（Wikipedia・コモンズ）は、どのテストでも本物に投げない（既定は「画像なし」）
    page.route(WIKI_API, lambda r: r.fulfill(status=200, body=NO_IMAGE, content_type="application/json"))
    for pattern, handler in route or []:  # あとから付けた route が先に効く
        page.route(pattern, handler)
    page.goto((url or URL) + hash_, wait_until="domcontentloaded")
    page.wait_for_timeout(wait)
    return page


def items(page):
    """一覧に出ている場所（地図に見えている範囲の、年の順の最初の 150 件）。"""
    return page.eval_on_selector_all("#list button", "bs => bs.map(b => b.dataset.id)")


def vis(page):
    """絞り込みに当てはまる場所すべて（年の順）。"""
    return page.evaluate("HISTORY_MAP.visibleIds()")


def shown(page):
    return page.evaluate("HISTORY_MAP.shownMarkers()")


def zoom_center(page):
    return page.evaluate("[HISTORY_MAP.map.getZoom(), HISTORY_MAP.map.getCenter().lat, HISTORY_MAP.map.getCenter().lng]")


def near(zc, lat, lng, tol=0.02):
    return abs(zc[1] - lat) < tol and abs(zc[2] - lng) < tol


def click_in_map(page, sel):
    """地図に見えている（端の部品に重ならない）最初の sel を押す。見えない所の点は「M0 0」で残っているので除く。"""
    xy = page.evaluate("""sel => { const m = document.getElementById('map').getBoundingClientRect();
      for (const e of document.querySelectorAll(sel)) {
        const r = e.getBoundingClientRect();
        if (r.width > 4 && r.left > m.left + 60 && r.right < m.right - 20 && r.top > m.top + 20 && r.bottom < m.bottom - 30)
          return [r.left + r.width / 2, r.top + r.height / 2];
      } return null; }""", sel)
    if not xy:
        raise AssertionError(f"地図に見えている {sel} が無い")
    page.mouse.click(*xy)


def search_pick(page, word, pid):
    """言葉で探して、一覧から選ぶ（一覧は見えている範囲だけなので、遠くの場所はこうして選ぶ）。"""
    page.fill("#q", word)
    page.wait_for_timeout(500)
    page.click(f'#list button[data-id="{pid}"]')
    page.wait_for_timeout(1300)


# ---- 期待する値（ページと同じ決まりで、Python で作る）----
DATA = json.loads(re.search(r"window\.HISTORY = (\{.*\});", (ROOT / "history/points.js").read_text(encoding="utf-8"), re.S).group(1))
CASTLE_ROWS = json.loads(re.search(r"window\.HISTORY_CASTLES = (\[.*\]);", (ROOT / "history/castles.js").read_text(encoding="utf-8"), re.S).group(1))
BATTLE_ROWS = json.loads(re.search(r"window\.HISTORY_BATTLES = (\[.*\]);", (ROOT / "history/battles.js").read_text(encoding="utf-8"), re.S).group(1))
POINTS = DATA["points"]
ERAS = DATA["eras"]
ERA = {e["id"]: e for e in ERAS}
CATS = [c["id"] for c in DATA["cats"]]
CAT_NAME = {c["id"]: c["name"] for c in DATA["cats"]}


def era_of(y):
    if y is None:
        return "unknown"
    e = next((x for x in ERAS if x["start"] <= y < x["end"]), None) or next((x for x in ERAS if x["start"] <= y <= x["end"]), None)
    return e["id"] if e else "unknown"


CASTLES = [{"id": c[0], "year": c[1], "approx": c[2], "era": era_of(c[1]), "cats": ["castle"], "title": c[3], "place": c[4],
            "lat": c[5], "lng": c[6], "wiki": c[7], "desc": c[8], "rank": c[9]} for c in CASTLE_ROWS]
BATTLES = [{"id": c[0], "year": c[1], "approx": c[2], "era": era_of(c[1]), "cats": ["battle"], "title": c[3], "place": c[4],
            "lat": c[5], "lng": c[6], "wiki": c[7], "desc": c[8], "rank": ""} for c in BATTLE_ROWS]
YEAR_KEY = lambda p: (p["year"] is None, p["year"] if p["year"] is not None else 0, p.get("md", 0), p["id"])  # noqa: E731
ALL = sorted(POINTS + CASTLES + BATTLES, key=YEAR_KEY)
ALL_IDS = [p["id"] for p in ALL]
BY_ID = {p["id"]: p for p in ALL}
KNOTS = [(-40000, 0), (-1000, 80), (250, 170), (710, 270), (1185, 400), (1573, 610), (1868, 830), (2030, 1000)]


def jsround(x):
    return math.floor(x + 0.5)


def year_at(pos):  # history.js の yearAt と同じ
    for (y0, p0), (y1, p1) in zip(KNOTS, KNOTS[1:]):
        if pos <= p1:
            y = y0 + (y1 - y0) * (pos - p0) / (p1 - p0)
            return jsround(y / 1000) * 1000 if y < -1000 else jsround(y / 100) * 100 if y < 0 else jsround(y / 10) * 10
    return KNOTS[-1][0]


def pos_at(y):  # history.js の posAt と同じ
    for (y0, p0), (y1, p1) in zip(KNOTS, KNOTS[1:]):
        if y <= y1:
            return max(0, jsround(p0 + (p1 - p0) * (y - y0) / (y1 - y0)))
    return 1000


def in_range(p, f, t):
    if f <= 0 and t >= 1000:
        return True
    return p["year"] is not None and (f <= 0 or p["year"] >= year_at(f)) and (t >= 1000 or p["year"] <= year_at(t))


def in_years(p, fy, ty):
    if fy is None and ty is None:
        return True
    return p["year"] is not None and (fy is None or p["year"] >= fy) and (ty is None or p["year"] <= ty)


def year_text(p):
    if p["year"] is None:
        return "築城年 不明" if "castle" in p["cats"] else "年不明"
    return (f"前{-p['year']}年" if p["year"] < 0 else f"{p['year']}年") + ("ごろ" if p["approx"] else "")


def hay(p):
    era_name = "年代不明" if p["era"] == "unknown" else ERA[p["era"]]["name"]
    s = " ".join([p["title"], p["place"], p["desc"], era_name, year_text(p), " ".join(CAT_NAME[c] for c in p["cats"]), p.get("rank") or "",
                  " ".join(p.get("people") or [])])
    return unicodedata.normalize("NFKC", s).lower()


PEOPLE = {x["name"]: [unicodedata.normalize("NFKC", k).lower() for k in [x["name"]] + x["aliases"]] for x in DATA["people"]}


def is_han(ch):
    return "\u3400" <= ch <= "\u9fff" or "\uf900" <= ch <= "\ufaff" or ch in "々〆"


def name_in(keys, h):  # 本名はどこでも、別名は前が漢字でないとき（同じ人の長い別名の一部なら漢字でもよい）
    for ki, k in enumerate(keys):
        if len(k) < 2:
            continue
        for i in [m.start() for m in re.finditer(re.escape(k), h)]:
            if ki == 0 or i == 0 or not is_han(h[i - 1]):
                return True
            if any(f != k and f.endswith(k) and h.startswith(f, i + len(k) - len(f)) and i + len(k) - len(f) >= 0 for f in keys):
                return True
    return False


def person_hit(p, name):  # history.js の matches（人物のとき）と同じ
    return name in (p.get("people") or []) or name_in(PEOPLE[name], hay(p))


def ids_where(fn):
    return [p["id"] for p in ALL if fn(p)]


# ---- D 出来事のデータと作る道具（ブラウザなし）----
rows = bhp.read_rows()
check("D1 表の形の検査に通る（id・時代・年・座標・説明の長さ）", bhp.check_shape(rows) == [], str(bhp.check_shape(rows)[:3]))
check("D1 points.js の件数と表の行数が同じ", len(POINTS) == len(rows), f"{len(POINTS)} / {len(rows)}")
check("D1 points.js は年の順", [p["year"] for p in POINTS] == sorted(p["year"] for p in POINTS))
OUTS = ("history/points.js", "history/castles.js", "history/battles.js")
before = tuple((ROOT / f).read_bytes() for f in OUTS)
out = subprocess.run([sys.executable, str(ROOT / "tools/build_history_points.py"), "--offline"], capture_output=True, text=True)
check("D2 作り直しても points.js・castles.js・battles.js が変わらない（表と出力がそろっている）",
      out.returncode == 0 and tuple((ROOT / f).read_bytes() for f in OUTS) == before, out.stderr[-200:])
check("D3 文字に HTML のタグが入っていない", not [p["id"] for p in ALL if any(TAGS.search(p[k]) for k in ("title", "place", "desc"))])
check("D3 時代の色は全部ちがう", len({e["color"] for e in ERAS}) == len(ERAS))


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
check("D5 異常: 一覧に無い人物を止める", any("人物" in e for e in bad(people="坂本龍馬,無名の人")))
check("D5 人物はどれもゆかりの場所を持つ・坂本龍馬は 7 か所以上", all(any(n in (p.get("people") or []) for p in POINTS) for n in PEOPLE)
      and sum("坂本龍馬" in p["people"] for p in POINTS) >= 7)
check("D5 弥生・古墳（570年まで）に寺社がある（寺社で絞ると 0 件だった）", any("temple" in p["cats"] and p["year"] <= 570 for p in POINTS))
check("D8 異常: 記事も出典も無い行を止める・出典は https の URL だけ", any("source も空" in e for e in bad(article="", source=""))
      and any("https://" in e for e in bad(article="", source="javascript:alert(1)")) and any("https://" in e for e in bad(source="http://example.jp/x"))
      and not bad(article="", source="https://www.ktr.mlit.go.jp/x.pdf"))
check("D8 記事の無い場所は出典を持ち、出典は https（城山砦跡＝上杉砦。2026-12-19 オーナー指摘）",
      all(p.get("src", "").startswith("https://") for p in POINTS if not p["wiki"]) and not BY_ID["shiroyama_toride"]["wiki"]
      and BY_ID["shiroyama_toride"]["src"].startswith("https://www.ktr.mlit.go.jp/"))
check("D10 異常: 月日（md）が 4 桁の月日でなければ止める", any("md は" in e for e in bad(md="1332")) and any("md は" in e for e in bad(md="5-9"))
      and not bad(md="0509"))
TRIP = ["basho", "basho_matsushima", "basho_takadachi", "risshakuji", "basho_kisakata", "basho_ogaki"]
check("D10 同じ年（1689）の芭蕉の旅は、旅の順に並ぶ（深川→松島→平泉→立石寺→象潟→大垣。名前の順に並んでいた）",
      [i for i in ALL_IDS if i in TRIP] == TRIP, str([i for i in ALL_IDS if i in TRIP]))
# おくのほそ道の道すじ（2026-12-22 オーナー要望。日付は曾良旅日記）
OKU = ["basho", "basho_senju", "basho_muronoyashima", "basho_nikko", "basho_kurobane", "basho_unganji", "basho_sesshoseki",
       "basho_shirakawa", "basho_sukagawa", "basho_iizaka", "basho_ishibumi", "basho_shiogama", "basho_matsushima", "basho_ishinomaki",
       "basho_takadachi", "basho_hojinnoie", "basho_obanazawa", "risshakuji", "basho_oishida", "basho_haguro", "basho_gassan",
       "basho_yudono", "basho_sakata", "basho_kisakata", "basho_izumozaki", "basho_ichiburi", "basho_kanazawa", "basho_yamanaka",
       "basho_natadera", "basho_kehi", "basho_ogaki"]
_trips = DATA.get("trips") or []
_stops = [p["id"] for p in POINTS if "松尾芭蕉" in p["people"] and p["year"] == 1689 and 327 <= p.get("md", 0) <= 821]
check("D12 おくのほそ道の旅が 1 つあり、場所は旅の順（深川→千住→日光→黒羽→白河→松島→平泉→立石寺→羽黒→象潟→出雲崎→金沢→敦賀→大垣、31 か所）",
      [(t["person"], t["year"]) for t in _trips if t["name"] == "おくのほそ道"] == [("松尾芭蕉", 1689)] and _stops == OKU, str(_stops))
# 1582 年の旅（中国大返し・伊賀越え。2026-12-22）。旅が増えたので、上は名前でおくのほそ道を見る
_tr = {t["name"]: [p["id"] for p in POINTS if t["person"] in p["people"] and p["year"] == t["year"] and t["from"] <= p.get("md", 0) <= t["to"]] for t in _trips}
check("D12 中国大返し（備中高松→沼城→姫路→兵庫→尼崎→山崎）・伊賀越え（堺→宇治田原→小川→柘植→加太→大浜→岡崎）が旅の順",
      _tr.get("中国大返し") == ["bitchutakamatsu", "oogaeshi2_numa", "oogaeshi3_himeji", "oogaeshi4_hyogo", "oogaeshi5_amagasaki", "yamazaki"]
      and _tr.get("伊賀越え") == ["iga1_sakai", "iga2_ujitawara", "iga3_ogawa", "iga4_tsuge", "iga5_kabuto", "iga6_ohama", "iga7_okazaki"], str(_tr)[:300])
check("D12 旅の場所はどれも 1689 年・月日つき・説明に「1689年」と月日がある",
      all(BY_ID[i]["year"] == 1689 and BY_ID[i].get("md") and BY_ID[i]["desc"].startswith("1689年") for i in OKU if i not in ("basho", "risshakuji", "basho_matsushima", "basho_takadachi", "basho_kisakata", "basho_ogaki")))
check("D12 隣どうしの場所が 250 km より離れていない（座標・月日の打ち間違いが無い）", bhp.check_trips(_trips, POINTS) == [])
_far = [dict(p, lat=26.2, lng=127.7) if p["id"] == "basho_sesshoseki" else p for p in POINTS]
check("D12 異常: 旅の場所の座標が飛んでいたら・場所が 1 か所しかなければ・人物がいなければ止める",
      any("離れている" in e for e in bhp.check_trips(_trips, _far))
      and any("少ない" in e for e in bhp.check_trips([dict(_trips[0], **{"from": 329, "to": 329})], POINTS))
      and any("PEOPLE に無い" in e for e in bhp.check_trips([dict(_trips[0], person="誰か")], POINTS)))
# テーマ（旅・戦争・出来事のまとまり。2026-12-22 オーナー要望）
THEMES = {t["id"]: t for t in DATA.get("themes") or []}
_need = {"okunohosomichi", "genpei", "sekigahara", "osaka", "boshin"}
check("D13 テーマがある（おくのほそ道・源平合戦・関ヶ原の戦い・大坂の陣・戊辰戦争 ほか）。どれも種類・年・説明・3 か所以上",
      _need <= set(THEMES) and all(t["kind"] in ("旅", "戦争", "出来事") and t["years"] and t["desc"] and len(t["ids"]) >= 3 for t in THEMES.values()),
      str(sorted(THEMES)))
check("D13 テーマの場所はどれも地図にあり、重ならない", all(i in BY_ID for t in THEMES.values() for i in t["ids"])
      and all(len(set(t["ids"])) == len(t["ids"]) for t in THEMES.values()),
      str([(t["id"], [i for i in t["ids"] if i not in BY_ID]) for t in THEMES.values() if any(i not in BY_ID for i in t["ids"])]))
check("D13 テーマの場所は起きた順（年が戻らない）", all([BY_ID[i]["year"] for i in t["ids"]] == sorted(BY_ID[i]["year"] for i in t["ids"]) for t in THEMES.values()),
      str([t["id"] for t in THEMES.values() if [BY_ID[i]["year"] for i in t["ids"]] != sorted(BY_ID[i]["year"] for i in t["ids"])]))
check("D13 おくのほそ道のテーマは旅の場所そのまま。源平合戦は以仁王の挙兵で始まり壇ノ浦で終わる。戊辰戦争は鳥羽・伏見で始まり五稜郭で終わる",
      THEMES["okunohosomichi"]["ids"] == OKU and THEMES["okunohosomichi"]["trips"] == ["おくのほそ道"]
      and BY_ID[THEMES["genpei"]["ids"][0]]["title"] == "以仁王の挙兵" and THEMES["genpei"]["ids"][-1] == "dannoura"
      and THEMES["boshin"]["ids"][0] == "toba" and THEMES["boshin"]["ids"][-1] == "goryokaku")
_pts = [{"id": p["id"], "people": p["people"], "year": p["year"], **({"md": p["md"]} if p.get("md") else {})} for p in POINTS]
_other = [r[0] for r in CASTLE_ROWS] + [r[0] for r in BATTLE_ROWS]
_t0 = bhp.THEMES[1]
check("D13 テーマの検査に通る", bhp.check_themes(bhp.THEMES, _pts, _other) == [], str(bhp.check_themes(bhp.THEMES, _pts, _other)[:3]))
check("D13 異常: 無い場所・人物と同じ名前・場所が少ない・種類が違う・名前が重なるテーマは止める",
      any("場所が無い" in e for e in bhp.check_themes([dict(_t0, ids=_t0["ids"] + ["nonexistent"])], _pts, _other))
      and any("人物の名前と同じ" in e for e in bhp.check_themes([dict(_t0, aliases=["信長"])], _pts, _other))
      and any("か所（" in e for e in bhp.check_themes([dict(_t0, ids=_t0["ids"][:2])], _pts, _other))
      and any("種類" in e for e in bhp.check_themes([dict(_t0, kind="合戦")], _pts, _other))
      and any("重なっている" in e for e in bhp.check_themes([_t0, dict(_t0, id="other")], _pts, _other))
      and any("2 回" in e for e in bhp.check_themes([dict(_t0, ids=_t0["ids"] + _t0["ids"][:1])], _pts, _other)))
_o, _k = BY_ID["oshi_siege"], BY_ID["sakitama"]
check("D11 埼玉古墳群（丸墓山古墳）に石田三成の陣（忍城の戦い 1590）がある。三成の番号は 忍城→関ヶ原 の順（2026-12-20 オーナー指摘）",
      _o["year"] == 1590 and _o["people"] == ["石田三成"] and abs(_o["lat"] - _k["lat"]) < 0.01 and abs(_o["lng"] - _k["lng"]) < 0.01
      and "石田三成" not in _k["desc"] and "石田三成" not in (_k.get("people") or [])  # 古墳の説明には書かず、戦いの点を別に出す（2026-12-20 オーナー指摘）
      and [p["id"] for p in POINTS if "石田三成" in (p.get("people") or [])] == ["oshi_siege", "sekigahara"])
CULTURE = ["世阿弥", "雪舟", "千利休", "宮本武蔵", "近松門左衛門", "本居宣長", "杉田玄白", "伊能忠敬", "葛飾北斎", "小林一茶",
           "歌川広重", "シーボルト", "緒方洪庵", "福沢諭吉", "正岡子規", "夏目漱石", "宮沢賢治", "野口英世"]
order_ok = {n: [p["year"] for p in POINTS if n in (p.get("people") or [])] for n in PEOPLE}
order_ok = {n: [y for y in v if not (n == "坂本龍馬" and y == 1928)] for n, v in order_ok.items()}  # 桂浜の龍馬像（1928）は記念の像
check("D9 番号（年の順）が人物の生きた順になる：印を付けるのは、その人物の出来事の年を持つ場所だけ（高館＝1189年が芭蕉の 1 番、一乗谷＝1471年が信長の 1 番になった）",
      all(max(v) - min(v) <= 100 for v in order_ok.values() if v), str({k: v for k, v in order_ok.items() if v and max(v) - min(v) > 100}))
check("D9 文化・学問の人物（北斎・一茶・漱石など 18 人）がいて、どれもゆかりの場所を持つ。芭蕉は 7 か所以上（2026-12-19 オーナー要望）",
      all(n in PEOPLE for n in CULTURE) and sum("松尾芭蕉" in p["people"] for p in POINTS) >= 7 and sum("葛飾北斎" in p["people"] for p in POINTS) >= 2)
# 印の無い場所が当たってよいのは、名前をそのまま書いているときだけ（別名だけで当たるのは取り違え）
fp = {n: [p["id"] for p in ALL if person_hit(p, n) and n not in (p.get("people") or []) and n not in hay(p)] for n in CULTURE + ["松尾芭蕉"]}
check("D9 文化の人物の別名が、関係の無い場所に当たらない（「賢治」で柳本賢治の城が出た）", not any(fp.values()), str({k: v for k, v in fp.items() if v}))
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

# ---- K 城・城跡のデータと集める道具（ブラウザなし）----
crows = bhp.read_castles()
known = {r["article"] for r in rows} | {r["coord_article"] for r in rows if r["coord_article"]}
cerr = bhp.check_castles(crows, known)
check("K1 城の表の検査に通る（qid・座標・年・名城の印・出来事との重なり）", cerr == [], str(cerr[:3]))
check("K1 城は 1,000 か所以上・castles.js と表の件数が同じ", len(crows) >= 1000 and len(CASTLES) == len(crows), f"{len(CASTLES)} / {len(crows)}")
check("K1 出来事の表と同じ記事の城は入っていない（二重に出ない）", not {c["wiki"] for c in CASTLES} & known)
check("K1 日本100名城・続日本100名城の印がある", sum(c["rank"] == "日本100名城" for c in CASTLES) >= 30 and sum(c["rank"] == "続日本100名城" for c in CASTLES) >= 70)
check("K1 半分以上の城に年がある", sum(c["year"] is not None for c in CASTLES) * 2 > len(CASTLES))
check("K3 城の概要欄を使う Wikipedia の記事からも集める（Wikidata の種類が城でない佐和山城・滝の城・岡城など。2026-12-19）",
      {"佐和山城", "滝の城", "岡城 (武蔵国)"} <= {c["wiki"] for c in CASTLES} and len(CASTLES) >= 1950, str(len(CASTLES)))
check("K3 日本の外の城（倭城）は入れない", not [c["title"] for c in CASTLES if "倭城" in c["title"]])
check("K3 所在地が都道府県で始まり、長すぎない（「…にあたる尾張国…」などを丸ごと取らない）",
      not [c["place"] for c in CASTLES if c["place"] and (len(c["place"]) > 14 or re.search(r"にあ|（|\(|、", c["place"]))],
      str([c["place"] for c in CASTLES if c["place"] and len(c["place"]) > 14][:3]))
check("K3 名に「市」を含む市を切らない（廿日市市・四日市市が「廿日市」「四日市」になっていた。2026-12-20）",
      bhc.place_of({"所在地": "広島県廿日市市宮島町"}) == "広島県廿日市市" and bhc.place_of({"所在地": "三重県四日市市"}) == "三重県四日市市"
      and not [c["place"] for c in CASTLES + BATTLES if re.search(r"(廿日|四日|五日|八日)市$", c["place"])])
check("K3 「郡」を含む市を切らない（大和郡山市・郡山市）・「町市」と読まない",
      any(c["place"].endswith("大和郡山市") for c in CASTLES) and not [c["place"] for c in CASTLES if re.search(r"郡[^郡]+[町村]市$", c["place"])])  # 「八頭郡八頭町市（場）」
# ---- B 戦い（Wikipedia の戦いの概要欄から。2026-12-20 オーナー指摘「戦に関する情報などありませんか」）----
import build_history_battles as bhb  # noqa: E402
brows = bhp.read_battles()
berr = bhp.check_battles(brows, known, {r["wiki"] for r in crows})
check("B1 戦いの表の検査に通る（qid・座標・年・出来事や城との重なり）", berr == [], str(berr[:3]))
check("B1 戦いは 150 か所以上・battles.js と表の件数が同じ", len(brows) >= 150 and len(BATTLES) == len(brows), f"{len(BATTLES)} / {len(brows)}")
check("B1 よく知られた戦いが入っている（厳島・三増峠・河越城・耳川・摺上原）",
      {"厳島の戦い", "三増峠の戦い", "河越城の戦い", "耳川の戦い", "摺上原の戦い"} <= {b["wiki"] for b in BATTLES})
check("B1 出来事・城と同じ記事は入っていない（二重に出ない）", not {b["wiki"] for b in BATTLES} & (known | {c["wiki"] for c in CASTLES}))
check("B1 ほとんどの戦いに年がある", sum(b["year"] is not None for b in BATTLES) >= len(BATTLES) - 5)
check("B2 朝鮮・中国の戦い（文禄・慶長の役、日清・日露）は入れない",
      not [b["title"] for b in BATTLES if re.search(r"釜山|露梁|鳴梁|平壌|奉天|遼陽|仁川|晋州|閑山島|白村江|鴨緑江", b["title"])])
check("B2 日本の西の端の島は日本、朝鮮半島・済州島・沿海州は外（座標で見る）",
      not any(bhb.abroad_coord(*c) for c in ((34.4, 129.3), (32.7, 128.8), (24.45, 123.0), (33.95, 130.9), (41.8, 140.7), (34.2, 130.1)))
      and all(bhb.abroad_coord(*c) for c in ((35.1, 129.04), (37.5, 127.0), (33.4, 126.5), (43.1, 131.9), (39.0, 125.7))))
check("B2 場所・説明にウィキの書き方（[[ {{ |）や「。。」が残っていない",
      not [b["id"] for b in BATTLES if re.search(r"\[\[|\]\]|\{\{|\||。。|#", b["place"] + b["desc"])])
_box = bhb.infobox("{{Battlebox\n|date=1560年{{Refnest|group=注\n|続く}}\n|place=相模国小田原|result=x\n|result=北条軍の勝利。\n|combatant1=北条軍\n|combatant2=上杉軍\n"
                   "|commander1=[[北条氏康]]{{KIA}}{{Sfn|平井|2016|p=12}}\n|commander2=[[上杉謙信]]<br/>[[長尾景虎]] [[暗殺|#]]<br/>[[直江景綱]]\n}}\n'''x'''は")
check("B2 異常: 戦いの概要欄を読む（同じ行に次の項目が続く書き方・{{Sfn|…|p=}} の中では分けない・次の行へ続く注は切る・印「#」を消す・{{KIA}}・<br>・指揮官は 2 人まで・「。」が重ならない）",
      bhb.place_of(_box) == "相模国小田原" and bhb.describe(_box) == "1560年。北条軍（北条氏康）と上杉軍（上杉謙信・長尾景虎）の戦い。結果：北条軍の勝利。",
      bhb.place_of(_box) + " / " + bhb.describe(_box))
check("B2 異常: 戦いが少なすぎる表は書き出さない", any("少なすぎる" in e for e in bhp.check_battles(brows[:10], known, set())))
check("K1 説明に中身の無い項目（「築城：。」など）が無い", not [c["id"] for c in CASTLES if re.search(r"：。|：$|：・", c["desc"])])


def cbad(**kw):
    r = dict(crows[0])
    r.update(kw)
    return bhp.check_castles([r] * 1, known)


check("K2 異常: 城の数が少なすぎたら止める", any("少なすぎる" in e for e in bhp.check_castles(crows[:10], known)))
check("K2 Wikidata に無い城（qid が jw:記事名）も通す（城を集める道具が付ける形）",
      not any("qid" in e for e in bhp.check_castles(crows + [dict(crows[0], qid="jw:試しの城", wiki="試しの城（無い記事）")], known)))
check("K2 異常: おかしな qid を止める", any("qid" in e for e in bhp.check_castles(crows + [dict(crows[0], qid="x1")], known)))
check("K2 異常: qid の重複を止める", any("重複" in e for e in bhp.check_castles([crows[0], dict(crows[0])], known)))
check("K2 異常: 日本の外の座標を止める", any("日本の外" in e for e in cbad(lat="10.0")))
check("K2 異常: おかしい年（2500）を止める", any("おかしい" in e for e in cbad(year="2500")))
check("K2 異常: 数でない年を止める", any("数でない" in e for e in cbad(year="慶長")))
check("K2 異常: 説明が空なら止める", any("空" in e for e in cbad(desc="")))
check("K2 異常: 名城の印の間違いを止める", any("名城" in e for e in cbad(rank="日本200名城")))
check("K2 異常: 出来事の表と同じ記事なら止める", any("二重" in e for e in cbad(wiki=rows[0]["article"])))

YEAR_CASES = [("慶長9年", (1604, False)), ("1601年（慶長6年）", (1601, False)), ("天文年間（1532年～1555年）か", (1532, True)),
              ("永禄年間（1558–1570年）?", (1558, True)), ("慶長十年", (1605, False)), ("元和元年", (1615, False)),
              ("15世紀後半", (1475, True)), ("戦国時代", (1520, True)), ("不詳", (None, None)), ("", (None, None))]
got = [(s, bhc.year_of(s)) for s, _ in YEAR_CASES]
check("K3 築城年の読み取り（西暦・和暦・年間・世紀・時代・不詳）", got == YEAR_CASES, str([g for g, w in zip(got, YEAR_CASES) if g != w]))
box = bhc.infobox("{{日本の城郭概要表\n|name = 仙台城\n|struct = 連郭式平山城\n|builders = [[伊達政宗]]\n|build_y = [[1601年]]（[[慶長]]6年）\n"
                  "|reject_y = 不詳\n|remains = 石垣、土塁\n}}\n'''仙台城'''（せんだいじょう）は、[[宮城県]][[仙台市]]にあった城。")
check("K3 概要表（英語の項目名）を読める", box.get("築城主") == "[[伊達政宗]]" and box.get("城郭構造") == "連郭式平山城", str(box))
desc = bhc.describe(box, "日本100名城")
check("K3 説明は事実を並べ、「不詳」の項目は書かない", desc.startswith("連郭式平山城。築城：1601年（慶長6年）・伊達政宗。") and "不詳" not in desc
      and desc.endswith("日本100名城。"), desc)
check("K3 所在地が無ければ書き出しの文から拾う", bhc.place_of(box) == "宮城県仙台市", bhc.place_of(box))
check("K3 旗などの絵のリンク（[[File:…|20px]]）は字を残さない", bhc.clean("[[File:Flag.svg|20px]]徳川家康、[[ファイル:A.png|20px]]真田信繁") == "徳川家康、真田信繁"
      and not [c["id"] for c in CASTLES if re.search(r"\d+px", c["desc"])])
check("D5 人物の別名は、同じ字の別の人・一族に当たらない（西郷氏・太田道真・真田氏の城が出ない）",
      not ids_where(lambda p: person_hit(p, "西郷隆盛") and "西郷隆盛" not in (p.get("people") or []) and "西郷隆盛" not in hay(p))
      and not ids_where(lambda p: person_hit(p, "菅原道真") and "菅原道真" not in hay(p))
      and not ids_where(lambda p: person_hit(p, "真田信繁") and not any(k in hay(p) for k in ("真田信繁", "幸村"))))
check("K3 ウィキの書き方（脚注・リンク・注記）を取り除く", bhc.clean("[[伊達氏]]<ref>注</ref>{{要出典}}、'''城'''") == "伊達氏、城")

orig_urlopen, orig_csleep = bhc.urllib.request.urlopen, bhc.time.sleep
bhc.time.sleep = lambda s: None
try:
    ccalls = []

    def busy(req, timeout):
        ccalls.append(timeout)
        raise urllib.error.HTTPError(req.full_url, 503, "busy", {}, None)
    bhc.urllib.request.urlopen = busy
    try:
        bhc.sparql("SELECT 1")
        check("K4 異常: Wikidata が 503 を返し続けたら例外で止まる", False)
    except urllib.error.HTTPError:
        check("K4 異常: Wikidata が 503 を返し続けたら決めた回数やり直して止まる（タイムアウト付き）",
              len(ccalls) == bhc.RETRIES and all(t == bhc.TIMEOUT_SEC for t in ccalls), str(ccalls))
    bhc.urllib.request.urlopen = orig_urlopen
    orig_sparql, orig_argv = bhc.sparql, sys.argv
    bhc.sparql = lambda q: []
    sys.argv = ["build_history_castles.py"]
    mtime = bhc.OUT.stat().st_mtime
    try:
        bhc.main()
        check("K4 異常: Wikidata の返事が空なら表を書かずに止まる", False)
    except SystemExit as ex:
        check("K4 異常: Wikidata の返事が空なら表を書かずに止まる", "少なすぎる" in str(ex) and bhc.OUT.stat().st_mtime == mtime, str(ex))
    finally:
        bhc.sparql, sys.argv = orig_sparql, orig_argv
finally:
    bhc.urllib.request.urlopen, bhc.time.sleep = orig_urlopen, orig_csleep

# ---- D14 戦いの布陣と動き（場面）のデータと作る道具（2026-12-23 オーナー要望「最初の布陣から時間ごとにどう移動し、最終的にどうなったか」）----
SC_SRC = json.loads((ROOT / "tools/history_scenes.json").read_text(encoding="utf-8"))["scenes"]
SCENES = json.loads(re.search(r"window\.HISTORY_SCENES = (\[.*\]);", (ROOT / "history/scenes.js").read_text(encoding="utf-8"), re.S).group(1))
SC_PIDS, SC_TIDS = bhs.js_ids(bhs.POINTS, "HISTORY")
SC_BIDS, _ = bhs.js_ids(bhs.BATTLES, "HISTORY_BATTLES")
check("D14 元の表は検査を通る", bhs.check(SC_SRC, SC_PIDS | SC_BIDS, SC_TIDS) == [], str(bhs.check(SC_SRC, SC_PIDS | SC_BIDS, SC_TIDS)[:5]))
check("D14 scenes.js は元の表から作り直したものと同じ（手で直していない・作り直し忘れが無い）", SCENES == [bhs.expand(s) for s in SC_SRC])
SK = next(s for s in SCENES if s["id"] == "sekigahara")
check("D14 関ヶ原：8 場面・25 隊・東軍と西軍", len(SK["steps"]) == 8 and len(SK["units"]) == 25 and {x["name"] for x in SK["sides"]} == {"東軍", "西軍"})
check("D14 どの場面も全部の隊の場所を持つ", all(set(st["units"]) == {u["id"] for u in SK["units"]} and all(v[0] in SK["places"] for v in st["units"].values()) for st in SK["steps"]))
_kob = [st["units"]["kobayakawa"] for st in SK["steps"]]
check("D14 寝返った隊は、その場面から東軍の色になり、そのまま続く", [v[2] for v in _kob] == ["w"] * 4 + ["e"] * 4 and all(v[1] == "turn" for v in _kob[4:]), str(_kob))
check("D14 討死は次の場面にも続く・交えているは攻める矢印から決める",
      all(SK["steps"][i]["units"]["otani"][1] == "dead" for i in (5, 6, 7)) and SK["steps"][1]["units"]["ukita"][1] == "fight"
      and SK["steps"][0]["units"]["ukita"][1] == "")
check("D14 家康は場面 4 で桃配山から陣場野へ（動きの矢印 1 本）",
      [m for m in SK["steps"][3]["moves"]] == [{"unit": "ieyasu", "path": ["momokubari", "jinbano"]}])
# 場面 1 は隊ごとの 16 本の線をやめ、軍ごとの道すじ 1 本ずつにした（線が分かりにくい。2026-12-24 オーナー指摘）
check("D14 場面 1 は軍ごとの道すじ 2 本（大垣城・赤坂から関ヶ原へ）で、隊ごとの線は引かない", SK["steps"][0]["moves"] == []
      and [(r["side"], r["path"][0]) for r in SK["steps"][0]["routes"]] == [("w", "ogaki"), ("e", "akasaka")])
check("D14 どの隊も名字（地図にいつも出す）と旗の 1 字を持つ", all(u["short"] and len(u["flag"]) == 1 for u in SK["units"]))
check("D14 地図を合わせる範囲（view）は関ケ原の戦場", set(SK["view"]) <= set(SK["places"]) and "ogaki" not in SK["view"])
check("D14 島津の退き口は、ゆかりの地を通って白拍子谷へ", SK["steps"][6]["moves"] == [{"unit": "shimazu", "path": ["shimazu", "uto", "shochi", "shimazuzuka", "shirabyoshi"]}])
check("D14 西軍が崩れたとき、三成らは場所を動かさず伊吹山の向きだけ示す",
      SK["steps"][5]["moves"] == [] and {t["unit"] for t in SK["steps"][5]["toward"]} == {"mitsunari", "konishi", "ukita"})
check("D14 陣の場所の出典は https（岐阜県観光公式サイト）か Wikipedia の記事",
      all((p.get("src") or "").startswith("https://www.kankou-gifu.jp/spot/detail_") or p.get("wiki") for p in SK["places"].values()))
check("D14 説明は 200 字まで・説が分かれることを書いている", all(len(st["text"]) <= 200 for st in SK["steps"]) and "別の説" in SK["desc"])

# ---- D15 関ヶ原のほかの 5 つの戦い（2026-12-25 オーナー承認「川中島・桶狭間・長篠・山崎・大坂夏の陣を順に作る」）----
SC_NEW = {"kawanakajima": (6, 7), "okehazama": (6, 9), "nagashino": (5, 12), "yamazaki": (6, 9), "tennoji": (6, 9)}
SC_BY = {s["id"]: s for s in SCENES}
check("D15 布陣と動きは 6 つの戦い（関ヶ原・川中島・桶狭間・長篠・山崎・大坂夏の陣）の順", [s["id"] for s in SCENES] == ["sekigahara"] + list(SC_NEW))
check("D15 どの戦いも、場面と隊の数が決めたとおり", all((len(SC_BY[k]["steps"]), len(SC_BY[k]["units"])) == v for k, v in SC_NEW.items()),
      str({k: (len(SC_BY[k]["steps"]), len(SC_BY[k]["units"])) for k in SC_NEW}))
check("D15 どの場面も全部の隊の場所を持ち、説明は 200 字まで",
      all(set(st["units"]) == {u["id"] for u in s["units"]} and all(v[0] in s["places"] for v in st["units"].values()) and len(st["text"]) <= 200
          for s in SCENES for st in s["steps"]))
check("D15 どの戦いも、終わりの場面に結果を持つ", all(s["steps"][-1].get("result") for s in SCENES), str([s["steps"][-1].get("result") for s in SCENES]))
# 通説だけを事実のように書かない（川中島の啄木鳥戦法・桶狭間の回り道・長篠の三段撃ち・山崎の本陣・大坂の幕府方の場所）
check("D15 通説と別の説があることを、戦いごとの説明に書いている",
      all(w in SC_BY[k]["desc"] for k, w in (("kawanakajima", "確かめられない"), ("okehazama", "正面から"), ("nagashino", "三段撃ち"),
                                              ("yamazaki", "とする説"), ("tennoji", "目安"))))
check("D15 陣の場所の出典は Wikipedia の記事か、https の資料（OpenStreetMap の陣跡・碑）",
      all(p.get("wiki") or (p.get("src") or "").startswith("https://www.openstreetmap.org/") for k in SC_NEW for p in SC_BY[k]["places"].values()))
check("D15 OpenStreetMap の場所を使う戦いは、出典に OpenStreetMap を書いている",
      all(any("openstreetmap.org" in u["url"] for u in SC_BY[k]["sources"]) for k in SC_NEW
          if any("openstreetmap.org" in (p.get("src") or "") for p in SC_BY[k]["places"].values())))
check("D15 出典は名前つき（画面にそのまま出す）で、どの戦いも Wikipedia の記事を持つ",
      all(u["name"] and u["url"].startswith("https://") for s in SCENES for u in s["sources"])
      and all(any("ja.wikipedia.org" in u["url"] for u in s["sources"]) for s in SCENES))
# 大坂の幕府方は細かい場所の記録が無い。今の駅や寺を借りた所は、名前で「目安」と分かるようにする
_tn = SC_BY["tennoji"]
check("D15 大坂：幕府方の隊のいる場所は、家康の出発地（平野）のほか、名前に「目安」と書いてある",
      all("目安" in _tn["places"][st["units"][u["id"]][0]]["name"] or st["units"][u["id"]][0] == "hirano"
          for st in _tn["steps"] for u in _tn["units"] if u["side"] == "b"))
check("D15 大坂：茶臼山の点からも「天王寺・岡山の戦い」の点からも開ける", _tn["point"] == "chausuyama" and _tn["points"] == ["Q2530449"] and "Q2530449" in SC_BIDS)
check("D15 川中島：上杉軍は終わりに善光寺へ退く（勝ち負けはつかず）",
      SC_BY["kawanakajima"]["steps"][-1]["units"]["kenshin"][:2] == ["zenkoji", "gone"] and SC_BY["kawanakajima"]["steps"][-1]["result"] == "勝ち負けはつかず")
check("D15 桶狭間：信長は清洲城→熱田神宮→善照寺砦→中嶋砦→桶狭間の順に進む",
      [st["units"]["nobunaga"][0] for st in SC_BY["okehazama"]["steps"]][:5] == ["kiyosu", "atsuta", "zenshoji", "nakajima", "okehazama"])
check("D15 長篠：酒井忠次の別働隊は松山越を通って長篠城へ・勝頼は場所を動かさず武節城の向きだけ示す",
      SC_BY["nagashino"]["steps"][2]["moves"] == [{"unit": "sakai", "path": ["danjo", "matsuyama", "nagashinojo"]}]
      and SC_BY["nagashino"]["steps"][-1]["toward"] == [{"unit": "katsuyori", "to": "busetsu"}])
check("D15 山崎：光秀は勝竜寺城へ退き、終わりは小栗栖（明智藪）",
      [SC_BY["yamazaki"]["steps"][i]["units"]["mitsuhide"][:2] for i in (4, 5)] == [["shoryuji", "rout"], ["ogurusu", "dead"]])
check("D15 異常: label の打ち間違いを止める", any("label" in e for e in bhs.check(
    [dict(json.loads(json.dumps(SC_SRC[1])), places={**SC_SRC[1]["places"], "saijo": {**SC_SRC[1]["places"]["saijo"], "label": "right"}})], SC_PIDS | SC_BIDS, SC_TIDS)))
check("D15 異常: 地図に無い点を points に書いたら止める", any("無い" in e for e in bhs.check(
    [dict(json.loads(json.dumps(SC_SRC[-1])), points=["Q0"])], SC_PIDS | SC_BIDS, SC_TIDS)))
check("D15 異常: 名前の無い出典・文字だけの出典を止める",
      any("name" in e for e in bhs.check([dict(json.loads(json.dumps(SC_SRC[0])), sources=[{"url": "https://example.com/"}])], SC_PIDS | SC_BIDS, SC_TIDS))
      and any("name" in e for e in bhs.check([dict(json.loads(json.dumps(SC_SRC[0])), sources=["https://example.com/"])], SC_PIDS | SC_BIDS, SC_TIDS)))


def sbad(mut):
    s = json.loads(json.dumps(SC_SRC))
    mut(s[0])
    return bhs.check(s, SC_PIDS | SC_BIDS, SC_TIDS)


check("D14 異常: 無い場所を書いたら止める", any("無い場所" in e for e in sbad(lambda s: s["steps"][1].setdefault("at", {}).update(ieyasu="nowhere"))))
check("D14 異常: 無い隊を書いたら止める", any("無い隊" in e for e in sbad(lambda s: s["steps"][1]["attacks"].append(["ieyasu", "nobody"]))))
check("D14 異常: ありさまの打ち間違いを止める", any("ありさま" in e for e in sbad(lambda s: s["steps"][1].setdefault("status", {}).update(ieyasu="fight"))))
check("D14 異常: 日本の外の座標を止める", any("日本の外" in e for e in sbad(lambda s: s["places"]["ogaki"].update(lat=0))))
check("D14 異常: 戦場から遠すぎる座標（打ち間違い）を止める", any("中心から" in e for e in sbad(lambda s: s["places"]["ogaki"].update(lat=36.6))))
check("D14 異常: 出典の無い場所を止める", any("出典" in e for e in sbad(lambda s: s["places"]["sasao"].pop("src"))))
check("D14 異常: http の出典を止める", any("https" in e for e in sbad(lambda s: s["sources"].append("http://example.com/"))))
check("D14 異常: 長すぎる説明を止める", any("字" in e for e in sbad(lambda s: s["steps"][0].update(text="あ" * 201))))
check("D14 異常: 1 つ目の場面に場所の無い隊を止める", any("1 つ目" in e for e in sbad(lambda s: s["steps"][0]["at"].pop("ieyasu"))))
check("D14 異常: 地図に無い場所・テーマに付けたら止める", len([e for e in sbad(lambda s: s.update(point="nothing", theme="nothing")) if "無い" in e]) == 2)
check("D14 異常: 使っていない場所を止める", any("使っていない" in e for e in sbad(lambda s: s["places"].update(extra={"name": "x", "lat": 35.36, "lng": 136.46, "wiki": "x"}))))
check("D14 異常: 名字・旗の字が無い隊を止める", any("short" in e for e in sbad(lambda s: s["units"][0].pop("flag"))))
check("D14 異常: おかしな軍の道すじを止める", any("routes" in e for e in sbad(lambda s: s["steps"][0]["routes"].append({"side": "x", "path": ["ogaki"], "label": ""}))))
check("D14 異常: 地図を合わせる範囲が無ければ止める", any("view" in e for e in sbad(lambda s: s.pop("view"))))
check("D14 異常: id の重なり・軍の数を止める", any("重ならない" in e for e in bhs.check(SC_SRC + SC_SRC, SC_PIDS | SC_BIDS, SC_TIDS))
      and any("軍は 2 つ" in e for e in sbad(lambda s: s["sides"].append({"id": "x", "name": "x", "color": "#000"}))))
_mt = bhs.OUT.stat().st_mtime
_orig_src = bhs.SRC
bhs.SRC = ROOT / "tools" / "_no_such_scenes.json"
try:
    bhs.main([])
    check("D14 異常: 元の表が無ければ止まる", False)
except FileNotFoundError:
    check("D14 異常: 元の表が無ければ止まり、scenes.js を書かない", bhs.OUT.stat().st_mtime == _mt)
finally:
    bhs.SRC = _orig_src

with sync_playwright() as p:
    browser = p.chromium.launch()

    # ---- H1 開いたとき ----
    page = open_page(browser, real_tiles=True, wait=3000)
    check("H1 出来事と城の全部が、年の順（年の分からない城は最後）で当てはまる", vis(page) == ALL_IDS, f"{len(vis(page))} / {len(ALL_IDS)}")
    check("H1 地図に全部の点が入っている（引いた所では数字の丸にまとまる）", shown(page) == len(ALL)
          and page.locator("#map .hist-cluster").count() > 0, str(shown(page)))
    s, w_, n_, e_ = page.evaluate("(() => { const b = HISTORY_MAP.map.getBounds().pad(0.02); return [b.getSouth(), b.getWest(), b.getNorth(), b.getEast()]; })()")
    in_view = [p["id"] for p in ALL if s <= p["lat"] <= n_ and w_ <= p["lng"] <= e_]
    check("H1 一覧は地図に見えている範囲の場所を、年の順に最初の 150 件", items(page) == in_view[:150], f"{len(items(page))}")
    check("H1 件数の表示（この範囲・全体）", page.inner_text("#count") == f"この範囲 {len(in_view):,} か所（全体 {len(ALL):,} か所）", page.inner_text("#count"))
    check("H1 150 件を超えた分は「地図を寄せると出る」と書く", page.locator("#more").is_visible() == (len(in_view) > 150))
    check("H1 年表は「すべて」・年の分からない場所の注意は出ていない", page.inner_text("#yr-out") == "すべて" and page.locator("#yr-note").is_hidden())
    # 2026-12-22 オーナーの依頼で検索に出す（前は noindex を確かめていた）。絞り込みのアドレスは canonical で地図にまとめる
    check("H1 検索に出す（noindex が無い・canonical は地図そのもの）", page.locator('meta[name="robots"]').count() == 0
          and page.get_attribute('link[rel="canonical"]', "href") == "https://immersamap.github.io/history/map/")
    check("H1 背景は OpenStreetMap（出典つき）", page.locator('#map img.leaflet-tile[src*="tile.openstreetmap.org"]').count() > 0
          and "OpenStreetMap" in page.inner_text("#map .leaflet-control-attribution"))
    check("H1 説明は閉じている・地図の知らせは出ていない", page.locator("#detail").is_hidden() and page.locator("#mapmsg").is_hidden())
    check("H1 ページのエラーが無い", not page.errors, str(page.errors))
    shot(page, "pc")

    # ---- F 絞り込みで地図の位置も縮尺も変えない（2026-12-19 オーナー要望）----
    zc0 = zoom_center(page)
    page.click('#cats button[data-cat="battle"]')
    page.wait_for_timeout(600)
    zc1 = zoom_center(page)
    page.fill("#yr-from", str(pos_at(1500)))
    page.wait_for_timeout(600)
    zc2 = zoom_center(page)
    page.fill("#q", "城")
    page.wait_for_timeout(600)
    zc3 = zoom_center(page)
    page.click('#cats button[data-cat="all"]')
    page.fill("#yr-from", "0")
    page.fill("#q", "")
    page.wait_for_timeout(600)
    check("F1 種類・年代・言葉で絞っても、地図のズームと中心は変わらない", zc0 == zc1 == zc2 == zc3 == zoom_center(page), str([zc0, zc1, zc2, zc3]))
    page.evaluate("HISTORY_MAP.map.setView([34.69, 135.5], 9, {animate: false})")
    page.wait_for_timeout(400)
    zc0 = zoom_center(page)
    page.click('#cats button[data-cat="castle"]')
    page.wait_for_timeout(600)
    check("F1 寄せた地図でも、絞り込みで動かない", zoom_center(page) == zc0, str(zoom_center(page)))
    s, w_, n_, e_ = page.evaluate("(() => { const b = HISTORY_MAP.map.getBounds().pad(0.02); return [b.getSouth(), b.getWest(), b.getNorth(), b.getEast()]; })()")
    want = [i for i in ids_where(lambda p: "castle" in p["cats"]) if s <= BY_ID[i]["lat"] <= n_ and w_ <= BY_ID[i]["lng"] <= e_][:150]
    check("F2 一覧は、絞り込みと見えている範囲の両方に当てはまる場所", items(page) == want, f"{len(items(page))}/{len(want)}")
    page.evaluate("HISTORY_MAP.map.setView([43.06, 141.35], 9, {animate: false})")  # 札幌へ動かす
    page.wait_for_timeout(700)
    s, w_, n_, e_ = page.evaluate("(() => { const b = HISTORY_MAP.map.getBounds().pad(0.02); return [b.getSouth(), b.getWest(), b.getNorth(), b.getEast()]; })()")
    want = [i for i in ids_where(lambda p: "castle" in p["cats"]) if s <= BY_ID[i]["lat"] <= n_ and w_ <= BY_ID[i]["lng"] <= e_][:150]
    check("F2 地図を動かすと一覧も入れ替わる", items(page) == want and want, f"{len(items(page))}/{len(want)}")
    page.close()

    # ---- Y 年表のつまみで年代を絞る ----
    page = open_page(browser)
    zc0 = zoom_center(page)
    page.fill("#yr-from", str(pos_at(1500)))
    page.fill("#yr-to", str(pos_at(1650)))
    page.wait_for_timeout(600)
    f, t = pos_at(1500), pos_at(1650)
    want = ids_where(lambda p: in_range(p, f, t))
    check("Y1 つまみで 1500〜1650 年にすると、その年の場所だけ（年の分からない城は隠れる）", vis(page) == want and want, f"{len(vis(page))}/{len(want)}")
    check("Y1 地図の点もその場所だけ", shown(page) == len(want))
    check("Y1 選んだ年を見出しに出す", page.inner_text("#yr-out") == f"{year_at(f)}年 〜 {year_at(t)}年", page.inner_text("#yr-out"))
    unknown = sum(p["year"] is None for p in ALL)
    check("Y1 年の分からない場所が隠れることを、数と一緒に知らせる", page.locator("#yr-note").is_visible() and f"{unknown:,}" in page.inner_text("#yr-note"), page.inner_text("#yr-note"))
    check("Y1 アドレスに ?from=…&to=…", page.evaluate("location.search") == f"?from={year_at(f)}&to={year_at(t)}", page.evaluate("location.search"))
    check("Y1 つまみを動かしても地図は動かない", zoom_center(page) == zc0)
    shot(page, "years")
    page.focus("#yr-to")
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(500)
    check("Y2 つまみはキーボード（矢印）でも動く・読み上げ用の年が付く", page.evaluate("+document.getElementById('yr-to').value") == t + 1
          and page.get_attribute("#yr-to", "aria-valuetext").endswith("年まで"), page.get_attribute("#yr-to", "aria-valuetext"))
    page.fill("#yr-from", str(pos_at(1800)))  # 終わりより後ろへ
    page.wait_for_timeout(500)
    fv, tv = page.evaluate("[+document.getElementById('yr-from').value, +document.getElementById('yr-to').value]")
    check("Y2 始まりを終わりより後ろへ動かすと、終わりも押して入れ替わらない", fv == tv == pos_at(1800), str((fv, tv)))
    page.fill("#yr-from", "0")
    page.fill("#yr-to", "1000")
    page.wait_for_timeout(500)
    check("Y3 両端に戻すと「すべて」で、年の分からない城も戻る", vis(page) == ALL_IDS and page.inner_text("#yr-out") == "すべて"
          and page.locator("#yr-note").is_hidden() and page.evaluate("location.search") == "")
    page.fill("#yr-to", str(pos_at(-300)))
    page.wait_for_timeout(500)
    want = ids_where(lambda p: in_range(p, 0, pos_at(-300)))
    check("Y3 終わりだけ動かすと、いちばん古い時代から（縄文の遺跡など）", vis(page) == want and want
          and all(BY_ID[i]["year"] <= year_at(pos_at(-300)) for i in want) and page.inner_text("#yr-out").strip() == f"〜 前{-year_at(pos_at(-300))}年", page.inner_text("#yr-out"))
    eras_in_bar = page.eval_on_selector_all("#bands button", "ss => ss.map(s => s.title)")
    check("Y4 年表に時代の色の帯がある（旧石器〜平成）", eras_in_bar[0] == ERA["kyusekki"]["name"] and ERA["edo"]["name"] in eras_in_bar, str(eras_in_bar))
    page.fill("#yr-to", "1000")
    page.wait_for_timeout(300)
    zc0 = zoom_center(page)
    page.click('#bands button[data-era="muromachi"]')
    page.wait_for_timeout(600)
    mu = ERA["muromachi"]
    want = ids_where(lambda p: in_years(p, mu["start"], mu["end"] - 1))
    check("E1 時代の帯を押すと、その時代だけ（終わりは次の時代の始まりの前の年）", vis(page) == want and want
          and page.inner_text("#yr-out") == f"室町（{mu['start']} 〜 {mu['end'] - 1}年）", page.inner_text("#yr-out"))
    check("E1 押した帯に印・アドレスに年・地図は動かない", page.get_attribute('#bands button[data-era="muromachi"]', "aria-pressed") == "true"
          and page.evaluate("location.search") == f"?from={mu['start']}&to={mu['end'] - 1}" and zoom_center(page) == zc0)
    check("E1 つまみも時代の両端へ動く", page.evaluate("[+document.getElementById('yr-from').value, +document.getElementById('yr-to').value]")
          == [pos_at(mu["start"]), pos_at(mu["end"] - 1)])
    page.click('#bands button[data-era="muromachi"]')
    page.wait_for_timeout(500)
    check("E2 同じ帯をもう一度押すと、すべての年代に戻る", vis(page) == ALL_IDS and page.inner_text("#yr-out") == "すべて" and page.locator("#yr-reset").is_hidden())
    page.click('#bands button[data-era="heisei"]')
    page.wait_for_timeout(500)
    check("E2 いちばん新しい時代は今まで（終わりを切らない）", page.evaluate("location.search") == f"?from={ERA['heisei']['start']}"
          and vis(page) == ids_where(lambda p: in_years(p, ERA["heisei"]["start"], None)))
    page.click("#yr-reset")
    page.wait_for_timeout(500)
    check("E3 「すべての年代に戻す」で戻る", vis(page) == ALL_IDS and page.locator("#yr-reset").is_hidden() and page.evaluate("location.search") == "")
    page.close()

    # ---- H3 言葉で探す ----
    page = open_page(browser)
    page.fill("#q", "城")
    page.wait_for_timeout(600)
    want = ids_where(lambda p: "城" in hay(p))
    check("H3 「城」で当てはまる場所だけ（種類の名前・説明も含む）", vis(page) == want and want, f"{len(vis(page))}/{len(want)}")
    page.fill("#q", "京都 戦い")
    page.wait_for_timeout(600)
    want = ids_where(lambda p: "京都" in hay(p) and "戦い" in hay(p))
    check("H3 2語は両方を含むものだけ", vis(page) == want and want, str(vis(page)))
    page.evaluate("HISTORY_MAP.map.setView([43.06, 141.35], 11, {animate: false})")  # 札幌を見ながら
    page.wait_for_timeout(500)
    check("H3 言葉で探すと、地図に見えていない所の場所も一覧に出る", items(page) == want[:150]
          and page.inner_text("#count") == f"見つかった場所 {len(want):,} か所", page.inner_text("#count"))
    page.fill("#q", "続日本100名城")
    page.wait_for_timeout(600)
    check("H3 「続日本100名城」で探せる（100 か所。出来事の表の城にも印）", len(vis(page)) == sum((p.get("rank") or "") == "続日本100名城" for p in ALL) == 100,
          str(len(vis(page))))
    page.fill("#q", "日本100名城")
    page.wait_for_timeout(600)
    check("H3 「日本100名城」で 100名城と続100名城の 200 か所（姫路城・大阪城も入る）", len(vis(page)) == 200
          and {"himeji", "osakajo"} <= set(vis(page)), str(len(vis(page))))
    page.fill("#q", "ｚｚｚ存在しない")
    page.wait_for_timeout(600)
    check("H3 当てはまらないと「ありません」・点も消える", not items(page) and page.locator("#empty").is_visible() and shown(page) == 0)
    shot(page, "empty")
    page.fill("#q", "")
    page.wait_for_timeout(600)
    check("H3 消すと全部に戻る", vis(page) == ALL_IDS)

    # ---- P 人物で探す（坂本龍馬と探すと、事件やゆかりの場所が地図に出る。2026-12-19 オーナー要望）----
    page = open_page(browser)
    ryoma = ids_where(lambda p: person_hit(p, "坂本龍馬"))
    tagged = [p for p in ALL if "坂本龍馬" in (p.get("people") or [])]
    page.fill("#q", "龍馬")
    page.wait_for_timeout(800)
    check("P1 別名「龍馬」で坂本龍馬に関わる場所だけ（年の順）", vis(page) == ryoma and len(ryoma) >= 7, f"{len(vis(page))}/{len(ryoma)}")
    check("P1 近江屋・寺田屋・亀山社中・誕生地が入る", all(i in vis(page) for i in ("omiya", "teradaya", "kameyama", "ryoma_birth")))
    check("P1 「坂本龍馬に関わる場所 N か所」と出る", page.locator("#person").is_visible()
          and page.inner_text("#person-title").startswith(f"坂本龍馬に関わる場所 {len(ryoma)} か所"), page.inner_text("#person-title"))
    want_no = [[p["id"], i + 1] for i, p in enumerate(tagged)]
    nos = page.eval_on_selector_all("#map .hist-pin .no", "es => es.map(e => e.textContent)")
    check("P1 ゆかりの場所に年の順の番号（地図の点。1 がいちばん古い）", page.evaluate("HISTORY_MAP.order()") == want_no
          and sorted(nos, key=int) == [str(i + 1) for i in range(len(tagged))], str(nos))
    lst = page.eval_on_selector_all("#list button", "bs => bs.map(b => [b.dataset.id, (b.querySelector('.no') || {}).textContent || ''])")
    check("P1 一覧にも同じ番号", all(n == str(dict(want_no).get(i, "")) for i, n in lst), str(lst))
    check("P1 場所どうしを線で結ばない", page.locator("#map .leaflet-overlay-pane path").count() == 0)
    check("P1 人物のときは点を数字の丸にまとめない（線の先が見える）", page.evaluate("HISTORY_MAP.looseMarkers()") == len(ryoma)
          and shown(page) == len(ryoma) and page.locator("#map .hist-cluster").count() == 0)
    b = page.evaluate("(() => { const b = HISTORY_MAP.map.getBounds(); return [b.getSouth(), b.getWest(), b.getNorth(), b.getEast()]; })()")
    check("P1 ゆかりの場所が全部見えるように地図を合わせる", all(b[0] <= p["lat"] <= b[2] and b[1] <= p["lng"] <= b[3] for p in tagged), str(b))
    check("P1 一覧は人物のとき年の順", items(page) == ryoma[:150])
    check("P1 アドレスに ?q= が残る（共有できる）", "q=%E9%BE%8D%E9%A6%AC" in page.url, page.url)
    shot(page, "person")
    page.fill("#q", "")
    page.wait_for_timeout(600)
    check("P2 消すと番号と見出しが消えて全部に戻る（まとめる表示にも戻る）", vis(page) == ALL_IDS and page.locator("#person").is_hidden()
          and page.evaluate("HISTORY_MAP.looseMarkers()") == 0 and shown(page) == len(ALL)
          and page.evaluate("HISTORY_MAP.order()") == [] and page.locator("#map .hist-pin .no").count() == 0)
    for name, word, must in (("葛飾北斎", "北斎", ("hokusai_birth", "hokusai_obuse")),
                             ("松尾芭蕉", "芭蕉", ("basho_birth", "basho", "risshakuji", "basho_takadachi", "basho_ogaki", "basho_gichuji")),
                             ("石田三成", "三成", ("oshi_siege", "sekigahara"))):
        page.fill("#q", word)
        page.wait_for_timeout(700)
        hit = ids_where(lambda p: person_hit(p, name))
        tg = [p["id"] for p in ALL if name in (p.get("people") or [])]
        check(f"P4 「{word}」で{name}に関わる場所が年の順の番号つきで出る（{len(hit)} か所）", vis(page) == hit and all(i in hit for i in must)
              and [x[0] for x in page.evaluate("HISTORY_MAP.order()")] == tg and (name != "松尾芭蕉" or [i for i in tg if i in TRIP] == TRIP)
              and page.inner_text("#person-title").startswith(f"{name}に関わる場所 {len(hit)} か所"), page.inner_text("#person-title"))
    shot(page, "person_basho")
    # おくのほそ道の道すじ（P7）
    page.fill("#q", "芭蕉")
    page.wait_for_timeout(700)
    tr = page.evaluate("HISTORY_MAP.trips()")
    check("P7 「芭蕉」でおくのほそ道の道すじを旅の順に線で結び、向きの矢印を付ける",
          tr == [{"name": "おくのほそ道", "ids": OKU}] and page.locator("#map path.trip-line").count() == 1
          and page.evaluate("HISTORY_MAP.tripArrows()") >= 20, str(tr)[:200])
    check("P7 線の意味を書く（直線で結んだもので、実際の道ではない）", page.locator("#trip-note").is_visible()
          and "おくのほそ道" in page.inner_text("#trip-note") and "実際に歩いた道ではありません" in page.inner_text("#trip-note"))
    page.evaluate("HISTORY_MAP.setYears(1690, 1700)")
    page.wait_for_timeout(500)
    check("P7 年代で旅の年（1689）を外すと線も消える", page.evaluate("HISTORY_MAP.trips()") == []
          and page.locator("#map path.trip-line").count() == 0 and page.locator("#trip-note").is_hidden())
    page.evaluate("HISTORY_MAP.setYears(null, null)")
    page.fill("#q", "北斎")
    page.wait_for_timeout(700)
    check("P7 旅の無い人物（北斎）では線を引かない", page.evaluate("HISTORY_MAP.trips()") == []
          and page.locator("#map path.trip-line").count() == 0 and page.locator("#trip-note").is_hidden())
    page.fill("#q", "")
    page.wait_for_timeout(600)
    check("P7 言葉を消すと線と矢印が消える", page.locator("#map path.trip-line").count() == 0 and page.evaluate("HISTORY_MAP.tripArrows()") == 0)
    # テーマ（P8）
    for word, tid in (("源平合戦", "genpei"), ("治承・寿永の乱", "genpei"), ("おくのほそ道", "okunohosomichi"), ("関ヶ原の戦い", "sekigahara")):
        page.fill("#q", word)
        page.wait_for_timeout(700)
        t = THEMES[tid]
        check(f"P8 「{word}」でテーマ「{t['name']}」の場所だけを、起きた順の番号で出す（{len(t['ids'])} か所）",
              sorted(vis(page)) == sorted(t["ids"]) and [x[0] for x in page.evaluate("HISTORY_MAP.order()")] == t["ids"]
              and [n for _, n in page.evaluate("HISTORY_MAP.order()")] == list(range(1, len(t["ids"]) + 1))
              and page.inner_text("#person-title").startswith(t["name"]) and page.inner_text("#person-note") == t["desc"]
              and [b.get_attribute("data-id") for b in page.locator("#list button").all()][:len(t["ids"])] == t["ids"][:150],
              page.inner_text("#person-title"))
    check("P8 旅のテーマ（おくのほそ道）は線も引く・戦争のテーマは引かない", page.evaluate("HISTORY_MAP.trips()") == []
          and page.locator("#map path.trip-line").count() == 0)
    page.fill("#q", "おくのほそ道")
    page.wait_for_timeout(600)
    check("P8 旅のテーマ（おくのほそ道）は線も引く", page.evaluate("HISTORY_MAP.trips()") == [{"name": "おくのほそ道", "ids": OKU}])
    page.fill("#q", "本能寺の変")
    page.wait_for_timeout(600)
    tr = page.evaluate("HISTORY_MAP.trips()")
    check("P8 本能寺の変のテーマは、伊賀越えと中国大返しの 2 本の線を引く", [t["name"] for t in tr] == ["伊賀越え", "中国大返し"]
          and page.locator("#map path.trip-line").count() == 2 and [x[0] for x in page.evaluate("HISTORY_MAP.order()")] == THEMES["honnoji"]["ids"], str(tr)[:200])
    page.fill("#q", "秀吉")
    page.wait_for_timeout(600)
    check("P8 「秀吉」で探すと中国大返しの線が出る", [t["name"] for t in page.evaluate("HISTORY_MAP.trips()")] == ["中国大返し"])
    page.fill("#q", "大坂の陣")
    page.wait_for_timeout(600)
    page.evaluate("HISTORY_MAP.setYears(1615, 1615)")
    page.wait_for_timeout(500)
    want = [i for i in THEMES["osaka"]["ids"] if BY_ID[i]["year"] == 1615]
    check("P8 テーマ＋年代で絞れる（番号は残った場所で 1 から振り直す）", [x[0] for x in page.evaluate("HISTORY_MAP.order()")] == want
          and [n for _, n in page.evaluate("HISTORY_MAP.order()")] == list(range(1, len(want) + 1)), str(page.evaluate("HISTORY_MAP.order()")))
    page.evaluate("HISTORY_MAP.setYears(null, null)")
    page.fill("#q", "")
    page.wait_for_timeout(600)
    check("P8 言葉を消すとテーマの番号・見出しが消える", vis(page) == ALL_IDS and page.locator("#person").is_hidden() and page.evaluate("HISTORY_MAP.order()") == [])
    # 候補を種類ごとに分ける（P10）
    page.fill("#q", "戊辰")
    page.wait_for_timeout(400)
    groups = page.eval_on_selector_all("#suggest .sg", "gs => gs.map(g => [g.querySelector('.sg-h').textContent, [...g.querySelectorAll('button')].map(b => b.textContent)])")
    check("P10 打っている途中の候補を「人物」「テーマ」「場所」に分ける（「戊辰」→ テーマ 戊辰戦争）",
          any(h == "テーマ" and any(b.startswith("戊辰戦争") for b in bs) for h, bs in groups) and all(len(bs) <= 5 for _, bs in groups), str(groups))
    page.locator("#suggest .sg", has_text="テーマ").locator("button").first.click()
    page.wait_for_timeout(700)
    check("P10 テーマの候補を押すとそのテーマで探す", page.input_value("#q") == "戊辰戦争" and sorted(vis(page)) == sorted(THEMES["boshin"]["ids"]))
    page.fill("#q", "五稜")
    page.wait_for_timeout(400)
    groups = page.eval_on_selector_all("#suggest .sg", "gs => gs.map(g => g.querySelector('.sg-h').textContent)")
    check("P10 場所の名前も候補に出る（「五稜」→ 場所 五稜郭）", "場所" in groups, str(groups))
    page.locator("#suggest .sg", has_text="場所").locator("button").first.click()
    page.wait_for_timeout(1500)
    check("P10 場所の候補を押すとその場所の説明を出す", page.evaluate("HISTORY_MAP.state.sel") == "goryokaku", str(page.evaluate("HISTORY_MAP.state.sel")))
    page.evaluate("HISTORY_MAP.select(null)")
    page.fill("#q", "")
    page.wait_for_timeout(500)
    page.fill("#q", "坂本")
    page.wait_for_timeout(300)
    sug = page.locator("#suggest button")
    check("P3 打っている途中で人物の候補が出る（「坂本」→ 坂本龍馬）", page.locator("#suggest").is_visible()
          and sug.count() >= 1 and "坂本龍馬" in sug.first.inner_text())
    sug.first.click()
    page.wait_for_timeout(600)
    check("P3 候補を押すとその人物で探す・候補は消える", page.input_value("#q") == "坂本龍馬" and vis(page) == ryoma
          and page.locator("#suggest").is_hidden())
    # 人物を選んでいても、種類・年代の絞り込みは効く
    page.evaluate("HISTORY_MAP.setYears(1866, 1867)")
    page.wait_for_timeout(500)
    want = [i for i in ryoma if in_years(BY_ID[i], 1866, 1867)]
    check("P4 人物＋年代で絞れる（番号は絞った場所で 1 から振り直す）", vis(page) == want
          and [n for _, n in page.evaluate("HISTORY_MAP.order()")] == list(range(1, 1 + sum(1 for p in tagged if in_years(p, 1866, 1867)))),
          str(vis(page)))
    page.evaluate("HISTORY_MAP.setYears(null, null)")
    page.fill("#q", "信長")
    page.wait_for_timeout(800)
    want = ids_where(lambda p: person_hit(p, "織田信長"))
    check("P5 「信長」で織田信長（説明に名前が出る城も入る）", vis(page) == want
          and page.inner_text("#person-title").startswith(f"織田信長に関わる場所 {len(want)} か所"), page.inner_text("#person-title"))
    titles = {BY_ID[i]["title"] for i in vis(page)}
    check("P5 「信長」で別人の武田信長・南部信長の城は出ない（真里谷城・久留里城・庁南城・聖寿寺館）",
          not titles & {"真里谷城", "久留里城", "庁南城", "聖寿寺館"} and "安土城" in titles, str(sorted(titles & {"真里谷城", "久留里城", "庁南城", "聖寿寺館"})))
    check("P5 別名の判定の見本（前が漢字の別名は当たらない・本名と長い別名は当たる）",
          not name_in(["織田信長", "信長"], "築城:武田信長") and name_in(["織田信長", "信長"], "城主:信長、")
          and name_in(["織田信長", "信長"], "尾張の織田信長") and name_in(["豊臣秀吉", "秀吉", "羽柴秀吉"], "城主:羽柴秀吉")
          and not name_in(["前田利家", "利家"], "結果:毛利家の勝利"))
    page.fill("#q", "秀吉")
    page.wait_for_timeout(800)
    titles = {BY_ID[i]["title"] for i in vis(page)}
    check("P5 「秀吉」で木下秀吉と書かれた墨俣城・横山城も出る", {"墨俣城", "横山城"} <= titles, str(len(titles)))
    check("P5 ページのエラーが無い", not page.errors, str(page.errors))
    page.close()
    page = open_page(browser, url=URL + "?q=" + "%E5%9D%82%E6%9C%AC%E9%BE%8D%E9%A6%AC", real_tiles=True, wait=3000)  # ?q=坂本龍馬
    b = page.evaluate("(() => { const b = HISTORY_MAP.map.getBounds(); return [b.getSouth(), b.getWest(), b.getNorth(), b.getEast()]; })()")
    check("P6 ?q=坂本龍馬 で開くと、ゆかりの場所が全部見える", page.input_value("#q") == "坂本龍馬" and vis(page) == ryoma
          and all(b[0] <= p["lat"] <= b[2] and b[1] <= p["lng"] <= b[3] for p in tagged))
    shot(page, "person_map")
    page.close()
    page = open_page(browser, url=URL + "?q=" + "%E8%8A%AD%E8%95%89", real_tiles=True, wait=3000)  # ?q=芭蕉
    b = page.evaluate("(() => { const b = HISTORY_MAP.map.getBounds(); return [b.getSouth(), b.getWest(), b.getNorth(), b.getEast()]; })()")
    check("P7 ?q=芭蕉 で開くと、おくのほそ道の道すじが出て全部見える", page.evaluate("HISTORY_MAP.trips()") == [{"name": "おくのほそ道", "ids": OKU}]
          and all(b[0] <= BY_ID[i]["lat"] <= b[2] and b[1] <= BY_ID[i]["lng"] <= b[3] for i in OKU))
    shot(page, "trip_basho")
    page.close()
    # テーマのアドレス（?theme=）で開く（P8）
    page = open_page(browser, url=URL + "?theme=boshin", wait=2500)
    b = page.evaluate("(() => { const b = HISTORY_MAP.map.getBounds(); return [b.getSouth(), b.getWest(), b.getNorth(), b.getEast()]; })()")
    check("P8 ?theme=boshin で開くと戊辰戦争の場所が番号つきで全部見える", page.input_value("#q") == "戊辰戦争"
          and [x[0] for x in page.evaluate("HISTORY_MAP.order()")] == THEMES["boshin"]["ids"]
          and all(b[0] <= BY_ID[i]["lat"] <= b[2] and b[1] <= BY_ID[i]["lng"] <= b[3] for i in THEMES["boshin"]["ids"]) and not page.errors, str(page.errors))
    shot(page, "theme_boshin")
    page.close()
    page = open_page(browser, url=URL + "?theme=nothing", wait=1500)
    check("P8 異常: 無いテーマのアドレスで開くと、ふつうの地図（全部）", vis(page) == ALL_IDS and page.input_value("#q") == "" and not page.errors)
    page.close()
    # 探し方の案内（P9）
    page = open_page(browser, wait=1500)
    check("P9 はじめは探し方の案内を出さない", page.locator("#guide").is_hidden())
    page.click("#q")
    page.wait_for_timeout(300)
    g = {k: page.eval_on_selector_all(f"#{k} button", "bs => bs.map(b => b.textContent)") for k in ("g-people", "g-people-all", "g-trips", "g-events")}
    check("P9 空の検索欄を押すと、人物 10 人・すべての人物・旅・戦争と出来事の案内を出す",
          page.locator("#guide").is_visible() and len(g["g-people"]) == 10 and len(g["g-people"]) + len(g["g-people-all"]) == len(DATA["people"])
          and [x.split("（")[0] for x in g["g-trips"]] == [t["name"] for t in DATA["themes"] if t["kind"] == "旅"]
          and [x.split("（")[0] for x in g["g-events"]] == [t["name"] for t in DATA["themes"] if t["kind"] != "旅"]
          and page.get_attribute("#q", "aria-expanded") == "true", str(g)[:300])
    shot(page, "guide_pc")
    page.locator("#g-events button", has_text="戊辰戦争").click()
    page.wait_for_timeout(700)
    check("P9 案内のテーマを押すと、そのテーマで探して案内を閉じる", page.locator("#guide").is_hidden() and page.input_value("#q") == "戊辰戦争"
          and sorted(vis(page)) == sorted(THEMES["boshin"]["ids"]))
    page.fill("#q", "")
    page.wait_for_timeout(500)
    page.click("#q")
    page.wait_for_timeout(200)
    page.locator("#g-people button", has_text="坂本龍馬").click()
    page.wait_for_timeout(700)
    check("P9 案内の人物を押すと、その人物で探す", page.input_value("#q") == "坂本龍馬" and page.locator("#guide").is_hidden() and vis(page) == ryoma)
    page.fill("#q", "")
    page.wait_for_timeout(500)
    page.click("#q")
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    esc_ok = page.locator("#guide").is_hidden()
    page.click("#q")
    page.keyboard.type("姫路")
    page.wait_for_timeout(300)
    type_ok = page.locator("#guide").is_hidden()
    page.fill("#q", "")
    page.wait_for_timeout(400)
    page.click("#q")
    page.mouse.click(300, 400)  # 地図を押す
    page.wait_for_timeout(200)
    check("P9 Esc・打ち始める・外を押す、で案内を閉じる", esc_ok and type_ok and page.locator("#guide").is_hidden(), str([esc_ok, type_ok]))
    check("P9 ページのエラーが無い", not page.errors, str(page.errors))
    page.close()
    page = open_page(browser, viewport=(390, 844), wait=1500)
    page.click("#q")
    page.wait_for_timeout(300)
    bb = page.locator("#guide").bounding_box()
    check("P9 スマホ：案内は画面いっぱいに開き、× で閉じる", bb and bb["width"] >= 389 and bb["height"] >= 843, str(bb))
    shot(page, "guide_sp")
    page.click("#g-close")
    page.wait_for_timeout(200)
    check("P9 スマホ：× で閉じる", page.locator("#guide").is_hidden())
    page.close()
    # 人物でない言葉：Enter で見つかった場所に地図を合わせる・「地図で全部見る」
    page = open_page(browser)
    page.evaluate("HISTORY_MAP.map.setView([43.06, 141.35], 11, {animate: false})")  # 札幌
    page.fill("#q", "出島")
    page.wait_for_timeout(500)
    zc = zoom_center(page)
    check("P7 打つだけでは地図を動かさない・「地図で全部見る」が出る", near(zc, 43.06, 141.35) and page.locator("#fit").is_visible())
    page.press("#q", "Enter")
    page.wait_for_timeout(500)
    dj = BY_ID["dejima"]
    check("P7 Enter で見つかった場所に地図を合わせる", page.evaluate(f"HISTORY_MAP.map.getBounds().contains([{dj['lat']}, {dj['lng']}])"))
    page.close()

    # ---- Z 当てはまる場所が無いとき、理由と戻し方を出す（弥生〜古墳で寺社が 0 件だった。2026-12-19）----
    page = open_page(browser, url=URL + "?cat=temple&to=570")
    want = ids_where(lambda p: "temple" in p["cats"] and in_years(p, None, 570))
    check("Z1 寺社・570年まで（ご指摘の画面）で、古い神社が出る", vis(page) == want and "atsuta" in want and items(page), str(want))
    page.close()
    page = open_page(browser, url=URL + "?cat=castle&to=500")
    pre = ids_where(lambda p: "castle" in p["cats"] and in_years(p, None, 500))
    allc = ids_where(lambda p: in_years(p, None, 500))
    check("Z2 （前提）城・500年までは 0 件", not pre and allc)
    msg = page.inner_text("#empty-msg")
    check("Z2 なぜ 0 件か（城に絞っている・すべてなら N か所）を書く", page.locator("#empty").is_visible()
          and "「城・城跡」に絞っています" in msg and f"種類をすべてにすると {len(allc)} か所" in msg, msg)
    acts = page.eval_on_selector_all("#empty-acts button", "bs => bs.map(b => b.textContent)")
    check("Z2 戻すボタン（種類・年代）が出る", "種類をすべてに戻す" in acts and "年代をすべてに戻す" in acts, str(acts))
    shot(page, "empty_reason")
    page.click("#empty-acts button:text('種類をすべてに戻す')")
    page.wait_for_timeout(600)
    check("Z2 押すと種類がすべてに戻り、場所が出る", vis(page) == allc and page.locator("#empty").is_hidden() if items(page) else vis(page) == allc)
    page.close()
    page = open_page(browser)
    page.fill("#q", "ｚｚｚ存在しない")
    page.wait_for_timeout(600)
    msg = page.inner_text("#empty-msg")
    check("Z3 言葉で 0 件なら「言葉を消す」", "「ｚｚｚ存在しない」で探しています" in msg
          and page.locator("#empty-acts button:text('言葉を消す')").count() == 1, msg)
    page.click("#empty-acts button:text('言葉を消す')")
    page.wait_for_timeout(600)
    check("Z3 押すと言葉が消えて全部に戻る", page.input_value("#q") == "" and vis(page) == ALL_IDS)
    page.evaluate("HISTORY_MAP.map.setView([30.0, 150.0], 9, {animate: false})")  # 海の上
    page.wait_for_timeout(600)
    msg = page.inner_text("#empty-msg")
    check("Z4 見えている範囲に無いだけなら、そう書いて「地図で全部見る」", "地図に見えている範囲にはありません" in msg
          and f"全体では {len(ALL):,} か所" in msg, msg)
    page.click("#empty-acts button:text('地図で全部見る')")
    page.wait_for_timeout(600)
    check("Z4 押すと場所が見える所へ地図を合わせる", len(items(page)) > 0 and page.locator("#empty").is_hidden())
    check("Z ページのエラーが無い", not page.errors, str(page.errors))
    page.close()

    # ---- I 説明の画像（Wikipedia の代表画像をコモンズから。作者・ライセンスつき）----
    calls = {"wiki": 0, "commons": 0}
    PNG = BLANK_TILE

    EXTRACT = "本能寺の変（ほんのうじのへん）は、" + "あ" * 300

    def wiki_ok(route):
        u = route.request.url
        if "ja.wikipedia" in u:
            calls["wiki"] += 1
            name = ("Map.svg" if "%E5%AF%BA%E7%94%B0%E5%B1%8B" in u  # 寺田屋事件は図（svg）
                    else "Japan_Keihan_topographic_map.webp" if "%E6%B1%A0%E7%94%B0%E5%B1%8B" in u  # 池田屋事件は場所の印のための地形図
                    else "Hijikata.jpg" if "%E5%9C%9F%E6%96%B9" in u  # 土方歳三は縦長の人物の写真
                    else "Seki.jpg" if "%E9%96%A2%E3%83%B6%E5%8E%9F" in u else "Honnoji.jpg")  # 関ヶ原は作者不明の写真
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"query": {"pages": [{"title": "x", "pageimage": name, "extract": EXTRACT}]}}))
        else:
            calls["commons"] += 1
            route.fulfill(status=200, content_type="application/json", body=json.dumps({"query": {"pages": [{"title": "File:Honnoji.jpg", "imageinfo": [{
                "thumburl": "https://thumb.wikimedia.org/test/" + ("hijikata" if "Hijikata" in route.request.url else "honnoji") + ".jpg?utm_source=x", "thumbwidth": 480,
                "thumbheight": 640 if "Hijikata" in route.request.url else 320,
                "descriptionurl": "https://commons.wikimedia.org/wiki/File:Honnoji.jpg",
                "extmetadata": {"Artist": {"value": '<a href="https://example.com/">山田 太郎</a><img src=x onerror="window.__xss=1">' if "Seki" not in route.request.url else "Unknown authorUnknown author"},
                                "LicenseShortName": {"value": "CC BY-SA 4.0"}}}]}]}}))
    def thumb(route):  # 本物と同じ大きさの絵を返す（1×1 の点だと、切れていないかを確かめられない）
        h = 640 if "hijikata" in route.request.url else 320
        route.fulfill(status=200, content_type="image/svg+xml",
                      body=f'<svg xmlns="http://www.w3.org/2000/svg" width="480" height="{h}"><rect width="480" height="{h}" fill="#888"/><circle cx="240" cy="60" r="40" fill="#fff"/></svg>')
    page = open_page(browser, route=[(WIKI_API, wiki_ok),
                                     ("https://thumb.wikimedia.org/**", thumb)])
    search_pick(page, "本能寺の変", "honnoji")
    page.wait_for_timeout(800)
    check("I1 選ぶと説明に画像が出る", page.locator("#d-fig").is_visible()
          and page.get_attribute("#d-img", "src") == "https://thumb.wikimedia.org/test/honnoji.jpg?utm_source=x", str(calls))
    cr = page.inner_text("#d-credit")
    check("I1 作者・ライセンス・コモンズへのリンクを添える", cr == "画像: 山田 太郎／CC BY-SA 4.0（ウィキメディア・コモンズ）"
          and page.get_attribute("#d-credit a", "href") == "https://commons.wikimedia.org/wiki/File:Honnoji.jpg", cr)
    check("I1 作者欄の HTML は字だけにする（中のタグを動かさない）", page.locator("#d-credit img").count() == 0
          and not page.evaluate("window.__xss || 0"))
    check("I1 画像の代わりの文字（alt）がある", page.get_attribute("#d-img", "alt") == "本能寺の変の写真")
    ex = page.inner_text("#d-extract")
    check("I9 Wikipedia の書き出しを「Wikipedia より」として出す（260 字で切って…）", page.locator("#d-wp").is_visible()
          and "Wikipedia より" in page.inner_text("#d-wp") and ex == EXTRACT[:260] + "…", ex[:30])
    check("I9 画像と書き出しは吹き出しの中に出る", page.locator(".hist-pop #d-fig").is_visible() and page.locator(".hist-pop #d-wp").is_visible())
    shot(page, "image")
    page.click(".hist-pop .leaflet-popup-close-button")
    n0 = dict(calls)
    search_pick(page, "本能寺の変", "honnoji")
    page.wait_for_timeout(600)
    check("I2 同じ場所をもう一度選んでも、問い合わせない（覚えておく）", calls == n0 and page.locator("#d-fig").is_visible(), str(calls))
    search_pick(page, "寺田屋事件", "teradaya")
    page.wait_for_timeout(800)
    check("I3 図（svg）しか無い記事は画像を出さない（書き出しは出す）", page.locator("#d-fig").is_hidden() and page.locator("#d-imgload").is_hidden()
          and page.locator("#d-wp").is_visible())
    search_pick(page, "関ヶ原の戦い", "sekigahara")
    page.wait_for_timeout(800)
    check("I8 作者欄が2度重なって来ても1つにし、「Unknown author」は作者不明と書く",
          page.inner_text("#d-credit") == "画像: 作者不明／CC BY-SA 4.0（ウィキメディア・コモンズ）", page.inner_text("#d-credit"))
    n1 = calls["commons"]
    search_pick(page, "池田屋事件", "ikedaya")
    page.wait_for_timeout(800)
    check("I11 場所の印のための地形図・白地図（svg でないもの）しか無い記事は画像を出さない（書き出しは出す。コモンズにも聞かない）",
          page.locator("#d-fig").is_hidden() and page.locator("#d-wp").is_visible() and calls["commons"] == n1, str(calls))
    names = json.loads((ROOT / "tests/e2e/data/history_locator_names.json").read_text(encoding="utf-8"))
    js = (ROOT / "history/map/history.js").read_text(encoding="utf-8")
    pat = re.search(r"const LOCATOR_MAP = /(.+)/i;", js).group(1)
    got = page.evaluate("([pat, names]) => { const r = new RegExp(pat, 'i'); return names.map(n => r.test(n)); }", [pat, names["maps"] + names["photos"]])
    check("I11 本物の名前で：白地図・地形図は全部はじき、写真・絵・合戦の図は 1 つもはじかない",
          all(got[:len(names["maps"])]) and not any(got[len(names["maps"]):]) and len(names["maps"]) >= 15 and len(names["photos"]) >= 15,
          str([n for n, g in zip(names["maps"] + names["photos"], got) if g != (n in names["maps"])]))
    for vp, cap in (((1280, 800), 170), ((390, 780), 120)):
        page.set_viewport_size({"width": vp[0], "height": vp[1]})
        search_pick(page, "土方歳三最期の地", "hijikata_end")
        page.wait_for_timeout(800)
        box = page.evaluate("""() => { const i = document.getElementById('d-img'), r = i.getBoundingClientRect(), f = document.getElementById('d-fig').getBoundingClientRect();
          return { w: r.width, h: r.height, fit: getComputedStyle(i).objectFit, fw: f.width, mid: Math.abs((r.left + r.right) / 2 - (f.left + f.right) / 2) }; }""")
        check(f"I12 縦長の写真（480×640）は切らずに全部出す（幅 {vp[0]}px。縦横の比のまま・高さ {cap}px まで・まん中）",
              page.locator(".hist-pop #d-fig").is_visible() and abs(box["w"] / box["h"] - 0.75) < 0.02 and box["h"] <= cap + 0.5 and box["h"] > cap - 2
              and box["fit"] == "contain" and box["mid"] < 1.5, str(box))
        shot(page, f"image_portrait_{vp[0]}")
        search_pick(page, "本能寺の変", "honnoji")
        page.wait_for_timeout(600)
        box = page.evaluate("() => { const r = document.getElementById('d-img').getBoundingClientRect(); return { w: r.width, h: r.height }; }")
        check(f"I12 横長の写真（480×320）も切らない（幅 {vp[0]}px）", abs(box["w"] / box["h"] - 1.5) < 0.03 and box["h"] <= cap + 0.5, str(box))
    page.set_viewport_size({"width": 1280, "height": 800})
    check("I ページのエラーが無い", not page.errors, str(page.errors))
    page.close()
    page = open_page(browser, route=[(WIKI_API, lambda r: r.fulfill(status=500, body="err"))])
    search_pick(page, "本能寺の変", "honnoji")
    page.wait_for_timeout(800)
    check("I4 異常: Wikipedia が 500 なら画像・書き出しを出さないだけ（説明は出る）", page.locator("#d-fig").is_hidden() and page.locator("#d-wp").is_hidden()
          and page.locator("#d-imgload").is_hidden() and page.inner_text("#d-desc") == BY_ID["honnoji"]["desc"] and not page.errors, str(page.errors))
    page.close()
    def commons_down(route):
        if "ja.wikipedia" in route.request.url:
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"query": {"pages": [{"title": "x", "pageimage": "A.jpg", "extract": "書き出し。"}]}}))
        else:
            route.fulfill(status=503, body="busy")
    page = open_page(browser, route=[(WIKI_API, commons_down)])
    search_pick(page, "本能寺の変", "honnoji")
    page.wait_for_timeout(800)
    check("I10 異常: コモンズだけ 503 なら、画像なしで書き出しは出す", page.locator("#d-fig").is_hidden()
          and page.inner_text("#d-extract") == "書き出し。" and not page.errors)
    page.close()
    page = open_page(browser, route=[(WIKI_API, lambda r: r.fulfill(status=200, body="<html>not json", content_type="text/html"))])
    search_pick(page, "本能寺の変", "honnoji")
    page.wait_for_timeout(800)
    check("I5 異常: 返事が JSON でなければ画像を出さない", page.locator("#d-fig").is_hidden() and page.locator("#d-imgload").is_hidden() and not page.errors)
    page.close()
    held = []
    page = open_page(browser, route=[(WIKI_API, lambda r: held.append(r))])  # 返事をしない
    search_pick(page, "本能寺の変", "honnoji")
    check("I6 読み込み中はそう書く", page.locator("#d-imgload").is_visible())
    page.wait_for_timeout(8500)
    check("I6 異常: 8 秒で返事が無ければあきらめる（説明はそのまま）", page.locator("#d-imgload").is_hidden()
          and page.locator("#d-fig").is_hidden() and page.locator("#detail").is_visible() and len(held) >= 1)
    page.close()

    def other_host(route):
        if "ja.wikipedia" in route.request.url:
            route.fulfill(status=200, content_type="application/json", body=json.dumps({"query": {"pages": [{"title": "x", "pageimage": "A.jpg"}]}}))
        else:
            route.fulfill(status=200, content_type="application/json", body=json.dumps({"query": {"pages": [{"title": "File:A.jpg", "imageinfo": [{
                "thumburl": "https://evil.example.com/a.jpg", "descriptionurl": "https://evil.example.com/"}]}]}}))
    page = open_page(browser, route=[(WIKI_API, other_host)])
    search_pick(page, "本能寺の変", "honnoji")
    page.wait_for_timeout(800)
    check("I7 異常: コモンズ以外の画像の場所は出さない", page.locator("#d-fig").is_hidden())
    page.close()

    # ---- R この場所へ行く（Google マップで経路。2026-12-19 オーナー要望）----
    for vw, vh in ((1280, 800), (390, 844)):
        page = open_page(browser, "#p=himeji", viewport=(vw, vh))
        hj = BY_ID["himeji"]
        want = f"https://www.google.com/maps/dir/?api=1&destination={hj['lat']},{hj['lng']}"
        d = page.locator(".hist-pop #d-route")
        check(f"R1 吹き出しの説明に「この場所へ行く」（{vw}px）：Google マップの経路・出発地なし・新しいタブ", d.is_visible()
              and d.get_attribute("href") == want and d.get_attribute("target") == "_blank" and "noopener" in d.get_attribute("rel"),
              str(d.get_attribute("href")))
        page.context.route("https://www.google.com/**", lambda r: r.fulfill(status=200, body="ok", content_type="text/html"))
        with page.context.expect_page() as np_:
            d.click()
        newp = np_.value
        check(f"R2 押すと新しいタブで Google マップの経路を開く（{vw}px）", newp.url == want, newp.url)
        if vw == 390:
            shot(page, "route_sp")
        newp.close()
        page.close()
    page = open_page(browser, "#p=omiya")
    search_pick(page, "寺田屋", "teradaya")
    td = BY_ID["teradaya"]
    check("R3 別の場所を選ぶと行き先も変わる", page.get_attribute("#d-route", "href").endswith(f"destination={td['lat']},{td['lng']}"))
    page.close()
    page = open_page(browser)  # 次の H4 は、何も絞っていないページで

    # ---- H4 一覧から選ぶ ----
    search_pick(page, "関ヶ原の戦い", "sekigahara")
    check("H4 説明に題・年・時代・場所・説明が出る",
          page.inner_text("#d-title") == "関ヶ原の戦い" and page.inner_text("#d-year") == "1600年"
          and page.inner_text("#d-era") == ERA["azuchi"]["name"] and page.inner_text("#d-desc") == BY_ID["sekigahara"]["desc"])
    check("H4 Wikipedia へのリンク", page.get_attribute("#d-wiki", "href") == "https://ja.wikipedia.org/wiki/%E9%96%A2%E3%83%B6%E5%8E%9F%E3%81%AE%E6%88%A6%E3%81%84"
          and page.get_attribute("#d-wiki", "rel") == "noopener")
    check("H4 説明が画面に見えている", page.evaluate("(() => { const r = document.getElementById('detail').getBoundingClientRect(); return r.top >= 0 && r.top < innerHeight - 100; })()"))
    check("H4 アドレスに #p=sekigahara", page.evaluate("location.hash") == "#p=sekigahara")
    check("H4 一覧で選んだ行に印", page.get_attribute('#list button[data-id="sekigahara"]', "aria-current") == "true")
    zc = zoom_center(page)
    check(f"H4 選ぶとその場所へ、点がばらける縮尺（{PICK_ZOOM}）まで寄る", zc[0] >= PICK_ZOOM and near(zc, BY_ID["sekigahara"]["lat"], BY_ID["sekigahara"]["lng"]), str(zc))
    check("H4 選んだ点が大きくなる（1つだけ）", page.locator("#map .hist-pin.on").count() == 1)
    check("H4 一覧で選ぶと、寄ったあと地図の上に札（名前・年）が出る", page.locator(".hist-pop").is_visible()
          and "関ヶ原の戦い" in page.inner_text(".hist-pop") and "1600年" in page.inner_text(".hist-pop"))
    shot(page, "selected")

    # ---- W Wikipedia に記事の無い場所（城山砦跡＝上杉砦。2026-12-19 オーナー指摘）----
    wreq = []
    page.on("request", lambda r: wreq.append(r.url) if WIKI_API.search(r.url) else None)
    search_pick(page, "上杉砦", "shiroyama_toride")
    page.wait_for_timeout(300)
    check("W1 「上杉砦」で探すと城山砦跡が出て、吹き出しに説明が出る", page.inner_text("#d-title") == "城山砦跡（上杉砦）"
          and "上杉憲政" in page.inner_text("#d-desc") and page.locator(".hist-pop").is_visible())
    check("W2 Wikipedia へのリンクと書き出しは出さず、出典の資料へのリンクを出す", page.locator("#d-wiki").is_hidden()
          and page.locator("#d-wp").is_hidden() and page.locator("#d-src").is_visible()
          and page.get_attribute("#d-src", "href") == BY_ID["shiroyama_toride"]["src"] and page.get_attribute("#d-src", "rel") == "noopener")
    check("W2 Wikipedia・コモンズに問い合わせない", wreq == [], str(wreq))
    check("W3 「この場所へ行く」は使える", page.get_attribute("#d-route", "href").endswith("destination=35.88306,139.40958"))
    shot(page, "no_article")
    search_pick(page, "関ヶ原の戦い", "sekigahara")
    check("W4 記事のある場所に戻すと、Wikipedia へのリンクが出て出典のリンクは消える", page.locator("#d-wiki").is_visible() and page.locator("#d-src").is_hidden())

    # ---- H5 前・次のボタンは外した（どこへ飛ぶか分からなかった。2026-12-19 オーナー指摘）・年の分からない城 ----
    page.fill("#q", "")
    page.wait_for_timeout(600)
    check("H5 「前の年の場所」「次の年の場所」は無い", page.locator("#prev, #next, .step").count() == 0
          and "前の年" not in page.inner_text("#detail"))
    page.evaluate(f"HISTORY_MAP.select('{ALL_IDS[-1]}')")
    check("H5 年の分からない城は「築城年 不明」「年代不明」", page.inner_text("#d-year") == "築城年 不明" and page.inner_text("#d-era") == "年代不明")

    # ---- H6 絞り込みで選んだものが消えたら説明を閉じる ----
    page.evaluate("HISTORY_MAP.select('dejima')")
    page.fill("#yr-from", str(pos_at(1930)))
    page.wait_for_timeout(600)
    check("H6 選んだ場所が絞り込みで消えたら説明を閉じ、#p も消す", page.locator("#detail").is_hidden() and page.evaluate("location.hash") == "")
    page.fill("#yr-from", "0")
    page.wait_for_timeout(400)

    # ---- H7 地図の点を押す ----
    page.evaluate("HISTORY_MAP.select(null)")
    page.evaluate("HISTORY_MAP.map.setView([34.985, 135.758], 13, {animate: false})")  # 京都
    page.wait_for_timeout(1000)
    zc0 = zoom_center(page)
    pins = page.eval_on_selector_all("#map .hist-pin .pin", "ps => ps.map(p => p.textContent)")
    kinds = {"城", "戦", "寺", "跡", "事"}
    check("M1 地図の点の中に種類の字が入っている", pins and set(pins) <= kinds and len(set(pins)) >= 2, str(set(pins)))
    check("M1 寄ると点の横に名前が出る（ズーム 13 以上）", page.locator("#map.names").count() == 1
          and page.locator("#map .hist-pin .nm").first.is_visible())
    click_in_map(page, "#map .hist-pin")
    page.wait_for_timeout(500)
    h = page.evaluate("location.hash")[3:]
    check("H7 地図の点を押すとその場所の説明", h in BY_ID and page.inner_text("#d-title") == BY_ID[h]["title"], h)
    check("H7 点を押すと、その点の上の吹き出しに説明（時代・年・名前・種類・説明）が出る", page.locator(".hist-pop").is_visible()
          and BY_ID[h]["title"] in page.inner_text(".hist-pop") and year_text(BY_ID[h]) in page.inner_text(".hist-pop")
          and BY_ID[h]["desc"] in page.inner_text(".hist-pop"))
    check("H7 説明は欄には出さない（吹き出しだけ。2026-12-19 オーナー要望）", page.locator("#panel #detail").count() == 0
          and page.locator(".hist-pop #d-close").is_hidden())
    pb, mb = page.locator(".hist-pop").bounding_box(), page.locator("#map").bounding_box()
    check("H7 吹き出しは地図の中に収まる（長いときは中を送る）", pb["y"] >= mb["y"] - 1 and pb["y"] + pb["height"] <= mb["y"] + mb["height"] + 1, f"{pb} {mb}")
    check("H7 点を押しても地図は動かない（札が端にかかるときだけ少し動く）", zoom_center(page)[0] == zc0[0])
    page.click(".hist-pop .leaflet-popup-close-button")
    page.wait_for_timeout(300)
    check("H7 吹き出しの × で閉じると、選んでいない状態に戻り #p も消える", page.locator("#detail").is_hidden() and page.locator(".hist-pop").count() == 0
          and page.evaluate("location.hash") == "")
    page.evaluate("HISTORY_MAP.map.setView([36.0, 138.0], 6, {animate: false})")
    page.wait_for_timeout(800)
    z0 = page.evaluate("HISTORY_MAP.map.getZoom()")
    click_in_map(page, "#map .hist-cluster")
    page.wait_for_timeout(1200)
    check("H7 数字の丸を押すと寄って、ばらける", page.evaluate("HISTORY_MAP.map.getZoom()") > z0)
    check("M1 引いた地図では名前を出さない", page.locator("#map.names").count() == 0 or page.evaluate("HISTORY_MAP.map.getZoom()") >= 13)
    glyph = page.eval_on_selector_all("#cats button .g", "gs => gs.map(g => g.textContent)")
    check("M1 種類のボタンの字（凡例）は 城・戦・寺・跡・事", glyph == ["城", "戦", "寺", "跡", "事"], str(glyph))
    check("H7 操作のあいだページのエラーが無い", not page.errors, str(page.errors))
    page.close()

    # ---- H8 共有されたアドレスで開く ----
    page = open_page(browser, "#p=dejima")
    check("H8 #p=dejima で開くと出島の説明", page.inner_text("#d-title") == "出島" and page.locator("#detail").is_visible())
    check("H8 種類のボタンと年表が見えたまま（一覧を動かさない）", page.locator('#cats button[data-cat="all"]').is_visible() and page.locator("#bands").is_visible())
    zc = zoom_center(page)
    check(f"H8 その場所にズーム {PICK_ZOOM} で止まっている（拡大の途中で止まらない）",
          zc[0] == PICK_ZOOM and near(zc, BY_ID["dejima"]["lat"], BY_ID["dejima"]["lng"], 0.01)
          and page.locator("#map .leaflet-zoom-anim").count() == 0, str(zc))
    page.close()
    castle = next(c for c in CASTLES if c["rank"] == "続日本100名城" and c["year"])
    page = open_page(browser, "#p=" + castle["id"])
    check("H8 城の共有アドレス（#p=Q…）でも開き、名城の印と年が出る", page.inner_text("#d-title") == castle["title"]
          and castle["rank"] in page.inner_text("#d-cats") and page.inner_text("#d-year") == year_text(castle), castle["id"])
    page.close()
    page = open_page(browser, "#p=../<script>")
    check("H8 異常: 知らない #p は無視して普通に開く", page.locator("#detail").is_hidden() and vis(page) == ALL_IDS and not page.errors)
    page.close()

    # ---- H9 スマホ・狭い画面 ----
    for w, h_ in ((390, 844), (320, 640)):
        page = open_page(browser, "#p=honnoji", viewport=(w, h_), real_tiles=(w == 390))
        sw = page.evaluate("document.documentElement.scrollWidth")
        box = page.locator("#map").bounding_box()
        # 種類のボタンは狭い画面では横に送る作りなので、中のボタンは除き、入れ物（#cats）の右端を見る
        right = page.evaluate("Math.max(...[...document.querySelectorAll('#panel *')].filter(e => !e.closest('#cats') || e.id === 'cats').map(e => e.getBoundingClientRect().right))")
        check(f"H9 幅{w}: 横にはみ出さない", sw <= w and right <= w + 0.5, f"scrollWidth={sw} right={right:.1f}")
        check(f"H9 幅{w}: 地図が上に 200px 以上の高さで出る", box and box["y"] < 120 and box["height"] >= 200, str(box))
        zz = page.evaluate("HISTORY_MAP.map.getZoom()")
        check(f"H9 幅{w}: 共有アドレスで開くとズーム {PICK_ZOOM}（拡大の途中で止まらない）", zz == PICK_ZOOM, str(zz))
        tb = page.locator("#yr-to").bounding_box()
        check(f"H9 幅{w}: 年表のつまみが画面の中に入っている", tb and tb["x"] >= 0 and tb["x"] + tb["width"] <= w + 0.5, str(tb))
        mh = page.locator("#map").bounding_box()["height"]
        check(f"H9 幅{w}: 共有アドレスで開くと地図の上の吹き出しに説明が出て、そのあいだ地図を大きくする（7割以上）",
              page.locator(".hist-pop #d-title").is_visible() and mh >= h_ * 0.7, f"{mh}/{h_}")
        pb = page.locator(".hist-pop").bounding_box()
        check(f"H9 幅{w}: 吹き出しが画面の中に収まる", pb["x"] >= -1 and pb["x"] + pb["width"] <= w + 1 and pb["y"] >= 0
              and pb["y"] + pb["height"] <= h_, str(pb))
        check(f"H9 幅{w}: ボタンの高さが 32px 以上", min(page.eval_on_selector_all("#cats button, #d-route",
              "bs => bs.map(b => b.getBoundingClientRect().height)")) >= 32)
        shot(page, f"sp{w}")
        hp = BY_ID["honnoji"]
        at = ("(() => { const r = document.getElementById('map').getBoundingClientRect(); const p = HISTORY_MAP.map.latLngToContainerPoint([%s, %s]);"
              " return [p.x + r.left, p.y + r.top, HISTORY_MAP.map.getZoom()]; })()") % (hp["lat"], hp["lng"])
        before = page.evaluate(at)  # 本能寺の点が画面のどこにあるか
        page.click(".hist-pop .leaflet-popup-close-button")
        page.wait_for_timeout(400)
        check(f"H9 幅{w}: 閉じると地図を元の大きさに戻す", page.locator("#map").bounding_box()["height"] < h_ * 0.6)
        after = page.evaluate(at)
        check(f"H9 幅{w}: × で閉じても地図は動かない（点が画面の同じ所に残る。2026-12-19 オーナー指摘）",
              abs(before[0] - after[0]) < 1 and abs(before[1] - after[1]) < 1 and before[2] == after[2], f"{before} → {after}")
        page.evaluate("document.getElementById('panel').scrollTop = 99999")
        search_pick(page, "出島", "dejima")
        tb = page.locator(".hist-pop #d-title").bounding_box()
        check(f"H9 幅{w}: 一覧の下の方から選んでも、吹き出しの説明が画面の中に見える", tb and 0 <= tb["y"] < h_ - 40, str(tb))
        page.close()

    # ---- U メニュー（種類・年代・言葉・一覧）を隠して地図を広く使う（2026-12-19 オーナー要望）----
    castles_n = len(ids_where(lambda p: "castle" in (p.get("cats") or [])))
    mp = """(() => { const r = document.getElementById('map').getBoundingClientRect();
      const p = HISTORY_MAP.map.latLngToContainerPoint([34.839, 134.694]);
      return [p.x + r.left, p.y + r.top, HISTORY_MAP.map.getZoom(), r.width, r.height]; })()"""
    same = lambda a, b: abs(a[0] - b[0]) < 1 and abs(a[1] - b[1]) < 1 and a[2] == b[2]
    for w, h_ in ((390, 844), (1280, 800)):
        page = open_page(browser, "?cat=castle", viewport=(w, h_))
        btn = page.locator("#panelbtn")
        check(f"U1 幅{w}: 地図の左下に「メニューを隠す」があり、メニューは出ている", btn.is_visible() and btn.inner_text() == "メニューを隠す"
              and btn.get_attribute("aria-expanded") == "true" and page.locator("#panel").is_visible())
        a = page.evaluate(mp)
        btn.click()
        page.wait_for_timeout(500)
        b = page.evaluate(mp)
        big = b[4] >= (h_ - 60) * 0.9 if w < 760 else b[3] >= w - 1
        check(f"U2 幅{w}: 押すとメニューが消え、地図が広がる（{'高さ' if w < 760 else '幅'}）", page.locator("#panel").is_hidden() and big
              and btn.get_attribute("aria-expanded") == "false", f"{a[3:]} → {b[3:]}")
        check(f"U2 幅{w}: 広げても地図の中身は動かない（点が画面の同じ所・同じズーム）", same(a, b), f"{a[:3]} → {b[:3]}")
        check(f"U3 幅{w}: 隠しているあいだ、絞っていることと件数をボタンに出す",
              btn.inner_text() == f"メニューを出す（絞り込み中 {castles_n:,} か所）" and "filtered" in (btn.get_attribute("class") or ""), btn.inner_text())
        bb = btn.bounding_box()
        check(f"U3 幅{w}: ボタンは画面の中・高さ 32px 以上", bb and bb["x"] >= 0 and bb["x"] + bb["width"] <= w and bb["y"] + bb["height"] <= h_
              and bb["height"] >= 32, str(bb))
        page.evaluate("HISTORY_MAP.select('himeji', { from: 'map' })")
        page.wait_for_timeout(500)
        c = page.evaluate(mp)
        page.click(".hist-pop .leaflet-popup-close-button")
        page.wait_for_timeout(400)
        d = page.evaluate(mp)
        check(f"U4 幅{w}: 隠したままでも点の吹き出しが出て、× で閉じても地図は動かない",
              same(c, d) and page.locator("#panel").is_hidden() and not page.errors, f"{c[:3]} → {d[:3]} {page.errors}")
        if w < 760:
            shot(page, "menu_off_sp")
        btn.click()
        page.wait_for_timeout(500)
        e = page.evaluate(mp)
        check(f"U5 幅{w}: もう一度押すとメニューが戻り、地図は元の大きさ・中身は動かない", page.locator("#panel").is_visible()
              and btn.inner_text() == "メニューを隠す" and abs(e[3] - a[3]) < 1 and abs(e[4] - a[4]) < 1 and same(d, e), f"{e}")
        page.close()
    page = open_page(browser)
    page.click("#panelbtn")
    page.wait_for_timeout(300)
    check("U3 すべて出しているときは「絞り込み中」を出さない", page.inner_text("#panelbtn") == "メニューを出す")
    page.close()

    # ---- H10 異常: 背景の地図（OpenStreetMap）が 503 ----
    page = open_page(browser, route=[(TILES, lambda r: r.fulfill(status=503, body="x"))], wait=3000)
    check("H10 異常: 背景の地図が来ないと知らせる", page.locator("#mapmsg").is_visible() and "背景の地図" in page.inner_text("#mapmsg"))
    check("H10 異常: 点と一覧は使える", shown(page) == len(ALL) and len(items(page)) > 0)
    search_pick(page, "ペリー", "perry")
    check("H10 異常: 選ぶと説明が出る", page.inner_text("#d-title") == "ペリー来航" and not page.errors)
    shot(page, "tiles_503")
    page.close()

    # ---- H11 異常: 地図の部品（Leaflet）が読めない ----
    page = open_page(browser, route=[("**/cdnjs.cloudflare.com/**", lambda r: r.abort())])
    check("H11 異常: 注入が効いている（Leaflet が無い）", page.evaluate("typeof window.L") == "undefined")
    check("H11 異常: 地図を読めないと知らせる", page.locator("#mapmsg").is_visible() and "地図を読み込めません" in page.inner_text("#mapmsg"))
    check("H11 異常: 地図が無いときはメニューを隠すボタンを出さない（一覧しか無いため）", page.locator("#panelbtn").count() == 0 and page.locator("#panel").is_visible())
    check("H11 異常: 一覧は全体から 150 件まで出し、件数も出る", items(page) == ALL_IDS[:150] and page.inner_text("#count") == f"{len(ALL):,} か所")
    search_pick(page, "原爆", "hiroshima")
    check("H11 異常: 一覧・説明は使える", page.inner_text("#d-title") == "広島への原爆投下" and not page.errors, str(page.errors))
    hs = BY_ID["hiroshima"]
    check("H11 異常: 地図が無くても「この場所へ行く」は使える", page.locator("#d-route").is_visible()
          and page.get_attribute("#d-route", "href").endswith(f"destination={hs['lat']},{hs['lng']}"))
    page.fill("#q", "")
    page.fill("#yr-from", str(pos_at(710)))
    page.fill("#yr-to", str(pos_at(794)))
    page.wait_for_timeout(500)
    check("H11 異常: 年代で絞れる", vis(page) == ids_where(lambda p: in_range(p, pos_at(710), pos_at(794))))
    shot(page, "no_leaflet")
    page.close()

    # ---- H12 異常: データが読めない ----
    page = open_page(browser, route=[("**/points.js", lambda r: r.abort())])
    check("H12 異常: 出来事のデータが無いと知らせて止まる（エラーで落ちない）",
          page.locator("#mapmsg").is_visible() and "データを読み込めません" in page.inner_text("#mapmsg") and not page.errors, str(page.errors))
    page.close()
    page = open_page(browser, route=[("**/castles.js", lambda r: r.abort())])
    check("H12 異常: 城のデータだけ読めないときは、出来事と戦いだけで使える", vis(page) == [p["id"] for p in sorted(POINTS + BATTLES, key=YEAR_KEY)] and not page.errors, str(page.errors))
    page.close()
    page = open_page(browser, route=[("**/battles.js", lambda r: r.abort())])
    check("H12 異常: 戦いのデータだけ読めないときは、出来事と城だけで使える", vis(page) == [p["id"] for p in sorted(POINTS + CASTLES, key=YEAR_KEY)] and not page.errors, str(page.errors))
    page.close()

    # ---- C 種類で絞る ----
    def pressed(page):
        return page.eval_on_selector_all("#cats button[aria-pressed=true]", "bs => bs.map(b => b.dataset.cat)")

    page = open_page(browser)
    check("C1 最初は種類「すべて」が押されている", pressed(page) == ["all"])
    counts = page.eval_on_selector_all("#cats button[data-cat]:not([data-cat=all]) .n", "ns => ns.map(n => n.textContent)")
    check("C1 種類のボタンに件数", counts == [f"{len(ids_where(lambda p, c=c: c in p['cats'])):,}" for c in CATS], str(counts))
    page.click('#cats button[data-cat="castle"]')
    page.wait_for_timeout(600)
    castles_all = ids_where(lambda p: "castle" in p["cats"])
    check("C1 全部のときに「城・城跡」を押すと城だけ", vis(page) == castles_all and pressed(page) == ["castle"], str(len(vis(page))))
    check("C1 地図の点も城だけ", shown(page) == len(castles_all))
    check("C1 アドレスに ?cat=castle", page.evaluate("location.search") == "?cat=castle")
    page.click('#cats button[data-cat="battle"]')
    page.wait_for_timeout(600)
    check("C2 「古戦場」を足すと城か古戦場のどちらか", vis(page) == ids_where(lambda p: {"castle", "battle"} & set(p["cats"])) and sorted(pressed(page)) == ["battle", "castle"])
    page.click('#cats button[data-cat="castle"]')
    page.wait_for_timeout(600)
    check("C2 もう一度押すと外れる（古戦場だけ）", vis(page) == ids_where(lambda p: "battle" in p["cats"]))
    page.click('#cats button[data-cat="battle"]')
    page.wait_for_timeout(600)
    check("C2 全部外すと「すべて」に戻る", vis(page) == ALL_IDS and pressed(page) == ["all"] and page.evaluate("location.search") == "")
    page.close()
    page = open_page(browser, url=URL + "?cat=castle,temple&era=edo")
    want = ids_where(lambda p: in_years(p, 1600, 1867) and {"castle", "temple"} & set(p["cats"]))
    check("C4 前のアドレス ?cat=castle,temple&era=edo は、江戸（1600〜1867年）として開く", vis(page) == want and sorted(pressed(page)) == ["castle", "temple"]
          and page.evaluate("location.search") == "?cat=castle,temple&from=1600&to=1867" and page.inner_text("#yr-out").startswith("江戸"),
          f"{len(vis(page))}/{len(want)} {page.evaluate('location.search')}")
    page.close()
    page = open_page(browser, url=URL + "?cat=battle&from=1500&to=1650")
    want = ids_where(lambda p: in_years(p, 1500, 1650) and "battle" in p["cats"])
    check("C4 ?cat=battle&from=1500&to=1650 で開くと、その絞り込みで出る", vis(page) == want and want and page.inner_text("#yr-out") == "1500年 〜 1650年")
    page.close()
    page = open_page(browser, url=URL + "?cat=zoo&era=<b>&from=abc")
    check("C4 異常: 知らない種類・時代・年は無視して全部で開く", vis(page) == ALL_IDS and not page.errors)
    page.close()

    # ---- G 現在地 ----
    page = open_page(browser, geo=TOKYO, wait=3000, real_tiles=True)
    zc = zoom_center(page)
    check("G1 開くと現在地を出し、その近く（ズーム 10）へ寄る", zc[0] == 10 and near(zc, TOKYO["latitude"], TOKYO["longitude"])
          and page.locator("#map path.here-dot").count() == 1, str(zc))
    check("G1 点は全部入っている（種類も年代も「すべて」）", shown(page) == len(ALL))
    page.wait_for_timeout(500)
    ids = items(page)
    def kmto(p):
        r = math.pi / 180
        h = math.sin((p["lat"] - TOKYO["latitude"]) * r / 2) ** 2 + math.cos(TOKYO["latitude"] * r) * math.cos(p["lat"] * r) * math.sin((p["lng"] - TOKYO["longitude"]) * r / 2) ** 2
        return 2 * 6371 * math.asin(math.sqrt(h))
    dist = [kmto(BY_ID[i]) for i in ids]
    check("S1 現在地が分かると、一覧は「近い順」になり距離が出る", page.locator("#sort").is_visible()
          and page.get_attribute('#sort button[data-sort="near"]', "aria-pressed") == "true" and ids and dist == sorted(dist)
          and re.search(r"[0-9.]+ km", page.inner_text("#list li:first-child")), str(dist[:3]))
    page.click('#sort button[data-sort="year"]')
    page.wait_for_timeout(300)
    ids2 = items(page)
    check("S1 「年の順」に切り替えられる", ids2 and ids2 == [i for i in ALL_IDS if i in set(ids2)]
          and page.get_attribute('#sort button[data-sort="year"]', "aria-pressed") == "true")
    page.click('#sort button[data-sort="near"]')
    page.wait_for_timeout(300)
    search_pick(page, "江戸城", "edojo")
    d = page.inner_text("#d-dist")
    check("G1 説明に現在地からの距離が出る", page.locator("#d-dist").is_visible() and re.search(r"現在地から 約[0-9.]+ km", d), d)
    shot(page, "geo_tokyo")
    page.mouse.move(400, 400)
    page.mouse.down()
    page.mouse.move(700, 600, steps=5)
    page.mouse.up()
    page.evaluate("HISTORY_MAP.map.setZoom(6, {animate: false})")
    page.click("#locbtn")
    page.wait_for_timeout(1300)
    zc = zoom_center(page)
    check("G2 地図を動かしても、現在地ボタンで現在地へ戻る（ズーム 10 以上）", zc[0] >= 10 and near(zc, TOKYO["latitude"], TOKYO["longitude"]), str(zc))
    check("G2 現在地ボタンはキーボードでも押せる（role=button・名前付き）", page.get_attribute("#locbtn", "role") == "button" and page.get_attribute("#locbtn", "aria-label") == "現在地を表示")
    page.close()

    page = open_page(browser, "#p=dejima", geo=TOKYO, wait=2500)
    zc = zoom_center(page)
    check("G3 共有アドレス（#p=）で開いたときは、現在地へ動かず出来事の場所のまま", near(zc, BY_ID["dejima"]["lat"], BY_ID["dejima"]["lng"])
          and page.locator("#map path.here-dot").count() == 1, str(zc))
    page.close()
    page = open_page(browser, url=URL + "?cat=castle&from=1500&to=1650", geo=TOKYO, wait=2500)
    zc = zoom_center(page)
    check("G3 絞り込みのアドレスで開いたときも、現在地の近くへ寄る（絞り込みで地図は動かさない）",
          zc[0] == 10 and near(zc, TOKYO["latitude"], TOKYO["longitude"]), str(zc))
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
    check("G6 異常: 位置の仕組みが無い端末でも開ける", page.evaluate("'geolocation' in navigator") is False and not page.errors and vis(page) == ALL_IDS)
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

    # ---- T トップページ（ImmersaMap のトップと同じ作り。絞り込みのボタンや一覧は置かない）----
    page = open_page(browser, url=TOP, wait=2500)
    check("T1 トップ：検索に出す（noindex が無い・canonical・説明）・題", page.locator('meta[name="robots"]').count() == 0
          and page.get_attribute('link[rel="canonical"]', "href") == "https://immersamap.github.io/history/"
          and "織田信長" in (page.get_attribute('meta[name="description"]', "content") or "")
          and page.title().startswith("日本の歴史地図"))
    cnt = {k: page.inner_text(f'[data-count="{k}"]') for k in ("all", "castle")}
    check("T1 下帯の数がデータと合う（場所の数・城の数）", cnt == {"all": f"{len(ALL):,}", "castle": f"{len(ids_where(lambda p: 'castle' in p['cats'])):,}"}, str(cnt))
    hrefs = page.eval_on_selector_all("a[href]", "as => as.map(a => a.getAttribute('href'))")
    # 2026-12-22 オーナー要望で、トップに探し方の入口（人物・テーマ・時代）を置いた。前の「絞り込むリンクは置かない」から変えた（仕様 13回目の続き）
    entry = {"./", "map/", next(h for h in hrefs if h.startswith("https://commons.wikimedia.org/"))} \
        | {"map/?q=" + urllib.parse.quote(x["name"]) for x in DATA["people"]} | {"map/?theme=" + t["id"] for t in DATA["themes"]} \
        | {"map/?era=" + e["id"] for e in DATA["eras"]}
    # 2026-12-28 オーナー要望で、城下町の図の入口（町ごと）を足した。小説の図（磐音の江戸）は入れない（docs/spec/history_town.md 24 章）
    towns = [t["id"] for t in json.loads((ROOT / "tools" / "history_towns.json").read_text(encoding="utf-8"))["towns"] if t["id"] != "iwane"]
    entry |= {"town/?town=" + t for t in towns}
    check("T1 リンクは地図・トップ・画像の出典と、探し方の入口（人物・テーマ・時代の地図、城下町の図の町）だけ", set(hrefs) <= entry and not any("iwane" in h for h in hrefs), str(sorted(set(hrefs) - entry)))
    check("T1 絞り込みのボタン（種類・年表）は置かない（入口はどれも地図へのリンク）", page.locator("#eras, .picks, #cats, button").count() == 0)
    pl = page.eval_on_selector_all("#top-people a", "as => as.map(a => [a.textContent, a.getAttribute('href')])")
    rest = page.eval_on_selector_all("#top-people-all a", "as => as.map(a => a.textContent)")
    cards = page.eval_on_selector_all("#top-themes a", "as => as.map(a => [a.getAttribute('href'), a.innerText])")
    eras = page.eval_on_selector_all("#top-eras a", "as => as.map(a => a.getAttribute('href'))")
    check("T6 入口：人物 10 人（地図の ?q=名前 へ）と、すべての人物（残りの人物が全員）",
          len(pl) == 10 and all(h == "map/?q=" + urllib.parse.quote(n) for n, h in pl)
          and sorted(rest + [n for n, _ in pl]) == sorted(x["name"] for x in DATA["people"]), str(pl[:3]))
    check("T6 入口：テーマのカードがテーマの数だけあり、種類・名前・年・場所の数を書く（地図の ?theme=id へ）",
          [c[0] for c in cards] == ["map/?theme=" + t["id"] for t in DATA["themes"]]
          and all(t["name"] in c[1] and t["kind"] in c[1] and f"{len(t['ids'])} か所" in c[1] for t, c in zip(DATA["themes"], cards)), str(cards[:2]))
    check("T6 入口：時代のボタンが時代の数だけある（?era=）", eras == ["map/?era=" + e["id"] for e in DATA["eras"]])
    check("T6 入口：近くの歴史は地図へ（現在地は地図で聞く）", page.get_attribute("#go-near", "href") == "map/")
    img_ok = page.evaluate("(() => { const i = document.querySelector('.photo img'); return i.complete && i.naturalWidth > 0; })()")
    credit = page.inner_text(".credit")
    check("T1 背景の古い日本地図が出て、出典（国立国会図書館・パブリックドメイン）を書く", img_ok and "国立国会図書館" in credit and "パブリックドメイン" in credit, credit)
    check("T1 背景の画像は 600KB 未満", all((ROOT / "history/images" / n).stat().st_size < 600_000 for n in ("sekiryu_map.jpg", "sekiryu_map_1280.jpg")))
    check("T1 画像の出どころを記録している", "国立国会図書館" in (ROOT / "tools/history_image_sources.md").read_text(encoding="utf-8"))
    check("T1 トップのエラーが無い", not page.errors, str(page.errors))
    shot(page, "top_pc")
    if LIVE:
        page.click("#open-map")
        page.wait_for_load_state("domcontentloaded")
        page.wait_for_timeout(1500)
        check("T2 「地図をひらく」で地図へ行き、全部が出ている", page.url.rstrip("/").endswith("/history/map") and vis(page) == ALL_IDS, page.url)
    else:  # file:// はフォルダへのリンクを開けないので、行き先だけ見る
        check("T2 「地図をひらく」は地図（map/）へ", page.get_attribute("#open-map", "href") == "map/")
    page.close()
    for w, h_ in ((390, 844), (320, 640)):
        page = open_page(browser, url=TOP, viewport=(w, h_), wait=2000)
        sw = page.evaluate("document.documentElement.scrollWidth")
        # テーマのカードは横にすべらせる欄の中なので、はみ出しはその欄（.cards）で見る（2026-12-22）
        right = page.evaluate("Math.max(...[...document.querySelectorAll('body *:not(.photo):not(.photo *):not(.cards *)')].map(e => e.getBoundingClientRect().right))")
        cta = page.locator("#open-map").bounding_box()
        check(f"T3 トップ 幅{w}: 横にはみ出さず、「地図をひらく」が押しやすい大きさ", sw <= w and right <= w + 0.5 and cta["height"] >= 44, f"{sw} {right:.1f} {cta}")
        if w == 390:
            shot(page, "top_sp", full_page=True)
            sl = page.evaluate("(() => { const c = document.getElementById('top-themes'); return [getComputedStyle(c).overflowX, c.scrollWidth > c.clientWidth]; })()")
            check("T6 スマホ：テーマのカードは横にすべらせる（ページは横にはみ出さない）", sl == ["auto", True], str(sl))
        page.close()
    page = open_page(browser, url=TOP, route=[("**/points.js", lambda r: r.abort()), ("**/castles.js", lambda r: r.abort())])
    check("T4 異常: データが読めなくても、地図へのリンクは使え、数は書いておいた値のまま",
          page.locator("#open-map").is_visible() and re.fullmatch(r"[\d,]+", page.inner_text('[data-count="all"]')) and not page.errors, str(page.errors))
    check("T4 異常: データが読めなくても、人物の入口（10 人）は使え、テーマ・時代の欄は隠れる",
          page.locator("#top-people a").count() == 10 and page.locator("#top-themes-box").is_hidden() and page.locator("#top-eras-box").is_hidden())
    page.close()
    page = open_page(browser, url=TOP, route=[("**/history/images/**", lambda r: r.abort())])
    check("T4 異常: 背景の画像が来なくても、文字と地図へのリンクは読める", page.locator("#open-map").is_visible() and page.locator("h1").is_visible() and not page.errors)
    page.close()
    page = open_page(browser, url=TOP, hash_="#p=dejima")
    # file:// はフォルダ（map/）を開けないので、送り先のアドレスまでを見る。公開サイトでは出島の説明まで見る
    sent = "/history/map/" in page.url and page.url.endswith("#p=dejima")
    check("T5 前のアドレス（/history/#p=…）で開くと地図へ送り、その出来事を出す",
          sent and (not LIVE or page.inner_text("#d-title") == "出島"), page.url)
    page.close()


    # ---- S 戦いの布陣と動き（2026-12-23 オーナー要望）----
    SCN = "?scene=sekigahara&step="
    UI = "window.HISTORY_SCENES_UI"
    page = open_page(browser, url=URL + SCN + "1", real_tiles=True, wait=3000)
    cur = page.evaluate(UI + ".current()")
    check("S1 ?scene=sekigahara&step=1 で開くと、場面 1 を出す", cur == {"id": "sekigahara", "step": 1, "steps": 8}
          and page.is_visible("#scene") and page.inner_text("#sc-title") == SK["steps"][0]["title"], str(cur))
    check("S1 25 隊の旗・軍ごとの道すじ 2 本と名前を描く（隊ごとの線は引かない）", len(page.evaluate(UI + ".units()")) == 25
          and page.evaluate(UI + ".lines()").count("sc-route") == 2 and "sc-move" not in page.evaluate(UI + ".lines()")
          and page.locator(".sc-origin.route").count() == 2)
    nm = page.evaluate("""[...document.querySelectorAll('.sc-unit')].map((e) => [e.querySelector('.flag b').textContent, e.querySelector('.nm').innerText])""")
    check("S1 旗には名字の 1 字、横には名前がいつも出る（引いていても）", len(nm) == 25 and all(len(f) == 1 and n.strip() for f, n in nm)
          and page.locator(".sc-unit .nm").first.is_visible(), str(nm[:3]))
    check("S1 開いているあいだは、ふつうの点を隠す", page.evaluate("HISTORY_MAP.layers().every((l) => !HISTORY_MAP.map.hasLayer(l))"))
    check("S1 地図は関ケ原の戦場（view）が全部入るように合わせ、名前の読める縮尺（14）",
          page.evaluate("HISTORY_SCENES[0].view.every((p) => HISTORY_MAP.map.getBounds().contains([HISTORY_SCENES[0].places[p].lat, HISTORY_SCENES[0].places[p].lng]))")
          and page.evaluate("HISTORY_MAP.map.getZoom()") == 14, str(page.evaluate(UI + ".view()")))
    # 印の箱は Leaflet が absolute で置く。CSS で position を変えると印がずれて並んだ（作っている途中に起きた。2026-12-23）
    pos = page.evaluate("""[...document.querySelectorAll('.sc-unit')].map((e) => getComputedStyle(e).position)""")
    check("S1 隊の印は absolute で置かれる（ずれて並ばない）", pos and all(x == "absolute" for x in pos), str(set(pos)))
    off = page.evaluate("""(() => { const m = HISTORY_MAP.map, out = [];
        document.querySelectorAll('.sc-unit').forEach((e) => { const r = e.getBoundingClientRect(), c = m.getContainer().getBoundingClientRect();
          out.push([r.left - c.left + 2, r.top - c.top + 26]); }); return out; })()""")
    want = page.evaluate("""Object.values(HISTORY_SCENES[0].steps[0].units).map((v) => { const p = HISTORY_SCENES[0].places[v[0]];
        const q = HISTORY_MAP.map.latLngToContainerPoint([p.lat, p.lng]); return [q.x, q.y]; })""")
    # 同じ場所に重なった隊は名前を縦にずらすので、横の位置と、一番上の印の縦の位置で比べる
    check("S1 旗の竿の根もとが陣の場所（地図の上の位置が座標と 2px 以内）",
          len(off) == len(want) and all(abs(a[0] - b[0]) <= 2 and abs(a[1] - b[1]) <= 2 for a, b in zip(sorted(off), sorted(want))), str(sorted(off)[:3]) + str(sorted(want)[:3]))
    check("S1 エラーが無い", not page.errors, str(page.errors))
    shot(page, "scene_sekigahara_1")
    # 次へを押しても、地図の位置とボタンの位置は変わらない（同じ所を続けて押せる。2026-12-24 オーナー指摘）
    v0 = page.evaluate(UI + ".view()")
    page.click("#sc-next")
    page.wait_for_timeout(300)
    check("S14 次へで地図を動かさない（中心・縮尺が同じ）", page.evaluate(UI + ".view()") == v0, str(v0))
    check("S2 次へで場面 2・アドレスも step=2・番号のボタンも 2", page.evaluate(UI + ".current().step") == 2 and "step=2" in page.url
          and page.get_attribute("#sc-dots li:nth-child(2) button", "aria-current") == "true" and not page.is_disabled("#sc-prev"))
    check("S2 場面 2 は攻める矢印 6 本（動きは無い）", page.evaluate(UI + ".lines()").count("sc-attack") == 6 and "sc-move" not in page.evaluate(UI + ".lines()"))
    shot(page, "scene_sekigahara_2")
    page.click("#sc-dots li:nth-child(5) button")
    page.wait_for_timeout(300)
    check("S3 番号を押すとその場面（小早川の寝返り）", page.inner_text("#sc-title") == "小早川秀秋の寝返り" and page.locator(".sc-unit.turned").count() == 2)
    page.hover(".sc-unit.turned >> nth=0", force=True)
    page.wait_for_timeout(300)
    check("S3 寝返った隊の札に「西軍から寝返り」", "西軍から寝返り" in page.inner_text(".sc-tip"), page.inner_text(".sc-tip") if page.locator(".sc-tip").count() else "")
    shot(page, "scene_sekigahara_5")
    page.click("#sc-next")
    page.wait_for_timeout(300)
    check("S4 場面 6：三成らは伊吹山の向きの矢印 3 本・討死の印", page.evaluate(UI + ".lines()").count("sc-toward") == 3
          and page.locator(".sc-unit.st-dead").count() == 3)
    page.focus("#sc-title")
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(300)
    check("S5 右の矢印キーで次の場面（島津の退き口・動き 1 本）", page.evaluate(UI + ".current().step") == 7 and page.evaluate(UI + ".lines()").count("sc-move") == 1)
    shot(page, "scene_sekigahara_7")
    page.click("#sc-next")
    page.wait_for_timeout(300)
    check("S5 最後の場面は「東軍の勝ち」で、次へは押せない", "東軍の勝ち" in page.inner_text("#sc-title") and page.is_disabled("#sc-next"))
    page.click("#sc-close")
    page.wait_for_timeout(300)
    check("S6 × で閉じると、ふつうの点に戻り、アドレスから scene が消える", page.is_hidden("#scene") and page.evaluate(UI + ".current()") is None
          and "scene=" not in page.url and page.evaluate("HISTORY_MAP.map.hasLayer(HISTORY_MAP.cluster)") and page.evaluate("HISTORY_MAP.shownMarkers()") == len(POINTS + CASTLES + BATTLES))
    check("S6 エラーが無い", not page.errors, str(page.errors))
    page.close()

    # 入口：説明の吹き出し・テーマ・探し方の案内
    page = open_page(browser, "#p=sekigahara")
    check("S7 関ヶ原の戦いの説明に「布陣と動きを見る」", page.is_visible("#d-scene"))
    page.click("#d-scene")
    page.wait_for_timeout(300)
    check("S7 押すと場面 1 から開き、説明の吹き出しは閉じる", page.evaluate(UI + ".current()") == {"id": "sekigahara", "step": 1, "steps": 8}
          and page.locator(".hist-pop").count() == 0)
    # PC では枠が右の欄（一覧）の上に重なるので、一覧は押せない（× で閉じる）。ほかから場所を選んだときは閉じる
    check("S7 PC：開いているあいだ、一覧は枠の下に隠れる", not page.locator("#list button").first.is_visible() or
          page.evaluate("(() => { const b = document.querySelector('#list button').getBoundingClientRect(); const e = document.elementFromPoint(b.left + 5, b.top + 5); return !!e.closest('#scene'); })()"))
    page.evaluate("HISTORY_MAP.select('honnoji')")
    page.wait_for_timeout(300)
    check("S7 開いたまま場所を選ぶと、布陣と動きを閉じる", page.evaluate(UI + ".current()") is None)
    check("S15 そのとき、選んだ場所がアドレスに残る（#p=）", page.evaluate("location.hash") == "#p=honnoji" and "scene" not in page.url, page.url[-40:])
    page.close()
    # 2026-12-24 の見直しで見つけた 3 件
    page = open_page(browser, url=URL + SCN + "1", geo=TOKYO, wait=2500)
    check("S15 現在地（東京）が届いても、布陣の地図は戦場のまま動かない", page.evaluate("HISTORY_MAP.state.here") is not None
          and near(zoom_center(page), 35.36, 136.47, 0.05)
          and page.evaluate("HISTORY_MAP.map.getZoom()") == 14, str(page.evaluate(UI + ".view()")))
    page.close()
    page = open_page(browser, url=URL + "?theme=sekigahara", viewport=(390, 844))
    page.click("#person-scene")
    page.wait_for_timeout(300)
    page.click("#person-scene")  # スマホでは開いたままもう一度押せる
    page.wait_for_timeout(300)
    check("S15 開いたままもう一度開いても、場面 1 から出る", page.evaluate(UI + ".current()")["step"] == 1 and len(page.evaluate(UI + ".units()")) == 25)
    page.click("#sc-close")
    page.wait_for_timeout(300)
    check("S15 そのあと閉じると、地図の点が戻る", all(page.evaluate("HISTORY_MAP.layers().map((l) => HISTORY_MAP.map.hasLayer(l))"))
          and page.evaluate("HISTORY_MAP.shownMarkers()") > 0)
    page.close()
    page = open_page(browser, "#p=honnoji")
    check("S7 場面の無い場所の説明には出さない", page.is_hidden("#d-scene"))
    page.close()
    page = open_page(browser, url=URL + "?theme=sekigahara")
    check("S8 テーマ「関ヶ原の戦い」の見出しに「関ヶ原の布陣と動きを見る」", page.is_visible("#person-scene") and page.inner_text("#person-scene") == "関ヶ原の布陣と動きを見る")
    page.click("#person-scene")
    page.wait_for_timeout(300)
    check("S8 押すと開き、アドレスに theme と scene が並ぶ", page.evaluate(UI + ".current().step") == 1 and "scene=sekigahara" in page.url)
    page.close()
    page = open_page(browser, url=URL + "?theme=boshin")
    check("S8 場面の無いテーマには出さない", page.is_hidden("#person-scene"))
    page.close()
    # 案内は検索欄が空のときだけ開く（テーマで開いたページは欄に名前が入っている）
    page = open_page(browser)
    page.click("#q")
    page.wait_for_timeout(200)
    check("S9 探し方の案内に「布陣と動き」の行", page.is_visible("#g-scenes-row") and page.eval_on_selector_all("#g-scenes button", "bs => bs.map(b => b.textContent)") == [s["name"] for s in SCENES])
    page.click("#g-scenes button")
    page.wait_for_timeout(300)
    check("S9 押すと案内を閉じて開く", page.is_hidden("#guide") and page.evaluate(UI + ".current().id") == "sekigahara")
    page.close()

    # スマホ
    page = open_page(browser, url=URL + SCN + "2", viewport=(390, 844), real_tiles=True, wait=3000)
    box = page.locator("#scene").bounding_box()
    mb = page.locator("#mapbox").bounding_box()
    check("S10 スマホ 390px：説明の枠は画面に入りきり、地図は高くなる", box["x"] >= 0 and box["x"] + box["width"] <= 390 and box["y"] + box["height"] <= mb["y"] + mb["height"]
          and mb["height"] > 844 * 0.7 and page.evaluate("document.documentElement.scrollWidth") <= 390, f"{box} {mb}")
    vis_units = page.evaluate("""(() => { const s = document.getElementById('scene').getBoundingClientRect(), m = HISTORY_MAP.map.getContainer().getBoundingClientRect();
        return [...document.querySelectorAll('.sc-unit.st-fight')].filter((e) => { const r = e.getBoundingClientRect();
          return r.top >= m.top && r.bottom <= s.top && r.left >= m.left && r.right <= m.right; }).length; })()""")
    check("S10 スマホ：場面 2 で戦っている隊は、説明の枠に隠れずに見える", vis_units == page.locator(".sc-unit.st-fight").count(), str(vis_units))
    shot(page, "scene_sekigahara_sp_2")
    page.close()


    for vp, label in (((1280, 800), "PC"), ((390, 844), "スマホ")):
        page = open_page(browser, url=URL + SCN + "1", viewport=vp, wait=1500)
        v0, seen = page.evaluate(UI + ".view()"), set()
        for _ in range(7):
            bb = page.locator("#sc-next").bounding_box()
            seen.add((round(bb["x"]), round(bb["y"])))
            page.click("#sc-next")
            page.wait_for_timeout(150)
        check(f"S14 {label}：場面 1〜8 で次へのボタンはいつも同じ位置・地図も動かない", len(seen) == 1 and page.evaluate(UI + ".view()") == v0, str(seen))
        if label == "PC":
            sb, mb = page.locator("#scene").bounding_box(), page.locator("#map").bounding_box()
            check("S14 PC：説明の枠は地図に重ねず、右の欄の上に置く", sb["x"] >= mb["x"] + mb["width"] - 1, f"{sb} {mb}")
        page.close()

    # ---- S16 ほかの 5 つの戦い（2026-12-25）：どれも開けて、全部の場面を送れる ----
    for i, sc in enumerate(SCENES[1:], 1):
        sid = sc["id"]
        page = open_page(browser, url=URL + "?scene=" + sid + "&step=1", real_tiles=bool(SHOTS), wait=3000 if SHOTS else 1500)
        cur = page.evaluate(UI + ".current()")
        check(f"S16 {sid}：?scene= で開くと場面 1 を出し、隊の旗が全部出る", cur == {"id": sid, "step": 1, "steps": len(sc["steps"])}
              and len(page.evaluate(UI + ".units()")) == len(sc["units"]) and page.inner_text("#sc-name") == sc["name"] + "（" + sc["date"] + "）", str(cur))
        check(f"S16 {sid}：地図は戦場（view）が全部入るように合わせる",
              page.evaluate(f"HISTORY_SCENES[{i}].view.every((p) => HISTORY_MAP.map.getBounds().contains([HISTORY_SCENES[{i}].places[p].lat, HISTORY_SCENES[{i}].places[p].lng]))"),
              str(page.evaluate(UI + ".view()")))
        check(f"S16 {sid}：出典は名前つきのリンクで出る（アドレスをそのまま出さない）",
              page.eval_on_selector_all("#sc-src a", "as => as.map(a => [a.textContent, a.getAttribute('href')])") == [[u["name"], u["url"]] for u in sc["sources"]])
        # 同じ場所に何隊もいるとき、名前が重ならない（最後の 1 隊しか読めなかった。2026-12-25）
        over = page.evaluate("""(() => { const r = [...document.querySelectorAll('.sc-unit .nm')].map((e) => e.getBoundingClientRect()).filter((x) => x.width);
            let n = 0; for (let a = 0; a < r.length; a++) for (let b = a + 1; b < r.length; b++) {
              const w = Math.min(r[a].right, r[b].right) - Math.max(r[a].left, r[b].left), h = Math.min(r[a].bottom, r[b].bottom) - Math.max(r[a].top, r[b].top);
              if (w > 4 && h > 6) n++; } return n; })()""")
        check(f"S16 {sid}：隊の名前どうしが重ならない", over == 0, str(over))
        # 名前が、ほかの場所の旗にかぶらない（鳴海城の「岡部」が善照寺砦の旗の下に入った。場所の label: "left" で左に出す。2026-12-25）
        cov = page.evaluate("""(() => { const us = [...document.querySelectorAll('.sc-unit')].map((e) => ({ n: e.querySelector('.nm').getBoundingClientRect(), f: e.querySelector('.flag b').getBoundingClientRect() }));
            let n = 0; us.forEach((a, i) => us.forEach((b, j) => { if (i === j || !a.n.width) return;
              const w = Math.min(a.n.right, b.f.right) - Math.max(a.n.left, b.f.left), h = Math.min(a.n.bottom, b.f.bottom) - Math.max(a.n.top, b.f.top);
              if (w > 3 && h > 5) n++; })); return n; })()""")
        check(f"S16 {sid}：隊の名前が、ほかの隊の旗にかぶらない", cov == 0, str(cov))
        shot(page, f"scene_{sid}_1")
        v0, titles = page.evaluate(UI + ".view()"), [page.inner_text("#sc-title")]
        for n in range(1, len(sc["steps"])):
            page.click("#sc-next")
            page.wait_for_timeout(150)
            titles.append(page.inner_text("#sc-title"))
            if n in (2, len(sc["steps"]) - 1):
                shot(page, f"scene_{sid}_{n + 1}")
        want = [st["title"] + ("（" + st["result"] + "）" if st.get("result") else "") for st in sc["steps"]]
        check(f"S16 {sid}：終わりの場面まで送れて、地図は動かず、旗の数も変わらない", titles == want and page.evaluate(UI + ".view()") == v0
              and len(page.evaluate(UI + ".units()")) == len(sc["units"]) and page.is_disabled("#sc-next"), str(titles[-1]))
        check(f"S16 {sid}：エラーが無い", not page.errors, str(page.errors))
        page.close()
    # 説明の吹き出しから開く（points：同じ戦いの 2 つ目の点）
    for pid, sid in (("kawanakajima", "kawanakajima"), ("Q2530449", "tennoji"), ("chausuyama", "tennoji")):
        page = open_page(browser, "#p=" + pid, wait=1500)
        ok = page.is_visible("#d-scene")
        if ok:
            page.click("#d-scene")
            page.wait_for_timeout(300)
        check(f"S16 {pid} の説明の「布陣と動きを見る」から {sid} が開く", ok and page.evaluate(UI + ".current().id") == sid and not page.errors, str(page.errors))
        page.close()
    page = open_page(browser, url=URL + "?theme=honnoji", wait=1500)
    check("S16 テーマ「本能寺の変」の見出しに「山崎の布陣と動きを見る」", page.is_visible("#person-scene") and page.inner_text("#person-scene") == "山崎の布陣と動きを見る",
          page.inner_text("#person-scene"))
    page.close()
    # スマホ：説明の枠に隊の旗が隠れない（大坂。地図がいちばん縦に長い）
    page = open_page(browser, url=URL + "?scene=tennoji&step=1", viewport=(390, 844), real_tiles=bool(SHOTS), wait=3000 if SHOTS else 1500)
    # 見るのは、地図を合わせる範囲（view）の中にいる隊。家康の出発地の平野は、わざと範囲の外にしてある
    hid = page.evaluate("""(() => { const s = document.getElementById('scene').getBoundingClientRect(), sc = HISTORY_SCENES.find((x) => x.id === 'tennoji'), m = HISTORY_MAP.map;
        return Object.values(sc.steps[0].units).filter((v) => sc.view.indexOf(v[0]) >= 0).filter((v) => { const p = sc.places[v[0]];
          const q = m.latLngToContainerPoint([p.lat, p.lng]), c = m.getContainer().getBoundingClientRect(); return c.top + q.y > s.top || q.y < 26 || q.x < 0 || q.x > c.width; }).length; })()""")
    check("S16 スマホ：大坂の場面 1 で、戦場の隊の旗が説明の枠の下に隠れない", hid == 0 and len(page.evaluate(UI + ".units()")) == 9, str(hid))
    shot(page, "scene_tennoji_sp_1")
    page.close()

    # 異常
    page = open_page(browser, url=URL + "?scene=nothing&step=3")
    check("S11 異常: 無い場面の名前は開かず、アドレスから消す", page.evaluate(UI + ".current()") is None and "scene=" not in page.url and not page.errors, page.url)
    page.close()
    for q, want_step in (("99", 8), ("abc", 1), ("0", 1), ("-3", 1)):
        page = open_page(browser, url=URL + SCN + q, wait=1200)
        check(f"S11 異常: step={q} は {want_step} に丸める", page.evaluate(UI + ".current().step") == want_step and not page.errors, str(page.errors))
        page.close()
    page = open_page(browser, "#p=sekigahara", route=[("**/history/scenes.js", lambda r: r.abort())])
    check("S12 異常: 場面のデータが読めなくても、地図はふだんどおり（入口を出さない・エラー無し）",
          page.is_hidden("#d-scene") and page.is_hidden("#g-scenes-row") and vis(page) and not page.errors, str(page.errors))
    page.close()
    # H11 と同じく CDN をまとめて止める（Leaflet だけ止めると、数字の丸の部品が L を探して落ちる。部品どうしの話で、ページの不具合ではない）
    page = open_page(browser, url=URL + SCN + "3", route=[("**/cdnjs.cloudflare.com/**", lambda r: r.abort())])
    check("S13 異常: 地図の部品が読めなくても、場面の説明は読め、前・次で送れる",
          page.is_visible("#scene") and page.inner_text("#sc-title") == SK["steps"][2]["title"] and not page.errors, str(page.errors))
    page.click("#sc-next")
    check("S13 異常: 地図なしでも次の場面へ", page.inner_text("#sc-title") == SK["steps"][3]["title"])
    page.close()

    # ---- H13 リンクは日本語トップのボタンだけ・サイトマップに入れる（2026-12-22 オーナーの依頼で変えた。前は「リンク無し・サイトマップに入れない」） ----
    linked = [str(f.relative_to(ROOT)) for f in ROOT.rglob("*.html")
              if "history/" not in str(f.relative_to(ROOT)) and ".venv" not in f.parts and "docs" not in f.parts and ".claude" not in f.parts and "tools" not in f.parts
              and re.search(r'href="[^"]*history/', f.read_text(encoding="utf-8", errors="ignore"))]
    # tools/.cache は道具が取ってきたよそのページの控え（.gitignore 済みで配信しない）。サイトのページではないので数えない
    # （神社の出典の確かめで控えができ、このテストが落ちた。2026-12-25）
    # 2026-12-24 オーナーの依頼でトップのボタンを外した（検索に出す設定・サイトマップはそのまま）
    check("H13 ほかのページから /history/ へのリンクが無い", linked == [], str(linked))
    sm = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    check("H13 サイトマップにトップと地図が入っている（絞り込みのアドレスは入れない）",
          "<loc>https://immersamap.github.io/history/</loc>" in sm and "<loc>https://immersamap.github.io/history/map/</loc>" in sm
          and "history/map/?" not in sm)
    check("H13 robots.txt で /history/ を止めていない", "Disallow: /history" not in (ROOT / "robots.txt").read_text(encoding="utf-8"))
    browser.close()

n = sum(ok for _, ok in results)
print(f"{n}/{len(results)} PASS")
sys.exit(0 if n == len(results) else 1)
