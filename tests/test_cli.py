"""Offline CLI checks. Mock engine replies; never inspect or alter real desktops."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import kingfisher as cli
import assemble

class Commands(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.work=Path(tmp.name).resolve()/'测试 空格'
        cls.work.mkdir()
        cls.build=cls.work/'result'
        cls.client=cls.build/'client'
        cls.spec=assemble.assemble(assemble.example(),cls.build,demo=True)

    def command(self,*args,code=0):
        proc=subprocess.run([sys.executable,'-IB',str(ROOT/'scripts/kingfisher.py'),*args,'--json'],
            cwd=self.work,capture_output=True,text=True,
            env={**os.environ,'KINGFISHER_CLIENT':str(self.client),'DOCKER_HOST':'unix:///nonexistent'})
        self.assertEqual(proc.returncode,code,proc.stderr[:150]+proc.stdout[:100])
        self.assertEqual(len(proc.stdout.splitlines()),1)
        return json.loads(proc.stdout)

    def test_previous_schema_and_ambiguous_bundle(self):
        import hashlib, private_commands
        root=self.work/'legacy'
        client=root/'client'
        client.mkdir(parents=True)
        shutil.copyfile(self.client/cli.PROFILE,client/cli.PROFILE)
        with ZipFile(self.client/cli.BUNDLE) as new, ZipFile(client/cli.LEGACY_BUNDLE,'w') as old:
            for name in new.namelist():
                old.writestr('GoldCage/'+name.removeprefix('Kingfisher/'),new.read(name))
        def manifest():
            rows=[hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.name
                  for p in client.iterdir() if p.name!=cli.DIGEST]
            (client/cli.DIGEST).write_text(chr(10).join(rows)+chr(10))
        manifest()
        self.assertEqual(cli.package(client)[1],self.spec)
        self.assertEqual(private_commands.manager_dir(root,'residential').name,'GoldCage-Admin')
        self.assertEqual(private_commands.manager_dir(self.build,'residential').name,'Kingfisher-Admin')
        self.assertFalse(cli.install_tree(client,self.work/'legacy-preview',False))
        shutil.copyfile(self.client/cli.BUNDLE,client/cli.BUNDLE)
        manifest()
        with self.assertRaisesRegex(cli.Failure,'UNEXPECTED_CLIENT_FILES'):cli.package(client)

    def test_vps_only(self):
        root=self.work/'direct'
        self.command('build','--demo','--vps-only','--output',root)
        client=root/'client'
        _,spec=cli.package(client)
        self.assertEqual(set(spec['routes']),{'vps'})
        files=[p for p in (root/'private/server').rglob('*') if p.is_file()]
        self.assertEqual(len(files),6)
        unit=(root/'private/server/etc/systemd/system/gc-direct.service').read_text()
        self.assertIn('${CREDENTIALS_DIRECTORY}/front.json',unit)
        self.assertNotIn('%d/',unit)
        self.assertFalse((root/'private/Kingfisher-Admin').exists())
        with ZipFile(client/'Kingfisher-Share.zip') as z:
            self.assertNotIn('Kingfisher/bundle/template.json',z.namelist())
            for f in ('Start.command','Start.ps1','bundle/gateway.sh','bundle/enroll.py','bundle/compose.yaml'):
                data=z.read('Kingfisher/'+f)
                self.assertNotIn(b'residential',data)
                self.assertNotIn(b'@HOME_',data)
        dest=self.work/'fresh'
        self.assertEqual(self.command('deploy','--client',client,'--directory',dest,'--route','residential',
                                      code=2)['error'],'ROUTE_UNAVAILABLE')
        self.assertFalse(dest.exists())
        self.assertEqual(self.command('deploy','--client',client,'--directory',dest,'--route','vps')['status'],'plan')

    def test_host_key_staging(self):
        params=self.command('build','--example','--vps-only')
        params['DIRECT_PUBLIC']=assemble.public(params.pop('DIRECT_PRIVATE'))
        root=self.work/'external'
        spec=assemble.assemble(params,root,direct=True,demo=True)
        self.assertEqual(spec['routes']['vps']['publicKey'],params['DIRECT_PUBLIC'])
        self.assertIn('@SERVER_X25519@',(root/'private/server/etc/gc-direct/front.json').read_text())
        self.assertIn('Wrong server key',(root/'private/Kingfisher-Direct-Admin/register.py').read_text())
        with self.assertRaises(ValueError):assemble.prepare(dict(params,DIRECT_PRIVATE='x'*43),True,True)

    def test_direct_params(self):
        data=self.command('build','--example','--vps-only')
        self.assertNotIn('HOME_IP',data)
        self.assertEqual(len(assemble.prepare(data,demo=True,direct=True)[0]),6)
        for bad in ({'DIRECT_PORT':'19090'},{'SSH_PORT':data['DIRECT_PORT']},{'HOME_IP':'192.0.2.1'}):
            with self.assertRaises(ValueError):assemble.prepare(dict(data,**bad),demo=True,direct=True)

    def test_plan_does_not_write(self):
        directory=self.work/'new'
        result=self.command('deploy','--directory',directory,'--route','vps')
        self.assertFalse(directory.exists())
        self.assertTrue(result['demo'])
        self.assertEqual(result['transport'],'physical-relay')
        self.assertEqual(result['status'],'plan')
        self.assertEqual(self.command('deploy','--directory',directory,code=2)['error'],'ROUTE_REQUIRED')
        self.assertFalse(directory.exists())

    def test_demo_offline(self):
        for cmd in [('deploy','--directory',self.work/'blocked','--route','residential','--apply'),
                    ('admin','list','--build',self.build,'--route','residential','--apply'),
                    ('list',),('verify','--instance','1'*16,'--probe'),
                    ('audit-vps','--build',self.build,'--connect')]:
            self.assertEqual(self.command(*cmd,code=2)['error'],'DEMO_ONLY')
        self.assertFalse((self.work/'blocked').exists())

    def test_checksum_gate(self):
        other=self.work/'tampered'
        shutil.copytree(self.client,other)
        (other/cli.BUNDLE).write_bytes(b'changed')
        self.assertEqual(self.command('doctor','--client',other,code=2)['error'],'HASH_MISMATCH')

    def test_legacy_directory_rejected(self):
        old=self.work/'existing'
        old.mkdir()
        (old/'instance.id').write_text('f'*16)
        self.assertEqual(self.command('deploy','--directory',old,'--route','vps',code=2)['error'],'DESTINATION_EXISTS')
        self.assertEqual(len(list(old.iterdir())),1)

    def test_resume(self):
        dest=self.work/'resume'
        cli.install_tree(self.client,dest,True)
        for k,v in dict(id='1'*16,environment=self.spec['environment'],user='oliver',route='vps').items():
            (dest/('instance.'+k)).write_text(v)
        self.assertTrue(self.command('deploy','--directory',dest)['resume'])
        self.assertEqual(self.command('deploy','--directory',dest,'--route','residential',code=2)['error'],'ROUTE_MISMATCH')
        (dest/'instance.environment').write_text('a'*32)
        self.assertEqual(self.command('deploy','--directory',dest,code=2)['error'],'PROFILE_MISMATCH')
        (dest/'Start.command').write_text('damaged')
        self.assertEqual(self.command('deploy','--directory',dest,code=2)['error'],'INSTANCE_FILES_CHANGED')

    def test_reject_remote_engine_and_unsafe_paths(self):
        with patch.dict(os.environ,{'DOCKER_HOST':'tcp://untrusted.invalid:2375'}),patch.object(cli,'docker') as run:
            with self.assertRaises(cli.Failure):cli.engine()
            run.assert_not_called()
        for name in ('../bad','C:/outside','/tmp/other','a/../b',r'..\file','a//b'):
            with self.assertRaises(cli.Failure):cli.check_path(name)

    def test_scoped_inventory(self):
        key='7'*16
        def row(role):
            labels={'io.goldcage.environment':self.spec['environment'],'com.docker.compose.project':'gch-'+key,
                    'com.docker.compose.service':role}
            return dict(Id=role,State=dict(Running=True,Health=dict(Status='healthy')),
                        Config=dict(Labels=labels,Env=['GC_ROUTE=vps','GC_LOGIN=miles','BOX_LOCKED_IP='+self.spec['server'],
                                                        'NO_PRINT=sensitive']),HostConfig=dict(Privileged=False,NetworkMode='container:lan'))
        trio=[row(r) for r in ('net','lan','desktop')]
        trio[0]['NetworkSettings']=dict(Ports={'3000/tcp':[dict(HostIp='127.0.0.1',HostPort='32600')]})
        with patch.object(cli,'docker',side_effect=lambda *args:json.dumps(trio)):
            item,_=cli.inspect(self.spec,key)
            self.assertEqual(item['port'],32600)
            self.assertNotIn('sensitive',str(item))
            self.assertEqual(item['transport'],'legacy-host-route')
            trio[0]['Config']['Labels']['io.kingfisher.transport']='physical-relay'
            mount=dict(Destination='/run/kingfisher-relay',Type='bind',RW=False)
            trio[0]['Mounts']=[mount]
            self.assertEqual(cli.inspect(self.spec,key)[0]['transport'],'physical-relay')
            trio[2]['Mounts']=[mount]
            with self.assertRaisesRegex(cli.Failure,'RELAY_MOUNT_INVALID'):cli.inspect(self.spec,key)
            trio[1]['Config']['Labels']['io.goldcage.environment']='c'*32
            with self.assertRaisesRegex(cli.Failure,'PROFILE_MISMATCH'):cli.inspect(self.spec,key)

    def test_package_profile_consistency(self):
        self.assertEqual(self.command('doctor')['status'],'verified_files')
        with ZipFile(self.client/cli.BUNDLE) as z:
            self.assertEqual(z.read('Kingfisher/GoldCage.json'),(self.client/cli.PROFILE).read_bytes())
        self.assertEqual(self.command('audit-vps','--build',self.build)['status'],'plan')
