#!/usr/bin/env python3
"""海外の「今はない場所」のデータを Wikidata から作る（仕様 docs/spec/overseas_lost_places.md）。

出力: overseas/lost_places/<地域>.js （window.LOST_PLACES_OV['<地域>'] = {...}）
  海外ページはその地域に入ったときだけ <script> で読む（file:// のテストでも読めるよう JSON にしない）。

使い方:
  python3 tools/build_lost_places_overseas.py             # 全地域を作る
  python3 tools/build_lost_places_overseas.py --only wien # 1地域だけ
  python3 tools/build_lost_places_overseas.py --dry-run   # 件数だけ見る
  python3 tools/build_lost_places_overseas.py --only jp   # 日本（map/lost_places.js から作る）

日本（jp）は Wikidata から取り直さない。/map/ と同じ map/lost_places.js（tools/build_lost_places.py が作る）を
そのまま使い、英語の名前・英語版 Wikipedia・英語の種類名だけを Wikidata から足す（2026-12-08 オーナー承認）。
/map/ のデータを作り直したら、こちらも --only jp で作り直す。

日本版（tools/build_lost_places.py）との違い:
  - 名前は 日本語・英語・現地の言葉 の3つを持つ（日本語の名前は1〜2割しかない）
  - できた年は Wikidata の年だけ（Wikipedia からは補わない。2026-12-07 オーナー承認）
  - 木・天然記念物・自然保護区なども外す（ベルリンで約220件あった）
手で足す・直す: tools/lost_places_overseas_extra.tsv（出典 source は必須）
"""
import argparse
import csv
import io
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_lost_places import (EXCLUDE_TYPE_WORDS, GENERIC_TYPES, GROUP_RULES, GROUPS, STATION_WORDS,  # noqa: E402
                               USER_AGENT, fetch_csv, parse_point, year_of)

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "overseas" / "lost_places"
CACHE = Path(__file__).resolve().parent / ".cache" / "wd_entities_overseas.json"
EXTRA = Path(__file__).resolve().parent / "lost_places_overseas_extra.tsv"
API = "https://www.wikidata.org/w/api.php"
API_TIMEOUT_SEC = 60
BACKOFF_SEC = [10, 30, 60]
MAX_KB = 300  # 1地域のファイルの上限（仕様の非機能要件）
MAX_KB_OF = {"jp": 700}  # 日本は /map/ と同じ件数（約3,600）。/map/ が最初に読む量（約410KB）に英語の分を足した大きさまで
JP_SOURCE = ROOT / "map" / "lost_places.js"

