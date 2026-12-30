"""Assemble one new, private Kingfisher environment. No install, SSH or Docker."""
import argparse
import base64
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import sys
import subprocess as sp
import tempfile

import render
import deployment

WORK = render.ROOT / 'assets'
SSH = {'SSH_PORT', 'SSH_HOST_KEY'}
ROUTES = {'residential': ('HOME', 'Kingfisher-Admin','etc/claude-egress'),
          'vps': ('DIRECT','Kingfisher-Direct-Admin','etc/gc-direct')}

def sha(data):
    return hashlib.sha256(data).hexdigest()

def public(private):
    # Standard X25519 PKCS#8 input. Keep key bytes off argv and disk.
    raw = base64.urlsafe_b64decode(private+'=')
    prefix = bytes.fromhex('302e020100300506032b656e04220420')
    out = sp.run(['openssl','pkey','-inform','DER','-pubout','-outform','DER'],
                 input=prefix+raw,capture_output=True,check=True).stdout
    render.require(len(out)==44 and out.startswith(bytes.fromhex('302a300506032b656e032100')), 'X25519')
    return base64.urlsafe_b64encode(out[-32:]).decode().rstrip('=')

def example():
    p = dict(render.example(), **render.PORTS)
    for key in ('HOME','BASE'):
        p[key+'_PUBLIC'] = public(p[key+'_PRIVATE'])
    p.update(SSH_PORT='2222', SSH_HOST_KEY='ssh-ed25519 '+base64.b64encode(
        b'\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20'+bytes([7])*32).decode())
    return p

def prepare(p, demo=False, direct=False):
    p = {**({'DIRECT_PORT':render.PORTS['DIRECT_PORT']} if direct else render.PORTS),**p}
    inputs={k:v for k,v in p.items() if k not in SSH}
    external=direct and 'DIRECT_PUBLIC' in inputs
    if external:
        render.require('DIRECT_PRIVATE' not in inputs,'choose one direct key')
        key=inputs.pop('DIRECT_PUBLIC')
        render.require(isinstance(key,str) and re.fullmatch('[A-Za-z0-9_-]{43}',key) and
                       base64.urlsafe_b64encode(base64.urlsafe_b64decode(key+'=')).decode()==key+'=', 'DIRECT_PUBLIC')
        # Keep the server private key on its host. Only stage an unusable marker.
        inputs['DIRECT_PRIVATE']='SERVER_KEY_REQUIRED'.ljust(43,'_')
    files = render.render(inputs, direct)
    if external:
        path='etc/gc-direct/front.json'
        files[path]=deployment.once(files[path],inputs['DIRECT_PRIVATE'],'@SERVER_X25519@')
    render.require(SSH <= p.keys(), 'SSH options')
    port = p['SSH_PORT']
    render.require(isinstance(port,str) and re.fullmatch('[1-9][0-9]{0,4}',port)
                   and int(port)<=65535 and port not in {'80','443','8443',p.get('HOME_PORT'),p['DIRECT_PORT'],
                   '19082','19083','19084','19085','19089','19090'}, 'SSH_PORT')
    pin=p['SSH_HOST_KEY']
    render.require(isinstance(pin,str) and re.fullmatch('ssh-ed25519 [A-Za-z0-9+/]{68}',pin)
                   and base64.b64decode(pin.split()[1]).startswith(b'\0\0\0\x0bssh-ed25519\0\0\0\x20'), 'SSH_HOST_KEY')
    if not demo:
        for k in (('VPS_IP','TARGET_IP') if direct else ('VPS_IP','HOME_IP','TARGET_IP')):
            ip=ipaddress.IPv4Address(p[k])
            render.require(ip.is_global and not ip.is_multicast,k)
        dummy=example()
        dummy['DIRECT_PUBLIC']=public(dummy['DIRECT_PRIVATE'])
        for k in p:
            if k.endswith(('_PRIVATE','_PUBLIC','_UUID','_SHORT','_PASS','_SNI')) or k in ('SSH_HOST_KEY','SUB_TOKEN'):
                render.require(p[k]!=dummy[k] and not p[k].endswith('.invalid'),k)
    for name in (() if direct else ('BASE','HOME')):
        render.require(public(p[name+'_PRIVATE'])==p[name+'_PUBLIC'],name+' key pair')
    routes={}
    for route,(prefix,_,_) in ROUTES.items():
        if direct and route!='vps':continue
        routes[route]=dict(exit=p['HOME_IP' if route=='residential' else 'VPS_IP'],
                           port=int(p[prefix+'_PORT']), publicKey=key if external else public(p[prefix+'_PRIVATE']))
    spec=dict(schema=2,server=p['VPS_IP'],sni=p['FRONT_SNI'],routes=routes,demo=demo)
    spec['environment']=sha(json.dumps([spec,p.get('HOME_SHORT'),p['DIRECT_SHORT']],sort_keys=True).encode())[:32]
    return files,spec

