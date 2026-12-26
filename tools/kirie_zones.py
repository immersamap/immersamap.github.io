#!/usr/bin/env python3
"""江戸切絵図（国立国会図書館デジタルコレクション・PDM）の色分けから、町家と武家地の広がりを取り出す。

使い方:  python3 tools/kirie_zones.py fukagawa [--debug 出力.png]
出力:    tools/kirie_zones_<名前>.json（町家・武家地の輪。緯度経度）

絵そのものは tools/.cache/kirie/ に置くだけで、リポジトリにも画面にも出さない。
やり方は docs/design/history_town.md の 13 章・17 章。基準（絵の座標 → 今の場所）は下の SHEETS に書く。
"""
import json
import math
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
CACHE = HERE / ".cache" / "kirie"
CELL = 6          # 半分の大きさの絵で 6 点（もとの絵で 12 点）を 1 ますにする
GREY_MAX = 217    # 字を除いた地の明るさがこれより暗ければ灰色＝町家（本所絵図で測った境。図ごとに紙の色が違うので SHEETS の grey_max で決める）


def lerp(x, pts):
    """pts: [(x, y)…] を x の順に。外は端の 2 点をのばす"""
    pts = sorted(pts)
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1 or (x1, y1) == pts[-1]:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return pts[-1][1]


