"""Fresh-host installer entry point, packaged as a standalone server-only zipapp."""
import argparse
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

import residential as home

STATE=Path('/var/lib/goldcage-resident')
CONFIG=Path('/etc/claude-egress')
XRAY=Path('/opt/vps-clash/bin/xray')
URL='https://github.com/XTLS/Xray-core/releases/download/v26.11.9/Xray-linux-64.zip'
SHA='b651f7e1d9966ee2c1b1ee1bf8b52c72771824d3065dce96bbc8bcc19ed95f82'
TABLES=('cres','cres_admin','cres_gate')
USERS=('cres-probe','cres-xray')
PIN=Path('/etc/ssh/ssh_host_ed25519_key.pub')

class Stop(Exception):pass

def need(ok,why):
    if not ok:raise Stop(why)

def run(*cmd,timeout=35,optional=False):
    p=subprocess.run(cmd,capture_output=True,timeout=timeout,stdin=subprocess.DEVNULL)
    if optional and p.returncode:return None
    need(not p.returncode,'FAILED_'+Path(cmd[0]).name)
    return p.stdout.decode().strip()

def write(path,data,mode):
    with path.open('xb') as f:
        f.write(data if isinstance(data,bytes) else data.encode())
        os.fchmod(f.fileno(),mode)
        f.flush()
        os.fsync(f.fileno())

def root_check():
    need(sys.platform=='linux' and os.geteuid()==0 and sys.version_info>=(3,10),'LINUX_ROOT_PY310_REQUIRED')
    need(Path('/run/systemd/system').is_dir(),'SYSTEMD_REQUIRED')

def local_pin():
    return ' '.join(PIN.read_text().split()[:2])

def check_input(path,vps):
    need(path and path.is_absolute() and path.resolve()==path and path.is_file()
         and path.stat().st_uid==0 and path.stat().st_mode&0o7777==0o600
         and path.stat().st_nlink==1 and path.stat().st_size<8192,'ROOT_PRIVATE_INPUT_REQUIRED')
    p=json.loads(path.read_bytes())
    need(p.get('VPS_IP')==vps,'TARGET_MISMATCH')
    home.validate(p)
    return p

def network(p):
    ips=json.loads(run('ip','-j','-4','addr','show'))
    return any(i['local']==p['VPS_IP'] and str(ipaddress.ip_interface(i['local']+'/'+str(i['prefixlen'])).network)==p['VPS_NET']
               for iface in ips for i in iface.get('addr_info',[]))

def preflight(p):
    need(platform.machine()=='x86_64' and platform.freedesktop_os_release().get('ID') in ('ubuntu','debian'),'UNSUPPORTED_HOST')
    for name in ('openssl','curl','nft','ss','ip','useradd','getent','systemctl','systemd-analyze','runuser'):
        need(shutil.which(name),'MISSING_'+name)
    need(int(run('systemctl','--version').split()[1])>=249 and PIN.is_file(),'SYSTEMD_OR_HOST_KEY')
    need(network(p),'VPS_NETWORK_MISMATCH')
    for path in (STATE,CONFIG,Path('/'+home.FAST),XRAY.parents[1],Path('/etc/gc-direct'),
                 Path('/etc/vps-clash'),Path('/etc/xray'),Path('/usr/local/etc/xray'),Path('/usr/local/x-ui')):
        need(not os.path.lexists(path) and path.resolve()==path,'EXISTING_INSTALL')
    for base in ('/etc/systemd/system','/lib/systemd/system','/usr/lib/systemd/system','/run/systemd/system'):
        for prefix in ('cres-','gc-direct','vps-clash','x-ui','xray.'):
            need(not any(Path(base).glob(prefix+'*')),'EXISTING_UNITS')
    for user in USERS:
        need(run('getent','passwd',user,optional=True) is None,'ACCOUNT_EXISTS')
    rules=run('nft','list','tables')
    need(not any(line.split()[-1] in TABLES for line in rules.splitlines()),'TABLE_EXISTS')
    ports=set()
    for row in run('ss','-Hlnut').splitlines():
        proto,_,_,_,address,*_=row.split()
        ip,_,port=address.rpartition(':')
        ports.add((proto,port))
        if proto=='tcp' and not (ip.startswith('127.') or ip=='[::1]'):
            need(port==p['SSH_PORT'],'NONEMPTY_HOST')
        if proto=='udp' and ip in ('*','0.0.0.0','[::]'):
            need(port in ('68','546','123','323'),'NONEMPTY_HOST')
    need(('tcp',p['SSH_PORT']) in ports,'SSH_NOT_LISTENING')
    need(not any(port in {p['HOME_PORT'],'19083','19084','19085','19089'} for _,port in ports),'PORT_BUSY')
    return rules

