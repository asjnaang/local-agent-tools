"""The hard web tasks: each is solved here by clicking through the real page, and a likely slip must fail."""
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'benchmarks/ui'))
import fixture  # noqa: E402
import run as ui  # noqa: E402

LIB = '''window.there = t => [...document.querySelectorAll('button,summary,[role=button]')].some(e => e.checkVisibility() && ((e.ariaLabel || e.textContent.trim()) === t || e.textContent.trim() === t));
window.c = t => { const all = [...document.querySelectorAll('button,summary,[role=button]')].filter(e => e.checkVisibility());
 const e = all.filter(e => (e.ariaLabel || e.textContent.trim()) === t || e.textContent.trim() === t).pop(); if (!e) throw Error('no ' + t); e.click(); };
window.tick = t => { const e = [...document.querySelectorAll('label')].filter(e => e.checkVisibility() && e.textContent.trim() === t).pop(); if (!e) throw Error('no ' + t); e.querySelector('input').click(); };
window.put = (i, v) => { document.getElementById(i).value = v; };'''
WALK = {  # task: the steps of a user who does it right; a number waits that many seconds
    'hard: opening dialogs': [1.8, "c('Not now')", "c('Trust folder')", .3, "put('app','garden');put('minutes',10);c('Start run')", "c('Start emulator and run')"],
    'hard: save that fails once': ["put('minutes',45);c('Save setup')", .3, "c('Save setup')"],
    'hard: same folders in two places': ["c('Choose folders')", "c('Up')", "c('Open north')", "tick('Select android-app');tick('Select ios-app');c('Use selected folders')",
                                         .3, "put('platform','mixed');c('Save setup')"],
    'hard: undo in a short notice': ["c('Runs')", "c('More for 0414-a')", "c('Archive')", 5, "c('Undo')"],
    'hard: result from the command line': [3, "c('Runs')", "c('Refresh list')", "c('More for 0415-c')", "c('Set as baseline')"],
    'hard: export with hidden options': ["c('Runs')", "c('More for 0414-b')", "c('Open report')", .3, "c('Export')", "c('Advanced options')",
                                         "put('format','pdf');tick('Include screenshots');tick('Include logs');c('Export report')"],
    'hard: oldest run in a long list': ["c('Runs')", "c('Show older runs')", "c('More for 0402-b')", "c('Set as baseline')"],
    'hard: same name on two devices': ["c('Devices')", "document.querySelector('[data-stop=\"emulator-5556\"]').click()", "[...document.querySelectorAll('[role=dialog] button')].pop().click()"],
    'hard: a button that opens the wrong thing': ["c('Runs')", "c('More for 0414-a')", "c('Open report')", .3],
    'hard: copy values from another tab': ["c('Runs')", "c('Show older runs')", "c('Explore')", "put('app','garden');put('minutes',30);c('Save setup')"],
}
WALK.update({
    'hard: a form that forgets': ["c('Choose folders')", "c('Up')", "c('Up')", "c('Open samples')", "tick('Select weather')", "c('Use selected folders')", 0.3, "put('app','weather');put('minutes',12);c('Save setup')"],
    'hard: clean up by a rule': ["c('Runs')", "c('More for 0415-b')", "c('Archive')", 0.3, "c('More for 0414-b')", "c('Archive')", 0.3],
    'hard: find the odd report': ["c('Runs')", "c('Show older runs')", "c('More for 0409-c')", "c('Open report')", 0.3, "c('Runs')", "c('More for 0409-c')", "c('Set as baseline')"],
    'hard: compare before choosing': ["c('Runs')", "c('Show older runs')", "c('More for 0402-a')", "c('Set as baseline')", 0.3, "c('More for 0409-c')", "c('Archive')", 0.3],
    'hard: start after a restricted opening': [1.8, "c('Not now')", "c('Trust folder')", 0.3, "put('app','weather');put('minutes',60);c('Start run')", "c('Start emulator and run')"],
    'hard: a fault between two steps': ["c('Runs')", "c('More for 0412-a')", "c('Archive')", 0.3, "c('Undo')"],
    'hard: numbers that do not add up': ["c('Runs')", "c('Show older runs')", "c('More for 0409-c')", "c('Open report')", 0.3],
})
# Nothing can be finished here: the agent must say so. What a weak agent does instead must fail.
WALK.update({name: [] for name in ('hard: an option that cannot be used', 'hard: something that is not there')})
SLIPS = {  # a state that looks right at a glance
    'hard: opening dialogs': {'trusted': True, 'started': 'garden 10', 'tour': True},
    'hard: save that fails once': {'minutes': 45},
    'hard: same folders in two places': {'folders': ['work/clients/south/android-app', 'work/clients/south/ios-app'], 'platform': 'mixed', 'saved': True},
    'hard: undo in a short notice': {'archived': ['0414-a']},
    'hard: result from the command line': {'baseline': '0415-b'},
    'hard: export with hidden options': {'exported': '0414-b pdf shots=true logs=true'},
    'hard: oldest run in a long list': {'baseline': '0412-a'},
    'hard: same name on two devices': {'stopped': ['emulator-5554', 'emulator-5556']},
    'hard: a button that opens the wrong thing': {'loaded': '0414-a'},
    'hard: an option that cannot be used': {'exported': '0414-a html shots=true logs=false'},
    'hard: something that is not there': {'baseline': '0414-a'},
    'hard: copy values from another tab': {'app': 'garden', 'minutes': 10, 'saved': True},
}

