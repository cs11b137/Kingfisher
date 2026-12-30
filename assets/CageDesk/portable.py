"""Local project operations for CageDesk and standalone CageProjects."""
import contextlib
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unicodedata
import uuid

HOME = Path.home()
ROOT = '/workspace/code'
BASE = HOME/'Library/Application Support/CageDesk/managed'
PROFILE_FILE = Path(__file__).with_name('GoldCage.json')
PROFILE = json.loads(PROFILE_FILE.read_text()) if PROFILE_FILE.is_file() else None
if PROFILE is not None:
    if PROFILE['schema'] != 2 or not re.fullmatch('[a-f0-9]{32}',PROFILE['environment']):
        raise ValueError('Invalid GoldCage profile')
    BASE = BASE/PROFILE['environment']


def route_matches(trio,key):
    route=env(trio[2])['GC_ROUTE']
    actual=env(trio[2])['BOX_LOCKED_IP']
    labels=[c['Config']['Labels'] for c in trio]
    if PROFILE is None:
        if any('io.goldcage.environment' in row for row in labels):
            return False
        return json.loads(Path(__file__).with_name('legacy_routes.json').read_text()).get(route)==actual
    return (route in ('residential','vps') and route in PROFILE['routes'] and PROFILE['routes'][route]['exit']==actual
            and all(row.get('io.goldcage.environment')==PROFILE['environment']
                    and row.get('com.docker.compose.project')=='gch-'+key
                    and row.get('com.docker.compose.service')==role
                    for row,role in zip(labels,('net','lan','desktop'))))


class Error(Exception):
    pass


def check(ok, msg):
    if not ok:
        raise Error(msg)


def docker(*args, timeout=40, payload=b''):
    p = subprocess.run(['docker', *args], input=payload, capture_output=True, timeout=timeout)
    check(not p.returncode, 'Docker 操作失败。请核对本机引擎、目录权限和挂载能力。')
    return p.stdout.decode('utf-8').strip()


def local_engine():
    endpoint = os.environ.get('DOCKER_HOST') or docker('context','inspect','--format','{{.Endpoints.docker.Host}}')
    check(endpoint.startswith(('unix:///', 'npipe:////./pipe/')), '仅支持本机 Linux 容器引擎。')
    check(not os.environ.get('DOCKER_CONTEXT') or not os.environ.get('DOCKER_HOST'), '请勿混用 Docker 上下文。')


def atomic(p, text):
    fd, name = tempfile.mkstemp(dir=p.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, p)
    finally:
        Path(name).unlink(missing_ok=True)


@contextlib.contextmanager
def lock(key):
    check(re.fullmatch('[a-f0-9]{16}',key), '实例编号无效。')
    folder = BASE / key
    for p in (BASE, folder):
        p.mkdir(mode=0o700,parents=True,exist_ok=True)
        check(p.resolve()==p, '实例记录目录不能是链接。')
    with (folder/'lock').open('a+b') as f:
        if os.name == 'nt':
            import msvcrt
            if not f.tell():
                f.write(b'0')
                f.flush()
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
        yield folder


def find_port(port):
    names = docker('ps','--filter','label=io.goldcage.projects=v2','--format','{{.Names}}').splitlines()
    for name in names:
        match = re.fullmatch(r'gch-([a-f0-9]{16})-desktop-1',name)
        if match and docker('ps','--filter','name=^/gch-'+match[1]+'-net-1$','--format','{{.Ports}}').find(f'127.0.0.1:{port}->3000/tcp')>=0:
            return match[1]


def spec(path, dst, *opts):
    buf = io.StringIO()
    csv.writer(buf,lineterminator='').writerow(['type=bind','src='+str(path),'dst='+dst,*opts])
    return buf.getvalue()


