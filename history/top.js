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
})();