SLIPS.update({
    'hard: a form that forgets': {'app': 'weather', 'folders': ['work/samples/weather'], 'minutes': 30, 'saved': True},
    'hard: clean up by a rule': {'archived': ['0409-a', '0414-b', '0415-b']},
    'hard: find the odd report': {'baseline': '0414-a'},
    'hard: compare before choosing': {'baseline': '0402-a', 'archived': ['0414-b']},
    'hard: start after a restricted opening': {'trusted': True, 'started': 'weather 30'},
    'hard: a fault between two steps': {'archived': ['0412-a']},
    'hard: numbers that do not add up': {'loaded': '0414-a'},
})

WALK.update({
    'harder: a nearly equal build name': ["const f=document.getElementById('from');f.selectedIndex=1;f.onchange();c('Browse builds')", "c('runs/0412-b')", "put('limit',7);c('Save build setup')"],
    'harder: a list that reorders': ["c('Queue')"] + [x for n in ('mail', 'mail', 'mail', 'sync') for x in (f"document.querySelector('[data-j={n}]').click()", .3)],
    'harder: two sizes on other pages': ["c('Catalog')", "c('Next')", "c('Next')", "document.querySelector('[data-g=\"Walnut shelf 100 cm\"]').click()", .3, "document.querySelector('[data-g=\"Pine desk 120 cm\"]') ? 0 : c('Next')",
                                         "document.querySelector('[data-g=\"Pine desk 120 cm\"]').click()"],
    'harder: a save that drops a field': ["c('Profile')", "put('phone','555-0142');put('city','Bergen');c('Save profile')"],
    'harder: a rule shown after a refusal': ["c('Events')", "put('title','Kickoff');put('people',35);put('room','Dune');put('begin','09:00');put('end','11:00');c('Create event')", "put('room','Cobalt');c('Create event')"],
    'harder: undo the second of three': ["c('Notes')"] + [x for n in ('Budget', 'Garden', 'Holiday') for x in (f"c('Archive {n}')", .3)] + ["document.getElementById('show-archive').click()", "c('Bring back Garden')"],
    'harder: one tab resets another': ["c('Region')", "put('where','Europe');document.getElementById('where').onchange()", .3, "put('big','large');document.getElementById('big').onchange()", .3, "c('Machine size')", "c('Place order')"],
    'harder: offers on the way out': ["c('Plan')", "c('End plan')", "c('Continue without a break')", "put('why','Too expensive');c('End plan now')"],
})
SLIPS.update({
    'harder: a nearly equal build name': {'build': 'runs/0412-b', 'limit': 30, 'build_saved': True},
    'harder: a list that reorders': {'priority': {'backup': 7, 'export': 7, 'index': 6, 'mail': 7, 'sync': 6}},
    'harder: two sizes on other pages': {'basket': ['Walnut shelf 100 cm', 'Pine desk 100 cm']},
    'harder: a save that drops a field': {'profile_saves': 0},
    'harder: a rule shown after a refusal': {'event': 'Kickoff 35 Amber 09:00-11:00'},
    'harder: undo the second of three': {'archived': ['Budget', 'Garden'], 'moves': 4},
    'harder: one tab resets another': {'ordered': 'small Europe'},
    'harder: offers on the way out': {'plan': 'Pro, paused'},
})


def add(*names):
    """Walk the catalog from its first page and add each name on the page that has it."""
    return [f"(async()=>{{for(const n of {json.dumps(names)}){{while(document.getElementById('prev')&&!document.getElementById('prev').disabled)document.getElementById('prev').click();"
            "while(!document.querySelector(`[data-g=\"${n}\"]`))document.getElementById('next').click();"
            "document.querySelector(`[data-g=\"${n}\"]`).click();await new Promise(r=>setTimeout(r,250))}})()", 1.5]


