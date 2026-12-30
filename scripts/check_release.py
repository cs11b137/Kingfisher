"""Verify hashes, install each edition in isolation and run offline smoke tests."""
from pathlib import Path
import hashlib,json,os,subprocess,sys,tempfile,zipfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
from kingfisher import VERSION

EDITIONS={'client/Kingfisher-Skill':'client','client/Kingfisher-Plugin':'client',
          'private/Kingfisher-Builder-PRIVATE':'builder'}
SERVER='server/Kingfisher-Resident.pyz'

def require(ok,reason):
    if not ok:raise ValueError(reason)

def run(cwd,script,*args):
    return subprocess.check_output([sys.executable,'-IB',str(script),*args],cwd=cwd,
        env={k:v for k,v in os.environ.items() if k not in ('KINGFISHER_CLIENT','GOLDCAGE_CLIENT')})

def check(path):
    files={n+'.zip' for n in EDITIONS}|{SERVER,'server/P5.md','INSTALL.md'}
    require({p.relative_to(path).as_posix() for p in path.rglob('*') if p.is_file()}==files|{'SHA256SUMS'},'unexpected files')
    sums=(path/'SHA256SUMS').read_text().splitlines()
    require(sorted(sums)==sorted(hashlib.sha256((path/p).read_bytes()).hexdigest()+'  '+p for p in files),'hash mismatch')
    with tempfile.TemporaryDirectory(prefix='kingfisher check ') as tmp:
        work=Path(tmp).resolve()
        for rel,edition in EDITIONS.items():
            root=work/Path(rel).name
            with zipfile.ZipFile(path/(rel+'.zip')) as z:
                for name in z.namelist():
                    require(name.startswith(root.name+'/') and '..' not in Path(name).parts and '\\' not in name,'unsafe entry')
                    require(not name.endswith(('.permit','.request','.key','.pem','known_hosts','manage.py','register.py','GoldCage.json')),'private file')
                require(z.testzip() is None,'archive CRC')
                z.extractall(work)
            if not rel.endswith('-Skill'):
                for platform in ('codex','claude'):
                    obj=json.loads((root/'plugins/kingfisher'/('.'+platform+'-plugin/plugin.json')).read_bytes())
                    require((obj['name'],obj['version'])==('kingfisher',VERSION),'plugin metadata')
            dest=work/('installed '+root.name)
            run(work,root/'install.py','--destination',str(dest))
            cli=dest/'scripts/kingfisher.py'
            doc=json.loads(run(work,cli,'doctor','--json'))
            require((doc['edition'],doc['version'])==(edition,VERSION),'edition mismatch')
            if edition=='client':
                require(not (dest/'scripts/private_commands.py').exists() and not (dest/'templates').exists(),'client contains server tools')
            else:
                export=work/'server.pyz'
                run(work,cli,'resident','export','--output',str(export))
                require(export.read_bytes()==(path/SERVER).read_bytes(),'server export differs')
                require(json.loads(run(work,export,'selftest'))['status']=='passed','offline simulation')
            print(root.name,edition,VERSION,'OK')

if __name__=='__main__':check(Path(sys.argv[1]).resolve())
