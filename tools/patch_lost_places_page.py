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
      position: absolute; right: 48px; bottom: 0; width: 260px;
      max-height: calc(100vh - 140px); overflow-y: auto;
      background: #fff; border-radius: 10px; box-shadow: var(--shadow);
      padding: 12px 14px; font-size: 13px; line-height: 1.5;
    }
    .lost-panel-title { font-weight: 600; display: flex; align-items: center; gap: 6px; }
    .lost-panel-bulk { display: flex; gap: 6px; margin: 6px 0 4px; }
    .lost-panel-bulk button {
      flex: 1; border: 1px solid var(--border-strong); background: #fff; border-radius: 6px;
      padding: 3px 0; font-size: 12px; cursor: pointer; color: var(--text);
    }
    .lost-panel-bulk button:hover { background: #f5f5f5; }
    .lost-panel label { display: flex; align-items: center; gap: 8px; padding: 3px 0; cursor: pointer; }
    .lost-panel input { width: 16px; height: 16px; margin: 0; flex-shrink: 0; }
    .lost-panel-sep { border-top: 1px solid var(--border); margin: 8px 0 6px; }
    .lost-ico {
      width: 20px; height: 20px; border-radius: 50%; flex-shrink: 0; background: var(--c);
      color: #fff; display: inline-flex; align-items: center; justify-content: center; font-size: 12px;
    }
    .lost-count { color: var(--text-faint); font-size: 11px; margin-left: auto; white-space: nowrap; }
    .lost-era-note { font-size: 11px; color: var(--text-faint); margin: 0 0 0 24px; }
    .lost-note { font-size: 11px; color: var(--text-faint); margin-top: 8px; }
    /* 地図のアイコン（寄ったとき） */
    .lost-pin {
      width: 26px; height: 26px; border-radius: 50%; background: var(--c); color: #fff;
      border: 2px solid #fff; box-shadow: 0 1px 4px rgba(0,0,0,.45);
      display: flex; align-items: center; justify-content: center; font-size: 15px; box-sizing: border-box;
    }
    .lost-popup { font-size: 13px; line-height: 1.55; min-width: 200px; max-width: 260px; }
    .lost-popup-badge {
      display: inline-flex; align-items: center; gap: 4px; font-size: 11px; color: #fff; background: var(--c);
      padding: 1px 7px; border-radius: 4px; margin-bottom: 4px;
    }
    .lost-popup-name { font-weight: 700; font-size: 15px; }
    .lost-popup-years { color: var(--text); margin-top: 2px; }
    .lost-popup-warn { font-size: 11px; color: #b45309; margin-top: 2px; }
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
    .search-result i.lost { color: var(--c, #c2410c); }
    @media (max-width: 768px) {
      .lost-panel { right: 46px; width: 276px; max-height: calc(100vh - 230px); padding: 10px 12px; font-size: 12px; }
      .lost-panel label { padding: 2px 0; }
      .lost-panel .lost-note { display: none; } /* 狭い画面では説明文を省く（説明はアイコンを押すと出る） */
    }
  </style>'''

BUTTON_HTML = '''        <button class="map-action-btn" id="locate" aria-label="現在地" aria-pressed="false"><i class="ti ti-current-location"></i></button>
        <div class="lost-wrap">
          <button class="map-action-btn" id="lost-toggle" aria-label="今はない場所" title="今はない場所" aria-expanded="false" aria-controls="lost-panel"><i class="ti ti-history"></i></button>
          <div class="lost-panel" id="lost-panel" hidden>
            <div class="lost-panel-title"><i class="ti ti-history"></i>今はない場所</div>
            <div class="lost-panel-bulk">
              <button type="button" id="lost-all">すべて表示</button>
              <button type="button" id="lost-none">すべて隠す</button>
            </div>
            <div id="lost-groups"></div>
            <div class="lost-panel-sep"></div>
            <label><input type="checkbox" id="lost-era-filter" checked>見ている写真の年代にあったものだけ</label>
            <div class="lost-era-note" id="lost-era-note"></div>
            <div class="lost-note">アイコンを押すと、あった年と、その頃の空中写真に切り替えるボタンが出ます。出典：Wikidata・Wikipedia（位置と年は目安）</div>
          </div>
        </div>'''

JS = r'''
    // ============ 今はない場所（取り壊し・廃止された建物や施設） ============
    // データ: map/lost_places.js（tools/build_lost_places.py が Wikidata から作る）
    // 引いているとき（ズーム13未満）は種類の色の点（canvas）、寄ったら種類のアイコン（画面内のものだけ作る）
    // 点を押す → あった期間と重なる空中写真の年代を探し、その場所のタイルが本当にあるかを1枚読んで確かめてからボタンを出す
    const LOST_GROUPS = [
      { key: 'stadium',   label: '球場・競技場',         icon: 'ti-building-stadium',  color: '#dc2626', on: true },
      { key: 'amusement', label: '遊園地・動物園・公園', icon: 'ti-building-carousel', color: '#db2777', on: true },
      { key: 'theater',   label: '劇場・映画館・ホール', icon: 'ti-masks-theater',     color: '#9333ea', on: true },
      { key: 'museum',    label: '博物館・美術館',       icon: 'ti-building-bank',     color: '#4f46e5', on: true },
      { key: 'shop',      label: '百貨店・お店',         icon: 'ti-building-store',    color: '#ea580c', on: true },
      { key: 'hotel',     label: 'ホテル・旅館・温泉',   icon: 'ti-bed',               color: '#0891b2', on: true },
      { key: 'hospital',  label: '病院',                 icon: 'ti-building-hospital', color: '#16a34a', on: true },
      { key: 'industry',  label: '工場・発電所・鉱山',   icon: 'ti-building-factory-2',color: '#a16207', on: true },
      { key: 'transport', label: '空港・橋・灯台など',   icon: 'ti-plane',             color: '#0369a1', on: true },
      { key: 'other',     label: '役所・ビル・その他',   icon: 'ti-building',          color: '#525252', on: true },
      { key: 'station',   label: '廃止された駅',         icon: 'ti-train',             color: '#334155', on: false },
    ];
    const LOST_GROUP = Object.fromEntries(LOST_GROUPS.map(g => [g.key, g]));
    const LOST_ICON_ZOOM = 13;      // これ以上寄ったらアイコン
    const LOST_PROBE_TIMEOUT_MS = 8000;
    const LOST_FIELDS = ['qid', 'name', 'lat', 'lng', 'start', 'end', 'cat', 'type', 'jawiki', 'grp'];
    const lost = {
      ready: false, items: [], byQid: new Map(), on: {}, eraFilter: true,
      dots: new Map(), pins: new Map(), layer: null, renderer: null,
      shown: new Map(),     // qid → いま地図に載っているマーカー
      probeCache: new Map(), openQid: null, forcedQid: null,
    };

    function normalizeForSearch(s) {
      return String(s || '').normalize('NFKC').toLowerCase().replace(/[\s・･\-‐ー－]/g, '');
    }

    function eraRange(item) {
      const ys = String(item.era || '').match(/\d{4}/g);
      if (!ys) return null;
      return [parseInt(ys[0], 10), parseInt(ys[ys.length - 1], 10)];
    }

    function isPastAerial(it) {
      return it && it.id !== 'esri_world' && it.id !== 'seamless' && !!eraRange(it);
    }

    // いま見ている写真の撮影期間（昔の空中写真のときだけ。それ以外は null）
    function activeEra() {
      if (state.category !== 'aerial') return null;
      const it = LAYERS.aerial.items.find(i => i.id === state.activeId);
      return isPastAerial(it) ? eraRange(it) : null;
    }

    // その期間に建っていたか（できた年が分からないものは、なくなる前ならあったとみなす）
    function existedDuring(p, r) {
      return p.end > r[0] && (p.start == null || p.start <= r[1]);
    }

    // あった期間と撮影期間が重なる空中写真（最新のものは除く）
    function candidateLayers(p) {
      return LAYERS.aerial.items.filter(it => isPastAerial(it) && (() => {
        const r = eraRange(it);
        if (r[0] >= p.end) return false;                     // なくなった年以降の撮影は写らない
        if (p.start != null && r[1] < p.start) return false; // できる前の撮影
        return true;
      })());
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
      return (p.start != null ? p.start + '年' : '？') + '〜' + p.end + '年';
    }

    function buildLostPopup(p, mk) {
      const g = LOST_GROUP[p.grp] || LOST_GROUP.other;
      const root = document.createElement('div');
      root.className = 'lost-popup';
      root.innerHTML = `
        <div class="lost-popup-badge" style="--c:${g.color}"><i class="ti ${g.icon}"></i>今はない${p.cat === 'station' ? '駅' : '場所'}・${escapeHtml(g.label)}</div>
        <div class="lost-popup-name">${escapeHtml(p.name)}</div>
        <div class="lost-popup-years">${escapeHtml(yearsText(p))}</div>
        ${p.start == null ? '<div class="lost-popup-warn">できた年が分からないため、まだ建っていない頃の写真も出ます</div>' : ''}
        ${p.type ? `<div class="lost-popup-type">${escapeHtml(p.type)}</div>` : ''}
        <div class="lost-popup-h">その頃の空中写真で見る</div>
        <div class="lost-popup-layers"><span class="lost-popup-msg">写っている写真を探しています…</span></div>
        <div class="lost-popup-foot">位置は目安です。出典：
          ${p.jawiki ? `<a href="https://ja.wikipedia.org/wiki/${encodeURIComponent(p.jawiki)}" target="_blank" rel="noopener">Wikipedia</a>・` : ''}<a href="https://www.wikidata.org/wiki/${encodeURIComponent(p.qid)}" target="_blank" rel="noopener">Wikidata</a></div>`;
      fillLostLayers(p, root.querySelector('.lost-popup-layers')).then(() => {
        // ボタンが入って説明の背が伸びたので、位置と地図のずらしを合わせ直す
        const pop = mk.getPopup();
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
      const failed = results.includes('error');
      if (ok.length === 0) {
        box.innerHTML = failed
          ? '<span class="lost-popup-msg">写真の配信元から返事がありません。少しして、もう一度アイコンを押してください</span>'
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
      if (failed) {
        const m = document.createElement('div');
        m.className = 'lost-popup-msg';
        m.textContent = '一部の年代は確認できませんでした';
        box.appendChild(m);
      }
    }

    function showLostOnLayer(p, layerId, box) {
      lost.forcedQid = p.qid; // 年代の絞り込みで消えないように（その年代にあったので本来は消えない）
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

    // マーカーに説明を付ける（点とアイコンで共通）
    function bindLostPopup(mk, p, tipOffset) {
      mk.bindTooltip(p.name, { direction: 'top', offset: [0, tipOffset] });
      // 開く直前に余白を決める（クリックの処理は登録順に動くので、bindPopup より先に付ける）
      mk.on('click', () => setLostPopupPad(mk));
      // 中身は開いたときに1回だけ作る（関数で渡すと pop.update() のたびに作り直されて終わらない）
      mk.bindPopup('', { maxWidth: 280, autoPanPaddingBottomRight: [60, 40] });
      mk.on('popupopen', (e) => { lost.openQid = p.qid; e.popup.setContent(buildLostPopup(p, mk)); });
      mk.on('popupclose', () => {
        if (lost.openQid === p.qid) lost.openQid = null;
        if (lost.forcedQid === p.qid) { lost.forcedQid = null; setTimeout(renderLost, 0); }
      });
      return mk;
    }

    function dotOf(p) {
      let mk = lost.dots.get(p.qid);
      if (!mk) {
        const g = LOST_GROUP[p.grp] || LOST_GROUP.other;
        mk = bindLostPopup(L.circleMarker([p.lat, p.lng], {
          renderer: lost.renderer, radius: p.grp === 'station' ? 4.5 : 6,
          color: '#fff', weight: 1.5, fillColor: g.color, fillOpacity: 0.95,
        }), p, -6);
        lost.dots.set(p.qid, mk);
      }
      return mk;
    }

    function pinOf(p) {
      let mk = lost.pins.get(p.qid);
      if (!mk) {
        const g = LOST_GROUP[p.grp] || LOST_GROUP.other;
        const icon = L.divIcon({
          className: '',
          html: `<div class="lost-pin" style="--c:${g.color}"><i class="ti ${g.icon}"></i></div>`,
          iconSize: [26, 26], iconAnchor: [13, 13], popupAnchor: [0, -12],
        });
        mk = bindLostPopup(L.marker([p.lat, p.lng], { icon, title: p.name, riseOnHover: true }), p, -14);
        lost.pins.set(p.qid, mk);
      }
      return mk;
    }

    function passesFilters(p, era) {
      if (!lost.on[p.grp]) return false;
      if (era && lost.eraFilter && !existedDuring(p, era)) return false;
      return true;
    }

    // 地図に載せるものを決めて、差分だけ付け外しする（説明を開いているマーカーは外さない）
    function renderLost() {
      if (!lost.ready || !map) return;
      const useIcon = map.getZoom() >= LOST_ICON_ZOOM;
      const era = activeEra();
      const bounds = useIcon ? map.getBounds().pad(0.3) : null;
      const want = new Map();
      for (const p of lost.items) {
        const keep = p.qid === lost.forcedQid || p.qid === lost.openQid;
        if (!keep && !passesFilters(p, era)) continue;
        if (bounds && !keep && !bounds.contains([p.lat, p.lng])) continue;
        want.set(p.qid, useIcon ? pinOf(p) : dotOf(p));
      }
      for (const [qid, mk] of lost.shown) {
        if (want.get(qid) !== mk) { lost.layer.removeLayer(mk); lost.shown.delete(qid); }
      }
      for (const [qid, mk] of want) {
        if (!lost.shown.has(qid)) { lost.layer.addLayer(mk); lost.shown.set(qid, mk); }
      }
      updateLostPanel(era);
    }

    function updateLostPanel(era) {
      const note = $('lost-era-note');
      if (note) {
        const it = LAYERS.aerial.items.find(i => i.id === state.activeId);
        note.textContent = era
          ? `いま：${it ? it.name : ''}（${era[0]}〜${era[1]}年）に建っていたもの`
          : '昔の空中写真を選んでいるときに効きます';
      }
      const counts = {};
      for (const p of lost.items) {
        if (era && lost.eraFilter && !existedDuring(p, era)) continue;
        counts[p.grp] = (counts[p.grp] || 0) + 1;
      }
      LOST_GROUPS.forEach(g => {
        const c = $('lost-count-' + g.key);
        if (c) c.textContent = (counts[g.key] || 0).toLocaleString() + '件';
      });
    }

    function setLostGroup(key, on) {
      lost.on[key] = on;
      const cb = $('lost-show-' + key);
      if (cb) cb.checked = on;
    }

    function openLostPlace(p) {
      // 種類を隠していても、年代で外れていても、検索で選んだものは見せる
      lost.forcedQid = p.qid;
      if (!lost.on[p.grp]) setLostGroup(p.grp, true);
      renderLost();
      const mk = lost.shown.get(p.qid);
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
        grp: LOST_GROUP[r[idx.grp]] ? r[idx.grp] : (r[idx.cat] === 'station' ? 'station' : 'other'),
      })).filter(p => p.name && typeof p.lat === 'number' && typeof p.lng === 'number' && p.end != null);
      lost.items.forEach(p => { p.key = normalizeForSearch(p.name); lost.byQid.set(p.qid, p); });

      // 種類の一覧（パネル）
      const box = $('lost-groups');
      LOST_GROUPS.forEach(g => {
        lost.on[g.key] = g.on;
        const lab = document.createElement('label');
        lab.innerHTML = `<input type="checkbox" id="lost-show-${g.key}"${g.on ? ' checked' : ''}>`
          + `<span class="lost-ico" style="--c:${g.color}"><i class="ti ${g.icon}"></i></span>`
          + `${escapeHtml(g.label)}<span class="lost-count" id="lost-count-${g.key}"></span>`;
        lab.querySelector('input').addEventListener('change', (e) => { lost.on[g.key] = e.target.checked; renderLost(); });
        box.appendChild(lab);
      });
      $('lost-all').addEventListener('click', () => { LOST_GROUPS.forEach(g => setLostGroup(g.key, true)); renderLost(); });
      $('lost-none').addEventListener('click', () => { LOST_GROUPS.forEach(g => setLostGroup(g.key, false)); renderLost(); });
      $('lost-era-filter').addEventListener('change', (e) => { lost.eraFilter = e.target.checked; renderLost(); });

      lost.renderer = L.canvas({ padding: 0.3 });
      lost.layer = L.layerGroup().addTo(map);
      lost.ready = true;
      map.on('moveend', renderLost);
      renderLost();

      // 自動テスト用に状態を読めるようにする（変更はできない）
      window.__lost = () => ({
        total: lost.items.length, on: Object.assign({}, lost.on), eraFilter: lost.eraFilter,
        shown: lost.shown.size, shownQids: Array.from(lost.shown.keys()),
        pins: document.querySelectorAll('.lost-pin').length,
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
          <i class="ti ${r.lost ? (LOST_GROUP[r.lost.grp] || LOST_GROUP.other).icon + ' lost' : 'ti-map-pin'}"${r.lost ? ` style="--c:${(LOST_GROUP[r.lost.grp] || LOST_GROUP.other).color}"` : ''}></i>'''),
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
    # 写真（年代）を切り替えたら、年代の絞り込みをやり直す
    t = replace_once(t, "      updateUpscaleNotice();\n\n      // 古地図で中心座標",
                     "      updateUpscaleNotice();\n      renderLost();\n\n      // 古地図で中心座標", "selectItem hook")
    t = replace_once(t, "    function clearOverlay() {\n",
                     "    function clearOverlay() {\n      setTimeout(renderLost, 0); // 古地図・地形へ切り替えたとき（年代の絞り込みが外れる）\n", "clearOverlay hook")
    for old, new in SEARCH_PLACEHOLDER + SEARCH_JS:
        t = replace_once(t, old, new, old.strip()[:40])
    if args.target == "test":
        for old, new in HEAD_TEST:
            t = replace_once(t, old, new, old.strip()[:40])

    out.write_text(t, encoding="utf-8")
    print(f"書き出し: {out}")


if __name__ == "__main__":
    main()
