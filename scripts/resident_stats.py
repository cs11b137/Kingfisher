"""Statistics for one continuous cres-fast measurement. Never echo arbitrary journal fields."""
from collections import Counter,defaultdict
import json
import math

SOURCES=('api.ipify.org','checkip.amazonaws.com')
ROUTES=('primary','backup')
RESULTS=('ok','timeout','cancelled','probe-error','unexpected-ip','http-error','internal')
CAUSES=RESULTS+('start','return-primary','shutdown','expired','stale-stream','TimeoutError')

def report(lines):
    groups=defaultdict(Counter)
    latencies=defaultdict(list)
    counts=Counter()
    close=Counter()
    first=last=previous=None
    gap=0
    invalid=0
    for line in lines:
        if not line.startswith('{'):continue
        try:
            data=json.loads(line)
            if type(data)!=dict:raise ValueError
            if data.get('event')=='close':
                reason=data.get('cause')
                close[reason if reason in CAUSES else 'other']+=1
                continue
            if data.get('event')!='probe':continue
            r,h,result=(data[k] for k in ('route','source','result'))
            kind=data['kind']
            attempts=data.get('attempts',1)
            if (r not in ROUTES or h not in SOURCES or kind not in ('batch','periodic')
                    or result not in RESULTS or type(attempts)!=int or attempts not in (1,2)):
                raise ValueError
            stamp=float(data['mono'])
            ms=float(data['elapsed_ms'])
            if not (0<=stamp<1e12 and 0<=ms<1e9):raise ValueError
        except (KeyError,ValueError,TypeError,OverflowError,RecursionError):
            invalid+=1
            continue
        if first is None:first=stamp
        last=stamp
        if kind=='periodic':
            if previous is not None:gap=max(gap,stamp-previous)
            previous=stamp
        key='/'.join([r,h,kind])
        for c in (counts,groups[key]):
            c['samples']+=1
            c[result]+=1
            if attempts==2:
                c['retried']+=1
                if result=='ok':c['recovered']+=1
        if result=='ok':latencies[key].append(ms)
    if first is None:raise ValueError('no samples')
    sources={}
    for k,c in sorted(groups.items()):
        a=sorted(latencies[k])
        sources[k]=dict(c)
        if a:
            sources[k].update(p95_ms=a[math.ceil(len(a)*.95)-1],p99_ms=a[math.ceil(len(a)*.99)-1],max_ms=a[-1])
    return dict(status='observed',span_s=round(last-first,3),max_periodic_gap_s=round(gap,3),
                invalid=invalid,counts=dict(counts),closes=dict(close),groups=sources)
