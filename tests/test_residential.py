"""Fresh-host behavior with synthetic input and isolated service doubles."""
import contextlib
import json
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import patch,Mock
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import assemble, deployment, kingfisher, residential as r, resident_bundle, resident_host as host

class Resident(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.tmp=Path(temp.name).resolve()
        cls.params=dict(r.example(),HOME_PORT='15443',PRIMARY_PORT='22443',BACKUP_PORT='32443',SSH_PORT='2222')
        cls.files,cls.pub=r.generate(cls.params,assemble.example()['SSH_HOST_KEY'],demo=True)

    def test_public_boundary(self):
        self.assertEqual(set(self.pub),r.PUBLIC)
        self.assertFalse(set(self.pub)&{'PRIMARY_UUID','PRIMARY_PUBLIC','HOME_SHORT','HOME_PRIVATE','BACKUP_PASS'})
        with self.assertRaises(ValueError):r.validate(self.pub,public=True)
        for changes in ({'HOME_PORT':'19085'},{'HOME_PORT':'2222'},{'VPS_IP':self.pub['HOME_IP']},
                        {'SSH_HOST_KEY':'bad'},{'HOME_DIGEST':'bad'},{'BACKUP_PASS':'some'}):
            with self.assertRaises(ValueError):r.validate(dict(self.pub,**changes),public=True,demo=True)
        for changes in ({'PRIMARY_PORT':'32443'},{'CLIENT_IP':'0.0.0.0/0'},{'PRIMARY_SNI':'x\ny'},
                        {'VPS_NET':'198.51.100.0/24'},{'HOME_PORT':'19089'}):
            with self.assertRaises(ValueError):r.validate(dict(self.params,**changes),demo=True)

    def test_upstream_port_range(self):
        params=dict(self.params,PRIMARY_PORT='443',BACKUP_PORT='80')
        files,_=r.generate(params,self.pub['SSH_HOST_KEY'],demo=True)
        a,b=json.loads(files[r.R+'probes.json'])['outbounds']
        self.assertEqual(a['settings']['vnext'][0]['port'],443)
        self.assertEqual(b['settings']['servers'][0]['port'],80)
        for key,value in [('HOME_PORT','443'),('PRIMARY_PORT','0'),('BACKUP_PORT','65536')]:
            with self.assertRaises(ValueError):r.validate(dict(params,**{key:value}),demo=True)

    def test_server_layout(self):
        f=self.files
        self.assertEqual({k for k in f if k.startswith(r.U)},{r.U+n for n in r.UNITS})
        for u in r.UNITS:
            self.assertIn('WantedBy=multi-user.target',f[r.U+u])
            self.assertNotIn('%d/',f[r.U+u])
        for name in ('xray','probes'):
            self.assertIn('${CREDENTIALS_DIRECTORY}',f[r.U+'cres-'+name+'.service'])
        self.assertIn('User=cres-probe',f[r.U+'cres-probes.service'])
        self.assertIn('ip saddr '+self.params['CLIENT_IP']+' tcp dport @valid',f[r.R+'guard.nft'])
        self.assertIn('22443, 32443',f[r.R+'filter.nft'])
        self.assertIn('15443 timeout',f[r.R+'monitor'])
        self.assertNotIn('flush ruleset',''.join(f.values()))
        front=json.loads(f[r.R+'front.json'])
        i,=front['inbounds']
        self.assertEqual(i['settings']['clients'],[])
        self.assertEqual(assemble.public(i['streamSettings']['realitySettings']['privateKey']),self.pub['HOME_PUBLIC'])
        self.assertEqual([o['protocol'] for o in front['outbounds']],['socks','blackhole'])
        self.assertFalse(any(x['settings']['udp'] for x in json.loads(f[r.R+'probes.json'])['inbounds']))
        self.assertNotIn('TaskGroup',f[r.FAST])

    def test_client_only(self):
        root=self.tmp/'home'
        spec=assemble.assemble(self.pub,root,demo=True,home=True)
        self.assertEqual(kingfisher.package(root/'client')[1],spec)
        self.assertEqual(set(spec['routes']),{'residential'})
        self.assertEqual([x.name for x in (root/'private').iterdir()],['Kingfisher-Admin'])
        deployment.audit(root/'client',{**self.params,**self.pub})
        with ZipFile(root/'client/Kingfisher-Share.zip') as z:
            self.assertNotIn('Kingfisher/bundle/template-vps.json',z.namelist())
            for name in ('Start.ps1','Start.command','bundle/gateway.sh','bundle/enroll.py',
                         'bundle/session.sh','bundle/verify.sh','bundle/compose.yaml','AGENT-DEPLOY.md','先读我.txt'):
                body=z.read('Kingfisher/'+name).decode()
                for marker in ('vps)','Kingfisher-Direct-Admin','@DIRECT_PORT@'):self.assertNotIn(marker,body)
                if name.endswith(('.command','.sh')):sp.run(['bash','-n'],input=body,text=True,check=True)
            node=json.loads(z.read('Kingfisher/bundle/template.json'))['outbounds'][0]
            self.assertEqual(node['server_port'],15443)
            self.assertEqual(node['tls']['reality']['public_key'],self.pub['HOME_PUBLIC'])
        out=sp.run([sys.executable,'-IB',ROOT/'scripts/kingfisher.py','deploy','--route','vps','--client',
                    root/'client','--directory',self.tmp/'never'],capture_output=True)
        self.assertEqual(json.loads(out.stdout)['error'],'ROUTE_UNAVAILABLE')
        self.assertFalse((self.tmp/'never').exists())

    def test_server_archive_relocated(self):
        archive=self.tmp/'新机 空格.pyz'
        resident_bundle.export(archive)
        with ZipFile(archive) as z:
            self.assertEqual(set(z.namelist()),{'__main__.py','render.py','residential.py','resident_test.py','resident_stats.py'}|
                             {'templates/'+f+'.tmpl' for f in r.FILES})
        for action in ('example','selftest'):
            data=json.loads(sp.check_output([sys.executable,'-IB',archive,action],cwd=self.tmp))
            if action=='example':self.assertEqual(data,r.example())
            else:self.assertEqual(data['states'],['blocked','primary','blocked','backup','primary','blocked','primary'])
        with self.assertRaises(FileExistsError):resident_bundle.export(archive)

    def test_activation_order(self):
        commands=[]
        def command(*args,**kw):
            commands.append(args)
            return 'enabled'
        with patch.object(host,'run',command),patch.object(host,'check_upstreams',lambda p:commands.append(('probes',))), \
             patch.object(host,'verify',lambda p:commands.append(('verified',))),patch.object(host,'route',return_value='primary'), \
             patch.object(host.time,'sleep'):
            host.activate(self.params)
        self.assertEqual(commands[:6],[('systemctl','start',*r.UNITS[:4]),('probes',),
              ('systemctl','start',*r.UNITS[4:6]),('systemctl','start',r.UNITS[-1]),
              ('verified',),('systemctl','enable',*r.UNITS)])

    def test_activation_failure_stops_before_filter(self):
        cmds=[]
        def command(*args,**kw):
            cmds.append(args)
            if args[:2]==('systemctl','show'):return 'inactive'
            return 'exists'
        state=self.tmp/'mock-state'
        with contextlib.ExitStack() as stack:
            for key,value in dict(STATE=state,preflight=lambda _: 'tables',binary=lambda _: b'fake',
                    local_pin=lambda:self.pub['SSH_HOST_KEY'],stage=Mock(),run=command,
                    activate=Mock(side_effect=host.Stop('PROBE_FAILED'))).items():
                stack.enter_context(patch.object(host,key,value))
            stack.enter_context(patch.object(r,'generate',return_value=(self.files,self.pub)))
            with self.assertRaisesRegex(host.Stop,'PROBE_FAILED'):host.install(self.params,None)
        self.assertFalse((state/'public.json').exists())
        self.assertEqual([c[-1] for c in cmds if c[:2]==('systemctl','stop')],list(reversed(r.UNITS)))
        self.assertEqual(set(c[-1] for c in cmds if c[:2]==('nft','delete')),set(host.TABLES))

    def test_preflight_guards(self):
        with contextlib.ExitStack() as stack:
            for obj,name,result in ((host.platform,'machine','x86_64'),(host.platform,'freedesktop_os_release',dict(ID='ubuntu')),
                                    (host.shutil,'which','found'),(host,'network',True)):
                stack.enter_context(patch.object(obj,name,return_value=result))
            stack.enter_context(patch.object(host,'PIN',Path(__file__)))
            stack.enter_context(patch.object(host,'STATE',self.tmp))
            stack.enter_context(patch.object(host,'run',return_value='systemd 249'))
            with self.assertRaisesRegex(host.Stop,'EXISTING_INSTALL'):host.preflight(self.params)
            host.network.return_value=False
            with self.assertRaisesRegex(host.Stop,'NETWORK_MISMATCH'):host.preflight(self.params)

    def test_reject_wrong_binary_and_wrong_exit(self):
        f=self.tmp/'unverified.zip'
        f.write_bytes(b'not a trusted download')
        with self.assertRaisesRegex(host.Stop,'SHA256'):host.binary(f)
        with patch.object(host,'run',return_value='192.0.2.11 200'):
            with self.assertRaisesRegex(host.Stop,'UPSTREAM'):host.check_upstreams(self.params)

if __name__=='__main__':unittest.main()
