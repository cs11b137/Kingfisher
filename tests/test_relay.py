"""Synthetic sockets only. No real login registrations, VPN changes or VPS traffic."""
import asyncio
import contextlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assets/Kingfisher/bundle'))
import relay


class Interfaces(unittest.TestCase):
    def test_mac_prefers_physical_default_and_rejects_scoped(self):
        outputs = ['Device: en7\nDevice: en0',
                   'default 10.1.0.1 UGScg utun9\ndefault 10.2.0.1 UGScIg en7\n'
                   'default 10.3.0.1 UGScg en0', '10.3.0.5']
        with patch.object(sys, 'platform','darwin'), patch.object(relay,'command',side_effect=outputs), \
             patch.object(socket,'if_nametoindex',return_value=8) as index:
            self.assertEqual(relay.detect(), (8,'10.3.0.5','10.3.0.1'))
            index.assert_called_once_with('en0')

    def test_no_assumed_en0(self):
        with patch.object(sys,'platform','darwin'), patch.object(relay,'command',
                side_effect=['Device: en0','default 10.3.0.1 UGScg utun4']):
            with self.assertRaises(OSError):
                relay.detect()

    def test_windows_interface_byte_order(self):
        with patch.object(sys,'platform','win32'), patch.object(relay,'powershell',return_value='201 10.1.0.8 10.1.0.1'):
            sock=Mock()
            val=struct.pack('!I',201)
            sock.getsockopt.return_value=val
            relay.bind_interface(sock,relay.detect())
            sock.setsockopt.assert_called_once_with(socket.IPPROTO_IP,31,val)
            sock.bind.assert_called_once_with(('10.1.0.8',0))

    def test_refuses_binding_failure(self):
        with patch.object(sys,'platform','darwin'):
            s=Mock()
            s.getsockopt.return_value=5
            with self.assertRaisesRegex(ValueError,'NOT_BOUND'):
                relay.bind_interface(s,(3,'10.1.0.8','10.1.0.1'))
            s.bind.assert_not_called()

    def test_windows_login_commands_parse(self):
        if not shutil.which('pwsh'):
            self.skipTest('PowerShell parser unavailable')
        with patch.object(relay,'powershell') as cmd, patch.object(Path,'is_file',return_value=True):
            for action in (True,False):
                relay.windows_service('local.kingfisher.relay.demo',Path("中文/it's me/relay.py"),action)
        for code in [relay.WIN_NETWORK]+[call.args[0] for call in cmd.call_args_list]:
            subprocess.run(['pwsh','-NoProfile','-NonInteractive','-Command',
                '$ErrorActionPreference="Stop"; [void][scriptblock]::Create([Console]::In.ReadToEnd())'],
                input=code,text=True,check=True)


