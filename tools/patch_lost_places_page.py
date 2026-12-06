#!/usr/bin/env python3
"""map/index.html から確認用ページ map/lost-places-test.html を作る（今はない場所の機能を足す）。

/map/ 本体を直したあとも、このスクリプトを流し直せば確認用ページを作り直せる。
置き換える場所が見つからない・2か所以上あるときは止まる（黙って壊さない）。
本番の /map/ に入れるときも、同じ置き換えを index.html に当てる（--target）。
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

HEAD_TEST = [
    ('  <title>地図ビューア｜年代を切り替えて昔の航空写真と見比べる - ImmersaMap</title>',
     '  <meta name="robots" content="noindex, nofollow">\n'
     '  <title>【確認用】今はない場所を探す - ImmersaMap</title>'),
    ('  <link rel="canonical" href="https://immersamap.github.io/map/" />\n', ''),
]

CSS = r'''
    /* ============ 今はない場所 ============ */
    [hidden] { display: none !important; }
    .lost-wrap { position: relative; }
    .lost-panel {
      position: absolute; right: 48px; bottom: 0; width: 220px;
      background: #fff; border-radius: 10px; box-shadow: var(--shadow);
      padding: 12px 14px; font-size: 13px; line-height: 1.5;
    }
    .lost-panel-title { font-weight: 600; margin-bottom: 6px; display: flex; align-items: center; gap: 6px; }
    .lost-panel label { display: flex; align-items: center; gap: 8px; padding: 4px 0; cursor: pointer; }
    .lost-panel input { width: 16px; height: 16px; margin: 0; }
    .lost-dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; flex-shrink: 0; border: 2px solid #fff; box-shadow: 0 0 0 1px rgba(0,0,0,.25); }
    .lost-dot.facility { background: #c2410c; }
    .lost-dot.station { background: #475569; }
    .lost-count { color: var(--text-faint); font-size: 11px; margin-left: auto; }
    .lost-note { font-size: 11px; color: var(--text-faint); margin-top: 6px; }
    .lost-popup { font-size: 13px; line-height: 1.55; min-width: 200px; max-width: 260px; }
    .lost-popup-badge { display: inline-block; font-size: 10px; background: #fde8dc; color: #9a3412; padding: 1px 6px; border-radius: 4px; margin-bottom: 4px; }
    .lost-popup-name { font-weight: 700; font-size: 15px; }
    .lost-popup-years { color: var(--text); margin-top: 2px; }
    .lost-popup-type { color: var(--text-faint); font-size: 12px; }
    .lost-popup-h { font-weight: 600; margin-top: 10px; margin-bottom: 4px; font-size: 12px; }
    .lost-popup-layers { display: flex; flex-wrap: wrap; gap: 6px; }
    .lost-popup-layers button {
      border: 1px solid var(--border-strong); background: #fff; border-radius: 6px;
      padding: 4px 8px; font-size: 12px; cursor: pointer; color: var(--text);
    }
    .lost-popup-layers button:hover { background: #f5f5f5; }
    .lost-popup-layers button.on { background: #2563eb; border-color: #2563eb; color: #fff; }
    .lost-popup-msg { font-size: 12px; color: var(--text-faint); }
    .lost-popup-foot { margin-top: 8px; font-size: 11px; color: var(--text-faint); }
    .lost-popup-foot a { color: inherit; }
    .search-result-source.lost { background: #fde8dc; color: #9a3412; }
    .search-result i.lost { color: #c2410c; }
    @media (max-width: 768px) {
      .lost-panel { right: 46px; width: 200px; }
    }
  </style>'''

BUTTON_HTML = '''        <button class="map-action-btn" id="locate" aria-label="現在地" aria-pressed="false"><i class="ti ti-current-location"></i></button>
        <div class="lost-wrap">
          <button class="map-action-btn" id="lost-toggle" aria-label="今はない場所" title="今はない場所" aria-expanded="false" aria-controls="lost-panel"><i class="ti ti-history"></i></button>
          <div class="lost-panel" id="lost-panel" hidden>
            <div class="lost-panel-title"><i class="ti ti-history"></i>今はない場所</div>
            <label><input type="checkbox" id="lost-show-facility" checked><span class="lost-dot facility"></span>建物・施設<span class="lost-count" id="lost-count-facility"></span></label>
            <label><input type="checkbox" id="lost-show-station"><span class="lost-dot station"></span>廃止された駅<span class="lost-count" id="lost-count-station"></span></label>
            <div class="lost-note">点を押すと、あった年と、その頃の空中写真に切り替えるボタンが出ます。出典：Wikidata（位置は目安）</div>
          </div>
        </div>'''

JS = r'''
    // ============ 今はない場所（取り壊し・廃止された建物や施設） ============
    // データ: map/lost_places.js（tools/build_lost_places.py が Wikidata から作る）
    // 点を押す → あった期間と重なる空中写真の年代を探し、その場所のタイルが本当にあるかを1枚読んで確かめてからボタンを出す
    const lost = {
      items: [], byQid: new Map(), layer: { facility: null, station: null },
      markers: new Map(), probeCache: new Map(), activeQid: null,
    };
    const LOST_PROBE_TIMEOUT_MS = 8000;
    const LOST_FIELDS = ['qid', 'name', 'lat', 'lng', 'start', 'end', 'cat', 'type', 'jawiki'];

    function normalizeForSearch(s) {
      return String(s || '').normalize('NFKC').toLowerCase().replace(/[\s・･\-‐ー－]/g, '');
    }

    function eraRange(item) {
      const ys = String(item.era || '').match(/\d{4}/g);
      if (!ys) return null;
      return [parseInt(ys[0], 10), parseInt(ys[ys.length - 1], 10)];
    }

    // あった期間と撮影期間が重なる空中写真（最新のものは除く）
    function candidateLayers(p) {
      return LAYERS.aerial.items.filter(it => {
        if (it.id === 'esri_world' || it.id === 'seamless') return false;
        const r = eraRange(it);
        if (!r) return false;
        if (r[0] >= p.end) return false;                     // なくなった年以降の撮影は写らない
        if (p.start != null && r[1] < p.start) return false; // できる前の撮影
        return true;
      });
    }

    function tileUrlAt(item, lat, lng, z) {
      const n = Math.pow(2, z);
      const x = Math.floor((lng + 180) / 360 * n);
      const y = Math.floor((1 - Math.asinh(Math.tan(lat * Math.PI / 180)) / Math.PI) / 2 * n);
      return item.tile.replace('{z}', z).replace('{x}', x).replace('{y}', y);
    }

    // その地点のタイルが配信元にあるか。'ok'＝ある／'none'＝撮影範囲の外（404）／'error'＝つながらない・時間切れ
    // 国土地理院のタイルは CORS が開いているので fetch で状態コードを見る（Image では 404 と通信失敗を区別できない）
    function probeLayer(item, lat, lng) {
      const z = item.maxNativeZoom || 17;
      const url = tileUrlAt(item, lat, lng, z);
      if (lost.probeCache.has(url)) return lost.probeCache.get(url);
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), LOST_PROBE_TIMEOUT_MS);
      const pr = fetch(url, { signal: ctrl.signal, cache: 'force-cache' })
        .then(res => res.ok ? 'ok' : (res.status === 404 ? 'none' : 'error'))
        .catch(() => 'error')
        .finally(() => clearTimeout(timer));
      pr.then(r => { if (r === 'error') lost.probeCache.delete(url); }); // 失敗は次に押したとき確かめ直す
      lost.probeCache.set(url, pr);
      return pr;
    }

    function yearsText(p) {
      return (p.start != null ? p.start + '年' : '') + '〜' + p.end + '年';
    }

    function buildLostPopup(p) {
      const root = document.createElement('div');
      root.className = 'lost-popup';
      root.innerHTML = `
        <div class="lost-popup-badge">今はない${p.cat === 'station' ? '駅' : '場所'}</div>
        <div class="lost-popup-name">${escapeHtml(p.name)}</div>
        <div class="lost-popup-years">${escapeHtml(yearsText(p))}${p.start == null ? '（できた年は不明）' : ''}</div>
        ${p.type ? `<div class="lost-popup-type">${escapeHtml(p.type)}</div>` : ''}
        <div class="lost-popup-h">その頃の空中写真で見る</div>
        <div class="lost-popup-layers"><span class="lost-popup-msg">写っている写真を探しています…</span></div>
        <div class="lost-popup-foot">位置は目安です。出典：
          ${p.jawiki ? `<a href="https://ja.wikipedia.org/wiki/${encodeURIComponent(p.jawiki)}" target="_blank" rel="noopener">Wikipedia</a>・` : ''}<a href="https://www.wikidata.org/wiki/${encodeURIComponent(p.qid)}" target="_blank" rel="noopener">Wikidata</a></div>`;
      fillLostLayers(p, root.querySelector('.lost-popup-layers')).then(() => {
        // ボタンが入って説明の背が伸びたので、位置と地図のずらしを合わせ直す
        const mk = lost.markers.get(p.qid), pop = mk && mk.getPopup();
        if (pop && pop.isOpen() && pop.getElement() && pop.getElement().contains(root)) { setLostPopupPad(mk); pop.update(); }
      });
      return root;
    }

    async function fillLostLayers(p, box) {
      const cands = candidateLayers(p);
      if (cands.length === 0) {
        box.innerHTML = '<span class="lost-popup-msg">あった期間に撮った空中写真がありません（このサイトの写真は1928年以降）</span>';
        return;
      }
      const results = await Promise.all(cands.map(it => probeLayer(it, p.lat, p.lng)));
      const ok = cands.filter((_, i) => results[i] === 'ok');
      const timedOut = results.includes('error');
      if (ok.length === 0) {
        box.innerHTML = timedOut
          ? '<span class="lost-popup-msg">写真の配信元から返事がありません。少しして、もう一度点を押してください</span>'
          : '<span class="lost-popup-msg">この場所は、あった期間の空中写真の撮影範囲から外れています</span>';
        return;
      }
      box.innerHTML = '';
      // 古い順に並べる（建ったころ → なくなる前）
      ok.slice().reverse().forEach(it => {
        const b = document.createElement('button');
        b.type = 'button';
        b.dataset.layer = it.id;
        b.textContent = it.name;
        b.title = it.era + ' 撮影';
        b.classList.toggle('on', state.category === 'aerial' && state.activeId === it.id);
        b.addEventListener('click', () => showLostOnLayer(p, it.id, box));
        box.appendChild(b);
      });
      if (timedOut) {
        const m = document.createElement('div');
        m.className = 'lost-popup-msg';
        m.textContent = '一部の年代は確認できませんでした';
        box.appendChild(m);
      }
    }

    function showLostOnLayer(p, layerId, box) {
      if (state.category !== 'aerial') selectCategory('aerial');
      selectItem(layerId);
      if (state.opacity < 90) setOpacity(100);
      box.querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.layer === layerId));
      if (map.getZoom() < 17) map.setView([p.lat, p.lng], 17);
    }

    function setOpacity(v) {
      const slider = $('opacity-slider');
      if (!slider) return;
      slider.value = v;
      slider.dispatchEvent(new Event('input'));
    }

    // 上の「いま見ているもの」のカードに説明が隠れないよう、カードの下端までを余白にして地図をずらす
    // （スマホではカードが横幅いっぱいで、文の長さで高さも変わるので、その時の大きさを測る）
    function setLostPopupPad(mk) {
      const pop = mk.getPopup();
      if (!pop) return;
      const card = $('now-card'), mapEl = $('map');
      let top = 80;
      if (card && mapEl && window.innerWidth <= 768) {
        top = Math.round(card.getBoundingClientRect().bottom - mapEl.getBoundingClientRect().top) + 12;
      }
      pop.options.autoPanPaddingTopLeft = [20, top];
    }

    function openLostPlace(p) {
      const mk = lost.markers.get(p.qid);
      // 駅を隠していても、検索で選んだものは見せる
      const grp = lost.layer[p.cat];
      if (grp && !map.hasLayer(grp)) {
        const cb = $('lost-show-' + p.cat);
        if (cb) { cb.checked = true; cb.dispatchEvent(new Event('change')); }
      }
      if (mk) { setLostPopupPad(mk); mk.openPopup(); }
    }

    function initLostPlaces() {
      const data = window.LOST_PLACES;
      const btn = $('lost-toggle'), panel = $('lost-panel');
      if (!data || !Array.isArray(data.items)) {
        console.error('lost_places.js が読めませんでした');
        if (btn) { btn.disabled = true; btn.title = '今はない場所のデータを読み込めませんでした'; }
        return;
      }
      const idx = Object.fromEntries((data.fields || LOST_FIELDS).map((f, i) => [f, i]));
      lost.items = data.items.map(r => ({
        qid: r[idx.qid], name: r[idx.name], lat: r[idx.lat], lng: r[idx.lng],
        start: r[idx.start], end: r[idx.end], cat: r[idx.cat], type: r[idx.type], jawiki: r[idx.jawiki],
      })).filter(p => p.name && typeof p.lat === 'number' && typeof p.lng === 'number' && p.end != null);
      lost.items.forEach(p => { p.key = normalizeForSearch(p.name); lost.byQid.set(p.qid, p); });

      const renderer = L.canvas({ padding: 0.3 });
      const style = {
        facility: { radius: 6, color: '#fff', weight: 2, fillColor: '#c2410c', fillOpacity: 0.95 },
        station:  { radius: 5, color: '#fff', weight: 1.5, fillColor: '#475569', fillOpacity: 0.9 },
      };
      ['facility', 'station'].forEach(cat => {
        const grp = L.layerGroup();
        const list = lost.items.filter(p => p.cat === cat);
        list.forEach(p => {
          const mk = L.circleMarker([p.lat, p.lng], Object.assign({ renderer }, style[cat]));
          mk.bindTooltip(p.name, { direction: 'top', offset: [0, -6] });
          // 開く直前に余白を決める（クリックの処理は登録順に動くので、bindPopup より先に付ける）
          mk.on('click', () => setLostPopupPad(mk));
          // 中身は開いたときに1回だけ作る（関数で渡すと pop.update() のたびに作り直されて終わらない）
          mk.bindPopup('', { maxWidth: 280, autoPanPaddingBottomRight: [60, 40] });
          mk.on('popupopen', (e) => { lost.activeQid = p.qid; e.popup.setContent(buildLostPopup(p)); });
          grp.addLayer(mk);
          lost.markers.set(p.qid, mk);
        });
        lost.layer[cat] = grp;
        const cnt = $('lost-count-' + cat);
        if (cnt) cnt.textContent = list.length.toLocaleString() + '件';
        const cb = $('lost-show-' + cat);
        if (cb) {
          cb.addEventListener('change', () => { cb.checked ? grp.addTo(map) : map.removeLayer(grp); });
          if (cb.checked) grp.addTo(map);
        }
      });

      // 自動テスト用に状態を読めるようにする（変更はできない）
      window.__lost = () => ({
        total: lost.items.length,
        facilityOn: map.hasLayer(lost.layer.facility), stationOn: map.hasLayer(lost.layer.station),
        category: state.category, activeId: state.activeId, opacity: state.opacity, zoom: map.getZoom(),
      });

      btn.addEventListener('click', () => {
        const open = panel.hidden;
        panel.hidden = !open;
        btn.classList.toggle('active', open);
        btn.setAttribute('aria-expanded', open ? 'true' : 'false');
      });
      document.addEventListener('mousedown', (e) => {
        if (!panel.hidden && !panel.contains(e.target) && !btn.contains(e.target)) {
          panel.hidden = true; btn.classList.remove('active'); btn.setAttribute('aria-expanded', 'false');
        }
      });
    }

    // 検索：今はない場所の名前から探す（完全一致 → 前方一致 → 部分一致、施設を駅より先に）
    function searchLostPlaces(q, limit) {
      const k = normalizeForSearch(q);
      if (k.length < 2 || lost.items.length === 0) return [];
      const hits = [];
      for (const p of lost.items) {
        const i = p.key.indexOf(k);
        if (i < 0) continue;
        const rank = (p.key === k ? 0 : i === 0 ? 1 : 2) * 2 + (p.cat === 'station' ? 1 : 0);
        hits.push({ p, rank });
      }
      hits.sort((a, b) => a.rank - b.rank || a.p.name.length - b.p.name.length);
      return hits.slice(0, limit).map(({ p }) => ({
        name: p.name,
        meta: yearsText(p) + (p.type ? '・' + p.type : ''),
        lat: p.lat, lng: p.lng,
        source: '今はない', lost: p,
      }));
    }
'''

SEARCH_PLACEHOLDER = [
    ('placeholder="地名や住所を検索（例：大阪城、東京タワー）"',
     'placeholder="地名・住所・今はない施設を検索（例：後楽園球場）"'),
]

SEARCH_JS = [
    # 結果を「今はない場所」→ 国土地理院 → OSM の順に並べる
    ('''      showLoading();

      let results = [];
      let errorMsg = null;
''',
     '''      // 今はない場所は手元のデータなので、すぐ出す
      const lostHits = searchLostPlaces(q, 5);
      if (lostHits.length > 0) renderSearchResults(lostHits, null);
      else showLoading();

      let results = [];
      let errorMsg = null;
'''),
    ('''      renderSearchResults(results, errorMsg);
    }
''',
     '''      // 手元で見つかっていれば、外の検索の失敗は出さない
      if (lostHits.length > 0) errorMsg = null;
      renderSearchResults(lostHits.concat(results), errorMsg);
    }
'''),
    ('''        <div class="search-result" role="option">
          <i class="ti ti-map-pin"></i>''',
     '''        <div class="search-result" role="option">
          <i class="ti ${r.lost ? 'ti-history lost' : 'ti-map-pin'}"></i>'''),
    ('''<span class="search-result-source">${escapeHtml(r.source)}</span>''',
     '''<span class="search-result-source${r.lost ? ' lost' : ''}">${escapeHtml(r.source)}</span>'''),
    ('''      const targetZoom = Math.max(map.getZoom(), 14);
      map.flyTo([r.lat, r.lng], targetZoom, { duration: 1.2 });
      setSearchMarker(r.lat, r.lng, r.name);
      toast(r.name + ' に移動');''',
     '''      if (r.lost) {
        // 今はない場所：ピンは立てずに、その点の説明（その頃の写真ボタン）を開く
        removeSearchMarker();
        map.closePopup(); // 前の場所の説明を残さない
        const z = Math.max(map.getZoom(), 16);
        if (map.getZoom() === z && map.distance(map.getCenter(), [r.lat, r.lng]) < 5) {
          openLostPlace(r.lost); // もうその場所にいる（地図が動かず moveend が来ない）
        } else {
          map.once('moveend', () => openLostPlace(r.lost));
          map.flyTo([r.lat, r.lng], z, { duration: 1.2 });
        }
        toast(r.name + '（' + yearsText(r.lost) + '）に移動');
        return;
      }
      const targetZoom = Math.max(map.getZoom(), 14);
      map.flyTo([r.lat, r.lng], targetZoom, { duration: 1.2 });
      setSearchMarker(r.lat, r.lng, r.name);
      toast(r.name + ' に移動');'''),
]

def replace_once(text, old, new, label):
    n = text.count(old)
    if n != 1:
        sys.exit(f"置き換え先が {n} か所あった（1か所のはず）: {label}\n---\n{old[:200]}")
    return text.replace(old, new)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=["test", "main"], default="test",
                    help="test: map/lost-places-test.html を作る / main: map/index.html に当てる")
    args = ap.parse_args()

    src = ROOT / "map" / "index.html"
    out = ROOT / "map" / ("lost-places-test.html" if args.target == "test" else "index.html")
    t = src.read_text(encoding="utf-8")
    if "initLostPlaces" in t:
        sys.exit("map/index.html にはもう入っている")

    # CSS（最初の </style> の直前）
    t = replace_once(t, "  </style>\n  <link rel=\"canonical\"", CSS.lstrip("\n") + "\n  <link rel=\"canonical\"", "css")
    # データ読み込み（Leaflet の後）
    t = replace_once(t, '  <script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>\n',
                     '  <script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>\n'
                     '  <script src="lost_places.js"></script>\n', "data script")
    # ボタン
    t = replace_once(t, '        <button class="map-action-btn" id="locate" aria-label="現在地" aria-pressed="false"><i class="ti ti-current-location"></i></button>',
                     BUTTON_HTML, "button")
    # 本体の JS（URL 状態共有の前）
    t = replace_once(t, "    // ============ URL 状態共有 ============", JS.lstrip("\n") + "\n    // ============ URL 状態共有 ============", "js")
    # 起動
    # 検索と今はない場所は、古地図（Supabase）の返事を待たずに動かす。
    # Supabase につながらないと返事まで約7.6秒かかり、その間は検索欄が効かなかった（2026-12-06）
    t = replace_once(t, "      // 古地図は非同期取得後に復元\n      await loadHistoricalMaps();",
                     "      initLostPlaces();\n      initSearch();\n\n"
                     "      // 古地図は非同期取得後に復元\n      await loadHistoricalMaps();", "init early")
    t = replace_once(t, "      initSearch();\n      initInfoModal();", "      initInfoModal();", "init late")
    for old, new in SEARCH_PLACEHOLDER + SEARCH_JS:
        t = replace_once(t, old, new, old.strip()[:40])
    if args.target == "test":
        for old, new in HEAD_TEST:
            t = replace_once(t, old, new, old.strip()[:40])

    out.write_text(t, encoding="utf-8")
    print(f"書き出し: {out}")


if __name__ == "__main__":
    main()
