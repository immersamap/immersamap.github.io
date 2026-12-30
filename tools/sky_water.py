#!/usr/bin/env python3
"""明治 17 年の測量図（東京 5 千分の 1 図）から、川と堀の形を取り出す。空からの想像図の下絵（tools/sky_mask.py）に使う。

    <numpy・scipy・Pillow のある Python> tools/sky_water.py edo_sky

図は農研機構 農業環境研究部門「歴史的農業環境閲覧システム」（クリエイティブ・コモンズ 表示 2.1 日本）。
タイルは非公式ミラーから、範囲のぶんだけ間をあけて 1 回取り、tools/.cache/sky/t5k/ に残す（図そのものは載せない・コミットしない）。
川は岸だけが青く塗られ、真ん中は紙の色のままなので、色だけでは取れない。線で囲まれた平らな所をひとまとまりにして、
その中の青みのある所の割合で水かどうかを決める。結果は tools/.cache/sky/<id>_t5k_water.png と、場所を書いた .json。
取り出したら、確かめの絵（<id>_t5k_check.jpg。元の図に青を重ねたもの）を目で見る。
"""
import json
import math
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "tools" / ".cache" / "sky"
URL = "https://boiledorange73.sakura.ne.jp/ws/tile/Tokyo5000-900913/{z}/{x}/{y}.jpg"


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sid = sys.argv[1]
    conf = (json.loads((ROOT / "tools" / "sky_images.json").read_text(encoding="utf-8")).get(sid) or {}).get("t5k") or sys.exit(f"sky_images.json の {sid} に t5k が無い")
    (S, W), (N, E) = conf["bounds"]
    z = conf["zoom"]
    n = 2 ** z
    x0, x1 = int((W + 180) / 360 * n), int((E + 180) / 360 * n)
    y0, y1 = (int((1 - math.asinh(math.tan(math.radians(v))) / math.pi) / 2 * n) for v in (N, S))
    (CACHE / "t5k").mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (256 * (x1 - x0 + 1), 256 * (y1 - y0 + 1)), (255, 255, 255))
    for x in range(x0, x1 + 1):
        for y in range(y0, y1 + 1):
            f = CACHE / "t5k" / f"{z}_{x}_{y}.jpg"
            if not f.is_file():
                req = urllib.request.Request(URL.format(z=z, x=x, y=y), headers={"User-Agent": "map-research/1.0"})
                try:
                    f.write_bytes(urllib.request.urlopen(req, timeout=30).read())
                except OSError as e:
                    sys.exit(f"測量図のタイル {z}/{x}/{y} を取れなかった: {e}")
                time.sleep(0.6)   # 共用のサーバーなので間をあける
            im.paste(Image.open(f).convert("RGB"), (256 * (x - x0), 256 * (y - y0)))
    a = np.asarray(im).astype(np.float32)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    gray = (r + g + b) / 3
    m = ndi.uniform_filter(gray, 5)
    v = ndi.uniform_filter(gray * gray, 5) - m * m
    # 青みのある所：図幅ごとの紙の色（広い範囲の中央値）より青い所と、赤と緑の差が小さい所
    blue = b - r
    small = np.asarray(Image.fromarray(blue).resize((im.size[0] // 8, im.size[1] // 8), Image.BOX))
    bg = np.asarray(Image.fromarray(ndi.median_filter(small, size=91)).resize(im.size, Image.BILINEAR))
    bluish = (ndi.uniform_filter(blue - bg, 7) > 8) | ((ndi.uniform_filter(r - g, 9) < 7) & (m > 120))
    flat = ndi.binary_opening((v < conf["flat_var"]) & (m > 105) & (a.sum(2) < 740), iterations=2)   # 740 より明るい所は図の外の白
    lab, k = ndi.label(flat)
    idx = range(1, k + 1)
    sz, bl = ndi.sum(flat, lab, idx), ndi.sum(bluish & flat, lab, idx)
    keep = np.zeros(k + 1, bool)
    keep[1:] = (sz > conf["min_px"]) & (bl / np.maximum(sz, 1) > conf["blue_share"])
    w = ndi.binary_closing(keep[lab], iterations=5)
    # 水でないのに平らで青みのある所（空き地・池に見える白い区画）は、範囲を決めて除く
    for (s_, w_), (n_, e_) in conf.get("drop", []):
        xa, xb = (round(((v_ + 180) / 360 * n - x0) * 256) for v_ in (w_, e_))
        ya, yb = (round(((1 - math.asinh(math.tan(math.radians(v_))) / math.pi) / 2 * n - y0) * 256) for v_ in (n_, s_))
        w[max(0, ya):max(0, yb), max(0, xa):max(0, xb)] = False
    if not 0.03 < w.mean() < 0.25:
        sys.exit(f"水の割合が {w.mean():.3f}。取り出しがおかしい")
    Image.fromarray((w * 255).astype(np.uint8)).save(CACHE / f"{sid}_t5k_water.png")
    (CACHE / f"{sid}_t5k_water.json").write_text(json.dumps({"zoom": z, "x0": x0, "y0": y0, "size": list(im.size)}), encoding="utf-8")
    o = a.copy()
    o[w] = o[w] * 0.3 + np.array([0, 60, 255]) * 0.7
    Image.fromarray(o.astype(np.uint8)).resize((im.size[0] // 3, im.size[1] // 3)).save(CACHE / f"{sid}_t5k_check.jpg", quality=85)
    print(f"tools/.cache/sky/{sid}_t5k_water.png: {im.size[0]}×{im.size[1]}・水 {w.mean() * 100:.1f}%")


if __name__ == "__main__":
    main()
