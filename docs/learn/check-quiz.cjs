/* Quiz checks, run by check.cjs. Drives every level like a user with a fixed random seed. */
'use strict';
function seeded(seed) { return () => { seed = (seed * 1664525 + 1013904223) % 4294967296; return seed / 4294967296; }; }

module.exports = async function ({ load, ok, click, key }) {
  const Q = (await load('quiz.html')).w.LEARN_QUIZ;
  const byId = {}; Q.questions.forEach((q) => { byId[q.id] = q; });

  // Which question is on screen: match its text.
  const current = (d) => Q.questions.find((q) => q.q === d.getElementById('qtext').textContent);
  const answerAll = (w, d, how) => {
    const seen = [];
    for (let i = 0; i < 10; i++) {
      const q = current(d); seen.push(q.id);
      const buttons = [...d.querySelectorAll('.opt')];
      const pickIdx = how(q, i);
      if (pickIdx === null) { click(w, d.getElementById('skip')); continue; }
      for (const idx of pickIdx) click(w, buttons.find((b) => Number(b.dataset.option) === idx));
      click(w, d.getElementById('next'));
    }
    return seen;
  };

  for (const lv of Q.levels) {
    // All right.
    let p = await load('quiz.html', { random: seeded(7) });
    let { w, d } = p;
    ok(p.errors.length === 0, 'quiz.html script errors: ' + p.errors.join(' | '));
    ok(d.querySelectorAll('.level').length === 3, 'start screen offers three levels');
    click(w, d.querySelector(`.level[data-level="${lv.id}"]`));
    const q1 = current(d);
    ok(q1 && q1.level === lv.id, lv.id + ': first question is from the chosen level');
    ok(d.querySelectorAll('.opt').length === q1.options.length, lv.id + ': every option is shown');
    ok(d.querySelector('.opt').getAttribute('role') === (lv.mode === 'many' ? 'checkbox' : 'radio'), lv.id + ': option role matches the mode');
    ok(d.getElementById('next').disabled, lv.id + ': Next waits for an answer');
    ok(d.getElementById('back').disabled, lv.id + ': no Back on the first question');
    const seen = answerAll(w, d, (q) => q.answer);
    ok(new Set(seen).size === 10, lv.id + ': ten different questions');
    ok(d.getElementById('report') !== null, lv.id + ': report shows after question 10');
    ok(d.querySelector('.ring text').textContent === '10/10', lv.id + ': all right scores 10/10');
    ok(d.querySelectorAll('#misses .card').length === 0, lv.id + ': no misses listed');
    ok(d.querySelectorAll('#all .card').length === 10 && d.getElementById('all').hidden, lv.id + ': full review is there but folded');
    click(w, d.getElementById('toggle-all'));
    ok(!d.getElementById('all').hidden, lv.id + ': Review all unfolds it');

    // All wrong (or skipped), checking the report lists each miss with the right answer.
    p = await load('quiz.html', { random: seeded(11) }); ({ w, d } = p);
    click(w, d.querySelector(`.level[data-level="${lv.id}"]`));
    answerAll(w, d, (q, i) => {
      if (i === 0) return null; // skip one
      const wrong = q.options.map((_, k) => k).filter((k) => !q.answer.includes(k));
      return lv.mode === 'many' ? [q.answer[0], wrong[0]] : [wrong[0]];
    });
    ok(d.querySelector('.ring text').textContent === '0/10', lv.id + ': all wrong scores 0/10');
    const misses = [...d.querySelectorAll('#misses .card')];
    ok(misses.length === 10, lv.id + ': every miss is listed, got ' + misses.length);
    ok(misses.filter((m) => m.querySelector('.verdict').textContent === 'Skipped').length === 1, lv.id + ': the skipped one says Skipped');
    ok(misses.every((m) => {
      const q = byId[m.dataset.question];
      const right = [...m.querySelectorAll('.ans li.right')].map((li) => li.firstChild.textContent);
      return right.length === q.answer.length && q.answer.every((k) => right.includes(q.options[k]));
    }), lv.id + ': each miss shows exactly the right answers');
    ok(misses.every((m) => m.querySelector('.ans li.wrong') || m.querySelector('.verdict').textContent === 'Skipped'), lv.id + ': each wrong pick is marked');
    ok(misses.every((m) => m.querySelector('a[href^="index.html#term-"]')), lv.id + ': each miss links to the guide');
    ok(d.querySelectorAll('.bars .bar').length >= 1, lv.id + ': per-layer bars shown');
    click(w, d.getElementById('retry'));
    ok(current(d) && current(d).level === lv.id, lv.id + ': Try again restarts the same level');
  }

  // Hard: a partly right set counts as wrong. Easy: keys pick and Enter moves on; Back keeps the answer.
  let { w, d } = await load('quiz.html', { random: seeded(3) });
  click(w, d.querySelector('.level[data-level="hard"]'));
  const h = current(d);
  const pos = (idx) => [...d.querySelectorAll('.opt')].findIndex((b) => Number(b.dataset.option) === idx) + 1;
  for (const k of h.answer.slice(0, -1)) key(w, d, String(pos(k)));
  ok(d.querySelectorAll('.opt[aria-checked="true"]').length === h.answer.length - 1, 'hard: number keys toggle options');
  key(w, d, String(pos(h.answer[0])));
  key(w, d, String(pos(h.answer[0])));
  key(w, d.querySelector('.opt'), 'Enter');
  ok(current(d).id !== h.id, 'hard: Enter on an option moves on instead of untoggling it');
  click(w, d.getElementById('back'));
  ok(current(d).id === h.id && d.querySelectorAll('.opt[aria-checked="true"]').length === h.answer.length - 1, 'Back keeps the earlier picks');
  for (let i = 0; i < 10; i++) { const q = current(d); if (i > 0) { const b = [...d.querySelectorAll('.opt')].find((x) => Number(x.dataset.option) === q.answer[0]); click(w, b); } click(w, d.getElementById(d.getElementById('next').disabled ? 'skip' : 'next')); }
  const card = d.querySelector(`#misses .card[data-question="${h.id}"]`);
  ok(card && card.querySelector('.verdict').textContent === 'Missed', 'hard: a partial set is a miss');

  // Shuffling: with different seeds, the right answer is not always in the first slot.
  const firsts = new Set();
  for (let s = 1; s <= 6; s++) {
    ({ w, d } = await load('quiz.html', { random: seeded(s * 97) }));
    click(w, d.querySelector('.level[data-level="easy"]'));
    const q = current(d);
    firsts.add(Number(d.querySelector('.opt').dataset.option) === q.answer[0]);
  }
  ok(firsts.has(false), 'answers are shuffled away from the first slot');
};
