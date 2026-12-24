#!/usr/bin/env python3
"""神社の地図（/shrines/）のデータを、Wikidata と OpenStreetMap から作る。

出力（どれも手で直さない）:
  shrines/main.js   祭神か Wikipedia の記事がある神社（説明つきで出す）
  shrines/minor.js  名前と場所だけの神社（拡大したときだけ出す）
  shrines/deities.js 神様の表・ご利益の種類・神社ごとの公式のご利益

もとになる手書きの表:
  tools/shrine_deities.tsv   神様ごとのご利益（一般に言われるもの）と出典
  tools/shrine_benefits.tsv  主な神社が公式サイトで掲げるご利益と出典

使い方:
  python3 tools/build_shrines.py            # キャッシュ（tools/.cache/shrines_*.json）があれば使う
  python3 tools/build_shrines.py --refresh  # Wikidata・OpenStreetMap から取り直す

集め方（仕様 docs/spec/shrines.md）:
  1. Wikidata: 種類（P31）が「神社」（Q845945）かその下位で、国（P17）が日本、位置（P625）があるもの。
     祭神（P825）・所在地（P131）・文化財の指定（P1435）・日本語版 Wikipedia の記事名も取る
  2. OpenStreetMap: 日本の amenity=place_of_worship かつ religion=shinto（Overpass API）
  3. 同じ神社をまとめる: OSM の wikidata タグが 1 にあれば 1 を使う。無ければ、同じ名前で 300m 以内に 1 があれば外す。
     OSM どうしは、同じ名前で 150m 以内、名前の無い点は 60m 以内に別の神社があれば外す
  4. 日本の外（座標）を外す

利用条件: Wikidata は CC0。OpenStreetMap は ODbL（© OpenStreetMap contributors を画面に出す）。
"""
import argparse
import csv
import io
import json
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE_DIR = ROOT / "tools" / ".cache"
OUT_DIR = ROOT / "shrines"
DEITIES_TSV = ROOT / "tools" / "shrine_deities.tsv"
BENEFITS_TSV = ROOT / "tools" / "shrine_benefits.tsv"
SPARQL = "https://query.wikidata.org/sparql"
OVERPASS = "https://overpass-api.de/api/interpreter"
USER_AGENT = "immersamap-shrines/1.0 (https://immersamap.github.io/)"
TIMEOUT_SEC = 180
RETRIES = 3
BACKOFF_SEC = [10, 30, 60]
PAUSE_SEC = 2  # 問い合わせの間
JP_BOUNDS = (20.0, 46.0, 122.0, 154.0)
MIN_WD = 12000   # これより少なければ取り損ねとみなして書かない
MIN_OSM = 30000
SAME_WD_M = 300
SAME_OSM_M = 150
NEAR_UNNAMED_M = 60

# ご利益の種類（画面の絞り込みの順）
BENEFITS = [
    ("en", "縁結び"), ("gaku", "学問・合格"), ("sho", "商売繁盛"), ("kin", "金運"), ("yaku", "厄除け"),
    ("sho_bu", "勝負運"), ("ken", "健康・病気平癒"), ("an", "安産・子宝"), ("ka", "家内安全"),
    ("ko", "交通安全"), ("kai", "海上安全・航海"), ("ho", "五穀豊穣"), ("gei", "芸能・技芸"), ("hi", "火難除け"), ("un", "開運"),
]
BENEFIT_IDS = [b[0] for b in BENEFITS]

Q_BASE = """
SELECT ?item ?coord ?label ?article ?links WHERE {
  ?item wdt:P31/wdt:P279* wd:Q845945; wdt:P17 wd:Q17; wdt:P625 ?coord; wikibase:sitelinks ?links .
  OPTIONAL { ?item rdfs:label ?label FILTER(lang(?label)="ja") }
  OPTIONAL { ?article schema:about ?item; schema:isPartOf <https://ja.wikipedia.org/> }
}
"""
Q_PROP = """
SELECT ?item ?v ?vLabel WHERE {
  ?item wdt:P31/wdt:P279* wd:Q845945; wdt:P17 wd:Q17; wdt:P625 ?c; wdt:%s ?v .
  OPTIONAL { ?v rdfs:label ?vLabel FILTER(lang(?vLabel)="ja") }
}
"""
Q_OSM = """[out:json][timeout:170];
area["ISO3166-1"="JP"][admin_level=2]->.a;
nwr["amenity"="place_of_worship"]["religion"="shinto"](area.a);
out center tags;"""


