"""海外の「今はない場所」（/overseas/・/en/overseas/。2026-12-08 までは確認用ページ overseas/test.html で流していた）の E2E チェック。

仕様 docs/spec/overseas_lost_places.md・テスト設計 docs/test_design/overseas_lost_places.md。
写真の配信元（各国）に実際につないで確かめるので、ネットにつながっている必要がある。

    .venv/bin/python tests/e2e/overseas_lost_places_check.py
    .venv/bin/python tests/e2e/overseas_lost_places_check.py https://immersamap.github.io/   # 公開サイト
    .venv/bin/python tests/e2e/overseas_lost_places_check.py --shots docs/test_results/xxx   # 画面写真も保存
"""
import json
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
argv = sys.argv[1:]
SHOTS = None
if "--shots" in argv:
    i = argv.index("--shots")
    SHOTS = argv[i + 1]
    del argv[i:i + 2]
BASE = argv[0].rstrip("/") + "/" if argv else ROOT.as_uri() + "/"
# 2026-12-08 オーナーの OK で本番へ入れ、確認用ページ（overseas/test.html・en/overseas/test.html）は消した
URL_JA = BASE + "overseas/index.html"
URL_EN = BASE + "en/overseas/index.html"

# データのファイル → その地域の街（地図の真ん中をここに置くとそのファイルを読む）
CITIES = {
    "tw": ("台北", 25.0478, 121.5170), "ch": ("チューリッヒ", 47.3769, 8.5417), "wien": ("ウィーン", 48.2082, 16.3738),
    "berlin": ("ベルリン", 52.5200, 13.4050), "nrw": ("エッセン", 51.4556, 7.0116), "vl": ("アントワープ", 51.2194, 4.4025), "bru": ("ブリュッセル", 50.8467, 4.3525), "toronto": ("トロント", 43.6534, -79.3841),
    "fr": ("パリ", 48.8566, 2.3522), "es": ("マドリード", 40.4169, -3.7035), "us": ("ウィルミントン", 39.7400, -75.5500),
}
FILE_OF = {"jp": "jp", "tpe": "tw", "tw": "tw", "ch": "ch", "wien": "wien", "berlin": "berlin", "nrw": "nrw", "ruhr": "nrw",
           "vl": "vl", "bru": "bru", "fr": "fr", "es": "es", "cat": "es", "eus": "es", "us_de": "us", "us_nj": "us", "us_ct": "us", "us_ri": "us", "us_dc": "us", "toronto": "toronto"}
SPORTPALAST = "Q686156"   # ベルリン・スポーツ宮殿（1910〜1973年）
KORAKUEN = "Q473519"      # 後楽園球場（1937〜1987年）
CHECKPOINT = "Q68689"     # チェックポイント・チャーリー（1961〜1990年）

results = []


def overlap(a, b):
    """2つの四角（bounding_box）が重なるか。辺が接するだけなら重ならない。"""
    return a["x"] < b["x"] + b["width"] and b["x"] < a["x"] + a["width"] and a["y"] < b["y"] + b["height"] and b["y"] < a["y"] + a["height"]


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))


def shot(page, name):
    if SHOTS:
        page.screenshot(path=f"{SHOTS}_{name}.jpg", quality=80)


def lo(page):
    return page.evaluate("(() => { const s = window.__lostOv(); delete s.candidates; delete s.probe; delete s.items; delete s.probeUrl; return s; })()")


def open_page(browser, url=URL_JA, w=1366, h=800, init=None, hash_="", on=True):
    page = browser.new_page(service_workers="block", viewport={"width": w, "height": h}, locale="ja-JP")
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    if init:
        page.add_init_script(init)
    page.goto(url + hash_)
    page.wait_for_function("typeof window.__overseas === 'function'")
    # 今はない場所のスイッチは最初は切れている（2026-12-07 オーナー要望）。地図に出すテストでは入れる
    if on and page.locator("#lost-master").count() and page.get_attribute("#lost-master", "aria-checked") != "true":
        page.click("#lost-master")
    return page


def goto_view(page, lat, lng, z):
    page.evaluate(f"void window.__overseasMap.setView([{lat}, {lng}], {z}, {{ animate:false }})")
    page.wait_for_timeout(300)


def wait_file(page, f, timeout=15000):
    page.wait_for_function(f"window.__lostOv().files[{json.dumps(f)}] === 'ok' || window.__lostOv().files[{json.dumps(f)}] === 'failed'",
                           timeout=timeout)
    return lo(page)["files"].get(f)


