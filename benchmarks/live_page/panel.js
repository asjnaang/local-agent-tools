// Live benchmark panel: draws window.BENCH_LIVE (live.js, written by benchmarks/live.py) and reloads it every
// two seconds while a run goes. Works from a page opened straight from disk: it loads data with a script tag,
// since file:// pages cannot fetch JSON. Shown in #bench-live, or at the top of the page when that is missing.
(function () {
  'use strict';
  var me = document.currentScript;
  var base = me ? me.src.replace(/[^/]*$/, '') : '';
  var box = document.getElementById('bench-live');
  if (!box) {
    box = document.createElement('section');
    box.id = 'bench-live';
    document.body.insertBefore(box, document.body.firstChild);
  }
  var css = document.createElement('style');
  css.textContent = [
    '#bench-live{--bl-line:rgba(127,127,127,.3);--bl-muted:rgba(127,127,127,1);font:14px/1.45 ui-sans-serif,system-ui,-apple-system,sans-serif;',
    'border:1px solid var(--bl-line);border-radius:10px;padding:1rem 1.1rem;margin:1rem auto;max-width:64rem;background:Canvas;color:CanvasText}',
    '#bench-live h2{font-size:1.15rem;margin:0 0 .25rem}#bench-live .bl-sub{color:var(--bl-muted);margin:0 0 .6rem;word-break:break-all}',
    '#bench-live .bl-badge{display:inline-block;border-radius:999px;padding:0 .55rem;font-size:12px;font-weight:600;margin-left:.4rem;vertical-align:2px}',
    '#bench-live .running{background:#dbeafe;color:#1e3a8a}#bench-live .done{background:#dcfce7;color:#166534}',
    '#bench-live .stopped,#bench-live .failed{background:#fee2e2;color:#991b1b}',
    '#bench-live .bl-bar{height:8px;border-radius:4px;background:var(--bl-line);overflow:hidden;margin:.5rem 0}',
    '#bench-live .bl-bar span{display:block;height:100%;background:#0f766e}',
    '#bench-live .bl-now{margin:.4rem 0;font-weight:600}#bench-live .bl-counts{display:flex;gap:1.2rem;flex-wrap:wrap;margin:.3rem 0 .8rem}',
    '#bench-live .bl-counts b{font-size:1.1rem}',
    '#bench-live table{border-collapse:collapse;width:100%;margin:.3rem 0 1rem}',
    '#bench-live th,#bench-live td{text-align:left;padding:.25rem .45rem;border-bottom:1px solid var(--bl-line);vertical-align:top}',
    '#bench-live th{font-size:12px;color:var(--bl-muted);font-weight:600}',
    '#bench-live td.bl-detail{color:var(--bl-muted);font-size:12px;max-width:26rem;overflow-wrap:anywhere}',
    '#bench-live .s-pass{color:#15803d;font-weight:600}#bench-live .s-fail,#bench-live .s-error,#bench-live .s-stopped{color:#b91c1c;font-weight:600}',
    '#bench-live .s-running{color:#1d4ed8;font-weight:600}#bench-live .s-queued,#bench-live .s-skip,#bench-live .s-not-run{color:var(--bl-muted)}',
    '#bench-live h3{font-size:1rem;margin:1rem 0 .2rem}#bench-live details{margin-top:.6rem;color:var(--bl-muted)}'
  ].join('');
  document.head.appendChild(css);

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
    });
  }
  function clock(iso) {
    if (!iso) return '';
    var d = new Date(iso);
    return isNaN(d) ? iso : d.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', second: '2-digit'});
  }
  function since(iso) {
    var s = Math.max(0, Math.round((Date.now() - new Date(iso)) / 1000));
    return s < 60 ? s + ' s' : Math.floor(s / 60) + ' min ' + (s % 60) + ' s';
  }
  var WORD = {pass: 'passed', fail: 'failed', skip: 'skipped', error: 'error', queued: 'to do', running: 'running',
              stopped: 'stopped', 'not run': 'not run', unknown: 'unknown'};

  function status(run) {
    if (run.status !== 'running') return run.status;
    var quiet = (Date.now() - new Date(run.beat)) / 1000;
    return quiet > (run.beat_seconds || 5) * 4 + 15 ? 'stopped' : 'running';
  }

  function draw(run) {
    if (!run || !run.started) return;
    var st = status(run), items = [], now = null;
    (run.phases || []).forEach(function (p) {
      p.items.forEach(function (i) { items.push(i); if (i.status === 'running' && !now) now = {p: p, i: i}; });
      if (!now && p.status === 'running') now = {p: p, i: null};
    });
    var finished = items.filter(function (i) { return /^(pass|fail|skip|error)$/.test(i.status); });
    var failed = finished.filter(function (i) { return i.status === 'fail' || i.status === 'error'; });
    var left = items.filter(function (i) { return i.status === 'queued' || i.status === 'running'; });
    var pct = items.length ? Math.round(100 * finished.length / items.length) : (st === 'done' ? 100 : 0);
    var label = st === 'stopped' && run.status === 'running' ? 'stopped (no update since ' + clock(run.beat) + ')' : st;
    var h = '<h2>' + esc(run.title) + '<span class="bl-badge ' + esc(st) + '">' + esc(label) + '</span></h2>';
    h += '<p class="bl-sub">' + esc(run.command || '') + ' · started ' + clock(run.started) +
         (run.ended ? ' · ended ' + clock(run.ended) : '') + '</p>';
    h += '<div class="bl-bar"><span style="width:' + pct + '%"></span></div>';
    if (st === 'running' && now) {
      h += '<p class="bl-now">Now: ' + esc(now.p.label) + (now.i ? ' · ' + esc(now.i.name) +
           (now.i.started ? ' (' + since(now.i.started) + ')' : '') : '') + '</p>';
    } else if (run.result) {
      h += '<p class="bl-now">' + esc(run.result) + '</p>';
    }
    h += '<div class="bl-counts"><span><b>' + finished.length + '</b> finished</span><span><b>' + left.length +
         '</b> left</span><span><b>' + failed.length + '</b> failed</span><span><b>' + items.length + '</b> planned</span></div>';
    (run.phases || []).forEach(function (p) {
      h += '<h3>' + esc(p.label) + ' <span class="bl-badge ' + esc(p.status === 'queued' ? '' : p.status) + '">' +
           esc(WORD[p.status] || p.status) + '</span></h3>';
      if (p.summary) h += '<p class="bl-sub">' + esc(p.summary) + '</p>';
      if (!p.items.length) { h += '<p class="bl-sub">Items appear as they finish.</p>'; return; }
      h += '<table><tr><th>#</th><th>Item</th><th>Result</th><th>Finished</th><th>Seconds</th><th>Detail</th></tr>';
      p.items.forEach(function (i, n) {
        h += '<tr><td>' + (n + 1) + '</td><td>' + esc(i.name) + '</td><td class="s-' + esc(i.status.replace(' ', '-')) + '">' +
             esc(WORD[i.status] || i.status) + '</td><td>' + clock(i.ended) + '</td><td>' + esc(i.seconds == null ? '' : i.seconds) +
             '</td><td class="bl-detail">' + esc(i.detail || '') + '</td></tr>';
      });
      h += '</table>';
    });
    if ((run.previous || []).length) {
      h += '<details><summary>Earlier runs</summary><ul>' + run.previous.map(function (r) {
        return '<li>' + esc(r.title) + ' · ' + esc(r.status) + ' · ' + clock(r.started) + (r.result ? ' · ' + esc(r.result) : '') + '</li>';
      }).join('') + '</ul></details>';
    }
    box.innerHTML = h;
    return st;
  }

  var timer = null;
  function load() {
    var s = document.createElement('script');
    s.src = base + 'live.js?t=' + Date.now();
    s.onload = s.onerror = function () {
      s.remove();
      var st = draw(window.BENCH_LIVE);
      timer = setTimeout(load, st === 'running' ? 2000 : 10000);  // keep watching for the next run
    };
    document.head.appendChild(s);
  }
  load();
  window.BENCH_LIVE_DRAW = draw;  // for tests
})();
