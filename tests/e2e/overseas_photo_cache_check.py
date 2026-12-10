"""海外ページの写真を残す Service Worker（overseas/sw.js）の E2E チェック。

設計 docs/design/overseas_photo_cache.md・テスト設計 docs/test_design/overseas_photo_cache.md。
Service Worker は https でしか動かない（file:// では登録しない）ので、公開サイトに対して流す。
配信元（デラウェア・コネチカット・ニュージャージー）に実際につなぐ。

    .venv/bin/python tests/e2e/overseas_photo_cache_check.py                       # 既定は公開サイト
    .venv/bin/python tests/e2e/overseas_photo_cache_check.py --shots docs/test_results/xxx
    .venv/bin/python tests/e2e/overseas_photo_cache_check.py --local   # 公開サイトのアドレスのまま、中身を手元のファイルで出す（マージ前）

--local は Web サーバーを立てず、Playwright が https://immersamap.github.io/ への問い合わせを手元のファイルで返す。
"""
import mimetypes
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
argv = sys.argv[1:]
LOCAL = "--local" in argv
if LOCAL:
    argv.remove("--local")
SHOTS = None
if "--shots" in argv:
    i = argv.index("--shots")
    SHOTS = argv[i + 1]
    del argv[i:i + 2]
BASE = (argv[0].rstrip("/") + "/") if argv else "https://immersamap.github.io/"
if not BASE.startswith("https://"):
    sys.exit("Service Worker は https でしか動かない。公開サイトのアドレスを渡す（例 https://immersamap.github.io/）")
URL_JA = BASE + "overseas/"
URL_EN = BASE + "en/overseas/"
CACHE = "overseas-photos-v1"
HARTFORD = (41.7700, -72.6800)
WILMINGTON = (39.7450, -75.5500)

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))


def shot(page, name):
    if SHOTS:
        page.screenshot(path=f"{SHOTS}_{name}.jpg", quality=80)


def serve_local(route):
    """--local：公開サイトのアドレスへの問い合わせを、手元のファイルで返す（ディレクトリは index.html）"""
    path = route.request.url[len(BASE):].split("#")[0].split("?")[0]
    f = ROOT / path
    if path == "" or path.endswith("/"):
        f = f / "index.html"
    if not f.is_file():
        return route.fulfill(status=404, body="not found")
    ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
    if ctype.startswith("text/") or ctype.endswith("javascript"):
        ctype += "; charset=utf-8"
    route.fulfill(status=200, body=f.read_bytes(), headers={"Content-Type": ctype})


def new_ctx(browser):
    ctx = browser.new_context(viewport={"width": 1366, "height": 800}, locale="ja-JP", service_workers="allow")
    if LOCAL:
        ctx.route(BASE + "**", serve_local)
    return ctx


def open_page(ctx, url, ll=None, zoom=16):
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto(url)
    page.wait_for_function("typeof window.__overseasApi === 'object'")
    if ll:
        page.evaluate(f"window.__overseasMap.setView([{ll[0]}, {ll[1]}], {zoom}, {{ animate:false }})")
        page.wait_for_timeout(300)
    return page


def show(page, lid, ll, zoom=16, timeout=60000):
    """その年の写真に切り替え、画面がそろうまでの秒数と数を返す"""
    t = time.time()
    page.evaluate(f"window.__overseasApi.showPhoto([{ll[0]}, {ll[1]}], {zoom}, '{lid}')")
    try:
        page.wait_for_function(f"""() => {{ const s = window.__overseas();
            return s.layer === '{lid}' && s.tiles.ok + s.tiles.err + s.tiles.blank >= 4 && !s.loading; }}""", timeout=timeout)
    except Exception:
        pass
    page.wait_for_timeout(300)
    return time.time() - t, page.evaluate("window.__overseas().tiles")


def cache_keys(page):
    return page.evaluate(f"caches.open('{CACHE}').then(c => c.keys()).then(ks => ks.map(r => r.url))")


def wait_controlled(page):
    """Service Worker が入って、このページを受け持つまで待つ（最初の1回は登録だけなので読み直す）"""
    page.evaluate("navigator.serviceWorker.ready")
    if not page.evaluate("!!navigator.serviceWorker.controller"):
        page.reload()
        page.wait_for_function("typeof window.__overseasApi === 'object'")
    return page.evaluate("!!navigator.serviceWorker.controller")


