// 日本の歴史地図（試作）の地図。設計: docs/design/history_map.md
// データ: ../points.js（出来事・史跡など）と ../castles.js（城・城跡。Wikidata・Wikipedia から集めたもの）。
// 地図（Leaflet・OpenStreetMap の絵）が読めなくても、一覧と説明は使える。
(function () {
  'use strict';
  const DATA = window.HISTORY;
  const $ = (id) => document.getElementById(id);
  if (!DATA || !Array.isArray(DATA.points) || !DATA.points.length) {
    $('mapmsg').textContent = '出来事のデータを読み込めませんでした。ページを読み込み直してください。';
    $('mapmsg').hidden = false;
    return;
  }

  // ---- データをまとめる ----
  const UNKNOWN = { id: 'unknown', name: '年代不明', start: null, end: null, color: '#8d8a84' };
  const ERAS = DATA.eras;
  const ERA = Object.fromEntries(ERAS.map((e) => [e.id, e]));
  ERA.unknown = UNKNOWN;
  const CATS = DATA.cats || [];
  const CAT = Object.fromEntries(CATS.map((c) => [c.id, c]));
  function eraOf(y) {
    if (y == null) return 'unknown';
    const e = ERAS.find((x) => y >= x.start && y < x.end) || ERAS.find((x) => y >= x.start && y <= x.end);
    return e ? e.id : 'unknown';
  }
  const castles = (Array.isArray(window.HISTORY_CASTLES) ? window.HISTORY_CASTLES : []).map((c) => ({
    id: c[0], year: c[1], approx: c[2], era: eraOf(c[1]), cats: ['castle'], title: c[3], place: c[4],
    lat: c[5], lng: c[6], wiki: c[7], desc: c[8], rank: c[9] || '',
  }));
  const byYear = (a, b) => (a.year == null) - (b.year == null) || (a.year - b.year) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
  const POINTS = DATA.points.concat(castles).sort(byYear);
  const BY_ID = Object.fromEntries(POINTS.map((p) => [p.id, p]));
  const JAPAN = { s: 20, n: 46, w: 122, e: 154 };
  const LOC_ZOOM = 10, PICK_ZOOM = 12, LIST_MAX = 150;

  // ---- 年表（つまみの位置 0〜1000 ⇔ 西暦）。昔ほど詰め、場所の多い時代を広くとる ----
  const KNOTS = [[-40000, 0], [-1000, 80], [250, 170], [710, 270], [1185, 400], [1573, 610], [1868, 830], [2030, 1000]];
  function yearAt(pos) {
    for (let i = 1; i < KNOTS.length; i++) {
      const [y0, p0] = KNOTS[i - 1], [y1, p1] = KNOTS[i];
      if (pos <= p1) {
        const y = y0 + (y1 - y0) * (pos - p0) / (p1 - p0);
        return y < -1000 ? Math.round(y / 1000) * 1000 : y < 0 ? Math.round(y / 100) * 100 : Math.round(y / 10) * 10;
      }
    }
    return KNOTS[KNOTS.length - 1][0];
  }
  function posAt(y) {
    for (let i = 1; i < KNOTS.length; i++) {
      const [y0, p0] = KNOTS[i - 1], [y1, p1] = KNOTS[i];
      if (y <= y1) return Math.max(0, Math.round(p0 + (p1 - p0) * (y - y0) / (y1 - y0)));
    }
    return 1000;
  }
  const fmtYear = (y) => (y < 0 ? '前' + (-y) + '年' : y + '年');

  // 種類は複数選べる（最初は全部）。年代は from〜to（つまみの位置。0 と 1000 なら全部＝年の分からない場所も出す）
  const state = { cats: new Set(CATS.map((c) => c.id)), from: 0, to: 1000, q: '', sel: null, here: null, moved: false };
  let visible = POINTS;
  const fullRange = () => state.from <= 0 && state.to >= 1000;

  function yearText(p) {
    if (p.year == null) return (p.cats || []).includes('castle') ? '築城年 不明' : '年不明';
    return fmtYear(p.year) + (p.approx ? 'ごろ' : '');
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

  // ---- アドレスの絞り込み（?cat=castle,battle&from=1500&to=1650。前の ?era=edo も受ける）----
  const params = new URLSearchParams(location.search);
  const qCats = (params.get('cat') || '').split(',').filter((c) => CAT[c]);
  if (qCats.length) state.cats = new Set(qCats);
  const pf = parseInt(params.get('from'), 10), pt = parseInt(params.get('to'), 10);
  if (Number.isFinite(pf)) state.from = posAt(pf);
  if (Number.isFinite(pt)) state.to = posAt(pt);
  if (ERA[params.get('era')] && params.get('era') !== 'unknown') {
    const e = ERA[params.get('era')];
    state.from = posAt(e.start); state.to = posAt(e.end);
  }
  if (state.from > state.to) [state.from, state.to] = [state.to, state.from];

  // ---- 地図 ----
  let map = null, cluster = null, hereLayer = null;
  const markers = {};
  function mapMessage(text) { $('mapmsg').textContent = text; $('mapmsg').hidden = !text; }
  if (window.L) {
    map = L.map('map', { zoomControl: true, minZoom: 4, maxZoom: 18 });
    map.fitBounds([[30.8, 129.2], [45.5, 145.8]], { animate: false });  // 日本の本土
    const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 18,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors',
    }).addTo(map);
    // 背景の地図が1枚も来ないときだけ知らせる（点と一覧は使える）
    let loaded = 0, failed = 0;
    tiles.on('tileload', () => { loaded++; if (!$('mapmsg').dataset.keep) mapMessage(''); });
    tiles.on('tileerror', () => {
      failed++;
      if (!loaded && failed >= 6) mapMessage('背景の地図を読み込めません。点と一覧はそのまま使えます。');
    });
    // 点が多いので、引いたときは近くの点を数字の丸にまとめる（寄ればばらける）
    cluster = L.markerClusterGroup ? L.markerClusterGroup({
      showCoverageOnHover: false, maxClusterRadius: 46, disableClusteringAtZoom: PICK_ZOOM, chunkedLoading: true,
      iconCreateFunction(c) {
        const n = c.getChildCount();
        const size = n < 10 ? 30 : n < 100 ? 36 : 44;
        return L.divIcon({ html: String(n), className: 'hist-cluster', iconSize: [size, size] });
      },
    }) : L.layerGroup();
    cluster.addTo(map);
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
    let listTimer = 0;
    map.on('moveend', () => { clearTimeout(listTimer); listTimer = setTimeout(renderList, 120); });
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
    const big = p.rank ? 1.5 : 0;  // 日本100名城・続日本100名城は少し大きく
    return on
      ? { radius: 11, color: '#0D1015', weight: 3, fillColor: c, fillOpacity: 1 }
      : { radius: 6.5 + big, color: '#fff', weight: 1.5, fillColor: c, fillOpacity: 0.92 };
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
      // 開いたときは、共有された場所が無く、まだ地図を動かしていないときだけ寄る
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

  // ---- 種類のボタン ----
  function chip(id, name, n) {
    const b = document.createElement('button');
    b.type = 'button';
    b.dataset.cat = id;
    b.appendChild(document.createTextNode(name));
    if (n != null) {
      const s = document.createElement('span');
      s.className = 'n';
      s.textContent = n.toLocaleString('ja-JP');
      b.appendChild(s);
    }
    return b;
  }
  const allCats = chip('all', 'すべて');
  allCats.addEventListener('click', () => { state.cats = new Set(CATS.map((c) => c.id)); syncControls(); apply(); });
  $('cats').appendChild(allCats);
  CATS.forEach((c) => {
    const b = chip(c.id, c.name, POINTS.filter((p) => (p.cats || []).includes(c.id)).length);
    b.addEventListener('click', () => toggleCat(c.id));
    $('cats').appendChild(b);
  });
  $('total').textContent = POINTS.length.toLocaleString('ja-JP');
  function allCatsOn() { return CATS.every((c) => state.cats.has(c.id)); }
  // 全部のときに1つ押すと、その種類だけにする。絞っているときは足したり外したりする。全部外れたら全部に戻す
  function toggleCat(id) {
    if (allCatsOn()) state.cats = new Set([id]);
    else if (state.cats.has(id)) state.cats.delete(id);
    else state.cats.add(id);
    if (!state.cats.size) state.cats = new Set(CATS.map((c) => c.id));
    syncControls();
    apply();
  }

  // ---- 年表 ----
  ERAS.filter((e) => posAt(e.end) > posAt(e.start)).forEach((e) => {
    const s = document.createElement('span');
    const a = posAt(Math.max(e.start, KNOTS[0][0])), b = Math.min(posAt(e.end), 1000);
    s.style.width = ((b - a) / 10) + '%';
    s.style.background = e.color;
    s.title = e.name;
    s.textContent = (b - a) >= 55 ? e.name : '';
    $('bands').appendChild(s);
  });
  function setRange(from, to) {  // つまみの位置
    state.from = Math.max(0, Math.min(from, to));
    state.to = Math.min(1000, Math.max(from, to));
    syncControls();
    apply();
  }
  let yrTimer = 0;
  ['yr-from', 'yr-to'].forEach((id) => $(id).addEventListener('input', () => {
    let f = +$('yr-from').value, t = +$('yr-to').value;
    if (f > t) { if (id === 'yr-from') t = f; else f = t; }  // つまみが入れ替わらないように押し出す
    state.from = f; state.to = t;
    syncControls();
    clearTimeout(yrTimer);
    yrTimer = setTimeout(apply, 80);
  }));

  function syncControls() {
    const all = allCatsOn();
    document.querySelectorAll('#cats button').forEach((b) => {
      b.setAttribute('aria-pressed', String(b.dataset.cat === 'all' ? all : !all && state.cats.has(b.dataset.cat)));
    });
    $('yr-from').value = state.from;
    $('yr-to').value = state.to;
    const yf = yearAt(state.from), yt = yearAt(state.to);
    $('yr-out').textContent = fullRange() ? 'すべて' : (state.from <= 0 ? '' : fmtYear(yf)) + ' 〜 ' + (state.to >= 1000 ? '' : fmtYear(yt));
    $('yr-from').setAttribute('aria-valuetext', state.from <= 0 ? 'いちばん古い時代から' : fmtYear(yf) + 'から');
    $('yr-to').setAttribute('aria-valuetext', state.to >= 1000 ? '今まで' : fmtYear(yt) + 'まで');
    // 共有できるように、絞り込みをアドレスに残す（#p= はそのまま）
    const ps = new URLSearchParams();
    if (!all) ps.set('cat', [...state.cats].join(','));
    if (state.from > 0) ps.set('from', yf);
    if (state.to < 1000) ps.set('to', yt);
    const qs = ps.toString().replace(/%2C/g, ',');
    history.replaceState(null, '', location.pathname + (qs ? '?' + qs : '') + location.hash);
  }

  // ---- 言葉で探す ----
  let qTimer = 0;
  $('q').addEventListener('input', () => {
    clearTimeout(qTimer);
    qTimer = setTimeout(() => { state.q = $('q').value.trim(); apply(); }, 150);
  });

  function matches(p) {
    if (!(p.cats || []).some((c) => state.cats.has(c))) return false;
    if (!fullRange()) {
      if (p.year == null) return false;
      if (state.from > 0 && p.year < yearAt(state.from)) return false;
      if (state.to < 1000 && p.year > yearAt(state.to)) return false;
    }
    if (!state.q) return true;
    const hay = norm([p.title, p.place, p.desc, ERA[p.era].name, yearText(p), catNames(p).join(' '), p.rank || ''].join(' '));
    return norm(state.q).split(/\s+/).every((w) => hay.includes(w));
  }

  // 絞り込みでは地図の位置も縮尺も変えない（2026-12-19 オーナー要望）
  function apply() {
    visible = POINTS.filter(matches);
    if (cluster) {
      cluster.clearLayers();
      if (cluster.addLayers) cluster.addLayers(visible.map((p) => markers[p.id]));
      else visible.forEach((p) => cluster.addLayer(markers[p.id]));
    }
    const hidden = fullRange() ? 0 : POINTS.filter((p) => p.year == null && (p.cats || []).some((c) => state.cats.has(c))).length;
    $('yr-note').textContent = hidden ? '年の分からない ' + hidden.toLocaleString('ja-JP') + ' か所は、年代を絞ると隠れます。' : '';
    $('yr-note').hidden = !hidden;
    if (state.sel && !visible.some((p) => p.id === state.sel)) select(null);
    renderList();
    updateStep();
  }

  // 一覧は「いま地図に見えている範囲」の場所だけ（全部だと数千になる）。
  // 言葉で探しているときは、見えていない所にあっても全部出す（京都を見ながら「出島」を探せるように）
  function renderList() {
    const b = map && !state.q ? map.getBounds().pad(0.02) : null;
    const inView = b ? visible.filter((p) => b.contains([p.lat, p.lng])) : visible;
    const ol = $('list');
    ol.textContent = '';
    inView.slice(0, LIST_MAX).forEach((p) => {
      const li = document.createElement('li');
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.dataset.id = p.id;
      btn.setAttribute('aria-current', String(p.id === state.sel));
      btn.innerHTML = '<span class="dot" style="background:' + ERA[p.era].color + '"></span>'
        + '<span class="yr">' + esc(yearText(p)) + '</span>'
        + '<span class="t">' + esc(p.title) + (p.rank ? '<span class="rank">' + esc(p.rank) + '</span>' : '') + '</span>'
        + '<span class="pl">' + esc(p.place) + '　' + esc(catNames(p).join('・')) + '</span>';
      btn.addEventListener('click', () => select(p.id, { from: 'list' }));
      li.appendChild(btn);
      ol.appendChild(li);
    });
    const n = inView.length;
    $('count').textContent = b ? 'この範囲 ' + n.toLocaleString('ja-JP') + ' か所（全体 ' + visible.length.toLocaleString('ja-JP') + ' か所）'
      : state.q ? '見つかった場所 ' + n.toLocaleString('ja-JP') + ' か所' : n.toLocaleString('ja-JP') + ' か所';
    $('more').hidden = n <= LIST_MAX;
    $('more').textContent = 'ほか ' + (n - LIST_MAX).toLocaleString('ja-JP') + ' か所。' + (b ? '地図を寄せると一覧に出ます。' : '言葉を足して絞ってください。');
    $('empty').hidden = n > 0;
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
    $('d-cats').textContent = catNames(p).join('・') + (p.rank ? '・' + p.rank : '');
    $('d-title').textContent = p.title;
    $('d-place').textContent = p.place;
    $('d-desc').textContent = p.desc;
    $('d-wiki').href = wikiUrl(p.wiki);
    updateDist();
    updateStep();
    if (map) {
      const m = markers[p.id];
      m.setStyle(style(p, true));
      // 選んだ場所は、まとめずに見えるズームまで寄る。開いたとき（#p=…）は動かさずに置く
      // （flyTo の duration 0 は拡大の途中で止まる。2026-12-19）
      const z = Math.max(map.getZoom(), PICK_ZOOM);
      if (opt.instant) map.setView([p.lat, p.lng], z, { animate: false });
      else if (opt.from !== 'map') map.flyTo([p.lat, p.lng], z, { duration: 0.8 });
      if (m._map) m.bringToFront();
    }
    history.replaceState(null, '', location.pathname + location.search + '#p=' + p.id);
    // 開いたとき（#p=…）は一覧を動かさない（上のつまみが隠れる）。
    // 選んだら説明が見えるようにする（広い画面は説明が上に貼り付く。スマホは説明まで送る）
    if (!opt.instant) $('detail').scrollIntoView({ block: 'nearest' });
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
  syncControls();
  const m = /^#p=([\w-]+)$/.exec(location.hash);
  const first = m && BY_ID[m[1]] ? m[1] : null;
  apply();
  if (first) select(first, { instant: true });
  // 現在地を出す（分かったら近くへ寄る。共有された場所で開いたとき・人が先に動かしたときは寄らない）
  locate(false);
  window.HISTORY_MAP = {
    state, select, setRange, toggleCat, locate, map, cluster, posAt, yearAt,
    visibleIds: () => visible.map((p) => p.id),
    shownMarkers: () => (cluster ? cluster.getLayers().length : 0),
  };
})();
