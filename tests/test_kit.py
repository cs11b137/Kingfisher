"""Run offline. No Docker, SSH, DNS, real nftables or public endpoints."""
import asyncio
import contextlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import render

P = render.example()
F = render.render(P)
R = 'etc/claude-egress/'
D = 'etc/gc-direct/'
U = 'etc/systemd/system/'

def config(name):
    return json.loads(F[name])

class Templates(unittest.TestCase):
    def test_private_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'tree'
            render.stage(F, out)
            self.assertEqual((out/render.LINK).resolve(), (out/R/'front.json').resolve())
            for name in F:
                self.assertEqual((out/name).stat().st_mode & 0o777, 0o700 if name in render.EXEC else 0o600)
            with self.assertRaises(FileExistsError):
                render.stage(F, out)

    def test_reject_unsafe_values(self):
        for k,v in [('INTERFACE',"eth0' || true"),('VPS_IP','10.1.2.3'),('DIRECT_UID','0'),
                    ('GATE_PASS','x\nproxy=none'),('HOME_IP',P['VPS_IP']),
                    ('HOME_PRIVATE', P['BASE_PRIVATE']),('SUB_TOKEN','a')]:
            with self.subTest(k=k), self.assertRaises(ValueError):
                render.render({**P,k:v})
        with self.assertRaises(ValueError):
            render.render({})

    def test_no_production_values(self):
        for path in (render.ROOT/'templates').rglob('*.tmpl'):
            text = path.read_text()
            self.assertNotRegex(text,r'[A-Za-z0-9_+-]{30,}|[0-9a-f]{16,}|[0-9a-f]{8}-[0-9a-f]{4}-|BEGIN .*KEY')
            self.assertNotRegex(text,r'/Users/(?!\[)')
            for addr in re.findall(r'(?:\d+\.){3}\d+',text):
                self.assertIn(addr, '0.0.0.0 1.1.1.1 10.0.0.0 100.64.0.0 127.0.0.0 127.0.0.1 '
                              '127.0.0.53 169.254.0.0 172.16.0.0 192.168.0.0 198.18.0.1 '
                              '223.5.5.5 224.0.0.0 240.0.0.0'.split())

    def test_entrypoints(self):
        for name in [R+'monitor','usr/local/lib/cres-fast.py']:
            compile(F[name],name,'exec')
        for name in [D+'check','etc/vps-clash/reload']:
            subprocess.run(['/bin/bash','-n'],input=F[name],text=True,check=True)
        self.assertEqual(len(F),39)
        for name,text in F.items():
            if not name.startswith(U): continue
            for key in ('Requires','Wants','After','Before'):
                for row in re.findall('^'+key+'=(.+)',text,re.M):
                    for unit in row.split():
                        if unit.startswith(('cres-', 'gc-direct', 'vps-clash')):
                            self.assertIn(U+unit,F)
            for src in re.findall(r'^LoadCredential=[^:]+:/(.+)',text,re.M):
                if not src.startswith('etc/letsencrypt/'):
                    self.assertIn(src,set(F)|{render.LINK})
        for unit in ('cres-hy','cres-xray'):
            self.assertIn('Requires=cres-guard.service',F[U+unit+'.service.d/guard.conf'])
        self.assertIn('Requires=cres-admin-guard.service',F[U+'cres-xray.service.d/admin-guard.conf'])

    def test_api_and_egress(self):
        home,direct=[config(f+'front.json') for f in (R,D)]
        for d,port,tag,api,guard in [(home,9443,'gc-front',19089,R+'admin.nft'),
                                    (direct,9444,'gc-direct',19090,D+'guard.nft')]:
            self.assertEqual(d['api'],dict(tag='gc-api',listen=f'127.0.0.1:{api}',services=['HandlerService']))
            i=d['inbounds'][0]
            self.assertEqual((i['port'],i['tag'],i['listen']),(port,tag,P['VPS_IP']))
            self.assertIn(f'tcp dport {api} meta skuid != 0 reject', F[guard])
            self.assertIn(f'tcp dport {api} drop', F[guard])
        self.assertEqual([o['protocol'] for o in home['outbounds']],['socks','blackhole'])
        self.assertEqual(direct['inbounds'][0]['settings']['clients'],[])
        self.assertEqual(direct['outbounds'][0]['sendThrough'],P['VPS_IP'])
        self.assertIn(P['HOME_IP']+'/32',direct['routing']['rules'][0]['ip'])
        self.assertIn(P['HOME_IP'],F[D+'guard.nft'])
        self.assertIn('timeout 45s', F[D+'guard.nft'])
        self.assertIn('timeout 8s', F[R+'guard.nft'])

    def test_probe_and_relay_credentials(self):
        front=config(R+'front.json')
        gate=front['outbounds'][0]['settings']['servers'][0]
        self.assertEqual(gate['port'],19085)
        probes=config(R+'probes.json')
        for name,i,out in zip(('primary','backup'),probes['inbounds'],probes['outbounds']):
            self.assertEqual(i['settings']['accounts'],gate['users'])
            a=gate['users'][0]
            self.assertIn(a['user']+':'+a['pass'],F[R+'probe-'+name])
            self.assertIn('127.0.0.1:'+str(i['port']),F[R+'probe-'+name])
            self.assertEqual(next(iter(out['settings'].values()))[0]['address'],P['HOME_IP'])
        hy=config(R+'hy.yaml')['outbounds'][0]['socks5']
        acct=front['inbounds'][1]['settings']['accounts'][0]
        self.assertEqual((acct['user'],acct['pass']),(hy['username'],hy['password']))

    def test_profile_matches_server(self):
        nodes=config('var/lib/vps-clash/profile.yaml')['proxies']
        self.assertEqual([n['port'] for n in nodes],[443,443,9443,9443])
        for i,folder,filename in [(0,'etc/vps-clash/','xray.json'),(2,R,'front.json')]:
            inbound=config(folder+filename)['inbounds'][0]
            self.assertEqual(nodes[i]['uuid'],inbound['settings']['clients'][0]['id'])
            self.assertEqual(nodes[i]['reality-opts']['short-id'],inbound['streamSettings']['realitySettings']['shortIds'][0])
            self.assertEqual(nodes[i+1]['password'],config(folder+'hy.yaml')['auth']['password'])
        self.assertIn('/sub/'+P['SUB_TOKEN']+'.yaml', F['etc/nginx/conf.d/vps-clash.conf'])
        self.assertIn(P['SUB_TOKEN'], F['etc/vps-clash/url'])

    def test_direct_decisions_with_mock_commands(self):
        # Run the real loop once. The shell has no filesystem executable search path.
        stubs = """
ip(){ echo "via dev test0 proto static src 192.0.2.7 metric 1"; }
grep(){ while read -r line; do [[ "$line" == *"dev test0 "*"src 192.0.2.7 "* ]] && return 0; done; return 1; }
curl(){ case "$*" in *ipify*) value=$A;; *) value=$B;; esac; [[ $value != timeout ]] || return 28; echo "$value"; }
nft(){ if [[ "$1" == -f ]];then while read -r row;do echo "$row";done;else echo "$*";fi; }
sleep(){ exit 0; }
"""
        good=P['VPS_IP']
        for a,b,ok in [(good,good,True),('timeout',good,True),(good,'timeout',True),
                       ('timeout','timeout',False),('wrong',good,False),(good,'wrong',False)]:
            res=subprocess.run(['/bin/bash','--noprofile','--norc'],input=stubs+F[D+'check'],
                               env={'PATH':'/nonexistent','A':a,'B':b},text=True,
                               capture_output=True,check=True,timeout=2)
            self.assertIn('flush set',res.stdout)
            self.assertEqual('add element' in res.stdout,ok)

class Relay(unittest.IsolatedAsyncioTestCase):
    async def test_recovery_and_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, CREDENTIALS_DIRECTORY=tmp):
            ns={'__name__':'test_gate'}
            exec(F['usr/local/lib/cres-fast.py'],ns)
            ns['RUN']=Path(tmp)
            gate=ns['Gate']()
            routes=[]
            async def query(route,host,*args):
                i=len(routes)
                if i==3 or i==10: return 'unexpected-ip' if host==ns['HOSTS'][0] else 'ok'
                return 'timeout' if 4<=i<=6 and route=='primary' else 'ok'
            gate.query=query
            class Done(Exception): pass
            async def tick(_):
                routes.append(gate.route)
                if len(routes)==11: raise Done
            with patch.object(asyncio,'sleep',tick), contextlib.redirect_stdout(io.StringIO()), self.assertRaises(Done):
                await gate.periodic()
            self.assertEqual(routes,[None,None,'primary',None,None,None,'backup','backup','backup','primary',None])
            self.assertFalse((Path(tmp)/'valid').exists())

if __name__=='__main__':
    unittest.main()
