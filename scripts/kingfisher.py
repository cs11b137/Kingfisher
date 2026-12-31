#!/usr/bin/env python3
"""Kingfisher Kit CLI. All paths are relative to this installation or explicit inputs."""
import argparse
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess as sp
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
FULL=(ROOT/'scripts/private_commands.py').is_file()
VERSION='0.8.0'
ROUTES=('residential','vps')
BUNDLE='Kingfisher-Share.zip'
# Schema 2 is shared with CageDesk. A client must have one archive format.
PROFILE='GoldCage.json'
LEGACY_BUNDLE='GoldCage-Share.zip'
ARCHIVES={BUNDLE:'Kingfisher/',LEGACY_BUNDLE:'GoldCage/'}
DIGEST='SHA256SUMS'
USER=r'[a-z][a-z0-9]{2,23}'
RESERVED={'root','daemon','nobody','sudo','docker','admin','abc','dockremap','users'}

class Failure(Exception): pass

def need(ok,reason):
    if not ok:raise Failure(reason)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def valid_user(value):
    return re.fullmatch(USER,value) and value not in RESERVED

def check_path(name):
    parts=PurePosixPath(name).parts
    need(parts and not name.startswith('/') and '..' not in parts and not re.search(r'[\\:\x00-\x1f]',name)
         and str(PurePosixPath(name))==name,'UNSAFE_PATH')
    return parts

def client_archive(root):
    present=[name for name in ARCHIVES if (root/name).is_file()]
    need(len(present)==1,'UNEXPECTED_CLIENT_FILES')
    return present[0]

def checksum(root):
    sums=root/DIGEST
    prefix=''
    if not sums.exists(): # P2 client folder with checksums at its parent
        need(root.name=='client','MISSING_CHECKSUMS')
        sums=root.parent/DIGEST
        prefix='client/'
    need(sums.is_file() and not sums.is_symlink(),'MISSING_CHECKSUMS')
    seen=set()
    for line in sums.read_text().splitlines():
        digest,sep,name=line.partition('  ')
        need(sep and name.startswith(prefix) and re.fullmatch('[0-9a-f]{64}',digest),'INVALID_CHECKSUMS')
        name=name[len(prefix):]
        check_path(name)
        f=root/name
        need(name not in seen and f.resolve()==f and f.is_file() and sha(f.read_bytes())==digest,'HASH_MISMATCH')
        seen.add(name)
    files={f.relative_to(root).as_posix() for f in root.rglob('*')
           if f.is_symlink() or (f.is_file() and f.name!='.DS_Store')}
    need(files-{DIGEST}==seen and {PROFILE,client_archive(root)}<=seen,'UNEXPECTED_CLIENT_FILES')
    return seen

def package(path):
    need(path is not None,'CLIENT_REQUIRED')
    root=Path(path).expanduser().resolve()
    checksum(root)
    info=json.loads((root/PROFILE).read_bytes())
    need(info['schema']==2 and isinstance(info['demo'],bool) and
         re.fullmatch('[0-9a-f]{32}',info['environment']) and set(info['routes']) in (set(ROUTES),{'vps'},{'residential'}),'PROFILE_INVALID')
    bundle=client_archive(root)
    for name,inner in ((bundle,ARCHIVES[bundle]),('CageProjects-Windows.zip','CageProjects/')):
        if name!=bundle and not (root/name).exists():continue
        with zipfile.ZipFile(root/name) as z:
            names=z.namelist()
            need(len(names)==len(set(x.casefold() for x in names)) and
                 sum(f.file_size for f in z.infolist())<100_000_000,'ARCHIVE_INVALID')
            for f in z.infolist():
                check_path(f.filename)
                need(f.filename.startswith(inner) and not stat.S_ISLNK(f.external_attr>>16),'UNSAFE_PATH')
            need(json.loads(z.read(inner+PROFILE))==info,'PROFILE_MISMATCH')
    app=root/'CageDesk.app'
    if app.exists():
        need(json.loads((app/'Contents/Resources'/PROFILE).read_bytes())==info,'PROFILE_MISMATCH')
    return root,info