# データのまとまり（ファイル）ごとの取り方。ページ側の地域（tpe は tw、ruhr は nrw、cat・eus は es）に対応する。
#   bbox: 南・北・西・東（大まかな四角。細かい境はページの地域判定で決まる）
#   where: Wikidata の絞り方。box（範囲で探す）か country（国で探して四角で切る）
#   first: その地域のいちばん古い空中写真の年。これ以前になくなったものは写真で確かめられないので外す
#   langs: 現地の言葉（前から順に探す）
REGIONS = {
    "tw":     {"bbox": (21.85, 25.35, 119.30, 122.05), "where": "box", "first": 1944, "langs": ["zh-tw", "zh-hant", "zh"]},
    "ch":     {"bbox": (45.80, 47.85, 5.90, 10.55), "where": "country:Q39", "first": 1926, "langs": ["de", "fr", "it"]},
    "wien":   {"bbox": (48.118, 48.323, 16.182, 16.578), "where": "box", "first": 1938, "langs": ["de"]},
    "berlin": {"bbox": (52.33, 52.68, 13.08, 13.77), "where": "box", "first": 1953, "langs": ["de"]},
    "nrw":    {"bbox": (50.30, 52.55, 5.85, 9.50), "where": "country:Q183", "first": 1926, "langs": ["de"]},
    "vl":     {"bbox": (50.68, 51.52, 2.50, 5.90), "where": "country:Q31", "first": 1971, "langs": ["nl", "fr"]},
    # ブリュッセル首都圏（2026-12-24）。フランドル（vl）より古い写真（1930年〜）があるので別のファイルにする。
    # 線は overseas/overseas.js の BRU_AREA と同じ。vl.js にもブリュッセルの点は入るが、ページが地域で振り分けて出さない
    "bru":    {"bbox": (50.76, 50.92, 4.24, 4.49), "where": "country:Q31", "first": 1930, "langs": ["fr", "nl"],
               "polys": [[(50.913, 4.400), (50.905, 4.435), (50.870, 4.440), (50.840, 4.482), (50.800, 4.480), (50.775, 4.440), (50.764, 4.380),
                          (50.780, 4.320), (50.800, 4.300), (50.815, 4.245), (50.840, 4.260), (50.865, 4.275), (50.885, 4.290), (50.900, 4.330),
                          (50.905, 4.370)]]},
    # カナダ・トロント（2026-12-24）。線は overseas/overseas.js の TOR_AREA と同じ
    "toronto": {"bbox": (43.57, 43.86, -79.65, -79.11), "where": "box", "first": 1939, "langs": ["en"],
                "polys": [[(43.750, -79.639), (43.855, -79.170), (43.795, -79.115), (43.740, -79.190), (43.700, -79.230), (43.665, -79.280),
                           (43.610, -79.310), (43.605, -79.390), (43.620, -79.480), (43.578, -79.545), (43.630, -79.585), (43.690, -79.600),
                           (43.720, -79.635)]]},
    "fr":     {"bbox": (41.30, 51.15, -5.30, 9.60), "where": "country:Q142", "first": 1950, "langs": ["fr"]},
    "es":     {"bbox": (35.90, 43.80, -9.40, 4.40), "where": "country:Q29", "first": 1945, "langs": ["es", "ca", "eu"]},
    # アメリカは写真のある3州だけ（2026-12-10 本番へ）。四角にはニューヨーク市・フィラデルフィアが入るので、
    # ページの州の線（overseas/overseas.js の DE_AREA・NJ_AREA・CT_AREA・RI_AREA・DC_AREA と同じ）の中だけ残す。ロードアイランド州・ワシントン D.C. は 2026-12-24
    "us":     {"bbox": (38.44, 42.06, -77.13, -71.10), "where": "box", "first": 1920, "langs": ["en"],
               "polys": [
                   [(39.84, -75.79), (39.84, -75.42), (39.72, -75.47), (39.56, -75.56), (39.37, -75.50), (39.20, -75.38), (38.95, -75.15),
                    (38.78, -75.05), (38.45, -75.04), (38.45, -75.70), (39.72, -75.79)],
                   [(41.36, -74.69), (41.00, -73.905), (40.88, -73.945), (40.80, -73.985), (40.75, -74.017), (40.70, -74.03), (40.64, -74.19), (40.50, -74.25), (40.47, -73.99), (40.10, -74.03),
                    (39.75, -74.08), (39.30, -74.30), (38.85, -74.85), (38.90, -75.00), (39.20, -75.15), (39.45, -75.55), (39.65, -75.56),
                    (39.85, -75.30), (39.95, -75.13), (40.10, -74.85), (40.22, -74.80), (40.42, -74.98), (40.75, -75.20), (41.00, -75.13)],
                   [(40.98, -73.66), (41.10, -73.73), (41.30, -73.48), (41.50, -73.53), (42.05, -73.49), (42.03, -71.80), (41.32, -71.80),
                    (41.25, -72.40), (41.22, -72.90), (41.10, -73.30)],
                   [(42.02, -71.80), (42.02, -71.38), (41.89, -71.38), (41.87, -71.33), (41.76, -71.32), (41.72, -71.26), (41.68, -71.13),
                    (41.45, -71.12), (41.10, -71.45), (41.10, -71.68), (41.30, -71.87), (41.33, -71.84), (41.38, -71.832), (41.42, -71.80)],
                   [(38.9958, -77.0410), (38.8929, -76.9094), (38.7916, -77.0390), (38.8300, -77.0330), (38.8580, -77.0300), (38.8730, -77.0470),
                    (38.8970, -77.0680), (38.9030, -77.0720), (38.9300, -77.1160), (38.9345, -77.1198)],
               ]},
}


