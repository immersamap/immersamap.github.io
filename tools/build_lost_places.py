#!/usr/bin/env python3
"""今はない場所（取り壊し・廃止された建物や施設）のデータを Wikidata から作る。

出力: map/lost_places.js （window.LOST_PLACES = {...}）
  地図ページは file:// でも動かす（テストのため）ので、JSON ではなく <script> で読める JS にする。

使い方:
  python3 tools/build_lost_places.py            # 取得して map/lost_places.js を書く
  python3 tools/build_lost_places.py --dry-run  # 件数だけ見る

データ: Wikidata（CC0）。日本(P17=Q17)にあり、位置(P625)があり、
  廃止・解体日(P576)／閉鎖日(P3999)／運用終了日(P730) が 1900〜2025 年のもの。

できた年（start）の決め方（写真の年代の候補を決めるので大事。2026-12-07）:
  1) 日本語版 Wikipedia の概要欄・書き出しの年（tools/jawiki_years.py）
  2) 1 が無ければ Wikidata の創設(P571)・開業(P1619)・開始(P580)・使用開始(P729) のいちばん早い年
  3) どちらも無ければ null（画面で「できた年は分かりません」と出す）
  Wikidata は会社の設立年が入っていることがある（としまえん 1984、本当は 1926）ので Wikipedia を先に見る。
  食い違いは tools/.cache/start_diff.tsv に書き出す。

手で足す・直す: tools/lost_places_extra.tsv（Wikidata に無い・位置や年が無い場所。確かめた出典も書く）
"""
import argparse
import jawiki_years
import csv
import io
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ENDPOINT = "https://query.wikidata.org/sparql"
USER_AGENT = "immersamap-lost-places/1.0 (https://immersamap.github.io/)"
TIMEOUT_SEC = 120
RETRIES = 3            # 回数
BACKOFF_SEC = [10, 30, 60]  # 間隔（指数的に延ばす）
MIN_EXPECTED = 1000    # これより少なければ取得失敗とみなして書き出さない
EXTRA = Path(__file__).resolve().parent / "lost_places_extra.tsv"
DIFF_REPORT = Path(__file__).resolve().parent / ".cache" / "start_diff.tsv"
GROUPS = {"stadium", "amusement", "theater", "museum", "shop", "hotel", "hospital", "industry", "transport",
          "other", "station"}

QUERY = """
SELECT ?item ?label ?coord ?end ?start ?typeLabel ?article WHERE {
  ?item wdt:P17 wd:Q17; wdt:P625 ?coord .
  { ?item wdt:P576 ?end } UNION { ?item wdt:P3999 ?end } UNION { ?item wdt:P730 ?end }
  ?item rdfs:label ?label FILTER(lang(?label)="ja")
  OPTIONAL { ?item wdt:P571|wdt:P1619|wdt:P580|wdt:P729 ?start }
  OPTIONAL { ?item wdt:P31 ?type . ?type rdfs:label ?typeLabel FILTER(lang(?typeLabel)="ja") }
  OPTIONAL { ?article schema:about ?item; schema:isPartOf <https://ja.wikipedia.org/> }
  FILTER(YEAR(?end) >= 1900 && YEAR(?end) <= 2025)
}
"""

# 場所が「点」で決まらないもの・地図に出しても意味が薄いものは外す
EXCLUDE_TYPE_WORDS = [
    "市区町村", "郡", "行政区画", "集落", "企業", "会社", "団体",
    "学校", "校", "スクール", "大学", "カレッジ", "専修", "幼稚園", "保育",
    "船舶", "車両", "機関車",  # 動かせる物は「その場所にあった」と言えない
    # 地域・線・団体など、点で示せないもの
    "字", "町丁", "村", "国家", "政党", "選挙区", "組織", "公団", "財団", "協同組合", "外局", "事業団",
    "ショー", "私鉄", "廃線", "河川", "湖", "用水路", "道路",
]
STATION_WORDS = ["駅", "停留場", "信号場", "乗降場"]
# 種類（画面のアイコン・絞り込みの単位）。上から順に見て、最初に当たったもの。
# 当たらなければ other。駅は STATION_WORDS で先に分ける。
# 例：「スーパー銭湯」を店にしないよう hotel を shop より先に置く
GROUP_RULES = [
    ("hospital", ["病院", "診療所"]),
    ("stadium", ["スタジアム", "野球", "競技", "競馬", "競輪", "競艇", "アリーナ", "体育館", "サーキット",
                 "スキー場", "アイス", "球技", "レース"]),
    ("amusement", ["遊園地", "テーマ・パーク", "観覧車", "動物園", "水族館", "植物園", "サファリ", "レジャー",
                   "ゲームセンター", "ライド", "ディスコ", "ナイトクラブ", "パチンコ", "展望", "公園", "庭園",
                   "ガーデン", "グリーンピア", "牧場", "キャンプ"]),
    ("theater", ["劇場", "映画館", "ホール", "コンサート", "ライブハウス", "公会堂", "スタジオ"]),
    ("museum", ["博物館", "美術館", "記念館", "ギャラリー", "プラネタリウム", "天文台", "図書館", "ミュージアム",
                "公文書館", "蝋人形", "科学館"]),
    ("hotel", ["ホテル", "旅館", "温泉", "浴場", "銭湯", "入浴", "ユースホステル", "宿坊", "健康ランド"]),
    ("shop", ["百貨店", "ショッピング", "商業", "スーパー", "店", "モール", "レストラン", "飲食", "喫茶",
              "ショールーム", "ショップ", "本屋"]),
    ("industry", ["発電所", "鉱山", "炭", "採石", "工場", "研究所", "試験場", "炉", "送信所", "給水塔", "浄水"]),
    ("transport", ["飛行場", "空港", "ヘリポート", "滑空場", "橋", "トンネル", "バス", "インターチェンジ",
                   "パーキング", "トールゲート", "エリアル", "ヤード", "灯台", "踏切", "休憩所", "操車"]),
]


