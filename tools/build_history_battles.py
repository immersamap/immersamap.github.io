#!/usr/bin/env python3
"""日本の歴史地図（/history/map/）の「戦い」を、日本語版 Wikipedia と Wikidata から集める。

出力: tools/history_battles.tsv（リポジトリに残す。地図のデータ history/battles.js は build_history_points.py がこれから作る）

使い方:
  python3 tools/build_history_battles.py            # 集めて表を書く（Wikipedia の本文はキャッシュを使う）
  python3 tools/build_history_battles.py --refresh  # 本文を取り直す

集め方（2026-12-20。出来事の表の戦いは 34 しかなかった）:
  1. 日本語版 Wikipedia で戦いの概要欄（Template:Battlebox）を使う記事を集める
  2. 位置は記事の座標、無ければ Wikidata の座標（P625）。どちらも無い記事は入れられない（数を出す）
  3. 座標が朝鮮半島・中国・沿海州のあたりでなく、概要欄の「場所」・書き出しに外国の名が無いものだけ
     （文禄・慶長の役や日清・日露・朝鮮戦争の戦いを外す。場所が昔の国名だけの記事が多いので、都道府県の名は求めない）
  4. tools/history_points.tsv にすでにある戦い（記事名が同じもの・転送の先が同じもの）と、城の表にある記事（城の記事が戦いの概要欄を持つことがある）は外す

年: 概要欄の「年月日」の西暦（「永禄12年（1569年）」の 1569）、無ければ和暦から、無ければ Wikidata の日付（P585・P580）。
説明: 概要欄の年月日・場所・交戦した勢力・指揮官（2 人まで）・結果を並べた短い文。事実だけを並べ、Wikipedia の文章は写さない。
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_history_castles as bhc  # noqa: E402  ウィキの読み方・年の読み方・都道府県の判定を使い回す
import jawiki_years  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tools" / "history_battles.tsv"
CASTLES_TSV = ROOT / "tools" / "history_castles.tsv"
CACHE = ROOT / "tools" / ".cache" / "battle_infobox.json"
TEMPLATE = "Template:Battlebox"
MIN_TEMPLATE = 2000  # 概要欄を使う記事（世界中の戦い）がこれより少なければ取り損ねとみなして止める
MIN_OUT = 150        # 日本の戦いがこれより少なければ書かない
JP_BOUNDS = bhc.JP_BOUNDS
COLUMNS = ["qid", "title", "place", "lat", "lng", "year", "approx", "wiki", "desc"]
KEYS = {"date": "年月日", "place": "場所", "result": "結果", "combatant1": "勢力1", "combatant2": "勢力2",
        "commander1": "指揮官1", "commander2": "指揮官2", "battle_name": "名称"}
# 朝鮮・中国などの戦い（文禄・慶長の役、日清・日露・朝鮮戦争）。「中国」は中国地方と紛れるので使わない
ABROAD = re.compile(bhc.ABROAD.pattern + r"|朝鮮|満洲|満州|遼東|遼寧|吉林|山東省|奉天|鴨緑江|釜山|ソウル|仁川|京畿道|慶尚|全羅|忠清|咸鏡|平安[南北]道|済州|樺太")


def infobox(text):
    """Battlebox の「| 項目 = 値」を拾う。書き出しの1文も残す。"""
    out = {}
    lead = re.search(r"^'''[^\n]+", text, re.M)
    if lead:
        out["書き出し"] = lead.group(0)[:600]
    m = re.search(r"\{\{\s*Battlebox[ \t]*", text, re.I)  # 「{{Battlebox\n|date=…」の最初の | を食べない
    if not m:
        return out
    for line in text[m.end():m.end() + 8000].split("\n"):
        if line.startswith("}}") or line.startswith("|}}"):
            break
        # 1行に「|place=…|result=…」と続けて書く記事がある。項目名の前の | で分ける
        # （{{Sfn|平井|2016|p=12}} の中の「|p=」で分けないよう、{{…}}・[[…]] の中の | は先に隠す）
        for _ in range(3):
            line = re.sub(r"\{\{[^{}]*\}\}|\[\[[^\[\]]*\]\]", lambda x: x.group(0).replace("|", "\x00"), line)
        for part in re.split(r"\|\s*(?=[A-Za-z_0-9 ]+?\s*=)", line):
            lm = re.match(r"^\s*([A-Za-z_0-9 ]+?)\s*=\s*(.*)$", part)
            if lm and lm.group(1) in KEYS and lm.group(2).strip():
                # 絵のリンクの外に残った「|20px」を消す
                v = re.sub(r"\|\s*\d+px\b", "", lm.group(2).replace("\x00", "|"))
                # 次の行まで続く注（{{Refnest …・{{Citation …・<ref>…）は、その前で切る
                v = re.sub(r"\{\{(?!.*\}\}).*$|<ref[^>/]*>(?!.*</ref>).*$", "", v)
                out[KEYS[lm.group(1)]] = v
    return out


def abroad_coord(lat, lng):
    """座標が朝鮮半島・中国・沿海州のあたりか。日本で一番西の島々（五島・対馬・与那国）は入らないように線を引く。"""
    return ((lat >= 34.8 and lng < 130.2)      # 朝鮮半島の南東（釜山・蔚山）から北。本州の西の端（下関）は 130.9
            or (lat >= 33.9 and lng < 129.15)  # 朝鮮半島の南の海辺。対馬は 129.2 より東
            or (lat >= 30.0 and lng < 128.0)   # 済州島・中国。五島は 128.6 より東
            or (lat >= 41.0 and lng < 139.2))  # 沿海州・満洲。北海道は 139.3 より東


def in_japan(box, lat, lng):
    """座標が日本で、場所・書き出しに外国の名が無いもの。場所が昔の国名（「越前国一乗谷」）だけでもよい。"""
    if abroad_coord(lat, lng):
        return False
    s = bhc.clean(box.get("場所") or "") + " " + bhc.clean(box.get("書き出し") or "")[:200]
    return not ABROAD.search(s)


def place_of(box):
    """都道府県＋市町村。拾えなければ場所の欄をそのまま短く（「越前国一乗谷」）。"""
    p = bhc.place_of({"所在地": box.get("場所") or "", "書き出し": box.get("書き出し") or ""})
    raw = re.split(r"\|\s*[a-z_0-9]+\s*=", box.get("場所") or "")[0]  # 同じ行に次の項目（|result=…）が続く書き方がある
    return p or bhc.short(raw, 20)


def side(name, commander):
    """「武田軍（武田信玄・武田勝頼）」の形。指揮官は 2 人まで。"""
    n = bhc.short(name, 16)
    cs = [c for c in (bhc.clean(x) for x in re.split(r"<br\s*/?>|、|\n", re.sub(r"\{\{KIA\}\}|\{\{POW\}\}|†", "", commander or ""), flags=re.I))
          if c and not bhc.UNKNOWN.match(c)][:2]
    cs = [re.sub(r"\s*[#†*＊]+$", "", c) for c in cs]  # 討ち死に・暗殺の印（[[暗殺|#]]）
    cs = [c if len(c) <= 10 else c[:9] + "…" for c in cs if c]
    if n and cs:
        return f"{n}（{'・'.join(cs)}）"
    return n or "・".join(cs)


def describe(box):
    parts = []
    date = bhc.short(box.get("年月日"), 36)
    if date:
        parts.append(date)
    a, b = side(box.get("勢力1"), box.get("指揮官1")), side(box.get("勢力2"), box.get("指揮官2"))
    if a and b:
        parts.append(f"{a}と{b}の戦い")
    res = bhc.short(box.get("結果"), 40)
    if res:
        parts.append("結果：" + res)
    parts = [x.rstrip("。.、 ") for x in parts]
    return "。".join(x for x in parts if x) + ("。" if parts else "")


def castle_titles():
    """城の表にある記事。城の記事が戦いの概要欄を持つこと（飯盛山城など）があり、同じ場所が2つ出ないように外す。"""
    with CASTLES_TSV.open(encoding="utf-8") as f:
        return {line.split("\t")[8] for line in f.read().splitlines()[1:] if line}


def template_articles():
    titles, cont = [], {}
    while True:
        data = jawiki_years._get({"action": "query", "format": "json", "formatversion": "2", "list": "embeddedin",
                                  "eititle": TEMPLATE, "einamespace": "0", "eilimit": "500", **cont})
        titles += [m["title"] for m in data.get("query", {}).get("embeddedin", [])]
        if "continue" not in data:
            break
        cont = {"eicontinue": data["continue"]["eicontinue"]}
        time.sleep(jawiki_years.PAUSE_SEC)
    if len(titles) < MIN_TEMPLATE:
        raise SystemExit(f"戦いの概要欄を使う記事が少なすぎる（{len(titles)} < {MIN_TEMPLATE}）。取り損ねとみなして書かない")
    out = {}
    for i in range(0, len(titles), 50):
        data = jawiki_years._get({"action": "query", "format": "json", "formatversion": "2", "prop": "coordinates|pageprops",
                                  "ppprop": "wikibase_item", "colimit": "500", "titles": "|".join(titles[i:i + 50])})
        for pg in data.get("query", {}).get("pages", []):
            c = (pg.get("coordinates") or [{}])[0]
            out[pg["title"]] = {"q": pg.get("pageprops", {}).get("wikibase_item", ""), "lat": c.get("lat"), "lng": c.get("lon")}
        time.sleep(jawiki_years.PAUSE_SEC)
    return out


def wikidata(qids):
    """Q番号 → {"lat","lng","year"}。座標（P625）と日付（P585、無ければ P580）。"""
    out = {}
    for i in range(0, len(qids), 200):
        rows = bhc.sparql("SELECT ?item ?coord ?d ?s WHERE { VALUES ?item { %s } OPTIONAL { ?item wdt:P625 ?coord } "
                          "OPTIONAL { ?item wdt:P585 ?d } OPTIONAL { ?item wdt:P580 ?s } }" % " ".join("wd:" + q for q in qids[i:i + 200]))
        for r in rows:
            e = out.setdefault(r["item"].rsplit("/", 1)[-1], {"lat": None, "lng": None, "year": None})
            m = re.match(r"Point\(([-\d.]+) ([-\d.]+)\)", r.get("coord") or "")
            if m and e["lat"] is None:
                e["lng"], e["lat"] = float(m.group(1)), float(m.group(2))
            for k in ("d", "s"):
                y = re.match(r"(\d{3,4})-", r.get(k) or "")
                if y and e["year"] is None:
                    e["year"] = int(y.group(1))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()

    arts = template_articles()
    wd = wikidata(sorted({v["q"] for v in arts.values() if v["q"]}))
    s, n, w, e = JP_BOUNDS
    cand, nocoord = {}, 0
    for t, v in arts.items():
        lat, lng = v["lat"], v["lng"]
        if lat is None and v["q"] in wd:
            lat, lng = wd[v["q"]]["lat"], wd[v["q"]]["lng"]
        if lat is None:
            nocoord += 1
            continue
        if s <= lat <= n and w <= lng <= e:
            cand[t] = dict(v, lat=lat, lng=lng, wdyear=wd.get(v["q"], {}).get("year"))
    print(f"戦いの概要欄を使う記事 {len(arts)} 件。座標が日本のあたり {len(cand)} 件（座標が無い {nocoord} 件）", file=sys.stderr)

    cache = {} if a.refresh or not CACHE.exists() else json.loads(CACHE.read_text(encoding="utf-8"))
    need = sorted(t for t in cand if t not in cache)
    if need:
        pages = jawiki_years.fetch_pages(need)
        for t in need:
            cache[t] = infobox(pages[t]["text"]) if t in pages else None
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE.with_suffix(".part")
        tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        tmp.replace(CACHE)

    known = bhc.known_titles() | castle_titles()
    out, skipped, abroad = [], 0, 0
    for t, v in sorted(cand.items()):
        if t in known:
            skipped += 1
            continue
        box = cache.get(t) or {}
        if not in_japan(box, v["lat"], v["lng"]):
            abroad += 1
            continue
        year, approx = bhc.year_of(bhc.clean(box.get("年月日", "")))
        if year is None and v["wdyear"]:
            year, approx = v["wdyear"], False
        if year is not None and not 500 <= year <= 1945:
            year = None
        out.append({"qid": v["q"] or "jw:" + t, "title": re.sub(r"\s*\(.+\)$", "", t), "place": place_of(box),
                     "lat": f"{v['lat']:.5f}", "lng": f"{v['lng']:.5f}",
                     "year": "" if year is None else str(year), "approx": "1" if approx else "0",
                     "wiki": t, "desc": describe(box) or "戦い・古戦場。"})
    if len(out) < MIN_OUT:
        raise SystemExit(f"日本の戦いが少なすぎる（{len(out)} < {MIN_OUT}）。取り損ねとみなして書かない")
    for r in out:
        for k in r:
            r[k] = re.sub(r"[\t\r\n]+", " ", r[k])
    out.sort(key=lambda r: r["qid"])
    with OUT.open("w", encoding="utf-8") as f:
        f.write("\t".join(COLUMNS) + "\n")
        for r in out:
            f.write("\t".join(r[k] for k in COLUMNS) + "\n")
    print(f"書いた: {OUT.relative_to(ROOT)}（{len(out)} 件。年あり {sum(1 for r in out if r['year'])}。"
          f"地図にある {skipped} 件・日本の外 {abroad} 件は外した）")


if __name__ == "__main__":
    main()