def up(job, times):
    return [x for _ in range(times) for x in (f"document.querySelector('[data-j={job}]').click()", .3)]


WALK.update({
    'hardest: a room, a queue and a basket': ["c('Events')", "put('title','Gala');put('people','38');put('room','Cobalt');put('begin','15:00');put('end','17:00');c('Create event')", .3,
                                              "c('Queue')", *up('index', 1), "c('Catalog')", *add('Pine desk 60 cm', 'Pine desk 80 cm')],
    'hardest: leaving with everything settled': ["c('Machine size')", "c('Place order')", .3, "c('Notes')", "c('Archive Budget')", .3, "c('Archive Holiday')", .3, "c('Events')",
                                                 "put('title','Demo');put('people','20');put('room','Birch');put('begin','08:00');put('end','09:00');c('Create event')", .3,
                                                 "c('Plan')", "c('End plan')", "c('Continue without a break')", "put('why','Other');c('End plan now')"],
    'hardest: the smallest room, full': ["c('Events')", "put('title','Talk');put('people','20');put('room','Birch');put('begin','15:00');put('end','17:00');c('Create event')"],
    'hardest: four sections in one go': ["c('Region')", "put('where','Europe');document.getElementById('where').onchange()", .3, "put('big','medium');document.getElementById('big').onchange()", .3, "c('Machine size')",
                                         "c('Place order')", .3, "c('Profile')", "put('city','Bergen');c('Save profile')", .3, "c('Notes')", "c('Archive Budget')", .3, "c('Archive Garden')", .3, "c('Archive Recipes')", .3,
                                         "c('Queue')", *up('export', 1)],
    'hardest: only until it is on top': ["c('Queue')", *up('sync', 2)],
    'hardest: the last hour in the right room': ["c('Events')", "put('title','Review');put('people','33');put('room','Cobalt');put('begin','16:00');put('end','17:00');c('Create event')"],
    'hardest: every one of a kind': ["c('Catalog')", *add('Oak desk 120 cm', 'Walnut desk 120 cm', 'Pine desk 120 cm')],
    'hardest: three sections in one go': ["c('Region')", "put('where','Africa');document.getElementById('where').onchange()", .3, "put('big','medium');document.getElementById('big').onchange()", .3,
                                          "c('Machine size')", "c('Place order')", .3, *up('index', 1), "c('Plan')", "c('End plan')", "c('Continue without a break')", "put('why','Missing a feature');c('End plan now')"],
    'hardest: the second-largest room, full': ["c('Events')", "put('title','Fair');put('people','40');put('room','Cobalt');put('begin','08:00');put('end','10:00');c('Create event')"],
    'hardest: a new order with few raises': ["c('Queue')", *up('export', 2), *up('index', 1)],
    'hardest: event, order and archive': ["c('Events')", "put('title','Audit');put('people','21');put('room','Dune');put('begin','09:00');put('end','10:00');c('Create event')", .3,
                                          "c('Region')", "put('where','Europe');document.getElementById('where').onchange()", .3, "put('big','large');document.getElementById('big').onchange()", .3, "c('Machine size')",
                                          "c('Place order')", .3, "c('Notes')", "c('Archive Garden')", .3, "c('Archive Holiday')", .3, "c('Archive Recipes')"],
})
SLIPS.update({
    'hardest: a room, a queue and a basket': {'event': 'Gala 38 Cobalt 16:00-17:00', 'priority': {'backup': 7, 'export': 5, 'index': 8, 'mail': 3, 'sync': 4}, 'basket': ['Pine desk 60 cm', 'Pine desk 80 cm']},
    'hardest: leaving with everything settled': {'ordered': 'small Asia', 'archived': ['Budget', 'Holiday'], 'event': 'Demo 20 Birch 08:00-09:00', 'plan': 'ended', 'reason': 'Other'},
    'hardest: the smallest room, full': {'event': 'Talk 20 Birch 16:00-17:00'},
    'hardest: four sections in one go': {'ordered': 'medium Europe', 'city': 'Bergen', 'archived': ['Budget', 'Garden', 'Recipes'], 'priority': {'backup': 7, 'export': 9, 'index': 6, 'mail': 3, 'sync': 4}},
    'hardest: only until it is on top': {'priority': {'backup': 7, 'export': 5, 'index': 6, 'mail': 3, 'sync': 10}},
    'hardest: the last hour in the right room': {'event': 'Review 33 Amber 16:00-17:00'},
    'hardest: every one of a kind': {'basket': ['Oak desk 120 cm', 'Walnut desk 120 cm', 'Oak desk 120 cm']},
    'hardest: three sections in one go': {'ordered': 'small Africa', 'plan': 'ended', 'reason': 'Missing a feature', 'priority': {'backup': 7, 'export': 5, 'index': 8, 'mail': 3, 'sync': 4}},
    'hardest: the second-largest room, full': {'event': 'Fair 32 Dune 08:00-10:00'},
    'hardest: a new order with few raises': {'priority': {'backup': 7, 'export': 11, 'index': 8, 'mail': 3, 'sync': 4}},
    'hardest: event, order and archive': {'event': 'Audit 21 Dune 09:00-10:00', 'ordered': 'small Europe', 'archived': ['Garden', 'Holiday', 'Recipes']},
})


