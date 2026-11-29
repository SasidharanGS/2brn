// 2brn guide — light / dark / system theme toggle. Remembers the choice per browser.
(function () {
  var KEY = '2brn-guide-theme';
  var root = document.documentElement;
  var order = ['system', 'light', 'dark'];
  var label = { system: 'Theme: auto', light: 'Theme: light', dark: 'Theme: dark' };

  function read() {
    try { return localStorage.getItem(KEY) || 'system'; } catch (e) { return 'system'; }
  }
  function write(v) {
    try { localStorage.setItem(KEY, v); } catch (e) { /* storage unavailable: fine */ }
  }
  function apply(v) {
    if (v === 'system') root.removeAttribute('data-theme');
    else root.setAttribute('data-theme', v);
    var btn = document.querySelector('.theme-toggle');
    if (btn) btn.textContent = label[v];
  }

  apply(read());
  document.addEventListener('DOMContentLoaded', function () {
    var btn = document.querySelector('.theme-toggle');
    if (!btn) return;
    apply(read());
    btn.addEventListener('click', function () {
      var next = order[(order.indexOf(read()) + 1) % order.length];
      write(next);
      apply(next);
    });
  });
})();
