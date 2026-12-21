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

/* Back button: go to the previous page in this site, or to the dashboard if the user arrived directly. */
(function () {
  var b = document.getElementById('esBack');
  if (!b) return;
  b.addEventListener('click', function () {
    var ref = document.referrer || '';
    if (ref.indexOf(location.origin) === 0 && history.length > 1) { history.back(); }
    else { location.href = '/'; }
  });
})();

/* Unsaved-changes guard: warn before leaving a page where a form was edited but not saved.
   Applies to POST forms; add data-no-guard to a form to opt out. */
(function () {
  var dirty = false;
  function guarded(f) { return f && (f.method || '').toLowerCase() === 'post' && !f.hasAttribute('data-no-guard'); }
  document.addEventListener('input', function (e) { if (guarded(e.target.form)) dirty = true; }, true);
  document.addEventListener('change', function (e) { if (guarded(e.target.form) && e.target.type !== 'radio') dirty = true; }, true);
  document.addEventListener('submit', function () { dirty = false; }, true);
  var nativeSubmit = HTMLFormElement.prototype.submit;
  HTMLFormElement.prototype.submit = function () { dirty = false; return nativeSubmit.apply(this, arguments); };
  window.addEventListener('beforeunload', function (e) {
    if (!dirty) return;
    e.preventDefault(); e.returnValue = ''; return '';
  });
})();

/* Offline-friendly entry (attendance, marks). Forms with data-offline="<name>":
   - every change is kept on this device as a draft, so a dropped connection or closed tab loses nothing;
   - pressing Save with no network puts the entry in an outbox on this device;
   - the outbox is sent automatically (from any ElimuSuite page) as soon as the network is back. */
