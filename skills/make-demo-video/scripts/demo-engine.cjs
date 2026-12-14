#!/usr/bin/env node
// App-neutral engine for scripted, captioned, silent UI demo videos.
// A tour is a module exporting `async (t) => { await t.chapter('Title'); await t.point(t.page.locator('a')) }`.
//
// Usage:  APP_URL=http://127.0.0.1:8001 [SPEED=1] [DRY=1] [RECORD=out-dir] [VIEWPORT=1920x1080] \
//           node demo-engine.cjs tour.cjs
// Writes to OUT (default: RECORD, else ./demo-out): problems.txt, cues.txt, cues.srt and, with RECORD,
// frames/*.jpg + frames.json for assemble.py. Exit 1 when problems.txt is not empty.
// Playwright: PLAYWRIGHT_MODULE, else a local playwright-core, else the agentic-tools browser runtime.
// Chrome: CHROME_PATH, else AGENTIC_MEDIA_CHROME, else the macOS Google Chrome app. Nothing is downloaded.
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');

function loadPlaywright() {
  const tries = [process.env.PLAYWRIGHT_MODULE, 'playwright-core', 'playwright',
    path.join(os.homedir(), '.local/share/agentic-tools/browser/node_modules/playwright-core')].filter(Boolean);
  for (const m of tries) { try { return require(m); } catch { /* next */ } }
  throw new Error('playwright-core not found; set PLAYWRIGHT_MODULE (no browser or package is downloaded)');
}

function options(env = process.env) {
  const [w, h] = (env.VIEWPORT || '1920x1080').split('x').map(Number);
  if (!env.APP_URL) throw new Error('APP_URL is required');
  if (!(w > 0 && h > 0)) throw new Error('VIEWPORT must look like 1920x1080');
  const record = env.RECORD || '';
  return {
    appUrl: env.APP_URL.replace(/\/$/, ''), speed: Number(env.SPEED || 1), dry: env.DRY === '1',
    record, out: env.OUT || record || 'demo-out', width: w, height: h,
    chrome: env.CHROME_PATH || env.AGENTIC_MEDIA_CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  };
}

const clock = (s, ms = false) => {
  const t = Math.max(0, s), h = Math.floor(t / 3600), m = Math.floor(t / 60) % 60, sec = Math.floor(t % 60);
  const p = (n, k = 2) => String(n).padStart(k, '0');
  return ms ? `${p(h)}:${p(m)}:${p(sec)},${p(Math.round((t % 1) * 1000) % 1000, 3)}` : `${h ? p(h) + ':' : ''}${p(m)}:${p(sec)}`;
};

// cues: [{at: seconds, text}] → SubRip; each cue lasts until the next one (or the end)
function toSrt(cues, end) {
  return cues.map((c, i) => {
    const stop = Math.max(c.at + 0.5, (cues[i + 1] ? cues[i + 1].at : end) - 0.05);
    return `${i + 1}\n${clock(c.at, true)} --> ${clock(stop, true)}\n${c.text}\n`;
  }).join('\n');
}

const OVERLAY_CSS = `#demo-cursor{position:fixed;left:0;top:0;width:26px;height:26px;z-index:2147483647;pointer-events:none;
transform:translate(-3px,-2px);filter:drop-shadow(0 2px 3px rgba(0,0,0,.45))}
#demo-ring{position:fixed;width:44px;height:44px;margin:-22px 0 0 -22px;border-radius:50%;border:3px solid #ff5a36;
z-index:2147483646;pointer-events:none;opacity:0;transition:opacity .2s,transform .35s;transform:scale(.4)}
#demo-ring.on{opacity:1;transform:scale(1)}
#demo-cap{position:fixed;left:50%;bottom:22px;transform:translateX(-50%);z-index:2147483645;pointer-events:none;
background:rgba(20,24,33,.88);color:#fff;font:600 20px system-ui,sans-serif;padding:10px 20px;border-radius:12px;
box-shadow:0 6px 20px rgba(0,0,0,.35);max-width:80vw;text-align:center;transition:opacity .3s}
#demo-cap small{display:block;font-weight:400;font-size:15px;opacity:.8;margin-top:3px}
#demo-title{position:fixed;inset:0;z-index:2147483644;display:flex;flex-direction:column;align-items:center;
justify-content:center;background:rgba(14,17,24,.94);color:#fff;font:700 54px system-ui,sans-serif;pointer-events:none}
#demo-title p{font:400 24px system-ui,sans-serif;opacity:.85;margin:14px 0 0;max-width:60vw;text-align:center}`;

