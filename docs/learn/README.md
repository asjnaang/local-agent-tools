# Learn: how local LLMs run

A guide and quiz that place every local-LLM word in the layer where it works:
hardware, backend, framework, weights, engine, server, app and agent. Read it before
you pick a runtime, a model file or a setup, so you know what each piece does and
which question to ask.

- [index.html](index.html): the guide. Open it straight from disk; it needs no server or network.
  Sections: the stack, one request from prompt to answer, a memory calculator, setups
  (Mac, Windows, Linux, NVIDIA boxes, cloud CPU and GPU servers), the glossary, and
  questions to ask before you switch. Tap any term for what it is, what it is not, the
  layers it spans and its sources. Link to a term with `index.html#term-<id>`.
- [quiz.html](quiz.html): ten questions per level. Easy and medium have one right answer;
  hard asks you to select every answer that applies and only the exact set counts.
  Questions and options are shuffled on every run, you can skip or go back, and the
  report lists each miss with the right answer, why, and a link to the guide.
- [REFERENCE.md](REFERENCE.md): the guide's content (not the quiz) as Markdown, for agents and
  for review in a pull request. Generated; do not edit by hand.

## Update it

All content lives in three data files. The pages and the reference are built from them.

| File | Holds |
| --- | --- |
| `data/stack.js` | layers, terms, the request journey, questions to ask |
| `data/setups.js` | setups and what each layer runs on them |
| `data/quiz.js` | levels and questions |

Each file sets one `window.LEARN_*` value to plain JSON, so the pages work from
`file://` (browsers block `fetch` there). Keep it strict JSON: double quotes, no trailing
commas, no comments inside the value.

A term looks like this:

```json
{"id": "llama-server", "name": "llama-server", "layer": "server", "also": ["engine"],
 "kind": "server", "one": "One line on what it is.",
 "detail": "A few sentences on how it works.",
 "confuse": "What it is often mixed up with, and the difference.",
 "sources": ["https://..."]}
```

- `layer` is where the term does its main work; `also` lists other layers it spans.
- Every term needs at least one `https://` source you read yourself. Put the date you
  checked the facts in `checked` at the top of the file you changed.
- Leave out version numbers. Give a default (a port, a context length) only when its source
  states it, and say it is a default, because defaults change between releases.

A question has `level` (`easy`, `medium`, `hard`), `layer`, `terms` (ids the report links
to), `q`, `options`, `answer` (0-based indexes) and `why`. Easy and medium have one answer;
hard has six options and two to five answers. Write the right answer anywhere in the list:
the quiz shuffles options on every run. Keep ten questions per level. The tests fail if the
answers can be guessed from their shape: one hard answer count on more than 4 of 10
questions, the right option being the longest in more than 40% of one-answer questions,
or a hard question whose right options are on average more than 1.5 times as long as its
wrong ones. Keep wrong options plausible and in the same shape and tone as the right ones
(all bare names, or all full sentences): a near miss teaches more than an absurd one.

## Check it

From the repo root:

```bash
python3 scripts/learn-reference.py                 # rebuild REFERENCE.md
python3 -m unittest tests.test_learn_docs          # data shape, links, reference up to date
(cd ui-checks && npm ci) && node docs/learn/check.cjs   # drives both pages headless
```

`check.cjs` uses jsdom, so it needs no browser download. It drives the guide (drawer, keyboard
focus, setup tabs, search, memory sums, links) and every quiz level to the report, then
`check-personas.cjs` takes each level again as three kinds of user: a keyboard-only learner,
a rusher (double clicks, held Enter, skips) and a screen reader or phone user (roles, labels,
focus, report links). It checks behaviour, not layout: open both pages in a browser at a wide
and a narrow width, in light and dark mode, before you merge a visual change. Text colours
were checked for WCAG contrast (4.5:1 for text, 3:1 for the focus ring) in both modes; check
again if you change a colour.
