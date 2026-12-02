#!/usr/bin/env python3
"""Exercise every option of a local web UI without a model or cloud tokens, and report what broke.

    scripts/web-sweep.py http://127.0.0.1:PORT/ --out report.json \
        [--tabs CSS] [--fake 'GLOB=JSON'] [--block 'GLOB'] [--watch CSS] [--triage]

For each top-level tab (buttons inside <nav>, or --tabs CSS) the sweep finds the visible controls and, one
control at a time: tries each <select> option, toggles checkboxes, clicks radios, enters an empty and an
invalid value into text fields (then restores them), opens <details>, and clicks buttons whose label and visible text do
not match --deny. After each action it waits for the page's fetches to settle and records the delta:
new status/alert/validation text, console errors, uncaught page errors, HTTP >= 400 responses, changes in
--watch elements, and controls appearing or disappearing. Records go to --out (JSON); stdout gets a short
summary. --triage asks the local model (ask-local.sh) to group the anomalies; the raw report stays the
evidence. Safety comes from the caller: --deny skips destructive buttons by label or visible text, --block aborts and
--fake answers matching requests inside the browser, and the server should run against a sandbox.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
AB = os.environ.get('AGENT_BROWSER') or os.path.expanduser(
    '~/.local/share/agentic-tools/browser/node_modules/.bin/agent-browser')
DENY = (r'\b(start|scan|generate|activate|apply|export|save|try|delete|remove|stop|force|pause|install|'
        r'revert|promote|submit|send|reset|choose system|browse|upload|download|sign ?out|log ?out)\b|^…$')

HOOKS = r"""(()=>{if(window.__sw)return 'ok';const sw=window.__sw={errors:[],http:[],inflight:0};
const push=(k,v)=>sw[k].push(String(v).slice(0,300));
addEventListener('error',e=>push('errors',e.message||e));addEventListener('unhandledrejection',e=>push('errors',e.reason&&e.reason.message||e.reason));
const ce=console.error;console.error=(...a)=>{push('errors',a.join(' '));ce(...a)};
const f=window.fetch;window.fetch=async(...a)=>{sw.inflight++;try{const r=await f(...a);if(r.status>=400){let t='';try{t=await r.clone().text()}catch(_){}
sw.http.push({url:String(a[0]).slice(0,120),status:r.status,body:t.slice(0,240)})}return r}catch(e){sw.http.push({url:String(a[0]).slice(0,120),status:0,body:String(e).slice(0,160)});throw e}finally{sw.inflight--}};
const vis=e=>!!(e&&e.offsetParent!==null&&!e.closest('[hidden],[inert]'));
const fullLabel=e=>{const l=e.getAttribute('aria-label')||(e.labels&&e.labels[0]&&e.labels[0].innerText)||e.title||e.placeholder||e.innerText||e.name||e.id||'';return l.replace(/\s+/g,' ').trim()};
const label=e=>fullLabel(e).slice(0,80);
const denied=e=>sw.deny.test(fullLabel(e))||sw.deny.test((e.matches('input[type=button]')?e.value:e.innerText||'').replace(/\s+/g,' ').trim());
sw.navigationSkips=new Map();
const navigationDenied=(e,type)=>{
 if(!denied(e))return false;
 const key=type+'|'+(e.id||label(e));
 sw.navigationSkips.set(key,{key,label:label(e),type,skipped:'denied'});
 return true;
};
sw.openTab=async(selector,text,restore)=>{
 const tab=[...document.querySelectorAll(selector)].find(b=>b.innerText.trim()===text);
 if(!tab||navigationDenied(tab,'tab'))return false;
 if(!restore||(tab.getAttribute('aria-current')!=='page'&&!tab.classList.contains('active')))tab.click();
 if(restore)sw.expand();
 await sw.idle();return true;
};
sw.scope=()=>{const v=[...document.querySelectorAll('main section, main [role=region], section')].filter(s=>vis(s)&&s.querySelector('h1'));return v[0]||document.body};
sw.controls=()=>{const out=[];const seen={};for(const e of sw.scope().querySelectorAll('select,input,textarea,button,summary')){if(!vis(e)||e.disabled||e.closest('nav')||e.hasAttribute('aria-expanded')||e.tagName==='SUMMARY')continue;
 const t=e.tagName==='INPUT'?(e.type||'text'):e.tagName.toLowerCase();if(['hidden','file','submit','image'].includes(t))continue;
 const l=label(e);const k=t+'|'+(e.id||l);seen[k]=(seen[k]||0)+1;out.push({key:k+'#'+seen[k],type:t,label:l,id:e.id,labelled:!!(e.getAttribute('aria-label')||(e.labels&&e.labels.length)||e.title||(t==='button'||t==='summary')&&e.innerText.trim())})}return out};
sw.expand=()=>{let n=0;for(const e of sw.scope().querySelectorAll('[aria-expanded=false],details:not([open])>summary')){if(vis(e)&&!e.disabled&&!e.closest('nav')&&!navigationDenied(e,'disclosure')){e.click();n++}}return n};
sw.find=key=>sw.controls().map((c,i)=>[c,i]).find(([c])=>c.key===key);
sw.el=key=>{const r=sw.find(key);if(!r)return null;let n=-1;for(const e of sw.scope().querySelectorAll('select,input,textarea,button,summary')){if(!vis(e)||e.disabled||e.closest('nav')||e.hasAttribute('aria-expanded')||e.tagName==='SUMMARY')continue;const t=e.tagName==='INPUT'?(e.type||'text'):e.tagName.toLowerCase();if(['hidden','file','submit','image'].includes(t))continue;n++;if(n===r[1])return e}return null};
sw.msgs=()=>[...document.querySelectorAll('[role=status],[role=alert],[aria-live],.error,.invalid,[aria-invalid=true]')].filter(vis).map(e=>(e.innerText||e.getAttribute('aria-label')||'invalid:'+label(e)).trim()).filter(Boolean).map(s=>s.slice(0,200));
sw.state=w=>({msgs:sw.msgs(),watch:w.map(s=>{const e=document.querySelector(s);return e?(e.value||e.innerText||'').slice(0,400):null}),n:sw.controls().length,e:sw.errors.length,h:sw.http.length});
sw.idle=async()=>{await new Promise(r=>setTimeout(r,250));const t=Date.now();while(sw.inflight>0&&Date.now()-t<8000)await new Promise(r=>setTimeout(r,100));await new Promise(r=>setTimeout(r,150))};
sw.delta=(a,b)=>({new_msgs:b.msgs.filter(m=>!a.msgs.includes(m)),errors:sw.errors.slice(a.e),http:sw.http.slice(a.h),watch_changed:a.watch.map((v,i)=>v!==b.watch[i]),controls:b.n-a.n});
sw.set=(e,v)=>{const p=Object.getPrototypeOf(e);const d=Object.getOwnPropertyDescriptor(p,'value');d&&d.set?d.set.call(e,v):e.value=v;e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}))};
sw.act=async(key,w,maxOpt)=>{const e=sw.el(key);if(!e)return [{key,skipped:'gone'}];const c=sw.find(key)[0];const res=[];
 const step=async(what,fn)=>{const a=sw.state(w);try{await fn()}catch(x){sw.errors.push('action threw: '+x.message)}await sw.idle();const b=sw.state(w);res.push({key,label:c.label,type:c.type,action:what,...sw.delta(a,b)})};
 if(c.type==='select'){const orig=e.value;for(const o of [...e.options].slice(0,maxOpt)){if(o.disabled)continue;await step('select '+(o.text||o.value).slice(0,60),()=>sw.set(e,o.value))}const e2=sw.el(key);if(e2&&e2.value!==orig)sw.set(e2,orig);await sw.idle()}
 else if(c.type==='checkbox'){await step('toggle',()=>e.click());const e2=sw.el(key);if(e2)await step('toggle back',()=>e2.click())}
 else if(c.type==='radio'){const prev=e.name&&[...document.querySelectorAll('input[type=radio]')].find(r=>r.name===e.name&&r.checked);await step('choose',()=>e.click());if(prev&&prev!==e){prev.click();await sw.idle()}}
 else if(['text','search','url','email','number','textarea','tel'].includes(c.type)){const orig=e.value;
  await step('empty',()=>sw.set(e,''));const e2=sw.el(key);if(e2)await step('invalid',()=>sw.set(e2,c.type==='number'?'-1':'../../etc/passwd'));
  const e3=sw.el(key);if(e3){sw.set(e3,orig);await sw.idle()}}
 else if(c.type==='summary'){await step('open',()=>e.click())}
 else if(c.type==='button'){if(denied(e))return [{key,label:c.label,type:c.type,skipped:'denied'}];await step('click',()=>e.click())}
 else return [{key,label:c.label,type:c.type,skipped:'unhandled type'}];
 return res};return 'ok'})()"""


def ab(session, *args, timeout=90):
    p = subprocess.run([AB, '--session', session, *args], capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        raise RuntimeError(f'agent-browser {args[0]} failed: {(p.stderr or p.stdout).strip()[-300:]}')
    return p.stdout


def js(session, code, timeout=90):
    out = ab(session, 'eval', code, timeout=timeout).strip()
    try:
        return json.loads(out)
    except ValueError:
        return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('url')
    ap.add_argument('--session', default=f'sweep-{os.getpid()}')
    ap.add_argument('--tabs', default='nav button', help='CSS for top-level tab buttons (default: nav button)')
    ap.add_argument('--only', action='append', default=[], help='sweep only tabs whose label matches (repeat)')
    ap.add_argument('--deny', default=DENY, help='skip buttons matching this regex by label or visible text')
    ap.add_argument('--block', action='append', default=[], help='URL glob aborted in the browser (repeat)')
    ap.add_argument('--fake', action='append', default=[], help='GLOB=JSON answered in the browser (repeat)')
    ap.add_argument('--watch', action='append', default=[], help='CSS whose text/value changes are recorded')
    ap.add_argument('--max-options', type=int, default=8)
    ap.add_argument('--out', default='web-sweep.json')
    ap.add_argument('--triage', action='store_true', help='ask the local model to group the anomalies')
    ap.add_argument('--keep-open', action='store_true')
    a = ap.parse_args()
    started = time.monotonic()
    # The first call of a session starts its daemon, which inherits the caller's stdout/stderr; captured pipes would
    # never see EOF, so that call gets /dev/null and later calls talk to the running daemon.
    subprocess.run([AB, '--session', a.session, 'open', a.url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   timeout=60, check=False)
    for glob in a.block:
        ab(a.session, 'network', 'route', glob, '--abort')
    for item in a.fake:
        glob, _, body = item.partition('=')
        ab(a.session, 'network', 'route', glob, '--body', body)
    js(a.session, HOOKS)
    js(a.session, f"window.__sw.deny=new RegExp({json.dumps(a.deny)},'i');true")
    tabs = js(a.session, f"[...document.querySelectorAll({json.dumps(a.tabs)})].map(b=>b.innerText.trim()).filter(Boolean)")
    tabs = [t for t in tabs if not a.only or any(o.lower() in t.lower() for o in a.only)]
    records, inventory = [], {}
    for tab in tabs:
        tab_args = f"{json.dumps(a.tabs)},{json.dumps(tab)}"
        opened = js(a.session, f"window.__sw.openTab({tab_args},false)")
        done, inventory[tab] = set(), []
        for _ in range(6 if opened else 0):  # controls revealed by earlier actions join later passes
            js(a.session, "(async()=>{window.__sw.expand();await window.__sw.idle();return 1})()")
            todo = [c for c in js(a.session, 'window.__sw.controls()') if c['key'] not in done]
            if not todo:
                break
            for c in todo:
                done.add(c['key'])
                inventory[tab].append(c)
                code = f"window.__sw.act({json.dumps(c['key'])},{json.dumps(a.watch)},{a.max_options})"
                try:
                    got = js(a.session, code, timeout=120)
                except (RuntimeError, subprocess.TimeoutExpired) as error:
                    got = [{'key': c['key'], 'label': c['label'], 'type': c['type'], 'action': 'sweep', 'errors': [str(error)]}]
                for r in got if isinstance(got, list) else []:
                    r['tab'] = tab
                    records.append(r)
                # an action may switch views or collapse sections: reopen the tab and its disclosures
                js(a.session, f"window.__sw.openTab({tab_args},true)")
        skips = js(a.session, '[...window.__sw.navigationSkips.values()]')
        records.extend(dict(skip, tab=tab) for skip in skips)
        js(a.session, 'window.__sw.navigationSkips.clear();true')
    env = re.compile(os.environ.get('WEB_SWEEP_ENV_ERRORS', r'Clipboard|clipboard|permission denied|NotAllowedError'))
    for r in records:  # headless-browser permission limits are environment, not app defects
        r['env_errors'] = [e for e in r.get('errors', []) if env.search(e)]
        r['errors'] = [e for e in r.get('errors', []) if not env.search(e)]
    import fnmatch
    blocked = lambda h: h.get('status') == 0 and any(fnmatch.fnmatch(h['url'], '*' + g.lstrip('*')) or
                                                      fnmatch.fnmatch(a.url.rstrip('/') + h['url'], g) for g in a.block)
    for r in records:  # requests this sweep aborted on purpose are not app failures
        r['blocked'] = [h for h in r.get('http', []) if blocked(h)]
        r['http'] = [h for h in r.get('http', []) if not blocked(h)]
    anomalies = [r for r in records if r.get('errors') or any(h.get('status', 0) >= 500 or h.get('status') == 0
                                                             for h in r.get('http', []))]
    validation = [r for r in records if r.get('http') and r not in anomalies]
    silent = [r for r in validation if not r.get('new_msgs')]  # rejected, but the user was told nothing
    unlabelled = [(t, c['key']) for t, cs in inventory.items() for c in cs if not c.get('labelled')]
    report = dict(url=a.url, seconds=round(time.monotonic() - started, 1), tabs=tabs,
                  controls={t: len(cs) for t, cs in inventory.items()}, actions=len(records),
                  skipped=[r for r in records if r.get('skipped')], anomalies=anomalies,
                  rejected_requests=validation, silent_rejections=silent, unlabelled=unlabelled, records=records)
    with open(a.out, 'w') as fh:
        json.dump(report, fh, indent=1)
    print(f"sweep {a.url}: {len(tabs)} tabs, {sum(report['controls'].values())} controls, {len(records)} actions, "
          f"{report['seconds']} s -> {a.out}")
    print('controls per tab: ' + ', '.join(f'{t}={n}' for t, n in report['controls'].items()))
    print(f"anomalies (JS errors, 5xx, network failures): {len(anomalies)}; rejected requests (4xx): "
          f"{len(validation)} ({len(silent)} with no visible message); blocked by sweep: "
          f"{sum(len(r['blocked']) for r in records)}; denied buttons: {sum(1 for r in records if r.get('skipped') == 'denied')}; "
          f"unlabelled controls: {len(unlabelled)}")
    for r in anomalies[:15]:
        err = (r.get('errors') or [''])[0] or next((f"HTTP {h['status']} {h['url']} {h['body']}" for h in r['http']), '')
        print(f"  ! [{r['tab']}] {r.get('label') or r['key']} · {r.get('action')}: {err[:160]}")
    for r in validation[:10]:
        h = r['http'][0]
        print(f"  {'?!' if r in silent else '? '} [{r['tab']}] {r.get('label') or r['key']} · {r.get('action')}: "
              f"HTTP {h['status']} {h['body'][:110]}{'  (no visible message)' if r in silent else ''}")
    if a.triage and (anomalies or validation):
        brief = a.out.replace('.json', '') + '-anomalies.json'
        with open(brief, 'w') as fh:
            json.dump(dict(anomalies=anomalies, rejected_requests=validation, unlabelled=unlabelled), fh, indent=1)
        subprocess.run([os.path.join(HERE, 'ask-local.sh'),
                        'These are results of an automated UI option sweep. Group the anomalies and rejected '
                        'requests into distinct defects. For each defect give: tab, control and action, the exact '
                        'error text, and whether it looks like a real bug or expected input validation. Max 12 '
                        'bullets, cite records by tab and label.', brief], check=False)
    if not a.keep_open:
        subprocess.run([AB, '--session', a.session, 'close'], capture_output=True)
    return 1 if anomalies else 0


if __name__ == '__main__':
    sys.exit(main())
