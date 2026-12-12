"""英語ページの共有画像 ogp_en.png（1200×630）を作る。日本語の ogp.png と同じ色・配置（2026-12-13）。
    python3 tools/make_ogp_en.py   （Pillow とシステムの Liberation フォントを使う）
"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FD = "/usr/share/fonts/truetype/liberation/"
BG, NAVY, RED, GOLD = (247, 242, 230), (27, 42, 68), (192, 57, 43), (156, 106, 42)

src = Image.open(ROOT / "ogp.png").convert("RGB")
img = Image.new("RGB", (1200, 630), BG)
d = ImageDraw.Draw(img)
# 縦の線と右の同心円は描く（日本語版から切り抜くと、日本語の文字のかけらが入った）
LINE, RING = (231, 214, 186), (166, 112, 52)
for x in range(120, 1200, 120):
    d.line((x, 0, x, 630), fill=LINE, width=1)
for rx in (304, 246, 201, 148, 108, 59):
    ry = round(rx * 0.85)
    d.ellipse((1016 - rx, 315 - ry, 1016 + rx, 315 + ry), outline=RING, width=2)
d.ellipse((1006, 305, 1026, 325), fill=RED)
# 左上のロゴ（角の丸い四角）だけは日本語版から借りる
img.paste(src.crop((90, 72, 156, 138)), (90, 72))
f = lambda name, size: ImageFont.truetype(FD + name, size)
d.text((180, 82), "ImmersaMap", font=f("LiberationSerif-Regular.ttf", 46), fill=NAVY)
d.text((92, 210), "OLD MAPS  ×  AERIAL PHOTOS  ×  TODAY'S MAP", font=f("LiberationSans-Bold.ttf", 22), fill=GOLD)
big = f("LiberationSerif-Bold.ttf", 76)
d.text((88, 262), "See how places", font=big, fill=NAVY)
x = 88 + d.textlength("looked ", font=big)
d.text((88, 352), "looked ", font=big, fill=NAVY)
d.text((x, 352), "decades ago.", font=big, fill=RED)
d.line((92, 468, 450, 468), fill=GOLD, width=2)
d.text((92, 492), "Historical aerial photos over today's map — US, Europe, Taiwan, Japan", font=f("LiberationSans-Regular.ttf", 26), fill=NAVY)
d.text((92, 562), "immersamap.github.io", font=f("LiberationSans-Bold.ttf", 22), fill=GOLD)
img.save(ROOT / "ogp_en.png", optimize=True)
print("ogp_en.png", (ROOT / "ogp_en.png").stat().st_size, "bytes")
