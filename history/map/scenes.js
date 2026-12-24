// 日本の歴史地図（試作）：戦いの布陣と動き。設計: docs/design/history_map.md（15 章）
// データ: ../scenes.js（tools/build_history_scenes.py が場面ごとに全部の隊の場所・ありさまを書き出したもの）
// 場面を順に送り、隊の印・動いた矢印・攻めた矢印を描く。開いているあいだは、ほかの点を隠す。
(function () {
  'use strict';
  const SCENES = window.HISTORY_SCENES || [];
  const H = window.HISTORY_MAP;
  const DETAIL = document.getElementById('detail');
  const $ = (id) => document.getElementById(id) || (DETAIL && DETAIL.querySelector('#' + id));
  if (!H || !SCENES.length) return;
  const map = H.map;
  const BY_ID = Object.fromEntries(SCENES.map((s) => [s.id, s]));
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const NAME_ZOOM = 14;   // これより寄ると、名字だけでなく下の名前まで出す（引いたときは名字）
  let cur = null, step = 0, layer = null, hidden = [];

  // 同じ戦いが地図に 2 つの点で出ていることがある（茶臼山と「天王寺・岡山の戦い」）ので、points でも引く
  const forPoint = (id) => SCENES.find((s) => s.point === id || (s.points || []).indexOf(id) >= 0);
  const forTheme = (id) => SCENES.find((s) => s.theme === id);

  // ---- 入口：説明の吹き出し・テーマの見出し・探し方の案内 ----
  function syncSelect(id) { $('d-scene-box').hidden = !forPoint(id); }
  function syncTheme(id) {
    const s = id && forTheme(id);
    $('person-scene-box').hidden = !s;
    if (s) $('person-scene').textContent = s.name.replace(/の戦い$/, '') + 'の布陣と動きを見る';
  }
  // 開いているあいだに一覧などで場所を選んだら、布陣と動きを閉じてふだんの地図に戻す
  document.addEventListener('hist:select', (e) => { syncSelect(e.detail.id); if (cur) close(); });
  document.addEventListener('hist:theme', (e) => syncTheme(e.detail.id));
  syncSelect(H.state.sel);
  syncTheme(H.state.theme && H.state.theme.id);
  $('d-scene').addEventListener('click', () => { const s = forPoint(H.state.sel); if (s) open(s.id, 0); });
  $('person-scene').addEventListener('click', () => { const s = forTheme(H.state.theme && H.state.theme.id); if (s) open(s.id, 0); });
  const chips = $('g-scenes');
  SCENES.forEach((s) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = s.name;
    b.addEventListener('click', () => { H.showGuide(false); open(s.id, 0); });
    chips.appendChild(b);
  });
  $('g-scenes-row').hidden = false;

  // ---- 開く・閉じる ----
  function setUrl() {
    const u = new URLSearchParams(location.search);
    if (cur) { u.set('scene', cur.id); u.set('step', String(step + 1)); } else { u.delete('scene'); u.delete('step'); }
    const q = u.toString();
    // #p=（選んだ場所）は消さない（開いたまま場所を選ぶと、共有のアドレスから場所が落ちた。2026-12-24）
    history.replaceState(null, '', location.pathname + (q ? '?' + q : '') + location.hash);
  }
  function open(id, n) {
    const s = BY_ID[id];
    if (!s) return false;
    if (H.state.sel) H.select(null);
    // 開いたままもう一度開いたとき（スマホのテーマの見出し・案内から）は、隠した点を覚え直さない
    // （覚え直すと空になり、閉じたあと地図の点が戻らなかった。2026-12-24）
    const again = !!cur;
    cur = s;
    // 戦場に合わせたあと、遅れて届いた現在地で地図を動かさない（東京にいると関ヶ原から東京へ飛んだ。2026-12-24）
    H.state.moved = true;
    if (map && !again) {
      if (!layer) layer = L.layerGroup();
      hidden = H.layers().filter((l) => map.hasLayer(l));
      hidden.forEach((l) => map.removeLayer(l));
      layer.addTo(map);
    }
    document.body.classList.add('scene-on');
    // PC で右の欄に重ねるとき、上の帯（題）の下から始める
    document.documentElement.style.setProperty('--scene-top', Math.round(document.getElementById('wrap').getBoundingClientRect().top) + 'px');
    if (map) map.invalidateSize({ pan: false });
    $('scene').hidden = false;
    $('sc-name').textContent = s.name + '（' + s.date + '）';
    $('sc-desc').textContent = s.desc;
    const src = $('sc-src');
    src.textContent = '出典：';
    s.sources.forEach((u, i) => {
      const a = document.createElement('a');
      a.href = u.url; a.target = '_blank'; a.rel = 'noopener';
      a.textContent = u.name;
      if (i) src.appendChild(document.createTextNode('・'));
      src.appendChild(a);
    });
    $('sc-legend').innerHTML = s.sides.map((x) => '<span class="lg" style="--c:' + x.color + '"><i></i>' + esc(x.name) + '</span>').join('')
      + '<span class="lg idle"><i></i>動かない</span><span class="lg rout"><i></i>敗走・退いた</span><span class="lg dead"><i></i>討死</span>';
    const dots = $('sc-dots');
    dots.textContent = '';
    s.steps.forEach((st, i) => {
      const li = document.createElement('li');
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = String(i + 1);
      b.setAttribute('aria-label', '場面 ' + (i + 1) + '：' + st.title);
      b.addEventListener('click', () => go(i));
      li.appendChild(b);
      dots.appendChild(li);
    });
    go(Math.max(0, Math.min(n || 0, s.steps.length - 1)), { first: true });
    return true;
  }
  function close() {
    if (!cur) return;
    cur = null;
    if (layer) { layer.clearLayers(); map.removeLayer(layer); }
    hidden.forEach((l) => l.addTo(map));
    hidden = [];
    $('scene').hidden = true;
    document.body.classList.remove('scene-on');
    if (map) map.invalidateSize({ pan: false });
    setUrl();
  }
  $('sc-close').addEventListener('click', close);
  $('sc-prev').addEventListener('click', () => go(step - 1));
  $('sc-next').addEventListener('click', () => go(step + 1));
  $('scene').addEventListener('keydown', (e) => {
    if (e.key === 'ArrowLeft') { e.preventDefault(); go(step - 1); }
    else if (e.key === 'ArrowRight') { e.preventDefault(); go(step + 1); }
    else if (e.key === 'Escape') close();
  });

  // ---- 場面を描く ----
  function sideOf(id) { return cur.sides.find((x) => x.id === id); }
  // 隊の印は旗（のぼり）：軍の色の旗に名字の 1 字。横に名前をいつも出す（寄ると下の名前まで）。2026-12-24 オーナー要望
  // 同じ場所に n 隊いるときは、旗を横に並べ、名前は最後の旗の右に縦に並べる
  // （名前が次の旗の下に隠れ、最後の 1 隊しか読めなかった。川中島の八幡原に 5 隊。2026-12-25）
  // 隣の陣が右にすぐある場所（鳴海城と善照寺砦など）は、場所に label: "left" を付けて、名前を旗の左に出す
  function unitIcon(u, v, k, n) {
    const [pid, status, side] = v;
    const left = cur.places[pid].label === 'left';
    const pos = left ? 'left:auto;right:' + (22 + k * 22) + 'px;top:' + (k * 15) + 'px' : n > 1 ? 'left:' + (20 + (n - 1 - k) * 22) + 'px;top:' + (k * 15) + 'px' : '';
    const tag = status && status !== 'fight' ? cur.status[status] : '';
    return L.divIcon({
      className: 'sc-unit st-' + (status || 'none') + (side !== u.side ? ' turned' : ''),
      html: '<span class="flag" style="--c:' + sideOf(side).color + '"><b>' + esc(u.flag) + '</b></span><span class="nm"' + (pos ? ' style="' + pos + '"' : '') + '><span class="sh">' + esc(u.short)
        + '</span><span class="full">' + esc(u.name) + '</span>' + (tag ? '<em>' + esc(tag) + '</em>' : '') + '</span>',
      // 旗の竿の根もとが陣の場所。同じ場所の隊は横にずらして重ねない
      iconSize: [18, 26], iconAnchor: [2 - k * 22, 26], tooltipAnchor: [8 + k * 22, -26],
    });
  }
  function ll(pid) { const p = cur.places[pid]; return [p.lat, p.lng]; }
  // 矢印の先：線の終わりの向きに回した ➤ を置く
  function head(a, b, color, cls) {
    const pa = map.project(a, 12), pb = map.project(b, 12);
    const deg = Math.atan2(pb.y - pa.y, pb.x - pa.x) * 180 / Math.PI;
    return L.marker(b, { interactive: false, keyboard: false, icon: L.divIcon({ className: 'sc-head ' + cls,
      html: '<span style="color:' + color + ';transform:rotate(' + deg.toFixed(1) + 'deg)">➤</span>', iconSize: [16, 16], iconAnchor: [8, 8] }) });
  }
  // 攻める矢印は、印に重ならないよう両端を少し縮める（地図の上の長さで）
  function shrink(a, b, px) {
    const z = map.getZoom(), pa = map.project(a, z), pb = map.project(b, z);
    const d = pa.distanceTo(pb);
    if (d < px * 2.5) return [a, b];
    const t = px / d;
    return [map.unproject(pa.add(pb.subtract(pa).multiplyBy(t)), z), map.unproject(pb.add(pa.subtract(pb).multiplyBy(t)), z)];
  }
  function draw() {
    if (!map) return;
    layer.clearLayers();
    const st = cur.steps[step];
    // 動き（前の場面の場所から、今の場所へ）
    const origins = new Set(), labels = new Set();
    st.moves.forEach((m) => {
      const v = st.units[m.unit];
      const color = sideOf(v[2]).color;
      const pts = m.path.map(ll);
      const rout = v[1] === 'rout' || v[1] === 'gone';
      L.polyline(pts, { color, weight: 3, opacity: 0.85, dashArray: rout ? '6 6' : null, interactive: false, className: 'sc-move' }).addTo(layer);
      head(pts[pts.length - 2], pts[pts.length - 1], color, 'mv').addTo(layer);
      if (!Object.values(st.units).some((x) => x[0] === m.path[0])) origins.add(m.path[0]);
    });
    // 軍の道すじ（大垣城・赤坂から関ヶ原へ）：軍ごとに太い線 1 本と、途中の向きの矢印
    (st.routes || []).forEach((r) => {
      const color = sideOf(r.side).color, pts = r.path.map(ll);
      L.polyline(pts, { color, weight: 7, opacity: 0.75, lineJoin: 'round', interactive: false, className: 'sc-route' }).addTo(layer);
      for (let i = 0; i + 1 < pts.length; i++) {
        const a = L.latLng(pts[i]), b = L.latLng(pts[i + 1]);
        head(a, L.latLng((a.lat + b.lat) / 2, (a.lng + b.lng) / 2), color, 'rt').addTo(layer);
      }
      head(pts[pts.length - 2], pts[pts.length - 1], color, 'rt').addTo(layer);
      // 名前は終わりの 1 つ手前に置く（地図は戦場に合わせるので、出発点は画面の外になることが多い）
      L.marker(pts[pts.length - 2], { interactive: false, keyboard: false, icon: L.divIcon({ className: 'sc-origin route',
        html: '<span class="dot"></span><span class="nm" style="color:' + color + '">' + esc(r.label) + '</span>', iconSize: [10, 10], iconAnchor: [5, 5] }) }).addTo(layer);
    });
    // 逃げた向き：その場から目当ての方へ短い矢印（長さは地図の上で約 1.2 km）
    st.toward.forEach((t) => {
      const v = st.units[t.unit];
      const a = L.latLng(ll(v[0])), b = L.latLng(ll(t.to));
      const d = a.distanceTo(b), k = Math.min(1, 1200 / d);
      const e = L.latLng(a.lat + (b.lat - a.lat) * k, a.lng + (b.lng - a.lng) * k);
      L.polyline([a, e], { color: '#6f6a60', weight: 3, opacity: 0.9, dashArray: '6 6', interactive: false, className: 'sc-toward' }).addTo(layer);
      head(a, e, '#6f6a60', 'tw').addTo(layer);
      labels.add(t.to + '|' + e.lat + '|' + e.lng);
    });
    // 通った所（島津の退き口ゆかりの地など）にも名前
    st.moves.forEach((m) => m.path.slice(1, -1).forEach((pid) => origins.add(pid)));
    labels.forEach((x) => {
      const [pid, lat, lng] = x.split('|');
      L.marker([+lat, +lng], { interactive: false, keyboard: false, icon: L.divIcon({ className: 'sc-origin to',
        html: '<span class="nm">' + esc(cur.places[pid].name) + '</span>', iconSize: [10, 10], iconAnchor: [5, 5] }) }).addTo(layer);
    });
    // 出発した場所（大垣城など、今は隊がいない所）は小さな丸と名前
    origins.forEach((pid) => {
      L.marker(ll(pid), { interactive: false, keyboard: false, icon: L.divIcon({ className: 'sc-origin',
        html: '<span class="dot"></span><span class="nm">' + esc(cur.places[pid].name) + '</span>', iconSize: [10, 10], iconAnchor: [5, 5] }) }).addTo(layer);
    });
    // 攻める矢印
    st.attacks.forEach(([a, b]) => {
      const va = st.units[a], vb = st.units[b];
      if (va[0] === vb[0]) return;
      const color = sideOf(va[2]).color;
      const [p, q] = shrink(ll(va[0]), ll(vb[0]), 12);
      L.polyline([p, q], { color, weight: 4, opacity: 0.9, dashArray: '9 6', interactive: false, className: 'sc-attack' }).addTo(layer);
      head(p, q, color, 'at').addTo(layer);
    });
    // 隊の印（同じ場所の隊は縦に並べる）
    const count = {}, total = {};
    cur.units.forEach((u) => { const pid = st.units[u.id][0]; total[pid] = (total[pid] || 0) + 1; });
    cur.units.forEach((u) => {
      const v = st.units[u.id];
      const k = count[v[0]] = (count[v[0]] || 0) + 1;
      const m = L.marker(ll(v[0]), { icon: unitIcon(u, v, k - 1, total[v[0]]), keyboard: false, title: u.name, zIndexOffset: v[1] === 'fight' ? 500 : 0 });
      const tag = v[1] && v[1] !== 'fight' ? '（' + cur.status[v[1]] + '）' : v[1] === 'fight' ? '（戦っている）' : '';
      m.bindTooltip('<b>' + esc(u.name) + '</b>' + esc(tag) + '<br>' + esc(sideOf(v[2]).name) + (v[2] !== u.side ? '（' + esc(sideOf(u.side).name) + 'から寝返り）' : '')
        + '・' + esc(cur.places[v[0]].name) + '<br>' + esc(u.note || ''), { className: 'sc-tip', direction: 'top' });
      m.addTo(layer);
    });
  }
  // 地図は開いたときに 1 回だけ、戦場（view）に合わせる。場面を送っても動かさない
  // （送るたびに位置が変わると、どこを見ていたか分からなくなる。2026-12-24 オーナー指摘）
  function frame() {
    if (!map) return;
    const b = L.latLngBounds(cur.view.map(ll));
    // 説明の枠に隠れる所を除いて合わせる（PC は右、スマホは下に枠がある）
    const box = $('scene').getBoundingClientRect(), mr = map.getContainer().getBoundingClientRect();
    // 枠が地図に重なっている分だけ空ける（PC は地図の外の右の欄に置くので 0）
    const right = box.left > mr.left + mr.width / 2 ? Math.max(0, mr.right - box.left) + 30 : 30;
    const bottom = box.top > mr.top + mr.height / 2 ? Math.max(0, mr.bottom - box.top) + 16 : 30;
    map.fitBounds(b, { paddingTopLeft: [50, 40], paddingBottomRight: [right, bottom], maxZoom: 15, animate: false });
  }
  function go(n, opt) {
    if (!cur) return;
    step = Math.max(0, Math.min(n, cur.steps.length - 1));
    const st = cur.steps[step];
    $('sc-no').textContent = '場面 ' + (step + 1) + ' / ' + cur.steps.length;
    $('sc-time').textContent = st.time;
    $('sc-title').textContent = st.title + (st.result ? '（' + st.result + '）' : '');
    $('sc-text').textContent = st.text;
    $('sc-prev').disabled = step === 0;
    $('sc-next').disabled = step === cur.steps.length - 1;
    $('sc-dots').querySelectorAll('button').forEach((b, i) => b.setAttribute('aria-current', String(i === step)));
    if (opt && opt.first) frame();
    draw();
    setUrl();
  }
  if (map) {
    const names = () => map.getContainer().classList.toggle('sc-names', map.getZoom() >= NAME_ZOOM);
    map.on('zoomend', names);
    names();
    // 縮尺を変えると攻める矢印の縮め方が変わるので描き直す
    map.on('zoomend', () => { if (cur) draw(); });
  }

  // ---- 始め：?scene=sekigahara&step=3 で開いたら、その場面を出す ----
  const u = new URLSearchParams(location.search);
  if (u.get('scene') && BY_ID[u.get('scene')]) {
    const n = parseInt(u.get('step') || '1', 10);
    open(u.get('scene'), Number.isFinite(n) ? n - 1 : 0);
  } else if (u.has('scene')) {
    setUrl();
  }

  window.HISTORY_SCENES_UI = {
    open, close, go,
    current: () => (cur ? { id: cur.id, step: step + 1, steps: cur.steps.length } : null),
    units: () => (layer ? layer.getLayers().filter((l) => l.options.title).map((l) => l.options.title) : []),
    lines: () => (layer ? layer.getLayers().filter((l) => l instanceof L.Polyline).map((l) => l.options.className) : []),
    origins: () => document.querySelectorAll('.sc-origin').length,
    view: () => (map ? [map.getCenter().lat, map.getCenter().lng, map.getZoom()] : null),
  };
})();