def admin(root,p,files,spec):
    for route,(prefix,folder,src) in ROUTES.items():
        if route not in spec['routes']:continue
        base=WORK/'admin'
        dest=root/folder
        dest.mkdir()
        host=p['VPS_IP']
        port=p['SSH_PORT']
        pin=host if port=='22' else f'[{host}]:{port}'
        (dest/'known_hosts').write_text(pin+' '+p['SSH_HOST_KEY']+'\n')
        (dest/'Manage.command').write_text("""#!/bin/bash
cd "$(dirname "$0")" || exit 1
if [ "$#" -gt 0 ]; then exec python3 -B manage.py "$@"; fi
python3 -B manage.py
result=$?
read -r -p '按回车关闭'
exit "$result"
""")
        (dest/'Manage.command').chmod(0o700)
        ui=(base/'ui.py.in').read_text()
        scope=spec['environment']+':'+route
        config=dict(host=host,port=port,scope=scope,demo=spec['demo'])
        start=(render.ROOT/'scripts/admin_client.py').read_text()
        start=start.replace('CONFIG = None', 'CONFIG = '+repr(config))
        (dest/'manage.py').write_text(start+'\n'+ui)
        reg=deployment.update_text((base/(route+'.py.in')).read_text(),spec)
        if route=='residential' and files is None:
            digest=p['HOME_DIGEST']
            reg=deployment.once(reg,"require(clients,'Refusing to remove original installation')",
                                "require(not any(u.get('email')==name for u in clients),'Duplicate seat')")
        else:
            front=json.loads(files[src+'/front.json'])
            fixed=front['inbounds'][0]
            fixed['settings'].pop('clients')
            digest=sha(json.dumps(fixed,sort_keys=True).encode())
        # Bind the remote front and the encrypted response to this environment and route.
        check="""stable=dict(i,settings={k:v for k,v in i['settings'].items() if k!='clients'})
require(hashlib.sha256(json.dumps(stable,sort_keys=True).encode()).hexdigest()==%r,'Wrong server profile')
""" % digest
        if files is None:
            check+="""key=i['streamSettings']['realitySettings']['privateKey']
der=bytes.fromhex('302e020100300506032b656e04220420')+base64.urlsafe_b64decode(key+'=')
pubkey=sp.check_output(['openssl','pkey','-inform','DER','-pubout','-outform','DER'],input=der)[-32:]
require(base64.urlsafe_b64encode(pubkey).decode().rstrip('=')==%r,'Wrong server key')
require(i['listen']==%r and i['streamSettings']['realitySettings']['serverNames']==[%r],'Wrong endpoint')
upstreams=json.loads(P('/etc/claude-egress/probes.json').read_bytes())['outbounds']
require([next(iter(o['settings'].values()))[0]['address'] for o in upstreams]==[%r]*2,'Wrong residential exit')
""" % (p['HOME_PUBLIC'],p['VPS_IP'],p['FRONT_SNI'],p['HOME_IP'])
        if route=='vps' and 'DIRECT_PUBLIC' in p:
            check="""key=i['streamSettings']['realitySettings']['privateKey']
der=bytes.fromhex('302e020100300506032b656e04220420')+base64.urlsafe_b64decode(key+'=')
raw_public=sp.check_output(['openssl','pkey','-inform','DER','-pubout','-outform','DER'],input=der)[-32:]
require(base64.urlsafe_b64encode(raw_public).decode().rstrip('=')==%r,'Wrong server key')
""" % p['DIRECT_PUBLIC'] + check.replace('require(hashlib',"""stable=json.loads(json.dumps(stable))
stable['streamSettings']['realitySettings']['privateKey']='@SERVER_X25519@'
require(hashlib""")
        reg=deployment.once(reg,'def cmd(*args):',check+'def cmd(*args):')
        reg=deployment.once(reg,"payload=(ident+",f"payload=('{scope}:'+ident+")
        reg=deployment.once(reg,"hashlib.sha256(pub).hexdigest()",f"hashlib.sha256(b'{scope}:'+pub).hexdigest()")
        compile(reg,'register.py','exec')
        compile((dest/'manage.py').read_text(),'manage.py','exec')
        (dest/'register.py').write_text(reg)

