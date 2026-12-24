"""「今はない場所」の E2E チェック（本番 map/index.html。2026-12-07 までは確認用ページ map/lost-places-test.html で流していた）。

テスト設計は docs/test_design/lost_places.md。
国土地理院の検索・タイルに実際につなぐので、ネットにつながっている必要がある。

    .venv/bin/python tests/e2e/lost_places_check.py
    .venv/bin/python tests/e2e/lost_places_check.py https://immersamap.github.io/   # 公開サイト
    .venv/bin/python tests/e2e/lost_places_check.py --shots docs/test_results/xxx   # 画面写真も保存
"""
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
URL = BASE + "map/index.html"
MAIN_URL = BASE + "map/index.html"

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))


def shot(page, name):
    if SHOTS:
        page.screenshot(path=f"{SHOTS}_{name}.jpg", quality=80)


def st(page):
    return page.evaluate("window.__lost()")


def switch_on(page):
    """今はない場所のスイッチは最初は切れている（2026-12-07 オーナー要望）ので、地図に出すテストでは入れる"""
    if page.get_attribute("#lost-master", "aria-checked") != "true":
        page.click("#lost-master")


def open_page(page, query="", on=True):
    page.goto(URL + query)
    page.wait_for_function("typeof window.__lost === 'function'", timeout=20000)
    if on:
        switch_on(page)


def search(page, text):
    page.fill("#search-input", "")
    page.type("#search-input", text, delay=20)
    page.wait_for_selector("#search-results.show .search-result", timeout=15000)


def pick(page, name):
    """検索結果から、名前がちょうど name の行を押す（外からの候補が後から届いて並びが変わるので、先頭を押さない）"""
    # 名前の合った所は <b> で囲むので、:text-is ではなく文字列全体を正規表現で比べる
    exact = page.locator(".search-result-name", has_text=re.compile("^" + re.escape(name) + "$"))
    row = page.locator("#search-results .search-result").filter(has=exact).first
    row.wait_for(timeout=15000)
    row.click()


