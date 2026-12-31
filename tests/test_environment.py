"""P2 integration. Only temporary files and local executables, never a live engine."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import assemble
import deployment

class P2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch=tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.scratch.cleanup)
        cls.base=Path(cls.scratch.name).resolve()
        cls.p=dict(assemble.example(),HOME_PORT='11443',DIRECT_PORT='11444',
                   PRIMARY_PORT='32443',BACKUP_PORT='32444',SSH_PORT='51222')
        cls.root=cls.base/'output'
        cls.spec=assemble.assemble(cls.p,cls.root,demo=True)
        cls.user=cls.root/'client'
        cls.private=cls.root/'private'
        cls.server=cls.private/'server'
        with ZipFile(cls.user/'Kingfisher-Share.zip') as z:
            for name in (assemble.WORK/'manifest.txt').read_text().splitlines():
                assert bool(z.getinfo(name).external_attr >> 16 & 0o111)==(name in (assemble.WORK/'executables.txt').read_text().splitlines())
            z.extractall(cls.base)
        cls.kit=cls.base/'Kingfisher'

    def test_scope_and_public_packages(self):
        env=self.spec['environment']
        self.assertEqual(json.loads((self.kit/'GoldCage.json').read_text()),self.spec)
        self.assertEqual((self.kit/'bundle/compose.yaml').read_text().count(env),3)
        with ZipFile(self.user/'CageProjects-Windows.zip') as z:
            self.assertEqual(json.loads(z.read('CageProjects/GoldCage.json')),self.spec)
            self.assertNotIn('CageProjects/legacy_routes.json',z.namelist())
        with ZipFile(self.user/'kingfisher-deploy.zip') as z:
            data=z.read('kingfisher-deploy/assets/Kingfisher-Share.zip')
            self.assertEqual(data,(self.user/'Kingfisher-Share.zip').read_bytes())
            self.assertIn(hashlib.sha256(data).hexdigest().encode(),z.read('kingfisher-deploy/SKILL.md'))
        for route,(prefix,folder,src) in assemble.ROUTES.items():
            self.assertIn(']:51222 ssh-ed25519 ',(self.private/folder/'known_hosts').read_text())
            port=self.p[prefix+'_PORT']
            self.assertIn('port='+port+';', (self.kit/'bundle/gateway.sh').read_text())
            server=json.loads((self.server/src/'front.json').read_text())['inbounds'][0]
            name='template.json' if route=='residential' else 'template-vps.json'
            client=json.loads((self.kit/'bundle'/name).read_text())['outbounds'][0]
            self.assertEqual(client['server_port'],server['port'])
            self.assertEqual(client['detour'],'physical-relay')
            upstream=json.loads((self.kit/'bundle'/name).read_text())['outbounds'][1]
            self.assertEqual((upstream['tag'], upstream['server'], upstream['server_port'], upstream['password']),
                             ('physical-relay','HOSTIP','RELAY_PORT','RELAY_KEY'))
            self.assertEqual(server['port'],int(port))
            self.assertEqual(client['server'],server['listen'])
            tls=server['streamSettings']['realitySettings']
            self.assertIn(client['tls']['server_name'],tls['serverNames'])
            self.assertEqual(client['tls']['reality']['public_key'],assemble.public(tls['privateKey']))
            for f in ('Start.command','Start.ps1','bundle/verify.sh','bundle/session.sh'):
                self.assertIn(self.spec['routes'][route]['exit'],(self.kit/f).read_text())
        for f in ('monitor','guard.nft','hy.yaml'):
            self.assertIn(self.p['HOME_PORT'],(self.server/'etc/claude-egress'/f).read_text())
        for f in ('filter.nft','probes.json'):
            for k in ('PRIMARY_PORT','BACKUP_PORT'):
                self.assertIn(self.p[k],(self.server/'etc/claude-egress'/f).read_text())

    def test_reject_bad_profiles(self):
        for k,value in [('SSH_HOST_KEY','invalid'),('SSH_PORT',self.p['HOME_PORT']),
                        ('HOME_PORT',self.p['DIRECT_PORT']),('HOME_PUBLIC',self.p['PRIMARY_PUBLIC'])]:
            with self.subTest(k=k),self.assertRaises(ValueError):
                assemble.prepare(dict(self.p,**{k:value}),demo=True)
        with self.assertRaises(ValueError):assemble.prepare(self.p)
        with self.assertRaises(FileExistsError):assemble.assemble(self.p,self.root,demo=True)
        _,other=assemble.prepare(dict(self.p,HOME_PORT='13443'),demo=True)
        self.assertNotEqual(other['environment'],self.spec['environment'])

    def test_launchers_offline(self):
        for f in ['Start.command','bundle/gateway.sh','bundle/verify.sh','bundle/session.sh']:
            sp.run(['bash','-n',self.kit/f],check=True)
        commands=[['bash','Start.command','agent','residential']]
        if shutil.which('pwsh'):
            commands.append(['pwsh','-NoProfile','-NonInteractive','-File','Start.ps1','-Mode','agent','-Route','vps'])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for script in ('Start.command','Start.ps1'):
                shutil.copy(self.kit/script,root)
            for cmd in commands:
                for state in ('new','legacy','wrong'):
                    if state=='legacy':(root/'instance.id').write_text('1'*16)
                    if state=='wrong':(root/'instance.environment').write_text('2'*32)
                    out=sp.run(cmd,cwd=root,text=True,capture_output=True,timeout=15,
                               env={**os.environ,'DOCKER_HOST':'unix:///nonexistent'})
                    self.assertNotEqual(out.returncode,0)
                    self.assertIn('DEMO_ONLY' if state=='new' else 'PROFILE_MISMATCH',out.stdout+out.stderr)
                (root/'instance.id').unlink()
                (root/'instance.environment').unlink()

    def test_agent_prepare_with_offline_engine(self):
        # Both launchers reach WAIT_PERMIT. Replace Docker before they can perform any I/O.
        fake="""#!/bin/bash
