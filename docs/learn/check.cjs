#!/usr/bin/env node
/* Headless check of the guide and quiz pages with jsdom: no browser download, no network.
   Run from the repo root:  (cd ui-checks && npm ci) && node docs/learn/check.cjs
   It loads each page from disk with its scripts, drives it like a user and fails on any
   script error or wrong behaviour. Layout (overflow, contrast) still needs a real browser. */
'use strict';
const path = require('node:path');
const fs = require('node:fs');
let JSDOM, VirtualConsole;
try { ({ JSDOM, VirtualConsole } = require(require.resolve('jsdom', { paths: [path.join(__dirname, '../../ui-checks/node_modules'), __dirname] }))); }
catch (e) { console.error('jsdom not installed: run (cd ui-checks && npm ci) first'); process.exit(2); }

const DIR = __dirname;
let failures = 0, passes = 0;
function ok(cond, msg) { if (cond) passes++; else { failures++; console.error('FAIL ' + msg); } }

async function load(page, opts = {}) {
  const errors = [];
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push(String(e && (e.stack || e.message) || e)));
  vc.on('error', (e) => errors.push(String(e)));
  const url = 'file://' + path.join(DIR, page) + (opts.hash || '');
  const dom = await JSDOM.fromFile(path.join(DIR, page), {
    url, runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) { w.scrollTo = () => {}; w.HTMLElement.prototype.scrollIntoView = function () {}; if (opts.random) w.Math.random = opts.random; }
  });
  await new Promise((r) => dom.window.addEventListener('load', r));
  return { dom, w: dom.window, d: dom.window.document, errors };
}
const click = (w, n) => n.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
const key = (w, n, k) => n.dispatchEvent(new w.KeyboardEvent('keydown', { key: k, bubbles: true }));

async function guide() {
  const { w, d, errors } = await load('index.html');
  const S = w.LEARN_STACK;
  ok(errors.length === 0, 'index.html script errors: ' + errors.join(' | '));
  ok(d.querySelectorAll('.band').length === S.layers.length, 'one band per layer');
  const expected = S.terms.reduce((n, t) => n + 1 + (t.also ? t.also.length : 0), 0);
  ok(d.querySelectorAll('#stack-list .chip').length === expected, 'stack shows every term in its layer and each extra layer');
  const first = d.querySelector('#stack-list .chip[data-term="gguf"]');
  click(w, first);
  ok(d.getElementById('drawer').classList.contains('open'), 'tapping a term opens the drawer');
  ok(d.getElementById('drawer-title').textContent === 'GGUF', 'drawer shows the tapped term');
  ok(d.querySelectorAll('#drawer-body .src a').length >= 1, 'drawer lists sources');
  key(w, d, 'Escape');
  ok(!d.getElementById('drawer').classList.contains('open'), 'Escape closes the drawer');
  const multi = d.querySelector('#stack-list .chip[data-term="optiq"]:not(.also)');
  click(w, multi);
  ok(d.querySelectorAll('#drawer-body .mini .on').length === 5, 'OptiQ drawer highlights its five layers');
  click(w, d.getElementById('drawer-close'));

  ok(d.getElementById('calc-total').textContent === '8.29 GB', '8B at 4-bit with 32K context at 16-bit KV is 8.29 GB, got ' + d.getElementById('calc-total').textContent);
  const ctx = d.getElementById('c-ctx'); ctx.value = '0'; ctx.dispatchEvent(new w.Event('input'));
  ok(d.getElementById('calc-total').textContent === '4.00 GB', 'no context leaves the weights only');
  const seqs = d.getElementById('c-seqs'); ctx.value = '32768'; seqs.value = '4'; seqs.dispatchEvent(new w.Event('input'));
  ok(d.getElementById('calc-total').textContent === '21.2 GB', 'four requests multiply the KV cache');

  const tabs = d.querySelectorAll('#setup-tabs button');
  ok(tabs.length === w.LEARN_SETUPS.setups.length, 'one tab per setup');
  for (const tab of tabs) {
    click(w, tab);
    ok(tab.getAttribute('aria-selected') === 'true', 'tab selects ' + tab.textContent);
    ok(d.querySelector('#setup-panel h3').textContent === w.LEARN_SETUPS.setups.find((s) => s.id === tab.dataset.id).name, 'panel shows ' + tab.textContent);
    for (const c of d.querySelectorAll('#setup-panel .chip')) ok(S.terms.some((t) => t.id === c.dataset.term), 'setup chip points at a term');
  }
  key(w, tabs[tabs.length - 1], 'ArrowRight');
  ok(tabs[0].getAttribute('aria-selected') === 'true', 'arrow keys wrap around the setup tabs');

  const search = d.getElementById('search');
  ok(d.querySelectorAll('#glossary-grid .term').length === S.terms.length, 'glossary lists every term');
  search.value = 'gguf'; search.dispatchEvent(new w.Event('input'));
  const hits = d.querySelectorAll('#glossary-grid .term');
  ok(hits.length >= 3 && [...hits].every((h) => { const t = S.terms.find((x) => x.id === h.dataset.term); return (t.name + t.one + t.detail + t.confuse).toLowerCase().includes('gguf'); }), 'search keeps only matching terms');
  search.value = 'zzzz-no-such-term'; search.dispatchEvent(new w.Event('input'));
  ok(!d.getElementById('glossary-empty').hidden, 'empty search says so');
  search.value = ''; search.dispatchEvent(new w.Event('input'));
  click(w, d.querySelector('#filters [data-filter="server"]'));
  const inServer = S.terms.filter((t) => t.layer === 'server' || (t.also || []).includes('server')).length;
  ok(d.querySelectorAll('#glossary-grid .term').length === inServer, 'layer filter keeps terms of that layer');
  ok(d.querySelectorAll('#ask-list li').length === S.ask.length, 'all questions to ask are listed');

  const deep = await load('index.html', { hash: '#term-kv-cache' });
  ok(deep.d.getElementById('drawer').classList.contains('open') && deep.d.getElementById('drawer-title').textContent === 'KV cache', '#term- link opens that term');
}


(async () => {
  await guide();
  if (fs.existsSync(path.join(DIR, 'check-quiz.cjs'))) await require('./check-quiz.cjs')({ load, ok, click, key });
  console.log(`${passes} checks passed, ${failures} failed`);
  process.exit(failures ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