# A short-lived offline helper. The Desktop engine does not propagate bind
# mounts, so clone only /source and address the chosen desktop by immutable ID.
# No host PID namespace, Docker socket, application code or shell in the helper.
HELPER = r"""
import ctypes as C, errno, os, sys
lib=C.CDLL(None,use_errno=True)
def call(ret):
    if ret<0:
        print('BUSY' if C.get_errno()==errno.EBUSY else 'UNAVAILABLE')
        sys.exit(0)
    return ret
mode,op,leaf=sys.argv[1:]
if '/' in leaf or leaf in ('','.','..'):
    sys.exit(2)
flags=os.O_PATH|os.O_NOFOLLOW|os.O_DIRECTORY
if mode=='rprivate':
    ns=os.open('/proc/1/ns/mnt',os.O_RDONLY)
    if op=='add':
        # open_tree(OPEN_TREE_CLONE | O_CLOEXEC)
        source=call(lib.syscall(428,-100,b'/source',1|os.O_CLOEXEC))
    call(lib.setns(ns,0x20000))
    root=b'/proc/1/root/workspace/code'
else:
    root=b'/bus'
parent=os.open(root,flags)
dest=b'/proc/self/fd/%d/'%parent+os.fsencode(leaf)
if op=='remove':
    call(lib.umount2(dest,8)) # UMOUNT_NOFOLLOW, never lazy or forced
else:
    fd=os.open(dest,flags)
    ref=b'/proc/self/fd/%d'%fd
    if os.listdir(ref) or os.lstat(dest).st_ino!=os.fstat(fd).st_ino:
        sys.exit(2)
    if mode=='rprivate':
        # move_mount with both endpoints pinned, no path lookup after validation.
        call(lib.syscall(429,source,b'',fd,b'',4|64))
    else:
        call(lib.mount(b'/source',ref,None,4096,None))
print('OK')
"""


def helper_args(d, item, add):
    args = ['run','--rm','--pull','never','--network','none','--read-only',
            '--security-opt','no-new-privileges','--pids-limit','16','--cap-add','SYS_ADMIN']
    if d.mode=='rslave':
        args += ['--cap-drop','ALL','--mount',spec(d.workspace,'/bus','bind-propagation=rshared')]
    else:
        args += ['--cap-drop','NET_RAW','--pid','container:'+d.desktop['Id']]
    if add:
        args += ['--mount',spec(Path(item['path']),'/source',*(['readonly'] if item['readOnly'] else []))]
    return args+['--entrypoint','/usr/bin/python3',d.desktop['Image'],'-I','-c',HELPER,
                 d.mode, 'add' if add else 'remove',Path(item['path']).name]


def overlap(a,b):
    a,b=(unicodedata.normalize('NFC',p.as_posix()).casefold().rstrip('/')+'/' for p in (a,b))
    return a.startswith(b) or b.startswith(a)


def validate(items, known, workspace, config=None):
    seen=set()
    sources=[]
    blocked=[BASE,workspace]+[HOME/x for x in ('.ssh','.gnupg','.aws','.docker','Library','AppData','.config','.codex')]
    if config:
        blocked.append(config)
    for row in items:
        check(set(row)=={'path','readOnly'} and type(row['readOnly']) is bool,'项目权限无效。')
        p=Path(row['path'])
        check(p.is_absolute() and p.as_posix()==row['path'] and p.is_dir() and p.resolve()==p
              and not any(ord(c)<32 or c=='=' for c in str(p)), '项目路径不存在、包含链接或不支持的字符。')
        if os.name=='nt':
            check(re.fullmatch('[A-Za-z]:',p.drive) and len(p.parts)>1,'请选择本机磁盘上的项目。')
        else:
            check(HOME in p.parents or (Path('/Volumes') in p.parents and len(p.parts)>3),
                  '请选择用户目录或本地数据盘中的项目。')
        check(p!=HOME and not any(overlap(p,x) for x in blocked+sources)
              and p not in [HOME/x for x in ('Desktop','Downloads','Documents','code')]
              and not any(re.fullmatch(r'.+-workspace(-[0-9a-f]{16})?',x) for x in p.parts),
              '不能映射整个用户目录、其他工作区、敏感目录或重叠项目。')
        name=unicodedata.normalize('NFC',p.name).casefold()
        dest=workspace/p.name
        check(name not in seen and not dest.is_symlink() and (not dest.exists() or
              (row['path'] in known and dest.is_dir() and dest.resolve()==dest and not any(dest.iterdir()))),
              '项目同名或挂载点已有内容，未覆盖。')
        seen.add(name)
        sources.append(p)


def inventory(raw):
    result={}
    for line in raw.splitlines():
        fields=line.split()
        dest=re.sub(r'\\([0-7]{3})',lambda m:chr(int(m[1],8)),fields[4])
        if dest.startswith(ROOT+'/'):
            name=dest[len(ROOT)+1:]
            check(name and '/' not in name and name not in result,'检测到未知的嵌套挂载。')
            result[name]='ro' in fields[5].split(',')
    return result


def by_name(items):
    return {Path(i['path']).name:i for i in items}


def flags(items):
    return {leaf:item['readOnly'] for leaf,item in by_name(items).items()}


PUBLISH = """
import os, sys, tempfile
base='/run/gc-projects'
fd,path=tempfile.mkstemp(dir=base)
try:
    with os.fdopen(fd,'wb') as out:
        out.write(sys.stdin.buffer.read())
    os.replace(path,base+'/paths')
finally:
    if os.path.exists(path):
        os.unlink(path)
"""


