#!/usr/bin/env python3
"""空からの想像図を、色分けの下絵（tools/sky_mask.py）から作る。**お金がかかる**（1 枚 数十円）。

    <google-genai と python-dotenv のある Python> tools/sky_make.py ryogoku_sky   # tools/.cache/sky/ryogoku_sky_raw.jpg

共有の部品 shared/nanobanana_generator を高い段（gemini-3-pro-image）で 1 回だけ呼ぶ。指示の文は tools/sky_images.json の prompt。
出来た絵は目で見てから、下絵の縦横の比に合わせて縮め、sky_images.json の files の場所へ置く（置くのは手で）。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, "/home/manabu/projects/shared")


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sid = sys.argv[1]
    conf = json.loads((ROOT / "tools" / "sky_images.json").read_text(encoding="utf-8")).get(sid) or sys.exit(f"sky_images.json に {sid} が無い")
    mask = ROOT / "tools" / ".cache" / "sky" / f"{sid}_mask.png"
    if not mask.is_file():
        sys.exit(f"下絵が無い。先に python3 tools/sky_mask.py {sid}")
    from nanobanana_generator import ImageSpec, NanaBananaGenerator
    out = mask.with_name(f"{sid}_raw.jpg")
    spec = ImageSpec(prompt=conf["prompt"], reference_images=[str(mask)], api_aspect_ratio=conf.get("aspect", "1:1"), api_image_size="4K")
    r = NanaBananaGenerator(quality="best").generate(spec, str(out))
    # 失敗しても無地の絵が「成功」で返るので、必ず確かめる
    if getattr(r, "is_placeholder", False) or not r.model_used:
        out.unlink(missing_ok=True)
        sys.exit(f"絵を作れなかった: {getattr(r, 'error', None)}")
    print(f"{out.relative_to(ROOT).as_posix()}: {r.model_used}・{out.stat().st_size} バイト")


if __name__ == "__main__":
    main()
