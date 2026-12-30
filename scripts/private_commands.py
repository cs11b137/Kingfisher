"""Operations present only in the private edition."""
import ast
import json
import os
import re
import subprocess as sp
import sys
from pathlib import Path

from kingfisher import ROOT, ROUTES, package, need, client_archive, LEGACY_BUNDLE

def manager_dir(root,route):
    import assemble
    if client_archive(root/'client')==LEGACY_BUNDLE:
        folder={'residential':'GoldCage-Admin','vps':'VPS-Direct-Admin'}[route]
    else:
        folder=assemble.ROUTES[route][1]
    return root/'private'/folder

def admin(args):
    root=args.build.expanduser().resolve()
    _,info=package(root/'client')
    need(not info['demo'],'DEMO_ONLY')
    need(args.route in info['routes'],'ROUTE_UNAVAILABLE')
    tool=manager_dir(root,args.route)/'manage.py'
    need(tool.is_file() and tool.resolve()==tool and
         (info['environment']+':'+args.route) in tool.read_text(),'MANAGER_MISMATCH')
    command=[sys.executable,'-IB',str(tool),args.action]
    if args.action=='grant':
        need(args.request is not None and not args.request.is_symlink(),'REQUEST_REQUIRED')
        command.append(str(args.request.expanduser().resolve()))
    if args.action=='revoke':
        need(args.id and re.fullmatch('[a-f0-9]{24}',args.id),'ID_REQUIRED')
        command.append(args.id)
    if not args.apply:return dict(status='plan',action=args.action,route=args.route)
    result=sp.run(command,stdout=sp.PIPE)
    need(result.returncode==0,'MANAGER_FAILED')
    if args.action=='list':
        return dict(status='ok',seats=re.findall(r'(?m)^[a-f0-9]{24}$',result.stdout.decode()))
    if args.action=='grant':return dict(status='granted',permit=str(args.request.with_suffix('.permit')))
    return dict(status='revoked',id=args.id)

def audit_vps(args):
    root=args.build.expanduser().resolve()
    _,info=package(root/'client')
    if not args.connect:
        return dict(status='plan',action='read-only',environment=info['environment'],demo=info['demo'])
    need(not info['demo'],'DEMO_ONLY')
    route=next(iter(info['routes']))
    manager=manager_dir(root,route)
    pins=manager/'known_hosts'
    source=manager/'manage.py'
    need(source.resolve()==source and pins.resolve()==pins,'UNSAFE_PATH')
    assignment=next(s for s in source.read_text().splitlines() if s.startswith('CONFIG = '))
    cfg=ast.literal_eval(assignment.partition(' = ')[2])
    need(cfg['scope']==info['environment']+':'+route and cfg['host']==info['server']
         and not cfg['demo'] and 0<int(cfg['port'])<=65535,'MANAGER_MISMATCH')
    cmd=['ssh','-F','/dev/null','-o','StrictHostKeyChecking=yes','-o','ClearAllForwardings=yes',
         '-o','ForwardAgent=no','-o','UserKnownHostsFile="'+str(pins)+'"','-o','GlobalKnownHostsFile=/dev/null',
         '-o','HostKeyAlgorithms=ssh-ed25519','-o','ConnectTimeout=15','-p',cfg['port'],
         'root@'+cfg['host'],'python3 -B -']
    mode=b'DIRECT_ONLY=True\n' if 'residential' not in info['routes'] else b''
    if set(info['routes'])=={'residential'}:mode=b'HOME_ONLY=True\n'
    result=sp.run(cmd,input=mode+(ROOT/'scripts/audit_vps.py').read_bytes(),stdout=sp.PIPE,timeout=120)
    need(result.returncode==0,'VPS_AUDIT_INCOMPLETE')
    return dict(status='snapshot',snapshot=json.loads(result.stdout))

def run(args):
    if args.cmd=='resident':
        if args.action=='report':
            from resident_stats import report
            need(args.output is None and args.log and not args.log.is_symlink()
                 and args.log.is_file() and args.log.stat().st_size<=128*1024**2,'JOURNAL_FILE_REQUIRED')
            with args.log.open(encoding='utf-8') as log:
                try:return report(log)
                except ValueError:need(False,'INVALID_PROBE_LOG')
        need(args.log is None,'UNEXPECTED_LOG')
        import resident_bundle
        if args.action=='selftest':
            need(args.output is None,'UNEXPECTED_OUTPUT')
            from resident_test import selftest
            return selftest()
        need(args.output,'OUTPUT_REQUIRED')
        return resident_bundle.export(args.output.expanduser())
    if args.cmd=='build':
        import assemble
        if args.demo or args.example:
            params=assemble.example()
            if args.residential_only:
                import residential
                _,params=residential.generate(residential.example(),params['SSH_HOST_KEY'],demo=True)
            if args.vps_only:
                keys=assemble.SSH | {'VPS_IP','VPS_NET','DIRECT_PORT','DIRECT_UID','DIRECT_PRIVATE','DIRECT_SHORT','INTERFACE','FRONT_SNI','TARGET_IP'}
                params={k:v for k,v in params.items() if k in keys}
        if args.example:return params
        need(args.output,'OUTPUT_REQUIRED')
        if args.params:
            path=args.params.expanduser()
            need(not path.is_symlink() and path.is_file() and not path.resolve().is_relative_to(ROOT)
                 and (os.name=='nt' or path.stat().st_mode&0o077==0),'PRIVATE_PARAMS_REQUIRED')
            params=json.loads(path.read_bytes())
        result=assemble.assemble(params,args.output.expanduser(),demo=args.demo,mac=args.mac,direct=args.vps_only,home=args.residential_only)
        return dict(status='staged',demo=args.demo,environment=result['environment'],output=str(args.output))
    if args.cmd=='admin':return admin(args)
    if args.cmd=='audit-vps':return audit_vps(args)


def commands(sub):
    b=sub.add_parser('build',help='stage an environment in a new directory')
    modes=b.add_mutually_exclusive_group(required=True)
    modes.add_argument('--example',action='store_true')
    modes.add_argument('--demo',action='store_true')
    modes.add_argument('--params',type=Path)
    b.add_argument('--output',type=Path)
    routes=b.add_mutually_exclusive_group()
    routes.add_argument('--residential-only',action='store_true',help='use the new VPS public.json, no server secrets')
    r=sub.add_parser('resident',help='offline residential bootstrap and failover checks')
    r.add_argument('action',choices=['export','selftest','report'])
    r.add_argument('--log',type=Path)
    r.add_argument('--output',type=Path)
    routes.add_argument('--vps-only',action='store_true',help='build only the direct endpoint and client')
    b.add_argument('--mac',action='store_true')
    v=sub.add_parser('audit-vps',help='preview a read-only snapshot, --connect to use pinned SSH')
    v.add_argument('--build',type=Path,required=True)
    v.add_argument('--connect',action='store_true')
    a=sub.add_parser('admin',help='use a trusted private build, no SSH until --apply')
    a.add_argument('action',choices=['list','grant','revoke'])
    a.add_argument('--route',required=True,choices=ROUTES)
    a.add_argument('--build',type=Path,required=True)
    a.add_argument('--request',type=Path)
    a.add_argument('--id')
    a.add_argument('--apply',action='store_true')
