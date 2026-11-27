// Engine sketch (seed): drawn cursor, captions, chapters and cue sheet for a scripted, silent UI demo. A drawn cursor glides to each control and a small
// chapter label names the point being shown; cues.txt lists each chapter's start time for the narration.
// Usage: APP_URL=http://127.0.0.1:PORT PLAYWRIGHT_MODULE=... CHROME_PATH=... SPEED=1 RECORD=dir node tour.cjs
const { chromium } = require(process.env.PLAYWRIGHT_MODULE);
const fs = require('node:fs');
const URL = process.env.APP_URL, SPEED = Number(process.env.SPEED || 1), RECORD = process.env.RECORD;
const DRY = process.env.DRY === '1';
const W = 1920, H = 1080, cues = [], problems = [];
let page, t0 = Date.now(), cx = W / 2, cy = H / 2;

const wait = (s) => page.waitForTimeout(Math.max(50, s * 1000 * SPEED));
const stamp = () => { const s = Math.round((Date.now() - t0) / 1000); return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`; };
async function overlay() {
  await page.evaluate(() => {
    if (document.getElementById('demo-cursor')) return;
    const st = document.createElement('style');
    st.textContent = `#demo-cursor{position:fixed;left:0;top:0;width:26px;height:26px;z-index:2147483647;pointer-events:none;
      transform:translate(-3px,-2px);filter:drop-shadow(0 2px 3px rgba(0,0,0,.45))}
      #demo-ring{position:fixed;width:44px;height:44px;margin:-22px 0 0 -22px;border-radius:50%;border:3px solid #ff5a36;
      z-index:2147483646;pointer-events:none;opacity:0;transition:opacity .2s, transform .35s;transform:scale(.4)}
      #demo-ring.on{opacity:1;transform:scale(1)}
      #demo-cap{position:fixed;left:50%;bottom:22px;transform:translateX(-50%);z-index:2147483645;pointer-events:none;
      background:rgba(20,24,33,.88);color:#fff;font:600 20px system-ui,sans-serif;padding:10px 20px;border-radius:12px;
      box-shadow:0 6px 20px rgba(0,0,0,.35);max-width:80vw;text-align:center;transition:opacity .3s}
      #demo-cap small{display:block;font-weight:400;font-size:15px;opacity:.8;margin-top:3px}
      #demo-title{position:fixed;inset:0;z-index:2147483644;display:flex;flex-direction:column;align-items:center;
      justify-content:center;background:rgba(14,17,24,.94);color:#fff;font:700 54px system-ui,sans-serif;pointer-events:none}
      #demo-title p{font:400 24px system-ui,sans-serif;opacity:.85;margin:14px 0 0;max-width:60vw;text-align:center}`;
    document.head.append(st);
    const c = document.createElement('div'); c.id = 'demo-cursor';
    c.innerHTML = '<svg viewBox="0 0 24 24" width="26" height="26"><path d="M3 2l17 9.5-7.4 1.6L9 20z" fill="#fff" stroke="#111" stroke-width="1.6" stroke-linejoin="round"/></svg>';
    const r = document.createElement('div'); r.id = 'demo-ring';
    const cap = document.createElement('div'); cap.id = 'demo-cap'; cap.style.opacity = 0;
    document.body.append(c, r, cap);
    window.__cur = (x, y) => { c.style.left = x + 'px'; c.style.top = y + 'px'; };
    window.__ring = (x, y) => { r.style.left = x + 'px'; r.style.top = y + 'px'; r.classList.add('on'); setTimeout(() => r.classList.remove('on'), 450); };
    window.__cap = (a, b) => { cap.innerHTML = a ? a + (b ? `<small>${b}</small>` : '') : ''; cap.style.opacity = a ? 1 : 0; };
    window.__title = (a, b) => { let t = document.getElementById('demo-title'); if (!a) { t && t.remove(); return; }
      if (!t) { t = document.createElement('div'); t.id = 'demo-title'; document.body.append(t); } t.innerHTML = a + (b ? `<p>${b}</p>` : ''); };
  });
  await page.evaluate(([x, y]) => window.__cur(x, y), [cx, cy]);
}
async function chapter(title, sub) {
  cues.push(`${stamp()}  ${title}${sub ? ' — ' + sub : ''}`);
  await overlay(); await page.evaluate(([a, b]) => window.__cap(a, b), [title, sub || '']);
}
// Glide the drawn cursor (and the real mouse) to a point
async function glide(x, y, ms = 700) {
  const n = Math.max(8, Math.round(ms * SPEED / 25)), x0 = cx, y0 = cy;
  for (let i = 1; i <= n; i++) {
    const k = i / n, e = k < .5 ? 2 * k * k : 1 - (-2 * k + 2) ** 2 / 2;
    cx = x0 + (x - x0) * e; cy = y0 + (y - y0) * e;
    await page.mouse.move(cx, cy); await page.evaluate(([a, b]) => window.__cur && window.__cur(a, b), [cx, cy]);
    await page.waitForTimeout(25 * SPEED);
  }
}
// Point at an element (scrolled into view), optionally click it, then dwell so the narration can catch up
async function point(loc, { click = false, dwell = 2.5, label } = {}) {
  try {
    loc = loc.first();
    await loc.scrollIntoViewIfNeeded({ timeout: 4000 });
    const b = await loc.boundingBox();
    if (!b) throw new Error('no box');
    await overlay();
    if (label) await page.evaluate(([a]) => window.__cap(a), [label]);
    await glide(b.x + Math.min(b.width / 2, 60), b.y + b.height / 2);
    if (click) { await page.evaluate(([a, b2]) => window.__ring(a, b2), [cx, cy]); await page.mouse.click(cx, cy); }
    await wait(dwell);
    return true;
  } catch (e) { problems.push(`${stamp()} ${label || ''} ${String(e.message).split('\n')[0]}`); return false; }
}
// Sweep the cursor down the visible items of a list or panel, pausing on each
async function sweep(sel, { max = 6, dwell = 1.6, root = page } = {}) {
  const items = root.locator(sel);
  const n = Math.min(max, await items.count().catch(() => 0));
  for (let i = 0; i < n; i++) if (await items.nth(i).isVisible().catch(() => false)) await point(items.nth(i), { dwell });
}
async function tab(view, title, sub) {
  await chapter(title, sub);
  await point(page.locator(`[data-view="${view}"]`), { click: true, dwell: 2.5 });
  await overlay();
}
async function scrollMain(px, steps = 6) {
  for (let i = 0; i < steps; i++) { await page.mouse.wheel(0, px / steps); await wait(0.5); }
}
async function openSections(scope) {
  const toggles = page.locator(`${scope} .section-toggle`);
  const n = await toggles.count();
  for (let i = 0; i < n; i++) {
    const t = toggles.nth(i);
    if (!(await t.isVisible().catch(() => false))) continue;
    const name = (await t.innerText().catch(() => '')).split('\n')[0].trim();
    const open = (await t.getAttribute('aria-expanded')) === 'true';
    await point(t, { click: !open, dwell: 1.5, label: name || undefined });
    await sweep(`${scope} .panel-section:nth-of-type(${i + 1}) label:visible`, { max: 5, dwell: 1.4 });
  }
}