function installOverlay(css) {
  if (document.getElementById('demo-cursor') || !document.body) return;
  const st = document.createElement('style'); st.textContent = css; document.head.append(st);
  const c = document.createElement('div'); c.id = 'demo-cursor';
  c.innerHTML = '<svg viewBox="0 0 24 24" width="26" height="26"><path d="M3 2l17 9.5-7.4 1.6L9 20z" fill="#fff" stroke="#111" stroke-width="1.6" stroke-linejoin="round"/></svg>';
  const r = document.createElement('div'); r.id = 'demo-ring';
  const cap = document.createElement('div'); cap.id = 'demo-cap'; cap.style.opacity = 0;
  document.body.append(c, r, cap);
  const esc = (s) => String(s).replace(/[&<>]/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[ch]);
  window.__cur = (x, y) => { c.style.left = x + 'px'; c.style.top = y + 'px'; };
  window.__ring = (x, y) => { r.style.left = x + 'px'; r.style.top = y + 'px'; r.classList.add('on'); setTimeout(() => r.classList.remove('on'), 450); };
  window.__cap = (a, b) => { cap.innerHTML = a ? esc(a) + (b ? `<small>${esc(b)}</small>` : '') : ''; cap.style.opacity = a ? 1 : 0; };
  window.__title = (a, b) => { let t = document.getElementById('demo-title'); if (!a) { if (t) t.remove(); return; }
    if (!t) { t = document.createElement('div'); t.id = 'demo-title'; document.body.append(t); }
    t.innerHTML = esc(a) + (b ? `<p>${esc(b)}</p>` : ''); };
}

async function startScreencast(page, dir, o) {
  const frames = path.join(dir, 'frames'); fs.mkdirSync(frames, { recursive: true });
  const cdp = await page.context().newCDPSession(page), index = [];
  let n = 0;
  cdp.on('Page.screencastFrame', ({ data, sessionId }) => {
    const name = `frames/${String(++n).padStart(6, '0')}.jpg`;
    fs.writeFileSync(path.join(dir, name), Buffer.from(data, 'base64'));
    index.push([name, Date.now() / 1000]);
    cdp.send('Page.screencastFrameAck', { sessionId }).catch(() => {});
  });
  await cdp.send('Page.startScreencast', { format: 'jpeg', quality: 85, maxWidth: o.width, maxHeight: o.height, everyNthFrame: 1 });
  return async () => {
    await cdp.send('Page.stopScreencast').catch(() => {});
    index.push(['end', Date.now() / 1000]);
    fs.writeFileSync(path.join(dir, 'frames.json'), JSON.stringify(index));
    return index.length - 1;
  };
}