SHEETS = {
    # 御江戸大名小路絵図（北が右）。内堀と外堀の間（今の丸の内・大手町・皇居外苑）。奥付は「嘉永二己酉年春三月」
    # 町家の無い図（凡例に灰色が無い）なので、白い所はすべて武家地にする
    "daimyo_koji": {
        "pid": 1286656,
        "tone": "max",
        "grey_max": 0,
        "region": [1200, 380, 3760, 3400],
        "points": [
            (135, 1305, 35.6728, 139.7631),     # 数寄屋橋御門（今の数寄屋橋の交差点のそば。目で置いた）
            (585, 1470, 35.67718, 139.76665),   # 鍛冶橋御門
            (1210, 1560, 35.68399, 139.76991),  # 呉服橋御門
            (1505, 1505, 35.68532, 139.77077),  # 常盤橋御門
            (1690, 995, 35.68955, 139.76408),   # 神田橋御門
            (1740, 1365, 35.68928, 139.76848),  # 竜閑橋
            (1362, 745, 35.68609, 139.76026),   # 大手門
            (1150, 930, 35.6836, 139.7617),     # 和田倉御門（和田倉橋の西）
            (585, 905, 35.67844, 139.76056),    # 馬場先御門
            (265, 855, 35.67517, 139.75877),    # 日比谷御門
            (320, 440, 35.6785, 139.75394),     # 桜田御門
        ],
        "inside": [(315, 565), (905, 565), (905, 745), (1100, 795), (1345, 780), (1385, 780), (1500, 775), (1600, 745), (1655, 690), (1700, 620),
                   (1705, 1375), (1640, 1440), (1530, 1500), (1400, 1560), (1215, 1560), (1000, 1530), (800, 1505), (590, 1470), (400, 1410), (150, 1310),
                   (60, 1180), (25, 1000), (30, 900), (90, 830), (215, 830), (215, 900), (315, 900)],
    },
    # 築地八町堀日本橋南絵図（北が右）。このうち、外堀〜日本橋川〜隅田川〜京橋川・桜川の間（日本橋南・八丁堀・茅場町・霊岸島）。
    # 奥付は「嘉永二己酉歳改」
    "nihonbashi_minami": {
        "pid": 1286660,
        "tone": "max",
        "grey_max": 216,   # 測った：地のいちばん明るい色の成分で、灰色の山 202・白の山 226、谷が 214〜218
        "region": [1080, 320, 3760, 3340],
        "points": [
            (715, 225, 35.6728, 139.7631),      # 数寄屋橋御門（目で置いた）
            (1135, 235, 35.67718, 139.76665),   # 鍛冶橋御門
            (1502, 192, 35.68399, 139.76991),   # 呉服橋御門
            (1567, 230, 35.68466, 139.77133),   # 一石橋
            (1622, 425, 35.68407, 139.7745),    # 日本橋
            (1712, 587, 35.68427, 139.77694),   # 江戸橋
            (1625, 610, 35.68222, 139.77763),   # 海賊橋（海運橋の碑）
            (985, 442, 35.6753, 139.7693),      # 京橋（中央通りが京橋川の跡を渡る所。目で置いた）
            (975, 630, 35.67495, 139.77298),    # 弾正橋
            (1598, 978, 35.67918, 139.7816),    # 霊岸橋
            (1606, 1040, 35.6792, 139.78346),   # 湊橋
            (1575, 1245, 35.67747, 139.78661),  # 豊海橋
            (1322, 900, 35.67639, 139.77905),   # 亀島橋
            (1215, 1057, 35.67459, 139.78021),  # 高橋
        ],
        "mend_buke": 150,
        "inside": [(995, 265), (1300, 262), (1480, 262), (1548, 245), (1575, 330), (1602, 420), (1650, 500), (1702, 580), (1708, 600), (1700, 650),
                   (1640, 820), (1612, 900), (1608, 985), (1596, 1040), (1590, 1240), (1560, 1265), (1400, 1278), (1205, 1292), (1140, 1235), (1195, 1065),
                   (1100, 880), (1010, 680), (992, 640)],
    },
    # 日本橋北神田浜町絵図（北が上）。神田川〜日本橋川、外堀〜隅田川。奥付は「嘉永三庚戌春新刻」
    "nihonbashi_kita": {
        "pid": 1286645,
        "tone": "max",     # 紙が黄ばんでいて、青の成分では白と灰色が分かれない
        "grey_max": 216,   # 測った：地のいちばん明るい色の成分で、灰色の山 205・白の山 225、谷が 216
        "region": [1240, 340, 3720, 3380],
        # 基準点：半分の大きさの絵の (x, y) → 今の (緯度, 経度)。今の場所は OpenStreetMap の橋・碑・公園
        "points": [
            (102, 195, 35.69745, 139.76946),    # 筋違御門（御成道（筋違門跡）の案内板）
            (661, 197, 35.69693, 139.77547),    # 和泉橋
            (950, 134, 35.69677, 139.78006),    # 新シ橋（今の美倉橋）
            (1382, 150, 35.69587, 139.78542),   # 浅草御門（今の浅草橋）
            (1557, 157, 35.69521, 139.78747),   # 柳橋
            (1665, 272, 35.69405, 139.788),     # 両国橋の西詰（今の橋の西の端。目で置いた）
            (305, 955, 35.68928, 139.76848),    # 竜閑橋（今の交差点）
            (78, 928, 35.6891, 139.7668),       # 三河町の通りが鎌倉河岸に出る所（今の鎌倉橋の北詰）
            (580, 812, 35.69089, 139.77198),    # 今川橋（今の交差点）
            (457, 1160, 35.68532, 139.77077),   # 常盤橋
            (530, 1317, 35.68466, 139.77133),   # 一石橋
            (782, 1312, 35.68407, 139.7745),    # 日本橋
            (977, 1392, 35.68222, 139.77763),   # 海賊橋（海運橋の碑）
            (1120, 1390, 35.68229, 139.77998),  # 鎧の渡し（今の鎧橋）
            (1257, 1137, 35.68514, 139.78322),  # 銀座（蛎殻銀座跡の案内板）
            (885, 710, 35.69112, 139.77763),    # 牢屋敷（十思公園）
            (1020, 935, 35.68681, 139.77924),   # 東堀留川の北の端（堀留児童公園）
            (1047, 497, 35.69284, 139.78029),   # 神田堀が浜町川へ折れる角（浜町川の暗渠の北の端）
            # 浜町川の上の 3 点。OpenStreetMap の暗渠・緑道の線に、絵図の堀の線を、長さの割合で当てた（久松町のそばは久松警察署の場所とも合う）
            (1175, 635, 35.69075, 139.78218),
            (1315, 795, 35.6884, 139.7843),
            (1500, 1004, 35.68516, 139.7869),   # 浜町川緑道の南の端
            (962, 1248, 35.68427, 139.77694),   # 江戸橋（今の橋。江戸時代の橋とは少し場所が違う）
            (1785, 1000, 35.685, 139.7898),     # 新大橋の西詰（江戸時代の橋は今より下流。目で置いた）
            (1680, 1230, 35.6829, 139.7886),    # 浜町川の口（川口橋。目で置いた）
        ],
        "mend_buke": 150,
        # 西の端（三河町のあたり）は駿河台小川町絵図にも描かれている。先に載せたそちらを残し、こちらは重なる区画を出さない
        "skip_where": "surugadai",
        "inside": [(36, 215), (300, 258), (640, 228), (960, 152), (1240, 152), (1385, 172), (1560, 178), (1660, 275), (1655, 350), (1680, 440),
                   (1712, 550), (1722, 610), (1746, 770), (1783, 985), (1780, 1060), (1740, 1140), (1695, 1240), (1655, 1310), (1560, 1385), (1520, 1430),
                   (1395, 1500), (1372, 1530), (1235, 1450), (1145, 1400), (1095, 1270), (960, 1242), (780, 1292), (620, 1297), (530, 1300), (470, 1135),
                   (320, 955), (275, 932), (36, 932)],
    },
    # 駿河台小川町絵図（南が上なので回す）。神田川〜日本橋川、外堀〜神田の町家
    "surugadai": {
        "pid": 1286659,
        "grey_max": 158,   # 測った：白い区画 171〜181（しみのある所で 162〜168）、灰色 127〜154
        "rotate": 180,
        "region": [658, 913, 4828, 2436],
        # 基準点：回したあとの半分の大きさの絵の (x, y) → 今の (緯度, 経度)。門・橋は OpenStreetMap
        "points": [
            (712, 75, 35.70248, 139.7506),     # 小石川御門
            (205, 340, 35.7, 139.7439),        # 牛込御門
            (1309, 60, 35.70209, 139.75539),   # 水道橋
            (2304, 300, 35.69839, 139.76884),  # 昌平橋
            (255, 95, 35.70215, 139.7452),     # 船河原橋（今の飯田橋の交差点のそば。目で置いた）
            (990, 705, 35.6956, 139.7527),     # 俎橋（今の橋の場所は目で置いた）
            (942, 560, 35.6979, 139.75238),    # 堀留（今の堀留橋）
            (680, 860, 35.69415, 139.74934),   # 田安御門
            (1040, 975, 35.69274, 139.75266),  # 清水御門
            (1249, 990, 35.69291, 139.75667),  # 雉子橋御門
            (1509, 1090, 35.69144, 139.75871), # 一ツ橋御門
            (1304, 1165, 35.69032, 139.75577), # 竹橋御門
            (2034, 1180, 35.68955, 139.76408), # 神田橋御門
            (1437, 716, 35.69531, 139.75824),  # 表神保小路と一ツ橋通の角（さくら通りと白山通り）
        ],
        "inside": [(270, 80), (230, 200), (235, 320), (240, 380), (380, 515), (470, 650), (450, 770), (650, 800), (700, 830), (850, 880),
                   (1000, 950), (1060, 995), (1249, 985), (1300, 1000), (1330, 960), (1900, 960), (1900, 1110), (2034, 1160), (2254, 1190), (2385, 1190),
                   (2385, 330), (2304, 290), (2054, 225), (1854, 170), (1634, 65), (1304, 60), (712, 60)],
        # 字の細かい白い区画が、小さな灰色のかたまりに化ける。この広さ（ます）より小さい町家は武家地に戻す
        "machi_min_cells": 60,
        "outside": [(2245, 810, 2414, 1170)],
    },
    # 深川絵図（北が上）。竪川〜小名木川、川沿いの道〜大横川
    "fukagawa": {
        "pid": 1286680,
        "grey_max": 158,   # この図は紙が黄色い。地のいちばん暗い色の成分で、白い区画 179〜197・灰色 118〜137（測った）
        "region": [1090, 676, 2230, 1196],   # もとの絵の x, y, 幅, 高さ
        # 南北：絵の y → 緯度
        "lat": [(676, 35.69195), (1872, 35.68395)],     # 竪川の南岸、小名木川の北岸
        # 東西：基準の線ごとに、絵の (y, x) と 今の (緯度, 経度)。西から東の順
        "lines": [
            {"name": "川沿いの道（一之橋〜万年橋）", "img": [(692, 1088), (1207, 1279), (1589, 1265), (1854, 1235)],
             "now": [(35.6920, 139.7916), (35.6834, 139.7944)]},
            {"name": "六間堀（1945〜1950年の空中写真からなぞった線）", "img": [(692, 1654), (1163, 1706), (1472, 1618), (1810, 1544)],
             "now": [(35.69188, 139.79607), (35.69101, 139.79617), (35.69, 139.79637), (35.68913, 139.79653), (35.68861, 139.79671), (35.688, 139.79663),
                     (35.68739, 139.79647), (35.68686, 139.79637), (35.68599, 139.79615), (35.6852, 139.79599), (35.68451, 139.79583), (35.68398, 139.7957)]},
            {"name": "二ツ目の通り＝清澄通り", "img": [(676, 1882), (1872, 1882)], "now": [(35.6922, 139.79782), (35.6880, 139.79825), (35.6840, 139.79850)]},
            {"name": "三ツ目の通り＝三ツ目通り", "img": [(676, 2926), (1872, 2926)], "now": [(35.6924, 139.80570), (35.6848, 139.80636)]},
            {"name": "大横川の西岸", "img": [(676, 3321), (1872, 3321)], "now": [(35.6920, 139.80903), (35.6845, 139.80943)]},
        ],
    },
}


