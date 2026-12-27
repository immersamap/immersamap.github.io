#!/usr/bin/env python3
"""城下町の絵図（自由に使える条件のもの）から、道と堀で区切られた区画を取り出し、町家と武家地の面にする。

使い方:  python3 tools/ezu_zones.py matsue [--debug 出力.png]
出力:    tools/ezu_zones_<名前>.json（町家・武家地の輪。緯度経度）

江戸の切絵図（tools/kirie_zones.py）は凡例の色で町家と武家地を分けるが、城下町の絵図は色で分かれていないことが多い。
そこで、区画の形は色（道・堀）から機械で取り、町家か武家地かは、区画に書かれた字（「侍町」「町屋」など）を人が読んで、
区画の中の 1 点（下の SHEETS の labels）で決める。字を読んでいない区画は出さない（道具が数を知らせる）。

絵そのものは tools/.cache/ezu/ に置くだけで、リポジトリにも画面にも出さない。
やり方は docs/design/history_town.md の 21 章。
"""
import json
import math
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kirie_zones import area_m2, components, loops, simplify, tps  # noqa: E402

HERE = Path(__file__).resolve().parent
KINDS = ("machi", "buke", "ashi")   # 町家・武家地・足軽町（図にその字がある町だけ）
CACHE = HERE / ".cache" / "ezu"


def barrier_matsue(a):
    """出雲国松江城絵図：堀・川・湖は濃い青、道は黄色、土手は緑。区画は薄い桃色、外は紙の色"""
    r, b = a[..., 0], a[..., 2]
    mx = a.max(axis=2)
    water = (mx < 125) & (b >= r - 8)
    road = ((r - b) > 88) & (r > 140) & ~water
    g = a[..., 1]
    bank = (g > r + 4) & (g > b + 4)      # 土手・山の緑
    return water | road | bank