def group_of(types):
    if any(w in t for t in types for w in STATION_WORDS):
        return "station"
    for key, words in GROUP_RULES:
        if any(w in t for t in types for w in words):
            return key
    return "other"


GENERIC_TYPES = {"建築物", "構造物", "施設", "破壊・解体された建築物または構造物"}

JP_BOUNDS = (20.0, 46.0, 122.0, 154.0)  # 南・北・西・東


def fetch_csv(query: str) -> str:
    url = ENDPOINT + "?" + urllib.parse.urlencode({"query": query})
    req = urllib.request.Request(url, headers={"Accept": "text/csv", "User-Agent": USER_AGENT})
    last = None
    for i in range(RETRIES):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as res:
                return res.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 429 or e.code >= 500:
                wait = int(e.headers.get("Retry-After") or BACKOFF_SEC[i])
                print(f"Wikidata {e.code}。{wait}秒待ってやり直す（{i + 1}/{RETRIES}）", file=sys.stderr)
                time.sleep(wait)
                continue
            raise
        except (urllib.error.URLError, TimeoutError) as e:
            last = e
            print(f"接続できない: {e}。{BACKOFF_SEC[i]}秒待ってやり直す（{i + 1}/{RETRIES}）", file=sys.stderr)
            time.sleep(BACKOFF_SEC[i])
    raise RuntimeError(f"Wikidata から取得できなかった: {last}")


def year_of(s: str):
    """'1987-11-08T00:00:00Z' → 1987。紀元前・空・壊れた値は None"""
    if not s or s.startswith("-") or s.startswith("t"):  # 't' は Wikidata の「不明」値
        return None
    try:
        return int(s[:4])
    except ValueError:
        return None


def parse_point(s: str):
    """'Point(139.75 35.70)' → (lat, lng)"""
    try:
        inner = s[s.index("(") + 1:s.index(")")]
        lng, lat = (float(v) for v in inner.split())
        return lat, lng
    except (ValueError, IndexError):
        return None


def build(rows):
    places = {}
    for r in rows:
        qid = r["item"].rsplit("/", 1)[-1]
        p = places.setdefault(qid, {"name": r["label"], "coord": None, "ends": set(),
                                    "starts": set(), "types": set(), "article": ""})
        pt = parse_point(r["coord"])
        if pt and p["coord"] is None:
            p["coord"] = pt
        if (y := year_of(r["end"])) is not None:
            p["ends"].add(y)
        if (y := year_of(r.get("start", ""))) is not None:
            p["starts"].add(y)
        if r.get("typeLabel"):
            p["types"].add(r["typeLabel"])
        if r.get("article") and not p["article"]:
            p["article"] = urllib.parse.unquote(r["article"].rsplit("/", 1)[-1])

    items, dropped = [], {"type": 0, "coord": 0, "year": 0}
    for qid, p in places.items():
        types = p["types"]
        if any(w in t for t in types for w in EXCLUDE_TYPE_WORDS):
            dropped["type"] += 1
            continue
        if not p["coord"]:
            dropped["coord"] += 1
            continue
        lat, lng = p["coord"]
        s, n, w, e = JP_BOUNDS
        if not (s <= lat <= n and w <= lng <= e):
            dropped["coord"] += 1
            continue
        end = min(p["ends"]) if p["ends"] else None  # 閉鎖→解体と2つあるときは早い方（なくなり始めた年）
        starts = [y for y in p["starts"] if end is None or y <= end]
        start = min(starts) if starts else None  # Wikidata の年。Wikipedia の年で後から置き換える
        if end is None:
            dropped["year"] += 1
            continue
        grp = group_of(types)
        cat = "station" if grp == "station" else "facility"
        specific = sorted(t for t in types if t not in GENERIC_TYPES)
        type_label = (specific or sorted(types) or [""])[0]
        items.append([qid, p["name"], round(lat, 5), round(lng, 5), start, end, cat, type_label, p["article"], grp])
    items.sort(key=lambda x: x[0])
    return items, dropped