def fetch(sheet):
    x, y, w, h = sheet["region"]
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{sheet['pid']}_{x}_{y}_{w}_{h}_half.jpg"
    if not f.exists():
        url = f"https://dl.ndl.go.jp/api/iiif/{sheet['pid']}/R0000001/{x},{y},{w},{h}/{w // 2},/0/default.jpg"
        req = urllib.request.Request(url, headers={"User-Agent": "map-research/1.0"})
        for wait in (0, 5, 20):
            time.sleep(wait)
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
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
    # 南を上に描いた図は、手元で回す（配信元は 180 度回しを受け付けない）
    return im.rotate(sheet["rotate"]) if sheet.get("rotate") else im


def classify(im, grey_max=GREY_MAX, tone="min"):
    """点ごとに 0=そのほか（道・水・寺社・緑・枠）, 1=町家, 2=武家地
    tone: 地の明るさを、色の成分のいちばん暗いもの（min）で見るか、いちばん明るいもの（max）で見るか。
    紙が黄ばんだ図は、白い区画も灰色の区画も青の成分が同じくらいに落ちるので、max で見る"""
    a = np.asarray(im).astype(np.float32)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    mx, mn = a.max(axis=2), a.min(axis=2)
    sat = (mx - mn) / np.maximum(mx, 1)
    yellow = (sat > 0.30) & (r > 150) & (g > 120) & (b < g - 30) & (r >= g - 10)
    blue = (sat > 0.22) & (b > r + 15) & (b >= g - 12)
    red = (sat > 0.35) & (r > g + 45) & (r > b + 45)
    green = (sat > 0.18) & (g > r + 8) & (g >= b - 8) & ~blue
    colour = yellow | blue | red | green
    # 字を除いた地の色：色つきの点を 0 にして、まわり 9×9 でいちばん明るい所
    grey = np.where(colour, 0, mx if tone == "max" else mn).astype(np.uint8)
    # （明るいほうへ広げてから、同じ幅だけ戻す。戻さないと、白い区画の隣の細い町家が両側から 4 点ずつ削られて消える）
    wide = np.asarray(Image.fromarray(grey).filter(ImageFilter.MaxFilter(9)))
    bg = np.asarray(Image.fromarray(np.where(colour, 255, wide).astype(np.uint8)).filter(ImageFilter.MinFilter(9))).astype(np.float32)
    cls = np.where(colour, 0, np.where(bg < grey_max, 1, 2)).astype(np.uint8)
    cls[bg < 80] = 0   # 地が見えない所（濃い枠など）
    return cls


