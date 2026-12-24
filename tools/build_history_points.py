#!/usr/bin/env python3
"""日本の歴史地図（/history/）のデータを作る。

入力: tools/history_points.tsv（手で書く。1行1つの出来事）
出力: history/points.js（window.HISTORY = {...}。file:// でも読めるように JSON でなく JS にする）

使い方:
  python3 tools/build_history_points.py              # 確かめて history/points.js を書く
  python3 tools/build_history_points.py --offline    # Wikipedia に問い合わせない（形の検査だけ）
  python3 tools/build_history_points.py --fill       # 緯度経度が空の行を Wikidata の座標で埋めて表に書き戻す

足すとき: 城・寺社など記事に座標がある場所は、lat・lng を空にして --fill で埋める（手で打つより間違いが少ない）。
  埋めた座標は表に残るので、そのあとは --offline でも作れる。

確かめること（1つでも引っかかったら書き出さない）:
  - 列の数・id の重複・時代のキー・年が時代の範囲に入るか・緯度経度が日本の中か・説明の長さ
  - article（日本語版 Wikipedia の記事名）が実在するか（リダイレクトは可）
  - coord_article の記事の Wikidata の座標と、表の座標の離れ方。WARN_KM を超えたら警告、ERROR_KM を超えたら止める
    （表の座標は手で書いたもの、記事の座標は別の出どころ。2つが合っていれば打ち間違いではない）
離れ方の一覧は tools/.cache/history_coord_diff.tsv に書く。
"""
import argparse
import csv
import json
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "tools" / "history_points.tsv"
OUT = ROOT / "history" / "points.js"
CASTLES_SRC = ROOT / "tools" / "history_castles.tsv"   # tools/build_history_castles.py で作る
CASTLES_OUT = ROOT / "history" / "castles.js"
CASTLE_COLUMNS = ["qid", "title", "place", "lat", "lng", "year", "approx", "rank", "wiki", "desc"]
CASTLE_MIN = 1000  # これより少なければ表が壊れているとみなす
BATTLES_SRC = ROOT / "tools" / "history_battles.tsv"   # tools/build_history_battles.py で作る
BATTLES_OUT = ROOT / "history" / "battles.js"
BATTLE_COLUMNS = ["qid", "title", "place", "lat", "lng", "year", "approx", "wiki", "desc"]
BATTLE_MIN = 150  # これより少なければ表が壊れているとみなす
DIFF = ROOT / "tools" / ".cache" / "history_coord_diff.tsv"
API = "https://ja.wikipedia.org/w/api.php"
WIKIDATA = "https://www.wikidata.org/w/api.php"
PAUSE_SEC = 2  # 問い合わせの間をあける（Wikimedia の決まり。続けて投げると 429）
USER_AGENT = "immersamap-history-map/1.0 (https://immersamap.github.io/)"
TIMEOUT_SEC = 30
RETRIES = 3
BACKOFF_SEC = [5, 15, 45]
WARN_KM = 2.0
ERROR_KM = 20.0
DESC_MAX = 110
JP_BOUNDS = (20.0, 46.0, 122.0, 154.0)  # 南・北・西・東

