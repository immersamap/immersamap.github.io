#!/usr/bin/env python3
"""空からの想像図の下絵（色分けの絵）を描く。

    python3 tools/sky_mask.py edo_sky            # tools/.cache/sky/edo_sky_mask.png

範囲・大きさは tools/sky_images.json。面と線は tools/history_towns.json（切絵図から取り出したもの）。
川と堀の形は、明治 17 年の測量図から取り出したもの（先に tools/sky_water.py。埋められた堀も入る）と、
OpenStreetMap（測量図の外と神田川。Overpass API で 1 回だけ取り、tools/.cache/sky/ に残す）。
色：灰＝町家、黄＝武家地（緑の点は庭の目印）、青＝水、茶の線＝大きな川の橋、赤茶＝幕府の蔵、紫＝寺社、
深い緑＝江戸城の中、薄い色＝道と、面を取り出せていない所。
絵図の画像そのものは使わない。出来た下絵を tools/sky_make.py で絵にする。Pillow が要る。
"""
import json
import math
import random
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "tools" / ".cache" / "sky"
BASE, MACHI, BUKE, GREEN, WATER, BRIDGE = (205, 200, 180), (120, 110, 105), (215, 190, 120), (70, 120, 60), (40, 90, 160), (150, 110, 70)
KURA, TEMPLE, CASTLE = (170, 80, 55), (150, 95, 175), (95, 125, 80)


def water(sid, box):
    """OpenStreetMap の水の形。1 回取ったら残したものを使う。"""
    f = CACHE / f"{sid}_water.json"
    if not f.is_file():
        (s, w), (n, e) = box
        bb = f"{s - 0.002},{w - 0.002},{n + 0.002},{e + 0.002}"
        q = f'[out:json][timeout:60];(way["natural"="water"]({bb});relation["natural"="water"]({bb});way["waterway"~"river|canal"]({bb}););out geom;'
        req = urllib.request.Request("https://overpass-api.de/api/interpreter", data=urllib.parse.urlencode({"data": q}).encode(),
                                     headers={"User-Agent": "map-research/1.0"})
        try:
            body = urllib.request.urlopen(req, timeout=90).read()
            els = json.loads(body)["elements"]
        except (OSError, ValueError, KeyError) as x:
            sys.exit(f"OpenStreetMap の水の形を取れなかった: {x}")
        if not els:
            sys.exit("OpenStreetMap の水の形が空だった")
        CACHE.mkdir(parents=True, exist_ok=True)
        f.write_bytes(body)
    return json.loads(f.read_text(encoding="utf-8"))["elements"]