def cells(cls):
    h, w = cls.shape
    H, W = h // CELL, w // CELL
    c = cls[:H * CELL, :W * CELL].reshape(H, CELL, W, CELL)
    n1 = (c == 1).sum(axis=(1, 3))
    n2 = (c == 2).sum(axis=(1, 3))
    land = n1 + n2
    out = np.zeros((H, W), np.uint8)
    ok = land >= CELL * CELL * 0.5
    out[ok & (n1 > n2)] = 1
    out[ok & (n1 <= n2)] = 2
    return out


def components(mask):
    H, W = mask.shape
    seen = np.zeros_like(mask, bool)
    for i in range(H):
        for j in range(W):
            if mask[i, j] and not seen[i, j]:
                st, comp = [(i, j)], []
                seen[i, j] = True
                while st:
                    y, x = st.pop()
                    comp.append((y, x))
                    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        v, u = y + dy, x + dx
                        if 0 <= v < H and 0 <= u < W and mask[v, u] and not seen[v, u]:
                            seen[v, u] = True
                            st.append((v, u))
                yield comp


def clean(grid):
    """小さくいびつな灰色のかたまり（字の濃い所の取り違え）を武家地に戻し、ごく小さいかたまりは捨てる"""
    for comp in list(components(grid == 1)):
        ys, xs = [p[0] for p in comp], [p[1] for p in comp]
        box = (max(ys) - min(ys) + 1) * (max(xs) - min(xs) + 1)
        if len(comp) < 10 or (len(comp) < 40 and len(comp) / box < 0.5):
            for y, x in comp:
                grid[y, x] = 2
    for comp in list(components(grid == 2)):
        if len(comp) < 6:
            for y, x in comp:
                grid[y, x] = 0
    return grid