def binary(archive):
    with tempfile.TemporaryDirectory() as tmp:
        if not archive:
            archive=Path(tmp)/'release.zip'
            run('curl','-q','--proto','=https','--proto-redir','=https','-fsSL','--max-time','180',
                '--retry','1',URL,'-o',archive,timeout=375)
        need(archive.is_file() and archive.stat().st_size<100_000_000,'XRAY_ARCHIVE_REQUIRED')
        data=archive.read_bytes()
        need(hashlib.sha256(data).hexdigest()==SHA,'XRAY_SHA256_MISMATCH')
        import io
        with zipfile.ZipFile(io.BytesIO(data)) as z:return z.read('xray')

def stage(files,exe):
    XRAY.parents[1].mkdir(mode=0o755)
    XRAY.parent.mkdir(mode=0o755)
    for path in (XRAY.parents[1],XRAY.parent):path.chmod(0o755)
    write(XRAY,exe,0o755)
    CONFIG.mkdir(mode=0o700)
    lib=Path('/'+home.FAST).parent
    if not lib.exists():
        lib.mkdir()
        lib.chmod(0o755)
    for name,text in files.items():
        mode=0o700 if name==home.R+'monitor' else 0o600 if name.startswith(home.R) else 0o644
        write(Path('/')/name,text,mode)
    (CONFIG/'current.json').symlink_to('front.json')
    for name in ('front.json','probes.json'):run(XRAY,'run','-test','-c',CONFIG/name)
    for user in USERS:
        run('useradd','--system','--no-create-home','--shell','/usr/sbin/nologin',user)
    for name in ('filter','admin','guard'):run('nft','-c','-f',CONFIG/(name+'.nft'))
    run('systemd-analyze','verify',*('/'+home.U+n for n in home.UNITS))
    run('systemctl','daemon-reload')

def route(port):
    try:
        ts,r,g=Path('/run/cres-fast/valid').read_text().split()
        if r in ('primary','backup') and 0<=time.monotonic()-float(ts)<7.8 and g.isdigit():
            if run('nft','get','element','inet','cres_gate','valid','{',port,'}',optional=True) is not None:return r
    except (OSError,ValueError):pass
    return 'blocked'

def check_upstreams(p):
    for name in ('primary','backup'):
        for host in ('api.ipify.org','checkip.amazonaws.com'):
            value=run('curl','-q','-K',CONFIG/('probe-'+name),'--noproxy','','--proto','=https',
                      '-fsS','--max-time','3.5','--max-filesize','128','-w',' %{http_code}','https://'+host+'/')
            need(value.split()==[p['HOME_IP'],'200'],'UPSTREAM_CHECK_'+name)

def unit_states():
    return {u:run('systemctl','is-active',u,optional=True)=='active' for u in home.UNITS}

def verify(p):
    need(all(unit_states().values()),'SERVICE_INACTIVE')
    need(route(p['HOME_PORT'])!='blocked','LEASE_CLOSED')
    lines=run('ss','-Hlnut').splitlines()
    for port in ('19083','19084','19085','19089',p['HOME_PORT']):
        addr=p['VPS_IP'] if port==p['HOME_PORT'] else '127.0.0.1'
        listeners=[row.split()[4] for row in lines if row.split()[4].endswith(':'+port)]
        need(listeners==[addr+':'+port],'UNEXPECTED_LISTENER')
    run('runuser','-u','nobody','--','/usr/bin/python3','-IB','-c',
        'import socket,errno,sys;s=socket.socket();s.settimeout(2);sys.exit(0 if s.connect_ex(("127.0.0.1",19089)) in (errno.ECONNREFUSED,errno.EACCES) else 1)')
    need('meta skuid != 0 reject' in run('nft','list','table','inet','cres_admin'),'API_GUARD')
    need(p['CLIENT_IP'] in run('nft','list','table','inet','cres_gate'),'SOURCE_GUARD')

