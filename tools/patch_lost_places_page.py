#!/usr/bin/env python3
"""map/index.html から確認用ページ map/lost-places-test.html を作る（今はない場所の機能を足す）。

2026-12-07 に --target main で本番の map/index.html に入れ、確認用ページは消した。
もう入っているので、このスクリプトは流し直せない（記録として残す）。これからの直しは map/index.html を直接直す。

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
    /* 地図の右上：今はない場所のスイッチ（ひと押しで全部を出す・隠す）と、種類を選ぶパネル */
    .lost-wrap { position: absolute; top: 16px; right: 16px; z-index: 450; }
    .lost-chip {
      display: flex; align-items: stretch; background: #fff; border-radius: 20px; box-shadow: var(--shadow);
      font-size: 13px; overflow: hidden;
    }
    .lost-chip button {
      border: none; background: none; cursor: pointer; color: var(--text); font: inherit;
      display: flex; align-items: center; gap: 6px;
    }
    .lost-switch { padding: 0 6px 0 10px; }
    .lost-switch-track {
      width: 30px; height: 18px; border-radius: 9px; background: #cbd5e1; position: relative; transition: background .15s;
    }
    .lost-switch-track::after {
      content: ''; position: absolute; top: 2px; left: 2px; width: 14px; height: 14px; border-radius: 50%;
      background: #fff; box-shadow: 0 1px 2px rgba(0,0,0,.3); transition: left .15s;
    }
    .lost-switch[aria-checked="true"] .lost-switch-track { background: #c2410c; }
    .lost-switch[aria-checked="true"] .lost-switch-track::after { left: 14px; }
    #lost-toggle { padding: 8px 12px 8px 4px; font-weight: 500; }
    #lost-toggle .ti-chevron-down { font-size: 14px; color: var(--text-faint); transition: transform .15s; }
    #lost-toggle[aria-expanded="true"] .ti-chevron-down { transform: rotate(180deg); }
    #lost-toggle:disabled { color: var(--text-faint); cursor: default; }
    .lost-panel {
      position: absolute; right: 0; top: 44px; width: 260px;
      max-height: calc(100vh - 200px); overflow-y: auto;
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
    .search-result-name b { font-weight: 700; color: #c2410c; }
    .search-credit { font-size: 10px; color: var(--text-faint); padding: 4px 12px 6px; text-align: right; }
    .search-result i.lost { color: var(--c, #c2410c); }
    @media (max-width: 768px) {
      .lost-wrap { top: 12px; right: 8px; }
      .lost-chip { font-size: 12px; }
      .lost-chip-label { display: none; } /* 「いま見ているもの」のカードに重ならないよう、スイッチとアイコンだけにする */
      #lost-toggle { padding: 7px 10px 7px 2px; }
      .lost-panel { right: 0; width: 276px; max-height: calc(100vh - 260px); padding: 10px 12px; font-size: 12px; }
      .lost-panel label { padding: 2px 0; }
      .lost-panel .lost-note { display: none; } /* 狭い画面では説明文を省く（説明はアイコンを押すと出る） */
    }
  </style>'''

BUTTON_HTML = '''    <div class="lost-wrap">
          <div class="lost-chip">
            <button type="button" class="lost-switch" id="lost-master" role="switch" aria-checked="true" aria-label="今はない場所を地図に出す" title="今はない場所を地図に出す／隠す"><span class="lost-switch-track"></span></button>
            <button type="button" id="lost-toggle" aria-expanded="false" aria-controls="lost-panel" title="今はない場所：出す種類を選ぶ" aria-label="今はない場所：出す種類を選ぶ"><i class="ti ti-history"></i><span class="lost-chip-label">今はない場所</span><i class="ti ti-chevron-down"></i></button>
          </div>
          <div class="lost-panel" id="lost-panel" hidden>
            <div class="lost-panel-title"><i class="ti ti-history"></i>出す種類を選ぶ</div>
            <div class="lost-panel-bulk">
              <button type="button" id="lost-all">すべて表示</button>
              <button type="button" id="lost-none">すべて隠す</button>
            </div>
            <div id="lost-groups"></div>
            <div class="lost-panel-sep"></div>
            <label><input type="checkbox" id="lost-era-filter" checked>見ている写真の年代にあったものだけ</label>
            <div class="lost-era-note" id="lost-era-note"></div>
            <div class="lost-note">左のスイッチで、ぜんぶ出す・隠すを切り替えられます。アイコンを押すと、あった年と、その頃の空中写真に切り替えるボタンが出ます。出典：Wikidata・Wikipedia（位置と年は目安）</div>
          </div>
        </div>

    <div class="right-stack">'''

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
      ready: false, items: [], byQid: new Map(), on: {}, eraFilter: true, master: true,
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
      if (!lost.master) return false;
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

    function setLostMaster(on) {
      lost.master = on;
      const sw = $('lost-master');
      if (sw) sw.setAttribute('aria-checked', on ? 'true' : 'false');
    }

    function openLostPlace(p) {
      // スイッチを切っていても、種類を隠していても、年代で外れていても、検索で選んだものは見せる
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
        const sw = $('lost-master');
        if (sw) { sw.disabled = true; sw.setAttribute('aria-checked', 'false'); }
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
        lab.querySelector('input').addEventListener('change', (e) => {
          lost.on[g.key] = e.target.checked;
          if (e.target.checked) setLostMaster(true); // 種類を選んだら、スイッチが切れていても出す
          renderLost();
        });
        box.appendChild(lab);
      });
      $('lost-master').addEventListener('click', () => { setLostMaster(!lost.master); renderLost(); });
      $('lost-all').addEventListener('click', () => { LOST_GROUPS.forEach(g => setLostGroup(g.key, true)); setLostMaster(true); renderLost(); });
      $('lost-none').addEventListener('click', () => { LOST_GROUPS.forEach(g => setLostGroup(g.key, false)); renderLost(); });
      $('lost-era-filter').addEventListener('change', (e) => { lost.eraFilter = e.target.checked; renderLost(); });

      lost.renderer = L.canvas({ padding: 0.3 });
      lost.layer = L.layerGroup().addTo(map);
      lost.ready = true;
      map.on('moveend', renderLost);
      renderLost();

      // 自動テスト用に状態を読めるようにする（変更はできない）
      window.__lost = () => ({
        total: lost.items.length, on: Object.assign({}, lost.on), eraFilter: lost.eraFilter, master: lost.master,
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
    ('''        <div class="search-result" role="option">
          <i class="ti ti-map-pin"></i>''',
     '''        <div class="search-result" role="option">
          <i class="ti ${r.lost ? (LOST_GROUP[r.lost.grp] || LOST_GROUP.other).icon + ' lost' : 'ti-map-pin'}"${r.lost ? ` style="--c:${(LOST_GROUP[r.lost.grp] || LOST_GROUP.other).color}"` : ''}></i>'''),
    ('''<div class="search-result-name">${escapeHtml(r.name)}</div>''',
     '''<div class="search-result-name">${highlightMatch(r.name, search.q)}</div>'''),
    ('''        el.innerHTML = '<div class="search-empty">該当する場所が見つかりませんでした</div>';''',
     '''        el.innerHTML = search.explicit
          ? '<div class="search-empty">該当する場所が見つかりませんでした</div>'
          : '<div class="search-empty">候補がありません。Enter で詳しく探します</div>';'''),
    ('''      `).join('');

      // 行ごとにイベントを付与''',
     '''      `).join('') + (items.some(r => r.photon)
        ? '<div class="search-credit">候補の一部：Photon（© OpenStreetMap）</div>' : '');

      // 行ごとにイベントを付与'''),
    ('''      if (e.key === 'Escape') { hideResults(); search.input.blur(); return; }''',
     '''      if (e.isComposing || e.keyCode === 229) return; // 日本語の変換中の Enter・矢印は変換のためのもの
      if (e.key === 'Escape') { hideResults(); search.input.blur(); return; }'''),
    ('''          // まだ未検索ならすぐ検索
          clearTimeout(search.timer);
          runSearch(search.input.value.trim());''',
     '''          // 候補が無ければ、OSM（Nominatim）まで使って詳しく探す
          clearTimeout(search.timer);
          runSearch(search.input.value.trim(), true);'''),
    # 打ち直したら前の問い合わせをすぐ取り消す（遅れて届いた前の言葉の候補が出ないように。2026-12-07）
    ('''      clearTimeout(search.timer);
      if (q.length === 0) { hideResults(); removeSearchMarker(); return; }''',
     '''      clearTimeout(search.timer);
      if (search.ctrl) { search.ctrl.abort(); search.ctrl = null; }
      if (q.length === 0) { hideResults(); removeSearchMarker(); return; }'''),
    ('''      search.timer = setTimeout(() => runSearch(q), 300);''',
     '''      search.timer = setTimeout(() => runSearch(q), SUGGEST_DELAY_MS);'''),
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

# 検索：打つたびに候補を出す（2026-12-07 オーナー要望「西武 → 西武園ゆうえんち・西武園ゴルフ場」）
RUN_SEARCH = r"""    // ============ 検索の候補 ============
    // 打つたびに（250ms 止まったら）候補を出す。出どころと順番：
    //   今はない場所（手元）＋ Photon（OSM の施設名。前方一致に強く、候補を出す用途で使ってよい）＋ 国土地理院（住所）
    //   → 名前の合い方（同じ・前から・途中）と種類で並べ替える
    // Nominatim は利用規約で「打つたびの候補」が禁止なので、Enter を押しても候補が無いときだけ使う
    const SUGGEST_DELAY_MS = 250;
    const SUGGEST_TIMEOUT_MS = 5000;
    const SUGGEST_LIMIT = 10;
    const JP_BBOX = '122,20,154,46';
    const PHOTON_SKIP = new Set(['bus_stop', 'stop', 'platform', 'stop_position', 'construction', 'tram_stop',
      'halt', 'subway_entrance', 'entrance', 'yes', 'parking', 'parking_entrance', 'atm', 'vending_machine']);
    const PHOTON_LABEL = {
      theme_park: '遊園地', golf_course: 'ゴルフ場', stadium: '競技場', station: '駅', zoo: '動物園', aquarium: '水族館',
      museum: '博物館', gallery: '美術館', park: '公園', garden: '庭園', attraction: '名所', viewpoint: '展望地',
      castle: '城', ruins: '史跡', memorial: '記念碑', monument: '記念碑', place_of_worship: '寺社', shrine: '神社',
      temple: '寺', hotel: 'ホテル', university: '大学', college: '学校', school: '学校', hospital: '病院',
      department_store: '百貨店', mall: '商業施設', aerodrome: '空港', airport: '空港', peak: '山', volcano: '山',
      city: '市', town: '町', village: '村', suburb: '地区', quarter: '地区', neighbourhood: '地区', island: '島',
      river: '川', lake: '湖', bay: '湾', beach: '浜', bridge: '橋', tower: 'タワー', sports_centre: 'スポーツ施設',
      racetrack: 'サーキット', track: '競技場', water_park: 'プール', marina: 'マリーナ', library: '図書館',
      theatre: '劇場', cinema: '映画館', townhall: '役所', ferry_terminal: '港',
    };
    // 種類の順：遊園地・名所・公園など（1）→ 駅・地名・大きな施設（2）→ 店・銀行など（3）
    const PHOTON_LEISURE = new Set(['tourism', 'historic', 'leisure', 'aeroway']);
    const PHOTON_MAJOR = new Set(['place', 'natural', 'boundary']);
    const PHOTON_MAJOR_VALUE = new Set(['station', 'university', 'hospital', 'place_of_worship', 'department_store',
      'mall', 'theatre', 'cinema', 'townhall', 'bridge', 'tower', 'library', 'ferry_terminal']);

    function matchRank(name, k) {
      const n = normalizeForSearch(name);
      if (!k) return 3;
      if (n === k) return 0;
      if (n.startsWith(k)) return 1;
      if (n.includes(k)) return 2;
      return 3;
    }

    function highlightMatch(name, q) {
      const k = normalizeForSearch(q || '');
      const s = String(name || '');
      if (!k) return escapeHtml(s);
      // 正規化で文字数が変わらない範囲で、元の文字列のどこが合ったかを探す
      for (let i = 0; i < s.length; i++) {
        for (let j = i + 1; j <= s.length; j++) {
          const nk = normalizeForSearch(s.slice(i, j));
          if (nk === k) return escapeHtml(s.slice(0, i)) + '<b>' + escapeHtml(s.slice(i, j)) + '</b>' + escapeHtml(s.slice(j));
          if (nk.length > k.length || !k.startsWith(nk)) break;
        }
      }
      return escapeHtml(s);
    }

    async function fetchJson(url, signal) {
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), SUGGEST_TIMEOUT_MS);
      const stop = () => ctrl.abort();
      signal.addEventListener('abort', stop);
      try {
        const res = await fetch(url, { signal: ctrl.signal });
        if (!res.ok) throw new Error('HTTP ' + res.status);
        return await res.json();
      } finally {
        clearTimeout(timer);
        signal.removeEventListener('abort', stop);
      }
    }

    async function photonSuggest(q, signal) {
      const c = map.getCenter();
      const url = 'https://photon.komoot.io/api/?limit=25&bbox=' + JP_BBOX
        + '&lat=' + c.lat.toFixed(4) + '&lon=' + c.lng.toFixed(4) + '&q=' + encodeURIComponent(q);
      const data = await fetchJson(url, signal);
      const out = [];
      for (const f of (data && Array.isArray(data.features) ? data.features : [])) {
        const pr = f.properties || {};
        const co = f.geometry && f.geometry.coordinates;
        if (!pr.name || !Array.isArray(co) || PHOTON_SKIP.has(pr.osm_value)) continue;
        const where = pr.city || pr.county || pr.state || '';
        out.push({
          name: pr.name,
          meta: [PHOTON_LABEL[pr.osm_value] || '', where].filter(Boolean).join('・'),
          lat: co[1], lng: co[0], source: 'OSM', photon: true, kindLabel: PHOTON_LABEL[pr.osm_value] || '',
          tier: PHOTON_LEISURE.has(pr.osm_key) ? 1
            : (PHOTON_MAJOR.has(pr.osm_key) || PHOTON_MAJOR_VALUE.has(pr.osm_value)) ? 2 : 3,
        });
      }
      return out;
    }

    async function gsiSearch(q, signal) {
      const data = await fetchJson('https://msearch.gsi.go.jp/address-search/AddressSearch?q=' + encodeURIComponent(q), signal);
      return (Array.isArray(data) ? data : []).slice(0, 30).map(d => ({
        name: d.properties?.title || q, meta: '地名・住所',
        lat: d.geometry?.coordinates?.[1], lng: d.geometry?.coordinates?.[0], source: '国土地理院',
      })).filter(r => r.lat != null && r.lng != null);
    }

    async function nominatimSearch(q, signal) {
      const data = await fetchJson('https://nominatim.openstreetmap.org/search?format=json&limit=6&accept-language=ja&q='
        + encodeURIComponent(q), signal);
      return (Array.isArray(data) ? data : []).map(d => {
        const parts = (d.display_name || '').split(',').map(s => s.trim());
        return { name: parts[0] || d.display_name || q, meta: parts.slice(1, 3).join(', '),
          lat: parseFloat(d.lat), lng: parseFloat(d.lon), source: 'OSM' };
      }).filter(r => !isNaN(r.lat) && !isNaN(r.lng));
    }

    // 住所の数字（1-9-1・1丁目・２番）より前の部分。2文字に満たなければそのまま返す
    function addressHead(k) {
      const head = k.replace(/(\d|[一二三四五六七八九十]+丁目).*$/, '');
      return head.length >= 2 ? head : k;
    }

    // 並べ替え：名前の合い方（同じ → 前から → 途中）→ 種類 → 出どころの順
    //   種類：今はない施設・遊園地や名所（1）→ 駅・地名・住所・大きな施設（2）→ 店・銀行など（3）→ 今はない駅（4）
    function rankSuggestions(q, lists) {
      const k = normalizeForSearch(q);
      const kind = r => r.lost ? (r.lost.cat === 'station' ? 4 : 1) : r.photon ? r.tier : 2;
      const all = [];
      lists.forEach((list, li) => list.forEach((r, i) => {
        // 国土地理院の住所は番地を「一丁目９番」に書き換えて返すので、数字より前（「千代田区丸の内」）で合わせる
        const m = r.source === '国土地理院' ? matchRank(r.name, addressHead(k)) : matchRank(r.name, k);
        if (r.source === '国土地理院' && m === 3) return; // 「西武」で「〜市西」が出るのを防ぐ
        all.push({ r, key: m * 10 + kind(r), li, i });
      }));
      all.sort((a, b) => a.key - b.key || a.li - b.li || a.i - b.i);
      // 同じ名前・同じ種類は1つにまとめる（支店・駅の出入口などが並ぶのを防ぐ）。
      // 名前が同じでも種類が違えば残す（岡山の「後楽園」（公園）と東京の「後楽園」（駅））
      const sameKind = (a, b) => !!a.lost === !!b.lost && a.source === b.source && (a.kindLabel || '') === (b.kindLabel || '');
      const out = [];
      for (const { r } of all) {
        if (out.some(o => o.name === r.name && sameKind(o, r))) continue;
        out.push(r);
        if (out.length >= SUGGEST_LIMIT) break;
      }
      return out;
    }

    // explicit：Enter で探したとき（候補が無ければ Nominatim まで使い、つながらなければエラーを出す）
    async function runSearch(q, explicit = false) {
      if (search.ctrl) search.ctrl.abort();
      search.ctrl = new AbortController();
      const signal = search.ctrl.signal;
      search.q = q;
      search.explicit = explicit;
      search.cache = search.cache || new Map();

      // 今はない場所は手元のデータなので、すぐ出す
      const lostHits = searchLostPlaces(q, 6);
      const cached = search.cache.get(q);
      if (cached) renderSearchResults(rankSuggestions(q, [lostHits, cached.photon, cached.gsi]), null);
      else if (lostHits.length > 0) renderSearchResults(rankSuggestions(q, [lostHits]), null);
      else showLoading();

      let photon = [], gsi = [], failed = 0;
      if (cached) {
        ({ photon, gsi } = cached);
      } else {
        const [a, b] = await Promise.allSettled([photonSuggest(q, signal), gsiSearch(q, signal)]);
        if (signal.aborted) return;
        if (a.status === 'fulfilled') photon = a.value; else { failed++; console.warn('Photon:', a.reason); }
        if (b.status === 'fulfilled') gsi = b.value; else { failed++; console.warn('国土地理院:', b.reason); }
        if (failed === 0) {
          search.cache.set(q, { photon, gsi });
          if (search.cache.size > 100) search.cache.delete(search.cache.keys().next().value);
        }
      }
      let items = rankSuggestions(q, [lostHits, photon, gsi]);

      let errorMsg = null;
      if (items.length === 0 && explicit) {
        try {
          items = await nominatimSearch(q, signal);
        } catch (e) {
          if (signal.aborted) return;
          console.warn('Nominatim:', e);
          errorMsg = '検索サーバーに接続できませんでした';
        }
      } else if (items.length === 0 && failed === 2) {
        errorMsg = '検索サーバーに接続できませんでした';
      }
      if (signal.aborted) return;
      renderSearchResults(items, items.length > 0 ? null : errorMsg);
    }