def engine():
    # Do not contact a remote engine, including via Docker contexts.
    address=os.environ.get('DOCKER_HOST')
    need(not (address and os.environ.get('DOCKER_CONTEXT')),'AMBIGUOUS_ENGINE')
    if not address:
        address=docker('context','inspect','--format','{{.Endpoints.docker.Host}}')
    need(address.startswith(('unix:///','npipe:////./pipe/')),'LOCAL_ENGINE_REQUIRED')

def docker(*args,timeout=20):
    result=sp.run(['docker',*args],capture_output=True,timeout=timeout)
    need(result.returncode==0,'DOCKER_UNAVAILABLE')
    return result.stdout.decode().strip()

def instances(info):
    engine()
    names=docker('ps','-a','--filter','label=io.goldcage.environment='+info['environment'],
                 '--filter','label=com.docker.compose.service=net','--format','{{.Names}}')
    return sorted({m[1] for line in names.splitlines() if (m:=re.fullmatch('gch-([0-9a-f]{16})-net-1',line))})

def inspect(info,key):
    need(re.fullmatch('[0-9a-f]{16}',key),'INVALID_INSTANCE')
    roles=['net','lan','desktop']
    group='gch-'+key
    trio=json.loads(docker('inspect','--type','container',*[group+'-'+r+'-1' for r in roles]))
    need(len(trio)==3,'MISSING_CONTAINER')
    for c,role in zip(trio,roles):
        labels=c['Config']['Labels']
        need(labels.get('io.goldcage.environment')==info['environment'] and
             labels.get('com.docker.compose.project')==group and
             labels.get('com.docker.compose.service')==role,'PROFILE_MISMATCH')
        need(c['State']['Running'] and not c['HostConfig']['Privileged'],'CONTAINER_NOT_READY')
    net,lan,desk=trio
    need(all(c['State']['Health']['Status']=='healthy' for c in (net,lan)) and
         desk['HostConfig']['NetworkMode']=='container:'+lan['Id'],'ISOLATION_NOT_READY')
    def env(c):return dict(v.split('=',1) for v in c['Config']['Env'] if '=' in v)
    d=env(desk)
    route=d['GC_ROUTE']
    need(route in info['routes'] and env(net)['GC_ROUTE']==route and valid_user(d['GC_LOGIN']) and
         d['BOX_LOCKED_IP']==info['routes'][route]['exit'],'ROUTE_MISMATCH')
    path=net['Config']['Labels'].get('io.kingfisher.transport','legacy-host-route')
    need(path in ('legacy-host-route','physical-relay'),'UNKNOWN_TRANSPORT')
    if path=='physical-relay':
        mounts=[(c,m) for c in trio for m in c.get('Mounts',[]) if m['Destination']=='/run/kingfisher-relay']
        need(len(mounts)==1 and mounts[0][0] is net and mounts[0][1]['Type']=='bind'
             and mounts[0][1]['RW'] is False,'RELAY_MOUNT_INVALID')
    ports=net['NetworkSettings']['Ports']['3000/tcp']
    need(len(ports)==1 and ports[0]['HostIp']=='127.0.0.1' and 1024<=int(ports[0]['HostPort'])<=65535,
         'NONLOCAL_PORT')
    return dict(instance=key,port=int(ports[0]['HostPort']),user=d['GC_LOGIN'],route=route,
                status='metadata_ok',transport=path),desk['Id']

def check_instance(info,key,probe=False):
    engine()
    row,ident=inspect(info,key)
    if probe:
        need(not info['demo'],'DEMO_ONLY')
        docker('exec',ident,'/bin/bash','/kit/verify.sh',timeout=50)
        need(inspect(info,key)==(row,ident),'INSTANCE_CHANGED')
        row['status']='desktop_probe_ok'
    return row

