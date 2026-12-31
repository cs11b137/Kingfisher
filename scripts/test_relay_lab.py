"""Opt-in macOS OrbStack integration. No desktop, login service, proxy edits or remote peer."""
import asyncio
import contextlib
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess as sp
import sys
import tempfile
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'), str(ROOT/'assets/Kingfisher/bundle')]
import assemble
import relay


async def docker(*args, env=None, cwd=None, ok=True):
    p = await asyncio.create_subprocess_exec('docker', *args, env=env, cwd=cwd,
        stdout=sp.PIPE, stderr=sp.PIPE, stdin=sp.DEVNULL)
    out, err = await p.communicate()
    if p.returncode and ok:
        raise RuntimeError(err.decode()[-750:])
    return out.decode().strip()


async def respond(reader, writer):
    try:
        await reader.readuntil(b'\r\n\r\n')
        writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: 8\r\nConnection: close\r\n\r\nisolated')
        await writer.drain()
    except (OSError, EOFError):
        pass
    finally:
        writer.close()


def port(server):
    return server.sockets[0].getsockname()[1]


async def lab(tmp, route):
    p = assemble.example()
    spec = assemble.assemble(p, tmp/'demo', demo=True)
    with zipfile.ZipFile(tmp/'demo/client/Kingfisher-Share.zip') as archive:
        archive.extractall(tmp)
    root = tmp/'Kingfisher'
    identity = root/'test-id'
    identity.mkdir()
    ident = uuid.uuid4().hex[:16]
    project = 'kflab' + ident
    prefix = assemble.ROUTES[route][0]
    token = str(uuid.uuid4())
    sid = p[prefix+'_SHORT']
    for name, value in [('environment',spec['environment']), ('route',route), ('ready',token+'\n'+sid+'\n')]:
        (identity/name).write_text(value)
    secret = secrets.token_hex(32)
    target = spec['server'], spec['routes'][route]['port']
    frontend = relay.Relay(target, secret)
    network = socket.if_nametoindex('lo0'), relay.LOOP, relay.LOOP
    frontend.switch(network)
    sp.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-subj','/CN=front.invalid',
            '-keyout','key.pem','-out','cert.pem','-days','1'], cwd=tmp, check=True, capture_output=True)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(tmp/'cert.pem', tmp/'key.pem')
    ctx.set_alpn_protocols(['h2','http/1.1'])
    async with contextlib.AsyncExitStack() as stack:
        async def listener(fn, **kwargs):
            return await stack.enter_async_context(await asyncio.start_server(fn,relay.LOOP,0,**kwargs))
        tls = await listener(respond, ssl=ctx)
        echo = await listener(respond)
        service = await listener(frontend.client)
        mount = root/'instance.relay'
        mount.write_text(f'{port(service)}\n{secret}\n')
        mount.chmod(0o600)
        peer = dict(inbounds=[dict(type='vless',listen='0.0.0.0',listen_port=12345,
            users=[dict(uuid=token,flow='xtls-rprx-vision')],tls=dict(enabled=True,server_name=p['FRONT_SNI'],
            reality=dict(enabled=True,handshake=dict(server='HOSTIP',server_port=port(tls)),
                         private_key=p[prefix+'_PRIVATE'],short_id=[sid])))],
            outbounds=[dict(type='direct',tag='test')],
            route=dict(rules=[dict(action='route',outbound='test',override_address='HOSTIP',override_port=port(echo))]))
        (root/'peer.json').write_text(json.dumps(peer))
        (root/'peer.sh').write_text("""set -eu
host=$(awk '$2=="host.docker.internal" {print $1;exit}' /etc/hosts)
test -n "$host"
nft -f - <<EOF
table inet lab {
 chain out {
  type filter hook output priority filter; policy drop;
  oifname "lo" accept
  ct state established,related accept
  ip daddr $host tcp dport { %s, %s } accept
 }
}
EOF
sed "s/HOSTIP/$host/g" /peer.json >/tmp/peer.json
exec sing-box run -c /tmp/peer.json
""" % (port(tls),port(echo)))
        inventory = await docker('network','inspect','--format','{{.Name}} {{.Internal}} {{range .IPAM.Config}}{{.Subnet}} {{end}}',
                                 *(await docker('network','ls','-q')).split())
        subnet,mac=sp.check_output([sys.executable,'-IB',root/'bundle/enroll.py','network',ident],
                                   input=inventory,text=True).split()
        env = dict(os.environ,GC_IMAGE='unused:offline',GC_NAME=project,GC_ROUTE=route,GC_PREFIX=subnet,GC_MAC=mac)
        async def compose(*args, ok=True):
            return await docker('compose','-p',project,'--env-file','bundle/empty.env','-f','bundle/compose.yaml',
                                '-f','bundle/lab.yaml',*args,env=env,cwd=root,ok=ok)
        image = json.loads(await docker('compose','-p',project,'-f','bundle/compose.yaml','config','--format','json',
                                        env=env,cwd=root))['services']['net']['image']
        (root/'bundle/lab.yaml').write_text(f"""services:
  net:
    restart: "no"
    volumes:
      - ../test-id:/identity:ro
  lan:
    restart: "no"
  peer:
    image: {image}
    extra_hosts: ["host.docker.internal:host-gateway"]
    entrypoint: [/bin/sh, /peer.sh]
    cap_add: [NET_ADMIN]
    volumes: ["../peer.json:/peer.json:ro","../peer.sh:/peer.sh:ro"]
    ports: ["127.0.0.1::12345"]
""")
        await docker('image','inspect','--format','{{.Id}}',image)
        original = relay.dial
        calls = []
        async def mapped(request, interface):
            if request != target or interface != network:
                raise ValueError('unexpected destination')
            calls.append(request)
            return await original((relay.LOOP,peer_port),interface)
        async def query():
            return await compose('exec','-T','lan','wget','-Y','off','-q','-T','4','-t','1','-O','-',
                                 'http://203.0.113.9/test',ok=False)
        try:
            await compose('up','--pull','never','--no-build','--wait','--wait-timeout','25','net','lan','peer')
            peer_port = int((await compose('port','peer','12345')).split(':')[-1])
            relay.dial = mapped
            rules = await compose('exec','-T','net','nft','list','chain','inet','gc','out')
            assert 'policy drop' in rules and spec['server'] not in rules and str(port(service)) in rules
            result = await query()
            if result != 'isolated' or not calls:
                raise RuntimeError(f'Initial request failed, relay dials={len(calls)}')
            frontend.switch(None)
            count = len(calls)
            assert await query() == '' and len(calls) == count
            frontend.switch(network)
            assert await query() == 'isolated'
            frontend.key = secrets.token_hex(32).encode()
            assert await query() == ''
            frontend.key = secret.encode()
            assert await query() == 'isolated'
            print(route, 'PASS: isolated TUN, authenticated relay, REALITY, HTTP, link loss and bad key blocked, recovery')
        except Exception:
            logs=await compose('logs','--tail','6','--no-color','peer','net',ok=False)
            print(logs.replace(secret,'[redacted]').replace(token,'[test]')[-1400:],file=sys.stderr)
            raise
        finally:
            relay.dial = original
            await compose('down','--volumes','--timeout','2')


async def main():
    if (sys.platform!='darwin' or os.environ.get('DOCKER_HOST') or
        not (await docker('context','inspect','--format','{{.Endpoints.docker.Host}}')).startswith('unix:///') or
        await docker('info','--format','{{.OperatingSystem}}')!='OrbStack'):
        raise SystemExit('Local macOS OrbStack required')
    for route in ('residential','vps'):
        with tempfile.TemporaryDirectory(prefix='kf-isolated-') as folder:
            await lab(Path(folder).resolve(),route)


if __name__=='__main__':
    asyncio.run(main())
