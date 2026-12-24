#!/usr/bin/env python3
"""神社の地図のご利益の出典を確かめる。

tools/shrine_deities.tsv（神様ごと）と tools/shrine_benefits.tsv（神社ごと）の各行について、
出典のページ（source）を取り、words の言葉（「、」区切り）が本文に文字どおりあるかを見る。
1 つでも無い行は NG として出し、終了コード 1 で終わる。表に行を足したら流す。

  python3 tools/check_shrine_sources.py            # 取ったページは tools/.cache/shrine_pages/ に残して使い回す
  python3 tools/check_shrine_sources.py --refresh  # 取り直す
  python3 tools/check_shrine_sources.py --file <tsv> --url-col url   # 別の表（調べ途中のもの）を確かめる

同じサイトへ続けて頼まない（1 件ごとに 1 秒あける）。
"""
import argparse
import csv
import hashlib
import html
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "tools" / ".cache" / "shrine_pages"
FILES = [ROOT / "tools" / "shrine_deities.tsv", ROOT / "tools" / "shrine_benefits.tsv"]
USER_AGENT = "Mozilla/5.0 (compatible; shrine-source-check/1.0)"
TIMEOUT_SEC = 30
PAUSE_SEC = 1
RETRIES = 2


def get(url, refresh):
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / (hashlib.sha1(url.encode()).hexdigest() + ".html")
    if path.exists() and not refresh:
        return path.read_bytes()
    last = None
    for i in range(RETRIES):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "ja"})
            with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as res:
                body = res.read()
            path.write_bytes(body)
            time.sleep(PAUSE_SEC)
            return body
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
            time.sleep(3)
    raise RuntimeError(f"取れない: {last}")


def text_of(body):
    head = body[:3000].decode("ascii", "ignore").lower()
    m = re.search(r"charset=[\"']?([\w-]+)", head)
    order = ([m.group(1)] if m else []) + ["utf-8", "cp932", "euc_jp"]
    for enc in order:
        try:
            s = body.decode(enc)
            break
        except (UnicodeDecodeError, LookupError):
            continue
    else:
        s = body.decode("utf-8", "replace")
    s = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", "", s)
    s = re.sub(r"(?s)<[^>]+>", "", s)
    return norm(html.unescape(s))


def norm(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s))


def check_file(path, url_col, refresh):
    bad = 0
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader((line for line in f if not line.startswith("#")), delimiter="\t"))
    for r in rows:
        name, url = r.get("name") or r.get("deity"), (r.get(url_col) or "").strip()
        words = [w.strip() for w in re.split("[、,]", r.get("words") or "") if w.strip()]
        if not url.startswith("https://") or not words:
            print(f"NG  {name}: 出典か言葉が空")
            bad += 1
            continue
        try:
            text = text_of(get(url, refresh))
        except RuntimeError as e:
            print(f"NG  {name}: {e}  {url}")
            bad += 1
            continue
        missing = [w for w in words if norm(w) not in text]
        if missing:
            print(f"NG  {name}: ページに無い言葉 {'、'.join(missing)}  {url}")
            bad += 1
        else:
            print(f"OK  {name}: {'、'.join(words)}")
    return len(rows), bad


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--file", type=Path)
    ap.add_argument("--url-col", default="source")
    a = ap.parse_args()
    total = bad = 0
    for p in ([a.file] if a.file else FILES):
        n, b = check_file(p, a.url_col, a.refresh)
        total += n
        bad += b
    print(f"{total} 行のうち NG {bad} 行")
    sys.exit(1 if bad else 0)
