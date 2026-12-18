#!/usr/bin/env node
/* Headless check of the guide and quiz pages with jsdom: no browser download, no network.
   Run from the repo root:  (cd ui-checks && npm ci) && node docs/learn/check.cjs
   It loads each page from disk with its scripts, drives it like a user and fails on any
   script error or wrong behaviour. Layout (overflow, contrast) still needs a real browser. */
'use strict';
const path = require('node:path');
const fs = require('node:fs');
let JSDOM, VirtualConsole, requestInterceptor;
try { ({ JSDOM, VirtualConsole, requestInterceptor } = require(require.resolve('jsdom', { paths: [path.join(__dirname, '../../ui-checks/node_modules'), __dirname] }))); }
catch (e) { console.error('jsdom not installed: run (cd ui-checks && npm ci) first'); process.exit(2); }

const DIR = __dirname;
let failures = 0, passes = 0;
function ok(cond, msg) { if (cond) passes++; else { failures++; console.error('FAIL ' + msg); } }

async function load(page, opts = {}) {
  const errors = [];
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push(String(e && (e.stack || e.message) || e)));
  vc.on('error', (e) => errors.push(String(e)));
  // opts.http serves the files from disk under an http address, where the page may change its own address.
  const url = (opts.http ? 'http://learn.test/' + page : 'file://' + path.join(DIR, page)) + (opts.hash || '');
  const resources = opts.http ? { interceptors: [requestInterceptor((req) => {
    const f = path.join(DIR, new URL(req.url).pathname);
    if (!f.startsWith(DIR + path.sep) || !fs.existsSync(f)) return new Response('', { status: 404 });
    return new Response(fs.readFileSync(f), { headers: { 'Content-Type': f.endsWith('.js') ? 'application/javascript' : 'text/css' } });
  })] } : 'usable';
  const dom = await JSDOM.fromFile(path.join(DIR, page), {
    url, runScripts: 'dangerously', resources, pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) { w.scrollTo = () => {}; w.HTMLElement.prototype.scrollIntoView = function () {}; if (opts.random) w.Math.random = opts.random; }
  });
  await new Promise((r) => dom.window.addEventListener('load', r));
  return { dom, w: dom.window, d: dom.window.document, errors };
}
const click = (w, n) => n.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
const key = (w, n, k) => n.dispatchEvent(new w.KeyboardEvent('keydown', { key: k, bubbles: true }));

async function guide() {
  const { w, d, errors } = await load('index.html', { http: true });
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
  const drawer = d.getElementById('drawer');
  ok(!drawer.hasAttribute('inert') && drawer.getAttribute('aria-hidden') === 'false', 'the open drawer can be reached');
  ok(d.activeElement === d.getElementById('drawer-close'), 'focus moves into the drawer');
  ok(w.location.hash === '#term-gguf', 'the address names the open term, so it can be shared');
  // Keyboard user: Tab from the last link wraps to the close button, Shift+Tab from close wraps to the last link.
  const inDrawer = [...drawer.querySelectorAll('button, a[href]')], lastLink = inDrawer[inDrawer.length - 1];
  lastLink.focus(); key(w, lastLink, 'Tab');
  ok(d.activeElement === inDrawer[0], 'Tab stays inside the open drawer');
  const shiftTab = new w.KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true, cancelable: true });
  inDrawer[0].dispatchEvent(shiftTab);
  ok(d.activeElement === lastLink, 'Shift+Tab wraps to the last link in the drawer');
  key(w, d, 'Escape');
  ok(!drawer.classList.contains('open'), 'Escape closes the drawer');
  ok(drawer.hasAttribute('inert') && drawer.getAttribute('aria-hidden') === 'true', 'the closed drawer is out of the Tab order and hidden from speech');
  ok(d.activeElement === first, 'focus returns to the term that opened the drawer');
  ok(w.location.hash === '', 'closing clears the term from the address');
  const multi = d.querySelector('#stack-list .chip[data-term="optiq"]:not(.also)');
  click(w, multi);
  ok(d.querySelectorAll('#drawer-body .mini .on').length === 5, 'OptiQ drawer highlights its five layers');
  click(w, d.getElementById('drawer-close'));

  ok(d.getElementById('calc-total').textContent === '8.29 GB', '8B at 4-bit with 32K context at 16-bit KV is 8.29 GB, got ' + d.getElementById('calc-total').textContent);
  ok(d.getElementById('calc-say').textContent === 'About 8.29 GB: weights 4.00, KV cache 4.29.' && !d.getElementById('calc-out').hasAttribute('aria-live'), 'screen readers hear one short sum, not the whole card');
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
  key(w, tabs[0], 'End');
  ok(tabs[tabs.length - 1].getAttribute('aria-selected') === 'true' && d.activeElement === tabs[tabs.length - 1], 'End goes to the last setup');
  key(w, tabs[tabs.length - 1], 'Home');
  ok(tabs[0].getAttribute('aria-selected') === 'true', 'Home goes to the first setup');
  ok([...tabs].every((t) => t.id && t.getAttribute('aria-controls') === 'setup-panel') && d.getElementById('setup-panel').getAttribute('aria-labelledby') === tabs[0].id,
    'tabs and panel are linked for screen readers');
  ok([...tabs].filter((t) => t.tabIndex === 0).length === 1, 'only the selected tab is in the Tab order');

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
  // Every link inside the page goes somewhere that exists.
  for (const a of d.querySelectorAll('a[href^="#"]')) { const id = a.getAttribute('href').slice(1); ok(!id || d.getElementById(id), 'in-page link ' + a.getAttribute('href') + ' has a target'); }
  ok(errors.length === 0, 'index.html had no script errors after being used: ' + errors.join(' | '));

  const deep = await load('index.html', { hash: '#term-kv-cache' });
  ok(deep.d.getElementById('drawer').classList.contains('open') && deep.d.getElementById('drawer-title').textContent === 'KV cache', '#term- link opens that term');
  click(deep.w, deep.d.getElementById('drawer-close'));
  ok(!deep.d.getElementById('drawer').classList.contains('open') && deep.errors.length === 0, 'closing a linked term works without errors, even where the address cannot change');
  deep.w.location.hash = '#term-gguf'; deep.w.dispatchEvent(new deep.w.HashChangeEvent('hashchange'));
  ok(deep.d.getElementById('drawer').classList.contains('open') && deep.d.getElementById('drawer-title').textContent === 'GGUF', 'a #term- link used in an open tab opens that term');
  const bad = await load('index.html', { hash: '#term-no-such-term' });
  ok(!bad.d.getElementById('drawer').classList.contains('open') && bad.errors.length === 0, 'an unknown term link leaves the page as it is');
}


(async () => {
  await guide();
  await require('./check-quiz.cjs')({ load, ok, click, key });
  await require('./check-personas.cjs')({ load, ok });
  console.log(`${passes} checks passed, ${failures} failed`);
  process.exit(failures ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
