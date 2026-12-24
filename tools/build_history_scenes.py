#!/usr/bin/env python3
"""日本の歴史地図：戦いの布陣と動き（場面）を作る。

入力: tools/history_scenes.json（手で書く。陣の場所・武将・場面。陣の場所の出典は、自治体側の資料・Wikipedia の座標・
      OpenStreetMap の陣跡や碑（src に https://www.openstreetmap.org/node/… を書く）のどれか）
出力: history/scenes.js（window.HISTORY_SCENES = [...]。手で直さない）

場面ごとに、全部の隊の「いる場所・ありさま・どちらの軍か」を前の場面から引き継いで書き出す。
画面（history/map/scenes.js）は書き出したものをそのまま描くだけにする。

おかしなデータは書き出さずに止める（終了コード 1）。
仕様: docs/spec/history_map.md（第15回）・設計: docs/design/history_map.md（15 章）
"""
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "tools" / "history_scenes.json"
OUT = ROOT / "history" / "scenes.js"
POINTS = ROOT / "history" / "points.js"
BATTLES = ROOT / "history" / "battles.js"

# ありさま。fight（交えている）は攻める矢印から決めるので、表には書かない
STATUS = {"idle": "動かない", "turn": "寝返り", "rout": "敗走", "dead": "討死", "gone": "退いた"}
KEEP = {"idle", "turn", "rout", "dead", "gone"}   # 次の場面にも引き継ぐ
JAPAN = (24.0, 46.0, 122.0, 146.0)
SCENE_KM = 60      # 戦場の中心からこれより遠い場所は打ち間違いとみなす
TEXT_MAX = 200
ID = re.compile(r"^[a-z][a-z0-9_]*$")


def km(a, b):
    r = 6371.0
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    dp, dl = p2 - p1, math.radians(b["lng"] - a["lng"])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def js_ids(path, name):
    """points.js・battles.js にある場所の id とテーマの id"""
    if not path.exists():
        return set(), set()
    text = path.read_text(encoding="utf-8")
    body = text[text.index(f"window.{name} = ") + len(f"window.{name} = "):].rstrip().rstrip(";")
    data = json.loads(body)
    if isinstance(data, list):
        return {x[0] if isinstance(x, list) else x["id"] for x in data}, set()
    return {x["id"] for x in data["points"]}, {t["id"] for t in data.get("themes", [])}


def check(scenes, point_ids, theme_ids):
    errs = []
    seen = set()
    for sc in scenes:
        sid = sc.get("id", "")
        where = f"場面 {sid}"
        if not ID.match(sid) or sid in seen:
            errs.append(f"{where}: id は英小文字で、重ならないこと")
        seen.add(sid)
        for k in ("name", "date", "desc", "sides", "places", "units", "steps", "sources"):
            if not sc.get(k):
                errs.append(f"{where}: {k} が無い")
        if errs:
            continue
        if sc.get("point") and sc["point"] not in point_ids:
            errs.append(f"{where}: 場所 {sc['point']} が地図のデータに無い")
        if sc.get("theme") and sc["theme"] not in theme_ids:
            errs.append(f"{where}: テーマ {sc['theme']} が無い")
        for u in sc["sources"]:
            # 出典は {url, name}。画面にはこの名前でリンクを出す
            if not (isinstance(u, dict) and u.get("url", "").startswith("https://") and u.get("name")):
                errs.append(f"{where}: 出典は url（https だけ）と name の組（{u}）")
        for pid in sc.get("points", []):
            if pid not in point_ids:
                errs.append(f"{where}: 場所 {pid} が地図のデータに無い")
        sides = {s["id"] for s in sc["sides"]}
        if len(sides) != 2:
            errs.append(f"{where}: 軍は 2 つ")
        places = sc["places"]
        for pid, p in places.items():
            if not ID.match(pid):
                errs.append(f"{where}: 場所の id {pid}")
            if not (JAPAN[0] <= p.get("lat", 0) <= JAPAN[1] and JAPAN[2] <= p.get("lng", 0) <= JAPAN[3]):
                errs.append(f"{where}: {pid} の座標が日本の外")
            if p.get("label") not in (None, "left"):
                errs.append(f"{where}: {pid} の label は left だけ（隊の名前を旗の左に出す）")
            if not (p.get("src", "").startswith("https://") or p.get("wiki")):
                errs.append(f"{where}: {pid} に出典（src の https か wiki）が無い")
        if not errs and places:
            c = {"lat": sum(p["lat"] for p in places.values()) / len(places),
                 "lng": sum(p["lng"] for p in places.values()) / len(places)}
            for pid, p in places.items():
                if km(c, p) > SCENE_KM:
                    errs.append(f"{where}: {pid} が戦場の中心から {km(c, p):.0f} km（打ち間違い？）")
        units = {u["id"]: u for u in sc["units"]}
        if len(units) != len(sc["units"]):
            errs.append(f"{where}: 隊の id が重なっている")
        for u in sc["units"]:
            if u.get("side") not in sides or not u.get("name"):
                errs.append(f"{where}: 隊 {u.get('id')} の軍か名前がおかしい")
            # 地図にいつも出す短い名前（名字）と、旗に入れる 1 字
            if not (1 <= len(u.get("short", "")) <= 6 and len(u.get("flag", "")) == 1):
                errs.append(f"{where}: 隊 {u.get('id')} の short（6 字まで）か flag（1 字）がおかしい")
        if not sc.get("view") or any(pid not in places for pid in sc.get("view", [])):
            errs.append(f"{where}: 地図を合わせる範囲（view）が無いか、無い場所がある")

        first = sc["steps"][0].get("at", {})
        missing = set(units) - set(first)
        if missing:
            errs.append(f"{where}: 1 つ目の場面に場所の無い隊 {sorted(missing)}")
        used = set(sc.get("view", []))
        for i, st in enumerate(sc["steps"], 1):
            w = f"{where} の場面 {i}"
            for k in ("time", "title", "text"):
                if not st.get(k):
                    errs.append(f"{w}: {k} が無い")
            if len(st.get("text", "")) > TEXT_MAX:
                errs.append(f"{w}: 文が {len(st['text'])} 字（{TEXT_MAX} 字まで）")
            for key in ("at", "from", "status", "via", "toward"):
                for uid, v in st.get(key, {}).items():
                    if uid not in units:
                        errs.append(f"{w}: {key} に無い隊 {uid}")
                    vs = v if isinstance(v, list) else [v]
                    if key == "status":
                        if v not in STATUS:
                            errs.append(f"{w}: ありさま {v}（{'・'.join(STATUS)} のどれか）")
                        continue
                    for pid in vs:
                        if pid not in places:
                            errs.append(f"{w}: {key} に無い場所 {pid}")
                        used.add(pid)
            for r in st.get("routes", []):
                if r.get("side") not in sides or len(r.get("path", [])) < 2 or not r.get("label"):
                    errs.append(f"{w}: 軍の道すじ（routes）は軍・2 か所以上・説明が要る")
                for pid in r.get("path", []):
                    if pid not in places:
                        errs.append(f"{w}: routes に無い場所 {pid}")
                    used.add(pid)
            for a, b in st.get("attacks", []):
                if a not in units or b not in units:
                    errs.append(f"{w}: 攻める矢印に無い隊 {a}→{b}")
        unused = set(places) - used
        if unused:
            errs.append(f"{where}: 使っていない場所 {sorted(unused)}")
    return errs