# 時代（年は西暦。終わりの年はその時代に含む。境目の年は両方に入れてよい）
ERAS = [
    ("kyusekki", "旧石器", -40000, -14000, "#7a6a58"),
    ("jomon", "縄文", -14000, -900, "#a0522d"),
    ("yayoi", "弥生", -1000, 250, "#c47f2c"),
    ("kofun", "古墳", 250, 592, "#9a8a1c"),
    ("asuka", "飛鳥", 592, 710, "#5f8a2a"),
    ("nara", "奈良", 710, 794, "#2e8b57"),
    ("heian", "平安", 794, 1185, "#1f8a8a"),
    ("kamakura", "鎌倉", 1185, 1333, "#2a73a8"),
    ("muromachi", "室町", 1333, 1573, "#3f5fbf"),
    ("azuchi", "安土桃山", 1573, 1603, "#6a4fc0"),
    ("edo", "江戸", 1600, 1868, "#8e44ad"),
    ("meiji", "明治", 1868, 1912, "#b0408a"),
    ("taisho", "大正", 1912, 1926, "#c43d5e"),
    ("showa", "昭和", 1926, 1989, "#c8463a"),
    ("heisei", "平成・令和", 1989, 2100, "#d06a1a"),
]
ERA_RANGE = {e[0]: (e[2], e[3]) for e in ERAS}
# 種類（1つの点がいくつ持ってもよい。画面の並びはこの順）
CATS = [
    ("castle", "城・城跡"),
    ("battle", "古戦場"),
    ("temple", "寺社"),
    ("site", "遺跡・史跡"),
    ("incident", "事件・災害"),
]
CAT_IDS = {c[0] for c in CATS}
# 旅（人物で探したとき、その旅の場所を旅の順に線で結ぶ）。人物・年・月日（md）の幅で場所を決める。
# 番号だけでは「どう回ったか」が分からなかった（2026-12-22 オーナー要望。日付は曾良旅日記）
# テーマ（旅・戦争・出来事のまとまり）。名前（か別名）で探すか ?theme=<id> で開くと、ids の場所を ids の順の番号で出す。
# 場所は手で並べる（年と種類だけで拾うと、同じ年の関係ない戦いまで入る）。順は起きた順。trips の旅は線も引く（2026-12-22 オーナー要望）
# 並びは時代の順（トップのカード・探し方の案内に出る順）。ids は出来事の id・城と戦いの Wikidata の番号。ids を空にして trips を書くと、旅の場所をそのまま使う
THEME_KINDS = ("旅", "戦争", "出来事")
THEMES = [
    {"id": "genpei", "kind": "戦争", "name": "源平合戦", "aliases": ["治承・寿永の乱", "源平の戦い"], "years": "1180–1185",
     "desc": "以仁王の挙兵から壇ノ浦まで、源氏と平氏が全国で戦った内乱。起きた順に番号で示す。",
     "ids": ["Q1887494", "Q2888010", "Q11626398", "Q650507", "Q11647758", "Q11378826", "Q1116528", "Q2890114", "Q11543398",
             "Q3142821", "Q11613955", "kurikara", "Q11490831", "Q2889980", "Q3485893", "Q2889349", "Q3090571", "Q2888057",
             "Q2237381", "Q11356996", "ichinotani", "Q2888964", "Q11621127", "yashima", "Q11490895", "dannoura"], "trips": []},
    {"id": "genko", "kind": "戦争", "name": "元寇", "aliases": ["文永の役", "弘安の役", "蒙古襲来"], "years": "1274・1281",
     "desc": "元（モンゴル）と高麗の軍が2度、九州に攻めてきた。文永の役（1274年）と弘安の役（1281年）。起きた順に番号で示す。",
     "ids": ["genko1_komoda", "genko2_iki", "genko3_hakata", "genko", "genko4_shikanoshima", "genko5_seto", "genko6_takashima"], "trips": []},
    {"id": "honnoji", "kind": "出来事", "name": "本能寺の変", "aliases": ["中国大返し", "伊賀越え", "神君伊賀越え"], "years": "1582",
     "desc": "1582年6月2日、明智光秀が織田信長を討った。家康は堺から三河へ逃げ帰り、秀吉は備中高松から引き返して山崎で光秀を破った。",
     "ids": ["honnoji", "iga1_sakai", "iga2_ujitawara", "iga3_ogawa", "iga4_tsuge", "iga5_kabuto", "iga6_ohama", "iga7_okazaki",
             "bitchutakamatsu", "oogaeshi2_numa", "oogaeshi3_himeji", "oogaeshi4_hyogo", "oogaeshi5_amagasaki", "yamazaki"],
     "trips": ["伊賀越え", "中国大返し"]},
    {"id": "sekigahara", "kind": "戦争", "name": "関ヶ原の戦い", "aliases": ["関ケ原の戦い", "関ヶ原合戦"], "years": "1600",
     "desc": "1600年、徳川家康の東軍と石田三成らの西軍の争い。関ヶ原の本戦の前後に、各地の城でも戦いがあった。起きた順に番号で示す。",
     "ids": ["Q3275284", "Q7510439", "Q7510398", "Q11556971", "Q11142254", "Q11604415", "Q4871100", "Q17191631", "Q11390930",
             "Q7510547", "Q11585393", "Q4871499", "sekigahara", "Q17239418", "Q17213245"], "trips": []},
    {"id": "osaka", "kind": "戦争", "name": "大坂の陣", "aliases": ["大坂冬の陣", "大坂夏の陣", "大阪の陣"], "years": "1614–1615",
     "desc": "徳川家康が豊臣秀頼の大坂城を攻めた戦い。冬の陣（1614年）と夏の陣（1615年）で、豊臣氏が滅んだ。起きた順に番号で示す。",
     "ids": ["Q2274112", "Q2274135", "Q10909384", "sanadamaru", "Q687349", "Q1002716", "Q10892144", "Q2530449", "chausuyama"], "trips": []},
    {"id": "okunohosomichi", "kind": "旅", "name": "おくのほそ道", "aliases": ["奥の細道"], "years": "1689",
     "desc": "1689年、松尾芭蕉が弟子の曾良と江戸の深川を出て、東北・北陸を回り大垣まで歩いた約150日の旅。",
     "ids": [], "trips": ["おくのほそ道"]},
    {"id": "boshin", "kind": "戦争", "name": "戊辰戦争", "aliases": ["箱館戦争", "会津戦争"], "years": "1868–1869",
     "desc": "新政府軍と旧幕府軍の内戦。鳥羽・伏見から江戸・北関東・東北を経て、箱館の五稜郭まで。起きた順に番号で示す。",
     "ids": ["toba", "Q715567", "edokaijo", "Q715579", "Q11579958", "ueno", "Q11390454", "Q11504593", "Q2890628", "aizu",
             "Q11652037", "Q2889525", "Q11529870", "Q2890606", "Q11371765", "hijikata_end", "goryokaku"], "trips": []},
    {"id": "seinan", "kind": "戦争", "name": "西南戦争", "aliases": ["西南の役"], "years": "1877",
     "desc": "1877年、西郷隆盛を立てた鹿児島の士族が起こした、日本で最後の内戦。熊本城から城山まで、起きた順に番号で示す。",
     "ids": ["seinan1_kumamoto", "seinan2_ueki", "taharazaka", "seinan4_mifune", "seinan5_hitoyoshi", "seinan6_wadagoe",
             "seinan7_enodake", "shiroyama"], "trips": []},
]
THEME_MIN = 3  # これより場所の少ないテーマは作らない
TRIP_HOP_KM = 250  # 旅の隣の場所どうしがこれより離れていたら座標か月日の間違い
TRIPS = [
    {"person": "松尾芭蕉", "name": "おくのほそ道", "year": 1689, "from": 327, "to": 821,
     "label": "1689年3月27日 深川 → 8月21日 大垣"},
    # 1582 年の 2 つの旅（日付は Wikipedia「中国大返し」「伊賀越え」。説の分かれる日は説明に書く。2026-12-22）
    {"person": "豊臣秀吉", "name": "中国大返し", "year": 1582, "from": 604, "to": 613,
     "label": "1582年6月4日ごろ 備中高松 → 6月13日 山崎"},
    {"person": "徳川家康", "name": "伊賀越え", "year": 1582, "from": 602, "to": 605,
     "label": "1582年6月2日 堺 → 6月5日ごろ 岡崎"},
]
YEAR_WARN = 15  # 城の年と Wikidata の創設（P571）がこれより離れたら警告
COLUMNS = ["id", "year", "approx", "era", "cats", "title", "place", "lat", "lng", "article", "coord_article", "desc", "people", "rank", "source", "md"]
# md: 同じ年の場所の順（月日 MMDD、並べるだけで画面には出さない。おくのほそ道は旧暦の日付。同じ年の中で暦をそろえる）。芭蕉の 1689 年の旅が名前の順に並んだ（2026-12-20）
# source: Wikipedia に記事が無い場所（小さな砦跡など）の出典の URL（自治体・国の資料）。article を空にするときは必ず書く（2026-12-19）  # rank: 日本100名城・続日本100名城（城の表と同じ印）
# 人物（「坂本龍馬」と探すと、その人に関わる場所をまとめて出す）。名前 → 別の呼び方。
# 表の people 列には、ここにある名前だけを書く（カンマ区切り）
PEOPLE = {
    "卑弥呼": [],
    "聖徳太子": ["厩戸王", "厩戸皇子"],
    "空海": ["弘法大師"],
    "菅原道真": [],  # 「道真」だけだと太田道真の城が出る
    "平清盛": ["清盛"],
    "源頼朝": ["頼朝"],
    "源義経": ["義経", "牛若丸"],
    "足利尊氏": ["尊氏"],
    "楠木正成": ["楠公"],
    "武田信玄": ["信玄", "武田晴信"],
    "上杉謙信": ["謙信", "長尾景虎"],
    "織田信長": ["信長"],
    "明智光秀": ["光秀"],
    "豊臣秀吉": ["秀吉", "羽柴秀吉", "木下秀吉", "木下藤吉郎", "太閤"],
    "徳川家康": ["家康"],
    "伊達政宗": ["政宗", "独眼竜"],
    "真田信繁": ["真田幸村", "幸村"],  # 「真田」だけだと真田氏の城が出る
    "松尾芭蕉": ["芭蕉"],
    "吉田松陰": ["松陰"],
    "高杉晋作": ["晋作"],
    "坂本龍馬": ["龍馬", "竜馬", "坂本竜馬"],
    "新選組": ["新撰組", "近藤勇", "沖田総司"],
    "土方歳三": ["歳三"],
    "勝海舟": ["勝麟太郎"],
    "徳川慶喜": ["慶喜"],
    "西郷隆盛": ["西郷どん"],
    "中大兄皇子": ["天智天皇"],
    "聖武天皇": [],
    "鑑真": [],
    "坂上田村麻呂": ["田村麻呂"],
    "最澄": ["伝教大師"],
    "平将門": ["将門"],
    "紫式部": [],
    "法然": [],
    "栄西": [],
    "親鸞": [],
    "道元": [],
    "北条時宗": [],  # 「時宗」だけだと宗派の名前に当たる
    "足利義満": ["義満"],
    "加藤清正": ["清正"],
    "前田利家": ["利家"],
    "石田三成": ["三成"],
    "大石内蔵助": ["大石良雄"],
    "井伊直弼": ["直弼"],  # 「西郷」だけだと西郷氏の城が出る
    # 文化・学問の人（2026-12-19 オーナー要望「葛飾北斎や松尾芭蕉は無いのか」）
    "世阿弥": [],
    "雪舟": [],
    "千利休": ["利休"],
    "宮本武蔵": [],  # 「武蔵」だけだと武蔵国の城が出る
    "近松門左衛門": ["近松"],
    "本居宣長": ["宣長"],
    "杉田玄白": ["玄白"],
    "伊能忠敬": ["忠敬"],
    "葛飾北斎": ["北斎"],
    "小林一茶": ["一茶"],
    "歌川広重": ["安藤広重", "広重"],
    "シーボルト": [],
    "緒方洪庵": ["洪庵"],
    "福沢諭吉": ["福澤諭吉", "諭吉"],
    "正岡子規": ["子規"],
    "夏目漱石": ["漱石"],
    "宮沢賢治": ["宮澤賢治"],  # 「賢治」だけだと柳本賢治の城が出る
    "野口英世": ["英世"],
}


