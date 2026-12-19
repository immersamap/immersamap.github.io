// 日本の歴史地図（試作）。設計: docs/design/history_map.md
// データは points.js（tools/build_history_points.py で作る）。地図（Leaflet・国土地理院の絵）が読めなくても一覧と説明は使える。
(function () {
  'use strict';
  const DATA = window.HISTORY;
  const $ = (id) => document.getElementById(id);
  if (!DATA || !Array.isArray(DATA.points) || !DATA.points.length) {
    $('mapmsg').textContent = '出来事のデータを読み込めませんでした。ページを読み込み直してください。';
    $('mapmsg').hidden = false;
    return;
  }

  const ERAS = DATA.eras;
  const ERA = Object.fromEntries(ERAS.map((e) => [e.id, e]));
  const POINTS = DATA.points.slice().sort((a, b) => a.year - b.year || a.id.localeCompare(b.id));
  const BY_ID = Object.fromEntries(POINTS.map((p) => [p.id, p]));
  const state = { era: 'all', q: '', sel: null };
  let visible = POINTS;

  function yearText(p) {
    const y = p.year < 0 ? '前' + (-p.year) + '年' : p.year + '年';
    return p.approx ? y + 'ごろ' : y;
  }
  function norm(s) { return s.normalize('NFKC').toLowerCase(); }
  function wikiUrl(t) { return 'https://ja.wikipedia.org/wiki/' + encodeURIComponent(t.replace(/ /g, '_')); }
  function esc(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  // ---- 地図 ----
  let map = null;
  const markers = {};
  function mapMessage(text) { $('mapmsg').textContent = text; $('mapmsg').hidden = !text; }
  if (window.L) {
    map = L.map('map', { zoomControl: true, minZoom: 4, maxZoom: 17, worldCopyJump: false })
      .setView([36.2, 137.5], 5);
    const tiles = L.tileLayer('https://cyberjapandata.gsi.go.jp/xyz/pale/{z}/{x}/{y}.png', {
      maxNativeZoom: 18, maxZoom: 17,
      attribution: '<a href="https://maps.gsi.go.jp/development/ichiran.html" target="_blank" rel="noopener">国土地理院</a>',
    }).addTo(map);
    // 背景の地図が1枚も来ないときだけ知らせる（点と一覧は使える）
    let loaded = 0, failed = 0;
    tiles.on('tileload', () => { loaded++; if (!$('mapmsg').dataset.keep) mapMessage(''); });
    tiles.on('tileerror', () => {
      failed++;
      if (!loaded && failed >= 6) mapMessage('背景の地図を読み込めません。点と一覧はそのまま使えます。');
    });
    POINTS.forEach((p) => {
      const m = L.circleMarker([p.lat, p.lng], style(p, false));
      m.bindTooltip(esc(p.title), { className: 'hist-tip', direction: 'top', offset: [0, -6] });
      m.on('click', () => select(p.id, { from: 'map' }));
      markers[p.id] = m;
    });
  } else {
    $('mapmsg').dataset.keep = '1';
    mapMessage('地図を読み込めませんでした（通信を確かめてください）。一覧と説明は使えます。');
  }

  function style(p, on) {
    const c = ERA[p.era].color;
    return on
      ? { radius: 11, color: '#26221d', weight: 3, fillColor: c, fillOpacity: 1 }
      : { radius: 7, color: '#fff', weight: 1.5, fillColor: c, fillOpacity: 0.9 };
  }

  // ---- 時代のボタン ----
  function eraButton(id, name, color) {
    const b = document.createElement('button');
    b.type = 'button';
    b.dataset.era = id;
    b.setAttribute('aria-pressed', String(state.era === id));
    if (color) {
      const sw = document.createElement('span');
      sw.className = 'sw';
      sw.style.background = color;
      b.appendChild(sw);
    }
    b.appendChild(document.createTextNode(name));
    b.addEventListener('click', () => setEra(id));
    return b;
  }
  const used = new Set(POINTS.map((p) => p.era));
  $('eras').appendChild(eraButton('all', 'すべて', null));
  ERAS.filter((e) => used.has(e.id)).forEach((e) => $('eras').appendChild(eraButton(e.id, e.name, e.color)));
  $('total').textContent = POINTS.length;

  function setEra(id) {
    state.era = ERA[id] ? id : 'all';
    document.querySelectorAll('#eras button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.era === state.era)));
    apply(true);
  }

  // ---- 絞り込み ----
  let qTimer = 0;
  $('q').addEventListener('input', () => {
    clearTimeout(qTimer);
    qTimer = setTimeout(() => { state.q = $('q').value.trim(); apply(true); }, 150);
  });

  function matches(p) {
    if (state.era !== 'all' && p.era !== state.era) return false;
    if (!state.q) return true;
    const hay = norm([p.title, p.place, p.desc, ERA[p.era].name, yearText(p)].join(' '));
    return norm(state.q).split(/\s+/).every((w) => hay.includes(w));
  }

  function apply(fit) {
    visible = POINTS.filter(matches);
    renderList();
    if (map) {
      POINTS.forEach((p) => {
        const m = markers[p.id];
        const show = visible.includes(p);
        if (show && !map.hasLayer(m)) m.addTo(map);
        if (!show && map.hasLayer(m)) m.remove();
      });
      if (fit && visible.length) {
        const b = L.latLngBounds(visible.map((p) => [p.lat, p.lng]));
        map.fitBounds(b, { padding: [30, 30], maxZoom: visible.length === 1 ? 12 : 9 });
      }
    }
    $('count').textContent = visible.length + ' 件';
    $('empty').hidden = visible.length > 0;
    if (state.sel && !visible.some((p) => p.id === state.sel)) select(null);
    else updateStep();
  }

  function renderList() {
    const ol = $('list');
    ol.textContent = '';
    visible.forEach((p) => {
      const li = document.createElement('li');
      const b = document.createElement('button');
      b.type = 'button';
      b.dataset.id = p.id;
      b.setAttribute('aria-current', String(p.id === state.sel));
      b.innerHTML = '<span class="dot" style="background:' + ERA[p.era].color + '"></span>'
        + '<span class="yr">' + esc(yearText(p)) + '</span>'
        + '<span class="t">' + esc(p.title) + '</span>'
        + '<span class="pl">' + esc(p.place) + '</span>';
      b.addEventListener('click', () => select(p.id, { from: 'list' }));
      li.appendChild(b);
      ol.appendChild(li);
    });
  }

  // ---- 選ぶ ----
  function select(id, opt) {
    opt = opt || {};
    const prev = state.sel;
    if (prev && markers[prev]) markers[prev].setStyle(style(BY_ID[prev], false));
    state.sel = id && BY_ID[id] ? id : null;
    document.querySelectorAll('#list button').forEach((b) => b.setAttribute('aria-current', String(b.dataset.id === state.sel)));
    const p = state.sel ? BY_ID[state.sel] : null;
    $('detail').hidden = !p;
    if (!p) {
      history.replaceState(null, '', location.pathname + location.search);
      return;
    }
    const era = ERA[p.era];
    $('detail').style.setProperty('--c', era.color);
    $('d-era').textContent = era.name;
    $('d-year').textContent = yearText(p);
    $('d-title').textContent = p.title;
    $('d-place').textContent = p.place;
    $('d-desc').textContent = p.desc;
    $('d-wiki').href = wikiUrl(p.wiki);
    updateStep();
    if (map) {
      const m = markers[p.id];
      m.setStyle(style(p, true)).bringToFront();
      // 開いたとき（#p=…）は動かさずに置く。flyTo の duration 0 は拡大の途中で止まる（2026-12-19）
      const z = Math.max(map.getZoom(), 9);
      if (opt.instant) map.setView([p.lat, p.lng], z, { animate: false });
      else if (opt.from !== 'map') map.flyTo([p.lat, p.lng], z, { duration: 0.8 });
    }
    history.replaceState(null, '', '#p=' + p.id);
    const btn = document.querySelector('#list button[data-id="' + p.id + '"]');
    // 開いたとき（#p=…）は一覧を動かさない（上の時代のボタンが隠れる）。
    // 選んだら説明が見えるようにする（広い画面は説明が上に貼り付く。スマホは説明まで送る）
    if (!opt.instant) {
      if (btn && opt.from !== 'list') btn.scrollIntoView({ block: 'nearest' });
      $('detail').scrollIntoView({ block: 'nearest' });
    }
  }

  function updateStep() {
    const i = visible.findIndex((p) => p.id === state.sel);
    $('prev').disabled = i <= 0;
    $('next').disabled = i < 0 || i >= visible.length - 1;
  }
  function step(d) {
    const i = visible.findIndex((p) => p.id === state.sel);
    const n = visible[i + d];
    if (n) select(n.id, { from: 'step' });
  }
  $('prev').addEventListener('click', () => step(-1));
  $('next').addEventListener('click', () => step(1));

  // ---- 始め ----
  const m = /^#p=([\w-]+)$/.exec(location.hash);
  const first = m && BY_ID[m[1]] ? m[1] : null;
  apply(!first);  // 共有された出来事が無ければ、全部の点が入るように合わせる
  if (first) select(first, { instant: true });
  window.HISTORY_MAP = { state, select, setEra, map };  // テスト用
})();