(function () {
  var OUTBOX = 'es-outbox', PREFIX = 'es-draft:';
  function get(k, d) { try { var v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch (e) { return d; } }
  function put(k, v) { try { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} }
  function csrf() { var m = document.querySelector('meta[name=csrf-token]'); return m ? m.content : ''; }
  function keyOf(f) { return PREFIX + f.getAttribute('data-offline') + '|' + (f.getAttribute('data-offline-key') || (location.pathname + location.search)); }
  function fields(f) {
    var out = {};
    Array.prototype.forEach.call(f.elements, function (el) {
      if (!el.name || el.name === 'csrfmiddlewaretoken' || el.type === 'file' || el.type === 'submit' || el.type === 'button') return;
      if (el.type === 'checkbox' || el.type === 'radio') { if (el.checked) out[el.name + '=' + el.value] = 1; }
      else out[el.name] = el.value;
    });
    return out;
  }
  function restore(f, data) {
    Array.prototype.forEach.call(f.elements, function (el) {
      if (!el.name || el.name === 'csrfmiddlewaretoken') return;
      if (el.type === 'checkbox' || el.type === 'radio') el.checked = !!data[el.name + '=' + el.value];
      else if (Object.prototype.hasOwnProperty.call(data, el.name) && el.type !== 'file') el.value = data[el.name];
    });
  }
  var bar = null;
  function banner(html, tone) {
    if (!bar) {
      bar = document.createElement('div'); bar.id = 'esOfflineBar';
      bar.style.cssText = 'position:fixed;left:50%;transform:translateX(-50%);bottom:16px;z-index:2000;max-width:92vw;padding:10px 16px;border-radius:12px;box-shadow:0 6px 24px rgba(0,0,0,.18);font-size:14px';
      document.body.appendChild(bar);
    }
    if (!html) { bar.style.display = 'none'; return; }
    var c = { warn: ['#fff7ed', '#9a3412'], ok: ['#ecfdf5', '#065f46'], bad: ['#fef2f2', '#991b1b'] }[tone || 'warn'];
    bar.style.background = c[0]; bar.style.color = c[1]; bar.style.border = '1px solid ' + c[1] + '33';
    bar.innerHTML = html; bar.style.display = 'block';
  }
  function pendingNote() {
    var box = get(OUTBOX, []);
    if (!box.length) return banner('');
    var stuck = box.filter(function (x) { return x.error; });
    banner('📶 ' + box.length + ' entr' + (box.length === 1 ? 'y' : 'ies') + ' saved on this device, waiting for network' +
      (stuck.length ? ' — <b>' + stuck.length + ' need attention:</b> ' + stuck.map(function (x) { return x.label + ' (' + x.error + ')'; }).join('; ') : '') +
      '. <a href="#" id="esRetry">Send now</a>', stuck.length ? 'bad' : 'warn');
    var r = document.getElementById('esRetry'); if (r) r.onclick = function (e) { e.preventDefault(); flush(true); };
  }
  var busy = false;
  function flush(manual) {
    var box = get(OUTBOX, []);
    if (busy || !box.length || !navigator.onLine) { pendingNote(); return; }
    busy = true;
    var item = box[0];
    var body = item.body.replace(/(^|&)csrfmiddlewaretoken=[^&]*/, '$1csrfmiddlewaretoken=' + encodeURIComponent(csrf() || ''));
    fetch(item.url, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/x-www-form-urlencoded', 'X-CSRFToken': csrf() }, body: body })
      .then(function (r) {
        var rest = get(OUTBOX, []).filter(function (x) { return x.id !== item.id; });
        if (r.redirected && r.url.indexOf('/accounts/login/') !== -1) { item.error = 'sign in, then press Send now'; put(OUTBOX, [item].concat(rest)); }
        else if (r.ok && r.redirected) { put(OUTBOX, rest); put(item.draft, null); banner('✅ Sent: ' + item.label, 'ok'); setTimeout(pendingNote, 3500); }
        else { item.error = r.status === 403 ? 'session changed — open the page and save again' : 'not accepted — open the page and check the entries'; put(OUTBOX, [item].concat(rest)); }
      })
      .catch(function () { /* still offline */ })
      .then(function () { busy = false; var left = get(OUTBOX, []); if (left.length && !left[0].error && navigator.onLine) setTimeout(flush, 800); else if (left.length) pendingNote(); });
  }

  document.querySelectorAll('form[data-offline]').forEach(function (f) {
    var key = keyOf(f), sentKey = 'es-sent:' + key;
    var hadSuccess = document.querySelector('.alert-success');
    try { if (sessionStorage.getItem(sentKey) && hadSuccess) { put(key, null); } sessionStorage.removeItem(sentKey); } catch (e) {}
    var draft = get(key, null);
    if (draft && draft.v) {
      restore(f, draft.v);
      var note = document.createElement('div');
      note.className = 'alert alert-warning small d-flex justify-content-between align-items-center gap-2';
      note.innerHTML = '<span>Restored entries typed on this device at ' + draft.t + ' that were not yet saved. Check them and press Save.</span>';
      var d = document.createElement('button'); d.type = 'button'; d.className = 'btn btn-sm btn-light border'; d.textContent = 'Discard';
      d.onclick = function () { put(key, null); location.reload(); };
      note.appendChild(d); f.insertBefore(note, f.firstChild);
    }
    function save() { put(key, { t: new Date().toTimeString().slice(0, 5), v: fields(f) }); }
    f.addEventListener('input', save); f.addEventListener('change', save);
    f.addEventListener('submit', function (e) {
      save();
      if (navigator.onLine) { try { sessionStorage.setItem(sentKey, '1'); } catch (er) {} return; }
      e.preventDefault(); e.stopImmediatePropagation();
      var params = new URLSearchParams(new FormData(f));
      if (e.submitter && e.submitter.name) params.append(e.submitter.name, e.submitter.value);
      var box = get(OUTBOX, []);
      box.push({ id: Date.now() + '-' + Math.random().toString(36).slice(2, 7), url: f.action || location.href, body: params.toString(),
                 label: f.getAttribute('data-offline-label') || 'Saved entry', draft: key, at: new Date().toISOString() });
      put(OUTBOX, box);
      window.onbeforeunload = null;
      banner('📶 No network. <b>' + (f.getAttribute('data-offline-label') || 'Your entries') + '</b> are saved on this device and will be sent automatically when the network returns.', 'warn');
    }, true);
  });
  window.addEventListener('online', function () { flush(); });
  window.addEventListener('offline', pendingNote);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function () { flush(); }); else flush();
})();

/* Sidebar sections: remember which dropdowns the person opened; the section holding the current page is opened by the server. */
(function () {
  var KEY = 'es-nav-open', saved = {};
  try { saved = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) {}
  document.querySelectorAll('details.es-sec').forEach(function (d) {
    var k = d.getAttribute('data-key');
    if (!d.hasAttribute('open') && saved[k]) d.open = true;
    d.addEventListener('toggle', function () { saved[k] = d.open; try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch (e) {} });
  });
  var a = document.querySelector('.es-sidebar a.active');
  if (a && a.scrollIntoView) a.scrollIntoView({ block: 'nearest' });
})();