async function run(tour, opts = options()) {
  const o = { ...opts };
  const probe = await fetch(o.appUrl).catch((e) => ({ ok: false, status: e.cause?.code || e.message }));
  if (!probe.ok) throw new Error(`app not reachable at ${o.appUrl} (${probe.status}); start it first`);
  if (!fs.existsSync(o.chrome)) throw new Error(`Chrome not found at ${o.chrome}; set CHROME_PATH`);
  fs.mkdirSync(o.out, { recursive: true });

  const { chromium } = loadPlaywright();
  const browser = await chromium.launch({ executablePath: o.chrome, headless: true });
  const context = await browser.newContext({ viewport: { width: o.width, height: o.height }, deviceScaleFactor: 1, bypassCSP: true });
  const page = await context.newPage();
  const cues = [], problems = [];
  let t0 = Date.now(), cx = o.width / 2, cy = o.height / 2, stop = null;
  const now = () => (Date.now() - t0) / 1000;
  const problem = (what, e) => problems.push(`${clock(now())} ${what}: ${String(e && e.message || e).split('\n')[0]}`);
  page.on('pageerror', (e) => problem('page error', e));

  const wait = (s) => page.waitForTimeout(Math.max(50, s * 1000 * o.speed));
  // A click may start a navigation that destroys the context mid-evaluate: wait for the new page, retry once
  const overlay = async (retry = true) => {
    try {
      await page.evaluate(installOverlay, OVERLAY_CSS);
      await page.evaluate(([x, y]) => window.__cur && window.__cur(x, y), [cx, cy]);
      if (cap[0]) await showCaption();
    } catch (e) {
      if (!retry || !/context was destroyed|navigat/i.test(e.message)) return problem('overlay', e);
      await page.waitForLoadState('load').catch(() => {});
      await overlay(false);
    }
  };
  page.on('load', () => { overlay(false).catch(() => {}); });
  // The caption survives navigations: overlay() re-applies it on every new page.
  // Line 1 is the chapter title; line 2 is the chapter subtitle or the latest point label / note.
  let cap = ['', ''], chap = ['', ''];
  const showCaption = () => page.evaluate(([x, y]) => window.__cap && window.__cap(x, y), cap).catch(() => {});
  const caption = (a, b = '') => { cap = [a, b || '']; return showCaption(); };
  const note = (text) => caption(chap[0], text || chap[1]);

  const t = {
    page, opts: o, wait, overlay, caption, note, problems,
    async goto(p, { dwell = 1 } = {}) {
      try {
        const res = await page.goto(/^https?:/.test(p) ? p : o.appUrl + p, { waitUntil: 'load' });
        if (!res || res.status() >= 400) problem(`goto ${p}`, `HTTP ${res ? res.status() : 'none'}`);
      } catch (e) { problem(`goto ${p}`, e); }
      await overlay(); await wait(dwell);
    },
    async chapter(title, sub) {
      cues.push({ at: now(), text: sub ? `${title} — ${sub}` : title });
      chap = [title, sub || ''];
      await overlay(); await caption(title, sub || '');
    },
    async title(a, b, { dwell = 3 } = {}) {
      await overlay(); await page.evaluate(([x, y]) => window.__title(x, y), [a, b || '']).catch(() => {});
      await wait(dwell); await page.evaluate(() => window.__title && window.__title()).catch(() => {});
    },
    async glide(x, y, ms = 700) {
      const n = Math.max(8, Math.round(ms * o.speed / 25)), x0 = cx, y0 = cy;
      for (let i = 1; i <= n; i++) {
        const k = i / n, e = k < 0.5 ? 2 * k * k : 1 - (-2 * k + 2) ** 2 / 2;
        cx = x0 + (x - x0) * e; cy = y0 + (y - y0) * e;
        await page.mouse.move(cx, cy);
        await page.evaluate(([a, b]) => window.__cur && window.__cur(a, b), [cx, cy]).catch(() => {});
        await page.waitForTimeout(Math.max(5, 25 * o.speed));
      }
    },
    // Point at an element (scrolled into view), optionally click it, then dwell for the narration
    async point(loc, { click = false, dwell = 2.5, label, sub } = {}) {
      try {
        loc = typeof loc === 'string' ? page.locator(loc) : loc;
        loc = loc.first();
        await loc.scrollIntoViewIfNeeded({ timeout: 4000 });
        const b = await loc.boundingBox();
        if (!b) throw new Error('element has no box');
        await overlay();
        if (label) await note(sub ? `${label} · ${sub}` : label);
        await t.glide(b.x + Math.min(b.width / 2, 60), b.y + b.height / 2);
        if (click) {
          await page.evaluate(([a, c]) => window.__ring(a, c), [cx, cy]);
          await page.mouse.click(cx, cy);
          await page.waitForLoadState('load').catch(() => {});
          await overlay();
        }
        await wait(dwell);
        return true;
      } catch (e) { problem(`point ${label || loc}`, e); return false; }
    },
    // Type into a field so the viewer sees each key; delay scales with SPEED
    async type(loc, text, { clear = true, dwell = 1 } = {}) {
      loc = typeof loc === 'string' ? page.locator(loc) : loc;
      if (!(await t.point(loc, { click: true, dwell: 0.3 }))) return false;
      try {
        if (clear) await page.keyboard.press(process.platform === 'darwin' ? 'Meta+A' : 'Control+A');
        await page.keyboard.type(text, { delay: Math.max(1, 45 * o.speed) });
        await wait(dwell); return true;
      } catch (e) { problem(`type into ${loc}`, e); return false; }
    },
    // Point at a <select> and choose a value (option value or label)
    async select(loc, value, { dwell = 1.2, label } = {}) {
      loc = typeof loc === 'string' ? page.locator(loc) : loc;
      if (!(await t.point(loc, { dwell: 0.4, label }))) return false;
      try {
        await loc.first().selectOption(value, { timeout: 4000 }).catch(() => loc.first().selectOption({ label: value }, { timeout: 4000 }));
        await wait(dwell); return true;
      } catch (e) { problem(`select ${value} in ${loc}`, e); return false; }
    },
    // Wait for the state that really changes (a result table, a chart); a problem when it never shows
    async expect(loc, what, { timeout = 8000 } = {}) {
      loc = typeof loc === 'string' ? page.locator(loc) : loc;
      try { await loc.first().waitFor({ state: 'visible', timeout }); return true; }
      catch (e) { problem(`expected ${what || loc}`, e); return false; }
    },
    // Sweep the cursor over the visible items of a list, pausing on each
    async sweep(sel, { max = 6, dwell = 1.6 } = {}) {
      const items = typeof sel === 'string' ? page.locator(sel) : sel, n = Math.min(max, await items.count().catch(() => 0));
      if (!n) problem(`sweep ${sel}`, 'no items');
      for (let i = 0; i < n; i++) if (await items.nth(i).isVisible().catch(() => false)) await t.point(items.nth(i), { dwell });
    },
    async scroll(px, steps = 6) {
      for (let i = 0; i < steps; i++) { await page.mouse.wheel(0, px / steps); await wait(0.4); }
    },
  };

  try {
    if (o.record && !o.dry) stop = await startScreencast(page, o.out, o);
    t0 = Date.now();
    await tour(t);
  } catch (e) { problem('tour aborted', e); }
  const end = now();
  const frames = stop ? await stop() : 0;
  await browser.close();
  fs.writeFileSync(path.join(o.out, 'problems.txt'), problems.map((p) => p + '\n').join(''));
  fs.writeFileSync(path.join(o.out, 'cues.txt'), cues.map((c) => `${clock(c.at)}  ${c.text}\n`).join(''));
  fs.writeFileSync(path.join(o.out, 'cues.srt'), toSrt(cues, end));
  return { out: o.out, seconds: end, frames, cues, problems };
}

module.exports = { run, options, toSrt, clock };

if (require.main === module) {
  const file = process.argv[2];
  if (!file) { console.error('usage: node demo-engine.cjs TOUR.cjs'); process.exit(2); }
  (async () => {
    const r = await run(require(path.resolve(file)));
    console.log(JSON.stringify({ out: r.out, seconds: Math.round(r.seconds * 10) / 10, frames: r.frames,
      cues: r.cues.length, problems: r.problems.length }));
    process.exit(r.problems.length ? 1 : 0);
  })().catch((e) => { console.error(String(e.message || e)); process.exit(2); });
}