def in_poly(pt, poly):
    """点（緯度, 経度）が多角形の中か（ページの countryAt と同じ偶奇の数え方）。"""
    lat, lng = pt
    inside = False
    for i in range(len(poly)):
        (y1, x1), (y2, x2) = poly[i], poly[i - 1]
        if (y1 > lat) != (y2 > lat) and lng < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside

# 外すもの。「強い」言葉の種類が1つでもあれば外す（点で示せない・建物でない）。
# 「弱い」言葉（会社・学校など）は、種類が全部それのときだけ外す（工場が「企業」も持っているときは残す）。
# 日本語の種類名で見て、日本語の名前が無い種類は英語の種類名で見る
WEAK_JA = ["企業", "会社", "団体", "学校", "校", "スクール", "大学", "カレッジ", "専修", "幼稚園", "保育", "組織", "公団",
           "財団", "協同組合", "外局", "事業団", "ショー"]
STRONG_JA = [w for w in EXCLUDE_TYPE_WORDS if w not in WEAK_JA] + [
    "自治体", "木", "樹", "天然記念物", "自然保護", "保護区", "自然公園", "歴史的国家", "鉄道路線", "路線", "地区", "通り", "広場"]
STRONG_EN = ["tree", "natural monument", "nature reserve", "protected area", "naturschutzgebiet", "landschaftsschutzgebiet",
             "borough", "district", "municipality", "village", "historical country", "sovereign state", "federated state",
             "railway line", "industrial railway", "street", "road", "square", "lake", "canal", "ship", "locomotive",
             "parish", "diocese", "landscape", "geotope", "biotope", "quarter", "neighborhood", "neighbourhood", "zone",
             "territory", "territorial entity", "separation barrier", "cordon", "defense line", "festival", "edition",
             "political party", "commune", "region", "intermunicipal", "tribunal", "hamlet", "bicycle-sharing",
             "roundabout", "educational facility", "higher education", "grande école", "école", "umr",
             "group of universities", "academic institution", "aircraft", "artist-run initiative", "tram system",
             "brand", "recurring", "sporting event", "weather station", "ministry", "government agency",
             "bundesministerium", "court", "sparkasse", "command", "ortsteil", "county", "provincial city",
             "educational institution", "flower carpet", "alley", "city of", "season", "council", "government",
             "deaflympics", "olympics", "election",
             # ブリュッセル（2026-12-24）：EU・国の機関や新聞など、場所でないものが混ざった
             "joint undertaking", "directorate-general", "colonial empire", "artist collective", "institution of social security",
             "newspaper", "federal scientific institute", "radio station"]
STRONG_EN_EXACT = {"exhibition", "project", "city", "big city", "metropolis", "capital", "national capital", "former national capital", "enclave",
                   "seat of government", "amt", "former entity", "human settlement", "town", "concorde", "association"}
WEAK_EN = ["enterprise", "company", "business", "organization", "organisation", "publisher", "school", "university",
           "college", "kindergarten", "sports club", "governing body", "trade association", "learned society"]
STATION_WORDS_EN = ["railway station", "train station", "metro station", "tram stop", "halt", "railway halt", "railway stop"]
GROUP_RULES_EN = [
    ("hospital", ["hospital", "clinic", "sanatorium"]),
    ("stadium", ["stadium", "football", "bullring", "golf course", "sports", "arena", "velodrome", "racecourse", "race track", "ice rink", "swimming", "ski"]),
    ("amusement", ["amusement", "theme park", "zoo", "aquarium", "botanical", "park", "garden", "fairground",
                   "nightclub", "techno club", "discotheque", "observation tower", "casino"]),
    ("theater", ["theatre", "theater", "cinema", "concert", "opera", "music venue", "concert hall", "event venue", "multi-purpose hall", "studio"]),
    ("museum", ["museum", "gallery", "library", "planetarium", "observatory", "archive", "memorial"]),
    ("hotel", ["hotel", "inn", "spa", "bath", "baths", "hostel"]),
    ("shop", ["department store", "shopping", "shop", "store", "market", "restaurant", "café", "cafe", "bar", "pub",
              "brewery", "commercial", "coffee house", "estaminet", "delicatessen"]),
    ("industry", ["power", "mine", "colliery", "quarry", "factory", "plant", "works", "gasworks", "mill", "research",
                  "laboratory", "transmitter", "water tower", "blast furnace", "industrial", "distillery", "watermill",
                  "windmill", "ironworks"]),
    ("transport", ["airport", "funicular", "cable car", "airfield", "aerodrome", "heliport", "bridge", "tunnel", "bus", "lighthouse", "port",
                   "harbour", "harbor", "depot", "yard", "pier"]),
]
GENERIC_EN = {"building", "structure", "built structure", "destroyed building or structure", "facility",
              "demolished building or structure"}