class Lifecycle(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        for field, value in [('id','a'*16), ('environment','b'*32), ('route','vps')]:
            (self.root/('instance.'+field)).write_text(value)
        self.profile = dict(demo=False, environment='b'*32, server='192.0.2.7',ports={'vps':9444})
        for ctx in (patch.object(relay,'PROFILE',self.profile), patch.object(sys,'platform','darwin'),
                    patch.object(Path,'home',return_value=self.root),
                    patch.object(relay,'detect',return_value=(1,'10.0.0.3','10.0.0.1')),
                    patch.object(relay.ipaddress,'IPv4Address',return_value=Mock(is_global=True))):
            stack.enter_context(ctx)
        self.manager=stack.enter_context(patch.object(relay,'mac_service',return_value=True))
        self.check=stack.enter_context(patch.object(relay,'check'))
        self.mount=self.root/'instance.relay'

    def test_start_reuse_and_cleanup(self):
        relay.manage(self.root,'start')
        material=self.mount.read_bytes()
        self.assertEqual(len(material.splitlines()[1]),64)
        relay.manage(self.root,'start')
        self.assertEqual(self.mount.read_bytes(),material)
        label,script,_=self.manager.call_args.args
        self.assertTrue(script.exists())
        self.assertNotIn(material.splitlines()[1],plistlib.dumps(relay.agent(label,script)))
        relay.manage(self.root,'check')
        self.assertEqual(self.check.call_count,3)
        relay.manage(self.root,'stop')
        self.manager.assert_called_with(label,script,False)
        self.assertFalse(script.parent.exists() or self.mount.exists())
        relay.manage(self.root,'stop')

    def test_registration_rollback(self):
        self.manager.side_effect=[OSError('registration failed'),None]
        with self.assertRaises(OSError):
            relay.manage(self.root,'start')
        self.assertFalse(self.mount.exists())
        self.assertFalse(self.manager.call_args.args[-1])

    def test_existing_service_not_removed_on_check_failure(self):
        relay.manage(self.root,'start')
        self.manager.return_value=False
        with patch.object(relay.time,'monotonic',side_effect=[1,28]),self.assertRaises(OSError):
            relay.manage(self.root,'start')
        self.assertTrue(self.mount.exists())
        self.assertTrue(all(c.args[2] for c in self.manager.call_args_list))

    def test_demo_and_cross_environment_rejected(self):
        for field,value in [('demo',True),('environment','c'*32),('ports',{'other':9444})]:
            with patch.dict(self.profile,{field:value}),self.assertRaises(ValueError):
                relay.manage(self.root,'start')
        self.manager.assert_not_called()

    def test_foreign_mount_rejected(self):
        self.mount.write_text('unrelated')
        with self.assertRaises(ValueError):
            relay.manage(self.root,'start')
        self.manager.assert_not_called()
        self.assertEqual(self.mount.read_text(),'unrelated')

    def test_macos_login_registration(self):
        label=relay.label_for(relay.endpoint(self.root))
        script=self.root/'relay.py'
        (self.root/'Library').mkdir()
        with patch.object(relay.subprocess,'run') as run,patch.object(relay,'command') as ctl, \
                patch.object(os,'getuid',return_value=502,create=True):
            run.return_value.returncode=1
            self.manager.side_effect=real_mac
            self.manager(label,script,True)
            file=self.root/'Library/LaunchAgents'/(label+'.plist')
            self.assertEqual(plistlib.loads(file.read_bytes()),relay.agent(label,script))
            self.assertEqual(ctl.call_args.args[1],'bootstrap')
            run.return_value.returncode=0
            self.manager(label,script,False)
            self.assertEqual(ctl.call_args.args[1],'bootout')
            self.assertFalse(file.exists())


real_mac=relay.mac_service


class Protocol(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.key='a'*64
        self.network=(1,relay.LOOP,relay.LOOP)
        self.target=('192.0.2.7',9443)
        self.proxy=relay.Relay(self.target,self.key)
        self.proxy.switch(self.network)
        self.server=await asyncio.start_server(self.proxy.client,relay.LOOP,0)
        self.addr=self.server.sockets[0].getsockname()
        self.addAsyncCleanup(self.server.wait_closed)
        self.addCleanup(self.server.close)
        self.addCleanup(self.proxy.switch,None)

    async def connect(self, password=None, target=None):
        r,w=await asyncio.open_connection(*self.addr)
        self.addAsyncCleanup(w.wait_closed)
        self.addCleanup(w.close)
        w.write(b'\x05\x01\x02')
        self.assertEqual(await r.readexactly(2),b'\x05\x02')
        w.write(b'\x01\x0akingfisher\x40'+(password or self.key).encode())
        if password:
            self.assertEqual(await r.readexactly(2),b'\x01\x01')
            return
        self.assertEqual(await r.readexactly(2),b'\x01\x00')
        ip,port=target or self.target
        w.write(b'\x05\x01\x00\x01'+socket.inet_aton(ip)+struct.pack('!H',port))
        return r,w

    async def test_rejects_incorrect_password_ip_and_port(self):
        with patch.object(relay,'dial') as dial:
            await self.connect(password='b'*64)
            for target in [('192.0.2.8',9443),('192.0.2.7',9444)]:
                r,_=await self.connect(target=target)
                self.assertEqual((await r.readexactly(10))[1],2)
            dial.assert_not_called()

    async def test_no_auth_denied(self):
        r,w=await asyncio.open_connection(*self.addr)
        w.write(b'\x05\x01\x00')
        self.assertEqual(await r.read(2),b'\x05\xff')
        w.close()
        await w.wait_closed()

    async def test_dial_failure_no_retry(self):
        with patch.object(relay,'dial',side_effect=OSError('blocked')) as dial:
            r,_=await self.connect()
            self.assertFalse(await asyncio.wait_for(r.read(),2))
            dial.assert_awaited_once_with(self.target,self.network)

    async def test_data_and_network_change(self):
        async def echo(r,w):
            try:
                while data:=await r.read(4096):
                    w.write(data)
                    await w.drain()
            finally:
                w.close()
        async with await asyncio.start_server(echo,relay.LOOP,0) as peer:
            async def local(target,network):
                self.assertEqual(target,self.target)
                self.assertEqual(network,self.network)
                return await asyncio.open_connection(*peer.sockets[0].getsockname())
            with patch.object(relay,'dial',side_effect=local):
                r,w=await self.connect()
                self.assertEqual((await r.readexactly(10))[1],0)
                msg=os.urandom(131072)
                w.write(msg)
                self.assertEqual(await r.readexactly(len(msg)),msg)
                self.proxy.switch((2,'10.0.0.5','10.0.0.1'))
                self.assertEqual(await asyncio.wait_for(r.read(),2),b'')
                self.proxy.switch(None)
                r,w=await asyncio.open_connection(*self.addr)
                self.assertEqual(await asyncio.wait_for(r.read(),2),b'')
                w.close()
                await w.wait_closed()
                self.proxy.switch(self.network)
                cfg=dict(listen=self.addr[1],key=self.key,server=self.target[0],port=self.target[1])
                await asyncio.to_thread(relay.check,cfg)
