// 海外ページ（/overseas/・/en/overseas/）の写真をブラウザに残す Service Worker（設計 docs/design/overseas_photo_cache.md）。
// アメリカの州の配信（WMS）は返事に「残してよい」が付かず（Cache-Control: private か無し）、同じ場所でも毎回 3〜7秒かかる。
// 一度見たタイルをここで残し、次からは配信元に頼まずに出す（2026-12-10 オーナー承認）。
// 英語のページは en/overseas/sw.js がこのファイルを読み込んで使う。
const CACHE = 'overseas-photos-v1';
// アメリカの州の配信だけ。ニュージャージーの WMS（img.nj.gov）は入れない：作り置きを CORS のヘッダー無しで返すことがあり、
// 中身を見られない返事（no-cors）はしまうと容量を大きく食う（1枚 7MB 扱いのブラウザがある）。CORS で取り直すと同じ絵を2回取って遅くなる
const HOSTS = ['imagery.firstmap.delaware.gov', 'cteco.uconn.edu', 'maps.nj.gov'];
const MAX_ENTRIES = 1500;          // 1枚 15〜170KB。多くて 100MB ほど
const MAX_AGE_MS = 30 * 86400e3;   // 30日たったら配信元に頼み直す（配信元が写真を直すことがある）
const TRIM_EVERY = 50;             // 50枚しまうごとに、古いものから消して MAX_ENTRIES に収める
const STAMP = 'x-immersa-cached-at';
let puts = 0;

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (ev) => {
  // 名前（版）の違う古い入れ物は消す。ほかの用途の入れ物（overseas-photos- で始まらない）には触らない
  ev.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => k.startsWith('overseas-photos-') && k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener('fetch', (ev) => {
  const req = ev.request;
  if (req.method !== 'GET') return;
  let url;
  try { url = new URL(req.url); } catch (_) { return; }
  if (!HOSTS.includes(url.hostname)) return;   // それ以外（地図・データ・ほかの国）はブラウザにまかせる
  ev.respondWith(fromCache(req, url));
});

async function fromCache(req, url) {
  const key = url.href;   // 同じアドレスなら、img（no-cors）でも fetch（cors）でも同じものを返す
  let cache = null, stale = null;
  try {
    cache = await caches.open(CACHE);
    const hit = await cache.match(key, { ignoreVary:true });
    if (hit && Date.now() - Number(hit.headers.get(STAMP) || 0) < MAX_AGE_MS) return hit;
    stale = hit || null;   // 古いもの。配信元につながらなければこれを出す
  } catch (_) {
    cache = null;   // 入れ物が使えない（容量・プライベートモード）。配信元から取るだけにする
  }
  // CORS で頼む（img の頼み方 no-cors のまま取ると中身の見えない返事になり、しまえない）。HOSTS の配信元は CORS を返す
  let res;
  try {
    // ページ側で取り消した（地図を動かした・確かめの時間切れ）ら、こちらの問い合わせも止める
    res = await fetch(key, { mode:'cors', credentials:'omit', signal:req.signal });
  } catch (_) {
    if (stale) return stale;
    if (req.signal && req.signal.aborted) throw new DOMException('取り消し', 'AbortError');
    // つながらない・CORS が付かなかった。元の頼み方で取り直し、しまわずに返す（Service Worker が無いときと同じになる）
    return fetch(req);
  }
  if (!res.ok || !cache) return res;   // 400・404・500 はしまわない（混んだときの 400 は次に頼み直せるように）
  try {
    const body = await res.clone().blob();
    const headers = new Headers(res.headers);
    headers.set(STAMP, String(Date.now()));
    await cache.put(key, new Response(body, { status:res.status, statusText:res.statusText, headers }));
    // 起動して最初の 1 枚でも整える（ブラウザは使っていない Service Worker を約 30 秒で止め、puts が 0 に戻る。
    // 50 枚に届く前に止まり続けると、いつまでも整えず MAX_ENTRIES を超えた。2026-12-24）
    if (puts++ % TRIM_EVERY === 0) trim(cache);
  } catch (_) {
    // 容量が足りない（QuotaExceededError）など。写真は出せるので、そのまま返す
  }
  return res;
}

// しまった順に並ぶ（Cache の keys は入れた順）。古いものから消す
async function trim(cache) {
  try {
    const keys = await cache.keys();
    for (let i = 0; i < keys.length - MAX_ENTRIES; i++) await cache.delete(keys[i]);
  } catch (_) { /* 消せなくても次の機会にやり直す */ }
}