def activate(p):
    run('systemctl','start',*home.UNITS[:4])
    time.sleep(1)
    check_upstreams(p)
    run('systemctl','start',*home.UNITS[4:6])
    deadline=time.monotonic()+35
    while route(p['HOME_PORT'])=='blocked':
        need(time.monotonic()<deadline,'NO_VALIDATED_ROUTE')
        time.sleep(.25)
    run('systemctl','start',home.UNITS[-1])
    time.sleep(1)
    verify(p)
    run('systemctl','enable',*home.UNITS)
    need(all(run('systemctl','is-enabled',u)=='enabled' for u in home.UNITS),'NOT_ENABLED')

def deactivate():
    # Keep all packet filters until the listeners are demonstrably stopped.
    for u in reversed(home.UNITS):
        run('systemctl','stop',u)
        need(run('systemctl','show',u,'-p','ActiveState','--value') in ('inactive','failed'),'STILL_ACTIVE')
    run('systemctl','disable',*home.UNITS)
    for t in reversed(TABLES):
        if run('nft','list','table','inet',t,optional=True) is not None:
            run('nft','delete','table','inet',t)

def install(p,archive):
    before=preflight(p)
    files,public=home.generate(p,local_pin())
    run('openssl','s_client','-connect',p['TARGET_IP']+':443','-servername',p['FRONT_SNI'],
        '-verify_hostname',p['FRONT_SNI'],'-verify_return_error','-tls1_3','-brief',timeout=12)
    exe=binary(archive)
    need(preflight(p)==before,'HOST_CHANGED')
    STATE.mkdir(mode=0o700)
    write(STATE/'baseline.tables',before,0o600)
    write(STATE/'target.json',json.dumps({k:p[k] for k in ('VPS_IP','VPS_NET','HOME_PORT','CLIENT_IP')}),0o600)
    stage(files,exe)
    write(STATE/'units.json',json.dumps({name:hashlib.sha256(files[home.U+name].encode()).hexdigest()
                                        for name in home.UNITS}),0o600)
    try:
        activate(p)
        write(STATE/'public.json',json.dumps(public,sort_keys=True)+'\n',0o600)
    except BaseException:
        deactivate()
        raise
    return dict(status='installed',public=str(STATE/'public.json'),route=route(p['HOME_PORT']),services=len(home.UNITS))

def owned(vps):
    need(STATE.is_dir() and STATE.resolve()==STATE and STATE.stat().st_uid==0 and STATE.stat().st_mode&0o077==0,'UNKNOWN_INSTALL')
    p=json.loads((STATE/'target.json').read_bytes())
    need(p['VPS_IP']==vps and network(p),'TARGET_MISMATCH')
    digests=json.loads((STATE/'units.json').read_bytes())
    for u in home.UNITS:
        path=Path('/'+home.U+u)
        need(path.resolve()==path and hashlib.sha256(path.read_bytes()).hexdigest()==digests[u],'UNIT_CHANGED')
        need(run('systemctl','show',u,'-p','FragmentPath','--value')==str(path) and
             not run('systemctl','show',u,'-p','DropInPaths','--value'),'OVERRIDDEN_UNIT')
    return p