def fetch(url, data=None, accept=None):
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    req = urllib.request.Request(url, data=data, headers=headers)
    for i in range(RETRIES):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as res:
                return res.read().decode("utf-8")
        except (urllib.error.URLError, TimeoutError) as e:
            code = getattr(e, "code", 0)
            if i < RETRIES - 1 and (code == 0 or code == 429 or code >= 500):
                wait = BACKOFF_SEC[i]
                print(f"{url.split('/')[2]} {code or e}。{wait}秒待ってやり直す", file=sys.stderr)
                time.sleep(wait)
                continue
            raise
    raise RuntimeError("届かない")


def sparql(query):
    text = fetch(SPARQL + "?" + urllib.parse.urlencode({"query": query}), accept="text/csv")
    time.sleep(PAUSE_SEC)
    return list(csv.DictReader(io.StringIO(text)))


def cached(name, make, refresh):
    path = CACHE_DIR / f"shrines_{name}.json"
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    data = make()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def qid(uri):
    return uri.rsplit("/", 1)[-1]


def in_japan(lat, lng):
    s, n, w, e = JP_BOUNDS
    return s <= lat <= n and w <= lng <= e


def meters(a, b):
    k = math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot((a[0] - b[0]) * 111320, (a[1] - b[1]) * 111320 * k)


def clean_name(s):
    return re.sub(r"\s+", "", s or "").strip()


def pick_place(names):
    """今の市区町村らしい名前（市・区・町・村で終わる）を先に。無ければ昔の国・郡でないもの、それも無ければ空"""
    names = sorted(set(names))
    for n in names:
        if re.search(r"[市区町村]$", n):
            return n
    for n in names:
        if not re.search(r"[国郡]$", n):
            return n
    return ""


def load_wikidata(refresh):
    base = cached("wd_base", lambda: sparql(Q_BASE), refresh)
    props = {p: cached("wd_" + p, lambda p=p: sparql(Q_PROP % p), refresh) for p in ("P825", "P131", "P1435")}
    shrines = {}
    for r in base:
        m = re.match(r"Point\(([-\d.]+) ([-\d.]+)\)", r["coord"])
        if not m:
            continue
        lng, lat = float(m.group(1)), float(m.group(2))
        if not in_japan(lat, lng):
            continue
        q = qid(r["item"])
        s = shrines.setdefault(q, {"q": q, "name": "", "lat": lat, "lng": lng, "wiki": "", "links": 0,
                                   "deities": [], "place": "", "heritage": []})
        if r["label"] and not s["name"]:
            s["name"] = r["label"]
        if r["article"] and not s["wiki"]:
            s["wiki"] = urllib.parse.unquote(r["article"].rsplit("/", 1)[-1]).replace("_", " ")
        s["links"] = max(s["links"], int(r["links"] or 0))
    labels = {}
    for r in props["P825"]:
        s = shrines.get(qid(r["item"]))
        v = qid(r["v"])
        if s is not None and v.startswith("Q") and v not in s["deities"]:
            s["deities"].append(v)
            if r["vLabel"]:
                labels[v] = r["vLabel"]
    # 所在地（P131）は、昔の国・郡（山城国・愛宕郡）も入っている。今の市区町村を先に選ぶ
    places = defaultdict(list)
    for r in props["P131"]:
        if r["vLabel"]:
            places[qid(r["item"])].append(r["vLabel"])
    for q, names in places.items():
        if q in shrines:
            shrines[q]["place"] = pick_place(names)
    for r in props["P1435"]:
        s = shrines.get(qid(r["item"]))
        if s is not None and r["vLabel"] and r["vLabel"] not in s["heritage"]:
            s["heritage"].append(r["vLabel"])
    for s in shrines.values():
        if not s["name"]:
            s["name"] = s["wiki"]
    return shrines, labels


def load_osm(refresh):
    def make():
        return json.loads(fetch(OVERPASS, data=urllib.parse.urlencode({"data": Q_OSM}).encode()))["elements"]
    out = []
    for e in cached("osm", make, refresh):
        c = e.get("center") or e
        if "lat" not in c:
            continue
        t = e.get("tags", {})
        if not in_japan(c["lat"], c["lon"]):
            continue
        out.append({"name": clean_name(t.get("name") or t.get("name:ja")), "lat": c["lat"], "lng": c["lon"],
                    "wd": (t.get("wikidata") or "").strip(), "area": e["type"] != "node"})
    return out