def install_tree(root,dest,apply):
    # Compare every immutable file before reusing an instance directory.
    need(not dest.is_symlink(),'UNSAFE_PATH')
    dest=dest.resolve()
    need(not dest.is_relative_to(ROOT) and not dest.is_relative_to(root),'SEPARATE_DIRECTORY_REQUIRED')
    resume=dest.exists()
    if resume:need(dest.is_dir() and (dest/PROFILE).is_file(),'DESTINATION_EXISTS')
    bundle=client_archive(root)
    with zipfile.ZipFile(root/bundle) as z:
        items=[]
        for rec in z.infolist():
            name=rec.filename.removeprefix(ARCHIVES[bundle])
            check_path(name)
            file=dest/name
            need(file.resolve()==file,'UNSAFE_PATH')
            if resume:need(file.is_file() and file.read_bytes()==z.read(rec),'INSTANCE_FILES_CHANGED')
            items.append((rec,file))
        if not resume and apply:
            dest.mkdir(mode=0o700,exist_ok=False)
            for rec,file in items:
                file.parent.mkdir(parents=True,exist_ok=True)
                with file.open('xb') as handle:handle.write(z.read(rec))
                if rec.external_attr>>16 & 0o111:file.chmod(0o700)
    return resume

def transport(root):
    bundle=client_archive(root)
    with zipfile.ZipFile(root/bundle) as z:
        return ('physical-relay' if ARCHIVES[bundle]+'bundle/relay.py' in z.namelist()
                else 'legacy-host-route')

def deploy(args,root,info):
    dest=args.directory.expanduser().absolute()
    need(not dest.is_symlink(),'UNSAFE_PATH')
    dest=dest.resolve()
    resume=install_tree(root,dest,False)
    route=args.route
    login=args.user
    if resume:
        need(not any(p.is_symlink() or (p.is_file() and p.stat().st_nlink>1) for p in dest.rglob('*')),
             'UNSAFE_PATH')
        def saved(name):return (dest/('instance.'+name)).read_text().strip()
        if (dest/'instance.id').exists():
            need(saved('environment')==info['environment'] and re.fullmatch('[0-9a-f]{16}',saved('id')),'PROFILE_MISMATCH')
            if (dest/'instance.route').is_file():
                need(not route or route==saved('route'),'ROUTE_MISMATCH')
                route=saved('route')
            need(not login or login==saved('user'),'USER_MISMATCH')
            login=saved('user')
    need(route in ROUTES,'ROUTE_REQUIRED')
    need(route in info['routes'],'ROUTE_UNAVAILABLE')
    need(login is None or valid_user(login),'INVALID_USER')
    plan=dict(status='plan',directory=str(dest),route=route,resume=resume,demo=info['demo'],
              environment=info['environment'],transport=transport(root),hostrun='host user and network')
    if args.permit:
        permit=args.permit.expanduser()
        need(resume and not permit.is_symlink() and permit.is_file() and permit.stat().st_size<=1024
             and re.fullmatch(r'[a-f0-9]{24}\.permit',permit.name),'INVALID_PERMIT')
        fields=(dest/permit.with_suffix('.request').name).read_text().split()
        need(len(fields)==3 and fields[:2]==[info['environment']+':'+route,permit.stem],'REQUEST_MISMATCH')
        need(len(base64.b64decode(permit.read_bytes().strip(),validate=True))==384,'INVALID_PERMIT')
    if not args.apply:return plan
    need(not info['demo'],'DEMO_ONLY')
    need(sys.platform in ('darwin','win32'),'MAC_OR_WINDOWS_REQUIRED')
    engine()
    if resume and (dest/'instance.id').exists():
        group='gch-'+saved('id')
        ids=docker('ps','-aq','--filter','label=com.docker.compose.project='+group).split()
        if ids:
            labels=docker('inspect','--format','{{index .Config.Labels "io.goldcage.environment"}}',*ids)
            need(labels.splitlines()==[info['environment']]*len(ids),'PROFILE_MISMATCH')
    if not resume:install_tree(root,dest,True)
    if args.permit:
        target=dest/permit.name
        if target.exists():need(target.read_bytes()==permit.read_bytes(),'PERMIT_ALREADY_PRESENT')
        else:
            with target.open('xb') as out:out.write(permit.read_bytes())
    if sys.platform=='darwin':
        cmd=['bash','Start.command','agent',route]+([login] if login else [])
    else:
        cmd=['powershell.exe','-NoProfile','-ExecutionPolicy','RemoteSigned','-File','.\\Start.ps1',
             '-Mode','agent','-Route',route]+(['-UserName',login] if login else [])
    r=sp.run(cmd,cwd=dest,capture_output=True,stdin=sp.DEVNULL)
    if r.returncode==3 and b'WAIT_PERMIT' in r.stdout:
        requests=list(dest.glob('*.request'))
        need(len(requests)==1 and re.fullmatch('[a-f0-9]{24}',requests[0].stem) and
             requests[0].read_text().split()[:2]==[info['environment']+':'+route,requests[0].stem],
             'REQUEST_MISMATCH')
        return dict(plan,status='WAIT_PERMIT',request=str(requests[0]))
    need(b'PHYSICAL_RELAY_FAILED' not in r.stderr,'PHYSICAL_RELAY_FAILED')
    need(r.returncode==0,'DEPLOY_FAILED_CHECK_ORIGINAL_DIRECTORY')
    result=check_instance(info,(dest/'instance.id').read_text().strip())
    need(result['transport']==plan['transport'],'TRANSPORT_MISMATCH')
    return dict(result,status='deployed',directory=str(dest))

