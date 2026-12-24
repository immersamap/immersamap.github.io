// 海外の「今はない場所」（/overseas/・/en/overseas/ が読む。2026-12-08 本番へ。仕様 docs/spec/overseas_lost_places.md）
// データ: overseas/lost_places/<地域>.js（tools/build_lost_places_overseas.py が Wikidata から作る）。
//   地図の真ん中がその地域に入ったときに、その地域のファイルだけ <script> で読む。
// 引いているとき（ズーム13未満）は種類の色の点（canvas）、寄ったら種類のアイコン（画面内のものだけ作る）。
// 点を押す → あった期間と重なるその地域の空中写真を（多ければ8つに間引いて）選び、その地点のタイルを1枚ずつ読んで確かめてからボタンを出す。
(() => {
  'use strict';
  const api = window.__overseasApi;
  if (!api) { console.error('lost.js: overseas.js の窓口（__overseasApi）が無い'); return; }
  const { map, lang } = api;
  const EN = lang === 'en';
  // データの置き場所は lost.js と同じフォルダの lost_places/（英語のページ /en/overseas/ から読んでも同じ所）
  const DATA_DIR = new URL('lost_places/', (document.currentScript && document.currentScript.src) || location.href).href;
  const T = (ja, en) => EN ? en : ja;

  // ページの地域 → データのファイル（台北は台湾、ルール地方は NRW、カタルーニャ・バスクはスペインのファイルに入っている）
  const FILE_OF = { jp:'jp', tpe:'tw', tw:'tw', ch:'ch', wien:'wien', berlin:'berlin', nrw:'nrw', ruhr:'nrw', vl:'vl', bru:'bru', fr:'fr', es:'es', cat:'es', eus:'es', us_de:'us', us_nj:'us', us_ri:'us', us_dc:'us', toronto:'toronto', us_ct:'us' };
  const GROUPS = [
    { key:'stadium',   label:['球場・競技場', 'Stadiums & sports'],           icon:'ti-building-stadium',  color:'#dc2626', on:true },
    { key:'amusement', label:['遊園地・動物園・公園', 'Amusement parks & zoos'], icon:'ti-building-carousel', color:'#db2777', on:true },
    { key:'theater',   label:['劇場・映画館・ホール', 'Theaters & cinemas'],     icon:'ti-masks-theater',     color:'#9333ea', on:true },
    { key:'museum',    label:['博物館・美術館', 'Museums & libraries'],         icon:'ti-building-bank',     color:'#4f46e5', on:true },
    { key:'shop',      label:['百貨店・お店', 'Stores & restaurants'],          icon:'ti-building-store',    color:'#ea580c', on:true },
    { key:'hotel',     label:['ホテル・浴場', 'Hotels & baths'],                icon:'ti-bed',               color:'#0891b2', on:true },
    { key:'hospital',  label:['病院', 'Hospitals'],                            icon:'ti-building-hospital', color:'#16a34a', on:true },
    { key:'industry',  label:['工場・発電所・鉱山', 'Factories, power & mines'],  icon:'ti-building-factory-2',color:'#a16207', on:true },
    { key:'transport', label:['空港・橋など', 'Airports, bridges, etc.'],       icon:'ti-plane',             color:'#0369a1', on:true },
    { key:'other',     label:['建物・その他', 'Buildings & others'],            icon:'ti-building',          color:'#525252', on:true },
    { key:'station',   label:['廃止された駅', 'Closed stations'],               icon:'ti-train',             color:'#334155', on:false },
  ];
  const GROUP = Object.fromEntries(GROUPS.map(g => [g.key, g]));
  const ICON_ZOOM = 13;
  const LOAD_TIMEOUT_MS = 10000;
  const PROBE_TIMEOUT_MS = 8000;
  const MAX_PROBES = 8;
  const PHOTO_ZOOM = 17;
  const LATEST = 2026;   // overseas.js で「最新」の写真は start:2026

  const lost = {
    files:{},            // ファイル名 → 'loading' | 'ok' | 'failed'
    items:[], on:{}, eraFilter:true, master:false,   // 最初は切っておく（2026-12-07 オーナー要望）
    dots:new Map(), pins:new Map(), shown:new Map(), layer:null, renderer:null,
    probeCache:new Map(), openQid:null, forcedQid:null, region:null,
  };
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' }[c]));

  // ============ 名前・年・出典 ============
  const nameOf = (p) => EN ? (p.name_en || p.name_local || p.name_ja) : (p.name_ja || p.name_en || p.name_local);
  const typeOf = (p) => EN ? (p.type_en || p.type_ja) : (p.type_ja || p.type_en);
  function wikiOf(p) {
    const cands = EN ? [['en', p.enwiki], [null, p.localwiki], ['ja', p.jawiki]] : [['ja', p.jawiki], ['en', p.enwiki], [null, p.localwiki]];
    for (const [l, v] of cands) {
      if (!v) continue;
      const [code, title] = l ? [l, v] : [v.slice(0, v.indexOf(':')), v.slice(v.indexOf(':') + 1)];
      if (!/^[a-z-]{2,8}$/.test(code) || !title) continue;
      return `https://${code}.wikipedia.org/wiki/${encodeURIComponent(title.replace(/ /g, '_'))}`;
    }
    return null;
  }
  const yearsText = (p) => EN ? `${p.start ?? '?'}–${p.end}` : `${p.start != null ? p.start + '年' : '？'}〜${p.end}年`;

  // 写真の撮影期間 [始め, 終わり]（最新は null）
  function photoRange(e) {
    if (!e || e.start >= LATEST) return null;
    return [e.start, e.end ?? e.start];
  }
  // いま見ている写真の撮影期間（昔の空中写真のときだけ）
  function activeEra() {
    const c = api.current();
    return c.kind === 'photo' ? photoRange(c.era) : null;
  }
  // その期間に建っていたか（できた年が分からないものは、なくなる前ならあったとみなす）
  const existedDuring = (p, r) => p.end > r[0] && (p.start == null || p.start <= r[1]);

  // あった期間と重なるその地域の昔の空中写真。多いとき（スイス・NRW は毎年ある）は8つに間引く。
  // なくなる直前（最後）と、できた直後（最初）は必ず残し、間は等しく選ぶ
  function candidatePhotos(p) {
    const region = api.countries.find(c => c.id === p.region);
    if (!region) return [];
    const list = region.photos.filter(e => {
      const r = photoRange(e);
      return r && r[0] < p.end && (p.start == null || r[1] >= p.start);
    });
    if (list.length <= MAX_PROBES) return list;
    const picked = new Set();
    for (let i = 0; i < MAX_PROBES; i++) picked.add(Math.round(i * (list.length - 1) / (MAX_PROBES - 1)));
    return [...picked].sort((a, b) => a - b).map(i => list[i]);
  }

  // ============ その地点に写真があるか ============
  function tileXY(lat, lng, z) {
    const n = 2 ** z;
    return [Math.floor((lng + 180) / 360 * n), Math.floor((1 - Math.asinh(Math.tan(lat * Math.PI / 180)) / Math.PI) / 2 * n)];
  }
  function probeUrl(e, lat, lng) {
    const z = Math.min(e.maxNativeZoom || PHOTO_ZOOM, PHOTO_ZOOM);
    const [x, y] = tileXY(lat, lng, z);
    if (e.tile) return e.tile.replace('{z}', z).replace('{x}', x).replace('{y}', y);
    if (e.image) return api.exportImageUrl(e.image, z, x, y, 256, e.noData);   // ArcGIS の ImageServer（ワシントン D.C.）
    // WMS は Leaflet と同じ形（EPSG:3857・256px）で、そのタイルの範囲を頼む
    const R = 6378137, size = 2 * Math.PI * R / 2 ** z, o = Math.PI * R;
    const minx = x * size - o, maxy = o - y * size;
    const q = new URLSearchParams({ service:'WMS', request:'GetMap', version:'1.1.1', layers:e.wms.layers, styles:'',
      format:'image/png', transparent:'true', srs:'EPSG:3857', width:'256', height:'256',
      bbox:[minx, maxy - size, minx + size, maxy].join(',') });
    return e.wms.url + (e.wms.url.includes('?') ? '&' : '?') + q;
  }
  // 'ok'＝写っている／'none'＝撮影範囲の外（404・空の画像）／'error'＝つながらない・時間切れ・CORS
  // 範囲の外でも 200 で空の小さい画像を返す配信元が多いので、大きさ（blankBytes、無ければ 1000 バイト）で見分ける
  function probe(e, lat, lng) {
    const url = probeUrl(e, lat, lng);
    if (lost.probeCache.has(url)) return lost.probeCache.get(url);
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), PROBE_TIMEOUT_MS);
    const pr = fetch(url, { signal:ctrl.signal, cache:'force-cache' })
      .then(res => {
        if (res.status === 404) return 'none';
        if (!res.ok) return 'error';
        return res.blob().then(b => b.size < (e.probeBlankBytes || e.blankBytes || 1000) ? 'none' : 'ok');
      })
      // ニュージャージーの WMS は、一度だれかが見たタイルを CORS のヘッダー無しで返す（overseas.js の us_nj）。その年（probeNoCorsOk）は
      // 中身を見ずに「返事があった」だけで写っているとみなす。海岸・湿地だけの年では、範囲の外でもボタンが出ることがある
      // （'error' のままだと、そのタイルではいつまでも「返事がありません」が出る。2026-12-10 公開サイトのテストで見つけた）
      .catch(() => e.probeNoCorsOk
        ? fetch(url, { mode:'no-cors', signal:ctrl.signal, cache:'force-cache' }).then(() => 'ok', () => 'error')
        : 'error')
      .finally(() => clearTimeout(timer));
    pr.then(r => { if (r === 'error') lost.probeCache.delete(url); });   // 失敗は次に押したとき確かめ直す
    lost.probeCache.set(url, pr);
    return pr;
  }

  // ============ 説明（ポップアップ） ============
  function buildPopup(p, mk) {
    const g = GROUP[p.grp] || GROUP.other;
    const name = nameOf(p);
    const sub = [p.name_local, p.name_en].find(n => n && n !== name);
    const wiki = wikiOf(p);
    const root = document.createElement('div');
    root.className = 'lost-popup';
    root.innerHTML = `
      <div class="lost-popup-badge" style="--c:${g.color}"><i class="ti ${g.icon}"></i>${T('今はない' + (p.cat === 'station' ? '駅' : '場所'), p.cat === 'station' ? 'Closed station' : 'Lost place')}・${esc(api.tr(g.label))}</div>
      <div class="lost-popup-name">${esc(name)}</div>
      ${sub ? `<div class="lost-popup-sub">${esc(sub)}</div>` : ''}
      <div class="lost-popup-years">${esc(yearsText(p))}</div>
      ${p.start == null ? `<div class="lost-popup-warn">${T('できた年が分からないため、まだ建っていない頃の写真も出ます', 'Opening year unknown: photos from before it was built may also appear')}</div>` : ''}
      ${typeOf(p) ? `<div class="lost-popup-type">${esc(typeOf(p))}</div>` : ''}
      <div class="lost-popup-h">${T('その頃の空中写真で見る', 'See it in aerial photos of the time')}</div>
      <div class="lost-popup-layers"><span class="lost-popup-msg">${T('写っている写真を探しています…', 'Looking for photos…')}</span></div>
      <div class="lost-popup-foot">${T('位置と年は目安です。出典：', 'Location and years are approximate. Source: ')}
        ${wiki ? `<a href="${esc(wiki)}" target="_blank" rel="noopener">Wikipedia</a>・` : ''}<a href="https://www.wikidata.org/wiki/${encodeURIComponent(p.qid)}" target="_blank" rel="noopener">Wikidata</a></div>`;
    fillLayers(p, root.querySelector('.lost-popup-layers')).then(() => {
      const pop = mk.getPopup();
      if (pop && pop.isOpen() && pop.getElement() && pop.getElement().contains(root)) { setPad(mk); pop.update(); }
    });
    return root;
  }

  async function fillLayers(p, box) {
    const cands = candidatePhotos(p);
    if (cands.length === 0) {
      const region = api.countries.find(c => c.id === p.region);
      const first = region && region.photos.map(photoRange).filter(Boolean).map(r => r[0]).sort((a, b) => a - b)[0];
      box.innerHTML = `<span class="lost-popup-msg">${esc(T(`あった期間に撮った写真がありません（この地域の写真は${first}年から）`,
        `No photos taken while it existed (photos here start in ${first})`))}</span>`;
      return;
    }
    const results = await Promise.all(cands.map(e => probe(e, p.lat, p.lng)));
    const ok = cands.filter((_, i) => results[i] === 'ok');
    const failed = results.includes('error');
    if (ok.length === 0) {
      box.innerHTML = `<span class="lost-popup-msg">${esc(failed
        ? T('写真の配信元から返事がありません。少しして、もう一度点を押してください', 'The photo provider is not responding. Please tap the icon again in a moment.')
        : T('あった期間の写真の撮影範囲から外れています', 'This spot is outside the photos taken while it existed.'))}</span>`;
      return;
    }
    box.innerHTML = '';
    const now = api.current();
    ok.forEach(e => {
      const b = document.createElement('button');
      b.type = 'button';
      b.dataset.layer = e.id;
      // 英語のページでは英語の年の名前（「1928年頃」でなく「c. 1928」。2026-12-24）
      b.textContent = EN ? api.eraName(e) : api.tr(e.name).replace(/年$/, '');
      b.title = api.tr(e.sub) || '';
      b.classList.toggle('on', now.kind === 'photo' && now.era && now.era.id === e.id);
      b.addEventListener('click', () => showOn(p, e.id, box));
      box.appendChild(b);
    });
    if (failed) {
      const m = document.createElement('div');
      m.className = 'lost-popup-msg';
      m.textContent = T('一部の年は確かめられませんでした', 'Some years could not be checked');
      box.appendChild(m);
    }
  }

  function showOn(p, id, box) {
    lost.forcedQid = p.qid;   // 年の絞り込みで消えないように
    api.showPhoto([p.lat, p.lng], PHOTO_ZOOM, id);
    api.setOpacity(100);
    box.querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.layer === id));
  }

  // 左の操作板（スマホでは下のシート）に説明が隠れないよう、その大きさを余白にして地図をずらす
  function setPad(mk) {
    const pop = mk.getPopup();
    if (!pop) return;
    const panel = $('panel').getBoundingClientRect(), m = $('map').getBoundingClientRect();
    const bottomSheet = panel.bottom >= m.bottom - 2 && panel.left <= m.left + 2 && panel.width > m.width * 0.8;
    pop.options.autoPanPaddingTopLeft = bottomSheet ? [12, 60] : [Math.round(panel.right - m.left) + 12, 60];
    pop.options.autoPanPaddingBottomRight = bottomSheet ? [60, Math.round(m.bottom - panel.top) + 12] : [60, 20];
  }

  function bindPopup(mk, p, tipOffset) {
    // Leaflet の説明札は文字を HTML として入れるので、名前は必ず esc を通す（Wikidata の名前に < が入りうる。2026-12-07）
    mk.bindTooltip(esc(nameOf(p)), { direction:'top', offset:[0, tipOffset] });
    mk.on('click', () => setPad(mk));
    // 中身は開いたときに1回だけ作る（関数で渡すと update() のたびに作り直されて止まらない）
    mk.bindPopup('', { maxWidth:280 });
    mk.on('popupopen', (ev) => { lost.openQid = p.qid; ev.popup.setContent(buildPopup(p, mk)); });
    mk.on('popupclose', () => {
      if (lost.openQid === p.qid) lost.openQid = null;
      if (lost.forcedQid === p.qid) { lost.forcedQid = null; setTimeout(render, 0); }
    });
    return mk;
  }
  function dotOf(p) {
    let mk = lost.dots.get(p.qid);
    if (!mk) {
      const g = GROUP[p.grp] || GROUP.other;
      mk = bindPopup(L.circleMarker([p.lat, p.lng], { renderer:lost.renderer, radius:p.grp === 'station' ? 4.5 : 6,
        color:'#fff', weight:1.5, fillColor:g.color, fillOpacity:0.95 }), p, -6);
      lost.dots.set(p.qid, mk);
    }
    return mk;
  }
  function pinOf(p) {
    let mk = lost.pins.get(p.qid);
    if (!mk) {
      const g = GROUP[p.grp] || GROUP.other;
      const icon = L.divIcon({ className:'', html:`<div class="lost-pin" style="--c:${g.color}"><i class="ti ${g.icon}"></i></div>`,
        iconSize:[26, 26], iconAnchor:[13, 13], popupAnchor:[0, -12] });
      mk = bindPopup(L.marker([p.lat, p.lng], { icon, title:nameOf(p), riseOnHover:true }), p, -14);
      lost.pins.set(p.qid, mk);
    }
    return mk;
  }

  // ============ 地図に載せる ============
  function passes(p, era) {
    if (!lost.master || !lost.on[p.grp]) return false;
    return !(era && lost.eraFilter && !existedDuring(p, era));
  }
  // 載せるものを決めて、差分だけ付け外しする（説明を開いているものは外さない）
  function render() {
    const useIcon = map.getZoom() >= ICON_ZOOM;
    const era = activeEra();
    const bounds = useIcon ? map.getBounds().pad(0.3) : null;
    const want = new Map();
    for (const p of lost.items) {
      const keep = p.qid === lost.forcedQid || p.qid === lost.openQid;
      if (!keep && !passes(p, era)) continue;
      if (bounds && !keep && !bounds.contains([p.lat, p.lng])) continue;
      // 説明を開いている印は、丸と絵の印の切り替わり（ズーム 13）でも取り替えない（取り替えると説明が閉じた。2026-12-24）
      const open = p.qid === lost.openQid && lost.shown.get(p.qid);
      want.set(p.qid, open || (useIcon ? pinOf(p) : dotOf(p)));
    }
    for (const [qid, mk] of lost.shown) {
      if (want.get(qid) !== mk) { lost.layer.removeLayer(mk); lost.shown.delete(qid); }
    }
    for (const [qid, mk] of want) {
      if (!lost.shown.has(qid)) { lost.layer.addLayer(mk); lost.shown.set(qid, mk); }
    }
    updatePanel(era);
  }

  function updatePanel(era) {
    const c = api.current();
    $('lost-era-note').textContent = era
      ? T(`いま：${api.tr(c.era.name)}の写真に建っていたもの`, `Now: places standing in the ${api.eraName(c.era)} photos`)
      : T('昔の空中写真を選んでいるときに効きます', 'Works while an old aerial photo is selected');
    const file = c.country && FILE_OF[c.country.id];
    const counts = {};
    for (const p of lost.items) {
      if (FILE_OF[p.region] !== file) continue;   // 数は、いま見ている地域のものだけ
      if (era && lost.eraFilter && !existedDuring(p, era)) continue;
      counts[p.grp] = (counts[p.grp] || 0) + 1;
    }
    GROUPS.forEach(g => { $('lost-count-' + g.key).textContent = (counts[g.key] || 0).toLocaleString(EN ? 'en' : 'ja'); });
    const st = file ? lost.files[file] : null;
    $('lost-status').textContent = !file ? T('この場所には今はない場所のデータがありません（写真のある地域だけ）', 'No lost-places data here (only areas with old photos)')
      : st === 'loading' ? T('読み込んでいます…', 'Loading…')
      : st === 'failed' ? T('データを読み込めませんでした。少しして地図を動かすと、もう一度読みます', 'Could not load the data. Move the map in a moment to retry.')
      : '';
    $('lost-status').hidden = !$('lost-status').textContent;
  }

  // ============ 地域のデータを読む ============
  function ensureFile(file) {
    if (!file || lost.files[file] === 'ok' || lost.files[file] === 'loading') return;
    lost.files[file] = 'loading';
    const s = document.createElement('script');
    let done = false;
    const finish = (ok, why) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      const data = window.LOST_PLACES_OV && window.LOST_PLACES_OV[file];
      if (ok && data && Array.isArray(data.items)) {
        addItems(file, data);
        lost.files[file] = 'ok';
      } else {
        console.error(`今はない場所のデータ ${file}.js を読めませんでした: ${why || '中身が無い'}`);
        lost.files[file] = 'failed';   // 次にその地域に入ったら読み直す
        s.remove();
      }
      render();
    };
    const timer = setTimeout(() => finish(false, `${LOAD_TIMEOUT_MS / 1000}秒で返事が無い`), LOAD_TIMEOUT_MS);
    s.onload = () => finish(true);
    s.onerror = () => finish(false, '読み込みエラー');
    s.src = `${DATA_DIR}${file}.js`;
    document.head.appendChild(s);
    updatePanel(activeEra());
  }

  function addItems(file, data) {
    const idx = Object.fromEntries(data.fields.map((f, i) => [f, i]));
    const seen = new Set(lost.items.map(p => p.qid));
    for (const r of data.items) {
      const p = Object.fromEntries(data.fields.map(f => [f, r[idx[f]]]));
      if (seen.has(p.qid) || typeof p.lat !== 'number' || typeof p.lng !== 'number' || p.end == null) continue;
      if (!(p.name_ja || p.name_en || p.name_local)) continue;
      // その点がどの地域か（細かい境はページと同じ判定）。このファイルの地域でなければ出さない（隣の国の分など）
      const c = api.countryAt(L.latLng(p.lat, p.lng));
      if (!c || FILE_OF[c.id] !== file) continue;
      p.region = c.id;
      if (!GROUP[p.grp]) p.grp = p.cat === 'station' ? 'station' : 'other';
      lost.items.push(p);
      seen.add(p.qid);
    }
  }

  // 地域が変わったら、その地域のファイルを読む。スイッチが切れていてパネルも閉じているあいだは読まない（使わない人に通信させない）
  function onRegion(force) {
    const c = api.current().country;
    const id = c ? c.id : null;
    const changed = id !== lost.region;
    lost.region = id;
    if (!lost.master && $('lost-panel').hidden) return;
    const file = id && FILE_OF[id];
    // 読めなかったときは、同じ地域の中で地図を動かしても読み直す（画面に「地図を動かすと、もう一度読みます」と出している。2026-12-24）
    const failed = !!file && lost.files[file] === 'failed';
    if (!changed && !force && !failed) return;
    if (failed) delete lost.files[file];
    ensureFile(file);
  }

  // ============ 画面の部品 ============
  function buildUi() {
    const wrap = document.createElement('div');
    wrap.className = 'lost-wrap';
    wrap.id = 'lost-wrap';
    wrap.innerHTML = `
      <div class="lost-chip">
        <button type="button" class="lost-switch" id="lost-master" role="switch" aria-checked="false"
          aria-label="${T('今はない場所を地図に出す', 'Show lost places on the map')}" title="${T('今はない場所を地図に出す／隠す', 'Show / hide lost places')}"><span class="lost-switch-track"></span></button>
        <button type="button" id="lost-toggle" aria-expanded="false" aria-controls="lost-panel"
          title="${T('今はない場所：出す種類を選ぶ', 'Lost places: choose what to show')}" aria-label="${T('今はない場所：出す種類を選ぶ', 'Lost places: choose what to show')}"><i class="ti ti-history"></i><span class="lost-chip-label">${T('今はない場所', 'Lost places')}</span><i class="ti ti-chevron-down"></i></button>
      </div>
      <div class="lost-panel" id="lost-panel" hidden>
        <div class="lost-panel-title"><i class="ti ti-history"></i>${T('出す種類を選ぶ', 'Choose what to show')}</div>
        <div class="lost-panel-bulk">
          <button type="button" id="lost-all">${T('すべて表示', 'Show all')}</button>
          <button type="button" id="lost-none">${T('すべて隠す', 'Hide all')}</button>
        </div>
        <div id="lost-groups"></div>
        <div class="lost-panel-sep"></div>
        <label><input type="checkbox" id="lost-era-filter" checked>${T('見ている写真の年にあったものだけ', 'Only places standing in the photo shown')}</label>
        <div class="lost-era-note" id="lost-era-note"></div>
        <div class="lost-status" id="lost-status" hidden></div>
        <div class="lost-note">${T('アイコンを押すと、あった年と、その頃の空中写真に切り替えるボタンが出ます。出典：Wikidata（位置と年は目安。日本語の名前が無いものは英語・現地の言葉で出します）',
          'Tap an icon to see when it existed and switch to aerial photos of that time. Source: Wikidata (locations and years are approximate)')}</div>
      </div>`;
    // 上のバー（#bar-right）があれば、その中の言葉のボタンの左に並べる。無ければ地図の上に浮かせる
    const slot = $('bar-right');
    if (slot) slot.insertBefore(wrap, $('lang')); else document.body.appendChild(wrap);
    GROUPS.forEach(g => {
      lost.on[g.key] = g.on;
      const lab = document.createElement('label');
      lab.innerHTML = `<input type="checkbox" id="lost-show-${g.key}"${g.on ? ' checked' : ''}>`
        + `<span class="lost-ico" style="--c:${g.color}"><i class="ti ${g.icon}"></i></span>`
        + `${esc(api.tr(g.label))}<span class="lost-count" id="lost-count-${g.key}"></span>`;
      lab.querySelector('input').addEventListener('change', (ev) => {
        lost.on[g.key] = ev.target.checked;
        if (ev.target.checked) setMaster(true);   // 種類を選んだら、スイッチが切れていても出す
        render();
      });
      $('lost-groups').appendChild(lab);
    });
    const setGroup = (k, on) => { lost.on[k] = on; $('lost-show-' + k).checked = on; };
    $('lost-master').addEventListener('click', () => { setMaster(!lost.master); render(); });
    $('lost-all').addEventListener('click', () => { GROUPS.forEach(g => setGroup(g.key, true)); setMaster(true); render(); });
    $('lost-none').addEventListener('click', () => { GROUPS.forEach(g => setGroup(g.key, false)); render(); });
    $('lost-era-filter').addEventListener('change', (ev) => { lost.eraFilter = ev.target.checked; render(); });
    const panel = $('lost-panel'), btn = $('lost-toggle');
    const setOpen = (open) => { panel.hidden = !open; btn.setAttribute('aria-expanded', String(open)); };
    btn.addEventListener('click', () => { setOpen(panel.hidden); if (!panel.hidden) onRegion(true); });
    document.addEventListener('pointerdown', (ev) => { if (!wrap.contains(ev.target)) setOpen(false); }, true);
    document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') setOpen(false); });
    // 置き場所：言葉のボタン（右上）のすぐ左。地図の操作に重ならないよう、言葉のボタンの幅に合わせる
    // スマホでは場所のボタンが左上に浮いているので、スイッチに重ならないよう場所のボタンの幅を縮める
    // （国名が切れたら overseas.js の fitWhere が「場所を変える」を隠す。fitWhere は resize で動く）
    const place = () => {
      if (slot) return;   // バーの中では並びで決まる。場所のボタンの幅も縮めない
      const r = $('lang').getBoundingClientRect();
      wrap.style.right = Math.round(innerWidth - r.left + 8) + 'px';
      wrap.style.top = Math.round(r.top) + 'px';
      const where = $('where');
      const want = document.body.classList.contains('compact')
        ? Math.max(120, Math.round(wrap.getBoundingClientRect().left - 8 - where.getBoundingClientRect().left)) + 'px' : '';
      if (where.style.maxWidth !== want) {
        where.style.maxWidth = want;
        dispatchEvent(new Event('resize'));
      }
    };
    addEventListener('resize', place);
    place();
  }
  function setMaster(on) {
    lost.master = on;
    $('lost-master').setAttribute('aria-checked', String(on));
    if (on) onRegion(true);
  }

  buildUi();
  lost.renderer = L.canvas({ padding:0.3 });
  lost.layer = L.layerGroup().addTo(map);
  map.on('moveend', () => { onRegion(); render(); });
  api.onChange(() => { onRegion(); render(); });
  onRegion();
  render();

  // 自動テスト用に状態を読めるようにする（変更はできない）
  window.__lostOv = () => ({
    files:{ ...lost.files }, total:lost.items.length, on:{ ...lost.on }, master:lost.master, eraFilter:lost.eraFilter,
    shown:lost.shown.size, shownQids:[...lost.shown.keys()], pins:document.querySelectorAll('.lost-pin').length,
    regions:lost.items.reduce((a, p) => { a[p.region] = (a[p.region] || 0) + 1; return a; }, {}),
    candidates:(qid) => { const p = lost.items.find(x => x.qid === qid); return p ? candidatePhotos(p).map(e => e.id) : null; },
    probe:(qid, id) => { const p = lost.items.find(x => x.qid === qid); const e = p && api.countries.find(c => c.id === p.region).photos.find(x => x.id === id); return e ? probe(e, p.lat, p.lng) : null; },
    items:() => lost.items.map(p => ({ qid:p.qid, region:p.region, lat:p.lat, lng:p.lng, start:p.start, end:p.end, grp:p.grp, name:nameOf(p), ja:!!p.name_ja })),
    probeUrl:(qid, id) => { const p = lost.items.find(x => x.qid === qid); const e = p && api.countries.find(c => c.id === p.region).photos.find(x => x.id === id); return e ? probeUrl(e, p.lat, p.lng) : null; },
  });
})();
