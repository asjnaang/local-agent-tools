/* Local LLM guide: builds every section from data/stack.js and data/setups.js. No dependencies. */
(function () {
  'use strict';
  var S = window.LEARN_STACK, U = window.LEARN_SETUPS;
  var layerById = {}, termById = {};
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
  function byId(id) { return document.getElementById(id); }
  function spans(t) { return 1 + (t.also ? t.also.length : 0); }

  /* Drawer */
  var drawer = byId('drawer'), scrim = byId('scrim'), lastFocus = null;
  function openTerm(id, from) {
    var t = termById[id]; if (!t) return;
    var body = byId('drawer-body'); body.textContent = '';
    var layers = [t.layer].concat(t.also || []);
    drawer.setAttribute('data-layer', t.layer);
    body.appendChild(el('span', {'class': 'tag', 'data-layer': t.layer, text: layerById[t.layer].n + '. ' + layerById[t.layer].name}));
    body.appendChild(el('h3', {id: 'drawer-title', text: t.name}));
    body.appendChild(el('p', {'class': 'one', text: t.one}));
    body.appendChild(el('p', {text: t.detail}));
    body.appendChild(el('div', {'class': 'confuse'}, [el('b', {text: 'Not to confuse'}), t.confuse]));
    var mini = el('div', {'class': 'mini', role: 'list', 'aria-label': 'Layers this covers'});
    S.layers.forEach(function (l) {
      var on = layers.indexOf(l.id) >= 0;
      mini.appendChild(el('div', {'class': on ? 'on' : '', role: 'listitem', 'data-layer': l.id, text: l.n + '. ' + l.name + (on && l.id !== t.layer ? ' (also)' : '')}));
    });
    body.appendChild(el('p', {'class': 'small muted', text: layers.length > 1 ? 'Covers ' + layers.length + ' layers:' : 'Lives in one layer:'}));
    body.appendChild(mini);
    var src = el('ul', {'class': 'src'});
    t.sources.forEach(function (u) { src.appendChild(el('li', {}, [el('a', {href: u, target: '_blank', rel: 'noopener', text: u.replace(/^https:\/\//, '')})])); });
    body.appendChild(el('p', {'class': 'small muted', text: 'Sources, checked ' + S.checked + ':'}));
    body.appendChild(src);
    /* Safari does not focus a clicked button, so remember the button itself to return focus to it. */
    if (!drawer.classList.contains('open')) lastFocus = from || document.activeElement;
    drawer.classList.add('open'); scrim.classList.add('open'); drawer.setAttribute('aria-hidden', 'false'); drawer.removeAttribute('inert');
    byId('drawer-close').focus();
    setHash('#term-' + id);
  }
  /* file:// pages can refuse history changes, so a failure here must not stop the page. */
  function setHash(h) { try { if (history.replaceState) history.replaceState(null, '', h || location.pathname + location.search); } catch (e) { /* keep going */ } }
  function closeTerm() {
    drawer.classList.remove('open'); scrim.classList.remove('open'); drawer.setAttribute('aria-hidden', 'true'); drawer.setAttribute('inert', '');
    setHash('');
    if (lastFocus && lastFocus.focus && document.contains(lastFocus)) lastFocus.focus();
  }
  drawer.setAttribute('inert', '');
  byId('drawer-close').addEventListener('click', closeTerm);
  scrim.addEventListener('click', closeTerm);
  document.addEventListener('keydown', function (e) {
    if (!drawer.classList.contains('open')) return;
    if (e.key === 'Escape') { closeTerm(); return; }
    if (e.key !== 'Tab') return;
    /* Keep Tab inside the open drawer, as a modal dialog should. */
    var f = drawer.querySelectorAll('button, a[href]'), first = f[0], last = f[f.length - 1];
    if (!drawer.contains(document.activeElement)) { first.focus(); e.preventDefault(); }
    else if (e.shiftKey && document.activeElement === first) { last.focus(); e.preventDefault(); }
    else if (!e.shiftKey && document.activeElement === last) { first.focus(); e.preventDefault(); }
  });
  function chip(t, here) {
    var also = here && here !== t.layer;
    var b = el('button', {'class': 'chip' + (also ? ' also' : ''), type: 'button', 'data-term': t.id, 'data-layer': t.layer,
      'aria-label': t.name + (also ? ' (also reaches this layer)' : ''), on: {click: function (e) { openTerm(t.id, e.currentTarget); }}}, [t.name]);
    if (!also && spans(t) > 1) b.appendChild(el('span', {'class': 'spans', 'aria-hidden': 'true', text: spans(t) + ' layers'}));
    return b;
  }

  /* Stack */
  var stack = byId('stack-list');
  S.layers.forEach(function (l) {
    var chips = el('div', {'class': 'chips'});
    S.terms.forEach(function (t) { if (t.layer === l.id) chips.appendChild(chip(t, l.id)); });
    S.terms.forEach(function (t) { if (t.also && t.also.indexOf(l.id) >= 0) chips.appendChild(chip(t, l.id)); });
    stack.appendChild(el('div', {'class': 'band', 'data-layer': l.id, id: 'layer-' + l.id}, [
      el('div', {}, [el('div', {'class': 'n', text: 'Layer ' + l.n}), el('h3', {text: l.name}), el('p', {'class': 'asks', text: l.asks})]),
      el('div', {}, [el('p', {'class': 'summary', text: l.summary}), chips])
    ]));
  });

  /* Journey */
  var journey = byId('journey-list');
  S.journey.forEach(function (s) {
    journey.appendChild(el('li', {'data-layer': s.layer}, [
      el('span', {'class': 'tag', 'data-layer': s.layer, text: layerById[s.layer].name}),
      el('h3', {text: s.title}), el('p', {text: s.text})]));
  });

  /* Calculator */
  var fields = [
    {id: 'params', label: 'Parameters (billions)', value: 8, step: 0.1},
    {id: 'bits', label: 'Weight bits', value: 4, options: [2, 3, 4, 5, 6, 8, 16]},
    {id: 'layers', label: 'Layers', value: 32, step: 1},
    {id: 'kvheads', label: 'KV heads', value: 8, step: 1},
    {id: 'headdim', label: 'Head size', value: 128, step: 1},
    {id: 'ctx', label: 'Context (tokens)', value: 32768, step: 1024},
    {id: 'kvbits', label: 'KV cache bits', value: 16, options: [4, 8, 16]},
    {id: 'seqs', label: 'Requests at once', value: 1, step: 1}
  ];
  var box = byId('calc-fields');
  fields.forEach(function (f) {
    var input;
    if (f.options) {
      input = el('select', {id: 'c-' + f.id});
      f.options.forEach(function (o) { var op = el('option', {value: o, text: o + '-bit'}); if (o === f.value) op.selected = true; input.appendChild(op); });
    } else {
      input = el('input', {id: 'c-' + f.id, type: 'number', min: '0', step: String(f.step), value: String(f.value), inputmode: 'decimal'});
    }
    input.addEventListener('input', calc);
    box.appendChild(el('label', {'for': 'c-' + f.id}, [f.label, input]));
  });
  function num(id) { var v = parseFloat(byId('c-' + id).value); return isFinite(v) && v > 0 ? v : 0; }
  function gb(bytes) { return bytes / 1e9; }
  function fmt(x) { return x >= 100 ? x.toFixed(0) : x >= 10 ? x.toFixed(1) : x.toFixed(2); }
  function calc() {
    var w = gb(num('params') * 1e9 * num('bits') / 8);
    var kv = gb(2 * num('layers') * num('kvheads') * num('headdim') * num('ctx') * num('seqs') * num('kvbits') / 8);
    var total = w + kv, out = byId('calc-out'); out.textContent = '';
    var pw = total ? (w / total * 100) : 0;
    out.appendChild(el('div', {'class': 'muted small', text: 'Weights + KV cache'}));
    out.appendChild(el('div', {'class': 'big', id: 'calc-total', text: fmt(total) + ' GB'}));
    // One short sentence for screen readers, instead of re-reading the whole card on every change.
    byId('calc-say').textContent = 'About ' + fmt(total) + ' GB: weights ' + fmt(w) + ', KV cache ' + fmt(kv) + '.';
    out.appendChild(el('div', {'class': 'meter', 'aria-hidden': 'true'}, [
      el('span', {style: 'width:' + pw + '%;background:var(--l4)'}), el('span', {style: 'width:' + (100 - pw) + '%;background:var(--l5)'})]));
    out.appendChild(el('div', {}, [el('span', {'class': 'tag', 'data-layer': 'weights', text: 'Weights ' + fmt(w) + ' GB'})]));
    out.appendChild(el('div', {}, [el('span', {'class': 'tag', 'data-layer': 'engine', text: 'KV cache ' + fmt(kv) + ' GB'})]));
    out.appendChild(el('p', {'class': 'small muted', style: 'margin:6px 0 0',
      text: 'Then leave room for the operating system, apps and the runtime. On a Mac that room comes out of the same unified memory; on a GPU card both numbers must fit in VRAM for full speed.'}));
  }
  calc();

  /* Setups */
  var tabs = byId('setup-tabs'), panel = byId('setup-panel');
  function showSetup(id) {
    var s = U.setups.filter(function (x) { return x.id === id; })[0];
    Array.prototype.forEach.call(tabs.children, function (b) { b.setAttribute('aria-selected', String(b.getAttribute('data-id') === id)); b.tabIndex = b.getAttribute('data-id') === id ? 0 : -1; });
    panel.textContent = ''; panel.setAttribute('aria-labelledby', 'tab-' + id);
    var picks = el('div', {'class': 'picks'});
    S.layers.forEach(function (l) {
      var ids = s.picks[l.id]; if (!ids) return;
      var chips = el('div', {'class': 'chips'});
      ids.forEach(function (tid) { chips.appendChild(chip(termById[tid])); });
      picks.appendChild(el('div', {'class': 'row'}, [el('span', {'class': 'tag', 'data-layer': l.id, text: l.name}), chips]));
    });
    var start = el('ol', {'class': 'list'}); s.start.forEach(function (x) { start.appendChild(el('li', {text: x})); });
    var bite = el('ul', {'class': 'list'}); s.pitfalls.forEach(function (x) { bite.appendChild(el('li', {text: x})); });
    panel.appendChild(el('div', {'class': 'setup'}, [
      el('div', {'class': 'card'}, [el('h3', {style: 'margin:0 0 4px', text: s.name}), el('p', {'class': 'muted', style: 'margin:0 0 16px', text: s.fit}), picks]),
      el('div', {'class': 'card'}, [el('h3', {style: 'margin:0 0 8px', text: 'Start here'}), start, el('h3', {style: 'margin:18px 0 8px', text: 'What bites'}), bite])]));
  }
  U.setups.forEach(function (s, i) {
    tabs.appendChild(el('button', {type: 'button', role: 'tab', id: 'tab-' + s.id, 'aria-controls': 'setup-panel', 'data-id': s.id, 'aria-selected': i === 0 ? 'true' : 'false', text: s.short,
      on: {click: function () { showSetup(s.id); }, keydown: function (e) {
        var k = e.key, list = U.setups, j = list.indexOf(s);
        var n = k === 'ArrowRight' ? list[(j + 1) % list.length] : k === 'ArrowLeft' ? list[(j + list.length - 1) % list.length]
          : k === 'Home' ? list[0] : k === 'End' ? list[list.length - 1] : null;
        if (n) { showSetup(n.id); tabs.querySelector('[data-id="' + n.id + '"]').focus(); e.preventDefault(); }
      }}}));
  });
  showSetup(U.setups[0].id);

  /* Glossary */
  var grid = byId('glossary-grid'), search = byId('search'), filters = byId('filters'), active = 'all';
  function addFilter(id, label) {
    filters.appendChild(el('button', {'class': 'chip', type: 'button', 'data-layer': id === 'all' ? '' : id, 'data-filter': id,
      'aria-pressed': id === active ? 'true' : 'false', text: label, on: {click: function () {
        active = id; Array.prototype.forEach.call(filters.children, function (b) { b.setAttribute('aria-pressed', String(b.getAttribute('data-filter') === id)); });
        renderGlossary(); }}}));
  }
  addFilter('all', 'All layers');
  S.layers.forEach(function (l) { addFilter(l.id, l.name); });
  function renderGlossary() {
    var q = search.value.trim().toLowerCase(); grid.textContent = ''; var shown = 0;
    S.terms.slice().sort(function (a, b) { return a.name.localeCompare(b.name); }).forEach(function (t) {
      var inLayer = active === 'all' || t.layer === active || (t.also || []).indexOf(active) >= 0;
      var hay = (t.name + ' ' + t.one + ' ' + t.detail + ' ' + t.confuse).toLowerCase();
      if (!inLayer || (q && hay.indexOf(q) < 0)) return;
      shown++;
      grid.appendChild(el('button', {'class': 'card term', type: 'button', 'data-layer': t.layer, 'data-term': t.id, on: {click: function (e) { openTerm(t.id, e.currentTarget); }}}, [
        el('span', {'class': 'tag', 'data-layer': t.layer, text: layerById[t.layer].name}), el('b', {text: t.name}), el('span', {'class': 'd', text: t.one})]));
    });
    byId('glossary-empty').hidden = shown > 0;
  }
  search.addEventListener('input', renderGlossary);
  renderGlossary();

  /* Questions to ask */
  var ask = byId('ask-list');
  S.ask.forEach(function (a) { ask.appendChild(el('li', {'class': 'card'}, [el('b', {text: a.q}), el('p', {'class': 'muted small', style: 'margin:6px 0 0', text: a.why})])); });

  byId('foot').appendChild(el('p', {text: S.terms.length + ' terms in ' + S.layers.length + ' layers. Facts checked ' + S.checked +
    ' against each project\'s own docs; every term lists its sources. To add or correct something, edit docs/learn/data and run scripts/learn-reference.py (see docs/learn/README.md).'}));

  function fromHash() { var m = /^#term-(.+)$/.exec(location.hash); if (m && termById[m[1]]) openTerm(m[1]); }
  window.addEventListener('hashchange', fromHash); // a #term- link pasted into an open tab
  fromHash();
})();