SHEETS = {
    # 出雲国松江城絵図（正保城絵図。正保年間＝1644〜1648年に幕府が出させた図）。国立公文書館デジタルアーカイブ。南が上
    "matsue": {
        "url": "https://www.digital.archives.go.jp/api/content/item/da12/C100189218300/iiif/169_335_43.jp2/full/2778,/0/native.jpg",
        "size": (2562, 3000),   # 配信元は長いほうを 3000 点までに縮めて返す。基準点・labels はこの大きさの絵の (x, y)
        "barrier": barrier_matsue,
        "cell": 3,
        "min_cells": 40,
        "max_cells": 14000,
        # 道が無く、細い墨の線だけで分かれている所に置く柵（絵の x, y）
        "fences": [
            ((1028, 243), (1029, 385)), ((1029, 385), (1030, 440)), ((1030, 440), (1033, 572)),   # 雑賀町：足軽町と、東の端の町屋の列の間
            ((670, 1416), (806, 1420)),                                                            # 京橋川の南：町屋と、その隣の侍町の間
            ((903, 1495), (903, 2118)),   # 米子橋のかかる堀の西の列：1 つの区画に「侍町」と「町屋」が並んで書いてあり、間に線が無い。まん中で分けた（目安）
            ((1130, 1228), (1180, 1228)), ((1130, 1316), (1180, 1316)), ((1060, 716), (1100, 716)), ((1050, 750), (1120, 750)),   # 松江大橋・天神橋の両端（橋が区画につながらないように）
            # 城の東の端（葦の沼の側）は、道が無い
            ((597, 1566), (597, 1642)), ((597, 1642), (579, 1642)), ((579, 1642), (579, 1612)), ((579, 1612), (550, 1612)),
            ((550, 1612), (490, 1800)), ((490, 1800), (472, 1854)), ((472, 1854), (385, 2172)), ((385, 2172), (385, 2182)),
        ],
        # 基準点：絵の (x, y) → 今の (緯度, 経度)。今の場所は OpenStreetMap の橋・堀・建物
        "points": [
            (1152, 1265, 35.46789, 133.05514),   # 松江大橋
            (1080, 735, 35.46123, 133.05711),    # 天神橋
            (1176, 1430, 35.47001, 133.05401),   # 京橋
            (1606, 1432, 35.47025, 133.04948),   # 中橋
            (1900, 1437, 35.47043, 133.04655),   # 筋違橋（京橋川が四十間堀に出る所）
            (1505, 1705, 35.4729, 133.05063),    # 千鳥橋（二之丸と三之丸の間）
            (1262, 2145, 35.47548, 133.05291),   # 北惣門橋
            (1211, 2220, 35.47601, 133.05318),   # 宇賀橋
            (2055, 2435, 35.478, 133.0456),      # 四十間堀の北の角（目で置いた）
            (1802, 2432, 35.4778, 133.0483),     # 内堀が北の堀に出る所の橋（今の稲荷橋と新橋の間。目で置いた）
            (1720, 2512, 35.4786, 133.0492),     # 城の北の堀の、いちばん北へ張り出した所（目で置いた）
            (1400, 2272, 35.477, 133.05165),     # 城の北の堀の曲がり目（目で置いた）
            (1500, 2355, 35.47768, 133.05096),   # 城の北の堀の、宇賀橋と上の点の間（目で置いた）
            (955, 1495, 35.47013, 133.05766),    # 米子橋のかかる堀が京橋川に出る所（今の新栄橋のそば）
            (958, 1789, 35.47295, 133.05763),    # 米子橋
            (955, 2190, 35.4757, 133.0579),      # 米子橋のかかる堀が北田川に出る所（今の瀬田橋のそば。目で置いた）
            # 城の東の端（葦の沼の岸）。今の水路（日ノ出橋〜昭和橋〜五月橋）を、昔の岸とみて置いた（目安）
            (550, 1612, 35.47071, 133.06283),    # 日ノ出橋のそば
            (490, 1800, 35.47273, 133.06333),    # 昭和橋のそば
            (385, 2172, 35.4752, 133.0655),      # 五月橋の北
            (1107, 270, 35.45583, 133.05591),    # 雑賀町の南の「寺」。洞光寺とみて置いた（目安）
        ],
        "labels": {
            "ashi": [
                (748, 301), (850, 304), (931, 304), (748, 358), (850, 358), (934, 358), (634, 358), (634, 415),
                (745, 415), (850, 415), (934, 415), (634, 478), (748, 478), (853, 478), (934, 475), (634, 541),
                (748, 541), (853, 541), (934, 541),
                (526, 478), (529, 541), (998, 303), (998, 360), (998, 415), (1000, 475), (1003, 540),
            ],
            "machi": [
                (1108, 361), (1111, 490), (1105, 613), (1081, 850), (1123, 841), (1132, 892), (1168, 892), (1135, 943),
                (1186, 946), (1078, 970), (1210, 1021), (1159, 1033), (1111, 1078), (1222, 1087), (1024, 1123), (1072, 1123),
                (1216, 1162), (1171, 1165), (1102, 1183), (1181, 1336), (1834, 1345), (1273, 1339), (1396, 1339), (1540, 1342),
                (1687, 1348), (901, 1366), (1012, 1357), (1096, 1345), (1090, 1384), (1246, 1384), (1144, 1381), (1393, 1387),
                (1540, 1390), (1687, 1396), (862, 1423), (1825, 1399), (1012, 1417), (1087, 1411), (937, 1438), (1039, 2236),
                (1045, 330), (1046, 415), (1050, 510), (735, 1375),
                (920, 1650), (920, 1950), (1967, 1279), (2108, 1281),
            ],
            "buke": [
                (2080, 1432), (2233, 1435), (1678, 1474), (1135, 1534), (1267, 1543), (2068, 1513), (1054, 1543), (2227, 1516),
                (991, 1558), (709, 1516), (1783, 1627), (2068, 1597), (2212, 1600), (757, 1684), (832, 1687), (991, 1708),
                (1054, 1705), (1135, 1705), (1264, 1702), (1906, 1903), (1813, 1918), (1732, 1858), (748, 1960), (829, 1954),
                (1057, 2002), (991, 2005), (1129, 1990), (1198, 1993), (2008, 2182), (1852, 2242), (1948, 2242),
                (778, 2149), (901, 2149), (781, 2257), (529, 2356), (991, 2269), (616, 2269), (1315, 2287), (1291, 2338),
                (616, 2344), (778, 2350), (1246, 2404),
                (1468, 1471), (720, 1465), (650, 1700), (650, 1900), (650, 2050),
                (885, 1650), (885, 1950), (1898, 1635),
            ],
            "skip": [
                (994, 256), (934, 256), (1546, 577), (2161, 769), (2341, 1201), (2278, 1234), (2206, 1318), (2068, 1345),
                (2260, 1354), (2239, 1366), (1147, 1411), (862, 1543), (709, 1672), (1522, 2542), (1861, 2431),
                (1273, 2578), (1504, 2662), (1408, 2656), (1351, 2707), (1351, 2788),
                (1477, 1420),
                (452, 1831),
            ],
        },
    },
}


