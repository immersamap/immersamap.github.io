"""日本語版 Wikipedia の概要欄（Infobox）から「できた年」を拾う。

Wikidata に開いた年（P571 など）が無い・違うことが多いので補う。
  例: 東京お台場 大江戸温泉物語（Wikidata に無い → 2003）、としまえん（Wikidata 1984 → 1926）

取り方: MediaWiki API で記事の本文（ウィキテキスト）を 50 件ずつ取り、
  「| 開業 = 1926年（大正15年）」のような行のうち、建物ができたことを表す項目の年を拾う。
  取った結果は tools/.cache/ に残し、作り直しのたびに取り直さない（--refresh で取り直す）。
"""
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://ja.wikipedia.org/w/api.php"
USER_AGENT = "immersamap-lost-places/1.0 (https://immersamap.github.io/)"
TIMEOUT_SEC = 60
RETRIES = 3
BACKOFF_SEC = [10, 30, 60]
BATCH = 50          # API が一度に本文を返せる上限
PAUSE_SEC = 1.0     # 相手に負担をかけないよう、1 回ごとに空ける
CACHE = Path(__file__).resolve().parent / ".cache" / "jawiki_years.json"

# 「できた」ことを表す項目名（この語を含む項目の年を見る）
OPEN_KEYS = ["開業", "開園", "開館", "開場", "開店", "開設", "開所", "竣工", "完成", "落成", "運用開始",
             "供用開始", "使用開始", "開港", "開通", "建設", "建造", "創建"]
# 上の語を含んでも違うもの
NOT_KEYS = ["時間", "予定", "前", "廃", "閉", "再", "改築", "終了", "休"]

ERA = {"明治": 1867, "大正": 1911, "昭和": 1925, "平成": 1988, "令和": 2018}
RE_LINE = re.compile(r"^\|\s*([^=|{}\[\]]+?)\s*=\s*(.*)$")
RE_YEAR = re.compile(r"(?<!\d)(18[5-9]\d|19\d\d|20[0-2]\d)(?!\d)")
RE_ERA = re.compile(r"(明治|大正|昭和|平成|令和)\s*(\d{1,2}|元)\s*年")
RE_REF = re.compile(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>|<!--.*?-->", re.S)


def years_in(value: str):
    v = RE_REF.sub("", value)
    ys = [int(y) for y in RE_YEAR.findall(v)]
    for era, n in RE_ERA.findall(v):
        ys.append(ERA[era] + (1 if n == "元" else int(n)))
    return ys


RE_LEAD = [
    # 「1926年…に開園」
    re.compile(r"(18[5-9]\d|19\d\d|20[0-2]\d)年[^。\n]{0,20}?"
               r"(開園|開業|開館|開場|開店|開設|開所|竣工|完成|落成|オープン|営業を開始|運用を開始)"),
    # 「1927年（昭和2年）から2002年まで営業」「1926年から94年間営業」
    re.compile(r"(18[5-9]\d|19\d\d|20[0-2]\d)年[^。\n]{0,15}?から[^。\n]{0,40}?(営業|存在|運営|使われ)"),
]
RE_LINK = re.compile(r"\[\[(?:[^\]|]*\|)?([^\]|]*)\]\]")


def _lead(wikitext: str) -> str:
    """本文の書き出し（最初の見出しまで）から、テンプレートと注釈を除いた文"""
    head = wikitext.split("\n==", 1)[0]
    head = RE_REF.sub("", head)
    prev = None
    while prev != head:  # 入れ子のテンプレートを内側から消す
        prev = head
        head = re.sub(r"\{\{[^{}]*\}\}", "", head)
    head = re.sub(r"\[\[(?:ファイル|File|画像|Image):.*?\]\]\n", "", head)  # 写真の説明文は見ない
    return RE_LINK.sub(r"\1", head)


def open_year(wikitext: str):
    """「できた年」と、拾った場所を返す。無ければ (None, None)。
    1) 概要欄の「開業」「開園」「竣工」などの項目（いちばん早い年）
    2) 1 が無ければ、本文の書き出しの「1926年…に開園」のような文（いちばん早い年）"""
    best = (None, None)
    for line in wikitext.splitlines():
        m = RE_LINE.match(line.strip())
        if not m:
            continue
        key, val = m.group(1), m.group(2)
        if not any(k in key for k in OPEN_KEYS) or any(k in key for k in NOT_KEYS):
            continue
        ys = years_in(val)
        if ys and (best[0] is None or min(ys) < best[0]):
            best = (min(ys), key)
    if best[0] is None:
        lead = _lead(wikitext)
        ys = [int(y) for r in RE_LEAD for y, _ in r.findall(lead)]
        if ys:
            best = (min(ys), "本文の書き出し")
    return best


def _get(params):
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    last = None
    for i in range(RETRIES):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as res:
                return json.loads(res.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 429 or e.code >= 500:
                wait = int(e.headers.get("Retry-After") or BACKOFF_SEC[i])
                print(f"Wikipedia {e.code}。{wait}秒待ってやり直す（{i + 1}/{RETRIES}）", file=sys.stderr)
                time.sleep(wait)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last = e
            print(f"Wikipedia に接続できない: {e}。{BACKOFF_SEC[i]}秒待ってやり直す（{i + 1}/{RETRIES}）",
                  file=sys.stderr)
            time.sleep(BACKOFF_SEC[i])
    raise RuntimeError(f"Wikipedia から取得できなかった: {last}")


def fetch_pages(titles):
    """題名 → {"text": 本文, "lat", "lng"}（見つからない題名は入れない）。転送（リダイレクト）は辿る"""
    out = {}
    titles = list(titles)
    for i in range(0, len(titles), BATCH):
        chunk = titles[i:i + BATCH]
        data = _get({"action": "query", "format": "json", "formatversion": "2", "redirects": "1",
                     "prop": "revisions|coordinates", "rvprop": "content", "rvslots": "main",
                     "titles": "|".join(chunk)})
        q = data.get("query", {})
        back = {}
        for n in q.get("normalized", []):
            back[n["to"]] = n["from"]
        for r in q.get("redirects", []):
            back[r["to"]] = back.get(r["from"], r["from"])
        for p in q.get("pages", []):
            if p.get("missing") or not p.get("revisions"):
                continue
            src = back.get(p["title"], p["title"])
            text = p["revisions"][0]["slots"]["main"]["content"]
            c = (p.get("coordinates") or [{}])[0]
            out[src] = {"text": text, "lat": c.get("lat"), "lng": c.get("lon")}
        time.sleep(PAUSE_SEC)
        print(f"  Wikipedia {min(i + BATCH, len(titles))}/{len(titles)}", file=sys.stderr)
    return out


def open_years(titles, refresh=False):
    """題名 → [年, 項目名]（年が無ければ [None, None]）。キャッシュを使う"""
    cache = {}
    if CACHE.exists() and not refresh:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
    need = [t for t in titles if t and t.replace("_", " ") not in cache]
    if need:
        pages = fetch_pages([t.replace("_", " ") for t in need])
        for t in need:
            k = t.replace("_", " ")
            page = pages.get(k)
            cache[k] = list(open_year(page["text"])) if page else [None, None]
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE.with_suffix(".part")
        tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        tmp.replace(CACHE)
    return {t: cache.get(t.replace("_", " "), [None, None]) for t in titles if t}
