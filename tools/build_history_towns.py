#!/usr/bin/env python3
"""城下町の図のデータ（history/town/towns.js）と、磐音の江戸のデータ（iwane/towns.js）を作る。

    python3 tools/build_history_towns.py

もとは手で書く tools/history_towns.json。出来上がりの towns.js は手で直さない。
場所の出どころ（src）は https のアドレスと名前。使ってよいのは、Wikipedia の記事、
OpenStreetMap の点・面（碑・寺社・通り）、測量された古い地図（迅速測図）からなぞった線。
どこにも根拠の無い場所は書かない。view は開いたときに合わせる範囲（城と町人の町）。ずれのある線・境目には approx を付け、
名前か説明に「目安」と書く（検査で見る）。
通りの名前は label（left・right・top・bottom）で線のどちら側に出すかを決める。
すぐ隣の印と重なる印は shift（[横, 縦] px）で少しずらす。
広い町（江戸など）は、名前を出しはじめる縮尺を label_zoom（通り）・point_zoom（印）で町ごとに決められる。
空からの想像図（sky）は、tools/sky_mask.py で描いた下絵から作った絵。出どころは tools/sky_images.json に書く。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "tools" / "history_towns.json"
OUT = ROOT / "history" / "town" / "towns.js"
# 城下町の図に入れず、別のページに出す図（小説の舞台。2026-12-28 オーナー：城下町の図から外し、専用のトップを作る）
SPLIT = {"iwane": ROOT / "iwane" / "towns.js"}
# 空からの想像図の出どころ（作った日・モデル・材料・指示の文）
try:
    SKY_SRC = json.loads((ROOT / "tools" / "sky_images.json").read_text(encoding="utf-8"))
except (OSError, ValueError) as e:
    sys.exit(f"sky_images.json: 読めない: {e}")
MARKS = set("門櫓堀殿丸武札鐘寺社天橋市所店磐")
TEXT_MAX = 200


def fail(msg):
    sys.exit(f"history_towns.json: {msg}")


def check_src(s, where):
    if not isinstance(s, dict) or not str(s.get("url", "")).startswith("https://") or not s.get("name"):
        fail(f"{where}: 出どころは https のアドレス（url）と名前（name）で書く")


def check_pos(p, box, where):
    if not (isinstance(p, list) and len(p) == 2 and all(isinstance(v, (int, float)) for v in p)):
        fail(f"{where}: 座標は [緯度, 経度]")
    (s, w), (n, e) = box
    if not (s - 0.02 <= p[0] <= n + 0.02 and w - 0.02 <= p[1] <= e + 0.02):
        fail(f"{where}: 座標 {p} が町の範囲の外")


def check(data):
    towns = data.get("towns")
    if not isinstance(towns, list) or not towns:
        fail("towns が無い")
    ids = set()
    for t in towns:
        tid = t.get("id")
        if not tid or not str(tid).isascii() or tid in ids:
            fail(f"町の id が無いか重なっている: {tid}")
        ids.add(tid)
        for k in ("name", "title", "era", "intro"):
            if not t.get(k):
                fail(f"{tid}: {k} が無い")
        box = t.get("view")
        if not (isinstance(box, list) and len(box) == 2 and box[0][0] < box[1][0] and box[0][1] < box[1][1]):
            fail(f"{tid}: view は [[南, 西], [北, 東]]")
        # 広い図は、範囲（areas）ごとに地図を合わせられる。最初の範囲が開いたときの範囲
        aids = set()
        for a in t.get("areas") or []:
            ab = a.get("view")
            if not a.get("id") or not str(a["id"]).isascii() or a["id"] in aids or not a.get("name"):
                fail(f"{tid}: areas の id・name が無いか重なっている")
            aids.add(a["id"])
            if not (isinstance(ab, list) and len(ab) == 2 and ab[0][0] < ab[1][0] and ab[0][1] < ab[1][1]):
                fail(f"{tid}: areas の view は [[南, 西], [北, 東]]")
        # 座標の見張りは、範囲をぜんぶ合わせた広さで見る
        for a in t.get("areas") or []:
            box = [[min(box[0][0], a["view"][0][0]), min(box[0][1], a["view"][0][1])], [max(box[1][0], a["view"][1][0]), max(box[1][1], a["view"][1][1])]]
        for k in ("label_zoom", "point_zoom"):
            if t.get(k) is not None and not (isinstance(t[k], int) and 12 <= t[k] <= 19):
                fail(f"{tid}: {k} は 12〜19 の整数")
        if not t.get("about") or not all(isinstance(a, str) and a for a in t["about"]):
            fail(f"{tid}: about（この図について）が無い")
        if not t.get("sources"):
            fail(f"{tid}: sources が無い")
        for s in t["sources"]:
            check_src(s, f"{tid} の sources")
        layers = [l.get("id") for l in t.get("layers", [])]
        if not layers or len(set(layers)) != len(layers) or not all(l.get("name") for l in t["layers"]):
            fail(f"{tid}: layers の id・name が無いか重なっている")
        used, fids = set(), set()
        if not t.get("features"):
            fail(f"{tid}: features が無い")
        for f in t["features"]:
            w = f"{tid}/{f.get('id')}"
            if not f.get("id") or f["id"] in fids:
                fail(f"{w}: id が無いか重なっている")
            fids.add(f["id"])
            if f.get("layer") not in layers:
                fail(f"{w}: 層 {f.get('layer')} が layers に無い")
            used.add(f["layer"])
            if not f.get("name") or not f.get("text"):
                fail(f"{w}: name・text が無い")
            if len(f["text"]) > TEXT_MAX:
                fail(f"{w}: 説明が {TEXT_MAX} 字を超えている")
            check_src(f.get("src"), w)
            kind = f.get("type")
            if kind == "point":
                check_pos(f.get("at"), box, w)
                sh = f.get("shift")
                if sh is not None and not (isinstance(sh, list) and len(sh) == 2 and all(isinstance(v, int) and abs(v) <= 20 for v in sh)):
                    fail(f"{w}: 印をずらす量（shift）は [横, 縦] の整数で、20px まで")
                if f.get("mark") not in MARKS:
                    fail(f"{w}: 印の字（mark）は {''.join(sorted(MARKS))} のどれか")
            elif kind == "line":
                if not isinstance(f.get("path"), list) or len(f["path"]) < 2:
                    fail(f"{w}: 線（path）は 2 点以上")
                for p in f["path"]:
                    check_pos(p, box, w)
            elif kind == "area":
                # 面は 1 つの輪（ring）か、いくつもの輪（rings。離れた区画の集まり・中の抜けた形）
                if ("ring" in f) == ("rings" in f):
                    fail(f"{w}: 面は ring か rings のどちらか 1 つ")
                rings = f["rings"] if "rings" in f else [f["ring"]]
                if not isinstance(rings, list) or not rings:
                    fail(f"{w}: 面（rings）が空")
                for ring in rings:
                    if not isinstance(ring, list) or len(ring) < 3:
                        fail(f"{w}: 面（ring）は 3 点以上")
                    for p in ring:
                        check_pos(p, box, w)
            else:
                fail(f"{w}: type は point・line・area のどれか")
            if f.get("label") not in (None, "left", "right", "top", "bottom"):
                fail(f"{w}: 名前を出す向き（label）は left・right・top・bottom のどれか")
            if f.get("approx") not in (None, True):
                fail(f"{w}: approx は true だけ")
            if f.get("approx") and "目安" not in f["name"] + f["text"]:
                fail(f"{w}: approx の付いたものは、名前か説明に「目安」と書く")
        # 空からの想像図（絵を 1 枚、範囲に合わせて重ねる）。絵のファイルは、データの書き出し先のフォルダから見た場所
        sids = set()
        for k in t.get("sky") or []:
            w = f"{tid}/sky/{k.get('id')}"
            if not k.get("id") or not str(k["id"]).isascii() or k["id"] in sids or not k.get("name"):
                fail(f"{w}: id・name が無いか重なっている")
            sids.add(k["id"])
            if "想像図" not in k["name"] or "想像図" not in str(k.get("note", "")) or "実際のものではありません" not in k["note"]:
                fail(f"{w}: 名前と断り書き（note）に「想像図」、断り書きに「実際のものではありません」と書く")
            if not any("想像図" in a and "写真ではありません" in a for a in t["about"]):
                fail(f"{w}: about（この図について）に、想像図が写真ではないことと作り方を書く")
            b = k.get("bounds")
            if not (isinstance(b, list) and len(b) == 2 and b[0][0] < b[1][0] and b[0][1] < b[1][1]):
                fail(f"{w}: bounds は [[南, 西], [北, 東]]")
            for p in b:
                check_pos(p, box, w)
            if k.get("area") is not None and k["area"] not in aids:
                fail(f"{w}: area {k['area']} が areas に無い")
            if not k.get("credit") or "AI" not in k["credit"]:
                fail(f"{w}: 材料と作り方（credit。地図の出典の欄に出す）が無い")
            if not set(k.get("hide") or []) <= set(layers):
                fail(f"{w}: hide の層が layers に無い")
            img = str(k.get("image", ""))
            base = (SPLIT.get(tid) or OUT).parent
            if not img.endswith(".jpg") or ".." in img or img.startswith("/") or not (base / img).is_file():
                fail(f"{w}: 絵（image）が {base.relative_to(ROOT).as_posix()}/{img} に無い")
            if (base / img).stat().st_size > 2_000_000:
                fail(f"{w}: 絵が 2MB を超えている")
            if k["id"] not in SKY_SRC or img not in "".join(SKY_SRC[k["id"]].get("files", [])) or SKY_SRC[k["id"]].get("image_bounds") != b:
                fail(f"{w}: 絵の出どころが tools/sky_images.json に無い")
        if used != set(layers):
            fail(f"{tid}: 使っていない層がある: {sorted(set(layers) - used)}")
    return towns


def main():
    try:
        data = json.loads(SRC.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        fail(f"読めない: {e}")
    towns = check(data)
    def write(out, part):
        body = json.dumps(part, ensure_ascii=False, separators=(",", ":"))
        body = body.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            "// tools/build_history_towns.py が作る。手で直さない（もとは tools/history_towns.json）。\n"
            f"window.HISTORY_TOWNS = {body};\n",
            encoding="utf-8",
        )
        n = sum(len(t["features"]) for t in part)
        print(f"{out.relative_to(ROOT).as_posix()}: {len(part)} つの町・{n} 個の印や線")

    for tid in SPLIT:
        if not any(t["id"] == tid for t in towns):
            fail(f"別のページに出す図 {tid} が無い")
    write(OUT, [t for t in towns if t["id"] not in SPLIT])
    for tid, out in SPLIT.items():
        write(out, [t for t in towns if t["id"] == tid])

if __name__ == "__main__":
    main()