def project(args,info):
    row,_=inspect(info,args.instance)
    spec=importlib.util.spec_from_file_location('portable',ROOT/'assets/CageDesk/portable.py')
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.PROFILE=info
    if os.name=='nt':mod.BASE=Path(os.environ['LOCALAPPDATA'])/'CageProjects'
    mod.BASE/=info['environment']
    folder=mod.BASE/args.instance
    need(not folder.is_symlink(),'UNSAFE_PATH')
    if args.action=='list':
        desk=mod.Instance(args.instance,folder,row['port'])
        return dict(status='saved_mappings',items=desk.items)
    need(args.path is not None and not args.path.is_symlink(),'PROJECT_REQUIRED')
    path=args.path.expanduser().resolve().as_posix()
    if not args.apply:return dict(status='plan',action=args.action,path=path,readOnly=not args.write)
    need(not info['demo'],'DEMO_ONLY')
    try:
        with mod.lock(args.instance) as locked:
            desk=mod.Instance(args.instance,locked,row['port'])
            items=[i for i in desk.items if i['path']!=path]
            if args.action=='add':items.append(dict(path=path,readOnly=not args.write))
            else:need(len(items)!=len(desk.items),'PROJECT_NOT_FOUND')
            desk.recover()
            desk.apply(items)
            return dict(status='applied',items=desk.items)
    except mod.Error:raise Failure('PROJECT_CHECK_FAILED') from None