with sync_playwright() as p:
    browser = p.chromium.launch()

    # ---- S1 登録（日本語・英語）----
    ctx = new_ctx(browser)
    page = open_page(ctx, URL_JA)
    check("S1 日本語のページで Service Worker が入り、ページを受け持つ", wait_controlled(page))
    scope = page.evaluate("navigator.serviceWorker.getRegistration().then(r => r && r.scope)")
    check("S1 受け持つ範囲は /overseas/ だけ（/map/ などほかのページに広げない）", scope == URL_JA, str(scope))
    page.close()
    en = open_page(ctx, URL_EN)
    check("S1 英語のページでも入る（en/overseas/sw.js）", wait_controlled(en))
    check("S1 英語の範囲は /en/overseas/", en.evaluate("navigator.serviceWorker.getRegistration().then(r => r && r.scope)") == URL_EN)
    en.close()

    # ---- S2 一度見た写真は残り、2回目は配信元に頼まない ----
    page = open_page(ctx, URL_JA, HARTFORD)
    wait_controlled(page)
    page.evaluate(f"window.__overseasMap.setView([{HARTFORD[0]}, {HARTFORD[1]}], 16, {{ animate:false }})")
    t1, tiles1 = show(page, "ct_1934", HARTFORD)
    keys = cache_keys(page)
    ct = [k for k in keys if "Mosaic_1934_MAGIC" in k]
    check("S2 コネチカット 1934年（WMS）を見ると、そのタイルが残る", tiles1["ok"] > 0 and len(ct) >= tiles1["ok"] // 2, f"{tiles1} 残った {len(ct)}")
    page.close()
    # 2回目：配信元（cteco）への問い合わせを全部止めても、残したもので出る
    blocked = []
    ctx.route("**/cteco.uconn.edu/**", lambda r: (blocked.append(r.request.url), r.abort()))
    page = open_page(ctx, URL_JA, HARTFORD)
    t2, tiles2 = show(page, "ct_1934", HARTFORD)
    check("S2 配信元につながらなくても、残した写真で出る（読み込みの失敗0）", tiles2["ok"] > 0 and tiles2["err"] == 0, str(tiles2))
    check("S2 2回目は速い（1回目の半分より短い）", t2 < max(t1 / 2, 1.0), f"1回目 {t1:.1f}秒 2回目 {t2:.1f}秒")
    shot(page, "cache_ct_1934_offline")
    # 止める細工が Service Worker の問い合わせにも効いていることを確かめる（効いていないと、上の合格は配信元から取っただけかもしれない）
    page.evaluate("window.__overseasMap.setView([41.60, -72.75], 16, { animate:false })")   # まだ見ていない場所
    page.wait_for_timeout(4000)
    t = page.evaluate("window.__overseas().tiles")
    check("S2 （注入の確かめ）見ていない場所では止める細工が効き、写真が出ない", len(blocked) > 0 and t["ok"] == 0, f"止めた {len(blocked)} {t}")
    page.close()
    ctx.unroute("**/cteco.uconn.edu/**")

    # ---- S3 作り置きのタイル（デラウェア）も残る ----
    page = open_page(ctx, URL_JA, WILMINGTON)
    show(page, "de_1937", WILMINGTON)
    de = [k for k in cache_keys(page) if "DE_Imagery_1937" in k and "/tile/" in k]
    check("S3 デラウェア 1937年（作り置き）のタイルも残る", len(de) > 0, str(len(de)))

    # ---- S4 対象外：ニュージャージーの WMS・ほかの国・背景地図は残さない ----
    nj = (40.7300, -74.1700)
    show(page, "nj_1930", nj)
    keys = cache_keys(page)
    check("S4 ニュージャージーの WMS（img.nj.gov）は残さない（CORS が抜けるため）", not [k for k in keys if "img.nj.gov" in k],
          str(len([k for k in keys if "img.nj.gov" in k])))
    check("S4 ニュージャージー 1930年はこれまでどおり出る", page.evaluate("window.__overseas().tiles")["ok"] > 0)
    page.evaluate("window.__overseasMap.setView([40.4169, -3.7035], 15, { animate:false })")   # マドリード
    page.wait_for_timeout(3000)
    keys = cache_keys(page)
    check("S4 アメリカ以外の配信と背景地図は残さない", all(any(h in k for h in ("firstmap.delaware.gov", "cteco.uconn.edu", "maps.nj.gov")) for k in keys),
          str([k for k in keys if not any(h in k for h in ("firstmap.delaware.gov", "cteco.uconn.edu", "maps.nj.gov"))][:3]))
    check("S4 しまったものには、しまった時刻が付く", page.evaluate(f"""caches.open('{CACHE}').then(c => c.keys().then(ks => c.match(ks[0])))
        .then(r => Number(r.headers.get('x-immersa-cached-at')) > Date.now() - 3600e3)"""))
    page.close()

    # ---- S5 異常系：配信元の 400・500 は残さない（次に頼み直せるように）----
    page = open_page(ctx, URL_JA, HARTFORD)
    page.evaluate(f"caches.open('{CACHE}').then(c => c.keys().then(ks => Promise.all(ks.map(k => c.delete(k)))))")
    busy = []
    ctx.route("**/Ortho_1990/**", lambda r: (busy.append(1), r.fulfill(status=400, body="busy")))
    _, t = show(page, "ct_1990", HARTFORD, timeout=20000)
    keys = cache_keys(page)
    check("S5 （注入の確かめ）400 が返り、画面では読み込みの失敗になる", len(busy) > 0 and t["err"] > 0, f"{len(busy)} {t}")
    check("S5 400 が返ったタイルは残さない", not [k for k in keys if "Ortho_1990" in k], str(len([k for k in keys if "Ortho_1990" in k])))
    ctx.unroute("**/Ortho_1990/**")
    page.close()

    # ---- S6 異常系：古い（30日より前）ものは頼み直す。配信元につながらなければ古いものを出す ----
    page = open_page(ctx, URL_JA, HARTFORD)
    show(page, "ct_1934", HARTFORD)
    # しまった時刻を 31日前に書き換える
    n_old = page.evaluate(f"""(async () => {{ const c = await caches.open('{CACHE}'); let n = 0;
        for (const k of await c.keys()) {{ if (!k.url.includes('Mosaic_1934_MAGIC')) continue;
          const r = await c.match(k); const h = new Headers(r.headers); h.set('x-immersa-cached-at', String(Date.now() - 31 * 86400e3));
          await c.put(k, new Response(await r.blob(), {{ status:r.status, headers:h }})); n++; }} return n; }})()""")
    page.close()
    ctx.route("**/cteco.uconn.edu/**", lambda r: r.abort())
    page = open_page(ctx, URL_JA, HARTFORD)
    _, tiles = show(page, "ct_1934", HARTFORD)
    check("S6 古くなったものでも、配信元につながらなければそれを出す", n_old > 0 and tiles["ok"] > 0 and tiles["err"] == 0, f"古くした {n_old} {tiles}")
    page.close()
    ctx.unroute("**/cteco.uconn.edu/**")
    page = open_page(ctx, URL_JA, HARTFORD)
    show(page, "ct_1934", HARTFORD)
    fresh = page.evaluate(f"""(async () => {{ const c = await caches.open('{CACHE}'); let n = 0, all = 0;
        for (const k of await c.keys()) {{ if (!k.url.includes('Mosaic_1934_MAGIC')) continue; all++;
          const r = await c.match(k); if (Number(r.headers.get('x-immersa-cached-at')) > Date.now() - 3600e3) n++; }} return [n, all]; }})()""")
    check("S6 つながれば古いものは取り直して、しまった時刻が新しくなる", fresh[0] > 0, f"新しい {fresh[0]}/{fresh[1]}")
    check("S6 画面のエラーなし", not page.errors, "; ".join(page.errors[:3]))
    page.close()

    # ---- S7 版を上げたら古い入れ物を消す（activate）----
    page = open_page(ctx, URL_JA)
    page.evaluate("caches.open('overseas-photos-v0').then(c => c.put('https://cteco.uconn.edu/x', new Response('x')))")
    page.evaluate("caches.open('immersa-other').then(c => c.put('https://example.com/x', new Response('x')))")
    page.evaluate("navigator.serviceWorker.getRegistration().then(r => r.unregister())")
    page.close()
    page = open_page(ctx, URL_JA)
    wait_controlled(page)
    page.wait_for_timeout(1000)
    names = page.evaluate("caches.keys()")
    check("S7 入れ直したとき、古い版（overseas-photos-v0）は消し、ほかの用途の入れ物は残す",
          "overseas-photos-v0" not in names and "immersa-other" in names, str(names))
    page.evaluate("caches.delete('immersa-other')")
    page.close()
    ctx.close()

    browser.close()

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} PASS")
sys.exit(1 if failed else 0)
