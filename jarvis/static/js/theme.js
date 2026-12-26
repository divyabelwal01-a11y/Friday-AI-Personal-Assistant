
(function () {
  'use strict';
  var root = document.documentElement;
  var isApp = document.body.classList.contains('app-body') && !document.body.classList.contains('admin');
  try {
    var saved = localStorage.getItem('jarvis-theme');
    if (saved && !isApp) root.setAttribute('data-theme', saved);
  } catch (e) { /* storage unavailable */ }
  document.addEventListener('click', function (ev) {
    var btn = ev.target.closest('[data-theme-toggle]');
    if (!btn) return;
    var next = root.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
    root.setAttribute('data-theme', next);
    try { localStorage.setItem('jarvis-theme', next); } catch (e) { /* ignore */ }
    document.dispatchEvent(new CustomEvent('themechange', { detail: next }));
  });
})();