"""


# 「このサイトについて」の説明と出典（2026-12-07 本番に入れるとき）
INFO_HTML = [
    ('          <p>画面上部の検索ボックスから地名や住所、施設名で場所に飛べます。国土地理院とOpenStreetMapの両方を検索します。',
     '          <p>画面上部の検索ボックスから地名や住所、施設名で場所に飛べます。2文字以上打つと候補が出ます（国土地理院・Photon と、今はない場所から）。候補が無いときは Enter で OpenStreetMap（Nominatim）も探します。'),
    ('          <h3>サイドバーの折りたたみ（PC）</h3>',
     '          <h3>今はない場所</h3>\n'
     '          <p>閉園した遊園地・取り壊された球場・廃止された駅など、今はない場所を地図にアイコンで出します。右上のスイッチでまとめて出す・隠す、「今はない場所 <i class="ti ti-chevron-down" aria-hidden="true"></i>」で種類を選べます。アイコンを押すと、あった年と、その頃の空中写真に切り替えるボタンが出ます。年は Wikipedia・Wikidata から集めたもので、分からないものは「？」と出します。</p>\n\n'
     '          <h3>サイドバーの折りたたみ（PC）</h3>'),
    ('              <strong>国土地理院</strong> 住所検索API、<strong>Nominatim</strong>（OpenStreetMap）\n            </div>\n          </div>\n',
     '              <strong>国土地理院</strong> 住所検索API、<strong>Photon</strong>（komoot・OpenStreetMap のデータ）、<strong>Nominatim</strong>（OpenStreetMap）\n            </div>\n          </div>\n\n'
     '          <div class="credit-row">\n'
     '            <div class="credit-label">今はない場所</div>\n'
     '            <div class="credit-value">\n'
     '              <strong>Wikidata</strong>（CC0）、<strong>Wikipedia</strong> 日本語版（CC BY-SA 4.0）から、場所・あった年を集めています<br>\n'
     '              <a href="https://www.wikidata.org/" target="_blank" rel="noopener">Wikidata</a>・<a href="https://ja.wikipedia.org/" target="_blank" rel="noopener">Wikipedia</a>\n'
     '            </div>\n'
     '          </div>\n'),
    ('            <li>地名・住所による場所検索</li>\n',
     '            <li>地名・住所による場所検索</li>\n            <li>閉園・廃止された「今はない場所」の表示</li>\n'),
]


def replace_function(text, start, end_marker, new, label):
    """start から end_marker の直前までを new に置き換える（どちらも1回だけあること）"""
    if text.count(start) != 1 or text.count(end_marker) != 1:
        sys.exit(f"置き換え先が1つでない: {label}")
    a = text.index(start)
    b = text.index(end_marker)
    if b < a:
        sys.exit(f"置き換え先の順番がおかしい: {label}")
    return text[:a] + new + text[b:]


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
    t = replace_once(t, '    <div class="right-stack">', BUTTON_HTML, "button")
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
    t = replace_function(t, "    async function runSearch(q) {", "    function renderSearchResults(items, errorMsg) {",
                         RUN_SEARCH, "runSearch")
    for old, new in SEARCH_PLACEHOLDER + SEARCH_JS + INFO_HTML:
        t = replace_once(t, old, new, old.strip()[:40])
    if args.target == "test":
        for old, new in HEAD_TEST:
            t = replace_once(t, old, new, old.strip()[:40])

    out.write_text(t, encoding="utf-8")
    print(f"書き出し: {out}")


if __name__ == "__main__":
    main()