def loops(mask):
    """ますの境目をたどって輪にする（ますの角の座標）"""
    H, W = mask.shape
    nxt = {}
    for y in range(H):
        for x in range(W):
            if not mask[y, x]:
                continue
            if y == 0 or not mask[y - 1, x]:
                nxt.setdefault((x, y), []).append((x + 1, y))
            if x == W - 1 or not mask[y, x + 1]:
                nxt.setdefault((x + 1, y), []).append((x + 1, y + 1))
            if y == H - 1 or not mask[y + 1, x]:
                nxt.setdefault((x + 1, y + 1), []).append((x, y + 1))
            if x == 0 or not mask[y, x - 1]:
                nxt.setdefault((x, y + 1), []).append((x, y))
    out = []
    while nxt:
        start = next(iter(nxt))
        ring, cur, prev = [start], start, None
        while True:
            cand = nxt[cur]
            if len(cand) > 1 and prev is not None:
                # 角で 2 つの輪が触れる所は、右へ曲がるほうを先に取る（輪を分ける）
                d = (cur[0] - prev[0], cur[1] - prev[1])
                cand.sort(key=lambda q: -((q[0] - cur[0]) * -d[1] + (q[1] - cur[1]) * d[0]))
            n = cand.pop(0)
            if not cand:
                del nxt[cur]
            prev, cur = cur, n
            if cur == start:
                break
            ring.append(cur)
        out.append(ring)
    return out


def simplify(ring, tol):
    def dp(pts):
        if len(pts) < 3:
            return pts
        (x0, y0), (x1, y1) = pts[0], pts[-1]
        L = math.hypot(x1 - x0, y1 - y0) or 1e-9
        d = [abs((x1 - x0) * (y0 - p[1]) - (x0 - p[0]) * (y1 - y0)) / L for p in pts[1:-1]]
        i = max(range(len(d)), key=d.__getitem__)
        if d[i] <= tol:
            return [pts[0], pts[-1]]
        return dp(pts[:i + 2])[:-1] + dp(pts[i + 1:])
    k = max(range(len(ring)), key=lambda i: math.hypot(ring[i][0] - ring[0][0], ring[i][1] - ring[0][1]))
    a, b = dp(ring[:k + 1]), dp(ring[k:] + [ring[0]])
    return a[:-1] + b[:-1]


def tps(points):
    """基準点（絵の x, y → 緯度, 経度）をなめらかにつなぐ式（薄板スプライン）。
    絵図は測量図でなく、場所ごとに縮み方が違うので、1 本の式でなく基準点ごとに引っぱる"""
    src = np.array([(p[0], p[1]) for p in points], float)
    dst = np.array([(p[2], p[3]) for p in points], float)
    n = len(src)

    def U(d):
        return np.where(d == 0, 0, d * d * np.log(np.maximum(d, 1e-9)))
    K = U(np.hypot(src[:, None, 0] - src[None, :, 0], src[:, None, 1] - src[None, :, 1]))
    P = np.hstack([np.ones((n, 1)), src])
    A = np.zeros((n + 3, n + 3))
    A[:n, :n], A[:n, n:], A[n:, :n] = K, P, P.T
    w = np.linalg.solve(A, np.vstack([dst, np.zeros((3, 2))]))

    def f(x, y):
        u = U(np.hypot(src[:, 0] - x, src[:, 1] - y))
        v = u @ w[:n] + w[n] + w[n + 1] * x + w[n + 2] * y
        return round(float(v[0]), 5), round(float(v[1]), 5)
    return f


def georef(sheet):
    if "points" in sheet:
        # 基準点は、取ってきた絵（半分の大きさ・回したあと）の x, y。もとの絵の座標から戻して使う
        g = tps(sheet["points"])
        x0, y0 = sheet["region"][:2]
        return lambda x, y: g((x - x0) / 2, (y - y0) / 2)
    lat_pts = sheet["lat"]

    def f(x, y):
        lat = lerp(y, lat_pts)
        xs = [(lerp(y, ln["img"]), lerp(lat, ln["now"])) for ln in sheet["lines"]]
        return round(lat, 5), round(lerp(x, xs), 5)
    return f