def barrier_aizu(a):
    """奥州会津城図：図の中に「侍屋舗 黄色・小路 白色」と書いてある。黄色に塗った所だけを区画にする（ほかは全部区切り）"""
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    yellow = ((r - b) > 95) & (r > 190) & (g > 140) & (g > b + 40)
    return ~yellow


SHEETS["aizu"] = {
    # 国立国会図書館デジタルコレクション「奥州会津城図」（日本古城絵図。江戸中期〜末期の写し。権利の表示は PDM）
    "url": "https://dl.ndl.go.jp/api/iiif/1286459/R0000001/full/3000,/0/default.jpg",
    "size": (3000, 2000),
    "barrier": barrier_aizu,
    "cell": 3,
    "min_cells": 60,
    "max_cells": 40000,
    # 図の凡例のとおり、黄色の区画は全部「侍屋舗」（武家地）。labels に無い区画はこの種類にする
    "all": "buke",
    "labels": {"skip": [(1772, 1575)]},      # 「御蔵」と書いてある区画
    # 基準点：絵の小路の交差点 → 今の道の交差点（OpenStreetMap）。北出丸から甲賀町口まで、絵も今も横の道が 5 本で、間の割合も合う
    "points": [
        (1589, 1044, 37.49024, 139.9303), (1589, 926, 37.49141, 139.93054), (1589, 804, 37.49263, 139.9308),      # 北出丸大通り
        (1589, 690, 37.49371, 139.93105), (1589, 574, 37.49494, 139.93131),
        (1589, 440, 37.49628, 139.93189),                                                                         # 甲賀町口門跡
        (1337, 1044, 37.49062, 139.92708), (1337, 926, 37.49179, 139.9273), (1337, 804, 37.49302, 139.92753),     # 鶴ヶ城通り
        (1337, 690, 37.49413, 139.92777), (1337, 574, 37.49534, 139.92801),
        (1337, 1162, 37.48919, 139.92682), (1337, 1280, 37.48813, 139.9266), (1337, 1400, 37.48704, 139.92639),   # 国道 118 号（西出丸の西）
        (1805, 804, 37.49239, 139.93263), (1805, 690, 37.49353, 139.93281), (1805, 574, 37.49468, 139.93313),     # 博労町通り
        (2400, 940, 37.49027, 139.94114),     # 天寧寺町土塁（外堀の東の土手の残り。案内板の場所。絵の上の南北の位置は目で置いた）
        (1497, 1075, 37.49001, 139.9287), (1695, 1075, 37.48972, 139.93113),                                    # 北出丸の堀の北西・北東の角
        (1345, 1190, 37.48894, 139.92695), (1345, 1395, 37.48696, 139.92652), (1470, 1395, 37.48677, 139.92818),  # 西出丸の堀の北西・南西・南東の角
        (1700, 1472, 37.48561, 139.93088),    # 本丸の堀の南の端
        (1745, 1290, 37.48751, 139.93162),    # 廊下橋
        (2005, 1187, 37.48804, 139.9355),     # 三の丸堀跡（案内板の場所。絵の上の南北の位置は目で置いた）
    ],
}


def barrier_hikone(a):
    """江州彦根図：黄色に塗った所（濃い黄色と薄い黄色）だけを区画にする。紙は r−b が 40〜55、薄い黄色は 80 より上"""
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    yellow = ((r - b) > 75) & ((g - b) > 45) & (r > 165)
    return ~yellow


