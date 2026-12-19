// 日本の歴史地図（試作）のトップ。件数と時代の一覧を points.js から入れる。
// points.js が読めなくても、種類のカードと地図へのリンクはそのまま使える（件数は「–」のまま）。
(function () {
  'use strict';
  const D = window.HISTORY;
  if (!D || !Array.isArray(D.points) || !D.points.length) return;
  const P = D.points;
  const n = (fn) => P.filter(fn).length;
  document.querySelectorAll('[data-count]').forEach((el) => {
    const k = el.dataset.count;
    el.textContent = k === 'all' ? P.length : n((p) => (p.cats || []).includes(k));
  });
  const ol = document.getElementById('eras');
  D.eras.forEach((e) => {
    const c = n((p) => p.era === e.id);
    if (!c) return;
    const li = document.createElement('li');
    const a = document.createElement('a');
    a.href = 'map/?era=' + encodeURIComponent(e.id);
    a.dataset.era = e.id;
    a.style.setProperty('--c', e.color);
    const name = document.createElement('span');
    name.className = 'name';
    name.textContent = e.name;
    const cnt = document.createElement('span');
    cnt.className = 'n';
    cnt.textContent = c + ' か所';
    a.append(name, cnt);
    li.appendChild(a);
    ol.appendChild(li);
  });
  document.getElementById('eras-fallback').hidden = true;
})();