def open_popup(page, qid):
    """そのアイコン（寄ったとき）を押して説明を開き、写真の確認が終わるまで待つ"""
    page.evaluate(f"""(() => {{ const p = window.__lostOv().items().find(x => x.qid === {json.dumps(qid)});
        window.__overseasMap.setView([p.lat, p.lng], 16, {{ animate:false }}); }})()""")
    page.wait_for_timeout(500)
    # 名前に記号が入っていても探せるよう、title が同じアイコンに印を付けてから押す
    page.evaluate(f"""(() => {{ const n = window.__lostOv().items().find(x => x.qid === {json.dumps(qid)}).name;
        document.querySelectorAll('[data-qa]').forEach(e => e.removeAttribute('data-qa'));
        const el = [...document.querySelectorAll('.leaflet-marker-icon')].find(e => e.getAttribute('title') === n);
        if (el) el.setAttribute('data-qa', 'target'); }})()""")
    page.locator('[data-qa="target"]').click()
    page.wait_for_function("(() => { const b = document.querySelector('.lost-popup-layers'); return b && !/探しています/.test(b.textContent); })()",
                           timeout=30000)
    return page.inner_text(".lost-popup")


with sync_playwright() as p:
    browser = p.chromium.launch()

    # ---- O1 置き場所（2026-12-08 本番へ。前は「本番には出ない」を確かめていた）----
    page = open_page(browser, URL_EN, on=False)
    check("O1 本番の英語の海外ページにも今はない場所がある", page.locator("#lost-wrap").count() == 1
          and page.evaluate("typeof window.__lostOv === 'function' && typeof window.__overseasApi === 'object'"))
    page.close()
    page = open_page(browser, on=False)
    check("O1 スイッチは最初は切れている（2026-12-07 オーナー要望）", page.get_attribute("#lost-master", "aria-checked") == "false"
          and lo(page)["master"] is False)
    goto_view(page, *CITIES["berlin"][1:], 13)
    page.wait_for_timeout(500)
    check("O1 切れているあいだは、地域に入ってもデータを読まない", lo(page)["files"] == {}, str(lo(page)["files"]))
    page.click("#lost-master")
    check("O1 入れるとその地域のデータを読んで出す", wait_file(page, "berlin") == "ok" and lo(page)["shown"] > 0, str(lo(page)["shown"]))
    page.close()
    page = open_page(browser, on=False)
    page.click("#lost-toggle")
    goto_view(page, *CITIES["wien"][1:], 13)
    check("O1 切れていても、種類のパネルを開いていれば読む（件数を出すため）", wait_file(page, "wien") == "ok"
          and lo(page)["shown"] == 0, str(lo(page)))
    page.close()
    page = open_page(browser)
    check("O1 本番のページは検索に載る（index）", page.locator('meta[name="robots"][content*="noindex"]').count() == 0
          and page.locator('link[rel="canonical"]').get_attribute("href") == "https://immersamap.github.io/overseas/")
    check("O1 本番のページにはスイッチと種類のボタンがある", page.locator("#lost-master").count() == 1 and page.locator("#lost-toggle").count() == 1)

    # ---- O2 地域に入ったときだけ読む ----
    # 2026-12-08 オーナー承認で日本も出すことにした（前は「日本では読まない」を確かめていた）。
    # 「データがありません」は、データの無い地域（バイエルン）で確かめる
    check("O2 日本（東京）では日本のファイルだけ読んで出す", wait_file(page, "jp") == "ok" and list(lo(page)["files"]) == ["jp"]
          and lo(page)["shown"] > 0, str(lo(page)["files"]))
    goto_view(page, 48.1372, 11.5755, 13)   # ミュンヘン（バイエルン。古地図だけで今はない場所は入れていない）
    page.wait_for_timeout(300)
    check("O2 データの無い地域（バイエルン）ではパネルに「データがありません」",
          "データがありません" in page.evaluate("document.getElementById('lost-status').textContent") and list(lo(page)["files"]) == ["jp"],
          page.evaluate("document.getElementById('lost-status').textContent"))
    goto_view(page, *CITIES["berlin"][1:], 13)
    check("O2 ベルリンに入るとベルリンのファイルだけ足して読む", wait_file(page, "berlin") == "ok" and list(lo(page)["files"]) == ["jp", "berlin"],
          str(lo(page)["files"]))
    goto_view(page, 51.4556, 7.0116, 13)   # エッセン（ルール地方）
    check("O2 ルール地方では NRW のファイルを読む", wait_file(page, "nrw") == "ok")
    goto_view(page, 41.387, 2.170, 13)     # バルセロナ（カタルーニャ）
    check("O2 カタルーニャではスペインのファイルを読む", wait_file(page, "es") == "ok")

    # ---- O3 全地域のデータ ----
    for f, (city, lat, lng) in CITIES.items():
        goto_view(page, lat, lng, 12)
        check(f"O3 {city}（{f}.js）が読める", wait_file(page, f) == "ok")
    items = page.evaluate("window.__lostOv().items()")
    by_file = {}
    for it in items:
        by_file.setdefault(FILE_OF.get(it["region"]), []).append(it)
    for f in CITIES:
        n = len(by_file.get(f, []))
        check(f"O3 {f} の件数が 50 件以上", n >= 50, str(n))
    check("O3 どの点もページの地域判定でそのファイルの地域に入る", None not in by_file)
    check("O3 qid が重ならない", len({i["qid"] for i in items}) == len(items))
    check("O3 なくなった年はその地域のいちばん古い写真より後",
          # 日本は /map/ と同じデータ（/map/ の決まりで 1900年より後になくなったもの）。2026-12-08 日本を足した
          all(i["end"] > {"jp": 1900, "tw": 1944, "ch": 1926, "wien": 1938, "berlin": 1953, "nrw": 1926, "vl": 1971, "bru": 1930, "toronto": 1939, "fr": 1950, "es": 1945, "us": 1920}[FILE_OF[i["region"]]]
              for i in items))
    sizes = {f.name: f.stat().st_size // 1024 for f in (ROOT / "overseas" / "lost_places").glob("*.js")}
    # 日本だけは /map/ と同じ件数なので 700KB まで（2026-12-08 オーナー承認。仕様の非機能要件）
    check("O3 1地域のファイルは 300KB まで（日本は 700KB まで）",
          all(kb <= (700 if name == "jp.js" else 300) for name, kb in sizes.items()), str(sizes))
    no_ja = [i for i in items if not i["ja"]]
    check("O3 日本語の名前が無いものは英語・現地の言葉で出す（名前が空のものは無い）",
          len(no_ja) > 0 and all(i["name"] for i in items), f"日本語なし {len(no_ja)}/{len(items)}")

    # ---- O4 年代で絞る・スイッチ・種類 ----
    goto_view(page, 52.5075, 13.3904, 12)   # ベルリン中心
    page.evaluate("window.__overseas && 0")
    stops = page.evaluate("window.__overseas().stops")
    page.evaluate("(() => { const el = document.getElementById('era'); el.value = 0; el.dispatchEvent(new Event('change')); })()")
    page.wait_for_timeout(400)
    s = lo(page)
    check("O4 ベルリン 1953年では 1961年にできたチェックポイント・チャーリーは出ない", CHECKPOINT not in page.evaluate("window.__lostOv().shownQids"))
    check("O4 1953年にあったスポーツ宮殿は出る", SPORTPALAST in page.evaluate("window.__lostOv().shownQids"))
    n1953 = s["shown"]
    page.evaluate("(() => { const el = document.getElementById('era'); el.value = el.max; el.dispatchEvent(new Event('change')); })()")
    page.wait_for_timeout(400)
    check("O4 最新の写真では絞らない（チェックポイント・チャーリーも出る）", CHECKPOINT in page.evaluate("window.__lostOv().shownQids")
          and lo(page)["shown"] > n1953, f"{n1953} → {lo(page)['shown']}")
    check("O4 「年にあったもの」の説明は最新では「効きます」", "効きます" in page.evaluate("document.getElementById('lost-era-note').textContent"))
    page.click("#lost-master")
    check("O4 スイッチを切ると全部消える", lo(page)["shown"] == 0 and lo(page)["master"] is False)
    page.click("#lost-master")
    page.click("#lost-toggle")
    check("O4 種類のパネルが開き、件数が出る", page.is_visible("#lost-panel") and re.search(r"\d", page.inner_text("#lost-count-other")))
    shot(page, "berlin_panel")
    page.uncheck("#lost-show-other")
    check("O4 種類を隠すとその種類は消える", all(i["grp"] != "other" for i in page.evaluate("window.__lostOv().items()")
                                                if i["qid"] in page.evaluate("window.__lostOv().shownQids")))
    page.click("#lost-none")
    check("O4 すべて隠す", lo(page)["shown"] == 0)
    page.click("#lost-all")
    check("O4 すべて表示で駅も出る", lo(page)["on"]["station"] is True and lo(page)["shown"] > 0)
    page.keyboard.press("Escape")
    check("O4 Esc でパネルが閉じる", page.is_hidden("#lost-panel"))

    # ---- O5 説明とその頃の写真 ----
    txt = open_popup(page, SPORTPALAST)
    check("O5 説明に名前・年・出典", "スポーツ宮殿" in txt and "1910年〜1973年" in txt and "Wikidata" in txt, txt.replace("\n", " / "))
    check("O5 写っている年（1953）のボタンが出る", page.locator(".lost-popup-layers button[data-layer='ber_1953']").count() == 1)
    shot(page, "berlin_sportpalast_popup")
    page.locator(".lost-popup-layers button[data-layer='ber_1953']").click()
    page.wait_for_timeout(800)
    st = page.evaluate("window.__overseas()")
    check("O5 押すとその年の写真・濃さ100%・ズーム17", st["layer"] == "ber_1953" and page.input_value("#opacity") == "100"
          and page.evaluate("window.__overseasMap.getZoom()") >= 17, f"{st['layer']} {page.input_value('#opacity')}")
    check("O5 写真を変えても説明は開いたまま", page.locator(".lost-popup").count() == 1)
    shot(page, "berlin_sportpalast_1953")
    page.locator(".leaflet-popup-close-button").click()
    page.evaluate("(() => { const el = document.getElementById('era'); el.value = el.max; el.dispatchEvent(new Event('change')); })()")
    txt = open_popup(page, CHECKPOINT)
    check("O5 あった期間の写真が無いときは「◯◯年から」", "1953年から" in txt, txt.replace("\n", " / "))

    # ---- O6 写真が多い地域の間引き（スイス・NRW は毎年ある）----
    goto_view(page, *CITIES["ch"][1:], 12)
    wait_file(page, "ch")
    res = page.evaluate("""(() => { const out = [];
      for (const it of window.__lostOv().items().filter(x => x.region === 'ch' && x.start && x.end - x.start > 30)) {
        out.push({ qid:it.qid, start:it.start, end:it.end, c:window.__lostOv().candidates(it.qid) }); if (out.length >= 5) break; }
      return out; })()""")
    ok = bool(res) and all(len(r["c"]) <= 8 for r in res)
    check("O6 スイスでも確かめる写真は8つまで", ok, str([(r["qid"], len(r["c"])) for r in res]))
    # なくなる直前の年を必ず含む
    last_ok = all(r["c"] and int(re.sub(r"\D", "", r["c"][-1])[:4]) == max(y for y in [1926, 1927, *range(1929, 2025)] if y < r["end"] and y >= r["start"])
                  for r in res if r["c"])
    check("O6 なくなる直前の年を必ず入れる", last_ok, str([(r["end"], r["c"][-1] if r["c"] else None) for r in res]))

    # ---- O7 各地域の配信元に、その地点の写真を確かめに行ける（CORS で止まらない）----
    for f, (city, lat, lng) in CITIES.items():
        goto_view(page, lat, lng, 12)
        wait_file(page, f)
        out = page.evaluate(f"""(async () => {{
          const all = window.__lostOv().items().filter(x => {json.dumps([k for k, v in FILE_OF.items() if v == f])}.includes(x.region))
            .map(x => ({{ ...x, d:Math.hypot(x.lat - {lat}, x.lng - {lng}) }})).sort((a, b) => a.d - b.d);
          const st = {{ ok:0, none:0, error:0 }}, tried = [];
          for (const it of all) {{
            const c = window.__lostOv().candidates(it.qid);
            if (!c.length) continue;
            for (const id of c.slice(-2)) {{ const r = await window.__lostOv().probe(it.qid, id); st[r]++; tried.push(id + ':' + r); }}
            if (tried.length >= 6) break;
          }}
          return {{ st, tried }};
        }})()""")
        check(f"O7 {city} の写真を確かめられる（つながらないが無く、写っているものがある）",
              out["st"]["error"] == 0 and out["st"]["ok"] > 0, f"{out['st']} {' '.join(out['tried'])}")
    check("O7 画面のエラーなし", not page.errors, "; ".join(page.errors[:3]))
    page.close()

    # ---- O8 異常系: データが読めない → 次に入ったら読み直す ----
    BREAK = """(() => { const d = Object.getOwnPropertyDescriptor(HTMLScriptElement.prototype, 'src');
      Object.defineProperty(HTMLScriptElement.prototype, 'src', { get:d.get, set(v) {
        if (window.__breakLost && /lost_places\\/berlin\\.js/.test(v)) v = v.replace('berlin.js', 'nonexistent.js');
        d.set.call(this, v); } });
      window.__breakLost = true; })();"""
    page = open_page(browser, init=BREAK)
    goto_view(page, *CITIES["berlin"][1:], 13)
    check("O8 データが読めないと failed になる", wait_file(page, "berlin") == "failed")
    page.click("#lost-toggle")   # パネルを開くと読み直す（まだ壊したまま）ので、もう一度失敗するのを待つ
    try:
        page.wait_for_function("/読み込めませんでした/.test(document.getElementById('lost-status').textContent)", timeout=15000)
    except Exception:
        pass
    check("O8 パネルに「読み込めませんでした」", "読み込めませんでした" in page.inner_text("#lost-status"))
    check("O8 写真の切り替えは動く（年を変えられる）", page.evaluate("window.__overseas().country") == "berlin")
    page.keyboard.press("Escape")
    page.evaluate("window.__breakLost = false")
    # 画面の文（地図を動かすと、もう一度読みます）のとおり、同じ地域の中で動かしても読み直す（2026-12-24）
    goto_view(page, CITIES["berlin"][1] + 0.01, CITIES["berlin"][2] + 0.01, 13)
    check("O8 同じ地域の中で地図を動かしても読み直す", wait_file(page, "berlin") == "ok")
    goto_view(page, 48.8566, 2.3522, 12)   # パリへ出て
    goto_view(page, *CITIES["berlin"][1:], 13)   # 戻る
    check("O8 次にその地域に入ったら読み直す", wait_file(page, "berlin") == "ok")
    page.close()

    # ---- O9 異常系: 配信元につながらない・範囲の外 ----
    page = open_page(browser)
    page.route("**/gdi.berlin.de/**", lambda r: r.abort())
    goto_view(page, *CITIES["berlin"][1:], 13)
    wait_file(page, "berlin")
    page.evaluate("(() => { const el = document.getElementById('era'); el.value = el.max; el.dispatchEvent(new Event('change')); })()")
    txt = open_popup(page, SPORTPALAST)
    check("O9 配信元につながらないと「返事がありません」", "返事がありません" in txt, txt.replace("\n", " / "))
    page.unroute("**/gdi.berlin.de/**")
    page.route("**/gdi.berlin.de/**", lambda r: r.fulfill(status=200, content_type="image/png", body=b"\x89PNG\r\n\x1a\n" + b"\0" * 100))
    page.locator(".leaflet-popup-close-button").click()
    page.wait_for_timeout(300)
    txt = open_popup(page, SPORTPALAST)
    check("O9 失敗は覚えず、次に押すと確かめ直す（空の画像なら「範囲から外れています」）", "外れています" in txt, txt.replace("\n", " / "))
    page.unroute("**/gdi.berlin.de/**")
    page.close()

    # ---- O10 異常系: 名前に HTML が入っていても、そのまま文字で出す ----
    EVIL = """(() => { const data = { source:'test', fields:['qid','name_ja','name_en','name_local','lat','lng','start','end','cat','type_ja','type_en','jawiki','enwiki','localwiki','grp'],
      items:[['Q999999001','<img src=x onerror="window.__xss=1">','<b>x</b>','',52.52,13.405,1900,1990,'facility','<i>t</i>','','','','de:"><script>','other']] };
      window.LOST_PLACES_OV = {}; Object.defineProperty(window.LOST_PLACES_OV, 'berlin', { get:() => data, set:() => {} }); })();"""
    page = open_page(browser, init=EVIL)
    goto_view(page, 52.52, 13.405, 13)
    wait_file(page, "berlin")
    txt = open_popup(page, "Q999999001")
    check("O10 名前の HTML は実行されず文字で出る", page.evaluate("window.__xss === undefined") and "<img" in txt
          and page.locator(".lost-popup img, .lost-popup b").count() == 0, txt.replace("\n", " / ")[:120])
    page.close()

    # ---- O11 スマホ ----
    page = open_page(browser, w=390, h=844)
    goto_view(page, *CITIES["berlin"][1:], 14)
    wait_file(page, "berlin")
    page.wait_for_timeout(300)
    wb = page.locator("#where").bounding_box()
    cb = page.locator(".lost-chip").bounding_box()
    lg = page.locator("#lang").bounding_box()
    # 2026-12-08 上のバーを足し、スイッチと言葉のボタンはバーの中・場所のボタンはバーの下になった。
    # 確かめることは変えず「どれとも重ならない」を、横の並びでなく四角の重なりで見る
    check("O11 スマホでスイッチが場所のボタン・言葉のボタンに重ならない",
          not overlap(cb, wb) and not overlap(cb, lg), f"where={wb} chip={cb} lang={lg}")
    check("O11 国名は切れない（「場所を変える」を隠して国名を出す）",
          page.evaluate("(() => { const e = document.getElementById('where-name'); return e.scrollWidth <= e.clientWidth + 1; })()"))
    page.click("#lost-toggle")
    pb = page.locator("#lost-panel").bounding_box()
    check("O11 パネルが画面内に収まる", pb["x"] >= 0 and pb["x"] + pb["width"] <= 390 and pb["y"] + pb["height"] <= 844, str(pb))
    shot(page, "sp_panel")
    page.keyboard.press("Escape")
    txt = open_popup(page, SPORTPALAST)
    pop = page.locator(".leaflet-popup").bounding_box()
    sheet = page.locator("#panel").bounding_box()
    check("O11 スマホで説明が下のシートに隠れない", pop["y"] + pop["height"] <= sheet["y"] + 1, f"pop={pop} sheet={sheet}")
    shot(page, "sp_popup")
    check("O11 画面のエラーなし", not page.errors, "; ".join(page.errors[:3]))
    page.close()

    # ---- O12 上のバー（2026-12-08 オーナー依頼「日本の地図と同じようにトップにバー」）----
    for label, w, h in [("PC", 1280, 800), ("スマホ縦", 360, 640), ("スマホ横", 844, 390)]:
        page = open_page(browser, w=w, h=h, on=False)
        bar = page.locator("#bar").bounding_box()
        boxes = {sel: page.locator(sel).bounding_box() for sel in ["#brand", ".lost-chip", "#lang"]}
        inside = all(b["y"] >= bar["y"] and b["y"] + b["height"] <= bar["y"] + bar["height"] and b["x"] >= 0 and b["x"] + b["width"] <= w
                     for b in boxes.values())
        check(f"O12 {label}：バーが画面の上の端いっぱいにあり、ロゴ・スイッチ・言葉のボタンがバーの中",
              bar["y"] == 0 and bar["width"] == w and 44 <= bar["height"] <= 56 and inside, f"bar={bar} {boxes}")
        check(f"O12 {label}：ロゴ・スイッチ・言葉のボタンが互いに重ならない",
              not overlap(boxes["#brand"], boxes[".lost-chip"]) and not overlap(boxes[".lost-chip"], boxes["#lang"]), str(boxes))
        href = page.eval_on_selector("#brand", "el => el.href")
        check(f"O12 {label}：バーのロゴでトップページへ", href == BASE and page.is_visible("#brand span"), href)
        # 2026-12-11 幅 900px 以上は場所のボタンの代わりに、バーの中に国旗が並ぶ。国旗もロゴ・スイッチと重ならないこと
        if page.is_visible("#flagbar"):
            fb = page.locator("#flagbar").bounding_box()
            check(f"O12 {label}：国旗はバーの中で、ロゴ・スイッチ・言葉のボタンと重ならない",
                  fb["y"] >= bar["y"] and fb["y"] + fb["height"] <= bar["y"] + bar["height"]
                  and not any(overlap(fb, x) for x in boxes.values()), f"{fb} {boxes}")
        under = {sel: page.locator(sel).bounding_box() for sel in ["#map", "#where", ".leaflet-control-zoom", "#opacity-control"]
                 if page.is_visible(sel)}
        low = [k for k, b in under.items() if b["y"] < bar["y"] + bar["height"] - 1]
        check(f"O12 {label}：地図・場所のボタン・ズーム・濃さはバーの下", not low, str(under))
        pb = page.locator("#panel").bounding_box()
        check(f"O12 {label}：操作パネルはバーに重ならず画面内", pb["y"] >= bar["height"] - 1 and pb["y"] + pb["height"] <= h + 1, str(pb))
        check(f"O12 {label}：横にはみ出さない", page.evaluate("document.documentElement.scrollWidth") <= w)
        shot(page, f"bar_{w}x{h}")
        check(f"O12 {label}：画面のエラーなし", not page.errors, "; ".join(page.errors[:3]))
        page.close()

    # ---- O13 英語のページ（2026-12-08 オーナー指摘「英語版にするとバーや今はない場所がなくなる」。本番へ入れてからは本番の日英で）----
    page = open_page(browser, on=False)
    href = page.eval_on_selector("#lang", "el => el.href.split('#')[0]")
    check("O13 日本語のページの English は英語のページへ", href == BASE + "en/overseas/", href)
    page.close()
    page = open_page(browser, url=URL_EN)
    check("O13 英語のページは検索に載る（index）・canonical は英語のページ",
          page.locator('meta[name="robots"][content*="noindex"]').count() == 0
          and page.locator('link[rel="canonical"]').get_attribute("href") == "https://immersamap.github.io/en/overseas/")
    check("O13 英語のページにもバーとスイッチがある",
          page.is_visible("#bar") and page.is_visible(".lost-chip") and "Lost places" in page.inner_text("#lost-toggle"),
          page.inner_text("#bar").replace("\n", " / "))
    # 2026-12-24：説明を開いたまま縮尺 13 をまたいでも閉じない／英語のページの年の名前は英語
    goto_view(page, *CITIES["berlin"][1:], 13)
    wait_file(page, "berlin")
    open_popup(page, SPORTPALAST)
    page.wait_for_selector(".lost-popup-layers button", timeout=30000)   # 英語では「Looking for photos…」なので、ボタンが出るまで待つ
    years = page.eval_on_selector_all(".lost-popup-layers button", "els => els.map(e => e.textContent)")
    check("O16 英語のページ：説明の年のボタンに日本語が無い", years and not any(re.search(r"[ぁ-ん一-龥]", y) for y in years), ",".join(years))
    page.evaluate("void window.__overseasMap.setZoom(12, { animate:false })")
    page.wait_for_timeout(600)
    check("O16 説明を開いたまま引いても（ズーム 12）閉じない", page.locator(".lost-popup-layers").count() == 1)
    page.locator(".lost-popup-layers button").first.click()
    page.wait_for_timeout(1500)
    check("O16 年を選んでも説明が開いたまま", page.locator(".lost-popup-layers").count() == 1)
    check("O16 英語のページ：パネルの「いま」の年に日本語が無い", "Now:" in (page.text_content("#lost-era-note") or "")
          and not re.search(r"[ぁ-ん一-龥]", page.text_content("#lost-era-note") or ""), page.text_content("#lost-era-note") or "")
    check("O13 英語のロゴは英語のトップ（/en/）へ", page.eval_on_selector("#brand", "el => el.href") == BASE + "en/")
    href = page.eval_on_selector("#lang", "el => el.href.split('#')[0]")
    check("O13 英語のページの 日本語 は日本語のページへ", href == BASE + "overseas/", href)
    goto_view(page, *CITIES["berlin"][1:], 14)
    st_ = wait_file(page, "berlin")
    page.wait_for_timeout(500)
    o = lo(page)
    check("O13 英語のページからも地域のデータが読める（/overseas/lost_places/ から）", st_ == "ok" and o["pins"] > 0, f"{st_} pins={o['pins']}")
    page.click("#lost-toggle")
    check("O13 種類のパネルが英語", "Choose what to show" in page.inner_text("#lost-panel"))
    shot(page, "en_test_panel")
    check("O13 画面のエラーなし", not page.errors, "; ".join(page.errors[:3]))
    page.close()

    # ---- O14 日本（2026-12-08 オーナー指摘「Japan だとアイコンが出ない」→ 日本も出すことにした）----
    page = open_page(browser)
    st_ = wait_file(page, "jp")
    o = lo(page)
    jp_items = [i for i in page.evaluate("window.__lostOv().items()") if i["region"] == "jp"]
    check("O14 日本のデータを読み、/map/ と同じくらいの数（3,000以上）がある", st_ == "ok" and len(jp_items) >= 3000, f"{st_} {len(jp_items)}")
    txt = open_popup(page, KORAKUEN)
    check("O14 後楽園球場：名前・あった年が出る", "後楽園球場" in txt and "1937" in txt and "1987" in txt, txt.replace("\n", " / ")[:150])
    btns = page.locator(".lost-popup-layers button").all_inner_texts()
    check("O14 後楽園球場：その頃の空中写真（1945〜50年など）へ切り替えるボタンが出る", any("1945" in b for b in btns), str(btns))
    page.locator(".lost-popup-layers button", has_text="1945").first.click()
    page.wait_for_timeout(500)
    check("O14 ボタンで 1945〜50年の写真に切り替わる", page.evaluate("window.__overseas().layer") == "ort_USA10", page.evaluate("window.__overseas().layer"))
    check("O14 日本語版 Wikipedia へのリンク", page.locator('.lost-popup a[href*="ja.wikipedia.org"]').count() == 1)
    shot(page, "jp_korakuen")
    check("O14 画面のエラーなし", not page.errors, "; ".join(page.errors[:3]))
    page.close()
    page = open_page(browser, url=URL_EN)
    wait_file(page, "jp")
    txt = open_popup(page, KORAKUEN)
    check("O14 英語のページでは英語の名前と種類（Korakuen Stadium）", "Korakuen Stadium" in txt and "defunct sports venue" in txt,
          txt.replace("\n", " / ")[:150])
    check("O14 英語のページは英語版 Wikipedia へ", page.locator('.lost-popup a[href*="en.wikipedia.org"]').count() == 1)
    check("O14 英語のページでも画面のエラーなし", not page.errors, "; ".join(page.errors[:3]))
    page.close()

    # ---- O15 アメリカ（2026-12-10 確認用ページで試し、同日オーナー確認で本番へ）----
    page = open_page(browser)
    goto_view(page, 39.7400, -75.5500, 13)   # ウィルミントン（デラウェア州）
    st_ = wait_file(page, "us")
    us_items = [i for i in page.evaluate("window.__lostOv().items()") if i["region"].startswith("us_")]
    check("O15 デラウェア州に入るとアメリカのファイル（us.js）を読み、100件以上ある", st_ == "ok" and len(us_items) >= 100,
          f"{st_} {len(us_items)}")
    # 作るツール（tools/build_lost_places_overseas.py の polys）とページの州の線（overseas.js の *_AREA）が合っているか
    outside = page.evaluate("""window.__lostOv().items().filter(x => x.region.startsWith('us_'))
        .filter(x => { const c = window.__overseasApi.countryAt(L.latLng(x.lat, x.lng)); return !c || !c.id.startsWith('us_'); })
        .map(x => x.name)""")
    raw = page.evaluate("window.LOST_PLACES_OV.us.items.length")
    check("O15 どの点もページの州の線の中（ツールの線とページの線が同じ）", not outside and raw == len(us_items), f"{raw} {len(us_items)} {outside[:5]}")
    check("O15 4州とワシントン D.C. に点がある（ロードアイランド・D.C. は 2026-12-24）", {"us_de", "us_nj", "us_ct", "us_ri", "us_dc"} <= {i["region"] for i in us_items},
          str(sorted({i["region"] for i in us_items})))
    check("O15 なくなった年は 1920年より後（いちばん古い写真）", all(i["end"] > 1920 for i in us_items))
    for name, lat, lng in [("ウィルミントン", 39.7400, -75.5500), ("ジャージーシティ", 40.7178, -74.0350), ("ハートフォード", 41.7640, -72.6830),
                           ("プロビデンス", 41.8240, -71.4128), ("ワシントン D.C.", 38.8899, -77.0091)]:
        goto_view(page, lat, lng, 12)
        out = page.evaluate(f"""(async () => {{
          const all = window.__lostOv().items().filter(x => x.region.startsWith('us_'))
            .map(x => ({{ ...x, d:Math.hypot(x.lat - {lat}, x.lng - {lng}) }})).sort((a, b) => a.d - b.d);
          const st = {{ ok:0, none:0, error:0 }}, tried = [];
          for (const it of all) {{
            const c = window.__lostOv().candidates(it.qid);
            if (!c.length) continue;
            for (const id of c.slice(-2)) {{ const r = await window.__lostOv().probe(it.qid, id); st[r]++; tried.push(id + ':' + r); }}
            if (tried.length >= 6) break;
          }}
          return {{ st, tried }};
        }})()""")
        check(f"O15 {name} の写真を確かめられる（つながらないが無く、写っているものがある）",
              out["st"]["error"] == 0 and out["st"]["ok"] > 0, f"{out['st']} {' '.join(out['tried'])}")
    # 説明を開いて、その頃の写真に切り替える（デラウェアの点で、写真が見つかるものを1つ）
    qid = page.evaluate("""(async () => {
      const all = window.__lostOv().items().filter(x => x.region === 'us_de' && x.grp !== 'station');
      for (const it of all) { const c = window.__lostOv().candidates(it.qid);
        for (const id of c) if (await window.__lostOv().probe(it.qid, id) === 'ok') return it.qid; }
      return null; })()""")
    check("O15 デラウェアに写真で確かめられる点がある", bool(qid), str(qid))
    if qid:
        txt = open_popup(page, qid)
        btn = page.locator(".lost-popup-layers button").first
        lid = btn.get_attribute("data-layer") if btn.count() else None
        check("O15 説明にその頃の写真のボタンが出る", bool(lid), txt.replace("\n", " / ")[:150])
        if lid:
            btn.click()
            page.wait_for_timeout(800)
            check("O15 押すとその年の写真になる", page.evaluate("window.__overseas().layer") == lid, page.evaluate("window.__overseas().layer"))
            try:   # 写真がそろってから撮る（読みかけだと前の年の写真が残って写る）
                page.wait_for_function("() => { const s = window.__overseas(); return s.tiles.ok > 0 && !s.loading && s.loadedLayers === 1; }", timeout=40000)
            except Exception:
                pass
            shot(page, "us_popup")
    check("O15 画面のエラーなし", not page.errors, "; ".join(page.errors[:3]))
    page.close()

    browser.close()

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} PASS")
sys.exit(1 if failed else 0)
