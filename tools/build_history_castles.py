#!/usr/bin/env python3
"""日本の歴史地図（/history/map/）の「城・城跡」を、Wikidata と日本語版 Wikipedia から集める。

出力: tools/history_castles.tsv（リポジトリに残す。地図のデータは build_history_points.py がこれから作る）

使い方:
  python3 tools/build_history_castles.py            # 集めて表を書く（Wikipedia の本文はキャッシュを使う）
  python3 tools/build_history_castles.py --refresh  # 本文を取り直す

集め方:
  1. Wikidata: 種類（P31）が次の6つで、位置（P625）があるもの
     - 日本の城 Q92026
     - 日本の城跡 Q66361052
     - 山城 Q15710038
     - グスク Q1044204
     - 陣屋 Q908908
     - チャシ Q5087265
  2. 日本語版 Wikipedia の記事の概要欄（城郭の Infobox）から、次の項目を拾う
     - 城郭構造
     - 築城主・築城年
     - 主な城主・廃城年
     - 遺構・指定文化財
     - 所在地
  1b. 日本語版 Wikipedia で城の概要欄（Template:日本の城郭概要表）を使う記事のうち、1 に無いもの
     （Wikidata の種類が「城」以外になっている城が多い。2026-12-19 に 360 件あった）。
     位置は Wikipedia の記事の座標、無ければ Wikidata の座標。所在地が日本の都道府県でないもの（倭城など）は外す
  3. 「日本100名城」「続日本100名城」の記事の表にある城に印を付ける
  4. tools/history_points.tsv にすでにある場所（記事名が同じもの）は外す（同じ城が2つ出ないように）

年（年代で絞るのに使う）:
  築城年の西暦（「慶長6年（1601年）」の 1601）を使う。
  西暦が無ければ「戦国時代」「15世紀後半」などから、だいたいの年（ごろ）を当てる。どれも無ければ空（年が分からない）。
説明は概要欄の項目を並べた短い文。事実だけを並べ、Wikipedia の文章は写さない。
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
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jawiki_years  # noqa: E402  本文の取り方（50件ずつ・やり直し・間隔）を使い回す

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tools" / "history_castles.tsv"
POINTS_TSV = ROOT / "tools" / "history_points.tsv"
CACHE = ROOT / "tools" / ".cache" / "castle_infobox.json"
SPARQL = "https://query.wikidata.org/sparql"
USER_AGENT = "immersamap-history-map/1.0 (https://immersamap.github.io/)"
TIMEOUT_SEC = 120
RETRIES = 3
BACKOFF_SEC = [10, 30, 60]
MIN_EXPECTED = 1000  # これより少なければ取り損ねとみなして書かない
JP_BOUNDS = (20.0, 46.0, 122.0, 154.0)
CLASSES = {"Q92026": "日本の城", "Q66361052": "城跡", "Q15710038": "山城", "Q1044204": "グスク",
           "Q908908": "陣屋", "Q5087265": "チャシ"}
LISTS = {"日本100名城": "日本100名城", "続日本100名城": "続日本100名城"}
COLUMNS = ["qid", "title", "place", "lat", "lng", "year", "approx", "rank", "wiki", "desc"]

QUERY = """
SELECT ?item ?cls ?coord ?article ?label WHERE {
  VALUES ?cls { %s }
  ?item wdt:P31 ?cls; wdt:P625 ?coord .
  OPTIONAL { ?article schema:about ?item; schema:isPartOf <https://ja.wikipedia.org/> }
  OPTIONAL { ?item rdfs:label ?label FILTER(lang(?label)="ja") }
}
""" % " ".join("wd:" + q for q in CLASSES)

# だいたいの年（ごろ）を当てる言葉。長い言葉から先に見る
PERIOD_YEARS = [
    ("安土桃山時代", 1590), ("南北朝時代", 1350), ("戦国時代", 1520), ("室町時代", 1450), ("鎌倉時代", 1250),
    ("江戸時代", 1650), ("平安時代", 1000), ("奈良時代", 750), ("飛鳥時代", 670), ("明治", 1870),
    ("幕末", 1860), ("古代", 670), ("中世", 1400), ("近世", 1650),
]
# 元号の始まりの年（西暦）。築城年が「慶長9年」のように和暦だけのときに使う（1年ずれることがあるので「ごろ」は付けない）
ERA_START = dict(x.split(":") for x in """康和:1099 長治:1104 嘉承:1106 天仁:1108 天永:1110 永久:1113 元永:1118 保安:1120 天治:1124 大治:1126
天承:1131 長承:1132 保延:1135 永治:1141 康治:1142 天養:1144 久安:1145 仁平:1151 久寿:1154 保元:1156 平治:1159 永暦:1160
応保:1161 長寛:1163 永万:1165 仁安:1166 嘉応:1169 承安:1171 安元:1175 治承:1177 養和:1181 寿永:1182 元暦:1184 文治:1185
建久:1190 正治:1199 建仁:1201 元久:1204 建永:1206 承元:1207 建暦:1211 建保:1213 承久:1219 貞応:1222 元仁:1224 嘉禄:1225
安貞:1227 寛喜:1229 貞永:1232 天福:1233 文暦:1234 嘉禎:1235 暦仁:1238 延応:1239 仁治:1240 寛元:1243 宝治:1247 建長:1249
康元:1256 正嘉:1257 正元:1259 文応:1260 弘長:1261 文永:1264 建治:1275 弘安:1278 正応:1288 永仁:1293 正安:1299 乾元:1302
嘉元:1303 徳治:1306 延慶:1308 応長:1311 正和:1312 文保:1317 元応:1319 元亨:1321 正中:1324 嘉暦:1326 元徳:1329 元弘:1331
正慶:1332 建武:1334 延元:1336 興国:1340 正平:1346 建徳:1370 文中:1372 天授:1375 弘和:1381 元中:1384 暦応:1338 康永:1342
貞和:1345 観応:1350 文和:1352 延文:1356 康安:1361 貞治:1362 応安:1368 永和:1375 康暦:1379 永徳:1381 至徳:1384 嘉慶:1387
康応:1389 明徳:1390 応永:1394 正長:1428 永享:1429 嘉吉:1441 文安:1444 宝徳:1449 享徳:1452 康正:1455 長禄:1457 寛正:1460
文正:1466 応仁:1467 文明:1469 長享:1487 延徳:1489 明応:1492 文亀:1501 永正:1504 大永:1521 享禄:1528 天文:1532 弘治:1555
永禄:1558 元亀:1570 天正:1573 文禄:1592 慶長:1596 元和:1615 寛永:1624 正保:1644 慶安:1648 承応:1652 明暦:1655 万治:1658
寛文:1661 延宝:1673 天和:1681 貞享:1684 元禄:1688 宝永:1704 正徳:1711 享保:1716 元文:1736 寛保:1741 延享:1744 寛延:1748
宝暦:1751 明和:1764 安永:1772 天明:1781 寛政:1789 享和:1801 文化:1804 文政:1818 天保:1830 弘化:1844 嘉永:1848 安政:1854
万延:1860 文久:1861 元治:1864 慶応:1865""".split())
ERA_START = {k: int(v) for k, v in ERA_START.items()}
KANJI_NUM = {c: i for i, c in enumerate("〇一二三四五六七八九")}
RE_WAREKI = re.compile("(" + "|".join(sorted(ERA_START, key=len, reverse=True)) + r")\s*(元|[0-9０-９]{1,2}|[一二三四五六七八九十]{1,3})\s*年(間)?|("
                       + "|".join(sorted(ERA_START, key=len, reverse=True)) + r")年間")


def kanji_int(t):
    t = t.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    if t == "元":
        return 1
    if t.isdigit():
        return int(t)
    if "十" in t:
        a, _, b = t.partition("十")
        return (KANJI_NUM.get(a, 1) if a else 1) * 10 + (KANJI_NUM.get(b, 0) if b else 0)
    return KANJI_NUM.get(t, 1)


RE_CENTURY = re.compile(r"(\d{1,2})世紀(前半|中頃|中葉|後半|初頭|末)?")
CENTURY_PART = {"前半": 25, "初頭": 10, "中頃": 50, "中葉": 50, "後半": 75, "末": 90, None: 50}
RE_WESTERN = re.compile(r"(?<![\d])(\d{3,4})年")
INFOBOX_KEYS = ["名称", "城郭構造", "天守構造", "築城主", "築城年", "主な改修者", "主な城主", "廃城年", "遺構", "指定文化財", "所在地", "位置"]
# 日本語版の城の記事のほとんどは「日本の城郭概要表」で、項目名が英語（2026-12-19 に確かめた）
EN_KEYS = {"name": "名称", "struct": "城郭構造", "tower_struct": "天守構造", "builders": "築城主", "build_y": "築城年",
           "revamp": "主な改修者", "rulers": "主な城主", "reject_y": "廃城年", "remains": "遺構",
           "cultural asset": "指定文化財", "pref": "都道府県"}


def sparql(query):
    req = urllib.request.Request(SPARQL + "?" + urllib.parse.urlencode({"query": query}),
                                 headers={"Accept": "text/csv", "User-Agent": USER_AGENT})
    last = None
    for i in range(RETRIES):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as res:
                return list(csv.DictReader(io.StringIO(res.read().decode("utf-8"))))
        except urllib.error.HTTPError as e:
            last = e
            if (e.code == 429 or e.code >= 500) and i < RETRIES - 1:
                wait = int(e.headers.get("Retry-After") or BACKOFF_SEC[i])
                print(f"Wikidata {e.code}。{wait}秒待ってやり直す", file=sys.stderr)
                time.sleep(wait)
                continue
            raise
        except (urllib.error.URLError, TimeoutError) as e:
            last = e
            if i < RETRIES - 1:
                print(f"Wikidata に接続できない: {e}。{BACKOFF_SEC[i]}秒待つ", file=sys.stderr)
                time.sleep(BACKOFF_SEC[i])
    raise RuntimeError(f"Wikidata から取得できなかった: {last}")


# ---- ウィキテキストを読む ----
RE_REF = re.compile(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>|<!--.*?-->", re.S)


def clean(v):
    """ウィキの書き方を取り除いて、読める文字だけにする。"""
    v = RE_REF.sub("", v)
    v = re.sub(r"<br\s*/?>", "、", v, flags=re.I)
    v = re.sub(r"<[^>]+>", "", v)
    for _ in range(3):  # {{仮リンク|名前|…}} {{lang|ja|名前}} などは名前だけ残す。ほかの {{…}} は消す
        v = re.sub(r"\{\{(?:仮リンク|interlang|ill2?)\|([^|{}]+)[^{}]*\}\}", r"\1", v)
        v = re.sub(r"\{\{(?:lang|Lang)\|[^|{}]+\|([^|{}]+)\}\}", r"\1", v)
        v = re.sub(r"\{\{(?:ruby|Ruby|ルビ)\|([^|{}]+)\|[^{}]*\}\}", r"\1", v)
        v = re.sub(r"\{\{[^{}]*\}\}", "", v)
    v = re.sub(r"\[\[(?:File|Image|ファイル|画像):[^\]]*\]\]", "", v, flags=re.I)  # 旗などの絵（「20px」が残っていた）
    v = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", v)
    v = re.sub(r"\[https?://\S+\s*([^\]]*)\]", r"\1", v)
    v = v.replace("'''", "").replace("''", "")
    v = re.sub(r"[ \t　]+", " ", v).strip(" 、,")
    v = re.sub(r"(、\s*)+", "、", v)
    return v


def infobox(text):
    """最初の Infobox の「| 項目 = 値」を拾う（値が複数行にまたがるものは1行目まで）。"""
    m = re.search(r"\{\{\s*(?:Infobox|城郭|日本の城)[^\n]*\n", text, re.I)
    out = {}
    lead = re.search(r"^'''[^\n]+", text, re.M)  # 書き出しの1文（所在地を拾う）
    if lead:
        out["書き出し"] = lead.group(0)[:600]
    if not m:
        return out
    for line in text[m.end():m.end() + 6000].split("\n"):
        if line.startswith("}}"):
            break
        lm = re.match(r"^\s*\|\s*([^=|]+?)\s*=\s*(.*)$", line)
        key = EN_KEYS.get(lm.group(1), lm.group(1)) if lm else None
        if key and (key in INFOBOX_KEYS or key == "都道府県") and lm.group(2).strip():
            out[key] = lm.group(2)
    return out


def year_of(s):
    """築城年の文字から (年, ごろか)。分からなければ (None, None)。"""
    if not s:
        return None, None
    # 括弧の中の西暦を先に見る（「永禄年間（1558–1570年）」は 1558）
    m = re.search(r"[（(]\s*(\d{3,4})\s*(?:年|[–\-－〜~])", s) or RE_WESTERN.search(s)
    if m and 600 <= int(m.group(1)) <= 1900:
        # 「〜年間」「頃」「ごろ」「?」は ごろ
        return int(m.group(1)), bool(re.search(r"年間|頃|ごろ|以前|以降|伝|[?？]", s))
    m = RE_WAREKI.search(s)
    if m:
        if m.group(4):  # 「天文年間」
            return ERA_START[m.group(4)], True
        return ERA_START[m.group(1)] + kanji_int(m.group(2)) - 1, bool(m.group(3) or re.search(r"頃|ごろ|以前|以降|伝|[?？]|か$", s))
    m = RE_CENTURY.search(s)
    if m and 6 <= int(m.group(1)) <= 19:
        return (int(m.group(1)) - 1) * 100 + CENTURY_PART[m.group(2)], True
    for word, y in PERIOD_YEARS:
        if word in s:
            return y, True
    return None, None


def place_of(box):
    """所在地の欄、無ければ書き出しの「は、宮城県仙台市…」から、都道府県＋市町村を拾う。"""
    s = clean(box.get("所在地") or "")
    if not s and box.get("書き出し"):
        lead = clean(box["書き出し"])
        i = lead.find("は、")
        s = lead[i + 2:] if i >= 0 else ""
        s = re.sub(r"^[（(][^）)]*[）)]", "", s)
    # 市の名に「市」を含む（廿日市市・四日市市）ので、「市」が続くときはそこで切らない（2026-12-20）
    # 市町村は短い（6 字まで）。市を先に見る（「郡」を含む市は郡山市・蒲郡市・郡上市だけ。「八頭郡八頭町市場」を市と読まない）（「名古屋市中川区荒子町にあたる尾張国愛知郡荒子村」を丸ごと取っていた）
    town = r"((?:[^（）()、。\s郡]|郡(?=山|市|上)){1,6}?市(?!市)|[^（）()、。\s]{1,5}?郡[^（）()、。\s]{1,6}?[町村]|[^（）()、。\s]{1,6}?[町村]|[^（）()、。\s]{1,6}?区)?"
    m = re.match(r"^(北海道|東京都|京都府|大阪府|.{2,3}県)\s*" + town, s)
    if not m:  # 「近江国犬上郡（現在の滋賀県彦根市）」のように、昔の国の名が先に来る書き方
        m = re.search(r"(%s)\s*" % PREFS + town, s)
    if not m:
        return ""
    return m.group(1) + (m.group(2) or "")


PREFS = "|".join("""北海道 青森県 岩手県 宮城県 秋田県 山形県 福島県 茨城県 栃木県 群馬県 埼玉県 千葉県 東京都 神奈川県 新潟県 富山県 石川県 福井県
山梨県 長野県 岐阜県 静岡県 愛知県 三重県 滋賀県 京都府 大阪府 兵庫県 奈良県 和歌山県 鳥取県 島根県 岡山県 広島県 山口県 徳島県 香川県 愛媛県
高知県 福岡県 佐賀県 長崎県 熊本県 大分県 宮崎県 鹿児島県 沖縄県""".split())
ABROAD = re.compile(r"大韓民国|韓国|北朝鮮|中華人民共和国|中華民国|台湾|ロシア")


def in_japan(box):
    """所在地・書き出しに外国の名があれば外（倭城など）。都道府県の名があれば日本。"""
    s = clean(box.get("所在地") or "") + " " + clean(box.get("書き出し") or "")[:200]
    if ABROAD.search(s):
        return False
    return bool(re.search(PREFS, s))


UNKNOWN = re.compile(r"^(不詳|不明|なし|無し|未詳|未指定|指定なし|史跡未指定|—|-|－|\?|？)+$")


def short(s, n):
    s = clean(s or "")
    parts = [x for x in re.split(r"・|、", s) if x and not UNKNOWN.match(x.strip())]
    s = "、".join(parts) if "、" in s else "・".join(parts)
    if not s or UNKNOWN.match(s):
        return ""
    return s if len(s) <= n else s[:n - 1] + "…"


def describe(box, rank):
    parts = [short(box.get("城郭構造"), 18)]
    build = "・".join(x for x in (short(box.get("築城年"), 24), short(box.get("築城主"), 20)) if x)
    for label, v in (("築城：", build), ("主な城主：", short(box.get("主な城主"), 26)), ("廃城：", short(box.get("廃城年"), 20)),
                     ("遺構：", short(box.get("遺構"), 28)), ("", short(box.get("指定文化財"), 28))):
        if v:  # 中身が空（「不詳」だけ等）の項目は書かない
            parts.append(label + v)
    if rank:
        parts.append(rank)
    return "。".join(p for p in parts if p) + ("。" if parts else "")


def list_members():
    """日本100名城・続日本100名城の記事の表から、城の記事名（転送を辿った先）を集める。"""
    pages = jawiki_years.fetch_pages(list(LISTS))
    links = {}
    for page, rank in LISTS.items():
        text = (pages.get(page) or {}).get("text", "")
        # 表の城名の行は「! [[弘前城]]」「! {{nowrap|[[五稜郭]]}}」「!nowrap|[[浪岡城]]」「!nowrap="nowrap"|[[水戸城]]」「!nowrap|品川[[台場]]」の形
        for t in re.findall(r"^!\s*(?:\{\{nowrap\||nowrap(?:=\"nowrap\")?\|)?[^\[\n|]{0,6}\[\[([^\]|#]+)", text, re.M):
            links.setdefault(t.strip(), rank)
    canon = resolve(list(links))
    return {canon.get(t, t): r for t, r in links.items()}


def resolve(titles):
    """記事名 → 転送を辿った先の記事名。"""
    out = {}
    for i in range(0, len(titles), 50):
        data = jawiki_years._get({"action": "query", "format": "json", "formatversion": "2", "redirects": "1",
                                  "titles": "|".join(titles[i:i + 50])})
        q = data.get("query", {})
        m = {}
        for key in ("normalized", "redirects"):
            for r in q.get(key, []):
                m[r["from"]] = r["to"]
        for t in titles[i:i + 50]:
            f = t
            for _ in range(3):
                f = m.get(f, f)
            out[t] = f
        time.sleep(jawiki_years.PAUSE_SEC)
    return out


INFOBOX_TEMPLATE = "Template:日本の城郭概要表"
MIN_INFOBOX = 1500  # 概要欄を使う記事がこれより少なければ取り損ねとみなして止める


def infobox_articles():
    """城の概要欄を使う記事 → (Wikidata の番号, 緯度, 経度)。座標が無いものは緯度・経度が None。"""
    titles, cont = [], {}
    while True:
        data = jawiki_years._get({"action": "query", "format": "json", "formatversion": "2", "list": "embeddedin",
                                  "eititle": INFOBOX_TEMPLATE, "einamespace": "0", "eilimit": "500", **cont})
        titles += [m["title"] for m in data.get("query", {}).get("embeddedin", [])]
        if "continue" not in data:
            break
        cont = {"eicontinue": data["continue"]["eicontinue"]}
        time.sleep(jawiki_years.PAUSE_SEC)
    if len(titles) < MIN_INFOBOX:
        raise SystemExit(f"城の概要欄を使う記事が少なすぎる（{len(titles)} < {MIN_INFOBOX}）。取り損ねとみなして書かない")
    out = {}
    for i in range(0, len(titles), 50):
        data = jawiki_years._get({"action": "query", "format": "json", "formatversion": "2", "prop": "coordinates|pageprops",
                                  "ppprop": "wikibase_item", "colimit": "500", "titles": "|".join(titles[i:i + 50])})
        for pg in data.get("query", {}).get("pages", []):
            c = (pg.get("coordinates") or [{}])[0]
            out[pg["title"]] = (pg.get("pageprops", {}).get("wikibase_item", ""), c.get("lat"), c.get("lon"))
        time.sleep(jawiki_years.PAUSE_SEC)
    # 記事に座標が無ければ Wikidata の座標を使う
    need = sorted({q for q, la, _ in out.values() if q and la is None})
    wd = {}
    for i in range(0, len(need), 200):
        rows = sparql("SELECT ?item ?coord WHERE { VALUES ?item { %s } ?item wdt:P625 ?coord }"
                      % " ".join("wd:" + q for q in need[i:i + 200]))
        for r in rows:
            m = re.match(r"Point\(([-\d.]+) ([-\d.]+)\)", r["coord"])
            if m:
                wd.setdefault(r["item"].rsplit("/", 1)[-1], (float(m.group(2)), float(m.group(1))))
    for t, (q, la, lo) in list(out.items()):
        if la is None and q in wd:
            out[t] = (q, *wd[q])
    return out


def known_titles():
    with POINTS_TSV.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))
    raw = {r["article"] for r in rows if r["article"]} | {r["coord_article"] for r in rows if r["coord_article"]}
    # 転送の先でも比べる（表の「松山城 (伊予国)」は「松山城」へ転送され、城の表に同じ城が2つ入った。2026-12-19）
    return raw | set(resolve(sorted(raw)).values())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()

    rows = sparql(QUERY)
    items = {}
    for r in rows:
        qid = r["item"].rsplit("/", 1)[-1]
        m = re.match(r"Point\(([-\d.]+) ([-\d.]+)\)", r["coord"])
        if not m:
            continue
        lng, lat = float(m.group(1)), float(m.group(2))
        s, n, w, e = JP_BOUNDS
        if not (s <= lat <= n and w <= lng <= e):
            continue
        title = urllib.parse.unquote(r["article"].rsplit("/wiki/", 1)[-1]).replace("_", " ") if r.get("article") else ""
        items.setdefault(qid, {"qid": qid, "lat": lat, "lng": lng, "wiki": title, "label": r.get("label") or ""})
    print(f"Wikidata: {len(items)} 件", file=sys.stderr)
    if len(items) < MIN_EXPECTED:
        raise SystemExit(f"少なすぎる（{len(items)} < {MIN_EXPECTED}）。取り損ねとみなして書かない")
    have_wiki, have_qid = {it["wiki"] for it in items.values()}, set(items)
    extra, nocoord = 0, []
    for t, (q, la, lo) in sorted(infobox_articles().items()):
        if t in have_wiki or (q and q in have_qid):
            continue
        if la is None:
            nocoord.append(t)
            continue
        s, n, w, e = JP_BOUNDS
        if not (s <= la <= n and w <= lo <= e):
            continue
        key = q or "jw:" + t  # Wikidata に無い記事は記事名で区別する
        items[key] = {"qid": key, "lat": la, "lng": lo, "wiki": t, "label": "", "need_japan": True}
        extra += 1
    print(f"城の概要欄を使う記事から {extra} 件を足す（座標が無く入れられない {len(nocoord)} 件）", file=sys.stderr)

    cache = {} if a.refresh or not CACHE.exists() else json.loads(CACHE.read_text(encoding="utf-8"))
    need = sorted({it["wiki"] for it in items.values() if it["wiki"] and it["wiki"] not in cache})
    if need:
        pages = jawiki_years.fetch_pages(need)
        for t in need:
            cache[t] = infobox(pages[t]["text"]) if t in pages else None
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE.with_suffix(".part")
        tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        tmp.replace(CACHE)

    ranks = list_members()
    print(f"100名城・続100名城の表から {len(ranks)} 件", file=sys.stderr)
    known = known_titles()
    out, skipped = [], 0
    for it in sorted(items.values(), key=lambda x: x["qid"]):
        if it["wiki"] in known:
            skipped += 1
            continue
        if not it["wiki"]:
            continue  # 記事が無いものは説明が作れないので入れない
        box = cache.get(it["wiki"]) or {}
        if it.get("need_japan") and not in_japan(box):
            continue  # 所在地が日本の都道府県でない（倭城など）
        title = re.sub(r"\s*\(.+\)$", "", it["wiki"])
        rank = ranks.get(it["wiki"], "")
        year, approx = year_of(clean(box.get("築城年", "")))
        out.append({"qid": it["qid"], "title": title, "place": place_of(box) or clean(box.get("都道府県", "")),
                    "lat": f"{it['lat']:.5f}", "lng": f"{it['lng']:.5f}",
                    "year": "" if year is None else str(year), "approx": "1" if approx else "0",
                    "rank": rank, "wiki": it["wiki"], "desc": describe(box, rank) or "城・城跡。"})
    for r in out:  # タブ・改行は表を壊すので消す
        for k in r:
            r[k] = re.sub(r"[\t\r\n]+", " ", r[k])
    with OUT.open("w", encoding="utf-8") as f:
        f.write("\t".join(COLUMNS) + "\n")
        for r in out:
            f.write("\t".join(r[k] for k in COLUMNS) + "\n")
    with_year = sum(1 for r in out if r["year"])
    print(f"書いた: {OUT.relative_to(ROOT)}（{len(out)} 件。年あり {with_year}・100名城 {sum(r['rank'] == '日本100名城' for r in out)}"
          f"・続100名城 {sum(r['rank'] == '続日本100名城' for r in out)}。地図にある {skipped} 件は外した）")


if __name__ == "__main__":
    main()
