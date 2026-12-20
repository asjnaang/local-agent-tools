/* Three kinds of user take every level to the report, each in their own way. Run by check.cjs.
   1. Keyboard learner: keys only, goes back to change an answer, reads every miss.
   2. Rusher: double clicks, held Enter, skips, Next with nothing picked, jumps levels from the report.
   3. Screen reader and phone user: checks roles, labels and focus on every screen, then follows the report's links. */
'use strict';
function seeded(seed) { return () => { seed = (seed * 1664525 + 1013904223) % 4294967296; return seed / 4294967296; }; }

module.exports = async function ({ load, ok }) {
  const base = await load('quiz.html');
  const Q = base.w.LEARN_QUIZ, S = base.w.LEARN_STACK;
  const byId = {}; Q.questions.forEach((q) => { byId[q.id] = q; });
  const termIds = new Set(S.terms.map((t) => t.id));
  const same = (a, b) => a.length === b.length && a.every((x) => b.includes(x));

  function ui(w, d) {
    const u = {
      q: () => Q.questions.find((q) => q.q === d.getElementById('qtext').textContent),
      opts: () => [...d.querySelectorAll('.opt')],
      pos: (idx) => u.opts().findIndex((b) => Number(b.dataset.option) === idx) + 1,
      checked: () => u.opts().filter((b) => b.getAttribute('aria-checked') === 'true').map((b) => Number(b.dataset.option)),
      // A real click: the browser skips disabled buttons, and detail counts clicks in a double click.
      click: (n, detail = 1) => { if (n.disabled || n.hidden) return false; n.dispatchEvent(new w.MouseEvent('click', { bubbles: true, detail })); return true; },
      // Keyboard activation of a button (Enter or Space on it): focus, then a click with detail 0.
      press: (n) => { if (n.disabled || n.hidden) return false; n.focus(); n.dispatchEvent(new w.MouseEvent('click', { bubbles: true, detail: 0 })); return true; },
      key: (k, target, extra = {}) => (target || d.activeElement || d.body).dispatchEvent(new w.KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true, ...extra })),
      wrongOne: (q) => q.options.map((_, k) => k).filter((k) => !q.answer.includes(k))[0],
      ringText: () => d.querySelector('.ring text').textContent,
    };
    return u;
  }

  for (const lv of Q.levels) {
    const many = lv.mode === 'many';

    /* 1. Keyboard learner */
    {
      const p = await load('quiz.html', { random: seeded(21) }), { w, d } = p, u = ui(w, d);
      u.press(d.querySelector(`.level[data-level="${lv.id}"]`));
      const want = {};
      for (let i = 0; i < 10; i++) {
        const q = u.q();
        ok(d.activeElement === d.getElementById('qtext'), `keyboard ${lv.id} q${i + 1}: focus starts on the question`);
        // Answer the even ones right and the odd ones wrong, with number keys only.
        const pick = i % 2 === 0 ? q.answer : [u.wrongOne(q)];
        for (const k of pick) u.key(String(u.pos(k)));
        ok(same(u.checked(), pick), `keyboard ${lv.id} q${i + 1}: number keys picked what was meant`);
        want[q.id] = pick;
        if (i === 4) {
          // Go back one, check the answer is kept, change it to right, and come forward again.
          u.press(d.getElementById('back'));
          const prev = u.q();
          ok(same(u.checked(), want[prev.id]), `keyboard ${lv.id}: Back shows the saved answer`);
          ok(d.getElementById('skip').hidden, `keyboard ${lv.id}: no Skip on an answered question, so Back cannot erase it`);
          for (const k of u.checked()) if (many) u.key(String(u.pos(k)));
          for (const k of prev.answer) u.key(String(u.pos(k)));
          ok(same(u.checked(), prev.answer), `keyboard ${lv.id}: changed the earlier answer`);
          want[prev.id] = prev.answer;
          u.key('Enter');
          ok(u.q().id === q.id && same(u.checked(), pick), `keyboard ${lv.id}: Enter returns to the question with its answer kept`);
        }
        if (i === 6) {
          // Arrow keys move between options: radios select as they move, checkboxes only move.
          u.opts()[0].focus(); u.key('ArrowDown');
          ok(d.activeElement === u.opts()[1], `keyboard ${lv.id}: arrow down moves to the next option`);
          ok(many ? same(u.checked(), pick) : same(u.checked(), [Number(u.opts()[1].dataset.option)]), `keyboard ${lv.id}: ${many ? 'arrows leave the ticks alone' : 'arrows select the radio they reach'}`);
          u.key('ArrowUp'); u.key('ArrowUp');
          ok(d.activeElement === u.opts()[u.opts().length - 1], `keyboard ${lv.id}: arrow up wraps to the last option`);
          if (!many) {
            ok(u.opts().filter((b) => b.tabIndex === 0).length === 1 && u.opts().find((b) => b.tabIndex === 0) === d.activeElement, `keyboard ${lv.id}: the radio group has one Tab stop, on the chosen option`);
            const target = u.opts()[u.pos(pick[0]) - 1];
            target.focus(); u.key('Enter', target);
            ok(same(u.checked(), pick) && u.q().id === q.id, `keyboard ${lv.id}: Enter on a radio it has not picked picks it and stays`);
            u.key('Enter', target);
            continue; // Enter on the picked radio moved on
          }
        }
        if (i === 5 && many) {
          // Select-all: Enter never ticks; Space (a click) does. Enter only moves on once something is ticked.
          const box = u.opts().find((b) => b.getAttribute('aria-checked') !== 'true');
          const before = u.checked().slice(); box.focus(); u.key('Enter', box);
          ok(u.q().id !== q.id, `keyboard ${lv.id}: Enter on a box moves on and does not tick it`);
          u.press(d.getElementById('back'));
          ok(same(u.checked(), before), `keyboard ${lv.id}: the ticks are as they were`);
          u.key('Enter');
          continue;
        }
        if (i === 7) {
          // Number keys do nothing while focus is in the page navigation.
          const nav = d.querySelector('nav a'); nav.focus(); u.key(String(u.pos(u.wrongOne(q))), nav);
          ok(same(u.checked(), pick), `keyboard ${lv.id}: number keys are ignored in the navigation`);
          const enter = new w.KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true });
          nav.dispatchEvent(enter);
          ok(!enter.defaultPrevented && u.q().id === q.id, `keyboard ${lv.id}: Enter on a navigation link follows the link, not the quiz`);
          d.getElementById('qtext').focus();
        }
        u.key('Enter');
      }
      ok(d.getElementById('report') !== null, `keyboard ${lv.id}: reached the report`);
      ok(d.activeElement && d.activeElement.tagName === 'H1', `keyboard ${lv.id}: focus lands on the report heading`);
      const right = Object.keys(want).filter((id) => same(want[id], byId[id].answer)).length;
      ok(u.ringText() === right + '/10', `keyboard ${lv.id}: score ${u.ringText()} matches the ${right} right answers given`);
      const misses = [...d.querySelectorAll('#misses .card')];
      ok(misses.length === 10 - right, `keyboard ${lv.id}: every wrong answer is listed`);
      ok(misses.every((m) => [...m.querySelectorAll('.ans li.wrong')].some((li) => li.querySelector('.why').textContent === 'your answer, wrong')),
        `keyboard ${lv.id}: each miss shows the answer given, marked wrong`);
      ok(misses.every((m) => [...m.querySelectorAll('.ans li.right')].length === byId[m.dataset.question].answer.length),
        `keyboard ${lv.id}: each miss shows every right answer`);
      ok(p.errors.length === 0, `keyboard ${lv.id}: no script errors`);
    }

    /* 2. Rusher */
    {
      const p = await load('quiz.html', { random: seeded(33) }), { w, d } = p, u = ui(w, d);
      const card = d.querySelector(`.level[data-level="${lv.id}"]`);
      u.click(card, 1);
      // The second click of the double click lands on the new screen; it must not pick anything.
      const under = u.opts()[0]; u.click(under, 2);
      ok(u.checked().length === 0, `rusher ${lv.id}: a double click on the level card does not pick an answer`);
      const first = u.q();
      ok(!u.click(d.getElementById('next')), `rusher ${lv.id}: Next cannot be pressed with nothing picked`);
      ok(u.q().id === first.id, `rusher ${lv.id}: still on the first question`);
      u.key('Enter', d.body);
      ok(u.q().id === first.id, `rusher ${lv.id}: Enter with nothing picked stays put`);
      u.click(d.getElementById('skip'), 1); const second = u.q(); u.click(d.getElementById('skip'), 2);
      ok(u.q().id === second.id, `rusher ${lv.id}: a double click on Skip skips one question, not two`);
      u.click(u.opts()[0]);
      const held = u.q();
      u.key('Enter', d.body);
      ok(u.q().id !== held.id, `rusher ${lv.id}: Enter moves on`);
      // Holding Enter down: the key repeats arrive on the next question, which already has a pick.
      u.click(u.opts()[0]); u.key('Enter', d.body, { repeat: true }); u.key('Enter', d.body, { repeat: true });
      ok(d.querySelector('.qhead span').textContent.includes('Question 3 of 10'), `rusher ${lv.id}: a held Enter moves one question only`);
      while (!d.getElementById('report')) {
        const s = d.getElementById('skip');
        if (!u.click(s)) u.click(d.getElementById('next'));
      }
      const skipped = [...d.querySelectorAll('#misses .card .verdict')].filter((v) => v.textContent === 'Skipped').length;
      ok(skipped === 8, `rusher ${lv.id}: 8 skipped questions are listed as Skipped, got ${skipped}`);
      const score = Number(u.ringText().split('/')[0]);
      ok(d.querySelectorAll('#misses .card').length === 10 - score, `rusher ${lv.id}: misses and score agree`);
      ok(score > 0 || d.querySelectorAll('.ring circle').length === 1, `rusher ${lv.id}: an empty score draws no arc`);
      const other = d.querySelector('#report .actions [data-level]');
      u.click(other, 1); u.click(u.opts()[0], 2);
      ok(u.q() && u.q().level === other.dataset.level && u.checked().length === 0, `rusher ${lv.id}: jumping to ${other.dataset.level} from the report starts it clean`);
      ok(p.errors.length === 0, `rusher ${lv.id}: no script errors`);
    }

    /* 3. Screen reader and phone user */
    {
      const p = await load('quiz.html', { random: seeded(45) }), { w, d } = p, u = ui(w, d);
      ok(!d.getElementById('quiz').hasAttribute('aria-live'), `reader ${lv.id}: the page is not one big live region`);
      ok(d.activeElement && d.activeElement.tagName === 'H1', `reader ${lv.id}: focus starts on the page heading`);
      u.click(d.querySelector(`.level[data-level="${lv.id}"]`));
      for (let i = 0; i < 10; i++) {
        const q = u.q(), bar = d.querySelector('[role="progressbar"]'), group = d.querySelector('.opts');
        ok(d.getElementById('qtext').tagName === 'H1' && d.activeElement === d.getElementById('qtext'), `reader ${lv.id} q${i + 1}: the question is a focused heading`);
        ok(group.getAttribute('role') === (many ? 'group' : 'radiogroup') && group.getAttribute('aria-labelledby') === 'qtext', `reader ${lv.id} q${i + 1}: options are a labelled group`);
        ok(bar.getAttribute('aria-label') && bar.getAttribute('aria-valuetext') === i + ' of 10 answered or skipped', `reader ${lv.id} q${i + 1}: progress reads in words`);
        ok(u.opts().every((b) => b.getAttribute('role') === (many ? 'checkbox' : 'radio') && b.hasAttribute('aria-checked')), `reader ${lv.id} q${i + 1}: every option says its state`);
        ok(d.querySelector('.hint').textContent === (many ? 'Select all that apply.' : 'Choose one.'), `reader ${lv.id} q${i + 1}: the hint says how many to pick`);
        ok(!d.querySelector('.qhead .tag'), `reader ${lv.id} q${i + 1}: no layer tag gives the answer away`);
        // Tap: right on the first three, then one wrong, then skips.
        const pick = i < 3 ? q.answer : i < 6 ? [u.wrongOne(q)] : [];
        for (const k of pick) u.click(u.opts()[u.pos(k) - 1]);
        ok(pick.every((k) => u.opts()[u.pos(k) - 1].getAttribute('aria-checked') === 'true'), `reader ${lv.id} q${i + 1}: aria-checked follows the taps`);
        u.click(d.getElementById(pick.length ? 'next' : 'skip'));
      }
      ok(u.ringText() === '3/10', `reader ${lv.id}: three right scores 3/10`);
      const ring = d.querySelector('.ring');
      ok(ring.getAttribute('role') === 'img' && ring.getAttribute('aria-label') === '3 of 10 right', `reader ${lv.id}: the score ring has a spoken label`);
      const bars = d.querySelector('.bars');
      ok(bars.getAttribute('role') === 'list' && [...bars.children].every((b) => b.getAttribute('role') === 'listitem'), `reader ${lv.id}: layer bars read as a list`);
      ok([...bars.querySelectorAll('.track')].every((t) => t.getAttribute('aria-hidden') === 'true'), `reader ${lv.id}: bar graphics are hidden from speech`);
      ok(d.querySelectorAll('#misses .card .tag[data-layer]').length === d.querySelectorAll('#misses .card').length, `reader ${lv.id}: each report card names its layer`);
      ok(d.getElementById('toggle-all').getAttribute('aria-expanded') === 'false' && d.getElementById('toggle-all').getAttribute('aria-controls') === 'all', `reader ${lv.id}: the review toggle says it is folded`);
      const links = [...d.querySelectorAll('#report a[href^="index.html#term-"]')];
      ok(links.every((a) => a.target === '_blank' && a.rel === 'noopener'), `reader ${lv.id}: guide links open a new tab, so the report stays`);
      ok(links.length >= 7 && links.every((a) => termIds.has(a.getAttribute('href').slice('index.html#term-'.length))), `reader ${lv.id}: every guide link points at a real term`);
      const target = links[0].getAttribute('href').slice('index.html'.length);
      const g = await load('index.html', { hash: target });
      ok(g.d.getElementById('drawer').classList.contains('open') && g.d.activeElement === g.d.getElementById('drawer-close'), `reader ${lv.id}: following a report link opens that term with focus inside`);
      ok(g.errors.length === 0 && p.errors.length === 0, `reader ${lv.id}: no script errors`);
    }
  }

  // A perfect hard score does not suggest a harder level.
  {
    const { w, d } = await load('quiz.html', { random: seeded(5) }), u = ui(w, d);
    u.click(d.querySelector('.level[data-level="hard"]'));
    while (!d.getElementById('report')) { for (const k of u.q().answer) u.click(u.opts()[u.pos(k) - 1]); u.click(d.getElementById('next')); }
    ok(!d.getElementById('report').textContent.includes('Try a harder level'), 'a perfect hard score does not ask for a harder level');
  }
};