def expand(sc):
    """場面ごとに全部の隊の [場所, ありさま, 軍] を引き継いで書き出す"""
    units = {u["id"]: u for u in sc["units"]}
    cur = {uid: [None, "", units[uid]["side"]] for uid in units}
    other = {s["id"] for s in sc["sides"]}
    steps = []
    for st in sc["steps"]:
        prev = {uid: v[:] for uid, v in cur.items()}
        moves = []
        for uid in units:
            st_ = st.get("status", {}).get(uid)
            if st_ is not None:
                cur[uid][1] = st_
                if st_ == "turn":   # 寝返ったら相手の軍の色にする
                    cur[uid][2] = (other - {units[uid]["side"]}).pop()
            elif cur[uid][1] not in KEEP:
                cur[uid][1] = ""
            new = st.get("at", {}).get(uid)
            start = st.get("from", {}).get(uid) or prev[uid][0]
            if new:
                cur[uid][0] = new
            if start and cur[uid][0] and start != cur[uid][0]:
                moves.append({"unit": uid, "path": [start] + st.get("via", {}).get(uid, []) + [cur[uid][0]]})
        fighting = {x for pair in st.get("attacks", []) for x in pair}
        snap = {uid: [v[0], v[1] or ("fight" if uid in fighting else ""), v[2]] for uid, v in cur.items()}
        out = {k: st[k] for k in ("time", "title", "text") if k in st}
        for k in ("result", "routes"):
            if st.get(k):
                out[k] = st[k]
        # toward：その場に残したまま、逃げた向きだけ短い矢印で示す（遠くの山まで地図を引かないため）
        out.update(units=snap, moves=moves, attacks=st.get("attacks", []),
                   toward=[{"unit": u, "to": p} for u, p in st.get("toward", {}).items()])
        steps.append(out)
    used = ({v[0] for s in steps for v in s["units"].values()} | {p for s in steps for m in s["moves"] for p in m["path"]}
            | {t["to"] for s in steps for t in s["toward"]}
            | {p for s in steps for r in s.get("routes", []) for p in r["path"]} | set(sc["view"]))
    places = {k: v for k, v in sc["places"].items() if k in used}
    return {k: sc[k] for k in ("id", "name", "date", "desc", "sources", "sides") } | {
        "point": sc.get("point"), "points": sc.get("points", []), "theme": sc.get("theme"), "places": places, "view": sc["view"],
        "units": [{k: u[k] for k in ("id", "name", "short", "flag", "side", "note") if k in u} for u in sc["units"]],
        "status": STATUS, "steps": steps}


def main(argv):
    data = json.loads(SRC.read_text(encoding="utf-8"))
    scenes = data.get("scenes", [])
    if not scenes:
        print("場面が 1 つも無い", file=sys.stderr)
        return 1
    pids, tids = js_ids(POINTS, "HISTORY")
    bids, _ = js_ids(BATTLES, "HISTORY_BATTLES")
    if not pids:
        print(f"{POINTS} が読めない（先に build_history_points.py を流す）", file=sys.stderr)
        return 1
    errs = check(scenes, pids | bids, tids)
    if errs:
        print("\n".join(errs), file=sys.stderr)
        return 1
    out = [expand(sc) for sc in scenes]
    body = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
    OUT.write_text("// tools/build_history_scenes.py で作る。手で直さない（元は tools/history_scenes.json）\n"
                   f"window.HISTORY_SCENES = {body};\n", encoding="utf-8")
    print(f"{OUT.relative_to(ROOT)}: {len(out)} 場面の組・{sum(len(s['steps']) for s in out)} 場面")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
