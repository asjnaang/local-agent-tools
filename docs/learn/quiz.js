/* Local LLM quiz: pick a level, answer 10 shuffled questions, get a report. No dependencies. */
(function () {
  'use strict';
  var S = window.LEARN_STACK, Q = window.LEARN_QUIZ, root = document.getElementById('quiz');
  var layerById = {}, termById = {}, run = null, shownAt = 0;
  S.layers.forEach(function (l) { layerById[l.id] = l; });
  S.terms.forEach(function (t) { termById[t.id] = t; });

  function el(tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === 'text') n.textContent = attrs[k];
      else if (k === 'on') Object.keys(attrs.on).forEach(function (e) { n.addEventListener(e, attrs.on[e]); });
      else n.setAttribute(k, attrs[k]);
    });
    (kids || []).forEach(function (c) { if (c) n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return n;
  }
  function shuffle(a) {
    a = a.slice();
    for (var i = a.length - 1; i > 0; i--) { var j = Math.floor(Math.random() * (i + 1)); var t = a[i]; a[i] = a[j]; a[j] = t; }
    return a;
  }
  function same(a, b) { return a.length === b.length && a.every(function (x) { return b.indexOf(x) >= 0; }); }
  function show(node) { root.textContent = ''; root.appendChild(node); shownAt = Date.now(); window.scrollTo(0, 0); var h = root.querySelector('h1'); if (h) { h.tabIndex = -1; h.focus(); } }
  /* The second click of a fast double click lands on whatever the new screen put under the pointer. Drop it. */
  function guard(fn) { return function (e) { if (e && e.detail > 1 && Date.now() - shownAt < 500) return; fn(e); }; }

  /* Start */
  function start() {
    var cards = el('div', {'class': 'levels'});
    Q.levels.forEach(function (lv, i) {
      var dots = el('div', {'class': 'dots', 'aria-hidden': 'true'});
      for (var k = 0; k < 3; k++) dots.appendChild(el('i', {'class': k <= i ? 'on' : ''}));
      var count = Q.questions.filter(function (q) { return q.level === lv.id; }).length;
      cards.appendChild(el('button', {'class': 'card level', type: 'button', 'data-level': lv.id, on: {click: guard(function () { begin(lv.id); })}}, [
        dots, el('b', {text: lv.name}), el('span', {'class': 'muted', text: lv.blurb}), el('span', {'class': 'go', text: count + ' questions ›'})]));
    });
    show(el('div', {}, [
      el('p', {'class': 'eyebrow', text: 'Check yourself'}),
      el('h1', {text: 'Do you know where it runs?'}),
      el('p', {'class': 'lead', style: 'margin-left:0', text: 'Pick a level. Questions and answers come in a new order each time. Nothing is scored until the end, so take your time, skip what you do not know, and go back to change an answer.'}),
      cards,
      el('p', {'class': 'muted small', text: 'Easy and medium: one right answer. Hard: select every answer that applies; only the exact set counts. The report shows every miss with the right answer and why.'})]));
  }

  /* Questions */
  function begin(level) {
    var lv = Q.levels.filter(function (l) { return l.id === level; })[0];
    var qs = shuffle(Q.questions.filter(function (q) { return q.level === level; })).map(function (q) {
      return {q: q, order: shuffle(q.options.map(function (_, i) { return i; })), picked: []};
    });
    run = {level: lv, items: qs, at: 0};
    ask();
  }
  function ask() {
    var item = run.items[run.at], q = item.q, many = run.level.mode === 'many', n = run.items.length;
    var opts = el('div', {'class': 'opts', role: many ? 'group' : 'radiogroup', 'aria-labelledby': 'qtext'});
    item.order.forEach(function (orig, pos) {
      opts.appendChild(el('button', {'class': 'opt ' + (many ? 'many' : 'one'), type: 'button', role: many ? 'checkbox' : 'radio', 'data-option': String(orig),
        'aria-checked': String(item.picked.indexOf(orig) >= 0), on: {click: guard(function () { pick(orig); })}},
        [el('span', {'class': 'box', 'aria-hidden': 'true', text: String(pos + 1)}), el('span', {text: q.options[orig]})]));
    });
    var last = run.at === n - 1;
    var next = el('button', {'class': 'pill', type: 'button', id: 'next', on: {click: guard(forward)}}, [last ? 'See my report' : 'Next']);
    var back = el('button', {'class': 'linkbtn', type: 'button', id: 'back', on: {click: guard(function () { run.at--; ask(); })}}, ['‹ Back']);
    if (run.at === 0) back.disabled = true;
    show(el('div', {}, [
      // No layer tag here: it would name the answer to "which layer" questions. The report shows layers.
      el('div', {'class': 'qhead'}, [el('span', {text: run.level.name + ' · Question ' + (run.at + 1) + ' of ' + n})]),
      el('div', {'class': 'progress', role: 'progressbar', 'aria-label': 'Progress', 'aria-valuemin': '0', 'aria-valuemax': String(n), 'aria-valuenow': String(run.at),
        'aria-valuetext': run.at + ' of ' + n + ' answered or skipped'},
        [el('span', {style: 'width:' + (run.at / n * 100) + '%'})]),
      el('h1', {'class': 'qtext', id: 'qtext', text: q.q}),
      el('p', {'class': 'hint', text: many ? 'Select all that apply.' : 'Choose one.'}),
      opts,
      el('div', {'class': 'actions'}, [back, el('span', {}, [
        el('button', {'class': 'linkbtn', type: 'button', id: 'skip', on: {click: guard(forward)}}, ['Skip']), ' ', next])]),
      el('p', {'class': 'keys', text: many ? 'Keys: 1 to ' + q.options.length + ' or Space to tick, arrows to move, Enter for next.'
        : 'Keys: 1 to ' + q.options.length + ' or arrows to choose, Enter for next.'})]));
    refresh();
  }
  function refresh() {
    var item = run.items[run.at];
    Array.prototype.forEach.call(root.querySelectorAll('.opt'), function (b) {
      b.setAttribute('aria-checked', String(item.picked.indexOf(Number(b.getAttribute('data-option'))) >= 0));
    });
    document.getElementById('next').disabled = item.picked.length === 0;
    if (run.level.mode !== 'many') {
      // Radio group: one Tab stop, on the picked option or the first one.
      var opts = root.querySelectorAll('.opt'), stop = item.picked.length ? item.order.indexOf(item.picked[0]) : 0;
      Array.prototype.forEach.call(opts, function (b, i) { b.tabIndex = i === stop ? 0 : -1; });
    }
    /* Skip only while nothing is picked, so going back never erases a saved answer by accident. */
    document.getElementById('skip').hidden = item.picked.length > 0;
  }
  function pick(orig) {
    var item = run.items[run.at];
    if (run.level.mode === 'many') {
      var i = item.picked.indexOf(orig);
      if (i >= 0) item.picked.splice(i, 1); else item.picked.push(orig);
    } else item.picked = [orig];
    refresh();
  }
  function forward() {
    if (run.at < run.items.length - 1) { run.at++; ask(); } else report();
  }
  document.addEventListener('keydown', function (e) {
    if (!run || run.done || e.metaKey || e.ctrlKey || e.altKey) return;
    var item = run.items[run.at], t = e.target, onOpt = !!(t && t.classList && t.classList.contains('opt'));
    if (e.repeat) { if (e.key === 'Enter' || /^[1-9]$/.test(e.key)) e.preventDefault(); return; }
    var many = run.level.mode === 'many';
    // Number keys work only inside the quiz, never while focus is in the page's navigation (WCAG 2.1.4).
    var inQuiz = !t || t === document || t === document.body || root.contains(t);
    if (/^[1-9]$/.test(e.key)) {
      var pos = Number(e.key) - 1; if (inQuiz && pos < item.order.length) { pick(item.order[pos]); e.preventDefault(); }
    } else if (e.key === 'Enter') {
      // Enter on a radio it has not picked picks it. Otherwise Enter means Next, once something is picked.
      // Other buttons keep their own Enter.
      if (inQuiz && (onOpt || !(t && /^(BUTTON|A)$/.test(t.tagName)))) {
        e.preventDefault();
        var here = onOpt ? Number(t.getAttribute('data-option')) : null;
        if (onOpt && !many && item.picked.indexOf(here) < 0) pick(here); // ticking is Space's job on select-all
        else if (item.picked.length) forward();
      }
    } else if (onOpt && /^Arrow(Up|Down|Left|Right)$/.test(e.key)) {
      var opts = Array.prototype.slice.call(root.querySelectorAll('.opt')), i = opts.indexOf(t);
      var j = (i + (e.key === 'ArrowDown' || e.key === 'ArrowRight' ? 1 : opts.length - 1)) % opts.length;
      if (!many) pick(Number(opts[j].getAttribute('data-option'))); // radios select as focus moves
      opts[j].focus(); e.preventDefault();
    }
  });

  /* Report */
  function report() {
    run.done = true;
    var items = run.items, right = items.filter(function (it) { return same(it.picked, it.q.answer); }), n = items.length;
    var pct = Math.round(right.length / n * 100);
    var c = 2 * Math.PI * 64;
    var ring = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    ring.setAttribute('class', 'ring'); ring.setAttribute('viewBox', '0 0 160 160'); ring.setAttribute('role', 'img');
    ring.setAttribute('aria-label', right.length + ' of ' + n + ' right');
    function svg(tag, attrs, text) {
      var n = document.createElementNS('http://www.w3.org/2000/svg', tag);
      Object.keys(attrs).forEach(function (k) { n.setAttribute(k, attrs[k]); });
      if (text) n.textContent = text;
      ring.appendChild(n);
    }
    svg('circle', {'class': 'bg', cx: '80', cy: '80', r: '64'});
    if (right.length) svg('circle', {'class': 'fg', cx: '80', cy: '80', r: '64', 'stroke-dasharray': (c * right.length / n).toFixed(1) + ' ' + c.toFixed(1)});
    svg('text', {x: '80', y: '80'}, right.length + '/' + n);
    var verdict = right.length >= 9 ? 'You can place these tools in their layers.' : right.length >= 7 ? 'Solid. Read the misses below.' :
      'Worth another pass: read the linked guide sections, then try again.';
    var layers = {};
    items.forEach(function (it) { var l = it.q.layer; layers[l] = layers[l] || {ok: 0, all: 0}; layers[l].all++; if (same(it.picked, it.q.answer)) layers[l].ok++; });
    var bars = el('div', {'class': 'bars', role: 'list', 'aria-label': 'Right answers by layer'});
    S.layers.forEach(function (l) {
      var v = layers[l.id]; if (!v) return;
      bars.appendChild(el('div', {'class': 'bar', role: 'listitem', 'data-layer': l.id}, [el('span', {text: l.name}),
        el('span', {'class': 'track', 'aria-hidden': 'true'}, [el('span', {style: 'width:' + (v.ok / v.all * 100) + '%'})]), el('span', {'class': 'muted', text: v.ok + ' of ' + v.all})]));
    });
    var misses = items.filter(function (it) { return !same(it.picked, it.q.answer); });
    var list = el('div', {'class': 'review', id: 'misses'});
    misses.forEach(function (it) { list.appendChild(card(it)); });
    var all = el('div', {'class': 'review', id: 'all', hidden: ''});
    items.forEach(function (it) { all.appendChild(card(it)); });
    var toggle = el('button', {'class': 'linkbtn', type: 'button', id: 'toggle-all', 'aria-expanded': 'false', 'aria-controls': 'all', on: {click: function () {
      all.hidden = !all.hidden; toggle.setAttribute('aria-expanded', String(!all.hidden));
      toggle.textContent = all.hidden ? 'Review all ' + n + ' questions' : 'Hide the full review'; }}}, ['Review all ' + n + ' questions']);
    var top = Q.levels[Q.levels.length - 1].id === run.level.id;
    var others = Q.levels.filter(function (l) { return l.id !== run.level.id; });
    show(el('div', {id: 'report'}, [
      el('p', {'class': 'eyebrow', text: run.level.name + ' level · report'}),
      el('h1', {text: pct + '% right'}),
      el('div', {'class': 'card score'}, [ring, el('div', {}, [el('p', {'class': 'verdict', style: 'margin:0 0 14px', text: verdict}), bars])]),
      el('h2', {style: 'margin-top:40px;font-size:28px', text: misses.length ? 'What to look at again (' + misses.length + ')' : 'No misses'}),
      misses.length ? list : el('p', {'class': 'muted', text: top ? 'Every answer was right, at the hardest level.' : 'Every answer was right. Try a harder level.'}),
      el('p', {}, [toggle]), all,
      el('div', {'class': 'actions'}, [
        el('button', {'class': 'pill', type: 'button', id: 'retry', on: {click: guard(function () { begin(run.level.id); })}}, ['Try ' + run.level.name + ' again']),
        el('span', {}, others.map(function (l) { return el('button', {'class': 'pill ghost', type: 'button', style: 'margin-left:8px', 'data-level': l.id,
          on: {click: guard(function () { begin(l.id); })}}, [l.name]); }))])]));
  }
  function card(it) {
    var q = it.q, ok = same(it.picked, q.answer), many = run.level.mode === 'many';
    var ans = el('ul', {'class': 'ans'});
    q.options.forEach(function (text, i) {
      var correct = q.answer.indexOf(i) >= 0, chosen = it.picked.indexOf(i) >= 0;
      if (!many && !correct && !chosen) return;
      var label = correct && chosen ? 'your answer, right' : correct ? (many ? 'missed' : 'right answer') : chosen ? 'your answer, wrong' : '';
      ans.appendChild(el('li', {'class': correct ? 'right' : chosen ? 'wrong' : ''}, [text, label ? el('span', {'class': 'why', text: label}) : null]));
    });
    var links = el('p', {'class': 'small', style: 'margin:10px 0 0'}, ['Read in the guide (opens a new tab): ']);
    q.terms.forEach(function (id, i) {
      if (i) links.appendChild(document.createTextNode(' · '));
      links.appendChild(el('a', {href: 'index.html#term-' + id, target: '_blank', rel: 'noopener', text: termById[id].name}));
    });
    return el('div', {'class': 'card', 'data-question': q.id}, [
      el('span', {'class': 'verdict ' + (ok ? 'good' : 'bad'), text: ok ? 'Right' : it.picked.length ? 'Missed' : 'Skipped'}),
      ' ', el('span', {'class': 'tag', 'data-layer': q.layer, text: layerById[q.layer].name}),
      el('h3', {text: q.q}), ans, el('p', {style: 'margin:0', text: q.why}), links]);
  }

  start();
})();
