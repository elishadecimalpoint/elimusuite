(function () {
  var root = document.documentElement;
  var themeBtn = document.getElementById('esTheme');
  if (themeBtn) themeBtn.addEventListener('click', function () {
    var next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    root.setAttribute('data-theme', next); root.setAttribute('data-bs-theme', next);
    try { localStorage.setItem('es-theme', next); } catch (e) {}
  });

  var sidebar = document.getElementById('esSidebar'), backdrop = document.getElementById('esBackdrop'), menu = document.getElementById('esMenu');
  function mobile() { return window.matchMedia('(max-width: 991.98px)').matches; }
  if (menu && sidebar) {
    menu.addEventListener('click', function () {
      if (mobile()) { sidebar.classList.toggle('open'); backdrop.classList.toggle('open'); }
      else { document.body.classList.toggle('es-collapsed'); try { localStorage.setItem('es-collapsed', document.body.classList.contains('es-collapsed') ? '1' : ''); } catch (e) {} }
    });
    try { if (localStorage.getItem('es-collapsed') && !mobile()) document.body.classList.add('es-collapsed'); } catch (e) {}
    backdrop.addEventListener('click', function () { sidebar.classList.remove('open'); backdrop.classList.remove('open'); });
  }

  // Learner / people search (records, not modules).
  var input = document.getElementById('esSearch'), box = document.getElementById('esSearchResults'), timer = null, focusIdx = -1;
  if (input && box) {
    document.addEventListener('keydown', function (e) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); input.focus(); input.select(); }
      if (e.key === 'Escape') { box.style.display = 'none'; }
    });
    input.addEventListener('input', function () {
      clearTimeout(timer);
      var q = input.value.trim();
      if (q.length < 2) { box.style.display = 'none'; return; }
      timer = setTimeout(function () {
        fetch('/search/people/?q=' + encodeURIComponent(q), { headers: { 'X-Requested-With': 'fetch' } })
          .then(function (r) { return r.ok ? r.json() : { results: [] }; })
          .then(function (data) {
            box.innerHTML = '';
            focusIdx = -1;
            if (!data.results.length) { box.innerHTML = '<a>No matches</a>'; }
            data.results.forEach(function (r) {
              var a = document.createElement('a'); a.href = r.url;
              var t = document.createElement('div'); t.textContent = r.title; t.style.fontWeight = '600';
              var s = document.createElement('div'); s.textContent = r.subtitle; s.className = 'muted small';
              a.appendChild(t); a.appendChild(s); box.appendChild(a);
            });
            box.style.display = 'block';
          });
      }, 180);
    });
    input.addEventListener('keydown', function (e) {
      var links = box.querySelectorAll('a[href]');
      if (!links.length) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        focusIdx = (focusIdx + (e.key === 'ArrowDown' ? 1 : -1) + links.length) % links.length;
        links.forEach(function (l, i) { l.classList.toggle('focus', i === focusIdx); });
      } else if (e.key === 'Enter') { e.preventDefault(); (links[focusIdx] || links[0]).click(); }
    });
    document.addEventListener('click', function (e) { if (!box.contains(e.target) && e.target !== input) box.style.display = 'none'; });
  }
})();
if ('serviceWorker' in navigator && !/ElimuSuiteApp/.test(navigator.userAgent)) {
  window.addEventListener('load', function () { navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function () {}); });
}
