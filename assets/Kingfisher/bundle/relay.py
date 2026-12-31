"""Per-instance IPv4 TCP transport. No general proxy or unbound dial path."""
import asyncio
import contextlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import plistlib
import re
import secrets
import socket
import struct
import subprocess
import sys
import time

# Replaced at build time. Never derive the remote endpoint from a SOCKS request.
PROFILE = None
LOOP = '127.0.0.1'
LIMIT = 128


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def command(*args, timeout=8):
    return subprocess.run(args, check=True, capture_output=True, timeout=timeout,
                          stdin=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout.decode().strip()


def powershell(code):
    exe = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    return command(str(exe), '-NoProfile', '-NonInteractive', '-Command',
                   "$ErrorActionPreference='Stop'\n" + code, timeout=20)


WIN_NETWORK = r"""
$physical = @(Get-NetAdapter -Physical | Where-Object Status -eq 'Up' |
              Select-Object -ExpandProperty ifIndex)
$defaults = Get-NetRoute -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' |
  Where-Object { $physical -contains $_.InterfaceIndex -and $_.NextHop -ne '0.0.0.0' } |
  Sort-Object @{Expression={ [int]$_.RouteMetric + [int]$_.InterfaceMetric }}, InterfaceIndex
foreach ($route in $defaults) {
    $ip = Get-NetIPAddress -AddressFamily IPv4 -InterfaceIndex $route.InterfaceIndex |
          Where-Object { !$_.SkipAsSource -and $_.AddressState -eq 'Preferred' } |
          Select-Object -First 1
    if ($ip) {
        Write-Output "$($route.InterfaceIndex) $($ip.IPAddress) $($route.NextHop)"
        break
    }
}
"""


def detect():
    if sys.platform == 'darwin':
        ports = command('/usr/sbin/networksetup', '-listallhardwareports')
        physical = set(re.findall(r'^Device: (en[0-9]+)$', ports, re.M))
        routes = command('/usr/sbin/netstat', '-rn', '-f', 'inet')
        for line in routes.splitlines():
            cols = line.split()
            if (len(cols) < 4 or cols[0] != 'default' or cols[3] not in physical
                    or 'I' in cols[2] or 'G' not in cols[2]):
                continue
            dev = cols[3]
            addr = command('/usr/sbin/ipconfig', 'getifaddr', dev)
            return socket.if_nametoindex(dev), str(ipaddress.IPv4Address(addr)), str(ipaddress.IPv4Address(cols[1]))
    if sys.platform == 'win32':
        idx, addr, gw = powershell(WIN_NETWORK).split()
        require(0 < int(idx) < 2**32, 'INVALID_INTERFACE')
        return int(idx), str(ipaddress.IPv4Address(addr)), str(ipaddress.IPv4Address(gw))
    raise OSError('NO_PHYSICAL_INTERFACE')


def bind_interface(sock, network):
    idx, addr, _ = network
    if sys.platform == 'darwin':
        option, value = getattr(socket, 'IP_BOUND_IF', 25), idx
    elif sys.platform == 'win32':
        option, value = getattr(socket, 'IP_UNICAST_IF', 31), struct.pack('!I', idx)
    else:
        raise OSError('UNSUPPORTED_HOST')
    sock.setsockopt(socket.IPPROTO_IP, option, value)
    actual = (sock.getsockopt(socket.IPPROTO_IP, option, 4) if isinstance(value, bytes)
              else sock.getsockopt(socket.IPPROTO_IP, option))
    require(actual == value, 'INTERFACE_NOT_BOUND')
    sock.bind((addr, 0))


async def dial(target, network):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.setblocking(False)
        bind_interface(s, network)
        await asyncio.get_running_loop().sock_connect(s, target)
        require(s.getsockname()[0] == network[1] and s.getpeername() == target, 'WRONG_PATH')
        return await asyncio.open_connection(sock=s)
    except BaseException:
        s.close()
        raise


async def pipe(reader, writer):
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()
    writer.write_eof()


class Relay:
    def __init__(self, target, key):
        self.target = target
        self.key = key.encode('ascii')
        self.network = None
        self.clients = set()

    def switch(self, network):
        if self.network != network:
            self.network = network
            for task in list(self.clients):
                task.cancel()

    async def watch(self):
        while True:
            try:
                self.switch(await asyncio.to_thread(detect))
            except (OSError, ValueError, subprocess.SubprocessError):
                self.switch(None)
            await asyncio.sleep(3)

    async def authorize(self, reader, writer):
        # Only RFC 1929 authentication, CONNECT and the fixed IPv4 endpoint.
        read = reader.readexactly
        ver, size = await read(2)
        if ver != 5 or 2 not in await read(size):
            writer.write(b'\x05\xff')
            return False
        writer.write(b'\x05\x02')
        version, n = await read(2)
        user = await read(n)
        password = await read((await read(1))[0])
        if version != 1 or user != b'kingfisher' or not hmac.compare_digest(password, self.key):
            writer.write(b'\x01\x01')
            return False
        writer.write(b'\x01\x00')
        if await read(4) != b'\x05\x01\x00\x01':
            return False
        ip, port = struct.unpack('!4sH', await read(6))
        if (socket.inet_ntoa(ip), port) != self.target:
            writer.write(b'\x05\x02\x00\x01' + bytes(6))
            return False
        return True

    async def client(self, reader, writer):
        task = asyncio.current_task()
        remote = None
        try:
            if len(self.clients) >= LIMIT or self.network is None:
                return
            self.clients.add(task)
            async with asyncio.timeout(12):
                if not await self.authorize(reader, writer):
                    return
                upstream, remote = await dial(self.target, self.network)
                writer.write(b'\x05\x00\x00\x01' + bytes(6))
            async with asyncio.TaskGroup() as pair:
                pair.create_task(pipe(reader, remote))
                pair.create_task(pipe(upstream, writer))
        except (OSError, ValueError, EOFError, ExceptionGroup):
            pass
        finally:
            self.clients.discard(task)
            writer.close()
            if remote:
                remote.close()


async def serve(config):
    relay = Relay((config['server'], config['port']), config['key'])
    server = await asyncio.start_server(relay.client, LOOP, config['listen'], family=socket.AF_INET)
    async with server:
        await relay.watch()


def check(config):
    """Require a successful bound connect through the running service."""
    with socket.create_connection((LOOP, config['listen']), timeout=9) as sock:
        with sock.makefile('rb') as f:
            sock.sendall(b'\x05\x01\x02')
            require(f.read(2) == b'\x05\x02', 'RELAY_NOT_READY')
            sock.sendall(b'\x01\x0akingfisher\x40' + config['key'].encode('ascii'))
            require(f.read(2) == b'\x01\x00', 'AUTH_FAILED')
            sock.sendall(b'\x05\x01\x00\x01' + socket.inet_aton(config['server'])
                         + struct.pack('!H', config['port']))
            require(f.read(10) == b'\x05\x00\x00\x01' + bytes(6), 'CONNECT_FAILED')


def endpoint(root):
    require(PROFILE and not PROFILE['demo'], 'DEMO_ONLY')
    def read(field):
        return (root/('instance.' + field)).read_text().strip()
    instance = read('id')
    route = read('route')
    require(re.fullmatch('[a-f0-9]{16}', instance) and read('environment') == PROFILE['environment']
            and route in PROFILE['ports'], 'INSTANCE_MISMATCH')
    return dict(instance=instance, environment=PROFILE['environment'], route=route,
                server=PROFILE['server'], port=PROFILE['ports'][route])


def validate(data):
    require(PROFILE and not PROFILE['demo'] and data['environment'] == PROFILE['environment']
            and data['server'] == PROFILE['server'] and ipaddress.IPv4Address(data['server']).is_global
            and data['port'] == PROFILE['ports'][data['route']]
            and re.fullmatch('[a-f0-9]{64}', data['key']) and 1024 <= data['listen'] <= 65535,
            'RELAY_CONFIG_MISMATCH')


def label_for(meta):
    return 'local.kingfisher.relay.' + meta['environment'] + '.' + meta['instance']


def agent(label, script):
    return dict(Label=label, ProgramArguments=[sys.executable, '-IB', str(script), 'serve'],
                RunAtLoad=True, KeepAlive=True, ProcessType='Background', ThrottleInterval=10)


def mac_service(label, script, start):
    folder = Path.home()/'Library/LaunchAgents'
    plist = folder/(label+'.plist')
    domain = 'gui/' + str(os.getuid())
    ctl = '/bin/launchctl'
    desired = agent(label, script)
    require(not plist.is_symlink(), 'UNSAFE_PLIST')
    if plist.exists():
        require(plistlib.loads(plist.read_bytes()) == desired, 'LAUNCH_AGENT_CONFLICT')
    active = subprocess.run([ctl, 'print', domain+'/'+label], capture_output=True).returncode == 0
    if start:
        if not plist.exists():
            require(not active, 'LAUNCH_AGENT_CONFLICT')
            folder.mkdir(exist_ok=True)
            with plist.open('xb') as handle:
                plistlib.dump(desired, handle)
        if not active:
            command(ctl, 'bootstrap', domain, str(plist))
        return not active
    elif plist.exists():
        if active:
            command(ctl, 'bootout', domain+'/'+label)
        plist.unlink()


def windows_service(label, script, start):
    # No elevated task or system-wide startup entry.
    exe = Path(sys.executable).with_name('pythonw.exe')
    require(exe.is_file(), 'PYTHONW_REQUIRED')
    args = subprocess.list2cmdline(['-IB', str(script), 'serve'])
    def quoted(value):
        return "'" + str(value).replace("'", "''") + "'"
    header = f"$name={quoted(label)}\n$exe={quoted(exe)}\n$argv={quoted(args)}\n"
    result = powershell(header + r"""
$job = Get-ScheduledTask -TaskPath '\' -TaskName $name -ErrorAction SilentlyContinue
if ($job -and ($job.Actions.Count -ne 1 -or $job.Actions[0].Execute -ne $exe -or
               $job.Actions[0].Arguments -cne $argv)) { throw 'TASK_CONFLICT' }
""" + (r"""
if (!$job) {
    $me = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $me
    $action = New-ScheduledTaskAction -Execute $exe -Argument $argv
    $user = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
    Register-ScheduledTask -TaskName $name -Principal $user -Trigger $trigger -Action $action -Settings $settings | Out-Null
}
if (!$job -or $job.State -ne 'Running') { Start-ScheduledTask -TaskName $name; Write-Output 'started' }
""" if start else r"""
if ($job) {
    Stop-ScheduledTask -InputObject $job
    Unregister-ScheduledTask -InputObject $job -Confirm:$false
}
"""))
    return result == 'started'


def exclusive(path, blob):
    require(not path.is_symlink(), 'UNSAFE_FILE')
    if path.exists():
        require(path.read_bytes() == blob, 'LOCAL_STATE_CONFLICT')
    else:
        with path.open('xb') as handle:
            handle.write(blob)


def manage(root, action):
    if action == 'stop' and not (root/'instance.route').exists() and not (root/'instance.relay').exists():
        return
    meta = endpoint(root)
    label = label_for(meta)
    base = Path.home()/'Library/Application Support' if sys.platform == 'darwin' else Path(os.environ['LOCALAPPDATA'])
    home = base/'Kingfisher/relays'/label
    script, state = home/'relay.py', home/'config.json'
    mount = root/'instance.relay'
    service = mac_service if sys.platform == 'darwin' else windows_service
    require(home.resolve() == home and not state.is_symlink() and not mount.is_symlink(), 'UNSAFE_PATH')
    fresh = not state.exists()
    if fresh:
        if action == 'stop' and not mount.exists():
            return
        require(action == 'start' and not mount.exists(), 'RELAY_STATE_MISSING')
        # Check that a physical interface exists before registering a login service.
        detect()
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        with socket.socket() as reservation:
            reservation.bind((LOOP, 0))
            data = dict(meta, listen=reservation.getsockname()[1], key=secrets.token_hex(32))
        validate(data)
        exclusive(state, json.dumps(data).encode())
    data = json.loads(state.read_bytes())
    require(all(data[k] == v for k, v in meta.items()), 'RELAY_IDENTITY_MISMATCH')
    validate(data)
    material = f"{data['listen']}\n{data['key']}\n".encode()
    if mount.exists():
        require(mount.read_bytes() == material, 'RELAY_MOUNT_CONFLICT')
    if action == 'stop':
        service(label, script, False)
        if mount.exists():
            mount.unlink()
        state.unlink()
        script.unlink(missing_ok=True)
        home.rmdir()
        return
    if action == 'check':
        require(mount.exists(), 'RELAY_MOUNT_MISSING')
        check(data)
        return
    started = False
    try:
        exclusive(script, Path(__file__).read_bytes())
        exclusive(mount, material)
        started = service(label, script, True)
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            try:
                check(data)
                return
            except (OSError, ValueError):
                time.sleep(.5)
        raise OSError('PHYSICAL_RELAY_UNAVAILABLE')
    except Exception:
        if fresh or started:
            with contextlib.suppress(Exception):
                manage(root, 'stop')
        raise


def main():
    require(sys.version_info >= (3, 11) and sys.platform in ('darwin', 'win32'), 'HOST_UNSUPPORTED')
    os.umask(0o077)
    action, = sys.argv[1:]
    if action == 'serve':
        data = json.loads(Path(__file__).with_name('config.json').read_bytes())
        validate(data)
        asyncio.run(serve(data))
    else:
        require(action in ('start', 'check', 'stop'), 'BAD_ACTION')
        manage(Path(__file__).resolve().parents[1], action)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        sys.exit('PHYSICAL_RELAY_FAILED: check Python 3.11+, interface, login service and VPS reachability')