CORE_QUERY = """
SELECT ?item ?coord ?end ?start ?type WHERE {
  %s
  { ?item wdt:P576 ?end } UNION { ?item wdt:P3999 ?end } UNION { ?item wdt:P730 ?end }
  FILTER(YEAR(?end) >= %d && YEAR(?end) <= 2025)
  OPTIONAL { ?item wdt:P571|wdt:P1619|wdt:P580|wdt:P729 ?start }
  OPTIONAL { ?item wdt:P31 ?type }
}
"""
BOX = ('SERVICE wikibase:box { ?item wdt:P625 ?coord . '
       'bd:serviceParam wikibase:cornerSouthWest "Point(%f %f)"^^geo:wktLiteral . '
       'bd:serviceParam wikibase:cornerNorthEast "Point(%f %f)"^^geo:wktLiteral . }')


def core_rows(region):
    r = REGIONS[region]
    s, n, w, e = r["bbox"]
    if r["where"] == "box":
        where = BOX % (w, s, e, n)
    else:
        where = f"?item wdt:P17 wd:{r['where'].split(':')[1]}; wdt:P625 ?coord ."
    return list(csv.DictReader(io.StringIO(fetch_csv(CORE_QUERY % (where, max(1900, r["first"]))))))


def api_get(params):
    url = API + "?" + urllib.parse.urlencode({**params, "format": "json"})
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    last = None
    for i in range(len(BACKOFF_SEC)):
        try:
            with urllib.request.urlopen(req, timeout=API_TIMEOUT_SEC) as res:
                data = json.load(res)
            if "error" in data:
                raise RuntimeError(f"Wikidata API のエラー: {data['error']}")
            return data
        except urllib.error.HTTPError as ex:
            last = ex
            if ex.code == 429 or ex.code >= 500:
                wait = int(ex.headers.get("Retry-After") or BACKOFF_SEC[i])
                print(f"Wikidata API {ex.code}。{wait}秒待ってやり直す（{i + 1}/{len(BACKOFF_SEC)}）", file=sys.stderr)
                time.sleep(wait)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as ex:
            last = ex
            print(f"Wikidata API につながらない: {ex}。{BACKOFF_SEC[i]}秒待つ（{i + 1}/{len(BACKOFF_SEC)}）", file=sys.stderr)
            time.sleep(BACKOFF_SEC[i])
    raise RuntimeError(f"Wikidata API から取れなかった: {last}")


LANGS_ALL = ["ja", "en", "de", "fr", "it", "nl", "es", "ca", "eu", "zh-tw", "zh-hant", "zh"]
WIKIS_ALL = ["jawiki", "enwiki", "dewiki", "frwiki", "itwiki", "nlwiki", "eswiki", "cawiki", "euwiki", "zhwiki"]


