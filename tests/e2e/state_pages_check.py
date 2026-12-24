"""アメリカの州の紹介ページ（/en/overseas/<州>/）と、海外の人向けの検索の設定（2026-12-13）を確かめる。

    .venv/bin/python tests/e2e/state_pages_check.py                 # 手元のファイル（file://）
    .venv/bin/python tests/e2e/state_pages_check.py https://immersamap.github.io/   # 公開サイト
    --shots docs/test_results/YYYYMMDD  で画面写真を残す

テスト設計: docs/test_design/state_pages.md
"""
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
args = [a for a in sys.argv[1:] if not a.startswith("--")]
SHOTS = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else None
if SHOTS in args:
    args.remove(SHOTS)
BASE = args[0] if args else ROOT.as_uri() + "/"
LIVE = BASE.startswith("http")
SITE = "https://immersamap.github.io/"
STATES = {"delaware": ("Delaware", "us_de", "de"), "new-jersey": ("New Jersey", "us_nj", "nj"), "connecticut": ("Connecticut", "us_ct", "ct"),
          "rhode-island": ("Rhode Island", "us_ri", "ri"),
          "washington-dc": ("Washington, D.C.", "us_dc", "dc")}   # ロードアイランドは 2026-12-24
JA = re.compile(r"[぀-ヿ一-鿿]")

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))


def url(path):
    """公開サイトは / で終わる URL、file:// は index.html を付ける。"""
    if LIVE or not path.endswith("/") and path:
        return BASE + path
    return BASE + path + "index.html"


def to_local(href):
    """file:// で開くとき、ディレクトリへのリンクに index.html を足す（# は残す）。"""
    if LIVE:
        return href
    base, _, frag = href.partition("#")
    if base.endswith("/"):
        base += "index.html"
    return base + ("#" + frag if frag else "")


def open_page(browser, path, **kw):
    page = browser.new_page(service_workers="block", viewport=kw.pop("viewport", {"width": 1280, "height": 800}), **kw)
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto(url(path))
    return page


def head(page, sel, attr):
    return page.get_attribute(sel, attr) if page.locator(sel).count() else None


