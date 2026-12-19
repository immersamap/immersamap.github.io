// 日本の歴史地図（試作）の地図。設計: docs/design/history_map.md
// データは ../points.js（tools/build_history_points.py で作る）。地図（Leaflet・国土地理院の絵）が読めなくても一覧と説明は使える。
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
  const CATS = DATA.cats || [];
  const ERA = Object.fromEntries(ERAS.map((e) => [e.id, e]));
  const CAT = Object.fromEntries(CATS.map((c) => [c.id, c]));
  const POINTS = DATA.points.slice().sort((a, b) => a.year - b.year || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));  // 作る道具（Python）と同じ並び
  const BY_ID = Object.fromEntries(POINTS.map((p) => [p.id, p]));
  const JAPAN = { s: 20, n: 46, w: 122, e: 154 };
  const LOC_ZOOM = 10;
  // 種類は複数選べる（最初は全部）。時代は1つ（'all' か時代の id）
  const state = { era: 'all', cats: new Set(CATS.map((c) => c.id)), q: '', sel: null, here: null, moved: false };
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
  function catNames(p) { return (p.cats || []).map((c) => (CAT[c] ? CAT[c].name : c)); }
  function km(a, b) {
    const r = 6371, rad = Math.PI / 180;
    const dp = (b.lat - a.lat) * rad, dl = (b.lng - a.lng) * rad;
    const h = Math.sin(dp / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dl / 2) ** 2;
    return 2 * r * Math.asin(Math.sqrt(h));
  }
  function inJapan(c) { return c.lat >= JAPAN.s && c.lat <= JAPAN.n && c.lng >= JAPAN.w && c.lng <= JAPAN.e; }

  // ---- アドレスの絞り込み（トップページから ?cat=castle,battle / ?era=edo で来る）----
  const params = new URLSearchParams(location.search);
  const qCats = (params.get('cat') || '').split(',').filter((c) => CAT[c]);
  if (qCats.length) state.cats = new Set(qCats);
  if (ERA[params.get('era')]) state.era = params.get('era');

  // ---- 地図 ----
  let map = null, hereLayer = null;
  const markers = {};
  function mapMessage(text) { $('mapmsg').textContent = text; $('mapmsg').hidden = !text; }
  if (window.L) {
    map = L.map('map', { zoomControl: true, minZoom: 4, maxZoom: 17 }).setView([36.2, 137.5], 5);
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
    // 人が地図を動かしたら、あとから届いた現在地で勝手に動かさない
    // （Leaflet の zoomstart はプログラムで動かしたときも遅れて来るので、人の操作そのものを見る）
    ['pointerdown', 'wheel', 'keydown', 'touchstart'].forEach((t) =>
      map.getContainer().addEventListener(t, () => { state.moved = true; }, { passive: true }));
    // 現在地のボタン（拡大・縮小の下）
    const LocControl = L.Control.extend({
      options: { position: 'topleft' },
      onAdd() {
        const box = L.DomUtil.create('div', 'leaflet-bar');
        const b = L.DomUtil.create('a', 'loc-btn', box);
        b.id = 'locbtn';
        b.href = '#';
        b.setAttribute('role', 'button');
        b.setAttribute('aria-label', '現在地を表示');
        b.title = '現在地を表示';
        b.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><circle cx="12" cy="12" r="4" fill="currentColor"/><circle cx="12" cy="12" r="8" fill="none" stroke="currentColor" stroke-width="2"/><path d="M12 1v4M12 19v4M1 12h4M19 12h4" stroke="currentColor" stroke-width="2"/></svg>';
        L.DomEvent.disableClickPropagation(box);
        L.DomEvent.on(b, 'click', (ev) => { L.DomEvent.preventDefault(ev); locate(true); });
        return box;
      },
    });
    map.addControl(new LocControl());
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

  // ---- 現在地 ----
  let locTimer = 0;
  function locMessage(text) {
    clearTimeout(locTimer);
    $('locmsg').textContent = text;
    $('locmsg').hidden = !text;
    if (text) locTimer = setTimeout(() => { $('locmsg').hidden = true; }, 6000);
  }
  function locate(byButton) {
    if (!('geolocation' in navigator)) {
      if (byButton) locMessage('この端末・ブラウザでは現在地を使えません。');
      return;
    }
    if (byButton) locMessage('現在地を調べています…');
    const btn = $('locbtn');
    if (btn) btn.classList.add('busy');
    navigator.geolocation.getCurrentPosition((pos) => {
      if (btn) btn.classList.remove('busy');
      const c = { lat: pos.coords.latitude, lng: pos.coords.longitude, acc: pos.coords.accuracy };
      state.here = c;
      showHere(c);
      updateDist();
      if (!inJapan(c)) {
        locMessage('現在地は日本の外のため、地図は動かしません。');
        return;
      }
      if (byButton) locMessage('');
      // 開いたときは、共有された出来事が無く、まだ地図を動かしていないときだけ寄る
      if (map && (byButton || (!state.sel && !state.moved))) {
        map.setView([c.lat, c.lng], Math.max(byButton ? map.getZoom() : 0, LOC_ZOOM), { animate: byButton });
      }
    }, (err) => {
      if (btn) btn.classList.remove('busy');
      // 開いたときに断られたら黙る（毎回知らせると邪魔）。ボタンのときは理由を出す
      if (!byButton) return;
      if (err.code === 1) locMessage('現在地の利用が許可されていません。ブラウザの設定で、このサイトの位置情報を許可してください。');
      else if (err.code === 3) locMessage('現在地を調べるのに時間がかかりすぎました。もう一度押してください。');
      else locMessage('現在地が分かりませんでした。電波の良い所でもう一度押してください。');
    }, { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 });
  }
  function showHere(c) {
    if (!map) return;
    if (hereLayer) hereLayer.remove();
    hereLayer = L.layerGroup([
      L.circle([c.lat, c.lng], { radius: Math.min(c.acc || 0, 3000), color: '#1a73e8', weight: 1, fillColor: '#1a73e8', fillOpacity: 0.12, interactive: false }),
      L.circleMarker([c.lat, c.lng], { radius: 8, color: '#fff', weight: 3, fillColor: '#1a73e8', fillOpacity: 1, className: 'here-dot' })
        .bindTooltip('現在地', { permanent: true, direction: 'right', offset: [10, 0], className: 'here-tip' }),
    ]).addTo(map);
  }
  function updateDist() {
    const p = state.sel ? BY_ID[state.sel] : null;
    if (!p || !state.here) { $('d-dist').hidden = true; return; }
    const d = km(state.here, p);
    $('d-dist').textContent = '現在地から 約' + (d < 10 ? d.toFixed(1) : Math.round(d).toLocaleString('ja-JP')) + ' km';
    $('d-dist').hidden = false;
  }

  // ---- 種類・時代のボタン ----
  function chip(kind, id, name, color) {
    const b = document.createElement('button');
    b.type = 'button';
    b.dataset[kind] = id;
    if (color) {
      const sw = document.createElement('span');
      sw.className = 'sw';
      sw.style.background = color;
      b.appendChild(sw);
    }
    b.appendChild(document.createTextNode(name));
    return b;
  }
  const count = (fn) => POINTS.filter(fn).length;
  const allCats = chip('cat', 'all', 'すべて');
  allCats.addEventListener('click', () => { state.cats = new Set(CATS.map((c) => c.id)); syncChips(); apply(true); });
  $('cats').appendChild(allCats);
  CATS.forEach((c) => {
    const b = chip('cat', c.id, c.name + ' ' + count((p) => (p.cats || []).includes(c.id)));
    b.addEventListener('click', () => toggleCat(c.id));
    $('cats').appendChild(b);
  });
  const used = new Set(POINTS.map((p) => p.era));
  const allEras = chip('era', 'all', 'すべて');
  allEras.addEventListener('click', () => setEra('all'));
  $('eras').appendChild(allEras);
  ERAS.filter((e) => used.has(e.id)).forEach((e) => {
    const b = chip('era', e.id, e.name, e.color);
    b.addEventListener('click', () => setEra(e.id));
    $('eras').appendChild(b);
  });
  $('total').textContent = POINTS.length;

  function allCatsOn() { return CATS.every((c) => state.cats.has(c.id)); }
  // 全部が付いているときに1つ押すと、その種類だけにする（「城だけ見たい」が1回で済む）。
  // 絞っているときは足したり外したりする。全部外れたら全部に戻す
  function toggleCat(id) {
    if (allCatsOn()) state.cats = new Set([id]);
    else if (state.cats.has(id)) state.cats.delete(id);
    else state.cats.add(id);
    if (!state.cats.size) state.cats = new Set(CATS.map((c) => c.id));
    syncChips();
    apply(true);
  }
  function setEra(id) {
    state.era = ERA[id] ? id : 'all';
    syncChips();
    apply(true);
  }
  function syncChips() {
    const all = allCatsOn();
    document.querySelectorAll('#cats button').forEach((b) => {
      b.setAttribute('aria-pressed', String(b.dataset.cat === 'all' ? all : !all && state.cats.has(b.dataset.cat)));
    });
    document.querySelectorAll('#eras button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.era === state.era)));
    // 共有できるように、絞り込みをアドレスに残す（#p= はそのまま）
    const ps = new URLSearchParams();
    if (!all) ps.set('cat', [...state.cats].join(','));
    if (state.era !== 'all') ps.set('era', state.era);
    const qs = ps.toString();
    history.replaceState(null, '', location.pathname + (qs ? '?' + qs.replace(/%2C/g, ',') : '') + location.hash);
  }

  // ---- 言葉で探す ----
  let qTimer = 0;
  $('q').addEventListener('input', () => {
    clearTimeout(qTimer);
    qTimer = setTimeout(() => { state.q = $('q').value.trim(); apply(true); }, 150);
  });

  function matches(p) {
    if (state.era !== 'all' && p.era !== state.era) return false;
    if (!(p.cats || []).some((c) => state.cats.has(c))) return false;
    if (!state.q) return true;
    const hay = norm([p.title, p.place, p.desc, ERA[p.era].name, yearText(p), catNames(p).join(' ')].join(' '));
    return norm(state.q).split(/\s+/).every((w) => hay.includes(w));
  }

  function apply(fit, instant) {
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
        // 開いたときはアニメーション無し（動いている途中に届いた現在地への移動が、終わりに上書きされた。2026-12-19）
        map.fitBounds(b, { padding: [30, 30], maxZoom: visible.length === 1 ? 12 : 9, animate: !instant });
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
        + '<span class="pl">' + esc(p.place) + '　' + esc(catNames(p).join('・')) + '</span>';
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
    $('d-cats').textContent = catNames(p).join('・');
    $('d-title').textContent = p.title;
    $('d-place').textContent = p.place;
    $('d-desc').textContent = p.desc;
    $('d-wiki').href = wikiUrl(p.wiki);
    updateDist();
    updateStep();
    if (map) {
      const m = markers[p.id];
      m.setStyle(style(p, true)).bringToFront();
      // 開いたとき（#p=…）は動かさずに置く。flyTo の duration 0 は拡大の途中で止まる（2026-12-19）
      const z = Math.max(map.getZoom(), 9);
      if (opt.instant) map.setView([p.lat, p.lng], z, { animate: false });
      else if (opt.from !== 'map') map.flyTo([p.lat, p.lng], z, { duration: 0.8 });
    }
    history.replaceState(null, '', location.pathname + location.search + '#p=' + p.id);
    const btn = document.querySelector('#list button[data-id="' + p.id + '"]');
    // 開いたとき（#p=…）は一覧を動かさない（上のボタンが隠れる）。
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
  syncChips();
  const m = /^#p=([\w-]+)$/.exec(location.hash);
  const first = m && BY_ID[m[1]] ? m[1] : null;
  const narrowed = !allCatsOn() || state.era !== 'all';
  apply(!first, true);  // 共有された出来事が無ければ、見えている点が全部入るように合わせる
  if (first) select(first, { instant: true });
  // 現在地を出す（最初は全部の点、現在地が分かったら近くへ寄る。絞り込んで来たときは点に合わせたまま）
  if (narrowed) state.moved = true;
  locate(false);
  window.HISTORY_MAP = { state, select, setEra, toggleCat, locate, map };  // テスト用
})();
