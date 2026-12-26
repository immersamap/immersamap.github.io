// 日本の歴史地図（試作）の地図。設計: docs/design/history_map.md
// データ: ../points.js（出来事・史跡など）と ../castles.js（城・城跡）・../battles.js（戦い）。城と戦いは Wikidata・Wikipedia から集めたもの。
// 地図（Leaflet・OpenStreetMap の絵）が読めなくても、一覧と説明は使える。
(function () {
  'use strict';
  const DATA = window.HISTORY;
  // 説明（#detail）は吹き出しに入れたり外したりするので、ページから外れているときも中の部品を引けるようにする
  const DETAIL = document.getElementById('detail');
  const $ = (id) => document.getElementById(id) || (id === 'detail' ? DETAIL : DETAIL && DETAIL.querySelector('#' + id));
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
  // 点の中の字（種類）。色は時代
  const GLYPH = { castle: '城', battle: '戦', temple: '寺', site: '跡', incident: '事' };
  function eraOf(y) {
    if (y == null) return 'unknown';
    const e = ERAS.find((x) => y >= x.start && y < x.end) || ERAS.find((x) => y >= x.start && y <= x.end);
    return e ? e.id : 'unknown';
  }
  const castles = (Array.isArray(window.HISTORY_CASTLES) ? window.HISTORY_CASTLES : []).map((c) => ({
    id: c[0], year: c[1], approx: c[2], era: eraOf(c[1]), cats: ['castle'], title: c[3], place: c[4],
    lat: c[5], lng: c[6], wiki: c[7], desc: c[8], rank: c[9] || '',
  }));
  // 戦い（Wikipedia の戦いの概要欄から集めたもの。2026-12-20）
  const battles = (Array.isArray(window.HISTORY_BATTLES) ? window.HISTORY_BATTLES : []).map((c) => ({
    id: c[0], year: c[1], approx: c[2], era: eraOf(c[1]), cats: ['battle'], title: c[3], place: c[4],
    lat: c[5], lng: c[6], wiki: c[7], desc: c[8], rank: '',
  }));
  // 同じ年は月日（md）の順、無ければ id の順（芭蕉の 1689 年の旅を旅の順に。2026-12-20）
  const byYear = (a, b) => (a.year == null) - (b.year == null) || (a.year - b.year) || ((a.md || 0) - (b.md || 0)) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
  const POINTS = DATA.points.concat(castles, battles).sort(byYear);
  const BY_ID = Object.fromEntries(POINTS.map((p) => [p.id, p]));
  // 人物（「龍馬」と打っても坂本龍馬にする）。keys は正規化した名前と別名
  const PEOPLE = (DATA.people || []).map((x) => ({ name: x.name, keys: [x.name].concat(x.aliases || []).map((k) => k.normalize('NFKC').toLowerCase()) }));
  // テーマ（旅・戦争・出来事のまとまり。「戊辰戦争」と探すか ?theme=boshin で、その場所を起きた順の番号で出す。2026-12-22）
  const THEMES = (DATA.themes || []).map((t) => ({ ...t, keys: [t.name].concat(t.aliases || []).map((k) => k.normalize('NFKC').toLowerCase().replace(/\s+/g, '')),
    ids: (t.ids || []).filter((i) => BY_ID[i]) }));
  THEMES.forEach((t) => { t.set = new Set(t.ids); t.rank = new Map(t.ids.map((i, n) => [i, n])); });
  const JAPAN = { s: 20, n: 46, w: 122, e: 154 };
  const LOC_ZOOM = 10, PICK_ZOOM = 12, NAME_ZOOM = 13, LIST_MAX = 150, LOOSE_MAX = 300;
  const narrow = () => window.matchMedia('(max-width: 760px)').matches;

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

  // 種類は複数選べる（最初は全部）。年代は fy〜ty（西暦。null は端まで＝両方 null なら全部で、年の分からない場所も出す）
  const state = { cats: new Set(CATS.map((c) => c.id)), fy: null, ty: null, era: null, q: '', sel: null, here: null, moved: false,
    sort: 'year', sortChosen: false, person: null, theme: null };
  let visible = POINTS;
  const fullRange = () => state.fy == null && state.ty == null;

  function yearText(p) {
    if (p.year == null) return (p.cats || []).includes('castle') ? '築城年 不明' : '年不明';
    return fmtYear(p.year) + (p.approx ? 'ごろ' : '');
  }
  function norm(s) { return s.normalize('NFKC').toLowerCase(); }
  // Google マップの経路（出発地は書かない＝Google マップが現在地から引く。スマホではアプリが開く。2026-12-19 オーナー要望）
  function routeUrl(p) { return 'https://www.google.com/maps/dir/?api=1&destination=' + p.lat + ',' + p.lng; }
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
  const fmtKm = (d) => (d < 10 ? d.toFixed(1) : Math.round(d).toLocaleString('ja-JP')) + ' km';
  function inJapan(c) { return c.lat >= JAPAN.s && c.lat <= JAPAN.n && c.lng >= JAPAN.w && c.lng <= JAPAN.e; }

  // ---- アドレスの絞り込み（?cat=castle,battle&from=1500&to=1650。?era=edo も受ける）----
  const params = new URLSearchParams(location.search);
  const qCats = (params.get('cat') || '').split(',').filter((c) => CAT[c]);
  if (qCats.length) state.cats = new Set(qCats);
  const intParam = (k) => (/^-?\d{1,5}$/.test(params.get(k) || '') ? parseInt(params.get(k), 10) : null);
  state.fy = intParam('from');
  state.ty = intParam('to');
  if (state.fy != null && state.ty != null && state.fy > state.ty) [state.fy, state.ty] = [state.ty, state.fy];
  if (ERA[params.get('era')] && params.get('era') !== 'unknown') setEraState(ERA[params.get('era')]);
  state.q = (params.get('q') || '').trim().slice(0, 60);
  const qTheme = THEMES.find((t) => t.id === params.get('theme'));
  if (qTheme && !state.q) state.q = qTheme.name;  // ?theme=boshin は「戊辰戦争」で探すのと同じ
  // 時代の終わりの年は次の時代の始まりなので入れない。いちばん古い・新しい時代は端まで
  function setEraState(e) {
    state.fy = e.start <= KNOTS[0][0] ? null : e.start;
    state.ty = e.end >= KNOTS[KNOTS.length - 1][0] ? null : e.end - 1;
    state.era = e.id;
  }

  // ---- 地図 ----
  let map = null, cluster = null, loose = null, hereLayer = null, popup = null, tripLayer = null;
  let order = new Map();  // 人物で探したとき、ゆかりの場所の年の順の番号（id → 1, 2, …）
  const markers = {};
  function mapMessage(text) { $('mapmsg').textContent = text; $('mapmsg').hidden = !text; }
  function icon(p, on) {
    return L.divIcon({
      className: 'hist-pin' + (p.rank ? ' rank' : '') + (on ? ' on' : ''),
      html: '<span class="pin" style="--c:' + ERA[p.era].color + '">' + (GLYPH[(p.cats || [])[0]] || '・') + '</span>'
        + (order.has(p.id) ? '<span class="no">' + order.get(p.id) + '</span>' : '')
        + '<span class="nm">' + esc(p.title) + '</span>',
      iconSize: [24, 24], iconAnchor: [12, 12], popupAnchor: [0, -12], tooltipAnchor: [0, -12],
    });
  }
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
    // 人物で探したときは数字の丸にまとめない（線の先が丸に隠れて、どこを結んだか分からないため）
    tripLayer = L.layerGroup().addTo(map);  // 旅の道すじ（点より下）
    loose = L.layerGroup().addTo(map);
    POINTS.forEach((p) => {
      const m = L.marker([p.lat, p.lng], { icon: icon(p, false), title: p.title, keyboard: false, riseOnHover: true });
      m.bindTooltip(esc(p.title), { className: 'hist-tip', direction: 'top' });
      m.on('click', () => select(p.id, { from: 'map' }));
      markers[p.id] = m;
    });
    // 寄ったら点の横に名前を出す（スマホでは載せて見る仕組みが無いため）
    const names = () => map.getContainer().classList.toggle('names', map.getZoom() >= NAME_ZOOM);
    map.on('zoomend', names);
    names();
    // 人が地図を動かしたら、あとから届いた現在地で勝手に動かさない
    // （Leaflet の zoomstart はプログラムで動かしたときも遅れて来るので、人の操作そのものを見る）
    ['pointerdown', 'wheel', 'keydown', 'touchstart'].forEach((t) =>
      map.getContainer().addEventListener(t, () => { state.moved = true; }, { passive: true }));
    let listTimer = 0;
    map.on('moveend', () => { clearTimeout(listTimer); listTimer = setTimeout(renderList, 120); });
    // 吹き出しの × で閉じたら、選んでいない状態に戻す（別の場所に移るときの閉じ方は、popup が新しいものに替わっているので無視）
    map.on('popupclose', (e) => { if (e.popup === popup && state.sel) { popup = null; select(null); } });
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
    // メニュー（種類・年代・言葉・一覧）を隠して地図を広く使う（2026-12-19 オーナー要望）。
    // 左下に置く（右上は吹き出しの × と重なるため）。隠しても絞り込みは残すので、絞っているときはボタンに出す
    const PanelControl = L.Control.extend({
      options: { position: 'bottomleft' },
      onAdd() {
        const box = L.DomUtil.create('div', 'leaflet-bar');
        const b = L.DomUtil.create('a', 'panel-btn', box);
        b.id = 'panelbtn';
        b.href = '#';
        b.setAttribute('role', 'button');
        b.setAttribute('aria-controls', 'panel');
        L.DomEvent.disableClickPropagation(box);
        L.DomEvent.on(b, 'click', (ev) => { L.DomEvent.preventDefault(ev); setPanel(document.body.classList.contains('panel-off')); });
        return box;
      },
    });
    map.addControl(new PanelControl());
  } else {
    $('mapmsg').dataset.keep = '1';
    mapMessage('地図を読み込めませんでした（通信を確かめてください）。一覧と説明は使えます。');
  }

  // 説明は、押した点の上の吹き出し（ポップアップ）に出す（2026-12-19 オーナー要望）。
  // 中身は #detail をそのまま使う（地図が読めないときは、欄の中にそのまま出る）
  // スマホは地図が画面の半分なので、吹き出しを開いているあいだは地図を大きくする
  function mapTall(on) {
    if (!map || document.body.classList.contains('pop-open') === on) return;
    document.body.classList.toggle('pop-open', on);
    // 地図の左上を動かさずに高さだけ変える（中心を保つと、× で閉じたとき地図が約 110px ずれて「動いた」ように見えた。2026-12-19）
    map.invalidateSize({ pan: false });
  }
  function openPopup(p) {
    if (!map) return;
    mapTall(narrow());
    const h = map.getSize().y;
    const mw = Math.min(340, map.getSize().x - 90);  // 左の拡大ボタンと余白（50＋10）・吹き出しの内側の余白（約 30）を除いた幅
    // 先に popup を差し替えてから開く（前の吹き出しが閉じる知らせを「人が閉じた」と取り違えないため）
    const next = L.popup({
      className: 'hist-pop', maxWidth: mw, minWidth: Math.min(240, mw), maxHeight: Math.max(200, h - 70),
      offset: [0, -10], autoPanPaddingTopLeft: [50, 10], autoPanPaddingBottomRight: [10, 10],
    }).setLatLng([p.lat, p.lng]).setContent(DETAIL);
    popup = next;
    next.openOn(map);
  }
  // メニューを出す・隠す。地図の左上を止めて大きさだけ変える（中身を動かさない）
  function setPanel(on) {
    if (!map) return;
    document.body.classList.toggle('panel-off', !on);
    map.invalidateSize({ pan: false });
    updatePanelBtn();
  }
  function updatePanelBtn() {
    const b = document.getElementById('panelbtn');
    if (!b) return;
    const off = document.body.classList.contains('panel-off');
    const filtered = visible.length < POINTS.length;
    b.setAttribute('aria-expanded', String(!off));
    b.classList.toggle('filtered', off && filtered);
    b.textContent = off ? 'メニューを出す' + (filtered ? '（絞り込み中 ' + visible.length.toLocaleString('ja-JP') + ' か所）' : '') : 'メニューを隠す';
  }
  function refreshPopup() { if (popup && map && map.hasLayer(popup)) popup.update(); }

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
        renderList();
        return;
      }
      if (byButton) locMessage('');
      // 近くの場所を探しに来た人が多いので、人が選んでいなければ一覧を「近い順」にする
      $('sort').hidden = false;
      if (!state.sortChosen) state.sort = 'near';
      syncSort();
      renderList();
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
      L.circleMarker([c.lat, c.lng], { radius: 8, color: '#fff', weight: 3, fillColor: '#1a73e8', fillOpacity: 1, className: 'here-dot', interactive: false })
        .bindTooltip('現在地', { permanent: true, direction: 'right', offset: [10, 0], className: 'here-tip' }),
    ]).addTo(map);
  }
  function updateDist() {
    const p = state.sel ? BY_ID[state.sel] : null;
    if (!p || !state.here) { $('d-dist').hidden = true; return; }
    $('d-dist').textContent = '現在地から 約' + fmtKm(km(state.here, p));
    $('d-dist').hidden = false;
  }

  // ---- 種類のボタン（中の字が地図の点の字と同じ＝凡例を兼ねる）----
  function chip(id, name, n) {
    const b = document.createElement('button');
    b.type = 'button';
    b.dataset.cat = id;
    if (GLYPH[id]) {
      const g = document.createElement('span');
      g.className = 'g';
      g.setAttribute('aria-hidden', 'true');
      g.textContent = GLYPH[id];
      b.appendChild(g);
    }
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

  // ---- 年表：時代の帯（押すとその時代）＋2つのつまみ ----
  ERAS.forEach((e) => {
    const a = posAt(Math.max(e.start, KNOTS[0][0])), b = Math.min(posAt(e.end), 1000);
    if (b <= a) return;
    const s = document.createElement('button');
    s.type = 'button';
    s.dataset.era = e.id;
    s.style.width = ((b - a) / 10) + '%';
    s.style.setProperty('--c', e.color);
    s.title = e.name;
    s.setAttribute('aria-label', e.name + 'だけにする');
    s.textContent = (b - a) >= 55 ? e.name : '';
    s.addEventListener('click', () => setEra(state.era === e.id ? null : e.id));
    $('bands').appendChild(s);
  });
  function setEra(id) {  // 同じ時代をもう一度押すと全部に戻す
    if (id && ERA[id]) setEraState(ERA[id]);
    else { state.fy = null; state.ty = null; state.era = null; }
    syncControls();
    apply();
  }
  function setYears(fy, ty) {
    state.fy = fy; state.ty = ty; state.era = null;
    syncControls();
    apply();
  }
  function setRange(from, to) {  // つまみの位置で
    const f = Math.max(0, Math.min(from, to)), t = Math.min(1000, Math.max(from, to));
    setYears(f <= 0 ? null : yearAt(f), t >= 1000 ? null : yearAt(t));
  }
  $('yr-reset').addEventListener('click', () => setEra(null));
  let yrTimer = 0;
  ['yr-from', 'yr-to'].forEach((id) => $(id).addEventListener('input', () => {
    let f = +$('yr-from').value, t = +$('yr-to').value;
    if (f > t) { if (id === 'yr-from') t = f; else f = t; }  // つまみが入れ替わらないように押し出す
    $('yr-from').value = f; $('yr-to').value = t;
    state.fy = f <= 0 ? null : yearAt(f);
    state.ty = t >= 1000 ? null : yearAt(t);
    state.era = null;
    syncControls(true);
    clearTimeout(yrTimer);
    yrTimer = setTimeout(apply, 80);
  }));

  function syncControls(fromSlider) {
    const all = allCatsOn();
    document.querySelectorAll('#cats button').forEach((b) => {
      b.setAttribute('aria-pressed', String(b.dataset.cat === 'all' ? all : !all && state.cats.has(b.dataset.cat)));
    });
    if (!fromSlider) {
      $('yr-from').value = state.fy == null ? 0 : posAt(state.fy);
      $('yr-to').value = state.ty == null ? 1000 : posAt(state.ty);
    }
    const { fy, ty } = state;
    const range = (fy == null ? '' : fmtYear(fy)) + ' 〜 ' + (ty == null ? '' : fmtYear(ty));
    $('yr-out').textContent = fullRange() ? 'すべて' : state.era ? ERA[state.era].name + '（' + range.replace(/年/g, '').trim() + '年）' : range;
    $('yr-reset').hidden = fullRange();
    document.querySelectorAll('#bands button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.era === state.era)));
    $('yr-from').setAttribute('aria-valuetext', fy == null ? 'いちばん古い時代から' : fmtYear(fy) + 'から');
    $('yr-to').setAttribute('aria-valuetext', ty == null ? '今まで' : fmtYear(ty) + 'まで');
    // 共有できるように、絞り込みをアドレスに残す（#p= はそのまま）
    const ps = new URLSearchParams();
    if (!all) ps.set('cat', [...state.cats].join(','));
    if (fy != null) ps.set('from', fy);
    if (ty != null) ps.set('to', ty);
    if (state.q) ps.set('q', state.q);
    // 布陣と動き（scenes.js）を開いているときの ?scene=・?step= は消さない
    const now = new URLSearchParams(location.search);
    ['scene', 'step'].forEach((k) => { if (now.has(k)) ps.set(k, now.get(k)); });
    const qs = ps.toString().replace(/%2C/g, ',');
    history.replaceState(null, '', location.pathname + (qs ? '?' + qs : '') + location.hash);
  }

  // ---- 一覧の並べ方 ----
  document.querySelectorAll('#sort button').forEach((b) => b.addEventListener('click', () => {
    state.sort = b.dataset.sort;
    state.sortChosen = true;
    syncSort();
    renderList();
  }));
  function syncSort() {
    document.querySelectorAll('#sort button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.sort === state.sort)));
  }

  // ---- 言葉で探す ----
  // 人物の名前・別名とぴったり同じなら、その人に関わる場所をまとめて出す（2026-12-19 オーナー要望）
  function personFor(q) {
    const n = norm(q).replace(/\s+/g, '');
    return n ? PEOPLE.find((x) => x.keys.includes(n)) || null : null;
  }
  // テーマの名前・別名とぴったり同じなら、そのテーマの場所を出す（人物が先）
  function themeFor(q) {
    const n = norm(q).replace(/\s+/g, '');
    return n && !personFor(q) ? THEMES.find((t) => t.keys.includes(n)) || null : null;
  }
  let qTimer = 0;
  function setQuery(q, opt) {
    clearTimeout(qTimer);
    state.q = q.trim().slice(0, 60);
    if ($('q').value.trim() !== state.q) $('q').value = state.q;
    const before = state.person, beforeT = state.theme;
    state.person = personFor(state.q);
    state.theme = themeFor(state.q);
    syncControls();
    apply();
    // 人物・テーマを選んだとき・Enter のときは、見つかった場所が全部入るように地図を合わせる（言葉で探すのは人が選んだ操作）
    if ((state.person && state.person !== before) || (state.theme && state.theme !== beforeT) || (opt && opt.fit)) fitVisible();
  }
  $('q').addEventListener('input', () => {
    clearTimeout(qTimer);
    renderSuggest();
    qTimer = setTimeout(() => setQuery($('q').value), 250);
  });
  $('q').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); setQuery($('q').value, { fit: true }); }
  });
  // 打っている途中の候補。人物（「坂本」→ 坂本龍馬）・テーマ（「戊辰」→ 戊辰戦争）・場所の名前に分けて、5 件ずつ（2026-12-22）
  function renderSuggest() {
    const n = norm($('q').value).replace(/\s+/g, '');
    const box = $('suggest');
    box.textContent = '';
    const exact = personFor(n) || themeFor(n);
    const people = n && !exact ? PEOPLE.filter((x) => x.keys.some((k) => k.includes(n))).slice(0, 5) : [];
    const themes = n && !exact ? THEMES.filter((t) => t.keys.some((k) => k.includes(n))).slice(0, 5) : [];
    const places = n && !exact ? POINTS.filter((p) => norm(p.title).replace(/\s+/g, '').includes(n)).slice(0, 5) : [];
    const group = (label, items, text, fn) => {
      if (!items.length) return;
      const g = document.createElement('div');
      g.className = 'sg';
      const h = document.createElement('span');
      h.className = 'sg-h';
      h.textContent = label;
      g.appendChild(h);
      items.forEach((x) => {
        const b = document.createElement('button');
        b.type = 'button';
        b.textContent = text(x);
        b.addEventListener('click', () => { box.hidden = true; fn(x); });
        g.appendChild(b);
      });
      box.appendChild(g);
    };
    group('人物', people, (x) => x.name + 'ゆかりの場所', (x) => setQuery(x.name));
    group('テーマ', themes, (t) => t.name + '（' + t.years + '・' + t.ids.length + ' か所）', (t) => setQuery(t.name));
    group('場所', places, (p) => p.title + '（' + yearText(p) + '）', (p) => { setQuery(''); select(p.id, { from: 'list' }); });
    box.hidden = !box.childElementCount;
    if (n) showGuide(false);
  }

  // 探し方の案内：検索欄が空のまま押したとき、人物・旅・戦争・出来事で探せることを見せる（2026-12-22 オーナー要望）
  const GUIDE_PEOPLE = ['織田信長', '豊臣秀吉', '徳川家康', '坂本龍馬', '松尾芭蕉', '源義経', '武田信玄', '伊達政宗', '土方歳三', '西郷隆盛'];
  function buildGuide() {
    const chips = (id, list, text) => {
      const box = $(id);
      box.textContent = '';
      list.forEach((x) => {
        const b = document.createElement('button');
        b.type = 'button';
        b.textContent = text(x);
        b.addEventListener('click', () => { showGuide(false); setQuery(x.name); });
        box.appendChild(b);
      });
    };
    const pick = GUIDE_PEOPLE.map((n) => PEOPLE.find((x) => x.name === n)).filter(Boolean);
    chips('g-people', pick, (x) => x.name);
    chips('g-people-all', PEOPLE.filter((x) => !GUIDE_PEOPLE.includes(x.name)), (x) => x.name);
    $('g-people-n').textContent = PEOPLE.length;
    chips('g-trips', THEMES.filter((t) => t.kind === '旅'), (t) => t.name + '（' + t.years + '）');
    chips('g-events', THEMES.filter((t) => t.kind !== '旅'), (t) => t.name + '（' + t.years + '）');
  }
  function showGuide(on) {
    $('guide').hidden = !on;
    $('q').setAttribute('aria-expanded', String(!!on));
    document.body.classList.toggle('guide-open', !!on);
  }
  buildGuide();
  $('q').addEventListener('focus', () => { if (!$('q').value.trim()) showGuide(true); });
  $('q').addEventListener('click', () => { if (!$('q').value.trim()) showGuide(true); });
  $('q').addEventListener('keydown', (e) => { if (e.key === 'Escape') showGuide(false); });
  $('guide').addEventListener('keydown', (e) => { if (e.key === 'Escape') { showGuide(false); $('q').focus({ preventScroll: true }); } });
  $('g-close').addEventListener('click', () => showGuide(false));
  document.addEventListener('pointerdown', (e) => {
    if (!$('guide').hidden && !$('tools').contains(e.target)) showGuide(false);
  });
  function fitVisible() {
    if (!map || !visible.length) return;
    const tagged = state.person ? visible.filter((p) => (p.people || []).includes(state.person.name)) : [];
    const pts = (tagged.length ? tagged : visible).map((p) => [p.lat, p.lng]);
    if (!pts.length) return;
    state.moved = true;  // あとから届いた現在地で動かさない
    if (pts.length === 1) map.setView(pts[0], Math.max(map.getZoom(), PICK_ZOOM), { animate: false });
    else map.fitBounds(L.latLngBounds(pts).pad(0.12), { maxZoom: PICK_ZOOM, animate: false });
  }
  $('fit').addEventListener('click', fitVisible);

  // over で一部の条件を差し替えて数える（当てはまる場所が無いときに、どれを外せば出るかを言うため）
  function matches(p, over) {
    const s = over ? Object.assign({}, state, over) : state;
    if (!(p.cats || []).some((c) => s.cats.has(c))) return false;
    if (s.fy != null || s.ty != null) {
      if (p.year == null) return false;
      if (s.fy != null && p.year < s.fy) return false;
      if (s.ty != null && p.year > s.ty) return false;
    }
    if (!s.q) return true;
    const hay = norm([p.title, p.place, p.desc, ERA[p.era].name, yearText(p), catNames(p).join(' '), p.rank || '', (p.people || []).join(' ')].join(' '));
    const th = s.q === state.q ? state.theme : themeFor(s.q);
    if (th) return th.set.has(p.id);
    const who = s.q === state.q ? state.person : personFor(s.q);
    if (who) return (p.people || []).includes(who.name) || nameIn(who.keys, hay);
    return norm(s.q).split(/\s+/).every((w) => hay.includes(w));
  }
  // 人物の名前が説明の中にあるか。本名（keys[0]）はどこでも当たる。別名は前が漢字でないときだけ
  // （「信長」が「武田信長」に当たった。2026-12-20）。前が漢字でも、同じ人の別名の一部なら当たる（「羽柴秀吉」の「秀吉」）
  const HAN = /\p{Script=Han}/u;
  function nameIn(keys, hay) {
    return keys.some((k, ki) => {
      if (k.length < 2) return false;
      for (let i = hay.indexOf(k); i >= 0; i = hay.indexOf(k, i + 1)) {
        if (ki === 0 || i === 0 || !HAN.test(hay[i - 1])) return true;
        if (keys.some((f) => f !== k && f.endsWith(k) && hay.startsWith(f, i + k.length - f.length))) return true;
      }
      return false;
    });
  }
  const countWith = (over) => POINTS.reduce((n, p) => n + (matches(p, over) ? 1 : 0), 0);

  // 絞り込みでは地図の位置も縮尺も変えない（2026-12-19 オーナー要望）
  function apply() {
    visible = POINTS.filter(matches);
    if (cluster) {
      cluster.clearLayers();
      loose.clearLayers();
      const ms = visible.map((p) => markers[p.id]);
      if ((state.person || state.theme) && ms.length <= LOOSE_MAX) ms.forEach((m) => loose.addLayer(m));
      else if (cluster.addLayers) cluster.addLayers(ms);
      else ms.forEach((m) => cluster.addLayer(m));
    }
    const hidden = fullRange() ? 0 : POINTS.filter((p) => p.year == null && (p.cats || []).some((c) => state.cats.has(c))).length;
    $('yr-note').textContent = hidden ? '年の分からない ' + hidden.toLocaleString('ja-JP') + ' か所は、年代を絞ると隠れます。' : '';
    $('yr-note').hidden = !hidden;
    if (state.sel && !visible.some((p) => p.id === state.sel)) select(null);
    markPerson();
    renderList();
    updatePanelBtn();
  }

  // 人物：ゆかりの場所（表で人物を付けた場所）に年の順の番号を付ける（地図の点と一覧）。説明に名前が出るだけの場所には付けない。
  // 線で結ぶのはやめた（向きも意味も読み取れなかった。2026-12-19 オーナー指摘）
  const PERSON_NOTE = $('person-note').textContent;
  function markPerson() {
    const who = state.person, th = state.theme;
    const tagged = th ? visible.slice().sort((a, b) => th.rank.get(a.id) - th.rank.get(b.id))
      : who ? visible.filter((p) => (p.people || []).includes(who.name) && p.year != null) : [];
    const before = order;
    order = new Map(tagged.map((p, i) => [p.id, i + 1]));
    if (map) {
      new Set([...before.keys(), ...order.keys()]).forEach((id) => {
        if (before.get(id) !== order.get(id)) markers[id].setIcon(icon(BY_ID[id], id === state.sel));
      });
    }
    $('person').hidden = !who && !th;
    document.dispatchEvent(new CustomEvent('hist:theme', { detail: { id: th ? th.id : null } }));
    drawTrips(th ? th.trips.map((n) => TRIPS.find((t) => t.name === n)).filter(Boolean) : who ? TRIPS.filter((t) => t.person === who.name) : []);
    if (th) {
      $('person-title').textContent = th.name + '（' + th.years + '）' + visible.length.toLocaleString('ja-JP') + ' か所';
      $('person-note').textContent = th.desc;
      $('person-note').hidden = false;
      return;
    }
    if (!who) return;
    const others = visible.length - tagged.length;
    $('person-title').textContent = who.name + 'に関わる場所 ' + visible.length.toLocaleString('ja-JP') + ' か所'
      + (others > 0 ? '（うち説明に名前が出る場所 ' + others.toLocaleString('ja-JP') + ' か所）' : '');
    $('person-note').textContent = PERSON_NOTE;
    $('person-note').hidden = tagged.length < 2;
  }

  // 旅（おくのほそ道など）：人物で探したとき、その旅の場所を旅の順に線で結び、向きの矢印を付ける。
  // 前に外した「年の順の点線」と違い、1 つの旅の中だけを結ぶ（2026-12-22 オーナー要望）
  const TRIPS = DATA.trips || [];
  let tripShown = [];
  function tripStops(t) {
    return visible.filter((p) => (p.people || []).includes(t.person) && p.year === t.year && (p.md || 0) >= t.from && (p.md || 0) <= t.to);
  }
  function drawTrips(list) {
    tripShown = list.map((t) => ({ t, stops: tripStops(t) })).filter((x) => x.stops.length >= 2);
    const note = $('trip-note');
    note.hidden = !tripShown.length;
    note.textContent = tripShown.map((x) => '線は「' + x.t.name + '」の道すじ（' + x.t.label + '、' + x.stops.length + ' か所を旅の順に結んだもの。実際に歩いた道ではありません）。').join(' ');
    if (!tripLayer) return;
    tripLayer.clearLayers();
    tripShown.forEach(({ stops }) => {
      const ll = stops.map((p) => [p.lat, p.lng]);
      L.polyline(ll, { color: '#b23a2f', weight: 3, opacity: 0.75, interactive: false, className: 'trip-line' }).addTo(tripLayer);
      for (let i = 0; i + 1 < ll.length; i++) {
        // 向きは投影した平面で測る（メルカトルなので縮尺を変えても角度は同じ）
        const a = map.project(ll[i], 10), b = map.project(ll[i + 1], 10);
        if (a.distanceTo(b) < 8) continue;  // 近すぎる区間は矢印を省く
        const deg = Math.atan2(b.y - a.y, b.x - a.x) * 180 / Math.PI;
        const mid = map.unproject(a.add(b).divideBy(2), 10);
        L.marker(mid, { interactive: false, keyboard: false, icon: L.divIcon({ className: 'trip-arrow', html: '<span style="transform:rotate(' + deg.toFixed(1) + 'deg)">➤</span>', iconSize: [14, 14], iconAnchor: [7, 7] }) }).addTo(tripLayer);
      }
    });
  }

  // 一覧は「いま地図に見えている範囲」の場所だけ（全部だと数千になる）。
  // 言葉で探しているときは、見えていない所にあっても全部出す（京都を見ながら「出島」を探せるように）
  function renderList() {
    const b = map && !state.q ? map.getBounds().pad(0.02) : null;
    let inView = b ? visible.filter((p) => b.contains([p.lat, p.lng])) : visible;
    const near = state.sort === 'near' && state.here && !state.person && !state.theme;  // 人物は年の順（生涯をたどる）・テーマは起きた順
    if (state.theme) inView = inView.slice().sort((a, b) => state.theme.rank.get(a.id) - state.theme.rank.get(b.id));
    else if (near) {
      inView = inView.map((p) => [km(state.here, p), p]).sort((x, y) => x[0] - y[0]).map((x) => x[1]);
    }
    const ol = $('list');
    ol.textContent = '';
    inView.slice(0, LIST_MAX).forEach((p) => {
      const li = document.createElement('li');
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.dataset.id = p.id;
      btn.setAttribute('aria-current', String(p.id === state.sel));
      btn.innerHTML = '<span class="pin sm" style="--c:' + ERA[p.era].color + '" aria-hidden="true">' + (GLYPH[(p.cats || [])[0]] || '・') + '</span>'
        + '<span class="yr">' + esc(yearText(p)) + '</span>'
        + '<span class="t">' + (order.has(p.id) ? '<span class="no" aria-label="' + order.get(p.id) + '番目">' + order.get(p.id) + '</span>' : '') + esc(p.title) + (p.rank ? '<span class="rank">' + esc(p.rank) + '</span>' : '') + '</span>'
        + '<span class="pl">' + (state.here ? '<b class="km">' + fmtKm(km(state.here, p)) + '</b>　' : '') + esc(p.place) + '　' + esc(catNames(p).join('・')) + '</span>';
      btn.addEventListener('click', () => select(p.id, { from: 'list' }));
      li.appendChild(btn);
      ol.appendChild(li);
    });
    const n = inView.length;
    $('count').textContent = b ? 'この範囲 ' + n.toLocaleString('ja-JP') + ' か所（全体 ' + visible.length.toLocaleString('ja-JP') + ' か所）'
      : state.q ? '見つかった場所 ' + n.toLocaleString('ja-JP') + ' か所' : n.toLocaleString('ja-JP') + ' か所';
    $('more').hidden = n <= LIST_MAX;
    $('more').textContent = 'ほか ' + (n - LIST_MAX).toLocaleString('ja-JP') + ' か所。' + (b ? '地図を寄せると一覧に出ます。' : '言葉を足して絞ってください。');
    $('fit').hidden = !(state.q && visible.length);
    renderEmpty(n, !!b);
  }

  // 当てはまる場所が無いとき、何で絞っているせいか・何を外せば出るかを言う（弥生〜古墳で寺社を選ぶと0件だった。2026-12-19）
  function renderEmpty(n, byView) {
    $('empty').hidden = n > 0;
    if (n > 0) return;
    const acts = $('empty-acts');
    acts.textContent = '';
    const act = (label, fn) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = label;
      b.addEventListener('click', fn);
      acts.appendChild(b);
    };
    const num = (x) => x.toLocaleString('ja-JP');
    if (visible.length) {  // 条件には当てはまるが、見えている範囲に無い
      $('empty-msg').textContent = '地図に見えている範囲にはありません。全体では ' + num(visible.length) + ' か所あります。';
      act('地図で全部見る', fitVisible);
      return;
    }
    const why = [];
    if (!allCatsOn()) {
      const c = countWith({ cats: new Set(CATS.map((x) => x.id)) });
      why.push('「' + [...state.cats].map((x) => CAT[x].name).join('・') + '」に絞っています。' + (c ? '種類をすべてにすると ' + num(c) + ' か所あります。' : ''));
      if (c) act('種類をすべてに戻す', () => { state.cats = new Set(CATS.map((x) => x.id)); syncControls(); apply(); });
    }
    if (!fullRange()) {
      const c = countWith({ fy: null, ty: null });
      why.push('年代を「' + $('yr-out').textContent + '」に絞っています。' + (c ? '年代をすべてにすると ' + num(c) + ' か所あります。' : ''));
      if (c) act('年代をすべてに戻す', () => setEra(null));
    }
    if (state.q) {
      const c = countWith({ q: '' });
      why.push('「' + state.q + '」で探しています。' + (c ? '言葉を消すと ' + num(c) + ' か所あります。' : ''));
      if (c) act('言葉を消す', () => setQuery(''));
    }
    $('empty-msg').textContent = '当てはまる場所がありません。' + why.join('');
    if (!acts.children.length) act('絞り込みをすべて戻す', () => {
      state.cats = new Set(CATS.map((x) => x.id)); state.fy = null; state.ty = null; state.era = null; setQuery('');
    });
  }

  // ---- 選ぶ ----
  function select(id, opt) {
    opt = opt || {};
    const prev = state.sel;
    if (prev && markers[prev]) markers[prev].setIcon(icon(BY_ID[prev], false)).setZIndexOffset(0);
    state.sel = id && BY_ID[id] ? id : null;
    document.querySelectorAll('#list button').forEach((b) => b.setAttribute('aria-current', String(b.dataset.id === state.sel)));
    const p = state.sel ? BY_ID[state.sel] : null;
    $('detail').hidden = !p;
    if (!p) {
      if (map && popup) { const pp = popup; popup = null; map.closePopup(pp); }
      mapTall(false);
      history.replaceState(null, '', location.pathname + location.search);
      return;
    }
    const era = ERA[p.era];
    $('detail').style.setProperty('--c', era.color);
    $('d-era').textContent = era.name;
    $('d-year').textContent = yearText(p);
    $('d-cats').textContent = catNames(p).join('・') + (p.rank ? '・' + p.rank : '');
    $('d-title').textContent = p.title;
    $('d-title').tabIndex = -1;
    $('d-place').textContent = p.place;
    $('d-desc').textContent = p.desc;
    // Wikipedia に記事が無い場所（小さな砦跡など）は、出典の資料（国・自治体）へのリンクだけ出す（2026-12-19）
    $('d-wiki').hidden = !p.wiki;
    if (p.wiki) $('d-wiki').href = wikiUrl(p.wiki); else $('d-wiki').removeAttribute('href');
    $('d-src').hidden = !p.src;
    if (p.src) $('d-src').href = p.src; else $('d-src').removeAttribute('href');
    $('d-route').href = routeUrl(p);
    $('d-route').setAttribute('aria-label', p.title + 'へ Google マップで経路を調べる（新しいタブ）');
    showImage(p);
    updateDist();
    if (map) {
      markers[p.id].setIcon(icon(p, true)).setZIndexOffset(1000);
      // 選んだ場所は、まとめずに見えるズームまで寄る。地図の点を押したときは動かさない。
      // 開いたとき（#p=…）は動かさずに置く（flyTo の duration 0 は拡大の途中で止まる。2026-12-19）
      const z = Math.max(map.getZoom(), PICK_ZOOM);
      if (opt.instant) { map.setView([p.lat, p.lng], z, { animate: false }); openPopup(p); }
      else if (opt.from === 'map') openPopup(p);
      else {
        if (popup) { const pp = popup; popup = null; map.closePopup(pp); }
        map.once('moveend', () => { if (state.sel === p.id) openPopup(p); });
        map.flyTo([p.lat, p.lng], z, { duration: 0.8 });
      }
    }
    history.replaceState(null, '', location.pathname + location.search + '#p=' + p.id);
    // 布陣と動き（scenes.js）が、この場所に場面があるかで「布陣と動きを見る」を出す
    document.dispatchEvent(new CustomEvent('hist:select', { detail: { id: p.id } }));
    // 地図が無いときは、説明は欄のいちばん上に出るので、そこまで戻す
    if (!map && opt.from === 'list') $('panel').scrollTo({ top: 0 });
  }
  $('d-close').addEventListener('click', () => select(null));

  // ---- 説明の画像（Wikipedia の記事の代表画像を、ウィキメディア・コモンズから。作者とライセンスを添える）----
  // 読めない・無い・遅いときは画像を出さないだけ（説明はそのまま）。同じ記事は2度問い合わせない
  const IMG_TIMEOUT = 8000;
  const imgCache = new Map();
  async function getJson(url) {
    const ctl = new AbortController();
    const t = setTimeout(() => ctl.abort(), IMG_TIMEOUT);
    try {
      const res = await fetch(url, { signal: ctl.signal });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      return await res.json();
    } finally { clearTimeout(t); }
  }
  function plain(html) {  // 作者欄は HTML で来るので、字だけにする（DOMParser はスクリプトを動かさない）
    const t = new DOMParser().parseFromString(String(html || ''), 'text/html').body.textContent || '';
    const one = t.replace(/\s+/g, ' ').trim().replace(/^(.+?) ?\1$/, '$1');  // 「Unknown authorUnknown author」のように2度入って来る
    return (/^unknown author$/i.test(one) ? '作者不明' : one).slice(0, 80);
  }
  // 記事の書き出し（3文まで・260字まで）と代表画像。書き出しは CC BY-SA なので「Wikipedia より」と記事へのリンクを添える
  const EXTRACT_MAX = 260;
  function shortExtract(t) {
    t = String(t || '').replace(/\s+/g, ' ').trim();
    return t.length > EXTRACT_MAX ? t.slice(0, EXTRACT_MAX) + '…' : t;
  }
  async function fetchInfo(title) {
    const q = (base, o) => base + '?' + new URLSearchParams(Object.assign({ format: 'json', formatversion: '2', origin: '*' }, o));
    const a = await getJson(q('https://ja.wikipedia.org/w/api.php', {
      action: 'query', redirects: '1', prop: 'pageimages|extracts', piprop: 'name', exintro: '1', explaintext: '1', exsentences: '3', titles: title,
    }));
    const page = a && a.query && a.query.pages && a.query.pages[0];
    const extract = page && !page.missing ? shortExtract(page.extract) : '';
    let image = null;
    try { image = await fetchImage(page && page.pageimage); } catch (e) { image = null; }  // 画像だけ失敗しても書き出しは出す
    return { extract, image };
  }
  const LOCATOR_MAP = /(topographic|relief|location)[ _]+(location[ _]+)?map|^Topographic|^Location[ _]map|^Map[ _]of[ _]|g[eé]olocalisation/i;
  async function fetchImage(name) {
    const q = (base, o) => base + '?' + new URLSearchParams(Object.assign({ format: 'json', formatversion: '2', origin: '*' }, o));
    if (!name || /\.svg$/i.test(name)) return null;  // 地図や紋の図は写真でないので出さない
    if (LOCATOR_MAP.test(name)) return null;  // 場所の印を載せるための白地図・地形図（記事に写真が無いと、これが代表画像になる。約 80 か所。2026-12-26）
    const b = await getJson(q('https://commons.wikimedia.org/w/api.php', {
      action: 'query', prop: 'imageinfo', iiprop: 'url|extmetadata', iiurlwidth: '480',
      iiextmetadatafilter: 'Artist|LicenseShortName', titles: 'File:' + name,
    }));
    const f = b && b.query && b.query.pages && b.query.pages[0];
    const ii = f && !f.missing && f.imageinfo && f.imageinfo[0];
    if (!ii || !ii.thumburl || !/^https:\/\/(upload|thumb)\.wikimedia\.org\//.test(ii.thumburl)) return null;  // ウィキメディアの外の画像は出さない（縮小画像の配信元は thumb. に変わった。2026-12-19）
    const m = ii.extmetadata || {};
    return {
      src: ii.thumburl, w: ii.thumbwidth, h: ii.thumbheight, page: ii.descriptionurl,
      artist: plain(m.Artist && m.Artist.value) || '作者不明', license: plain(m.LicenseShortName && m.LicenseShortName.value) || 'ライセンス不明',
    };
  }
  function hideImage() { $('d-fig').hidden = true; $('d-img').removeAttribute('src'); }
  async function showImage(p) {
    hideImage();
    $('d-imgload').hidden = true;
    $('d-wp').hidden = true;
    if (!p.wiki) return;
    let got = imgCache.get(p.wiki);
    if (got === undefined) {
      $('d-imgload').hidden = false;
      refreshPopup();
      try {
        got = await fetchInfo(p.wiki);
        imgCache.set(p.wiki, got);  // 「画像なし」も覚える。通信の失敗は覚えない（あとでまた試せる）
      } catch (e) {
        got = null;
      }
      if (state.sel !== p.id) return;  // 待つあいだに別の場所が選ばれた
      $('d-imgload').hidden = true;
    }
    if (got && got.extract) {
      $('d-extract').textContent = got.extract;
      $('d-wp').hidden = false;
    }
    const info = got && got.image;
    if (!info) { refreshPopup(); return; }
    const img = $('d-img');
    img.onerror = () => { hideImage(); refreshPopup(); };
    img.onload = refreshPopup;
    img.alt = p.title + 'の写真';
    if (info.w && info.h) { img.width = info.w; img.height = info.h; }
    img.src = info.src;
    $('d-imglink').href = info.page;
    $('d-credit').textContent = '';
    const a = document.createElement('a');
    a.href = info.page; a.target = '_blank'; a.rel = 'noopener';
    a.textContent = '画像: ' + info.artist + '／' + info.license + '（ウィキメディア・コモンズ）';
    $('d-credit').appendChild(a);
    $('d-fig').hidden = false;
    refreshPopup();
  }


  // ---- 始め ----
  if (state.q) { $('q').value = state.q; state.person = personFor(state.q); state.theme = themeFor(state.q); }
  syncControls();
  syncSort();
  const m = /^#p=([\w-]+)$/.exec(location.hash);
  const first = m && BY_ID[m[1]] ? m[1] : null;
  apply();
  if (first) select(first, { instant: true });
  else if (state.person || state.theme) fitVisible();  // ?q=坂本龍馬・?theme=boshin で開いたら、その場所が全部見えるように
  // 現在地を出す（分かったら近くへ寄る。共有された場所で開いたとき・人が先に動かしたときは寄らない）
  locate(false);
  window.HISTORY_MAP = {
    state, select, setRange, setYears, setEra, toggleCat, locate, map, cluster, posAt, yearAt, setQuery,
    order: () => [...order.entries()],
    visibleIds: () => visible.map((p) => p.id),
    shownMarkers: () => (cluster ? cluster.getLayers().length + loose.getLayers().length : 0),
    trips: () => tripShown.map((x) => ({ name: x.t.name, ids: x.stops.map((p) => p.id) })),
    tripArrows: () => (tripLayer ? tripLayer.getLayers().length : 0),
    looseMarkers: () => (loose ? loose.getLayers().length : 0),
    layers: () => [cluster, loose, tripLayer].filter(Boolean),
    themes: () => THEMES.map((t) => ({ id: t.id, name: t.name, ids: t.ids })),
    showGuide,
  };
})();