class Grid:
    """近くの点を探す（約 550m のます目）"""
    def __init__(self):
        self.cells = defaultdict(list)

    @staticmethod
    def key(lat, lng):
        return (int(lat * 200), int(lng * 200))

    def add(self, p):
        self.cells[self.key(p["lat"], p["lng"])].append(p)

    def near(self, p, limit):
        a, b = self.key(p["lat"], p["lng"])
        for i in (a - 1, a, a + 1):
            for j in (b - 1, b, b + 1):
                for o in self.cells.get((i, j), ()):
                    if meters((p["lat"], p["lng"]), (o["lat"], o["lng"])) <= limit:
                        yield o


def merge(wd, osm):
    """OSM から、Wikidata にある神社と OSM どうしの重なりを外す"""
    grid = Grid()
    for s in wd.values():
        grid.add(s)
    stat = Counter()
    kept = Grid()
    out = []
    # 面（境内・社殿）を先に、名前のある点を先に置く
    for p in sorted(osm, key=lambda p: (not p["area"], not p["name"])):
        if p["wd"] in wd:
            stat["wikidata のタグで同じ"] += 1
            continue
        if p["name"] and any(clean_name(o["name"]) == p["name"] for o in grid.near(p, SAME_WD_M)):
            stat["同じ名前が近くの Wikidata にある"] += 1
            continue
        if p["name"]:
            if any(o["name"] == p["name"] for o in kept.near(p, SAME_OSM_M)):
                stat["OSM に同じ名前が近くにある"] += 1
                continue
        elif any(True for _ in kept.near(p, NEAR_UNNAMED_M)) or any(True for _ in grid.near(p, NEAR_UNNAMED_M)):
            stat["名前の無い点のそばに別の神社"] += 1
            continue
        kept.add(p)
        out.append(p)
    return out, stat


def read_tsv(path):
    with path.open(encoding="utf-8", newline="") as f:
        rows = [r for r in csv.DictReader((line for line in f if not line.startswith("#")), delimiter="\t")]
    return rows


def load_deities(labels):
    """神様の表。qids（; 区切り）のどれかが祭神なら、その神様とみなす"""
    rows = read_tsv(DEITIES_TSV)
    deities, by_q, errors = [], {}, []
    for i, r in enumerate(rows):
        ben = [b for b in r["benefits"].split(";") if b]
        for b in ben:
            if b not in BENEFIT_IDS:
                errors.append(f"{r['name']}: ご利益の種類 {b} が無い")
        if not ben:
            errors.append(f"{r['name']}: ご利益が空")
        if not r["source"].startswith("https://"):
            errors.append(f"{r['name']}: 出典が https でない")
        if not r["desc"]:
            errors.append(f"{r['name']}: 説明が空")
        if not r["words"]:
            errors.append(f"{r['name']}: 出典のページにある言葉（words）が空")
        for q in r["qids"].split(";"):
            if not re.fullmatch(r"Q\d+", q):
                errors.append(f"{r['name']}: 番号 {q} がおかしい")
            elif q in by_q:
                errors.append(f"{r['name']}: 番号 {q} が {deities[by_q[q]]['name']} と重なる")
            else:
                by_q[q] = i
        deities.append({"name": r["name"], "kana": r["kana"], "benefits": ben, "desc": r["desc"],
                        "source": r["source"], "source_name": r["source_name"]})
    if errors:
        sys.exit("神様の表に誤り:\n  " + "\n  ".join(errors))
    return deities, by_q


def load_benefits(wd):
    """主な神社が公式サイトで掲げるご利益"""
    out, errors = {}, []
    for r in read_tsv(BENEFITS_TSV):
        ben = [b for b in r["benefits"].split(";") if b]
        if r["qid"] not in wd:
            errors.append(f"{r['name']}: {r['qid']} が神社のデータに無い")
        if not ben or any(b not in BENEFIT_IDS for b in ben):
            errors.append(f"{r['name']}: ご利益の種類がおかしい")
        if not r["source"].startswith("https://"):
            errors.append(f"{r['name']}: 出典が https でない")
        if r["qid"] in out:
            errors.append(f"{r['name']}: 2回出てくる")
        out[r["qid"]] = {"benefits": ben, "words": r["words"], "source": r["source"]}
    if errors:
        sys.exit("神社のご利益の表に誤り:\n  " + "\n  ".join(errors))
    return out


def js(name, data, note):
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"// {note}\n// tools/build_shrines.py が作る。手で直さない\nwindow.{name} = {text};\n"