def clients(dest,spec,mac):
    source=WORK/'CageDesk'
    with tempfile.TemporaryDirectory() as tmp:
        tree=Path(tmp)
        for name in ('portable.py','windows/manager.py','windows/Projects.cmd','windows/Projects.ps1',
                     'windows/README.md','windows/build.py'):
            (tree/name).parent.mkdir(exist_ok=True)
            shutil.copy(source/name,tree/name)
        shutil.copyfile(dest/'GoldCage.json',tree/'GoldCage.json')
        sp.run([sys.executable,'-B','windows/build.py',str(dest/'CageProjects-Windows.zip')],cwd=tree,check=True)
        if mac:
            for name in ('main.swift','Drop.swift','Paste.swift','PasteTarget.swift','Projects.swift',
                         'icon.swift','Info.plist','drop.py','paste.py','build.sh','scoped_projects.py'):
                shutil.copy(source/name,tree/name)
            app=dest/'CageDesk.app'
            sp.run(['bash','build.sh'],cwd=tree,env={**os.environ,'CAGEDESK_APP':str(app),
                   'CAGEDESK_PROFILE':str(tree/'GoldCage.json')},check=True)
            meta=plistlib.loads((app/'Contents/Info.plist').read_bytes())
            render.require(meta['CFBundleIdentifier']=='local.cagedesk.kit.'+spec['environment'],'CageDesk environment')

def assemble(p,out,*,demo=False,mac=False,direct=False,home=False):
    if home:
        import residential
        render.require(not direct,'route selection')
        residential.validate(p,public=True,demo=demo)
        files=None
        route=dict(exit=p['HOME_IP'],port=int(p['HOME_PORT']),publicKey=p['HOME_PUBLIC'])
        spec=dict(schema=2,server=p['VPS_IP'],sni=p['FRONT_SNI'],routes={'residential':route},demo=demo)
        spec['environment']=sha(json.dumps([spec,p['HOME_DIGEST']],sort_keys=True).encode())[:32]
    else:
        files,spec=prepare(p,demo,direct)
    p={**render.PORTS,**p}
    render.require(not Path(out).is_symlink(),'output link')
    out=Path(out).resolve()
    render.require(not out.is_relative_to(render.ROOT), 'separate new output directory')
    out.mkdir(mode=0o700,exist_ok=False)
    try:
        private=out/'private'
        user=out/'client'
        private.mkdir(mode=0o700)
        user.mkdir(mode=0o700)
        if files is not None:render.stage(files,private/'server')
        admin(private,p,files,spec)
        (user/'GoldCage.json').write_text(json.dumps(spec,indent=2,sort_keys=True)+'\n')
        deployment.build(WORK,user,spec)
        clients(user,spec,mac)
        deployment.audit(user,p)
        (out/'SHA256SUMS').write_text(''.join(sha(f.read_bytes())+'  '+str(f.relative_to(out))+'\n'
              for f in sorted(user.rglob('*')) if f.is_file()))
        # The client can travel independently of the private build tree.
        (user/'SHA256SUMS').write_text((out/'SHA256SUMS').read_text().replace('  client/','  '))
        return spec
    except BaseException:
        shutil.rmtree(out)
        raise

if __name__=='__main__':
    os.umask(0o077)
    a=argparse.ArgumentParser(description=__doc__)
    group=a.add_mutually_exclusive_group(required=True)
    group.add_argument('--params',type=Path)
    group.add_argument('--demo',action='store_true')
    group.add_argument('--example',action='store_true')
    a.add_argument('--output',type=Path)
    a.add_argument('--mac',action='store_true',help='compile the isolated Mac app')
    args=a.parse_args()
    if args.example:
        print(json.dumps(example(),indent=2))
        raise SystemExit
    if not args.output:a.error('--output required')
    if args.params:
        if not args.params.is_file() or args.params.is_symlink() or args.params.stat().st_mode & 0o077 or args.params.resolve().is_relative_to(render.ROOT):
            a.error('private params must be outside kit, regular file, mode 0600')
        p=json.loads(args.params.read_text())
    else:p=example()
    spec=assemble(p,args.output,demo=args.demo,mac=args.mac)
    print('OFFLINE DEMO' if args.demo else 'STAGED ONLY',spec['environment'])