def entities(qids, cache):
    """名前と Wikipedia の記事名を 50 件ずつ取る。取ったものは .cache に残す（git に入れない）"""
    need = [q for q in dict.fromkeys(qids) if q not in cache]
    for i in range(0, len(need), 50):
        chunk = need[i:i + 50]
        data = api_get({"action": "wbgetentities", "ids": "|".join(chunk), "props": "labels|sitelinks",
                        "languages": "|".join(LANGS_ALL), "sitefilter": "|".join(WIKIS_ALL)})
        for q in chunk:
            ent = data.get("entities", {}).get(q, {})
            cache[q] = {"l": {k: v["value"] for k, v in ent.get("labels", {}).items()},
                        "w": {k: v["title"] for k, v in ent.get("sitelinks", {}).items()}}
        if i + 50 < len(need):
            time.sleep(1)
        if (i // 50) % 20 == 19:
            print(f"  名前を取得中 {i + 50}/{len(need)}", file=sys.stderr)
            save_cache(cache)
    return cache


def save_cache(cache):
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE.with_suffix(".part")
    tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    tmp.replace(CACHE)


def group_of(types_ja, types_en):
    if any(w in t for t in types_ja for w in STATION_WORDS) or has_word(types_en, STATION_WORDS_EN):
        return "station"
    for key, words in GROUP_RULES:
        if any(w in t for t in types_ja for w in words):
            return key
    for key, words in GROUP_RULES_EN:
        if has_word(types_en, words):
            return key
    return "other"


def has_word(types_en, words):
    """英語は語の切れ目で当てる（"port" が "sports"、"inn" が "spinning" に当たらないように）"""
    return any(re.search(r"\b" + re.escape(w) + r"s?\b", t.lower()) for t in types_en for w in words)


def excluded(type_names):
    """type_names: 種類ごとの (日本語名, 英語名)"""
    def strong(ja, en):
        if ja and any(w in ja for w in STRONG_JA):
            return True
        return bool(en) and (en.lower() in STRONG_EN_EXACT or has_word({en}, STRONG_EN))

    def weak(ja, en):
        return (bool(ja) and any(w in ja for w in WEAK_JA)) or (bool(en) and has_word({en}, WEAK_EN))
    if any(strong(ja, en) for ja, en in type_names):
        return True
    return bool(type_names) and all(weak(ja, en) for ja, en in type_names)


def pick(d, keys):
    return next((d[k] for k in keys if d.get(k)), "")


def build(region, rows, cache):
    r = REGIONS[region]
    s, n, w, e = r["bbox"]
    places = {}
    for row in rows:
        qid = row["item"].rsplit("/", 1)[-1]
        p = places.setdefault(qid, {"coord": None, "ends": set(), "starts": set(), "types": set()})
        pt = parse_point(row["coord"])
        if (pt and p["coord"] is None and s <= pt[0] <= n and w <= pt[1] <= e
                and ("polys" not in r or any(in_poly(pt, poly) for poly in r["polys"]))):
            p["coord"] = pt
        if (y := year_of(row["end"])) is not None:
            p["ends"].add(y)
        if (y := year_of(row.get("start", ""))) is not None:
            p["starts"].add(y)
        if row.get("type"):
            p["types"].add(row["type"].rsplit("/", 1)[-1])
    places = {q: p for q, p in places.items() if p["coord"]}  # 国で探したものは四角の外を先に落とす
    entities(list(places) + [t for p in places.values() for t in p["types"]], cache)
    save_cache(cache)

    local = r["langs"]
    items, dropped = [], Counter()
    for qid, p in places.items():
        ent = cache.get(qid, {"l": {}, "w": {}})
        tja = {cache[t]["l"]["ja"] for t in p["types"] if cache.get(t, {}).get("l", {}).get("ja")}
        ten = {cache[t]["l"]["en"] for t in p["types"] if cache.get(t, {}).get("l", {}).get("en")}
        names = [(cache.get(t, {}).get("l", {}).get("ja", ""), cache.get(t, {}).get("l", {}).get("en", ""))
                 for t in p["types"]]
        if excluded(names):
            dropped["type"] += 1
            continue
        end = min(p["ends"]) if p["ends"] else None
        if end is None or end <= r["first"]:
            dropped["year"] += 1
            continue
        starts = [y for y in p["starts"] if y <= end]
        start = min(starts) if starts else None
        name_ja, name_en = ent["l"].get("ja", ""), ent["l"].get("en", "")
        name_local = pick(ent["l"], local)
        if not (name_ja or name_en or name_local):
            dropped["name"] += 1
            continue
        grp = group_of(tja, ten)
        type_ja = (sorted(t for t in tja if t not in GENERIC_TYPES) or sorted(tja) or [""])[0]
        type_en = (sorted(t for t in ten if t.lower() not in GENERIC_EN) or sorted(ten) or [""])[0]
        wikis = ent["w"]
        local_wiki = next((f"{k[:-4]}:{wikis[k]}" for k in [l.split("-")[0] + "wiki" for l in local] if wikis.get(k)), "")
        lat, lng = p["coord"]
        items.append([qid, name_ja, name_en, name_local, round(lat, 5), round(lng, 5), start, end,
                      "station" if grp == "station" else "facility", type_ja, type_en,
                      wikis.get("jawiki", ""), wikis.get("enwiki", ""), local_wiki, grp])
    return items, dropped


FIELDS = ["qid", "name_ja", "name_en", "name_local", "lat", "lng", "start", "end", "cat", "type_ja", "type_en",
          "jawiki", "enwiki", "localwiki", "grp"]


def read_extra(path=EXTRA):
    """手で足す・直す一覧（TSV）。region と qid で当て、空でない欄だけ上書き、無ければ足す"""
    if not path.exists():
        return []
    rows = []
    with path.open(encoding="utf-8") as f:
        for n, r in enumerate(csv.DictReader((l for l in f if not l.startswith("#")), delimiter="\t"), 2):
            row = {k: (v or "").strip() for k, v in r.items()}
            if row.get("region") not in REGIONS:
                sys.exit(f"{path.name} {n}行目: 地域 {row.get('region')} が無い")
            if row.get("grp") and row["grp"] not in GROUPS:
                sys.exit(f"{path.name} {n}行目: 種類 {row['grp']} が無い")
            if row.get("start") and row.get("end") and int(row["start"]) > int(row["end"]):
                sys.exit(f"{path.name} {n}行目: できた年がなくなった年より後")
            if not row.get("source"):
                sys.exit(f"{path.name} {n}行目: 出典（source）が空")
            if row.get("lat") and row.get("lng"):
                s, nn, w, e = REGIONS[row["region"]]["bbox"]
                if not (s <= float(row["lat"]) <= nn and w <= float(row["lng"]) <= e):
                    sys.exit(f"{path.name} {n}行目: 位置が地域 {row['region']} の範囲の外")
            row["_line"] = n
            rows.append(row)
    return rows


def apply_extra(region, items, extra):
    by_qid = {x[0]: x for x in items}
    added = changed = 0
    conv = {"lat": float, "lng": float, "start": int, "end": int}
    for e in (x for x in extra if x["region"] == region):
        x = by_qid.get(e["qid"])
        if x is None:
            need = ["lat", "lng", "end", "grp"]
            if any(not e.get(k) for k in need) or not (e.get("name_ja") or e.get("name_en") or e.get("name_local")):
                sys.exit(f"{EXTRA.name} {e['_line']}行目: 新しく足すには名前と {need} が要る")
            x = [e["qid"]] + [""] * (len(FIELDS) - 1)
            x[6] = None
            items.append(x)
            by_qid[x[0]] = x
            added += 1
        else:
            changed += 1
        for i, k in enumerate(FIELDS):
            if i and e.get(k):
                x[i] = conv.get(k, str)(e[k])
        x[8] = "station" if x[14] == "station" else "facility"
    return added, changed


def jp_type_en(qids):
    """日本の各地点の種類（P31）の日本語名 → 英語名を、地点ごとに取る。{qid: {ja: en}}"""
    from build_lost_places import fetch_csv
    out = {}
    for i in range(0, len(qids), 400):
        chunk = qids[i:i + 400]
        q = ("SELECT ?item ?tja ?ten WHERE { VALUES ?item { " + " ".join("wd:" + x for x in chunk) + " } "
             "?item wdt:P31 ?type . OPTIONAL { ?type rdfs:label ?tja FILTER(lang(?tja)='ja') } "
             "OPTIONAL { ?type rdfs:label ?ten FILTER(lang(?ten)='en') } }")
        for row in csv.DictReader(io.StringIO(fetch_csv(q))):
            if row.get("ten"):
                out.setdefault(row["item"].rsplit("/", 1)[-1], {})[row.get("tja", "")] = row["ten"]
        time.sleep(1)
    return out


def build_jp(cache):
    """map/lost_places.js（/map/ と同じデータ）に、英語の名前・英語版 Wikipedia・英語の種類名を足す"""
    if not JP_SOURCE.exists():
        sys.exit(f"{JP_SOURCE} が無い。先に tools/build_lost_places.py を流す")
    text = JP_SOURCE.read_text(encoding="utf-8")
    data = json.loads(text[text.index("{"):text.rindex("}") + 1])
    idx = {f: i for i, f in enumerate(data["fields"])}
    rows = data["items"]
    qids = [r[idx["qid"]] for r in rows if str(r[idx["qid"]]).startswith("Q")]
    entities(qids, cache)
    save_cache(cache)
    types = jp_type_en(qids)
    items = []
    for r in rows:
        g = lambda k: r[idx[k]]  # noqa: E731
        qid = g("qid")
        ent = cache.get(qid, {"l": {}, "w": {}})
        t_ja = g("type") or ""
        by_ja = types.get(qid, {})
        cands = [en for ja, en in by_ja.items() if en.lower() not in GENERIC_EN]
        t_en = by_ja.get(t_ja) or (sorted(cands) or sorted(by_ja.values()) or [""])[0]
        items.append([qid, g("name"), ent["l"].get("en", ""), "", g("lat"), g("lng"), g("start"), g("end"),
                      g("cat"), t_ja, t_en, g("jawiki") or "", ent["w"].get("enwiki", ""), "", g("grp")])
    return items


def write(region, items):
    payload = {"source": "Wikidata (CC0)", "generated": date.today().isoformat(), "fields": FIELDS,
               "items": sorted(items, key=lambda x: x[0])}
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{region}.js"
    tmp = out.with_suffix(".js.part")
    tmp.write_text("// 自動生成: tools/build_lost_places_overseas.py（手で直さない）。出典: Wikidata（CC0）\n"
                   f"(window.LOST_PLACES_OV = window.LOST_PLACES_OV || {{}})[{json.dumps(region)}] = {body};\n",
                   encoding="utf-8")
    kb = tmp.stat().st_size // 1024
    limit = MAX_KB_OF.get(region, MAX_KB)
    if kb > limit:
        tmp.unlink()
        sys.exit(f"{region}: {kb}KB で上限 {limit}KB を超えた。書き出さずに止める（仕様の非機能要件）")
    tmp.replace(out)
    return out, kb


def previous_count(region):
    """前回の件数（半分以下に減ったら取得の失敗とみなす）"""
    p = OUT_DIR / f"{region}.js"
    if not p.exists():
        return 0
    return p.read_text(encoding="utf-8").count('"],["') + 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=list(REGIONS) + ["jp"], action="append")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--allow-shrink", action="store_true", help="外す決まりを変えて件数が減るのが分かっているとき")
    args = ap.parse_args()
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    extra = read_extra()
    for region in args.only or list(REGIONS) + ["jp"]:
        if region == "jp":
            items, dropped, rows, added, changed = build_jp(cache), Counter(), [], 0, 0
        else:
            rows = core_rows(region)
            items, dropped = build(region, rows, cache)
            added, changed = apply_extra(region, items, extra)
        n_st = sum(1 for x in items if x[8] == "station")
        print(f"[{region}] 行 {len(rows)} → {len(items)}件（施設 {len(items) - n_st}・駅 {n_st}）"
              f" 除外 {dict(dropped)} 手で足す {added}・直す {changed}")
        print(f"  日本語名 {sum(1 for x in items if x[1])}・英語名 {sum(1 for x in items if x[2])}"
              f"・できた年なし {sum(1 for x in items if x[6] is None)}")
        print("  種類:", dict(Counter(x[14] for x in items).most_common()))
        prev = previous_count(region)
        if prev and len(items) < prev / 2 and not args.allow_shrink:
            sys.exit(f"[{region}] 前回 {prev} 件から {len(items)} 件に減った。取得の失敗とみなして書き出さない")
        if not items:
            sys.exit(f"[{region}] 0件。取得の失敗とみなして止める")
        if not args.dry_run:
            out, kb = write(region, items)
            print(f"  書き出し: {out.relative_to(ROOT)}（{kb} KB）")
        time.sleep(2)


if __name__ == "__main__":
    main()