SHEETS["hikone"] = {
    # 国立国会図書館デジタルコレクション「江州彦根図」（日本古城絵図。権利の表示は PDM）。北西（湖）が上
    "url": "https://dl.ndl.go.jp/api/iiif/1286380/R0000001/full/3000,/0/default.jpg",
    "size": (3000, 2000),
    "barrier": barrier_hikone,
    "cell": 3,
    "min_cells": 60,
    "max_cells": 40000,
    "fill_holes": True,
    # 「屋敷」の細い列と、その下の「町屋」の区画が、道なしでつながっている所に置く柵
    "fences": [((1190, 1198), (1236, 1198))],
    # 区画の字を読んだ点。「町屋」＝町家、「屋敷」「屋布」「家中」＝武家地。字の無い区画・読めない区画は取り出さない
    "labels": {
        "machi": [
            (1288, 673), (1333, 655), (1372, 676), (1261, 835), (1297, 874), (1348, 844), (1303, 961), (1252, 1006),
            (1303, 1063), (1342, 1090), (1261, 1117), (1252, 1261), (1309, 1258), (1363, 1282), (1402, 1588), (1225, 1594),
        ],
        "buke": [
            (1213, 1120), (1108, 1087), (1120, 1384), (1507, 1294), (1495, 1360),
            # 中堀の内側の区画は取り出さない（城の中は絵が大きく描かれ、今の地図に置くと堀にかかる）。枠だけで描かれて囲みの閉じていない区画も取り出さない
        ],
    },
    # 基準点：絵の (x, y) → 今の (緯度, 経度)。今の場所は OpenStreetMap の橋・堀・碑。模式図なので、点の間は大きくずれる
    "points": [
        (1490, 1025, 35.27245, 136.25262),   # 京橋
        (1495, 1225, 35.27149, 136.25447),   # 中堀の南の角
        (1785, 1245, 35.27403, 136.25695),   # 中堀の東の角
        (1400, 555, 35.27582, 136.24721),    # 中堀の西の角
        (1320, 505, 35.27579, 136.24286),    # 外堀の北西の端（今の道と水路の曲がり目。目安）
        (1305, 1535, 35.2679, 136.2527),     # 外堀の南の角の門。「旧土橋町」の案内板の場所とみて置いた（目安）
        (1550, 1490, 35.27044, 136.25662),   # 油懸口御門跡（碑）
        (1065, 1515, 35.26643, 136.25085),   # 芹川の岸（外堀の南の角の横。目安）
        (1065, 560, 35.27281, 136.23922),    # 芹川の岸（外堀の北西の端の横。目安）
    ],
}


def fetch(name, sheet):
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{name}.jpg"
    if not f.exists():
        req = urllib.request.Request(sheet["url"], headers={"User-Agent": "map-research/1.0"})
        for wait in (0, 5, 20):
            time.sleep(wait)
            try:
                with urllib.request.urlopen(req, timeout=300) as r:
                    data = r.read()
                if data[:2] != b"\xff\xd8":
                    raise ValueError("JPEG でない返事")
                f.write_bytes(data)
                break
            except Exception as e:  # 通信の失敗は 2 回までやり直す
                err = e
        else:
            sys.exit(f"絵を取れませんでした: {err}")
    im = Image.open(f).convert("RGB")
    if im.size != tuple(sheet["size"]):
        sys.exit(f"{name}: 絵の大きさが {im.size}。基準にした {sheet['size']} と違う（配信元の縮め方が変わった）")
    return im


def blocks(im, sheet):
    """道と堀で囲まれた区画を、ますの集まりで返す（[(ますの y, x)…] の並び）"""
    cell = sheet["cell"]
    bar = sheet["barrier"](np.asarray(im).astype(np.int32))
    h, w = bar.shape
    H, W = h // cell, w // cell
    n = bar[:H * cell, :W * cell].reshape(H, cell, W, cell).sum(axis=(1, 3))
    free = n * 4 < cell * cell          # ますの 4 分の 1 が道か水なら、区切りにする（細い道でも切れるように）
    # 細い墨の線だけで分かれている所（道が無い）は、線の上に柵を置いて切る
    if sheet.get("fences"):
        m = Image.new("L", (W, H), 0)
        dr = ImageDraw.Draw(m)
        for (x0, y0), (x1, y1) in sheet["fences"]:
            dr.line([x0 / cell, y0 / cell, x1 / cell, y1 / cell], fill=1, width=2)
        free &= np.asarray(m) == 0
    out = []
    for comp in components(free):
        if not (sheet["min_cells"] <= len(comp) <= sheet["max_cells"]):
            continue
        ys, xs = [p[0] for p in comp], [p[1] for p in comp]
        if min(ys) == 0 or min(xs) == 0 or max(ys) == H - 1 or max(xs) == W - 1:
            continue                    # 絵の端に届くのは外の余白
        if sheet.get("fill_holes"):     # 黄色の枠だけで描かれた区画（中が白）は、枠の中も区画にする
            comp = filled(comp)
        out.append(comp)
    return out, (H, W)