case "$*" in
 'info --format '* ) echo OrbStack ;;
 info*|version*|'image inspect '* ) exit 0 ;;
 'image ls '* ) echo fake ;;
 'network ls '* ) echo fake ;;
 'network inspect '* ) echo 'bridge false 172.19.0.0/16' ;;
 *'enroll network '*) cat >/dev/null; echo '10.64.1 02:ab:cd:12:34' ;;
 *'enroll request '*) echo '111111111111111111111111 fake 0' ;;
 *) exit 89 ;;
esac
"""
        for target,route in [('Start.command','residential'),('Start.ps1','vps')]:
            if target.endswith('ps1') and not shutil.which('pwsh'):continue
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                shutil.copytree(self.kit,root/'instance')
                file=root/'instance'/target
                stub=root/'engine'
                stub.write_text(fake)
                stub.chmod(0o700)
                mac,win=deployment.launchers(
                    (assemble.WORK/'Kingfisher/Start.command').read_text(),
                    (assemble.WORK/'Kingfisher/Start.ps1').read_text(),
                    {**self.spec,'demo':False})
                if target.endswith('ps1'):
                    script=win.replace("Set-Location -LiteralPath $PSScriptRoot",
                        "Set-Location -LiteralPath $PSScriptRoot\nfunction docker { & '"+str(stub)+"' @args }")
                    cmd=['pwsh','-NoProfile','-NonInteractive','-File',target,'-Mode','agent','-Route',route,'-UserName','tulip']
                else:
                    script=mac.replace('set -euo pipefail',"set -euo pipefail\ndocker(){ '"+str(stub)+"' \"$@\"; }")
                    cmd=['bash',target,'agent',route,'tulip']
                file.write_text(deployment.update_text(script,self.spec))
                out=sp.run(cmd,cwd=file.parent,timeout=15,text=True,capture_output=True,
                           env={**os.environ,'HOME':str(root),'DOCKER_HOST':'unix:///nonexistent'})
                self.assertEqual(out.returncode,3,out.stderr)
                self.assertIn('WAIT_PERMIT',out.stdout)
                self.assertEqual((file.parent/'instance.environment').read_text().strip(),self.spec['environment'])
                self.assertEqual((file.parent/'instance.route').read_text().strip(),route)
                self.assertEqual((file.parent/'instance.user').read_text().strip(),'tulip')
                self.assertEqual(next(file.parent.glob('*.request')).read_text().split()[0],
                                 self.spec['environment']+':'+route)

    def test_compose_offline(self):
        if not shutil.which('docker'):self.skipTest('Compose CLI unavailable')
        env=dict(os.environ,DOCKER_HOST='unix:///nonexistent',GC_WORKSPACE=str(self.base),
                 GC_IMAGE='example:offline',GC_NAME='example',GC_ROUTE='residential',GC_EXIT=self.p['HOME_IP'])
        env.pop('DOCKER_CONTEXT',None)
        config=sp.check_output(['docker','compose','--env-file','bundle/empty.env','-p','gc-offline',
            '-f','bundle/compose.yaml','-f','bundle/hostrun.yaml','config','--format','json'],
            cwd=self.kit,env=env,timeout=20)
        services=json.loads(config)['services']
        for role in ('net','lan','desktop'):
            self.assertEqual(services[role]['labels']['io.goldcage.environment'],self.spec['environment'])
        self.assertEqual(services['desktop']['labels']['io.goldcage.projects'],'v2')
        self.assertEqual(services['desktop']['network_mode'],'service:lan')
        self.assertEqual(services['net']['ports'][0]['host_ip'],'127.0.0.1')
        self.assertEqual(services['net']['labels']['io.kingfisher.transport'],'physical-relay')
        self.assertEqual([(name,v.get('read_only')) for name,c in services.items()
                          for v in c.get('volumes',[]) if v['target']=='/run/kingfisher-relay'],[('net',True)])

    def exercise(self,route):
        prefix,folder,src=assemble.ROUTES[route]
        with tempfile.TemporaryDirectory() as tmp:
            temp=Path(tmp).resolve()
            for f in ('run','identity','web'):(temp/f).mkdir()
            front=temp/'front.json'
            shutil.copy(self.server/src/'front.json',front)
            (temp/'current.json').symlink_to(front.name)
            if route=='residential':shutil.copy(self.server/src/'probes.json',temp/'probes.json')
            (temp/'enroll.py').write_text((self.kit/'bundle/enroll.py').read_text()
                .replace("os.chdir('/identity')","os.chdir('identity')").replace('/web/password','../web/password'))
            def enroll(action,data='',target=route):
                return sp.run([sys.executable,'-IB','enroll.py',action,target],cwd=temp,text=True,
                           input=data,env=dict(os.environ,GC_LOGIN='testuser'),capture_output=True,timeout=30)
            request=enroll('request')
            self.assertEqual(request.returncode,0,request.stderr[-150:])
            ident,pub,ready=request.stdout.split()
            self.assertEqual(ready,'0')
            scope=self.spec['environment']+':'+route
            path=temp/(ident+'.request')
            path.write_text(' '.join([scope,ident,pub]))
            ns={'__file__':str(self.private/folder/'manage.py'),'__name__':'test_manager'}
            exec(Path(ns['__file__']).read_text(),ns)
            with self.assertRaisesRegex(SystemExit,'DEMO_ONLY'):ns['grant'](path)
            # Isolate the registration script's filesystem, service commands and Xray API.
            code=(self.private/folder/'register.py').read_text()
            code=code.replace('/'+src+'/front.json',str(front)).replace("'/run","'"+str(temp/'run'))
            code=code.replace('/etc/claude-egress/probes.json',str(temp/'probes.json'))
            code=code.replace('os.getuid()==0','True')
            self.assertNotIn("path=P('/etc/",code)
            live={}
            real=sp.check_output
            def command(argv,**kw):
                if argv[0]=='openssl':return real(argv,**kw)
                if argv[0]=='systemctl':
                    self.assertIn(argv[1],('is-active','show'))
                    return b'125'
                if argv[0]=='nft':
                    self.assertIn(argv[1],('list','get'))
                    port='19089' if route=='residential' else '19090'
                    return f'tcp dport {port} meta skuid != 0 reject tcp dport {port} drop'.encode()
                self.assertEqual(argv[0],'/opt/vps-clash/bin/xray')
                if argv[1]=='run':
                    self.assertEqual(argv[2],'-test')
                    json.loads(Path(argv[-1]).read_text())
                    return b''
                self.assertEqual(argv[1],'api')
                if argv[2]=='inbounduser':
                    return json.dumps(dict(users=list(live.values()))).encode()
                if argv[2]=='adu':
                    c=json.loads(Path(argv[-1]).read_text())['inbounds'][0]['settings']['clients'][0]
                    live[c['email']]=dict(email=c['email'],account=c)
                elif argv[2]=='rmu':del live[argv[-1]]
                else:raise AssertionError('unexpected API')
                return b''
            def call(action,ident='',pubtext=''):
                buf=io.StringIO()
                with patch.object(sp,'check_output',command),contextlib.redirect_stdout(buf):
                    state=dict(action=action,ident=ident,pubtext=pubtext)
                    try:exec(code,state)
                    except SystemExit as e:
                        if e.code:raise
                    finally:
                        if "lock" in state:state["lock"].close()
                return buf.getvalue().strip()
            ns['call']=call
            prev=os.umask(0o077)
            try:
                for wrong in (scope+'x','f'*32+':'+route,scope.split(':')[0]+':other'):
                    path.write_text(' '.join([wrong,ident,pub]))
                    with self.assertRaisesRegex(SystemExit,'PROFILE_OR_ROUTE_MISMATCH'):ns['grant'](path)
                self.assertFalse(live)
                path.write_text(' '.join([scope,ident,pub]))
                for expected in ('updated','same'):
                    with contextlib.redirect_stdout(io.StringIO()):ns['grant'](path)
                    self.assertEqual(call('list'),ident)
                    permit=path.with_suffix('.permit').read_text()
                    self.assertNotEqual(enroll('activate',permit,'vps' if route=='residential' else 'residential').returncode,0)
                    result=enroll('activate',permit)
                    self.assertEqual(result.stdout.strip(),expected,result.stderr[-160:])
                    self.assertEqual((temp/'identity/ready').read_text().splitlines()[1],self.p[prefix+'_SHORT'])
                self.assertEqual(enroll('request').stdout.split()[-1],'1')
                self.assertEqual(call('revoke',ident),'OK')
                self.assertFalse(live)
                self.assertEqual(json.loads(front.read_text()),json.loads((self.server/src/'front.json').read_text()))
                wrong=json.loads(front.read_text())
                wrong['inbounds'][0]['listen']='192.0.2.99'
                front.write_text(json.dumps(wrong))
                with self.assertRaisesRegex(SystemExit,'Wrong server profile'):call('list')
            finally:
                os.umask(prev)

    def test_residential(self):
        self.exercise('residential')

    def test_resident_public_handoff(self):
        import residential,render
        p=dict(residential.example(),HOME_PORT='15443',PRIMARY_PORT='25443',BACKUP_PORT='35443')
        files,pub=residential.generate(p,self.p['SSH_HOST_KEY'],demo=True)
        self.server=self.base/'fresh-host'
        render.stage(files,self.server)
        dest=self.base/'fresh-manager'
        self.spec=assemble.assemble(pub,dest,home=True,demo=True)
        self.private=dest/'private'
        self.kit=self.base/'fresh-client/Kingfisher'
        with ZipFile(dest/'client/Kingfisher-Share.zip') as z:z.extractall(self.kit.parent)
        self.p=dict(pub,HOME_SHORT=json.loads(files[residential.R+'front.json'])['inbounds'][0]
                    ['streamSettings']['realitySettings']['shortIds'][0])
        self.exercise('residential')

    def test_direct(self):
        self.exercise('vps')
