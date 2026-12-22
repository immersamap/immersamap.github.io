// 日本の歴史地図（試作）のトップ。下帯の件数を points.js・castles.js・battles.js から入れる（読めなければ HTML に書いた数のまま）
(function () {
  'use strict';
  const P = (window.HISTORY && window.HISTORY.points) || [];
  const C = window.HISTORY_CASTLES || [];
  const B = window.HISTORY_BATTLES || [];
  if (!P.length) return;
  const castle = P.filter((p) => (p.cats || []).includes('castle')).length + C.length;
  const set = (k, n) => { const el = document.querySelector('[data-count="' + k + '"]'); if (el) el.textContent = n.toLocaleString('ja-JP'); };
  set('all', P.length + C.length + B.length);
  set('castle', castle);

  // 探し方の入口：人物・テーマ（旅・戦争・出来事）・時代。どれも条件を付けた地図のアドレスへ飛ぶだけ（2026-12-22 オーナー要望）
  const H = window.HISTORY;
  const link = (cls, href, html) => { const a = document.createElement('a'); a.className = cls; a.href = href; a.innerHTML = html; return a; };
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const shown = new Set([...document.querySelectorAll('#top-people a')].map((a) => a.textContent));
  const rest = (H.people || []).filter((x) => !shown.has(x.name));
  if (rest.length) {
    const box = document.getElementById('top-people-all');
    rest.forEach((x) => box.appendChild(link('chip', 'map/?q=' + encodeURIComponent(x.name), esc(x.name))));
    document.getElementById('top-people-n').textContent = (H.people || []).length;
    document.getElementById('top-people-more').hidden = false;
  }
  const themes = H.themes || [];
  if (themes.length) {
    const box = document.getElementById('top-themes');
    themes.forEach((t) => box.appendChild(link('card', 'map/?theme=' + encodeURIComponent(t.id),
      '<small>' + esc(t.kind) + '</small><b>' + esc(t.name) + '</b><span>' + esc(t.years) + '・' + t.ids.length + ' か所</span>')));
    document.getElementById('top-themes-box').hidden = false;
  }
  const eras = (H.eras || []);
  if (eras.length) {
    const box = document.getElementById('top-eras');
    eras.forEach((e) => box.appendChild(link('chip', 'map/?era=' + encodeURIComponent(e.id), esc(e.name))));
    document.getElementById('top-eras-box').hidden = false;
  }
})();