def read_rows():
    with SRC.open(encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        if reader.fieldnames != COLUMNS:
            raise SystemExit(f"列が違う: {reader.fieldnames}")
        return list(reader)


def check_shape(rows, allow_blank_coord=False):
    errors, seen = [], set()
    for n, r in enumerate(rows, start=2):
        where = f"{SRC.name}:{n} {r.get('id')}"
        if None in r.values() or None in r:
            errors.append(f"{where}: 列の数が違う")
            continue
        if not r["id"] or r["id"] in seen:
            errors.append(f"{where}: id が空か重複")
        seen.add(r["id"])
        cats = r["cats"].split(",")
        if not r["cats"] or any(c not in CAT_IDS for c in cats) or len(set(cats)) != len(cats):
            errors.append(f"{where}: 種類 {r['cats']} が違う（{', '.join(sorted(CAT_IDS))} をカンマで）")
        if allow_blank_coord and not r["lat"] and not r["lng"]:
            r = dict(r, lat="35", lng="135")  # 埋める前の形の検査だけ
        try:
            year, lat, lng = int(r["year"]), float(r["lat"]), float(r["lng"])
        except ValueError:
            errors.append(f"{where}: 年・緯度・経度が数でない")
            continue
        if r["era"] not in ERA_RANGE:
            errors.append(f"{where}: 時代のキー {r['era']} が無い")
        else:
            lo, hi = ERA_RANGE[r["era"]]
            if not lo <= year <= hi:
                errors.append(f"{where}: {year} 年は {r['era']}（{lo}〜{hi}）の外")
        if r["approx"] not in ("0", "1"):
            errors.append(f"{where}: approx は 0 か 1")
        s, nth, w, e = JP_BOUNDS
        if not (s <= lat <= nth and w <= lng <= e):
            errors.append(f"{where}: 座標が日本の外 {lat},{lng}")
        for k in ("title", "place", "desc"):
            if not r[k].strip():
                errors.append(f"{where}: {k} が空")
        if not r["article"].strip() and not r["source"].strip():
            errors.append(f"{where}: article も source も空（記事が無い場所は出典の URL を書く）")
        if r["md"] and not re.fullmatch(r"(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])", r["md"]):
            errors.append(f"{where}: md は月日の 4 桁（{r['md']}）")
        if r["source"] and not re.fullmatch(r"https://[^\s\"'<>]+", r["source"]):
            errors.append(f"{where}: source は https:// で始まる URL（{r['source']}）")
        if r["rank"] not in ("", "日本100名城", "続日本100名城"):
            errors.append(f"{where}: 名城の印 {r['rank']} が違う")
        bad = [x for x in r["people"].split(",") if x and x not in PEOPLE]
        if bad:
            errors.append(f"{where}: 人物 {','.join(bad)} が PEOPLE に無い")
        if len(r["desc"]) > DESC_MAX:
            errors.append(f"{where}: 説明が長い（{len(r['desc'])} 字 > {DESC_MAX}）")
    return errors


def api(endpoint, params):
    params = {**params, "format": "json", "formatversion": "2"}
    url = endpoint + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    last = None
    for i in range(RETRIES):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as res:
                return json.load(res)
        except urllib.error.HTTPError as e:
            last = e
            if (e.code == 429 or e.code >= 500) and i < RETRIES - 1:
                wait = int(e.headers.get("Retry-After") or BACKOFF_SEC[i])
                print(f"Wikipedia {e.code}。{wait}秒待ってやり直す（{i + 1}/{RETRIES}）", file=sys.stderr)
                time.sleep(wait)
                continue
            if e.code == 429 or e.code >= 500:
                break
            raise
        except (urllib.error.URLError, TimeoutError) as e:
            last = e
            if i == RETRIES - 1:
                break
            print(f"接続できない: {e}。{BACKOFF_SEC[i]}秒待ってやり直す（{i + 1}/{RETRIES}）", file=sys.stderr)
            time.sleep(BACKOFF_SEC[i])
    raise RuntimeError(f"Wikipedia から取得できなかった: {last}")


def lookup(titles):
    """記事名 → (あるか, 座標 or None)。リダイレクトは辿る。

    座標は Wikidata の位置（P625）。日本語版 Wikipedia の記事の座標（GeoData）は入っていないことが多い。
    """
    out, qids, years = {}, {}, {}
    titles = sorted(set(titles))
    for i in range(0, len(titles), 40):
        chunk = titles[i:i + 40]
        data = api(API, {"action": "query", "prop": "pageprops", "ppprop": "wikibase_item", "redirects": "1",
                         "titles": "|".join(chunk)})
        q = data.get("query", {})
        alias = {}
        for key in ("normalized", "redirects"):
            for m in q.get(key, []):
                alias[m["from"]] = m["to"]
        pages = {p["title"]: p for p in q.get("pages", [])}
        for t in chunk:
            final = t
            for _ in range(3):
                final = alias.get(final, final)
            p = pages.get(final)
            if p is None or p.get("missing") or p.get("invalid"):
                out[t] = (False, None, None)
                continue
            out[t] = (True, None, None)
            qid = p.get("pageprops", {}).get("wikibase_item")
            if qid:
                qids[t] = qid
        time.sleep(PAUSE_SEC)
    ids = sorted(set(qids.values()))
    coords = {}
    for i in range(0, len(ids), 40):
        data = api(WIKIDATA, {"action": "wbgetentities", "props": "claims", "ids": "|".join(ids[i:i + 40])})
        for qid, ent in data.get("entities", {}).items():
            for c in ent.get("claims", {}).get("P571", []):
                t = c.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("time", "")
                if t[:1] in "+-" and t[1:5].isdigit():
                    years[qid] = int(t[:5])
                    break
            for c in ent.get("claims", {}).get("P625", []):
                v = c.get("mainsnak", {}).get("datavalue", {}).get("value")
                if v and c.get("rank") != "deprecated":
                    coords[qid] = (v["latitude"], v["longitude"])
                    break
        time.sleep(PAUSE_SEC)
    for t, qid in qids.items():
        out[t] = (True, coords.get(qid), years.get(qid))
    return out


def km(a, b):
    r = 6371.0
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def check_wiki(rows):
    errors, warns, diff = [], [], []
    found = lookup([r["article"] for r in rows if r["article"]] + [r["coord_article"] for r in rows if r["coord_article"]])
    for r in rows:
        if r["article"] and not found.get(r["article"], (False,))[0]:
            errors.append(f"{r['id']}: Wikipedia に記事「{r['article']}」が無い")
        ca = r["coord_article"]
        if not ca:
            diff.append((r["id"], "", "", "座標の照合なし（手で確かめた）"))
            continue
        ok, c, wy = found.get(ca, (False, None, None))
        if not ok:
            errors.append(f"{r['id']}: 座標の記事「{ca}」が無い")
            continue
        if c is None:
            diff.append((r["id"], ca, "", "記事に座標が無い"))
            warns.append(f"{r['id']}: 記事「{ca}」に座標が無く照合できない")
            continue
        if "castle" in r["cats"].split(",") and wy is not None and abs(wy - int(r["year"])) > YEAR_WARN:
            warns.append(f"{r['id']}: 年 {r['year']} と Wikidata の創設 {wy} が {YEAR_WARN} 年より離れている（城は築城の年か確かめる）")
        d = km((float(r["lat"]), float(r["lng"])), c)
        diff.append((r["id"], ca, f"{d:.2f}", f"{c[0]:.5f},{c[1]:.5f}"))
        if d > ERROR_KM:
            errors.append(f"{r['id']}: 記事「{ca}」の座標と {d:.1f} km 離れている（{c[0]:.4f},{c[1]:.4f}）")
        elif d > WARN_KM:
            warns.append(f"{r['id']}: 記事「{ca}」の座標と {d:.1f} km 離れている（{c[0]:.4f},{c[1]:.4f}）")
    return errors, warns, diff


def check_trips(trips, points):
    """旅の人物がいて、旅の場所が 2 か所以上あり、隣どうしが離れすぎていない（座標の打ち間違いを拾う）か。"""
    errors = []
    for t in trips:
        stops = [p for p in points if t["person"] in p["people"] and p["year"] == t["year"] and t["from"] <= p.get("md", 0) <= t["to"]]
        if t["person"] not in PEOPLE:
            errors.append(f"旅「{t['name']}」の人物 {t['person']} が PEOPLE に無い")
        if len(stops) < 2:
            errors.append(f"旅「{t['name']}」の場所が 2 か所より少ない（{len(stops)}）")
        for a, b in zip(stops, stops[1:]):
            d = km((a["lat"], a["lng"]), (b["lat"], b["lng"]))
            if d > TRIP_HOP_KM:
                errors.append(f"旅「{t['name']}」の {a['id']} → {b['id']} が {d:.0f} km 離れている（{TRIP_HOP_KM} km まで）")
    return errors


def theme_ids(t, points):
    """テーマの場所の id（並び順）。ids が空なら trips の旅の場所。"""
    if t["ids"]:
        return list(t["ids"])
    out = []
    for name in t["trips"]:
        tr = next((x for x in TRIPS if x["name"] == name), None)
        if tr:
            out += [p["id"] for p in points if tr["person"] in p["people"] and p["year"] == tr["year"] and tr["from"] <= p.get("md", 0) <= tr["to"]]
    return out


def check_themes(themes, points, other_ids):
    """テーマの形と、場所の id が実在するか。other_ids は城・戦いの id。"""
    errors, seen = [], set()
    known = {p["id"] for p in points} | set(other_ids)
    person_keys = {k for n, a in PEOPLE.items() for k in [n, *a]}
    trip_names = {x["name"] for x in TRIPS}
    for t in themes:
        w = f"テーマ {t.get('id')}"
        if not re.fullmatch(r"[a-z]+", t.get("id", "")) or t["id"] in seen:
            errors.append(f"{w}: id は小文字の英字で重ならないこと")
        seen.add(t.get("id"))
        if t.get("kind") not in THEME_KINDS:
            errors.append(f"{w}: 種類 {t.get('kind')} が違う（{'・'.join(THEME_KINDS)}）")
        if not t.get("name") or not t.get("desc") or len(t["desc"]) > 90:
            errors.append(f"{w}: 名前・説明が空か、説明が長い（90 字まで）")
        for k in [t.get("name", ""), *t.get("aliases", [])]:
            if k in person_keys:
                errors.append(f"{w}: 名前・別名「{k}」が人物の名前と同じ")
        for name in t.get("trips", []):
            if name not in trip_names:
                errors.append(f"{w}: 旅「{name}」が TRIPS に無い")
        ids = theme_ids(t, points)
        missing = [i for i in ids if i not in known]
        if missing:
            errors.append(f"{w}: 場所が無い（作り直しで消えた？）: {missing[:5]}")
        if len(set(ids)) != len(ids):
            errors.append(f"{w}: 同じ場所が 2 回入っている")
        if len(ids) < THEME_MIN:
            errors.append(f"{w}: 場所が {len(ids)} か所（{THEME_MIN} か所から）")
    names = [k.lower() for t in themes for k in [t.get("name", ""), *t.get("aliases", [])]]
    if len(set(names)) != len(names):
        errors.append("テーマの名前・別名が重なっている")
    return errors


def write(rows):
    points = sorted(
        ({"id": r["id"], "year": int(r["year"]), "approx": r["approx"] == "1", "era": r["era"],
          "title": r["title"], "place": r["place"], "lat": round(float(r["lat"]), 5), "lng": round(float(r["lng"]), 5),
          "cats": r["cats"].split(","), "wiki": r["article"], "desc": r["desc"],
          "people": [x for x in r["people"].split(",") if x], **({"rank": r["rank"]} if r["rank"] else {}),
          **({"src": r["source"]} if r["source"] else {}), **({"md": int(r["md"])} if r["md"] else {})} for r in rows),
        key=lambda p: (p["year"], p.get("md", 0), p["id"]))
    eras = [{"id": i, "name": n, "start": s, "end": e, "color": c} for i, n, s, e, c in ERAS]
    cats = [{"id": i, "name": n} for i, n in CATS]
    people = [{"name": n, "aliases": a} for n, a in PEOPLE.items()]
    used = {x for p in points for x in p["people"]}
    unused = [n for n in PEOPLE if n not in used]
    if unused:
        raise SystemExit(f"場所の無い人物がいる: {unused}")
    errs = check_trips(TRIPS, points)
    if errs:
        raise SystemExit("\n".join(errs))
    themes = [{"id": t["id"], "kind": t["kind"], "name": t["name"], "aliases": t["aliases"], "years": t["years"], "desc": t["desc"],
               "ids": theme_ids(t, points), "trips": t["trips"]} for t in THEMES]
    body = json.dumps({"eras": eras, "cats": cats, "people": people, "trips": TRIPS, "themes": themes, "points": points}, ensure_ascii=False, indent=1)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("// tools/build_history_points.py で作る。手で直さない（元は tools/history_points.tsv）\n"
                   f"window.HISTORY = {body};\n", encoding="utf-8")
    print(f"書いた: {OUT.relative_to(ROOT)}（{len(points)} 件）")


def read_castles():
    with CASTLES_SRC.open(encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        if reader.fieldnames != CASTLE_COLUMNS:
            raise SystemExit(f"城の表の列が違う: {reader.fieldnames}")
        return list(reader)


def check_castles(rows, known_titles):
    """城の表を検査する。問題の一覧を返す。"""
    errors, seen = [], set()
    if len(rows) < CASTLE_MIN:
        errors.append(f"城が少なすぎる（{len(rows)} < {CASTLE_MIN}）")
    s, n, w, e = JP_BOUNDS
    for i, r in enumerate(rows, start=2):
        where = f"{CASTLES_SRC.name}:{i} {r.get('qid')}"
        # Wikidata に無い記事は build_history_castles.py が jw:記事名 を付ける（戦いの表と同じ形。Q だけ許すと作り直したとき全体が止まる。2026-12-24）
        if None in r.values() or not re.match(r"^(Q\d+|jw:.+)$", r["qid"] or "") or r["qid"] in seen:
            errors.append(f"{where}: 列の数・qid が違うか重複")
            continue
        seen.add(r["qid"])
        try:
            lat, lng = float(r["lat"]), float(r["lng"])
            year = int(r["year"]) if r["year"] else None
        except ValueError:
            errors.append(f"{where}: 年・緯度・経度が数でない")
            continue
        if not (s <= lat <= n and w <= lng <= e):
            errors.append(f"{where}: 座標が日本の外")
        if year is not None and not 600 <= year <= 1900:
            errors.append(f"{where}: 年 {year} がおかしい（600〜1900）")
        if not r["title"] or not r["wiki"] or not r["desc"]:
            errors.append(f"{where}: 名前・記事・説明が空")
        if r["rank"] not in ("", "日本100名城", "続日本100名城"):
            errors.append(f"{where}: 名城の印 {r['rank']} が違う")
        if r["wiki"] in known_titles:
            errors.append(f"{where}: 出来事の表と同じ場所（{r['wiki']}）が二重に入っている")
    return errors


def read_battles():
    with BATTLES_SRC.open(encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        if reader.fieldnames != BATTLE_COLUMNS:
            raise SystemExit(f"戦いの表の列が違う: {reader.fieldnames}")
        return list(reader)


def check_battles(rows, known_titles, castle_titles):
    """戦いの表を検査する。問題の一覧を返す。"""
    errors, seen = [], set()
    if len(rows) < BATTLE_MIN:
        errors.append(f"戦いが少なすぎる（{len(rows)} < {BATTLE_MIN}）")
    s, n, w, e = JP_BOUNDS
    for i, r in enumerate(rows, start=2):
        where = f"{BATTLES_SRC.name}:{i} {r.get('qid')}"
        if None in r.values() or not re.match(r"^(Q\d+|jw:.+)$", r["qid"] or "") or r["qid"] in seen:
            errors.append(f"{where}: 列の数・qid が違うか重複")
            continue
        seen.add(r["qid"])
        try:
            lat, lng = float(r["lat"]), float(r["lng"])
            year = int(r["year"]) if r["year"] else None
        except ValueError:
            errors.append(f"{where}: 年・緯度・経度が数でない")
            continue
        if not (s <= lat <= n and w <= lng <= e):
            errors.append(f"{where}: 座標が日本の外")
        if year is not None and not 500 <= year <= 1945:
            errors.append(f"{where}: 年 {year} がおかしい（500〜1945）")
        if not r["title"] or not r["wiki"] or not r["desc"]:
            errors.append(f"{where}: 名前・記事・説明が空")
        if r["wiki"] in known_titles:
            errors.append(f"{where}: 出来事の表と同じ場所（{r['wiki']}）が二重に入っている")
        if r["wiki"] in castle_titles:
            errors.append(f"{where}: 城の表と同じ記事（{r['wiki']}）が二重に入っている")
    return errors


def write_battles(rows):
    items = [[r["qid"], int(r["year"]) if r["year"] else None, r["approx"] == "1", r["title"], r["place"],
              round(float(r["lat"]), 5), round(float(r["lng"]), 5), r["wiki"], r["desc"]] for r in rows]
    body = json.dumps(items, ensure_ascii=False, separators=(",", ":"))
    BATTLES_OUT.write_text("// tools/build_history_points.py で作る。手で直さない（元は tools/history_battles.tsv）\n"
                           "// [qid, 年 or null, ごろ, 名前, 場所, 緯度, 経度, Wikipedia の記事, 説明]\n"
                           f"window.HISTORY_BATTLES = {body};\n", encoding="utf-8")
    print(f"書いた: {BATTLES_OUT.relative_to(ROOT)}（{len(items)} 件）")


def write_castles(rows):
    """地図が読む形（配列の配列。名前つきより小さい）で書く。"""
    items = [[r["qid"], int(r["year"]) if r["year"] else None, r["approx"] == "1", r["title"], r["place"],
              round(float(r["lat"]), 5), round(float(r["lng"]), 5), r["wiki"], r["desc"], r["rank"]] for r in rows]
    body = json.dumps(items, ensure_ascii=False, separators=(",", ":"))
    CASTLES_OUT.write_text("// tools/build_history_points.py で作る。手で直さない（元は tools/history_castles.tsv）\n"
                           "// [qid, 年 or null, ごろ, 名前, 場所, 緯度, 経度, Wikipedia の記事, 説明, 名城の印]\n"
                           f"window.HISTORY_CASTLES = {body};\n", encoding="utf-8")
    print(f"書いた: {CASTLES_OUT.relative_to(ROOT)}（{len(items)} 件）")


def fill(rows):
    """lat・lng が空の行を、coord_article の Wikidata の座標で埋めて表に書き戻す。"""
    blank = [r for r in rows if not r["lat"] and not r["lng"]]
    if not blank:
        print("埋める行は無い")
        return rows
    missing = [r["id"] for r in blank if not r["coord_article"]]
    if missing:
        raise SystemExit(f"座標を埋めるには coord_article が要る: {missing}")
    found = lookup([r["coord_article"] for r in blank])
    errors = []
    for r in blank:
        ok, c, _ = found.get(r["coord_article"], (False, None, None))
        if not ok or c is None:
            errors.append(f"{r['id']}: 記事「{r['coord_article']}」{'が無い' if not ok else 'に座標が無い'}（手で入れる）")
            continue
        r["lat"], r["lng"] = f"{c[0]:.5f}", f"{c[1]:.5f}"
    with SRC.open("w", encoding="utf-8") as f:
        f.write("\t".join(COLUMNS) + "\n")
        for r in rows:
            f.write("\t".join(r[k] for k in COLUMNS) + "\n")
    print(f"埋めた: {len(blank) - len(errors)} 行")
    if errors:
        for e in errors:
            print("エラー", e, file=sys.stderr)
        raise SystemExit(f"{len(errors)} 行を埋められなかった（埋めた分は表に書いた）")
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="Wikipedia に問い合わせない")
    ap.add_argument("--fill", action="store_true", help="空の緯度経度を Wikidata の座標で埋める")
    a = ap.parse_args()
    rows = read_rows()
    if a.fill:
        errors = check_shape(rows, allow_blank_coord=True)
        if errors:
            for e in errors:
                print("エラー", e, file=sys.stderr)
            raise SystemExit(f"{len(errors)} 件の問題があるので埋めなかった")
        rows = fill(rows)
    errors = check_shape(rows)
    warns = []
    if not errors and not a.offline:
        e2, warns, diff = check_wiki(rows)
        errors += e2
        DIFF.parent.mkdir(exist_ok=True)
        with DIFF.open("w", encoding="utf-8") as f:
            f.write("id\tcoord_article\tkm\tarticle_coord\n")
            for d in diff:
                f.write("\t".join(d) + "\n")
    for w in warns:
        print("警告", w)
    if errors:
        for e in errors:
            print("エラー", e, file=sys.stderr)
        raise SystemExit(f"{len(errors)} 件の問題があるので書き出さなかった")
    castles = read_castles()
    known = {r["article"] for r in rows if r["article"]} | {r["coord_article"] for r in rows if r["coord_article"]}
    cerr = check_castles(castles, known)
    if cerr:
        for e in cerr[:30]:
            print("エラー", e, file=sys.stderr)
        raise SystemExit(f"城の表に {len(cerr)} 件の問題があるので書き出さなかった")
    battles = read_battles()
    berr = check_battles(battles, known, {r["wiki"] for r in castles})
    if berr:
        for e in berr[:30]:
            print("エラー", e, file=sys.stderr)
        raise SystemExit(f"戦いの表に {len(berr)} 件の問題があるので書き出さなかった")
    pts = [{"id": r["id"], "people": [x for x in r["people"].split(",") if x], "year": int(r["year"]),
            **({"md": int(r["md"])} if r["md"] else {})} for r in rows]
    terr = check_themes(THEMES, pts, [r["qid"] for r in castles] + [r["qid"] for r in battles])
    if terr:
        for e in terr:
            print("エラー", e, file=sys.stderr)
        raise SystemExit(f"テーマに {len(terr)} 件の問題があるので書き出さなかった")
    write(rows)
    write_castles(castles)
    write_battles(battles)


if __name__ == "__main__":
    main()