def measure(p,seconds,apply):
    from resident_stats import report
    need(seconds is not None and 60<=seconds<=86400,'SECONDS_60_TO_86400')
    marker=Path('/run/cres-measure')
    need(not marker.exists() and not marker.is_symlink(),'MEASURE_BUSY')
    service='cres-fast.service'
    def invocation():
        need(run('systemctl','is-active',service)=='active','SCHEDULER_DOWN')
        ident=run('systemctl','show',service,'-p','InvocationID','--value')
        need(len(ident)==32 and all(c in '0123456789abcdef' for c in ident),'MISSING_INVOCATION')
        return ident
    ident=invocation()
    if not apply:return dict(status='plan',action='measure',vps=p['VPS_IP'],seconds=seconds)
    # This flag only enables timing logs for already scheduled successful probes.
    import signal
    def interrupted(*_):raise Stop('MEASURE_INTERRUPTED')
    for sig in (signal.SIGHUP,signal.SIGTERM):signal.signal(sig,interrupted)
    with marker.open('xb') as flag:
        inode=os.fstat(flag.fileno()).st_ino
        try:
            start=time.monotonic()
            time.sleep(seconds)
            end=time.monotonic()
        finally:
            if marker.is_file() and not marker.is_symlink() and marker.stat().st_ino==inode:
                marker.unlink()
    need(invocation()==ident,'SCHEDULER_RESTARTED')
    run('journalctl','--sync')
    lines=run('journalctl','-b','-o','cat','--no-pager','_SYSTEMD_INVOCATION_ID='+ident,
              '--since',f'{seconds+30} seconds ago',timeout=90)
    def window():
        for line in lines.splitlines():
            if not line.startswith('{'):continue
            try:stamp=float(json.loads(line)['mono'])
            except (KeyError,ValueError,TypeError):continue
            if start<=stamp<end:yield line
    try:stats=report(window())
    except ValueError:raise Stop('NO_PROBE_SAMPLES')
    stats.update(requested_s=seconds,route=route(p['HOME_PORT']))
    if stats['span_s']<seconds-10 or stats['max_periodic_gap_s']>10 or stats['invalid']:
        stats['status']='incomplete'
    return stats


def main():
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument('action',choices=('example','selftest','preflight','install','status','verify','rollback','measure'))
    parser.add_argument('--params',type=Path)
    parser.add_argument('--vps')
    parser.add_argument('--archive',type=Path)
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--probe',action='store_true')
    parser.add_argument('--seconds',type=int)
    args=parser.parse_args()
    need(args.seconds is None or args.action=='measure','UNEXPECTED_SECONDS')
    need(args.action!='measure' or not (args.params or args.archive),'UNEXPECTED_MEASURE_INPUT')
    need(not args.probe or args.action=='verify','UNEXPECTED_PROBE')
    need(not args.apply or args.action in ('install','rollback','measure'),'UNEXPECTED_APPLY')
    if args.action=='example':return home.example()
    if args.action=='selftest':
        from resident_test import selftest
        return selftest()
    root_check()
    need(args.vps,'VPS_REQUIRED')
    if args.action in ('preflight','install'):
        p=check_input(args.params,args.vps)
        if args.apply:return install(p,args.archive)
        preflight(p)
        home.generate(p,local_pin())
        return dict(status='plan',vps=args.vps,source=p['CLIENT_IP'],port=p['HOME_PORT'],services=home.UNITS)
    p=owned(args.vps)
    if args.action=='measure':return measure(p,args.seconds,args.apply)
    if args.action=='verify':
        verify(p)
        if args.probe:
            public=json.loads((STATE/'public.json').read_bytes())
            check_upstreams(public)
        return dict(status='verified',route=route(p['HOME_PORT']),dual_probe=args.probe)
    if args.action=='rollback':
        if not args.apply:return dict(status='plan',action='disable',vps=args.vps)
        deactivate()
        return dict(status='disabled',files='retained')
    return dict(status='snapshot',services=unit_states(),route=route(p['HOME_PORT']))

if __name__=='__main__':
    os.umask(0o077)
    os.environ['PATH']='/usr/sbin:/usr/bin:/sbin:/bin'
    try:print(json.dumps(main(),sort_keys=True,indent=2))
    except Stop as exc:raise SystemExit(str(exc))
    except ValueError as exc:
        # render validates against exact field allowlists. Never echo parser data.
        if str(exc).startswith('invalid field: ') and str(exc)[15:] in home.INPUT|home.PUBLIC:
            raise SystemExit('INVALID_FIELD_'+str(exc)[15:])
        raise SystemExit('INVALID_INPUT_OR_TEMPLATE')
    except Exception as exc:raise SystemExit('Resident operation failed: '+type(exc).__name__)