def rings_of(rel):
    """関係（relation）の外側の線をつないで輪にする。"""
    segs = [[(p["lat"], p["lon"]) for p in m["geometry"]] for m in rel["members"] if m.get("role") == "outer" and "geometry" in m]
    while segs:
        ring, grew = segs.pop(0), True
        while ring[0] != ring[-1] and grew:
            grew = False
            for i, sg in enumerate(segs):
                if sg[0] == ring[-1]:
                    ring += sg[1:]
                elif sg[-1] == ring[-1]:
                    ring += sg[::-1][1:]
                elif sg[-1] == ring[0]:
                    ring = sg[:-1] + ring
                elif sg[0] == ring[0]:
                    ring = sg[::-1][:-1] + ring
                else:
                    continue
                segs.pop(i)
                grew = True
                break
        yield ring


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sid = sys.argv[1]
    conf = json.loads((ROOT / "tools" / "sky_images.json").read_text(encoding="utf-8")).get(sid) or sys.exit(f"sky_images.json に {sid} が無い")
    (S, W), (N, E) = conf["bounds"]
    size = conf["mask_px"]
    towns = json.loads((ROOT / "tools" / "history_towns.json").read_text(encoding="utf-8"))["towns"]
    feats = next(t for t in towns if t["id"] == conf["town"])["features"]

    def my(lat):
        return math.asinh(math.tan(math.radians(lat)))
    H = round((my(N) - my(S)) / math.radians(E - W) * size)

    def P(lat, lon):
        return ((lon - W) / (E - W) * size, (my(N) - my(lat)) / (my(N) - my(S)) * H)
    mpp = (E - W) * 111320 * math.cos(math.radians((S + N) / 2)) / size
    im = Image.new("RGB", (size, H), BASE)
    dr = ImageDraw.Draw(im)

    def outer(f):
        for r in f["rings"] if "rings" in f else [f["ring"]]:
            yield r

    def poly(d, ring, fill):
        pts = [P(a, b) for a, b in ring]
        if len(pts) > 2:
            d.polygon(pts, fill=fill)

    by = {k: [f for f in feats if f["layer"] == k] for k in ("buke1852", "machi1852", "kirie1852", "moat", "canal")}
    bk = Image.new("L", im.size, 0)
    bd = ImageDraw.Draw(bk)
    for f in by["buke1852"] + by["kirie1852"]:
        for r in outer(f):
            poly(bd, r, 255)
    for k, c in (("buke1852", BUKE), ("machi1852", MACHI)):
        for f in by[k]:
            for r in outer(f):
                poly(dr, r, c)
                if k == "machi1852":
                    poly(bd, r, 0)
    # 名前を読んだ屋敷は、1 つの屋敷と分かるように細い線で囲む
    kura = [f for f in by["kirie1852"] if any(f["name"].startswith(k) for k in conf.get("storehouses", []))]
    if len(kura) != len(conf.get("storehouses", [])):
        sys.exit("蔵の区画が足りない")
    for f in by["kirie1852"]:
        dr.polygon([P(a, b) for a, b in f["ring"]], fill=KURA if f in kura else BUKE, outline=(90, 60, 30))
        if f in kura:
            poly(bd, f["ring"], 0)
    # 江戸城の中（内堀に囲まれた所）：面の無い所を城の色にする。堀はあとで上から塗る
    base_l = Image.new("RGB", (1, 1), BASE).convert("L").getpixel((0, 0))
    for (cs, cw), (cn, ce) in conf.get("castle", []):
        (xa, ya), (xb, yb) = P(cn, cw), P(cs, ce)
        box = (max(0, round(xa)), max(0, round(ya)), min(size, round(xb)), min(H, round(yb)))
        part = im.crop(box)
        part.paste(CASTLE, mask=part.convert("L").point(lambda v: 255 if v == base_l else 0))
        im.paste(part, box)
    # 寺社：点のまわりを四角で（境内の形は分からないので目安）
    for f in feats:
        if f.get("type") == "point" and f.get("mark") in ("寺", "社"):
            x, y = P(*f["at"])
            r = conf.get("temple_m", 35) / mpp
            dr.rectangle((x - r, y - r, x + r, y + r), fill=TEMPLE)
            bd.rectangle((x - r, y - r, x + r, y + r), fill=0)
    # 武家地の中に庭の緑を散らす（町家と取り違えさせないための目印。木の場所の根拠は無い）
    random.seed(7)
    ip = bk.filter(ImageFilter.MinFilter(2 * max(1, round(7 / mpp)) + 1)).load()
    g = Image.new("L", im.size, 0)
    gd = ImageDraw.Draw(g)
    step = max(2, round(16 / mpp))
    for yy in range(0, H, step):
        for xx in range(0, size, step):
            x, y = xx + random.randint(0, step - 1), yy + random.randint(0, step - 1)
            if x < size and y < H and ip[x, y] and random.random() < 0.55:
                r = random.uniform(4, 9) / mpp
                gd.ellipse((x - r, y - r, x + r, y + r), fill=255)
    im.paste(GREEN, mask=ImageChops.multiply(g, bk))
    dr = ImageDraw.Draw(im)
    # 明治 17 年の測量図から取り出した水（埋められた堀も入る）
    wj = CACHE / f"{sid}_t5k_water.json"
    if conf.get("t5k"):
        if not wj.is_file():
            sys.exit(f"測量図の水が無い。先に tools/sky_water.py {sid}")
        g5 = json.loads(wj.read_text(encoding="utf-8"))
        wm = Image.open(CACHE / f"{sid}_t5k_water.png").convert("L")
        nn = 2 ** g5["zoom"]

        def T(lat, lon):
            return (((lon + 180) / 360 * nn - g5["x0"]) * 256, ((1 - my(lat) / math.pi) / 2 * nn - g5["y0"]) * 256)
        (ax, ay), (bx, by_) = T(N, W), T(S, E)
        # 下絵の 1 画素が測量図のどこに当たるかは、どちらも同じ図法なので、ずらして伸ばすだけで合う
        part = wm.transform((size, H), Image.EXTENT, (ax, ay, bx, by_), Image.BILINEAR, fillcolor=0)
        im.paste(WATER, mask=part.point(lambda v: 255 if v > 127 else 0))
        dr = ImageDraw.Draw(im)
    for e in water(sid, conf["bounds"]):
        tg = e.get("tags", {})
        if e["type"] == "way" and tg.get("natural") == "water":
            poly(dr, [(p["lat"], p["lon"]) for p in e["geometry"]], WATER)
        elif e["type"] == "relation":
            for ring in rings_of(e):
                poly(dr, ring, WATER)
        elif e["type"] == "way" and tg.get("waterway"):
            dr.line([P(p["lat"], p["lon"]) for p in e["geometry"]], fill=WATER, width=max(2, round((30 if tg["waterway"] == "river" else 14) / mpp)))
    for f in by["moat"]:
        poly(dr, f["ring"], WATER)
    for f in by["canal"]:
        dr.line([P(a, b) for a, b in f["path"]], fill=WATER, width=max(2, round(14 / mpp)))
    # 大きな川の橋：橋の点から東西に、水の上をたどって線を引く
    px, done = im.load(), []
    for f in feats:
        if f.get("type") == "point" and any(f["name"].startswith(b) for b in conf.get("bridges", [])):
            x, y = (round(v) for v in P(*f["at"]))
            if not (0 <= x < size and 0 <= y < H):
                continue
            cx = next((x + dx for dx in sorted(range(-80, 81), key=abs) if 0 <= x + dx < size and px[x + dx, y] == WATER), None)
            if cx is None:
                sys.exit(f"橋 {f['name']} の近くに水が無い")
            a = b = cx
            while a > 0 and px[a - 1, y] == WATER:
                a -= 1
            while b < size - 1 and px[b + 1, y] == WATER:
                b += 1
            dr.line([(a - 4, y), (b + 4, y)], fill=BRIDGE, width=max(3, round(8 / mpp)))
            done.append(f["name"])
    if len(done) != len(conf.get("bridges", [])):
        sys.exit(f"橋が足りない: {done}")
    CACHE.mkdir(parents=True, exist_ok=True)
    out = CACHE / f"{sid}_mask.png"
    im.save(out)
    print(f"{out.relative_to(ROOT).as_posix()}: {im.size[0]}×{im.size[1]}（1 画素 {mpp:.2f}m）")


if __name__ == "__main__":
    main()