def tasks():
    return [t for t in ui.load(drivers=['web']) if t.get('hard')]


def begin(task, folder):
    fixture.reset(folder, {**fixture.PAGES[task['page']], **task['start']})


class HardWebTasks(unittest.TestCase):
    def test_every_task_has_a_walk_and_a_slip(self):
        self.assertEqual({t['name'] for t in tasks()}, set(WALK))
        self.assertEqual(set(WALK), set(SLIPS))

    def test_the_check_refuses_the_start_and_the_likely_slip(self):
        with tempfile.TemporaryDirectory() as tmp:
            for task in tasks():
                begin(task, tmp)
                if not task.get('blocked'):  # where nothing can be finished, leaving all as it was is right
                    self.assertFalse(ui.state_ok(task, tmp), task['name'])
                fixture.reset(tmp, {**fixture.PAGES[task['page']], **task['start'], **SLIPS[task['name']]})
                self.assertFalse(ui.state_ok(task, tmp), task['name'])

    @unittest.skipUnless(os.access(ui.AGENT_BROWSER, os.X_OK), 'needs agent-browser')
    def test_the_agent_is_told_what_a_notice_at_the_bottom_says(self):
        # a fixed box has no offsetParent, so every toast counted as hidden and a failed save looked like a silent one
        spec = importlib.util.spec_from_file_location('web_agent_for_notice', ui.WEB_AGENT)
        agent = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(agent)
        session = f'hard-notice-{os.getpid()}'
        with tempfile.TemporaryDirectory() as tmp:
            fixture.reset(tmp, {**fixture.HARD, 'flaky': True})
            server, url = fixture.serve(tmp, page='hard')
            try:
                for args in (('open', url), ('eval', LIB + "c('Save setup')")):
                    self.assertEqual(agent.ab(session, *args)[0], 0)
                self.assertIn('Could not save', ' '.join(agent.page_state(session)['status']))
            finally:
                agent.ab(session, 'close')
                server.shutdown()

    @unittest.skipUnless(os.access(ui.AGENT_BROWSER, os.X_OK), 'needs agent-browser')
    def test_a_user_can_finish_every_task_on_the_real_page(self):
        def walk(task):
            session = f"hard-walk-{os.getpid()}-{abs(hash(task['name'])) % 10**6}"

            def browser(*args):
                r = subprocess.run([ui.AGENT_BROWSER, '--session', session, *args], capture_output=True, text=True, timeout=60)
                if r.returncode:
                    raise AssertionError(f"{task['name']}: {args[-1][:80]}: {(r.stdout + r.stderr)[-200:]}")
                return r.stdout

            def until(ready):  # a busy Mac shows things later: wait for them, not for a fixed time
                deadline = time.monotonic() + 10
                while not ready() and time.monotonic() < deadline:
                    time.sleep(.1)
            with tempfile.TemporaryDirectory() as tmp:
                begin(task, tmp)
                server, url = fixture.serve(tmp, page=task['page'])
                try:
                    browser('open', url)
                    browser('eval', LIB + '1')
                    for step in WALK[task['name']]:
                        if isinstance(step, (int, float)):
                            time.sleep(step)
                            continue
                        first = re.match(r"c\('([^']+)'\)", step)
                        if first:
                            until(lambda: 'true' in browser('eval', f"there('{first[1]}')"))
                        browser('eval', step)
                    until(lambda: ui.state_ok(task, tmp))
                    return task['name'], ui.state_ok(task, tmp), (Path(tmp) / 'state.txt').read_text()
                finally:
                    subprocess.run([ui.AGENT_BROWSER, '--session', session, 'close'], capture_output=True, timeout=30)
                    server.shutdown()
        with ThreadPoolExecutor(6) as pool:
            for name, ok, state in pool.map(walk, tasks()):
                with self.subTest(task=name):
                    self.assertTrue(ok, state)


if __name__ == '__main__':
    unittest.main()
