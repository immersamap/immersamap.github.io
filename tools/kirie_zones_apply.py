#!/usr/bin/env python3
"""tools/kirie_zones.py の結果（kirie_zones_<図>.json）を、tools/history_towns.json の面の輪（rings）に入れ直す。

使い方:  python3 tools/kirie_zones_apply.py          # 下の表の面を全部入れ直す
         python3 tools/kirie_zones_apply.py --check  # 入れ直さず、今のデータと合っているかだけを見る（違えば 1 で終わる）
         --src <ファイル>  で、history_towns.json の代わりのファイルを見る（テスト用）

面そのもの（名前・説明・出どころ）は history_towns.json に手で書く。ここで替えるのは輪だけ。
入れ直したあとは python3 tools/build_history_towns.py で towns.js を作り直す。
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "history_towns.json"
TOWN = "iwane"
# 面の id → （図の名前、町家か武家地か）
ZONES = {
    "z_machi_f": ("fukagawa", "machi"),
    "z_buke_f": ("fukagawa", "buke"),
    "z_machi_s": ("surugadai", "machi"),
    "z_buke_s": ("surugadai", "buke"),
    "z_machi_n": ("nihonbashi_kita", "machi"),
    "z_buke_n": ("nihonbashi_kita", "buke"),
    "z_buke_d": ("daimyo_koji", "buke"),
    "z_machi_m": ("nihonbashi_minami", "machi"),
    "z_buke_m": ("nihonbashi_minami", "buke"),
}


def main():
    src = Path(sys.argv[sys.argv.index("--src") + 1]) if "--src" in sys.argv else SRC
    text = src.read_text(encoding="utf-8")
    start = text.index(f'"id": "{TOWN}"')
    nxt = text.find('\n  {\n   "id": ', start)          # 次の町のはじまり
    end = len(text) if nxt < 0 else nxt
    changed = []
    for fid, (sheet, key) in ZONES.items():
        f = HERE / f"kirie_zones_{sheet}.json"
        if not f.exists():
            sys.exit(f"{f.name} が無い。先に python3 tools/kirie_zones.py {sheet}")
        rings = json.loads(f.read_text(encoding="utf-8"))[key]
        if not rings:
            sys.exit(f"{f.name} の {key} が空")
        i = text.find(f'"id": "{fid}"', start, end)
        if i < 0:
            sys.exit(f"history_towns.json の {TOWN} に面 {fid} が無い（面は先に手で書く）")
        a = text.index('"rings": [\n', i) + len('"rings": [\n')
        b = text.index("\n     ]", a)
        if text.find('"id": ', i + 5, a) >= 0:
            sys.exit(f"{fid}: rings が見つからない（次の面まで行った）")
        body = ",\n".join("      " + json.dumps(r) for r in rings)
        if text[a:b] != body:
            changed.append(fid)
            text = text[:a] + body + text[b:]
            end += len(body) - (b - a)
    if "--check" in sys.argv:
        if changed:
            sys.exit("輪が kirie_zones_*.json と違う: " + " ".join(changed))
        print(f"{len(ZONES)} つの面は kirie_zones_*.json と同じ")
        return
    json.loads(text)
    src.write_text(text, encoding="utf-8")
    print("入れ直した面: " + (" ".join(changed) if changed else "なし（どれも同じ）"))


if __name__ == "__main__":
    main()