def build(args):
    wd, labels = load_wikidata(args.refresh)
    osm = load_osm(args.refresh)
    if len(wd) < MIN_WD or len(osm) < MIN_OSM:
        sys.exit(f"取り損ね？ Wikidata {len(wd)} 件・OSM {len(osm)} 件（下限 {MIN_WD}・{MIN_OSM}）。書かない")
    deities, by_q = load_deities(labels)
    official = load_benefits(wd)
    minor_osm, stat = merge(wd, osm)

    # 神様の番号: 表にある神様は 0〜、表に無い祭神は名前だけ（後ろに続ける）
    names = [d["name"] for d in deities]
    extra = {}
    main, minor = [], [[p["name"], round(p["lat"], 5), round(p["lng"], 5)] for p in minor_osm]
    seen = {(m[0], round(m[1], 3), round(m[2], 3)) for m in minor}
    for s in sorted(wd.values(), key=lambda s: int(s["q"][1:])):
        if not s["name"]:
            continue
        ds = []
        for q in s["deities"]:
            if q in by_q:
                i = by_q[q]
            elif q in labels:
                i = extra.setdefault(labels[q], len(names) + len(extra))
            else:
                continue
            if i not in ds:
                ds.append(i)
        if not ds and not s["wiki"] and s["q"] not in official:
            key = (s["name"], round(s["lat"], 3), round(s["lng"], 3))
            if key not in seen:  # Wikidata に同じ神社が 2 つ登録されていることがある
                seen.add(key)
                minor.append([s["name"], round(s["lat"], 5), round(s["lng"], 5)])
            continue
        her = [h for h in ("国宝", "重要文化財", "史跡", "世界遺産") if any(h in x for x in s["heritage"])]
        row = [int(s["q"][1:]), s["name"], round(s["lat"], 5), round(s["lng"], 5), ds,
               "" if s["wiki"] == s["name"] else s["wiki"], s["place"], s["links"], her]
        if not s["wiki"]:
            row[5] = 0  # 記事なし
        main.append(row)
    names += sorted(extra, key=extra.get)

    known = sum(1 for r in main if any(i < len(deities) for i in r[4]))
    with_deity = sum(1 for r in main if r[4])
    with_wiki = sum(1 for r in main if r[5] != 0)
    meta = {"main": len(main), "minor": len(minor), "withDeity": with_deity, "withWiki": with_wiki,
            "withBenefit": known, "built": time.strftime("%Y-%m-%d")}
    OUT_DIR.mkdir(exist_ok=True)
    (OUT_DIR / "main.js").write_text(js("SHRINES_MAIN", {"meta": meta, "rows": main},
                                        "神社（祭神か Wikipedia の記事があるもの）。出どころ: Wikidata（CC0）"), encoding="utf-8")
    (OUT_DIR / "minor.js").write_text(js("SHRINES_MINOR", minor,
                                         "名前と場所だけの神社。出どころ: OpenStreetMap（ODbL）・Wikidata（CC0）"), encoding="utf-8")
    (OUT_DIR / "deities.js").write_text(js("SHRINE_DEITIES", {
        "benefits": BENEFITS, "deities": deities, "names": names,
        "official": {q[1:]: v for q, v in official.items()}},
        "神様とご利益の表。tools/shrine_deities.tsv・tools/shrine_benefits.tsv から"), encoding="utf-8")

    print(f"Wikidata {len(wd)} 件 / OSM {len(osm)} 件")
    for k, v in stat.most_common():
        print(f"  外した: {k} {v}")
    print(f"説明つき {len(main)}（祭神あり {with_deity}・記事あり {with_wiki}・ご利益の分かる神社 {known}）")
    print(f"名前と場所だけ {len(minor)}（うち名前なし {sum(1 for m in minor if not m[0])}）")
    print(f"神様: 表 {len(deities)} 柱・表に無い祭神 {len(extra)} 柱 / 公式のご利益 {len(official)} 社")
    if args.top:
        c = Counter()
        for s in wd.values():
            for q in s["deities"]:
                if q not in by_q:
                    c[(q, labels.get(q, "?"))] += 1
        print("表に無い祭神（多い順）:")
        for (q, name), n in c.most_common(args.top):
            print(f"  {n}\t{q}\t{name}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="Wikidata・OpenStreetMap から取り直す")
    ap.add_argument("--top", type=int, default=0, help="表に無い祭神を多い順に出す")
    build(ap.parse_args())