def run(args):
    if FULL and args.cmd in ('admin','build','audit-vps','resident'):
        import private_commands
        return private_commands.run(args)
    if args.cmd=='doctor' and not args.client:
        return dict(status='offline',version=VERSION,edition='builder' if FULL else 'client',
                    python=sys.version.split()[0],tools={n:bool(shutil.which(n)) for n in ['docker','openssl','ssh','swiftc','pwsh']})
    root,info=package(args.client)
    if args.cmd=='doctor':
        return dict(status='verified_files',transport=transport(root),environment=info['environment'],demo=info['demo'],routes=sorted(info['routes']),
                    mac=(root/'CageDesk.app').is_dir(),windows=(root/'CageProjects-Windows.zip').is_file())
    if args.cmd=='deploy':return deploy(args,root,info)
    if args.cmd=='client':
        name='CageDesk.app' if args.platform=='mac' else 'CageProjects-Windows.zip'
        src=root/name
        need(src.exists(),'CLIENT_NOT_BUILT')
        if args.apply:
            need(not info['demo'],'DEMO_ONLY')
            need(args.destination and args.destination.name==name and not args.destination.is_symlink()
                 and not args.destination.exists() and not args.destination.resolve().is_relative_to(ROOT),'NEW_DESTINATION_REQUIRED')
            if src.is_dir():shutil.copytree(src,args.destination)
            else:
                with args.destination.open('xb') as out:out.write(src.read_bytes())
        return dict(status='copied' if args.apply else 'plan',source=str(src))
    need(not info['demo'],'DEMO_ONLY')
    if args.cmd=='list':
        rows=[]
        for key in instances(info):
            try:rows.append(inspect(info,key)[0])
            except (Failure,KeyError,TypeError,IndexError,ValueError):rows.append(dict(instance=key,status='unverified'))
        return dict(status='inventory',instances=rows)
    if args.cmd=='verify':return check_instance(info,args.instance,args.probe)
    if args.cmd=='project':
        engine()
        return project(args,info)
    raise Failure('UNKNOWN_COMMAND')

class CLIParser(argparse.ArgumentParser):
    def error(self,message):
        if '--json' in sys.argv[1:]:
            raise Failure('INVALID_ARGUMENTS')
        super().error(message)

def parser():
    p=CLIParser(prog='kingfisher',description='Kingfisher Kit · local by default')
    p.add_argument('--version',action='version',version=VERSION)
    p.add_argument('--json',action='store_true',help='compact JSON (also accepted after the command)')
    sub=p.add_subparsers(dest='cmd',required=True)
    if FULL:
        import private_commands
        private_commands.commands(sub)
    for name,desc in [('doctor','offline tools or client integrity'),('list','read local scoped inventory'),
                      ('verify','inspect a local instance, --probe for active checks'),
                      ('deploy','prepare or resume an isolated instance'),('client','copy client to a new destination'),
                      ('project','list, add or remove project mappings')]:
        c=sub.add_parser(name,help=desc)
        c.add_argument('--client',type=Path,default=os.environ.get('KINGFISHER_CLIENT'))
        if name in ('verify','project'):c.add_argument('--instance',required=True)
        if name in ('deploy','client','project'):c.add_argument('--apply',action='store_true')
        if name=='deploy':
            c.add_argument('--route',choices=ROUTES)
            c.add_argument('--directory',required=True,type=Path)
            c.add_argument('--user')
            c.add_argument('--permit',type=Path)
        if name=='client':
            c.add_argument('--platform',choices=['mac','windows'],required=True)
            c.add_argument('--destination',type=Path)
        if name=='project':
            c.add_argument('action',choices=['list','add','remove'])
            c.add_argument('--path',type=Path)
            c.add_argument('--write',action='store_true')
        if name=='verify':c.add_argument('--probe',action='store_true')
    return p

def main():
    os.umask(0o077)
    use_json='--json' in sys.argv[1:]
    try:
        args=parser().parse_args([x for x in sys.argv[1:] if x!='--json'])
        value=run(args)
        code=3 if value.get('status')=='WAIT_PERMIT' else 0
    except Failure as exc:
        value={'error':str(exc)}
        code=2
    except Exception as exc:
        # Do not echo process arguments, file contents or server replies to an agent.
        value={'error':type(exc).__name__,'command':sys.argv[1] if sys.argv[1] in ('admin','build','verify','deploy','client','project') else 'kingfisher'}
        code=2
    print(json.dumps(value,ensure_ascii=False,indent=None if use_json else 2))
    return code

if __name__=='__main__':
    sys.modules['kingfisher']=sys.modules[__name__]
    sys.exit(main())