def apply_jawiki_starts(items, refresh=False):
    """できた年を Wikipedia の年で置き換える（無ければ Wikidata の年のまま）。食い違いを返す"""
    years = jawiki_years.open_years([x[8] for x in items if x[8]], refresh=refresh)
    diffs, n_wp = [], 0
    for x in items:
        wp, where = years.get(x[8], [None, None]) if x[8] else (None, None)
        if wp is None or wp > x[5]:
            continue
        if x[4] is not None and x[4] != wp:
            diffs.append([x[0], x[1], x[9], str(x[4]), str(wp), where, str(x[5])])
        x[4] = wp
        n_wp += 1
    return n_wp, diffs


def read_extra(path=EXTRA):
    """手で足す・直す一覧（TSV）。qid が既にあれば空でない欄だけ上書き、無ければ足す"""
    if not path.exists():
        return []
    rows = []
    with path.open(encoding="utf-8") as f:
        for n, r in enumerate(csv.DictReader((l for l in f if not l.startswith("#")), delimiter="\t"), 2):
            def num(k, cast):
                v = (r.get(k) or "").strip()
                return cast(v) if v else None
            row = {"qid": r["qid"].strip(), "name": r["name"].strip(), "lat": num("lat", float),
                   "lng": num("lng", float), "start": num("start", int), "end": num("end", int),
                   "grp": (r.get("grp") or "").strip(), "type": (r.get("type") or "").strip(),
                   "jawiki": (r.get("jawiki") or "").strip(), "source": (r.get("source") or "").strip()}
            if row["grp"] and row["grp"] not in GROUPS:
                sys.exit(f"{path.name} {n}行目: 種類 {row['grp']} が無い")
            if row["start"] and row["end"] and row["start"] > row["end"]:
                sys.exit(f"{path.name} {n}行目: できた年がなくなった年より後")
            if not row["source"]:
                sys.exit(f"{path.name} {n}行目: 出典（source）が空")
            rows.append(row)
    return rows


def apply_extra(items, extra):
    by_qid = {x[0]: x for x in items}
    added = changed = 0
    for e in extra:
        x = by_qid.get(e["qid"])
        if x is None:
            need = ["name", "lat", "lng", "end", "grp"]
            if any(e[k] in (None, "") for k in need):
                sys.exit(f"手で足す {e['qid']} {e['name']}: 新しく足すには {need} が要る")
            x = [e["qid"], e["name"], e["lat"], e["lng"], e["start"], e["end"],
                 "station" if e["grp"] == "station" else "facility", e["type"], e["jawiki"], e["grp"]]
            items.append(x)
            by_qid[x[0]] = x
            added += 1
            continue
        for i, k in [(1, "name"), (2, "lat"), (3, "lng"), (4, "start"), (5, "end"), (7, "type"), (8, "jawiki"),
                     (9, "grp")]:
            if e[k] not in (None, ""):
                x[i] = e[k]
        x[6] = "station" if x[9] == "station" else "facility"
        changed += 1
    items.sort(key=lambda x: x[0])
    return added, changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--refresh", action="store_true", help="Wikipedia の年を取り直す（キャッシュを使わない）")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "map" / "lost_places.js"))
    args = ap.parse_args()

    text = fetch_csv(QUERY)
    rows = list(csv.DictReader(io.StringIO(text)))
    items, dropped = build(rows)
    n_wp, diffs = apply_jawiki_starts(items, refresh=args.refresh)
    print(f"できた年を Wikipedia から {n_wp} 件。Wikidata と食い違い {len(diffs)} 件 → {DIFF_REPORT}")
    DIFF_REPORT.parent.mkdir(parents=True, exist_ok=True)
    with DIFF_REPORT.open("w", encoding="utf-8") as f:
        f.write("qid\tname\tgrp\twikidata\twikipedia\twhere\tend\n")
        f.writelines("\t".join(d) + "\n" for d in diffs)
    added, changed = apply_extra(items, read_extra())
    print(f"手で足した {added} 件・直した {changed} 件（{EXTRA.name}）")
    print(f"できた年が分からない {sum(1 for x in items if x[4] is None)} 件")
    n_station = sum(1 for x in items if x[6] == "station")
    print(f"行 {len(rows)} → 場所 {len(items)}（施設 {len(items) - n_station}・駅 {n_station}）除外 {dropped}")
    from collections import Counter
    print("種類:", dict(Counter(x[9] for x in items).most_common()))
    if len(items) < MIN_EXPECTED:
        sys.exit(f"件数が少なすぎる（{len(items)} < {MIN_EXPECTED}）。取得に失敗した可能性があるので書き出さない")
    if args.dry_run:
        return

    payload = {
        "source": "Wikidata (CC0)・できた年は日本語版 Wikipedia も参照・一部は手で追加",
        "generated": date.today().isoformat(),
        "fields": ["qid", "name", "lat", "lng", "start", "end", "cat", "type", "jawiki", "grp"],
        "items": items,
    }
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    out = Path(args.out)
    tmp = out.with_suffix(".js.part")
    tmp.write_text(
        "// 自動生成: tools/build_lost_places.py（手で直さない）。出典: Wikidata（CC0）\n"
        f"window.LOST_PLACES = {body};\n", encoding="utf-8")
    tmp.replace(out)
    print(f"書き出し: {out}（{out.stat().st_size // 1024} KB）")


if __name__ == "__main__":
    main()