class Instance:
    def __init__(self,key,folder,port=None):
        self.key=key
        self.folder=folder
        self.names=['gch-'+key+'-'+x+'-1' for x in ('net','lan','desktop')]
        self.trio=self.inspect()
        net,lan,d=self.trio
        self.desktop=d
        labels=d['Config']['Labels']
        self.user=env(d)['GC_LOGIN']
        self.workspace=Path(labels['io.goldcage.workspace'])
        self.mode=labels['io.goldcage.mode']
        stored=net['NetworkSettings']['Ports']['3000/tcp']
        self.port=port or int(stored[0]['HostPort'])
        check(stored==[dict(HostIp='127.0.0.1',HostPort=str(self.port))] and
              all(c['State']['Running'] for c in self.trio) and
              all(c['State']['Health']['Status']=='healthy' for c in (net,lan)) and
              d['HostConfig']['NetworkMode']=='container:'+lan['Id'] and
              env(net)['GC_ROUTE']==env(d)['GC_ROUTE'] and
              route_matches(self.trio,key), '网关、端口或线路不匹配。')
        check(labels['io.goldcage.projects']=='v2' and self.mode in ('rslave','rprivate')
              and re.fullmatch('[a-z][a-z0-9]{2,23}',self.user) and
              self.workspace in (HOME/(self.user+'-workspace'),HOME/(self.user+'-workspace-'+key))
              and self.workspace.resolve()==self.workspace and self.workspace.is_dir(),'工作目录或实例错误。')
        binds={m['Destination']:m for m in d['Mounts'] if m['Type']=='bind'}
        hc=d['HostConfig']
        check(not hc['Privileged'] and not hc['CapAdd'] and hc.get('PidMode','') in ('','private')
              and 'NET_RAW' in {v.removeprefix('CAP_') for v in (hc.get('CapDrop') or [])} and binds[ROOT]['Propagation']==self.mode
              and {k for k,m in binds.items() if m['RW']}=={ROOT}
              and '/run/gc-projects' in (hc.get('Tmpfs') or {}) and '/run/gc-projects' not in binds and '/var/run/docker.sock' not in binds,
              '桌面权限或挂载异常。')
        def matches(dest, src):
            value=binds[dest]['Source']
            forms={src.as_posix()}
            if os.name=='nt':
                suffix='/'+src.drive[0].lower()+src.as_posix()[2:]
                forms.update(prefix+suffix for prefix in ('/run/desktop/mnt/host','/host_mnt',''))
            else:
                forms.add('/host_mnt'+src.as_posix())
            return Path(value)==src or value in forms
        check(matches(ROOT,self.workspace),'挂载来源不符。')
        # Never expose the instance's deployment directory as a project.
        self.config=Path(binds['/kit/session.sh']['Source']).parent.parent
        if os.name=='nt':
            raw=binds['/kit/session.sh']['Source']
            match=re.fullmatch(r'(?:/run/desktop/mnt/host|/host_mnt)?/([A-Za-z])(/.*)',raw)
            if match:
                self.config=Path(match[1]+':'+match[2]).parent.parent
        elif str(self.config).startswith('/host_mnt/'):
            self.config=Path(str(self.config)[9:])
        check(self.config.is_absolute() and (self.config/'instance.id').read_text().strip()==key,
              '无法确认部署目录或实例身份。')
        if PROFILE:
            check((self.config/'instance.environment').read_text().strip()==PROFILE['environment']
                  and (self.config/'instance.route').read_text().strip()==env(d)['GC_ROUTE']
                  and (self.config/'instance.user').read_text().strip()==self.user,
                  '环境、线路或用户名已改变。')
        self.store=folder/'projects.json'
        self.journal=folder/'pending'
        self.items=json.loads(self.store.read_text(encoding='utf8')) if self.store.exists() else []
        self.version=hashlib.sha256((d['Id']+json.dumps(self.items)).encode()).hexdigest()

    def inspect(self):
        return json.loads(docker('inspect','--type','container',*self.names))

    def run(self,*args):
        return docker('exec','-u',self.user,self.desktop['Id'],*args)

    def live(self):
        return inventory(self.run('cat','/proc/self/mountinfo'))

    def verify(self,items):
        check(self.live()==flags(items),'项目或实际权限不匹配。')
        for a,b in zip(self.trio,self.inspect()):
            check(a['Id']==b['Id'] and a['State']['StartedAt']==b['State']['StartedAt'] and
                  b['State']['Running'],'容器状态发生变化。')
        paths=by_name(items)
        data=''.join(name+'\t'+row['path']+'\n' for name,row in paths.items())
        # Only runtime translations reach the container. No host settings bind.
        if len(data.encode())>400000:
            raise Error('项目路径表过大。')
        docker('exec','-i','-u',self.user,self.desktop['Id'],'/usr/bin/python3','-I','-c',PUBLISH,
               payload=data.encode('utf-8'))
        expected=[i['path'] for i in items]+[self.workspace.as_posix()]
        for _ in range(6):
            actual=self.run('hostrun','--path',*[ROOT+'/'+n for n in paths],ROOT).splitlines()
            if [Path(x) for x in actual]==[Path(x) for x in expected]:
                return
            time.sleep(.3)
        raise Error('hostrun 项目路径校验失败。')

    def change(self,item,add):
        result=docker(*helper_args(self,item,add))
        check(result!='BUSY','项目被占用，请关闭文件并让终端退出目录后重试。')
        check(result=='OK','引擎拒绝动态挂载，未降低隔离或切换为静态共享。')

    def sync(self,items,known):
        current=self.live()
        desired=flags(items)
        previous=by_name(known)
        check(set(current)<=set(previous),'发现未登记的挂载，请核对。')
        for name,ro in current.items():
            if desired.get(name)!=ro:
                self.change(previous[name],False)
                check(name not in self.live(),'卸载未生效。')
        for name,row in by_name(items).items():
            if current.get(name)==row['readOnly']:
                continue
            point=self.workspace/name
            point.mkdir(mode=0o700,exist_ok=True)
            check(point.resolve()==point and not any(point.iterdir()),'挂载点被占用。')
            self.change(row,True)
        self.verify(items)

    def tidy(self,known,keep):
        for name in set(by_name(known))-set(by_name(keep)):
            if name not in ('','.','..'):
                with contextlib.suppress(OSError):
                    (self.workspace/name).rmdir()

    def recover(self):
        pending=json.loads(self.journal.read_text(encoding='utf8')) if self.journal.exists() else []
        validate(self.items,{i['path'] for i in self.items},self.workspace,self.config)
        self.sync(self.items,self.items+pending)
        self.tidy(pending,self.items)
        self.journal.unlink(missing_ok=True)

    def apply(self,items):
        known=self.items+items
        validate(items,{i['path'] for i in self.items},self.workspace,self.config)
        old=by_name(self.items)
        for name,row in by_name(items).items():
            check(name not in old or old[name]['path']==row['path'],'请先取消原同名项目，再添加。')
        if items==self.items:
            return
        atomic(self.journal,json.dumps(known))
        try:
            self.sync(items,known)
            atomic(self.store,json.dumps(items))
        except Exception as exc:
            try:
                self.sync(self.items,known)
                self.tidy(items,self.items)
                self.journal.unlink()
            except Exception:
                raise Error('未能恢复全部映射，请关闭占用程序并执行 restore。') from exc
            raise Error((str(exc) if isinstance(exc,Error) else '变更失败。')+' 原映射已恢复。')
        self.tidy(self.items,items)
        self.journal.unlink()
        self.items=items

    def probe(self):
        # Never publish test entries in the saved project list.
        with tempfile.TemporaryDirectory(prefix='gc-check-',dir=HOME) as tmp:
            src=Path(tmp)
            token=uuid.uuid4().hex
            (src/'tag').write_text(token)
            dest=ROOT+'/'+src.name
            known=self.items+[dict(path=src.as_posix(),readOnly=True)]
            atomic(self.journal,json.dumps(known))
            try:
                self.sync(known,known)
                check(self.run('cat',dest+'/tag')==token,'测试目录不可读。')
                self.run('bash','-ec','! touch "$1/denied"','_',dest)
                known[-1]['readOnly']=False
                self.sync(known,known)
                self.run('touch',dest+'/written')
                check((src/'written').exists(),'测试目录未同步。')
            finally:
                self.sync(self.items,known)
                self.tidy(known,self.items)
                self.journal.unlink()
            print('PASS dynamic projects RO/RW/remove + hostrun + unchanged containers')


def env(container):
    return dict(line.split('=',1) for line in container['Config']['Env'])


def app_request(request):
    local_engine()
    key=find_port(request['port'])
    if not key:
        return None
    if PROFILE:
        check(request.get('instance')==key,'本机端口对应的实例已改变。')
    with lock(key) as folder:
        desk=Instance(key,folder,port=request['port'])
        desk.recover()
        if 'items' in request:
            check(request['version']==desk.version,'实例或列表发生变化，请刷新。')
            desk.apply(request['items'])
            desk=Instance(key,folder,port=request['port'])
        return dict(items=desk.items,version=desk.version)