def popup_buttons(page, name="後楽園球場"):
    # 選んだ場所の説明が開き、「探しています…」が消えてボタンか説明が出るまで待つ
    # （前の場所の説明を読まないよう、名前で確かめる）
    page.wait_for_function(
        "(name) => { const n = document.querySelector('.lost-popup-name');"
        " const b = document.querySelector('.lost-popup-layers');"
        " return n && n.textContent === name && b && !/探しています/.test(b.textContent); }",
        arg=name, timeout=20000)
    return page.eval_on_selector_all(".lost-popup-layers button", "els => els.map(e => e.dataset.layer)")


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1280, "height": 800}, locale="ja-JP", service_workers="block")
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        # N1 読み込み：データがあり、建物・施設は最初から出て、駅は隠れている
        open_page(page, "?lat=35.70444&lng=139.75333&z=14")
        s = st(page)
        check("N1 データを読める（1000件以上）", s["total"] >= 1000, f"{s['total']}件")
        check("N1 駅以外の10種類は最初から表示", all(v for k, v in s["on"].items() if k != "station") and len(s["on"]) == 11,
              str(s["on"]))
        check("N1 駅は最初は隠れている", not s["on"]["station"])
        check("N1 寄っているときは種類のアイコン", s["pins"] > 0 and s["pins"] == s["shown"], f"アイコン {s['pins']}・載っている {s['shown']}")
        check("N1 後楽園球場のアイコンが球場", page.locator(".lost-pin .ti-building-stadium").count() >= 1)
        # 確認用ページのときは「noindex がある」を見ていた。本番に入れたので R1 で「noindex が無い」を見る（2026-12-07）
        shot(page, "01_open")

        # N2 検索：施設名で、今はない場所が先頭に「今はない」の印付きで出る
        search(page, "後楽園球場")
        first = page.locator("#search-results .search-result").first
        check("N2 先頭が今はない場所", first.locator(".search-result-source.lost").count() == 1)
        check("N2 あった年が出る", "1937年〜1987年" in first.inner_text(), first.inner_text().replace("\n", " "))
        shot(page, "02_search")

        # N3 選ぶ：その場所へ移り、説明が開き、あった期間の写真だけボタンになる
        pick(page, "後楽園球場")
        layers = popup_buttons(page)
        check("N3 説明が開く", "後楽園球場" in page.inner_text(".lost-popup"))
        check("N3 その頃の写真のボタンが出る", len(layers) >= 2, ",".join(layers))
        check("N3 なくなった後の写真（1987〜の gazo4）は出ない", "gazo4" not in layers)
        check("N3 できる前の写真（1928年の大阪）は出ない", "ort_1928" not in layers)
        shot(page, "03_popup")

        # N4 ボタンを押す：空中写真がその年代に切り替わり、濃さが上がり、寄る
        target = "ort_old10" if "ort_old10" in layers else layers[0]
        page.click(f'.lost-popup-layers button[data-layer="{target}"]')
        page.wait_for_timeout(1500)
        s = st(page)
        check("N4 写真がその年代になる", s["category"] == "aerial" and s["activeId"] == target, s["activeId"])
        check("N4 濃さが 90% 以上", s["opacity"] >= 90, str(s["opacity"]))
        check("N4 ズーム17以上", s["zoom"] >= 17, str(s["zoom"]))
        check("N4 押したボタンが選択中の見た目",
              page.locator(f'.lost-popup-layers button.on[data-layer="{target}"]').count() == 1)
        shot(page, "04_layer")

        # N5 古地図を見ていても、ボタンで空中写真に切り替わる
        page.click('.tab[data-cat="historical"]')
        page.wait_for_timeout(500)
        search(page, "後楽園球場")
        pick(page, "後楽園球場")
        layers = popup_buttons(page)
        page.click(f'.lost-popup-layers button[data-layer="{layers[0]}"]')
        page.wait_for_timeout(800)
        s = st(page)
        check("N5 古地図から空中写真へ切り替わる", s["category"] == "aerial" and s["activeId"] == layers[0])

        # N6 駅：検索で選ぶと、隠していた駅の表示が入る
        search(page, "汐留駅")
        row = page.locator("#search-results .search-result", has=page.locator(".search-result-source.lost")).first
        row.click()
        popup_buttons(page, "汐留駅")
        check("N6 駅を選ぶと駅の表示が入る", st(page)["on"]["station"])
        check("N6 駅の印", "今はない駅" in page.inner_text(".lost-popup"))

        # N7 表示の切り替え：パネルの開閉とチェック
        page.click("#lost-toggle")
        check("N7 パネルが開く", page.locator("#lost-panel").is_visible())
        shot(page, "07_panel")
        check("N7 種類が11個並ぶ", page.locator("#lost-groups input[type=checkbox]").count() == 11)
        page.keyboard.press("Escape")
        page.click("#lost-none")
        s = st(page)
        check("N7 すべて隠す", not any(s["on"].values()) and s["shown"] <= 1, f"載っている {s['shown']}（開いている説明の分は残る）")
        page.click("#lost-all")
        s = st(page)
        check("N7 すべて表示", all(s["on"].values()) and s["shown"] > 1, f"載っている {s['shown']}")
        page.click("#lost-none")
        page.check("#lost-show-stadium")
        page.mouse.click(600, 400)  # 外を押すと閉じる（開いている説明も閉じる）
        page.wait_for_timeout(300)
        page.evaluate("() => document.querySelector('.leaflet-popup-close-button') && document.querySelector('.leaflet-popup-close-button').click()")
        page.wait_for_timeout(300)
        s = st(page)
        check("N7 外を押すと閉じる", not page.locator("#lost-panel").is_visible())
        page.goto(URL + "?lat=35.70444&lng=139.75333&z=16")
        page.wait_for_function("typeof window.__lost === 'function'", timeout=20000)
        switch_on(page)
        page.click("#lost-toggle")
        page.click("#lost-none")
        page.check("#lost-show-stadium")
        s = st(page)
        classes = page.eval_on_selector_all(".lost-pin i", "els => [...new Set(els.map(e => e.className))]")
        check("N7 球場だけにすると球場のアイコンだけ", s["shown"] >= 1 and classes == ["ti ti-building-stadium"], ",".join(classes))
        page.uncheck("#lost-show-stadium")
        check("N7 球場も外すと何も出ない", st(page)["shown"] == 0)
        page.click("#lost-all")
        page.uncheck("#lost-show-station")
        page.mouse.click(600, 400)

        # N10 見ている写真の年代にあったものだけ
        KORAKUEN = "Q473519"
        page.locator(f'.layer-item[data-id="gazo4"]').click()  # 1987〜1990年：後楽園球場（〜1987年）はもう無い
        page.wait_for_timeout(500)
        s = st(page)
        check("N10 1980年代後半では後楽園球場が出ない", KORAKUEN not in s["shownQids"], f"載っている {s['shown']}")
        n_late = s["shown"]
        page.locator(f'.layer-item[data-id="ort_old10"]').click()  # 1961〜1969年
        page.wait_for_timeout(500)
        s = st(page)
        check("N10 1960年代では後楽園球場が出る", KORAKUEN in s["shownQids"])
        page.click("#lost-toggle")
        note = page.inner_text("#lost-era-note")
        check("N10 パネルにいまの年代が出る", "1961〜1969年" in note, note)
        shot(page, "10_era_1960s")
        page.locator(f'.layer-item[data-id="gazo4"]').click()  # 外を押したのでパネルは閉じる
        page.click("#lost-toggle")
        page.uncheck("#lost-era-filter")
        s = st(page)
        check("N10 絞り込みを外すと1980年代後半でも出る", KORAKUEN in s["shownQids"] and s["shown"] > n_late,
              f"{n_late} → {s['shown']}")
        page.check("#lost-era-filter")
        page.locator(f'.layer-item[data-id="esri_world"]').click()
        page.click("#lost-toggle")
        s = st(page)
        check("N10 最新の写真では年代で絞らない", KORAKUEN in s["shownQids"])
        check("N10 最新の写真ではそう書く", "昔の空中写真を選んでいるときに効きます" in page.inner_text("#lost-era-note"))
        page.mouse.click(600, 400)

        # N11 引いているときは色の点（アイコンを作らない）、寄るとアイコン
        open_page(page, "?lat=35.70444&lng=139.75333&z=10")
        s = st(page)
        check("N11 引いているときはアイコンを作らない", s["pins"] == 0 and s["shown"] > 100, f"アイコン {s['pins']}・点 {s['shown']}")
        shot(page, "11_zoom10")
        open_page(page, "?lat=35.70444&lng=139.75333&z=13")
        s = st(page)
        check("N11 寄ると画面のあたりだけアイコン", 0 < s["pins"] < 400, f"アイコン {s['pins']}")

        # N12 説明を開いたまま地図を動かしても閉じない
        search(page, "後楽園球場")
        pick(page, "後楽園球場")
        popup_buttons(page)
        page.mouse.move(700, 600)
        page.mouse.down(); page.mouse.move(600, 600, steps=5); page.mouse.up()
        page.wait_for_timeout(500)
        check("N12 動かしても説明が開いたまま", page.locator(".lost-popup-name", has_text="後楽園球場").count() == 1)

        # N13 できた年：Wikipedia で補った年・手で足した場所・年が分からない場所
        items = page.evaluate("window.LOST_PLACES.items")
        by_name = {x[1]: x for x in items}
        bad = [x[1] for x in items if x[4] is not None and x[4] > x[5]]
        check("N13 できた年がなくなった年より後のものが無い", not bad, ",".join(bad[:5]))
        check("N13 大江戸温泉物語のできた年が 2003（Wikipedia で補った）",
              by_name.get("東京お台場 大江戸温泉物語", [None] * 6)[4] == 2003)
        check("N13 としまえんは 1926（Wikidata の会社の設立年 1984 ではない）", by_name.get("としまえん", [None] * 6)[4] == 1926)
        search(page, "大江戸温泉物語")
        pick(page, "東京お台場 大江戸温泉物語")
        layers = popup_buttons(page, "東京お台場 大江戸温泉物語")
        check("N13 大江戸温泉物語に、できる前（1930年代〜1980年代）の写真が出ない", not layers, ",".join(layers))
        search(page, "ユネスコ村")
        first = page.locator("#search-results .search-result").first
        check("N13 手で足したユネスコ村が検索の先頭（駅でなく遊園地）",
              "ユネスコ村" in first.inner_text() and "駅" not in first.locator(".search-result-name").inner_text()
              and "1951年〜1990年" in first.inner_text(), first.inner_text().replace("\n", " "))
        search(page, "浅草火力発電所")
        pick(page, "浅草火力発電所")
        popup_buttons(page, "浅草火力発電所")
        check("N13 できた年が分からない場所は、そう断り書きが出る",
              "まだ建っていない頃の写真も出ます" in page.inner_text(".lost-popup")
              and "？〜1923年" in page.inner_text(".lost-popup"))

        # N8 今までの検索も使える（今はない場所に無い言葉）
        search(page, "大阪城")
        srcs = page.eval_on_selector_all("#search-results .search-result-source", "els => els.map(e => e.textContent)")
        check("N8 国土地理院・OSM の結果が出る", any(x in ("国土地理院", "OSM") for x in srcs), ",".join(srcs))

        # M1 右上のスイッチで、今はない場所をまとめて出す・隠す
        open_page(page, "?lat=35.70444&lng=139.75333&z=14", on=False)
        s = st(page)
        check("M1 スイッチが見えていて、最初は切れている（2026-12-07 オーナー要望）",
              page.locator("#lost-master").is_visible() and page.get_attribute("#lost-master", "aria-checked") == "false"
              and not s["master"] and s["shown"] == 0, f"載っている {s['shown']}")
        page.click("#lost-master")
        s = st(page)
        check("M1 入れるとアイコンが出る", s["master"] and s["shown"] > 1, f"載っている {s['shown']}")
        page.click("#lost-master")
        s = st(page)
        check("M1 切るとアイコンが消える", not s["master"] and s["shown"] == 0
              and page.get_attribute("#lost-master", "aria-checked") == "false", f"載っている {s['shown']}")
        check("M1 種類の選び方は覚えている", all(v for k, v in s["on"].items() if k != "station"))
        search(page, "後楽園球場")
        pick(page, "後楽園球場")
        popup_buttons(page)
        check("M1 切っていても、検索で選んだ場所は出る", KORAKUEN in st(page)["shownQids"])
        page.click("#lost-master")
        s = st(page)
        check("M1 入れると元どおり出る", s["master"] and s["shown"] > 1, f"載っている {s['shown']}")
        page.click("#lost-master")
        page.click("#lost-toggle")
        page.uncheck("#lost-show-stadium")  # 一度外して選び直す（選んだときにスイッチが入るか）
        page.check("#lost-show-stadium")
        check("M1 切った状態で種類を選ぶと、スイッチが入る", st(page)["master"])
        page.mouse.click(700, 500)

        # S1 打つたびに候補が出る（Enter を押さない）
        nomi = []
        page.on("request", lambda r: nomi.append(r.url) if "nominatim.openstreetmap.org" in r.url else None)
        page.fill("#search-input", "")
        page.type("#search-input", "西武園", delay=60)
        page.wait_for_function(
            "() => [...document.querySelectorAll('#search-results .search-result-name')].some(e => e.textContent === '西武園ゆうえんち')",
            timeout=15000)
        names = page.eval_on_selector_all("#search-results .search-result-name", "els => els.map(e => e.textContent)")
        check("S1 「西武園」で西武園ゆうえんちが上位5件に出る", "西武園ゆうえんち" in names[:5], ",".join(names))
        check("S1 「西武園」で西武園ゴルフ場も出る", "西武園ゴルフ場" in names, ",".join(names))
        check("S1 合った所が太字", page.locator("#search-results .search-result-name b", has_text="西武園").count() >= 1)
        check("S1 OSM の候補には出典が出る", page.locator("#search-results .search-credit").count() == 1)
        check("S1 打っている間は Nominatim を使わない（利用規約）", not nomi, f"{len(nomi)}件")
        page.keyboard.press("ArrowDown"); page.keyboard.press("ArrowDown")
        check("S1 矢印で候補を選べる", page.locator("#search-results .search-result.highlighted").count() == 1)
        search(page, "後楽園")
        page.wait_for_function("() => document.querySelectorAll('#search-results .search-result-source:not(.lost)').length > 0",
                               timeout=15000)  # 外からの候補が届くまで待つ
        names = page.eval_on_selector_all("#search-results .search-result-name", "els => els.map(e => e.textContent)")
        check("S1 同じ名前でも種類が違えば両方出る（岡山の後楽園と東京の駅）",
              names.count("後楽園") >= 2 and "後楽園球場" in names, ",".join(names))
        search(page, "西武")
        page.wait_for_function("() => document.querySelectorAll('#search-results .search-result-source:not(.lost)').length > 0",
                               timeout=15000)
        names = page.eval_on_selector_all("#search-results .search-result-name", "els => els.map(e => e.textContent)")
        check("S1 「西武」で〜市西 のような住所が出ない", not any(n.endswith("西") for n in names), ",".join(names))
        # S2 住所も打つたびに候補が出る（国土地理院は「1-9-1」を「一丁目９番」に直して返す。2026-12-07 出なくなった）
        for q, want in [("東京都千代田区丸の内1-9-1", "東京都千代田区丸の内一丁目"),
                        ("渋谷区道玄坂2", "東京都渋谷区道玄坂二丁目"), ("所沢市上山", "埼玉県所沢市上山口")]:
            page.fill("#search-input", "")
            page.type("#search-input", q, delay=30)
            try:
                page.wait_for_function(
                    "w => [...document.querySelectorAll('#search-results .search-result-name')].some(e => e.textContent.startsWith(w))",
                    arg=want, timeout=15000)
                ok = True
            except Exception:
                ok = False
            names = page.eval_on_selector_all("#search-results .search-result-name", "els => els.map(e => e.textContent)")
            check(f"S2 「{q}」で住所の候補が出る", ok, ",".join(names))
        # 候補が無い言葉で Enter を押したときだけ Nominatim を使う
        page.fill("#search-input", "")
        page.type("#search-input", "ほげほげふがふが", delay=20)
        page.wait_for_selector("#search-results .search-empty", timeout=15000)
        check("S1 候補が無いと Enter をすすめる", "Enter" in page.inner_text("#search-results"))
        page.keyboard.press("Enter")
        page.wait_for_timeout(2500)
        check("S1 Enter を押すと Nominatim でも探す", len(nomi) >= 1, f"{len(nomi)}件")

        # N9 スマホの幅でもボタンとパネルが画面に収まる
        page.set_viewport_size({"width": 375, "height": 740})
        open_page(page, "?lat=35.70444&lng=139.75333&z=15")
        c, w = page.locator("#now-card").bounding_box(), page.locator(".lost-chip").bounding_box()
        check("N9 スマホで右上のスイッチがカードに重ならない", c["x"] + c["width"] <= w["x"] or w["y"] >= c["y"] + c["height"],
              f"カード {c} / スイッチ {w}")
        page.click("#lost-toggle")
        box = page.locator("#lost-panel").bounding_box()
        check("N9 スマホでパネルが画面内", box and box["x"] >= 0 and box["x"] + box["width"] <= 375, str(box))
        shot(page, "09_sp_panel")
        page.mouse.click(150, 300)
        search(page, "後楽園球場")
        pick(page, "後楽園球場")
        popup_buttons(page)
        page.wait_for_timeout(800)  # 地図のずれと説明の表示が落ち着くまで
        pb = page.locator(".leaflet-popup").bounding_box()
        card = page.locator("#now-card").bounding_box()
        check("N9 スマホで説明が画面内", pb and pb["x"] >= 0 and pb["x"] + pb["width"] <= 375, str(pb))
        check("N9 スマホで説明が上のカードに隠れない", pb and card and pb["y"] >= card["y"] + card["height"],
              f"説明の上端 {pb and round(pb['y'])} / カードの下端 {card and round(card['y'] + card['height'])}")
        shot(page, "09_sp_popup")
        page.set_viewport_size({"width": 1280, "height": 800})

        check("N 画面のエラーなし", not errors, "; ".join(errors[:3]))

        # ---- 異常系 ----
        # A1 データが読めない：ボタンを押せなくし、普通の検索はそのまま使える
        ctx2 = browser.new_context(viewport={"width": 1280, "height": 800}, service_workers="block")
        pg = ctx2.new_page()
        pg.add_init_script("Object.defineProperty(window, 'LOST_PLACES', { get(){ return undefined; }, set(){} });")
        pg.goto(URL)
        pg.wait_for_selector("#search-input")
        pg.wait_for_timeout(1500)
        check("A1 注入が効いている（データ無し）", pg.evaluate("window.LOST_PLACES === undefined"))
        check("A1 ボタンが押せない", pg.locator("#lost-toggle").is_disabled())
        search(pg, "大阪城")
        check("A1 普通の検索は使える", pg.locator("#search-results .search-result").count() > 0)
        ctx2.close()

        # A2 写真の配信元につながらない：「範囲外」ではなく「返事がない」と出す
        ctx3 = browser.new_context(viewport={"width": 1280, "height": 800}, service_workers="block")
        pg = ctx3.new_page()
        hits = []
        def abort_gsi(route):
            hits.append(route.request.url)
            route.abort()
        pg.route("https://cyberjapandata.gsi.go.jp/**", abort_gsi)
        pg.goto(URL + "?lat=35.70444&lng=139.75333&z=15")
        pg.wait_for_function("typeof window.__lost === 'function'", timeout=20000)
        search(pg, "後楽園球場")
        pick(pg, "後楽園球場")
        popup_buttons(pg)
        msg = pg.inner_text(".lost-popup-layers")
        check("A2 注入が効いている（タイルを止めた）", len(hits) > 0, f"{len(hits)}件")
        check("A2 つながらないと伝える", "返事がありません" in msg, msg)
        # 戻ったら、もう一度押すと出る（失敗は覚えない）
        pg.unroute("https://cyberjapandata.gsi.go.jp/**")
        pg.keyboard.press("Escape")
        pg.evaluate("document.querySelector('.leaflet-popup-close-button') && document.querySelector('.leaflet-popup-close-button').click()")
        search(pg, "後楽園球場")
        pick(pg, "後楽園球場")
        layers = popup_buttons(pg)
        check("A2 つながったら写真のボタンが出る", len(layers) >= 2, ",".join(layers))
        ctx3.close()

        # A3 外の検索がつながらない：手元の結果は出て、エラーで隠さない
        ctx4 = browser.new_context(viewport={"width": 1280, "height": 800}, service_workers="block")
        pg = ctx4.new_page()
        blocked = []
        def abort_search(route):
            blocked.append(route.request.url)
            route.abort()
        pg.route("https://msearch.gsi.go.jp/**", abort_search)
        pg.route("https://photon.komoot.io/**", abort_search)
        pg.route("https://nominatim.openstreetmap.org/**", abort_search)
        pg.goto(URL)
        pg.wait_for_function("typeof window.__lost === 'function'", timeout=20000)
        search(pg, "後楽園球場")
        pg.wait_for_timeout(1500)
        check("A3 注入が効いている（検索を止めた）", len(blocked) > 0, f"{len(blocked)}件")
        check("A3 今はない場所は出る", pg.locator("#search-results .search-result-source.lost").count() >= 1)
        check("A3 エラー表示で隠れない", pg.locator("#search-results .search-error").count() == 0)
        # 手元にも無い言葉なら、今までどおりエラーを出す
        search_err = "存在しない地名ほげほげ"
        pg.fill("#search-input", "")
        pg.type("#search-input", search_err, delay=10)
        pg.wait_for_selector("#search-results .search-error, #search-results .search-empty", timeout=15000)
        check("A3 手元に無ければエラーを出す", pg.locator("#search-results .search-error").count() == 1)
        ctx4.close()

        # A4 変な入力（記号・HTML）で壊れない
        pg = ctx.new_page()
        perr = []
        pg.on("pageerror", lambda e: perr.append(str(e)))
        pg.goto(URL)
        pg.wait_for_function("typeof window.__lost === 'function'", timeout=20000)
        pg.type("#search-input", "<img src=x onerror=alert(1)>", delay=5)
        pg.wait_for_timeout(1500)
        check("A4 HTML を入れても画像が差し込まれない", pg.locator("#search-results img").count() == 0)
        check("A4 画面のエラーなし", not perr, "; ".join(perr[:3]))

        # A5 データの名前に HTML が入っていても、説明札（ツールチップ）・説明で実行されない
        #    （Leaflet の bindTooltip は文字を HTML として入れる。海外版のテストで見つけた。2026-12-07）
        ctx5 = browser.new_context(viewport={"width": 1280, "height": 800}, service_workers="block")
        pg5 = ctx5.new_page()
        pg5.add_init_script("""(() => { const data = { fields:['qid','name','lat','lng','start','end','cat','type','jawiki','grp'],
          items:[['Q999999001','<img src=x onerror="window.__xss=1">',35.70444,139.75333,1937,1987,'facility','<i>t</i>','','stadium']] };
          Object.defineProperty(window, 'LOST_PLACES', { get(){ return data; }, set(){} }); })();""")
        pg5.goto(URL + "?lat=35.70444&lng=139.75333&z=15")
        pg5.wait_for_function("typeof window.__lost === 'function'", timeout=20000)
        switch_on(pg5)
        pg5.wait_for_selector(".lost-pin", timeout=10000)
        pg5.locator(".lost-pin").first.hover()
        pg5.wait_for_timeout(300)
        tip = pg5.inner_text(".leaflet-tooltip") if pg5.locator(".leaflet-tooltip").count() else ""
        pg5.locator(".lost-pin").first.click()
        pg5.wait_for_selector(".lost-popup", timeout=10000)
        check("A5 注入が効いている（説明札に名前が出た）", "<img" in tip, tip)
        check("A5 名前の HTML は実行されない（説明札・説明）", pg5.evaluate("window.__xss === undefined")
              and pg5.locator(".leaflet-tooltip img, .lost-popup img, .lost-popup i:not(.ti)").count() == 0)
        ctx5.close()

        # ---- 2026-12-24 の見直しで見つけた 4 件 ----
        # V1 字を足してすぐ Enter を押しても、前の言葉の候補へ飛ばない
        ctx6 = browser.new_context(viewport={"width": 1280, "height": 800}, service_workers="block")
        pg = ctx6.new_page()
        pg.goto(URL)
        pg.wait_for_function("typeof window.__lost === 'function'", timeout=20000)
        search(pg, "後楽園球場")
        held = []
        for host in ("https://msearch.gsi.go.jp/**", "https://photon.komoot.io/**", "https://nominatim.openstreetmap.org/**"):
            pg.route(host, lambda r: held.append(r))   # 返事を返さない（探している最中のまま）
        c0 = st(pg)["center"]
        pg.type("#search-input", "ほげ", delay=10)
        pg.keyboard.press("Enter")
        pg.wait_for_timeout(1800)
        c1 = st(pg)["center"]
        check("V1 字を足してすぐ Enter：前の言葉（後楽園球場）へ飛ばない", c0 == c1 and pg.locator(".lost-popup").count() == 0, f"{c0} {c1}")
        pg.fill("#search-input", "")
        pg.type("#search-input", "東", delay=10)
        check("V1 1 文字まで消したら、前の候補は消える", not pg.locator("#search-results.show").count())
        for r in held:
            try:
                r.abort()
            except Exception:
                pass
        ctx6.close()

        # V2 Supabase の返事が来なくても、使い方・共有のボタンは押せる
        ctx7 = browser.new_context(viewport={"width": 1280, "height": 800}, service_workers="block")
        pg = ctx7.new_page()
        hung = []
        pg.route("**/*.supabase.co/**", lambda r: hung.append(r))
        pg.goto(URL)
        pg.wait_for_function("typeof window.__lost === 'function'", timeout=20000)
        pg.wait_for_timeout(500)
        pg.click("#info-btn")
        pg.wait_for_timeout(300)
        check("V2 注入が効いている（Supabase の返事を止めた）", len(hung) > 0, f"{len(hung)}件")
        check("V2 返事を待たずに「このサイトについて」が開く", pg.locator("#info-modal-title").is_visible())
        for r in hung:
            try:
                r.abort()
            except Exception:
                pass
        ctx7.close()

        # V3 サイトのデータを止めたブラウザ（localStorage が例外）でも起動する
        ctx8 = browser.new_context(viewport={"width": 1280, "height": 800}, service_workers="block")
        pg = ctx8.new_page()
        perr = []
        pg.on("pageerror", lambda e: perr.append(str(e)))
        pg.add_init_script("Object.defineProperty(window, 'localStorage', { get() { throw new DOMException('denied', 'SecurityError'); } });")
        pg.goto(URL)
        try:
            pg.wait_for_function("typeof window.__lost === 'function'", timeout=10000)
            started = True
        except Exception:
            started = False
        check("V3 注入が効いている（localStorage が例外）", pg.evaluate("(() => { try { window.localStorage; return false; } catch (e) { return true; } })()"))
        check("V3 localStorage が使えなくても起動する", started and not perr, "; ".join(perr[:2]))
        ctx8.close()

        # V4 説明を開いたまま、丸と絵の印が切り替わる縮尺（13）をまたいでも説明が閉じない
        ctx9 = browser.new_context(viewport={"width": 1280, "height": 800}, service_workers="block")
        pg = ctx9.new_page()
        open_page(pg)
        search(pg, "後楽園球場")
        pick(pg, "後楽園球場")
        popup_buttons(pg)
        for _ in range(8):   # 地図の − を押して、絵の印（13 以上）から丸（12 以下）へ
            if st(pg)["zoom"] <= 12:
                break
            pg.click("#zoom-out")
            pg.wait_for_timeout(500)
        check("V4 引いても（ズーム 12）説明が開いたまま", pg.locator(".lost-popup-name").count() == 1 and st(pg)["zoom"] <= 12, str(st(pg)["zoom"]))
        for _ in range(3):
            pg.click("#zoom-in")
            pg.wait_for_timeout(500)
        check("V4 寄り直しても説明が開いたまま", pg.locator(".lost-popup-name").count() == 1)
        ctx9.close()
        pg = browser.new_context(viewport={"width": 1280, "height": 800}, service_workers="block").new_page()

        # R1 本番の /map/ は検索に出る設定のまま（確認用の noindex が混ざっていない）・説明に出典がある
        pg.goto(MAIN_URL)
        pg.wait_for_selector("#search-input")
        check("R1 /map/ に noindex が無い", pg.locator('meta[name="robots"]').count() == 0)
        check("R1 /map/ に canonical がある",
              pg.locator('link[rel="canonical"][href="https://immersamap.github.io/map/"]').count() == 1)
        check("R1 左上の ImmersaMap を押すとトップページへ（2026-12-07 オーナー要望）",
              pg.evaluate("document.querySelector('a.header-title').href") == BASE
              and pg.locator("a.header-title").is_visible(), pg.evaluate("document.querySelector('a.header-title') && document.querySelector('a.header-title').href"))
        check("R1 説明の出典に Wikidata・Photon がある",
              all(w in (pg.text_content("#info-sources") or "") for w in ("Wikidata", "Wikipedia", "Photon")))

        browser.close()

    n_fail = sum(1 for _, ok, _ in results if not ok)
    print(f"\n{len(results) - n_fail}/{len(results)} PASS")
    sys.exit(1 if n_fail else 0)


if __name__ == "__main__":
    main()