def filled(comp):
    """ますの集まりに囲まれた穴を埋めて返す"""
    ys, xs = [p[0] for p in comp], [p[1] for p in comp]
    y0, x0 = min(ys) - 1, min(xs) - 1
    h, w = max(ys) - y0 + 2, max(xs) - x0 + 2
    wall = np.zeros((h, w), bool)
    for y, x in comp:
        wall[y - y0, x - x0] = True
    seen = np.zeros((h, w), bool)
    seen[0, 0] = True
    todo = [(0, 0)]
    while todo:                         # 外側から届く所に印を付ける
        y, x = todo.pop()
        for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
            if 0 <= ny < h and 0 <= nx < w and not seen[ny, nx] and not wall[ny, nx]:
                seen[ny, nx] = True
                todo.append((ny, nx))
    return [(y + y0, x + x0) for y in range(h) for x in range(w) if not seen[y, x]]


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else ""
    if name not in SHEETS:
        sys.exit("使い方: python3 tools/ezu_zones.py " + "|".join(SHEETS) + " [--debug 出力.png]")
    sheet = SHEETS[name]
    cell = sheet["cell"]
    im = fetch(name, sheet)
    comps, (H, W) = blocks(im, sheet)
    owner = np.full((H, W), -1, np.int32)
    for i, comp in enumerate(comps):
        for y, x in comp:
            owner[y, x] = i
    kind = {}
    for key, pts in sheet.get("labels", {}).items():
        for x, y in pts:
            i = int(owner[y // cell, x // cell]) if 0 <= y // cell < H and 0 <= x // cell < W else -1
            if i < 0:
                sys.exit(f"{name}: labels の {key} の点 ({x}, {y}) が、どの区画にも入っていない")
            if kind.get(i, key) != key:
                sys.exit(f"{name}: 区画 {i} に {kind[i]} と {key} の両方の点がある（点 ({x}, {y})）")
            kind[i] = key
    if sheet.get("all"):                # 図の凡例で種類が決まる図：字の点が無い区画は、その種類
        for i in range(len(comps)):
            kind.setdefault(i, sheet["all"])
    unread = [i for i in range(len(comps)) if i not in kind]
    if "--debug" in sys.argv:
        col = {"machi": (242, 154, 46), "buke": (124, 199, 150), "ashi": (60, 120, 220), "skip": (150, 150, 150), None: (255, 60, 200)}
        big = im.copy()
        ov = Image.new("RGB", im.size, (0, 0, 0))
        px = ov.load()
        for i, comp in enumerate(comps):
            c = col[kind.get(i)]
            for y, x in comp:
                for dy in range(cell):
                    for dx in range(cell):
                        px[x * cell + dx, y * cell + dy] = c
        mask = Image.fromarray(((owner >= 0).astype(np.uint8) * 110)).resize((W * cell, H * cell), Image.NEAREST)
        big.paste(ov.crop((0, 0, W * cell, H * cell)), (0, 0), mask)
        dr = ImageDraw.Draw(big)
        for i, comp in enumerate(comps):
            cy = sum(p[0] for p in comp) / len(comp) * cell
            cx = sum(p[1] for p in comp) / len(comp) * cell
            dr.text((cx - 8, cy - 5), str(i), fill=(0, 0, 160))
        big.save(sys.argv[sys.argv.index("--debug") + 1])
    print(f"区画 {len(comps)}・字を読んだ区画 {len(kind)}・読んでいない区画 {len(unread)}")
    if "--list" in sys.argv:
        for i in unread:
            comp = comps[i]
            print(i, int(sum(p[1] for p in comp) / len(comp) * cell), int(sum(p[0] for p in comp) / len(comp) * cell), len(comp))
    if len(sheet["points"]) < 4:
        sys.exit("基準点（points）が 4 つより少ないので、輪は作らない")
    geo = tps(sheet["points"])
    # 基準点を 1 つ抜いて、残りで作った式でその点がどこへ行くかを見る（m）
    errs = []
    for i, p in enumerate(sheet["points"]):
        g = tps(sheet["points"][:i] + sheet["points"][i + 1:])
        lat, lon = g(p[0], p[1])
        errs.append(round(math.hypot((lat - p[2]) * 111000, (lon - p[3]) * 90500)))
    print("1 つ抜きの誤差（m）:", errs, "中ほど", sorted(errs)[len(errs) // 2], "いちばん大きい", max(errs))
    out = {"sheet": name, "src": sheet["url"]}
    for key in KINDS:
        mask = np.zeros((H, W), bool)
        for i, k in kind.items():
            if k == key:
                for y, x in comps[i]:
                    mask[y, x] = True
        rings = []
        for ring in loops(mask):
            ring = simplify(ring, 0.9)
            if len(ring) < 3:
                continue
            ll = [list(geo(px_ * cell, py_ * cell)) for px_, py_ in ring]
            if area_m2(ll) < 150:
                continue
            rings.append(ll)
        if not rings and any(k == key for k in kind.values()):
            sys.exit(f"{name}: {key} の輪が 1 つも無い")
        out[key] = rings
        print(f"{key}: {len(rings)} 輪・約 {sum(area_m2(r) for r in rings) / 10000:.1f} 万㎡（輪の広さの単純な合計）")
    (HERE / f"ezu_zones_{name}.json").write_text(json.dumps(out, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
