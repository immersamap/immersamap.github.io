// 城下町の図（試作）。今の地図の上に、資料から描き直した城・町・寺社を出す。
// データは towns.js（tools/build_history_towns.py が作る）。仕様 docs/spec/history_town.md
(function () {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const say = (text) => { const m = $('mapmsg'); m.textContent = text; m.hidden = !text; };

  // 背景。今の地図は OpenStreetMap、写真は国土地理院
  const GSI = '<a href="https://maps.gsi.go.jp/development/ichiran.html" target="_blank" rel="noopener">国土地理院</a>';
  const BGS = [
    { id: 'now', name: '今の地図', cls: 'bg-osm', url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', max: 19,
      att: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors' },
    { id: 'photo', name: '今の写真', cls: 'bg-photo', url: 'https://cyberjapandata.gsi.go.jp/xyz/seamlessphoto/{z}/{x}/{y}.jpg', max: 18, att: GSI + '（今の空中写真）' },
  ];
  // 層ごとの見た目。種類は「形・色・字」の 2 つ以上で分ける
  const STYLE = {
    castle: { sw: '<span class="sw-area"></span>' },
    // 面の層。城の範囲（破線の青）と分けるため、線は実線にして色も変える
    // 一帯（広い面）は点線。名前は地図に出したままにする
    buke1694: { area: { color: '#1E5E3A', weight: 3, dashArray: '2 7', fillColor: '#6BBF8A', fillOpacity: 0.22 }, on: { weight: 5, color: '#B8001F', dashArray: '2 7' }, zone: true, sw: '<span class="sw-zone"></span>' },
    // 切絵図から読んだ区画。測量図でないので点線（目安）。色は紫で、ほかの面と分ける
    machi1852: { name: { cls: 'fl-machi', max: 8, text: () => '町家' }, area: { color: '#A65A00', weight: 1, fillColor: '#F29A2E', fillOpacity: 0.5 }, on: { weight: 2.5, color: '#B8001F' }, under: true, sw: '<span class="sw-machi"></span>' },
    buke1852: { name: { cls: 'fl-buke', max: 8, text: () => '武家地' }, area: { color: '#2E7D4F', weight: 1, fillColor: '#7CC796', fillOpacity: 0.32 }, on: { weight: 2.5, color: '#B8001F' }, under: true, sw: '<span class="sw-buke"></span>' },
    machi_ezu: { name: { cls: 'fl-machi', max: 8, text: () => '町家' }, area: { color: '#A65A00', weight: 1, fillColor: '#F29A2E', fillOpacity: 0.5 }, on: { weight: 2.5, color: '#B8001F' }, under: true, sw: '<span class="sw-machi"></span>' },
    buke_ezu: { name: { cls: 'fl-buke', max: 8, text: () => '武家地' }, area: { color: '#2E7D4F', weight: 1, fillColor: '#7CC796', fillOpacity: 0.32 }, on: { weight: 2.5, color: '#B8001F' }, under: true, sw: '<span class="sw-buke"></span>' },
    ashi_ezu: { name: { cls: 'fl-ashi', max: 8, text: () => '足軽町' }, area: { color: '#2F5C9E', weight: 1, dashArray: '2 3', fillColor: '#8FB3E8', fillOpacity: 0.42 }, on: { weight: 2.5, color: '#B8001F' }, under: true, sw: '<span class="sw-ashi"></span>' },
    kirie1852: { name: { cls: 'fl-kirie', text: (f) => f.name.split('（')[0].replace(/の(上|中|下)?屋敷$/, '') }, area: { color: '#5B3A8C', weight: 2, dashArray: '5 4', fillColor: '#B79BE0', fillOpacity: 0.38 }, sw: '<span class="sw-kirie"></span>' },
    moat: { area: { color: '#1F6FA8', weight: 1.5, fillColor: '#4FA3D9', fillOpacity: 0.6 }, sw: '<span class="sw-moat"></span>' },
    lot1873: { area: { color: '#8A4B00', weight: 1.5, fillColor: '#F2A93B', fillOpacity: 0.5 }, sw: '<span class="sw-lot"></span>' },
    samurai1694: { area: { color: '#1E5E3A', weight: 1.5, fillColor: '#4FA873', fillOpacity: 0.45 }, sw: '<span class="sw-lot sw-sam"></span>' },
    // 埋められた堀。水色の破線
    canal: { color: '#2F7FB8', weight: 6, opacity: 0.85, label: 'tl-canal', dash: '10 7' },
    bank: { color: '#8B5A2B', weight: 5, opacity: 0.9 },
    town: { color: '#E07B00', weight: 9, opacity: 0.72, label: 'tl-street' },
    monzen: { color: '#7A4FB5', weight: 7, opacity: 0.75, label: 'tl-monzen', dash: '2 11' },
  };
  const ICON = { gate: 'tm-gate', samurai: 'tm-samurai', town: 'tm-town', shop: 'tm-shop', iwane: 'tm-iwane' };
  const LABEL_ZOOM = 15;   // 通りの名前を出す縮尺
  const POINT_ZOOM = 17;   // 印の名前を出す縮尺

  const state = { town: null, bg: 'now', shown: true, op: 100, off: {}, groups: {}, labels: [], fits: [], marks: {}, lots: {}, sel: null, tile: null, sky: { on: false, op: 100, layer: null, hid: [] } };
  let map = null;

  function pick() {
    const all = window.HISTORY_TOWNS;
    if (!Array.isArray(all) || !all.length) return null;
    const q = new URLSearchParams(location.search);
    let want = q.get('town');
    state.area = q.get('area');
    // 磐音の江戸は、城下町の図から外して専用のページ（/iwane/map/）へ移した（2026-12-28）。前のアドレスはそちらへ送る
    const moved = { iwane: state.area, iwane_kanda: 'kanda' };
    if (Object.prototype.hasOwnProperty.call(moved, want) && !all.some((t) => t.id === 'iwane')) {
      const a = moved[want];
      state.moving = true;
      location.replace('../../iwane/map/' + (location.protocol === 'file:' ? 'index.html' : '') + (a ? '?area=' + encodeURIComponent(a) : ''));
      return null;
    }
    const hit = all.find((t) => t.id === want);
    if (want && !hit) state.unknown = true;
    const bg = q.get('bg');
    if (BGS.some((b) => b.id === bg)) state.bg = bg;
    state.skyFirst = q.get('sky') === '1';
    return hit || all[0];
  }

  function iconClass(f) {
    if (f.layer === 'temple') return f.mark === '社' ? 'tm-shrine' : 'tm-temple';
    return ICON[f.layer] || 'tm-gate';
  }
  function icon(f, on) {
    // すぐ隣の印と重なる所は、データの shift（px）だけずらす
    const sh = f.shift || [0, 0];
    return L.divIcon({ className: '', iconSize: [24, 24], iconAnchor: [12 - sh[0], 12 - sh[1]],
      html: '<div class="tm ' + iconClass(f) + (on ? ' on' : '') + '" style="width:24px;height:24px"><span>' + esc(f.mark) + '</span></div>' });
  }

  // 選んだ印・区画を目立たせる（on=false で元に戻す）
  function mark(f, on) {
    if (!f) return;
    if (state.marks[f.id]) state.marks[f.id].setIcon(icon(f, on));
    if (state.lots[f.id]) state.lots[f.id].setStyle(on ? (STYLE[f.layer].on || { weight: 4, color: '#B8001F', fillOpacity: 0.75 }) : STYLE[f.layer].area);
  }
  function show(f) {
    mark(state.sel, false);
    state.sel = f;
    mark(f, true);
    $('d-name').textContent = f.name;
    $('d-approx').hidden = !f.approx;
    $('d-text').textContent = f.text;
    const a = $('d-src');
    a.textContent = f.src.name; a.href = f.src.url;
    $('detail').hidden = false;
    $('hint').hidden = true;
  }
  function hide() {
    mark(state.sel, false);
    state.sel = null;
    $('detail').hidden = true;
    $('hint').hidden = false;
  }

  function draw(t) {
    t.layers.forEach((l) => { state.groups[l.id] = L.layerGroup(); });
    t.features.forEach((f) => {
      const g = state.groups[f.layer];
      let layer;
      // 印の横に出す名前。小説の場所は長い断り書き（印の形と色・説明で分かる）を省く
      const tip = esc(f.name.replace(/（小説の中の場所・目安）$/, ''));
      if (f.type === 'area') {
        const a = (STYLE[f.layer] || {}).area;
        layer = L.polygon(f.rings || f.ring, a || { color: '#2F5D8C', weight: 2.5, dashArray: '7 6', fillColor: '#2F5D8C', fillOpacity: 0.13 });
        if (a) {
          // 区画は小さいので名前を出したままにしない。指を合わせたとき・選んだときに分かるようにする
          if (STYLE[f.layer].zone) {
            layer.bindTooltip(esc(f.name.split('：')[0]), { permanent: true, direction: 'center', offset: f.shift || [0, 0], className: 'tl tl-zone', interactive: true });
            state.labels.push({ layer: layer, zoom: t.label_zoom || LABEL_ZOOM, f: f });
          } else {
            layer.bindTooltip(tip, { sticky: true, className: 'tl' });
          }
          // 広がり（何区画もまとめた面）は、名前のある区画の下に敷く。出し入れしても上に来ないように
          if (STYLE[f.layer].under) layer.on('add', () => layer.bringToBack());
          state.lots[f.id] = layer;
          // 面の中に名前を書く（押さなくても分かるように）。面に収まる縮尺のときだけ出す
          if (STYLE[f.layer].name) fitLabels(f, layer, g, t);
        }
      } else if (f.type === 'line') {
        const s = STYLE[f.layer] || STYLE.bank;
        layer = L.polyline(f.path, { color: s.color, weight: s.weight, opacity: s.opacity, lineCap: 'round', dashArray: s.dash || null });
        if (s.label) {
          // 名前は線のどちら側に出すかをデータで決める（並んだ通りの名前が重ならないように）
          const off = { left: [-7, 0], right: [7, 0], top: [0, -6], bottom: [0, 6] }[f.label] || [0, 0];
          layer.bindTooltip(tip, { permanent: true, direction: f.label || 'center', offset: off, className: 'tl ' + s.label, interactive: true });
          state.labels.push({ layer: layer, zoom: t.label_zoom || LABEL_ZOOM, f: f });
        }
      } else {
        layer = L.marker(f.at, { icon: icon(f, false), title: f.name, alt: f.name, keyboard: true });
        // 名前を印のどちら側に出すか（近い印どうしで名前が重ならないように、データで決める）
        const dir = f.label || 'right';
        const sh = f.shift || [0, 0];
        const off = { left: [-14, 0], right: [14, 0], top: [0, -14], bottom: [0, 14] }[dir];
        layer.bindTooltip(tip, { permanent: true, direction: dir, offset: [off[0] + sh[0], off[1] + sh[1]], className: 'tl' });
        state.labels.push({ layer: layer, zoom: t.point_zoom || POINT_ZOOM, f: f });
        state.marks[f.id] = layer;
      }
      layer.on('click', (e) => { L.DomEvent.stopPropagation(e); show(f); });
      g.addLayer(layer);
    });
    // 面 → 線 → 印 の順に重ねる（層の並びのまま足すと、あとの面が印を隠す）
    t.layers.forEach((l) => { if (!state.off[l.id]) state.groups[l.id].addTo(map); });
    labels();
  }

  function ringArea(r) { let s = 0; for (let i = 0; i < r.length; i++) { const a = r[i], b = r[(i + 1) % r.length]; s += a[1] * b[0] - b[1] * a[0]; } return s / 2; }
  function ringCenter(r) {
    const A = ringArea(r); let y = 0, x = 0;
    for (let i = 0; i < r.length; i++) { const a = r[i], b = r[(i + 1) % r.length]; const c = a[1] * b[0] - b[1] * a[0]; y += (a[0] + b[0]) * c; x += (a[1] + b[1]) * c; }
    return [y / (6 * A), x / (6 * A)];
  }
  function inRing(p, r) {
    let n = false;
    for (let i = 0; i < r.length; i++) { const a = r[i], b = r[(i + 1) % r.length]; if ((a[1] > p[1]) !== (b[1] > p[1]) && p[0] < a[0] + (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1])) n = !n; }
    return n;
  }
  function fitLabels(f, owner, g, t) {
    const st = STYLE[f.layer].name;
    // 区画は 1 つずつ（「津軽越中守」）、広がりは大きな輪から数個だけ（「町家」「武家地」）
    const text = st.text(f);
    const rings = f.rings ? f.rings.slice().sort((a, b) => Math.abs(ringArea(b)) - Math.abs(ringArea(a))).slice(0, st.max) : [f.ring];
    const lots = f.rings ? t.features.filter((x) => x.ring && STYLE[x.layer] && STYLE[x.layer].name) : [];
    rings.forEach((r, i) => {
      const c = ringCenter(r);
      if (!inRing(c, r) || lots.some((x) => inRing(c, x.ring))) return;   // 名前つきの区画の上には書かない
      const w = Math.ceil(text.length * 11.5) + 2;
      const m = L.marker(c, { interactive: false, keyboard: false, opacity: 0, icon: L.divIcon({ className: 'fl ' + st.cls, iconSize: [w, 16], html: esc(text) }) });
      g.addLayer(m);
      state.fits.push({ id: f.id + (f.rings ? '#' + i : ''), text: text, mark: m, owner: owner, box: L.latLngBounds(r), w: w, on: false });
    });
  }

  function labels() {
    const z = map.getZoom();
    state.fits.forEach((x) => {
      const a = map.latLngToContainerPoint(x.box.getNorthWest()), b = map.latLngToContainerPoint(x.box.getSouthEast());
      x.on = map.hasLayer(x.owner) && b.x - a.x >= x.w && b.y - a.y >= 18;
      x.mark.setOpacity(x.on ? 1 : 0);
    });
    state.labels.forEach((x) => {
      const tt = x.layer.getTooltip();
      if (!tt) return;
      const want = z >= x.zoom && map.hasLayer(x.layer);
      if (want && !map.hasLayer(tt)) x.layer.openTooltip();
      if (!want && map.hasLayer(tt)) x.layer.closeTooltip();
    });
  }

  function toggle(id) {
    const g = state.groups[id];
    if (!g) return;
    state.off[id] = !state.off[id];
    if (state.off[id]) {
      if (state.sel && state.sel.layer === id) hide();
      map.removeLayer(g);
    } else {
      g.addTo(map);
    }
    const b = document.querySelector('#legend button[data-layer="' + id + '"]');
    if (b) b.setAttribute('aria-pressed', String(!state.off[id]));
    labels();
  }

  // 昔の図をまとめて出し入れし、濃さを変える。層ごとの出し入れ（印の見方）はそのまま残る
  function overlay(shown, op) {
    state.shown = !!shown;
    const v = Number(op);
    state.op = Number.isFinite(v) ? Math.max(10, Math.min(100, Math.round(v / 10) * 10)) : 100;   // 数でなければ 100%
    ['overlayPane', 'shadowPane', 'markerPane', 'tooltipPane'].forEach((n) => {
      const p = map.getPane(n);
      p.style.opacity = String(state.op / 100);
      p.style.visibility = state.shown ? '' : 'hidden';
    });
    $('ovl-on').checked = state.shown;
    $('ovl-op').value = String(state.op);
    $('ovl-op').disabled = !state.shown;
    $('ovl-val').textContent = state.op + '%';
    $('legendbox').classList.toggle('off', !state.shown);
    if (!state.shown && state.sel) hide();
  }

  // 空からの想像図（AI で描いた絵を 1 枚、範囲に合わせて重ねる）。出している間は断り書きを出し、絵にかぶる広い面を引っこめる。
  // 開いたままもう一度呼ばれても、引っこめた層の覚えを失わないようにする
  function sky(on, op) {
    const k = (state.town.sky || [])[0], y = state.sky;
    if (!k || !map) return false;
    const v = Number(op === undefined ? y.op : op);
    y.op = Number.isFinite(v) ? Math.max(30, Math.min(100, Math.round(v / 10) * 10)) : 100;
    on = !!on;
    if (on && !y.layer) {
      const pane = map.createPane('skyPane');
      pane.style.zIndex = 250;            // 背景（200）の上、面・線（400）の下
      pane.style.pointerEvents = 'none';
      // 絵の場所は、データのファイル（towns.js）のあるフォルダから見て決める
      const ds = document.querySelector('script[src$="towns.js"]');
      const url = new URL(k.image, ds ? ds.src : location.href).href;
      y.layer = L.imageOverlay(url, k.bounds, { pane: 'skyPane', interactive: false, alt: k.name, className: 'skyimg',
        attribution: esc(k.credit) });
      // 読めなかった絵は捨てる（次に押したとき、読み直す）
      y.layer.on('error', () => { sky(false); y.layer = null; state.sky.loaded = false; say('想像図の絵を読み込めませんでした。少しおいて、もう一度押してください。'); });
      y.layer.on('load', () => { state.sky.loaded = true; });
    }
    if (on !== y.on) {
      y.on = on;
      if (on) {
        say('');
        y.layer.addTo(map);
        y.hid = (k.hide || []).filter((id) => state.groups[id] && !state.off[id]);
        y.hid.forEach(toggle);
        // 絵が画面の 4 分の 1 も見えていないときだけ、絵の範囲へ地図を合わせる（見えているときは動かさない）
        const v = map.getBounds(), b = L.latLngBounds(k.bounds);
        const cut = Math.max(0, Math.min(v.getNorth(), b.getNorth()) - Math.max(v.getSouth(), b.getSouth())) * Math.max(0, Math.min(v.getEast(), b.getEast()) - Math.max(v.getWest(), b.getWest()));
        const small = Math.min((b.getNorth() - b.getSouth()) * (b.getEast() - b.getWest()), (v.getNorth() - v.getSouth()) * (v.getEast() - v.getWest()));
        if (cut < 0.25 * small) {
          hide();
          fitTo(k.bounds);
          if (k.area) { state.area = k.area; document.querySelectorAll('#areas button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.area === k.area))); }
        }
      } else {
        if (y.layer) map.removeLayer(y.layer);
        y.hid.filter((id) => state.off[id]).forEach(toggle);
        y.hid = [];
      }
    }
    if (y.layer) y.layer.setOpacity(y.op / 100);
    $('sky-on').setAttribute('aria-pressed', String(y.on));
    $('sky-opl').hidden = !y.on;
    $('sky-op').value = String(y.op);
    $('sky-val').textContent = y.op + '%';
    const n = $('skynote');
    n.hidden = !y.on;
    n.style.top = ($('bg').offsetHeight + 18) + 'px';
    return true;
  }

  function setBg(id) {
    const b = BGS.find((x) => x.id === id);
    if (!b) return;
    state.bg = id;
    if (state.tile) map.removeLayer(state.tile);
    state.tile = L.tileLayer(b.url, { maxNativeZoom: b.max, maxZoom: 19, minZoom: 13, attribution: b.att }).addTo(map);
    state.tile.bringToBack();
    $('map').classList.remove('bg-osm', 'bg-photo');
    $('map').classList.add(b.cls);
    document.querySelectorAll('#bg button').forEach((x) => x.setAttribute('aria-pressed', String(x.dataset.bg === id)));
    townLinks();
    const q = new URLSearchParams(location.search);
    if (id === 'now') q.delete('bg'); else q.set('bg', id);
    const s = q.toString();
    try { history.replaceState(null, '', location.pathname + (s ? '?' + s : '')); } catch (e) { /* file:// では書けないことがある */ }
  }

  // 町の切り替え。アドレスの town を替えて開き直す（背景の選びは引き継ぐ）
  function townLinks() {
    const all = window.HISTORY_TOWNS, t = state.town;
    $('towns').innerHTML = all.map((x) =>
      '<a href="?town=' + encodeURIComponent(x.id) + (state.bg !== 'now' ? '&bg=' + state.bg : '') + '"' + (x.id === t.id ? ' aria-current="page"' : '') + '>' + esc(x.name) + '</a>').join('');
    $('towns').hidden = all.length < 2;
  }

  function swatch(l, t) {
    const s = STYLE[l.id];
    if (s && s.sw) return s.sw;
    // 線のある層は線、印のある層は印を字の種類ごとに 1 つずつ（寺と社など）。両方あれば両方
    const mine = t.features.filter((f) => f.layer === l.id);
    const line = s && mine.some((f) => f.type !== 'point')
      ? '<span class="sw-line" style="border-top-color:' + s.color + (s.dash ? ';border-top-style:dotted' : '') + '"></span>' : '';
    const seen = {};
    return line + mine.filter((f) => f.type === 'point').filter((f) => {
      const c = iconClass(f); if (seen[c]) return false; seen[c] = true; return true;
    }).map((f) => '<span class="tm ' + iconClass(f) + '" style="width:20px;height:20px;font-size:11px"><span>' + esc(f.mark) + '</span></span>').join('');
  }

  function panel(t) {
    document.title = t.title + '｜' + (document.body.dataset.suite || '城下町の図（試作）');
    // 町の切り替え。アドレスの town を替えて開き直す（背景の選びは引き継ぐ）
    townLinks();
    $('era').textContent = t.era;
    $('title').textContent = t.title;
    $('intro').textContent = t.intro;
    // 広い図は、範囲ごとに地図を合わせるボタンを出す（図は 1 つのまま）
    const ar = $('areas');
    if (ar && t.areas && t.areas.length) {
      ar.innerHTML = '<span>場所へ動かす</span>' + t.areas.map((a) => '<button type="button" data-area="' + esc(a.id) + '" aria-pressed="false">' + esc(a.name) + '</button>').join('');
      ar.hidden = false;
      ar.addEventListener('click', (e) => { const b = e.target.closest('button[data-area]'); if (b) goArea(b.dataset.area); });
    }
    $('aboutlist').innerHTML = t.about.map((a) => '<li>' + esc(a) + '</li>').join('');
    $('sources').innerHTML = t.sources.map((s) => '<li><a href="' + esc(s.url) + '" target="_blank" rel="noopener">' + esc(s.name) + '</a></li>').join('');
    $('legend').innerHTML = t.layers.map((l) =>
      '<li><button type="button" data-layer="' + esc(l.id) + '" aria-pressed="true"><span class="sw">' + swatch(l, t) + '</span>' + esc(l.name) + '</button></li>').join('');
    $('legend').addEventListener('click', (e) => { const b = e.target.closest('button[data-layer]'); if (b) toggle(b.dataset.layer); });
    // 背景の切り替えの右に、昔の図（重ねた線・面・印）の出し入れと濃さ
    $('bg').innerHTML = BGS.map((b) => '<button type="button" data-bg="' + b.id + '" aria-pressed="false">' + esc(b.name) + '</button>').join('') +
      '<span id="ovl"><label><input type="checkbox" id="ovl-on" checked> 昔の図を出す</label>' +
      '<label>濃さ <input type="range" id="ovl-op" min="10" max="100" step="10" value="100"> <output id="ovl-val" for="ovl-op">100%</output></label></span>';
    $('ovl-on').addEventListener('change', (e) => overlay(e.target.checked, state.op));
    $('ovl-op').addEventListener('input', (e) => overlay(state.shown, Number(e.target.value)));
    $('bg').addEventListener('click', (e) => { const b = e.target.closest('button[data-bg]'); if (b) setBg(b.dataset.bg); });
    // 空からの想像図のある図だけ、ボタン・濃さ・断り書きを足す
    const k = (t.sky || [])[0];
    if (k) {
      $('bg').classList.add('has-sky');
      $('bg').insertAdjacentHTML('beforeend', '<span id="sky"><button type="button" id="sky-on" aria-pressed="false">' + esc(k.name) + '</button>' +
        '<label id="sky-opl" hidden>絵の濃さ <input type="range" id="sky-op" min="30" max="100" step="10" value="100"> <output id="sky-val" for="sky-op">100%</output></label></span>');
      const n = document.createElement('p');
      n.id = 'skynote'; n.hidden = true; n.setAttribute('role', 'note'); n.textContent = k.note;
      $('mapbox').appendChild(n);
      $('sky-on').addEventListener('click', () => sky(!state.sky.on));
      $('sky-op').addEventListener('input', (e) => sky(state.sky.on, Number(e.target.value)));
      window.addEventListener('resize', () => { if (state.sky.on) sky(true); });
    }
    $('d-close').addEventListener('click', hide);
  }

  // 範囲（areas）に地図を合わせる。上の背景の切り替え・右の印の見方に、印が隠れないように空ける
  function fitTo(view) {
    const t = state.town, box = L.latLngBounds(view);
    const narrow = window.matchMedia('(max-width: 760px)').matches;
    map.fitBounds(box, { animate: false, paddingTopLeft: [10, 52], paddingBottomRight: [narrow ? 10 : 150, 10] });
    // せまい画面で全体を入れると印が重なる町（江戸）は、通りの名前が出る縮尺まで寄って開く
    if (t.label_zoom && map.getZoom() < t.label_zoom) map.setView(box.getCenter(), t.label_zoom, { animate: false });
  }
  function goArea(id) {
    const a = (state.town.areas || []).find((x) => x.id === id);
    if (!a || !map) return false;
    hide();
    // 1 つの範囲だけの想像図（area つき）は、ほかの範囲へ動くときに消して、引っこめた面を戻す。全部の範囲を覆う絵は出したまま
    const k = (state.town.sky || [])[0];
    if (k && state.sky.on && k.area && k.area !== a.id) sky(false);
    fitTo(a.view);
    state.area = a.id;
    document.querySelectorAll('#areas button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.area === a.id)));
    return true;
  }

  function start() {
    const t = pick();
    if (state.moving) return;
    if (!t) { say('図のデータを読み込めませんでした。少しおいて、もう一度開いてください。'); return; }
    state.town = t;
    panel(t);
    if (!window.L) { say('地図の部品を読み込めませんでした。通信を確かめて、もう一度開いてください。'); return; }
    // 開いたときは城と町人の町（view）に合わせる。動かせる範囲は、離れた寺社まで入る広さ
    const box = L.latLngBounds(t.view);
    const all = L.latLngBounds(t.view);
    t.features.forEach((f) => { (f.at ? [f.at] : (f.path || f.ring || f.rings.flat())).forEach((p) => all.extend(p)); });
    map = L.map('map', { zoomControl: false, minZoom: 13, maxZoom: 19, maxBounds: all.pad(0.5), maxBoundsViscosity: 0.8 });
    L.control.zoom({ position: 'bottomright' }).addTo(map);
    L.control.scale({ imperial: false, position: 'bottomleft' }).addTo(map);
    const first = (t.areas || []).find((a) => a.id === state.area) || (t.areas || [])[0];
    fitTo(first ? first.view : box);
    if (first) { state.area = first.id; document.querySelectorAll('#areas button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.area === first.id))); }
    setBg(state.bg);
    draw(t);
    map.on('zoomend', labels);
    map.on('click', hide);
    if (state.skyFirst) sky(true);
    if (state.unknown) say('その町の図はまだありません。' + t.name + 'を出しています。');
    window.__townApi = {
      town: () => t.id,
      area: () => state.area || null,
      goArea: goArea,
      bg: () => state.bg,
      setBg: setBg,
      overlay: () => [state.shown, state.op],
      setOverlay: overlay,
      sky: () => [state.sky.on, state.sky.op, !!state.sky.loaded],
      setSky: sky,
      toggle: toggle,
      visible: () => t.layers.reduce((o, l) => { o[l.id] = map.hasLayer(state.groups[l.id]); return o; }, {}),
      open: (id) => { const f = t.features.find((x) => x.id === id); if (f) show(f); return !!f; },
      selected: () => (state.sel ? state.sel.id : null),
      zoom: () => map.getZoom(),
      setZoom: (z) => { map.setZoom(z, { animate: false }); },
      center: () => { const c = map.getCenter(); return [c.lat, c.lng]; },
      px: (id) => { const f = t.features.find((x) => x.id === id); const p = map.latLngToContainerPoint(f.at || (f.path || f.ring || f.rings[0])[0]); const s = f.shift || [0, 0]; return [p.x + s[0], p.y + s[1]]; },
      llPx: (ll) => { const c = map.latLngToContainerPoint(ll); return [c.x, c.y]; },
      ringPx: (id) => t.features.find((x) => x.id === id).ring.map((p) => { const c = map.latLngToContainerPoint(p); return [c.x, c.y]; }),
      focus: (id, z) => { const f = t.features.find((x) => x.id === id); map.setView(f.at || (f.path || f.ring || f.rings[0])[0], z, { animate: false }); },
      fitShown: () => state.fits.filter((x) => x.on).map((x) => [x.id, x.text]),
      labelsShown: () => state.labels.filter((x) => map.hasLayer(x.layer.getTooltip())).map((x) => x.f.id),
    };
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