with sync_playwright() as p:
    browser = p.chromium.launch()

    # ---- S1 州のページの中身（検索エンジンが読むもの）----
    for slug, (name, cid, pre) in STATES.items():
        page = open_page(browser, f"en/overseas/{slug}/")
        title = page.title()
        desc = head(page, 'meta[name="description"]', "content") or ""
        check(f"S1 {name}: タイトルの頭に「Historical Aerial Photos of {name}」と年の幅", title.startswith(f"Historical Aerial Photos of {name} (19"), title)
        check(f"S1 {name}: 説明文が 120〜170 字で州名を含む", 120 <= len(desc) <= 170 and name in desc, f"{len(desc)} {desc}")
        check(f"S1 {name}: h1 は1つで州名を含む", page.locator("h1").count() == 1 and name in page.inner_text("h1"), page.inner_text("h1"))
        check(f"S1 {name}: canonical は自分の URL・index,follow",
              head(page, 'link[rel="canonical"]', "href") == f"{SITE}en/overseas/{slug}/"
              and head(page, 'meta[name="robots"]', "content") == "index,follow")
        check(f"S1 {name}: 共有画像は英語（ogp_en.png）", head(page, 'meta[property="og:image"]', "content") == SITE + "ogp_en.png")
        ld = json.loads(page.locator('script[type="application/ld+json"]').inner_text())
        types = {g["@type"] for g in ld["@graph"]}
        faq_ok = all(q["acceptedAnswer"]["text"] for g in ld["@graph"] if g["@type"] == "FAQPage" for q in g["mainEntity"])
        check(f"S1 {name}: 構造化データ（WebPage・BreadcrumbList・FAQPage）が読め、答えが空でない",
              {"WebPage", "BreadcrumbList", "FAQPage"} <= types and faq_ok, str(types))
        body = page.inner_text("body")
        check(f"S1 {name}: 画面に日本語が無い", not JA.search(body + title + desc), "".join(JA.findall(body))[:20])
        check(f"S1 {name}: 見た目（state.css）が読めている",
              page.evaluate("getComputedStyle(document.querySelector('a.cta')).backgroundColor") == "rgb(26, 26, 26)")
        check(f"S1 {name}: よくある質問がページにも文章で出ている（構造化データと同じ数）",
              page.locator("main h3").count() == len(next(g for g in ld["@graph"] if g["@type"] == "FAQPage")["mainEntity"]))
        links = page.eval_on_selector_all("main a[href]", "as => as.map(a => a.getAttribute('href'))")
        map_links = [h for h in links if "#" in h]
        rows = page.locator("tbody tr").count()
        check(f"S1 {name}: 年の表の行ごとに地図へのリンク・街のリンクが4つ以上", rows >= 7 and len(map_links) >= rows + 4, f"rows={rows} links={len(map_links)}")
        others = [h for h in links if re.fullmatch(r"\.\./[a-z-]+/", h)]
        check(f"S1 {name}: ほかの州へのリンク", sorted(others) == sorted(f"../{k}/" for k in STATES if k != slug), str(others))
        if SHOTS:
            page.screenshot(path=f"{SHOTS}_state_{slug}.jpg", quality=80, full_page=True)
        check(f"S1 {name}: スクリプトエラーが無い", not page.errors, "; ".join(page.errors))

        # ---- S2 地図へのリンクを全部開くと、その州のその年が出る ----
        bad = []
        cells = page.eval_on_selector_all("tbody tr", "trs => trs.map(t => [t.querySelector('a').getAttribute('href'), t.querySelector('th').innerText, t.innerText])")
        towns = page.eval_on_selector_all(".towns a", "as => as.map(a => [a.getAttribute('href'), a.innerText])")
        targets = [(h, f"{pre}_current" if "latest" in t else f"{pre}_{y}", y) for h, y, t in cells]
        targets += [(h, None, t) for h, t in towns]
        for href, want, label in targets:
            m = browser.new_page(service_workers="block", viewport={"width": 1280, "height": 800})
            m.errors = []
            m.on("pageerror", lambda e: m.errors.append(str(e)))
            base_dir = (BASE + f"en/overseas/{slug}/")
            m.goto(to_local(base_dir + href), wait_until="domcontentloaded")   # 写真の読み終わり（load）は待たない
            m.wait_for_function("typeof window.__overseas === 'function'")
            m.wait_for_timeout(300)
            s = m.evaluate("window.__overseas()")
            year = re.search(r"/photo/(\d{4})$", href).group(1)
            exp = want or f"{pre}_{year}"
            if s["country"] != cid or s["layer"] != exp or m.errors:
                bad.append(f"{label}: {s['country']} {s['layer']} (want {cid} {exp}) {m.errors[:1]}")
            m.close()
        check(f"S2 {name}: 地図へのリンク {len(targets)} 本とも、その州のその年が開く", not bad, "; ".join(bad[:4]))
        page.close()

        # ---- S3 スマホ ----
        page = open_page(browser, f"en/overseas/{slug}/", viewport={"width": 360, "height": 740}, is_mobile=True, has_touch=True)
        sw = page.evaluate("document.documentElement.scrollWidth")
        cta = page.locator("a.cta").bounding_box()
        check(f"S3 {name} 360px: 横にはみ出さず、地図のボタンが最初の画面に見える", sw <= 360 and cta["y"] + cta["height"] <= 740, f"sw={sw} cta={cta}")
        if SHOTS and slug == "new-jersey":
            page.screenshot(path=f"{SHOTS}_state_sp.jpg", quality=80)
        page.close()

    # ---- S4 入口（地図・英語トップ）から州のページへ辿れる ----
    page = open_page(browser, "en/overseas/")
    page.wait_for_function("typeof window.__overseas === 'function'")
    hrefs = page.eval_on_selector_all("#state-links a", "as => as.map(a => a.getAttribute('href'))")
    check("S4 英語の地図に州のページへのリンクが全部（検索エンジンが辿れる a 要素）", hrefs == [k + "/" for k in STATES], str(hrefs))
    check("S4 英語の地図のタイトルは地域名を先に", page.title().startswith("Historical Aerial Photos & Old Maps: US"), page.title())
    page.close()
    page = open_page(browser, "en/")
    hrefs = page.eval_on_selector_all("#world-areas a", "as => as.map(a => a.getAttribute('href'))")
    check("S4 英語トップの注記から州のページへ全部", hrefs == [f"overseas/{k}/" for k in STATES], str(hrefs))
    # file:// ではフォルダへのリンクが index.html を開かないので、公開サイトだけ実際に押す
    if LIVE:
        page.click("#world-areas a >> text=New Jersey")
        page.wait_for_load_state()
    else:
        page.goto(to_local(BASE + "en/" + hrefs[1]))
    check("S4 英語トップからニュージャージーのページが開ける", "New Jersey" in page.inner_text("h1"), page.url)
    page.close()

    # ---- S5 日本語でも英語でもない人は英語へ（x-default）・英語の共有画像 ----
    for path, xd in (("", "en/"), ("en/", "en/"), ("overseas/", "en/overseas/"), ("en/overseas/", "en/overseas/")):
        page = open_page(browser, path)
        got = head(page, 'link[hreflang="x-default"]', "href")
        check(f"S5 /{path}: x-default は英語のページ", got == SITE + xd, str(got))
        if path.startswith("en/"):
            check(f"S5 /{path}: 共有画像は英語", head(page, 'meta[property="og:image"]', "content") == SITE + "ogp_en.png")
        if "overseas" in path:
            ld = json.loads(page.locator('script[type="application/ld+json"]').inner_text())
            check(f"S5 /{path}: 構造化データ（WebApplication）が読める", ld.get("@type") == "WebApplication" and ld.get("url") == SITE + path)
        page.close()
    page = browser.new_page()
    page.goto(BASE + "ogp_en.png")
    size = page.evaluate("[document.images[0]?.naturalWidth, document.images[0]?.naturalHeight]")
    check("S5 ogp_en.png が 1200×630 で読める", size == [1200, 630], str(size))
    page.close()

    # ---- S6 サイトマップ ----
    sm = (ROOT / "sitemap.xml").read_text(encoding="utf-8") if not LIVE else None
    if LIVE:
        page = browser.new_page()
        sm = page.goto(BASE + "sitemap.xml").text()
        page.close()
    locs = [e.text for e in ET.fromstring(sm).iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
    check("S6 サイトマップに州のページが全部", all(f"{SITE}en/overseas/{k}/" in locs for k in STATES), str(len(locs)))
    missing = [u for u in locs if not (ROOT / (u[len(SITE):] + ("index.html" if u.endswith("/") else ""))).exists()]
    check("S6 サイトマップの URL はどれもファイルがある", not missing, str(missing))
    browser.close()

n = sum(ok for _, ok in results)
print(f"{n}/{len(results)} PASS")
sys.exit(0 if n == len(results) else 1)
