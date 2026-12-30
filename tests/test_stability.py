"""No sockets, real curl requests, live credentials or host changes."""
import asyncio
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock,Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import residential as r, resident_host, resident_stats

class Timing(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.ns={'__name__':'isolated'}
        with patch.dict(os.environ,CREDENTIALS_DIRECTORY='/nonexistent'):
            exec(r.read_template(r.FAST).replace('{{HOME_IP}}','192.0.2.19'),self.ns)
        self.ns['metric']=Mock()
        self.gate=self.ns['Gate']()
        self.args=('primary','api.ipify.org',1,'periodic',0)

    async def test_same_source_and_shared_budget(self):
        self.ns['clock']=Mock(side_effect=[20,21.6,21.9])
        m=AsyncMock(side_effect=[('connect-timeout',{}),('ok',{})])
        self.gate.attempt=m
        self.assertEqual(await self.gate.query(*self.args),'ok')
        first,second=m.await_args_list
        self.assertEqual(first.args,(*self.args[:2],3.5,1.5))
        self.assertEqual(second.args[:2],self.args[:2])
        for value in second.args[2:]:self.assertAlmostEqual(value,1.9)
        self.assertEqual(self.ns['metric'].call_args.kwargs['attempts'],2)

    async def test_no_retry_after_rejection_or_unexpected_exit(self):
        for reason in ('ok','unexpected-ip','probe-error','http-error','timeout'):
            self.gate.attempt=AsyncMock(return_value=(reason,{}))
            self.assertEqual(await self.gate.query(*self.args),reason)
            self.assertEqual(self.gate.attempt.await_count,1)

    async def test_retry_never_loops_or_masks_wrong_exit(self):
        for result,expected in [('connect-timeout','timeout'),('unexpected-ip','unexpected-ip')]:
            self.gate.attempt=AsyncMock(side_effect=[('connect-timeout',{}),(result,{})])
            self.assertEqual(await self.gate.query(*self.args),expected)
            self.assertEqual(self.gate.attempt.await_count,2)

    async def test_no_retry_on_expiration_or_generation_change(self):
        for generation,delay in [(1,1.6),(0,3.2)]:
            self.gate.gen=generation
            self.ns['clock']=Mock(side_effect=[0,delay,delay])
            self.gate.attempt=AsyncMock(return_value=('connect-timeout',{}))
            self.assertEqual(await self.gate.query(*self.args),'timeout')
            self.assertEqual(self.gate.attempt.await_count,1)

    async def test_curl_classification(self):
        for code,data,result in [
          (28,b'\n000 0 0 0 0','connect-timeout'),(28,b'\n000 0 1 0 2','timeout'),
          (28,b'\n200 0 0 0 1','timeout'),(28,b'1\n000 0 0 0 1','timeout'),
          (28,b'','timeout'),(60,b'\n000 0 0 0 0','probe-error'),
          (0,b'192.0.2.18\n200 0 1 1 2','unexpected-ip'),
          (0,b'192.0.2.19\n302 0 1 1 2','http-error'),
          (0,b'192.0.2.19\n200 0 1 1 2','ok')]:
            proc=Mock(returncode=code,communicate=AsyncMock(return_value=(data,b'')))
            with patch.object(asyncio,'create_subprocess_exec',AsyncMock(return_value=proc)):
                value,_=await self.gate.attempt(*self.args[:2],3.5,1.5)
            self.assertEqual(result,value)

    async def test_cancellation_reaps_process(self):
        proc=Mock(returncode=None,communicate=AsyncMock(side_effect=asyncio.CancelledError),wait=AsyncMock())
        with patch.object(asyncio,'create_subprocess_exec',AsyncMock(return_value=proc)):
            with self.assertRaises(asyncio.CancelledError):await self.gate.query(*self.args)
        proc.kill.assert_called_once()
        proc.wait.assert_awaited_once()
        self.assertEqual(self.ns['metric'].call_args.kwargs['result'],'cancelled')

class Summary(unittest.TestCase):
    def test_report(self):
        p=dict(event='probe',route='primary',source='api.ipify.org',result='ok',kind='periodic',elapsed_ms=30,mono=1)
        records=[p,dict(p,attempts=2,mono=3,elapsed_ms=1800),
                 dict(p,result='timeout',attempts=2,mono=5,elapsed_ms=3500),
                 dict(event='close',cause='timeout'),dict(p,route='secret'),dict(p,elapsed_ms=-1)]
        out=resident_stats.report(map(json.dumps,records))
        self.assertEqual(out['counts'],dict(samples=3,ok=2,retried=2,recovered=1,timeout=1))
        self.assertEqual(out['closes'],{'timeout':1})
        self.assertEqual(out['invalid'],2)
        self.assertEqual(out['span_s'],4)
        self.assertEqual(out['groups']['primary/api.ipify.org/periodic']['p95_ms'],1800)
        self.assertNotIn('secret',json.dumps(out))
        with self.assertRaises(ValueError):resident_stats.report(['no data'])

    def test_measure_limits(self):
        for n in [0,59,86401,None]:
            with self.assertRaises(resident_host.Stop):resident_host.measure({},n,True)

if __name__=='__main__':unittest.main()