def point_in(p, ring):
    y, x = p
    c = False
    for (y1, x1), (y2, x2) in zip(ring, ring[1:] + ring[:1]):
        if (x1 > x) != (x2 > x) and y < (y2 - y1) * (x - x1) / (x2 - x1) + y1:
            c = not c
    return c


def area_m2(ring):
    s = 0
    for (a, b), (c, d) in zip(ring, ring[1:] + ring[:1]):
        s += (b * 90500) * (c * 111000) - (d * 90500) * (a * 111000)
    return abs(s) / 2


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else ""
    if name not in SHEETS:
        sys.exit("使い方: python3 tools/kirie_zones.py " + "|".join(SHEETS) + " [--debug 出力.png]")
    sheet = SHEETS[name]
    im = fetch(sheet)
    grid = cells(classify(im, sheet.get("grey_max", GREY_MAX), sheet.get("tone", "min")))
    if "inside" in sheet:
        # 図の外（題・凡例・余白・城の中）を除く。inside は地図の中だけを囲む線、outside は中にある箱
        m = Image.new("L", (grid.shape[1], grid.shape[0]), 0)
        dr = ImageDraw.Draw(m)
        dr.polygon([(x / CELL, y / CELL) for x, y in sheet["inside"]], fill=1)
        for x, y, x1, y1 in sheet.get("outside", []):
            dr.rectangle([x / CELL, y / CELL, x1 / CELL, y1 / CELL], fill=0)
        grid = grid * np.asarray(m)
    if sheet.get("machi_min_cells"):
        for comp in components(grid == 1):
            if len(comp) < sheet["machi_min_cells"]:
                for y, x in comp:
                    grid[y, x] = 2
    if sheet.get("mend_buke"):
        # 町家の区画の中で、紙のしみ・折り目の明るい所が武家地に化ける。
        # まわりが道より町家に多く接している小さなかたまりは、町家に戻す（道で囲まれた小さな屋敷は残る）
        H, W = grid.shape
        for comp in list(components(grid == 2)):
            if len(comp) > sheet["mend_buke"]:
                continue
            inside = set(comp)
            n_machi = n_other = 0
            for y, x in comp:
                for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    v, u = y + dy, x + dx
                    if (v, u) in inside:
                        continue
                    if 0 <= v < H and 0 <= u < W and grid[v, u] == 1:
                        n_machi += 1
                    else:
                        n_other += 1
            if n_machi > n_other:
                for y, x in comp:
                    grid[y, x] = 1
    grid = clean(grid)
    if "--debug" in sys.argv:
        col = np.array([[60, 60, 60], [242, 154, 46], [124, 199, 150]], np.uint8)[grid]
        Image.fromarray(col).resize((grid.shape[1] * 3, grid.shape[0] * 3), Image.NEAREST).save(sys.argv[sys.argv.index("--debug") + 1])
    geo = georef(sheet)
    x0, y0 = sheet["region"][:2]
    # ほかの図と重なる所：その図の「地図の中」の線を今の地図に移し、中に重心が入る区画は出さない
    skip = None
    if sheet.get("skip_where"):
        other = SHEETS[sheet["skip_where"]]
        og = georef(other)
        ox, oy = other["region"][:2]
        skip = [og(ox + x * 2, oy + y * 2) for x, y in other["inside"]]
    out = {"sheet": name, "pid": sheet["pid"]}
    for key, v in (("machi", 1), ("buke", 2)):
        rings = []
        for ring in loops(grid == v):
            ring = simplify(ring, 0.8)
            if len(ring) < 3:
                continue
            ll = [list(geo(x0 + px * CELL * 2, y0 + py * CELL * 2)) for px, py in ring]
            if area_m2(ll) < 150:
                continue
            c = (sum(q[0] for q in ll) / len(ll), sum(q[1] for q in ll) / len(ll))
            if skip and point_in(c, skip):
                continue
            rings.append(ll)
        out[key] = rings
        print(f"{key}: {len(rings)} 輪・約 {sum(area_m2(r) for r in rings) / 10000:.1f} 万㎡（輪の広さの単純な合計）")
    (HERE / f"kirie_zones_{name}.json").write_text(json.dumps(out, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
