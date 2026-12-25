import sys,re,datetime
from decimal import Decimal as D
class E(Exception): pass
def load(p):
    tx=[];errs=[];cur=None
    for n,l in enumerate(open(p,encoding='utf-8').read().split('\n'),1):
        if not l.strip() or l.strip()[0]==';': continue
        if l[0] in ' \t':
            m=re.match(r'^(.*?)(?:(?: {2,}|\t)\s*(.*))?$',l.strip()); acc,am=m[1],m[2]
            if cur is None: errs.append((n,'posting before any transaction'));continue
            if am is not None: am=re.split(r'(?:^|\s);',am)[0].strip() or None
            v=None
            if am is not None:
                if not re.fullmatch(r'-?(\d+|\d{1,3}(,\d{3})+)(\.\d{1,2})?',am): errs.append((n,'bad amount'));cur['bad']=1
                else: v=D(am.replace(',',''))
            cur['p'].append([acc,v])
        else:
            m=re.match(r'^(\d{4}-\d{2}-\d{2})(?:\s+(.*))?$',l.rstrip());cur={'n':n,'p':[],'bad':0,'d':'','t':''};tx.append(cur)
            try: datetime.date.fromisoformat(m[1]);cur['d'],cur['t']=m[1],m[2] or ''
            except Exception: errs.append((n,'invalid date'));cur['bad']=1
    for t in tx:
        if len(t['p'])<2: errs.append((t['n'],'fewer than two postings'));continue
        if t['bad']: continue
        miss=[p for p in t['p'] if p[1] is None];s=sum((p[1] for p in t['p'] if p[1] is not None),D(0))
        if len(miss)>1: errs.append((t['n'],'two missing amounts'))
        elif miss: miss[0][1]=-s
        elif s: errs.append((t['n'],'does not balance'))
    if errs: raise E('error: line %d: %s'%min(errs))
    return sorted(tx,key=lambda t:t['d'])
def f(v): v=v.quantize(D('0.01'));return '%.2f'%(v if v else D(0)) if 0 else format(v if v else D('0.00'),'.2f')
def under(a,p): return p is None or a==p or a.startswith(p+':')
def main(a):
    if len(a)<2: return usage()
    c,r=a[1],a[2:]
    if c=='balance':
        tree='--tree' in r;r=[x for x in r if x!='--tree']
        if len(r)>1: return usage()
        pre=r[0] if r else None;b={}
        for t in load(a[0]):
            for x,v in t['p']:
                if under(x,pre): b[x]=b.get(x,D(0))+v
        if not tree:
            for x in sorted(b):
                if b[x]: print(x,f(b[x]))
        else:
            tot={}
            live=set()
            for x,v in b.items():
                s=x.split(':')
                for i in range(1,len(s)+1):
                    k=tuple(s[:i]);tot[k]=tot.get(k,D(0))+v
                    if v: live.add(k)
            for k in sorted(tot):
                if k in live and (pre is None or under(':'.join(k),pre)): print('  '*(len(k)-1)+k[-1],f(tot[k]))
    elif c=='register':
        fr=to=None;o=[];i=0
        while i<len(r):
            if r[i] in('--from','--to'):
                if i+1>=len(r): return usage()
                if r[i]=='--from': fr=r[i+1]
                else: to=r[i+1]
                i+=2
            else: o.append(r[i]);i+=1
        if len(o)!=1: return usage()
        run=D(0)
        for t in load(a[0]):
            for x,v in t['p']:
                if x==o[0]:
                    run+=v
                    if (not fr or t['d']>=fr) and (not to or t['d']<=to): print(t['d'],t['t'],f(v),f(run))
    elif c=='months':
        if len(r)!=1: return usage()
        m={}
        for t in load(a[0]):
            for x,v in t['p']:
                if under(x,r[0]): m[t['d'][:7]]=m.get(t['d'][:7],D(0))+v
        if m:
            y,k=map(int,min(m).split('-'))
            while '%04d-%02d'%(y,k)<=max(m):
                s='%04d-%02d'%(y,k);print(s,f(m.get(s,D(0))));k+=1
                if k>12:y,k=y+1,1
    else: return usage()
    return 0
def usage(): print('usage: ledger.py FILE balance|register|months',file=sys.stderr);return 1
if __name__=='__main__':
    try: sys.exit(main(sys.argv[1:]))
    except E as e: print(e,file=sys.stderr);sys.exit(2)
