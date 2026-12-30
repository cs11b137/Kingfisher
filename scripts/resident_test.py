"""No-network exercise of the installed scheduler and its connection cut-off."""
import asyncio
import contextlib
import io
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

import residential as home

class Complete(Exception): pass

def selftest():
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,CREDENTIALS_DIRECTORY=tmp):
        ns={'__name__':'isolated_gate'}
        code=home.read_template(home.FAST).replace('{{HOME_IP}}',home.example()['HOME_IP'])
        exec(compile(code,home.FAST,'exec'),ns)
        ns['RUN']=Path(tmp)
        with contextlib.redirect_stdout(io.StringIO()):
            return asyncio.run(exercise(ns))

async def exercise(ns):
    # Exercise the actual query wrapper without contacting the network.
    check=ns['Gate']()
    calls=[]
    async def attempt(r,h,limit,connect):
        calls.append((r,h,limit,connect))
        return ('connect-timeout' if len(calls)==1 else 'ok'),{}
    check.attempt=attempt
    result=await check.query('primary',ns['HOSTS'][0],0,'periodic',0)
    if (result!='ok' or len(calls)!=2 or calls[0][:2]!=calls[1][:2] or
            not 0<calls[1][2]<=calls[0][2]==3.5):raise ValueError('retry policy')
    gate=ns['Gate']()
    lease=ns['RUN']/'valid'
    observed=[]
    calls=[]
    cancelled=[]
    cut=[]
    class Writer:
        @property
        def transport(self):return self
        def abort(self):cut.append(len(observed))
    async def query(route,source,*args):
        i=len(observed)
        calls.append((i,route,source))
        if i==3 and source==ns['HOSTS'][0]:return 'unexpected-ip'
        if i==4 and route=='primary':
            try:await asyncio.Event().wait()
            finally:cancelled.append(source)
        if i in (5,6) and route=='primary':return 'timeout'
        if i in (10,11):return 'probe-error'
        return 'ok'
    class Loop:
        def __getattr__(self,k):return getattr(asyncio,k)
        async def sleep(self,delay):
            if gate.route:
                fields=lease.read_text().split()
                if fields[1]!=gate.route or int(fields[2])!=gate.gen:raise ValueError('lease mismatch')
            elif lease.exists():raise ValueError('stale lease')
            observed.append(gate.route)
            if len(observed) in (3,10):gate.live.add(Writer())
            if len(observed)==15:raise Complete
    ns['aio']=Loop()
    gate.query=query
    try:await asyncio.wait_for(gate.periodic(),6)
    except Complete:pass
    expected=[None,None,'primary',None,None,None,'backup','backup','backup','primary',None,None,None,None,'primary']
    if observed!=expected or cut!=[3,10] or sorted(cancelled)!=sorted(ns['HOSTS']):
        raise ValueError('relay regression')
    for i,r in enumerate(observed):
        if r and {src for n,k,src in calls if n==i and k==r}!=set(ns['HOSTS']):raise ValueError('missing sources')
    return dict(status='passed',mode='offline-simulation',states=[r or 'blocked' for i,r in enumerate(observed)
                if not i or observed[i-1]!=r],aborted=len(cut),slow_primary_cancelled=True,bounded_retry=True)
