// 神社の地図（試作）。仕様 docs/spec/shrines.md・設計 docs/design/shrines.md
// データ: deities.js（神様とご利益）・main.js（説明つきの神社）・minor.js（名前と場所だけ。拡大したときに読む）
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const DATA = window.SHRINE_DEITIES || { benefits: [], deities: [], names: [], official: {} };
  const MAIN = (window.SHRINES_MAIN && window.SHRINES_MAIN.rows) || [];
  const META = (window.SHRINES_MAIN && window.SHRINES_MAIN.meta) || { main: 0, minor: 0 };
  const BEN = DATA.benefits;          // [[id, 名前]]
  const GODS = DATA.deities;          // 表にある神様（番号は names の頭から）
  const NAMES = DATA.names;           // 祭神の名前（表に無い神様も入る）
  const BEN_BIT = new Map(BEN.map((b, i) => [b[0], 1 << i]));
  const BEN_NAME = new Map(BEN);
  // 行の並び: [Wikidata の番号, 名前, 緯度, 経度, [神様の番号], 記事名（'' は名前と同じ・0 は記事なし）, 所在地, 言語版の数, [文化財]]
  const Q = 0, NAME = 1, LAT = 2, LNG = 3, GODLIST = 4, WIKI = 5, PLACE = 6, LINKS = 7, HER = 8;
  const MINOR_ZOOM = 13;              // 名前と場所だけの神社を出す縮尺
  const ALL_ZOOM = 11;                // 説明つきの神社を全部出す縮尺
  // 引いたときは有名な神社だけ（Wikipedia の言語版の数で決める）
  const THIN = [[5, 12], [6, 9], [7, 7], [8, 5], [9, 3], [10, 2]];
  const LIST_MAX = 40;
  const SUGGEST_SHRINES = 8;
  const JAPAN = { s: 20, n: 46, w: 122, e: 154 };
  const WIKI_TIMEOUT = 8000;
  const EXTRACT_MAX = 320;
  const MINOR_SRC = (document.currentScript && document.currentScript.src || '').replace(/shrines\.js(\?.*)?$/, 'minor.js');

  const state = { ben: null, god: null, sel: null, minor: null, minorState: 'none' };
  const VERMILION = '#D2382B', GOLD = '#FFD34D', SLATE = '#2C3440';
  let Torii = null;
  let map = null, renderer = null, mainLayer = null, minorLayer = null, ring = null, here = null, popup = null;
  let DETAIL = null;

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  function norm(s) {  // 全角・半角、大文字・小文字、カタカナ・ひらがなをそろえる
    return String(s || '').normalize('NFKC').toLowerCase().replace(/[ァ-ヶ]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0x60)).replace(/\s+/g, '');
  }
  function num(n) { return Number(n).toLocaleString('ja-JP'); }
  function wikiTitle(r) { return r[WIKI] === 0 ? '' : (r[WIKI] || r[NAME]); }
  function wikiUrl(t) { return 'https://ja.wikipedia.org/wiki/' + encodeURIComponent(t.replace(/ /g, '_')); }
  function routeUrl(lat, lng) { return 'https://www.google.com/maps/dir/?api=1&destination=' + lat + ',' + lng; }
  function httpsOnly(u) { return /^https:\/\//.test(String(u || '')) ? u : ''; }
  function narrow() { return window.matchMedia('(max-width: 760px)').matches; }

  // 神社ごとのご利益（祭神のご利益をまとめたもの＋公式サイトの分）を、あらかじめ数にしておく
  const GOD_MASK = GODS.map((g) => g.benefits.reduce((m, b) => m | (BEN_BIT.get(b) || 0), 0));
  const MASK = new Map();
  MAIN.forEach((r) => {
    let m = 0;
    r[GODLIST].forEach((i) => { if (i < GODS.length) m |= GOD_MASK[i]; });
    const o = DATA.official[r[Q]];
    if (o) o.benefits.forEach((b) => { m |= BEN_BIT.get(b) || 0; });
    MASK.set(r, m);
  });
  const BY_Q = new Map(MAIN.map((r) => [r[Q], r]));
  const GOD_COUNT = GODS.map(() => 0);
  MAIN.forEach((r) => r[GODLIST].forEach((i) => { if (i < GODS.length) GOD_COUNT[i]++; }));

  function filtered() { return state.ben !== null || state.god !== null; }
  function matches(r) {
    if (state.ben !== null) return (MASK.get(r) & BEN_BIT.get(state.ben)) !== 0;
    if (state.god !== null) return r[GODLIST].indexOf(state.god) >= 0;
    return true;
  }
  function allMatches() { return filtered() ? MAIN.filter(matches) : MAIN; }
  function minLinks(z) {
    if (z >= ALL_ZOOM) return 0;
    for (const [zz, n] of THIN) if (z <= zz) return n;
    return 0;
  }
  function inBounds(b, lat, lng) { return lat >= b.getSouth() && lat <= b.getNorth() && lng >= b.getWest() && lng <= b.getEast(); }

  // ---- 地図 ----
  function mapMessage(text) { $('mapmsg').textContent = text; $('mapmsg').hidden = !text; }
  function hint(text) { $('zoomhint').textContent = text; $('zoomhint').hidden = !text; }
  let locTimer = 0;
  function locMessage(text) {
    clearTimeout(locTimer);
    $('locmsg').textContent = text;
    $('locmsg').hidden = !text;
    if (text) locTimer = setTimeout(() => { $('locmsg').hidden = true; }, 6000);
  }

  function draw() {
    if (!map) return;
    const z = map.getZoom();
    const b = map.getBounds().pad(0.15);
    const f = filtered();
    const need = f ? 0 : minLinks(z);
    mainLayer.clearLayers();
    let shown = 0;
    for (const r of MAIN) {
      if (r[LINKS] < need || !inBounds(b, r[LAT], r[LNG]) || !matches(r)) continue;
      // 朱の丸に白い鳥居。有名な神社は少し大きく、寄るとさらに大きく（小さくて色の違いが分からないとオーナー指摘。2026-12-25）
      const m = new Torii([r[LAT], r[LNG]], {
        renderer, radius: (r[LINKS] >= 10 ? 12 : 10) + (z >= ALL_ZOOM ? 1 : 0), color: f ? GOLD : '#fff', weight: f ? 3.5 : 2,
        fillColor: VERMILION, fillOpacity: 1,
      });
      m.bindTooltip(esc(r[NAME]), { className: 'shrine-tip', direction: 'top' });
      m.on('click', () => select({ main: r }));
      mainLayer.addLayer(m);
      shown++;
    }
    minorLayer.clearLayers();
    let small = 0;
    if (!f && z >= MINOR_ZOOM) {
      loadMinor();
      if (state.minor) {
        for (const r of minorIn(b)) {
          // 名前と場所だけの神社は、濃い紺の小さな丸（朱の鳥居の印と、色・大きさ・形のどれでも見分けられるように）
          const m = L.circleMarker([r[1], r[2]], { renderer, radius: 5.5, color: '#fff', weight: 1.5, fillColor: SLATE, fillOpacity: 1 });
          m.bindTooltip(esc(r[0] || '神社（名前の記録なし）'), { className: 'shrine-tip', direction: 'top' });
          m.on('click', () => select({ minor: r }));
          minorLayer.addLayer(m);
          small++;
        }
      }
    }
    api.shown = shown;
    api.small = small;
    if (f) hint('');
    else if (z < ALL_ZOOM) hint('いまは有名な神社だけ出ています。拡大すると、ほかの神社も出ます。');
    else if (z < MINOR_ZOOM) hint('さらに拡大すると、名前と場所だけの神社も出ます。');
    else if (state.minorState === 'loading') hint('名前と場所だけの神社を読み込んでいます…');
    else if (state.minorState === 'error') hint('名前と場所だけの神社を読み込めませんでした。説明のある神社はそのまま使えます。');
    else hint('');
    renderList();
  }

  // 名前と場所だけの神社（約 4 万か所）は、拡大したとき・言葉で探すときに 1 回だけ読む
  const GRID = 0.05;
  let minorGrid = null;
  function loadMinor() {
    if (state.minorState !== 'none') return;
    state.minorState = 'loading';
    const s = document.createElement('script');
    s.src = MINOR_SRC;
    s.onload = () => {
      const rows = window.SHRINES_MINOR;
      if (!Array.isArray(rows)) { state.minorState = 'error'; draw(); return; }
      minorGrid = new Map();
      rows.forEach((r) => {
        const k = Math.floor(r[1] / GRID) + ':' + Math.floor(r[2] / GRID);
        if (!minorGrid.has(k)) minorGrid.set(k, []);
        minorGrid.get(k).push(r);
      });
      state.minor = rows;
      state.minorState = 'ready';
      draw();
      if ($('q').value.trim()) renderSuggest();
    };
    s.onerror = () => { state.minorState = 'error'; draw(); };
    document.head.appendChild(s);
  }
  function minorIn(b) {
    const out = [];
    for (let i = Math.floor(b.getSouth() / GRID); i <= Math.floor(b.getNorth() / GRID); i++) {
      for (let j = Math.floor(b.getWest() / GRID); j <= Math.floor(b.getEast() / GRID); j++) {
        const cell = minorGrid.get(i + ':' + j);
        if (cell) for (const r of cell) if (inBounds(b, r[1], r[2])) out.push(r);
      }
    }
    return out;
  }

  if (window.L) {
    map = L.map('map', { zoomControl: true, minZoom: 4, maxZoom: 18 });
    map.fitBounds([[30.8, 129.2], [45.5, 145.8]], { animate: false });
    const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 18,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors',
    }).addTo(map);
    let loaded = 0, failed = 0;
    tiles.on('tileload', () => { loaded++; mapMessage(''); });
    tiles.on('tileerror', () => {
      failed++;
      if (!loaded && failed >= 6) mapMessage('背景の地図を読み込めません。神社の点と一覧はそのまま使えます。');
    });
    renderer = L.canvas({ padding: 0.3, tolerance: 6 });
    // 説明のある神社の印：丸の中に鳥居を描く。押せる範囲・描き直す範囲は CircleMarker のまま
    Torii = L.CircleMarker.extend({
      _updatePath() {
        const rd = this._renderer;
        if (!rd._drawing || this._empty()) return;
        const ctx = rd._ctx, p = this._point, s = this._radius, o = this.options, u = s / 10;
        ctx.globalAlpha = 1;
        ctx.beginPath(); ctx.arc(p.x, p.y, s + o.weight / 2 + 0.5, 0, Math.PI * 2);
        ctx.fillStyle = 'rgba(0,0,0,.45)'; ctx.fill();            // 明るい地図の上でも縁が見えるように、外に細い影
        ctx.beginPath(); ctx.arc(p.x, p.y, s, 0, Math.PI * 2);
        ctx.fillStyle = o.fillColor; ctx.fill();
        ctx.lineWidth = o.weight; ctx.strokeStyle = o.color; ctx.stroke();
        ctx.fillStyle = '#fff';
        ctx.fillRect(p.x - 6.2 * u, p.y - 5 * u, 12.4 * u, 1.9 * u);   // 笠木（上の横木）
        ctx.fillRect(p.x - 5 * u, p.y - 1.6 * u, 10 * u, 1.5 * u);     // 貫（下の横木）
        ctx.fillRect(p.x - 4 * u, p.y - 3.2 * u, 1.7 * u, 8.6 * u);    // 柱
        ctx.fillRect(p.x + 2.3 * u, p.y - 3.2 * u, 1.7 * u, 8.6 * u);
      },
    });
    minorLayer = L.layerGroup().addTo(map);
    mainLayer = L.layerGroup().addTo(map);
    let timer = 0;
    map.on('moveend', () => { clearTimeout(timer); timer = setTimeout(draw, 80); });
    map.on('popupclose', (e) => { if (e.popup === popup && state.sel) { popup = null; select(null); } });
    const LocControl = L.Control.extend({
      options: { position: 'topleft' },
      onAdd() {
        const box = L.DomUtil.create('div', 'leaflet-bar');
        const b = L.DomUtil.create('a', 'loc-btn', box);
        b.id = 'locbtn';
        b.href = '#';
        b.setAttribute('role', 'button');
        b.setAttribute('aria-label', '現在地の近くの神社を見る');
        b.title = '現在地の近くの神社を見る';
        b.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><circle cx="12" cy="12" r="4" fill="currentColor"/><circle cx="12" cy="12" r="8" fill="none" stroke="currentColor" stroke-width="2"/></svg>';
        L.DomEvent.disableClickPropagation(box);
        L.DomEvent.on(b, 'click', (ev) => { L.DomEvent.preventDefault(ev); locate(); });
        return box;
      },
    });
    map.addControl(new LocControl());
  } else {
    mapMessage('地図を読み込めませんでした（通信を確かめてください）。一覧と説明は使えます。');
  }

  // 現在地はボタンを押したときだけ（開いたときに勝手に動かさない）
  function locate() {
    if (!navigator.geolocation) { locMessage('このブラウザでは現在地を使えません。'); return; }
    locMessage('現在地を調べています…');
    navigator.geolocation.getCurrentPosition((pos) => {
      const c = { lat: pos.coords.latitude, lng: pos.coords.longitude };
      if (!(c.lat >= JAPAN.s && c.lat <= JAPAN.n && c.lng >= JAPAN.w && c.lng <= JAPAN.e)) {
        locMessage('現在地が日本の外のようです。地図を動かして探してください。');
        return;
      }
      locMessage('');
      if (here) here.remove();
      here = L.marker([c.lat, c.lng], { icon: L.divIcon({ className: '', html: '<span class="here"></span>', iconSize: [16, 16], iconAnchor: [8, 8] }), interactive: false, keyboard: false }).addTo(map);
      map.setView([c.lat, c.lng], Math.max(map.getZoom(), 14), { animate: false });
    }, (err) => {
      locMessage(err && err.code === 1 ? '現在地の利用が許可されていません。地図を動かして探してください。'
        : '現在地が分かりませんでした。地図を動かして探してください。');
    }, { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 });
  }

  // ---- 絞り込み（ご利益・神様）。地図は動かさない ----
  function chip(text, n, pressed, onClick) {
    const b = document.createElement('button');
    b.type = 'button';
    b.setAttribute('aria-pressed', String(pressed));
    b.textContent = text;
    if (n != null) {
      const s = document.createElement('span');
      s.className = 'n';
      s.textContent = num(n);
      b.appendChild(s);
    }
    b.addEventListener('click', onClick);
    return b;
  }
  const BEN_COUNT = new Map(BEN.map((b) => [b[0], 0]));
  MAIN.forEach((r) => { const m = MASK.get(r); BEN.forEach((b) => { if (m & BEN_BIT.get(b[0])) BEN_COUNT.set(b[0], BEN_COUNT.get(b[0]) + 1); }); });
  const GOD_ORDER = GODS.map((g, i) => i).sort((a, b) => GOD_COUNT[b] - GOD_COUNT[a]);
  const TOP_GODS = 12;
  function renderChips() {
    const bx = $('benefits');
    bx.textContent = '';
    BEN.forEach((b) => bx.appendChild(chip(b[1], BEN_COUNT.get(b[0]), state.ben === b[0], () => setFilter(state.ben === b[0] ? null : b[0], null))));
    const gx = $('gods'), ga = $('gods-all');
    gx.textContent = '';
    ga.textContent = '';
    GOD_ORDER.forEach((i, k) => {
      const make = () => chip(GODS[i].name, GOD_COUNT[i], state.god === i, () => setFilter(null, state.god === i ? null : i));
      if (k < TOP_GODS) gx.appendChild(make());
      ga.appendChild(make());
    });
    $('gods-n').textContent = String(GODS.length);
  }
  function tags(ids) { return ids.map((b) => '<span class="tag">' + esc(BEN_NAME.get(b) || b) + '</span>').join(''); }
  function setFilter(ben, god, opt) {
    state.ben = ben;
    state.god = god;
    renderChips();
    const box = $('filter');
    if (ben !== null) {
      $('f-title').textContent = '「' + BEN_NAME.get(ben) + '」の神様を祀る神社';
      $('f-kana').textContent = '';
      const gs = GOD_ORDER.filter((i) => GODS[i].benefits.indexOf(ben) >= 0).map((i) => GODS[i].name);
      $('f-desc').textContent = gs.length ? '当たる神様：' + gs.join('、') : '';
      $('f-ben').innerHTML = '';
      $('f-src-box').hidden = true;
      box.hidden = false;
    } else if (god !== null) {
      const g = GODS[god];
      $('f-title').textContent = g.name;
      $('f-kana').textContent = g.kana;
      $('f-desc').textContent = g.desc;
      $('f-ben').innerHTML = tags(g.benefits);
      const u = httpsOnly(g.source);
      $('f-src-box').hidden = !u;
      if (u) { $('f-src').href = u; $('f-src').textContent = '出典：' + g.source_name + ' ↗'; }
      box.hidden = false;
    } else {
      box.hidden = true;
    }
    $('fit').hidden = !filtered();
    if (!(opt && opt.quiet)) saveUrl();
    draw();
    if (!map) renderList();
  }
  $('f-clear').addEventListener('click', () => setFilter(null, null));
  $('fit').addEventListener('click', () => {
    const rows = allMatches();
    if (!map || !rows.length) return;
    map.fitBounds(L.latLngBounds(rows.map((r) => [r[LAT], r[LNG]])), { animate: false, padding: [30, 30], maxZoom: 14 });
  });

  // ---- 一覧（見えている範囲の、説明つきの神社。有名な順）----
  function godNames(r, max) {
    const ns = r[GODLIST].map((i) => NAMES[i]);
    return ns.length > max ? ns.slice(0, max).join('、') + ' ほか' : ns.join('、');
  }
  function renderList() {
    const b = map ? map.getBounds() : null;
    const all = allMatches();
    const rows = (b ? all.filter((r) => inBounds(b, r[LAT], r[LNG])) : all.slice()).sort((x, y) => y[LINKS] - x[LINKS] || x[Q] - y[Q]);
    const list = $('list');
    list.textContent = '';
    rows.slice(0, LIST_MAX).forEach((r) => {
      const li = document.createElement('li');
      const bt = document.createElement('button');
      bt.type = 'button';
      bt.dataset.q = String(r[Q]);
      if (state.sel && state.sel.main === r) bt.setAttribute('aria-current', 'true');
      bt.innerHTML = '<span class="t">' + esc(r[NAME]) + '</span><span class="pl">' + esc(r[PLACE]) + '</span>'
        + (r[GODLIST].length ? '<span class="g">' + esc(godNames(r, 3)) + '</span>' : '');
      bt.addEventListener('click', () => select({ main: r }, { pan: true }));
      li.appendChild(bt);
      list.appendChild(li);
    });
    const where = b ? 'この範囲に' : '';
    $('count').textContent = filtered()
      ? where + ' ' + num(rows.length) + ' 社（全国 ' + num(all.length) + ' 社）'
      : where + '説明のある神社 ' + num(rows.length) + ' 社' + (api.small ? '・名前と場所だけ ' + num(api.small) + ' か所' : '');
    $('more').hidden = rows.length <= LIST_MAX;
    $('more').textContent = '有名な順に ' + LIST_MAX + ' 社を出しています。地図を拡大すると、ほかの神社も一覧に出ます。';
    const none = rows.length === 0;
    $('empty').hidden = !none;
    if (none) {
      $('empty').textContent = filtered()
        ? 'この範囲には、当てはまる神社がありません。「地図で全部見る」を押すと、全国の ' + num(all.length) + ' 社が入るように地図を合わせます。'
        : 'この範囲には、説明のある神社がありません。地図を動かすか、縮小してください。';
    }
  }

  // ---- 説明（点の上の吹き出し）----
  function openPopup(lat, lng) {
    if (!map) return;
    if (narrow() && !document.body.classList.contains('pop-open')) {
      document.body.classList.add('pop-open');
      map.invalidateSize({ pan: false });
    }
    const size = map.getSize();
    const mw = Math.min(340, size.x - 90);
    const next = L.popup({
      className: 'shrine-pop', maxWidth: mw, minWidth: Math.min(240, mw), maxHeight: Math.max(200, size.y - 70),
      offset: [0, -8], autoPanPaddingTopLeft: [50, 10], autoPanPaddingBottomRight: [10, 10],
    }).setLatLng([lat, lng]).setContent(DETAIL);
    popup = next;  // 先に差し替える（前の吹き出しが閉じる知らせを「人が閉じた」と取り違えない）
    next.openOn(map);
  }
  const extractCache = new Map();
  let token = 0;
  async function fetchExtract(title) {
    if (extractCache.has(title)) return extractCache.get(title);
    const ctl = new AbortController();
    const t = setTimeout(() => ctl.abort(), WIKI_TIMEOUT);
    try {
      const url = 'https://ja.wikipedia.org/w/api.php?' + new URLSearchParams({
        format: 'json', formatversion: '2', origin: '*', action: 'query', redirects: '1', prop: 'extracts',
        exintro: '1', explaintext: '1', exsentences: '4', titles: title,
      });
      const res = await fetch(url, { signal: ctl.signal });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const j = await res.json();
      const page = j && j.query && j.query.pages && j.query.pages[0];
      let text = page && !page.missing && typeof page.extract === 'string' ? page.extract.replace(/\s+/g, ' ').trim() : '';
      if (text.length > EXTRACT_MAX) text = text.slice(0, EXTRACT_MAX) + '…';
      extractCache.set(title, text);
      return text;
    } finally { clearTimeout(t); }
  }
  function godItem(i) {
    const li = document.createElement('li');
    if (i < GODS.length) {
      const g = GODS[i];
      const u = httpsOnly(g.source);
      li.innerHTML = '<button type="button" class="gn"></button><span class="gk"></span><div class="gt">' + tags(g.benefits) + '</div><p class="gd"></p>'
        + (u ? '<p class="gs"><a target="_blank" rel="noopener"></a></p>' : '');
      const bt = li.querySelector('.gn');
      bt.textContent = g.name;
      bt.title = g.name + 'を祀る神社だけにする';
      bt.addEventListener('click', () => setFilter(null, i));
      li.querySelector('.gk').textContent = g.kana;
      li.querySelector('.gd').textContent = g.desc;
      if (u) { const a = li.querySelector('a'); a.href = u; a.textContent = '出典：' + g.source_name + ' ↗'; }
    } else {
      li.innerHTML = '<span class="gn"></span>';
      li.querySelector('.gn').textContent = NAMES[i];
    }
    return li;
  }
  function select(s, opt) {
    state.sel = s;
    const my = ++token;
    if (ring) { ring.remove(); ring = null; }
    if (!s) {
      DETAIL.hidden = true;
      if (popup && map) { const p = popup; popup = null; map.closePopup(p); }
      if (map && document.body.classList.contains('pop-open')) {
        document.body.classList.remove('pop-open');
        map.invalidateSize({ pan: false });
      }
      if (DETAIL.parentNode !== $('panel')) $('panel').insertBefore(DETAIL, $('panel').firstChild);
      saveUrl();
      renderList();
      return;
    }
    const r = s.main, m = s.minor;
    const name = r ? r[NAME] : (m[0] || '神社（名前の記録なし）');
    const lat = r ? r[LAT] : m[1], lng = r ? r[LNG] : m[2];
    q('d-title').textContent = name;
    q('d-place').textContent = r ? r[PLACE] : '';
    q('d-her').innerHTML = r ? r[HER].map((h) => '<span class="her">' + esc(h) + '</span>').join('') : '';
    const off = r && DATA.official[r[Q]];
    q('d-official').hidden = !off;
    if (off) {
      q('d-official-words').textContent = off.words;
      q('d-official-src').href = httpsOnly(off.source) || '#';
    }
    const gl = q('d-godlist');
    gl.textContent = '';
    const gods = r ? r[GODLIST] : [];
    gods.forEach((i) => gl.appendChild(godItem(i)));
    q('d-nogods').hidden = gods.length > 0;
    q('d-godnote').hidden = !gods.some((i) => i < GODS.length);
    const title = r ? wikiTitle(r) : '';
    q('d-wp').hidden = true;
    q('d-load').hidden = !title;
    q('d-nohist').hidden = !!title;
    q('d-nohist').textContent = r ? '歴史の説明（Wikipedia の記事）がありません。'
      : '名前と場所だけの記録です（OpenStreetMap より）。祭神や歴史は、現地の案内で確かめてください。';
    q('d-route').href = routeUrl(lat, lng);
    q('d-wiki').hidden = !title;
    if (title) q('d-wiki').href = wikiUrl(title);
    const her = !!(r && r[HER].some((h) => h !== '世界遺産'));
    q('d-bunka').hidden = !her;
    if (her) q('d-bunka').href = 'https://kunishitei.bunka.go.jp/bsys/index';
    DETAIL.hidden = false;
    if (map) {
      ring = L.marker([lat, lng], { icon: L.divIcon({ className: '', html: '<span class="sel-ring"></span>', iconSize: [30, 30], iconAnchor: [15, 15] }), interactive: false, keyboard: false }).addTo(map);
      if (opt && opt.pan) map.setView([lat, lng], Math.max(map.getZoom(), opt.zoom || 0), { animate: false });
      openPopup(lat, lng);
    }
    saveUrl();
    renderList();
    if (title) {
      fetchExtract(title).then((text) => {
        if (my !== token) return;  // 待っているあいだに別の神社を選んだ
        q('d-load').hidden = true;
        if (text) { q('d-extract').textContent = text; q('d-wp').hidden = false; }
        else { q('d-nohist').textContent = 'Wikipedia の説明が空でした。下のリンクから記事を読めます。'; q('d-nohist').hidden = false; }
        if (popup) popup.update();
      }).catch(() => {
        if (my !== token) return;
        q('d-load').hidden = true;
        q('d-nohist').textContent = 'Wikipedia の説明を読み込めませんでした。下のリンクから記事を読めます。';
        q('d-nohist').hidden = false;
        if (popup) popup.update();
      });
    }
  }
  // 説明の部品は吹き出しに入れると document から外れることがあるので、#detail の中から引く
  function q(id) { return DETAIL.querySelector('#' + id); }

  // ---- 言葉で探す（神様の名前・神社の名前。外へは問い合わせない）----
  const GOD_KEYS = GODS.map((g) => norm(g.name + ' ' + g.kana));
  const MAIN_KEYS = MAIN.map((r) => norm(r[NAME]));
  const BY_LINKS = MAIN.map((r, i) => i).sort((a, b) => MAIN[b][LINKS] - MAIN[a][LINKS]);
  function renderSuggest() {
    const box = $('suggest');
    const word = norm($('q').value);
    box.textContent = '';
    if (!word) { box.hidden = true; return; }
    const add = (kind, text, place, onClick) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.innerHTML = '<span class="k">' + kind + '</span>' + esc(text) + (place ? '<span class="pl">' + esc(place) + '</span>' : '');
      b.addEventListener('click', onClick);
      box.appendChild(b);
    };
    GOD_ORDER.filter((i) => GOD_KEYS[i].indexOf(word) >= 0).slice(0, 4).forEach((i) =>
      add('神様', GODS[i].name + '（' + num(GOD_COUNT[i]) + ' 社）', '', () => { closeSuggest(); setFilter(null, i); }));
    let n = 0;
    for (const i of BY_LINKS) {
      if (MAIN_KEYS[i].indexOf(word) < 0) continue;
      const r = MAIN[i];
      add('神社', r[NAME], r[PLACE], () => { closeSuggest(); select({ main: r }, { pan: true, zoom: 15 }); });
      if (++n >= SUGGEST_SHRINES) break;
    }
    if (n < SUGGEST_SHRINES && state.minor) {
      for (const r of state.minor) {
        if (!r[0] || norm(r[0]).indexOf(word) < 0) continue;
        add('神社', r[0], '名前と場所だけ', () => { closeSuggest(); select({ minor: r }, { pan: true, zoom: 15 }); });
        if (++n >= SUGGEST_SHRINES) break;
      }
    }
    if (!box.children.length) {
      const p = document.createElement('p');
      p.textContent = state.minorState === 'loading' ? '探しています…' : '当てはまる神様・神社が見つかりません。';
      box.appendChild(p);
    }
    box.hidden = false;
  }
  function closeSuggest() { $('suggest').hidden = true; }
  $('q').addEventListener('input', () => { loadMinor(); renderSuggest(); });
  $('q').addEventListener('focus', () => { if ($('q').value.trim()) renderSuggest(); });
  $('q').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { const b = $('suggest').querySelector('button'); if (b && !$('suggest').hidden) b.click(); }
    if (e.key === 'Escape') closeSuggest();
  });

  // ---- アドレス（?b= ご利益・?g= 神様・?s= 神社）。共有と戻るために残す ----
  function saveUrl() {
    const p = new URLSearchParams();
    if (state.ben !== null) p.set('b', state.ben);
    if (state.god !== null) p.set('g', GODS[state.god].name);
    if (state.sel && state.sel.main) p.set('s', String(state.sel.main[Q]));
    const qs = p.toString();
    try { history.replaceState(null, '', location.pathname + (qs ? '?' + qs : '')); } catch (e) { /* file:// で断られても動きは変えない */ }
  }
  function loadUrl() {
    const p = new URLSearchParams(location.search);
    const b = p.get('b'), g = p.get('g'), s = p.get('s');
    const gi = g ? GODS.findIndex((x) => x.name === g) : -1;
    if (b && BEN_BIT.has(b)) setFilter(b, null, { quiet: true });
    else if (gi >= 0) setFilter(null, gi, { quiet: true });
    else setFilter(null, null, { quiet: true });
    const r = s && /^\d+$/.test(s) ? BY_Q.get(Number(s)) : null;
    if (r) select({ main: r }, { pan: true, zoom: 15 });
  }

  const api = { state, shown: 0, small: 0, get map() { return map; },
    // テスト用：いま描いている印（[緯度, 経度, 半径, 塗りの色, 縁の色]）
    marks: (minor) => (minor ? minorLayer : mainLayer).getLayers().map((l) => [l.getLatLng().lat, l.getLatLng().lng, l.options.radius, l.options.fillColor, l.options.color]), select, setFilter, matches, minLinks, MAIN, GODS, MASK };
  window.__shrinesApi = api;

  DETAIL = $('detail');
  $('d-close').addEventListener('click', () => select(null));
  $('total').textContent = num(META.main + META.minor) + ' か所';
  if (!MAIN.length) mapMessage('神社のデータを読み込めませんでした。時間をおいて開き直してください。');
  loadUrl();
})();
