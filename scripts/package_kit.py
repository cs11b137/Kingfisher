"""Allowlisted offline distribution. Do not include live environment builds."""
import argparse
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))

from deployment import write_zip
from kingfisher import ROOT, VERSION

BASE=['SKILL.md','agents/openai.yaml','docs/CLI.md','bin/kingfisher','bin/kingfisher.cmd',
      'scripts/kingfisher.py','assets/CageDesk/portable.py','assets/Kingfisher/bundle/LICENSE',
      'assets/Kingfisher/bundle/LICENSE-NO-AI-TRAINING']
BUILD=['scripts/'+n+'.py' for n in ('admin_client','assemble','audit_vps','deployment','render','private_commands','residential','resident_bundle','resident_host','resident_test','resident_stats')]
BUILD+=['assets/'+n for n in ('manifest.txt','executables.txt','admin/residential.py.in','admin/vps.py.in',
        'admin/ui.py.in','kingfisher-deploy/SKILL.md.in','kingfisher-deploy/agents/openai.yaml.in')]
BUILD+=['assets/CageDesk/'+n for n in ('windows/manager.py','windows/Projects.cmd','windows/Projects.ps1',
        'windows/README.md','windows/build.py','main.swift','Drop.swift','Paste.swift','PasteTarget.swift',
        'Projects.swift','icon.swift','Info.plist','drop.py','paste.py','build.sh','scoped_projects.py')]
BUILD+=['tests/test_relay.py','docs/P5.md','tests/test_stability.py','tests/test_residential.py','docs/P3.md','tests/test_environment.py','tests/test_kit.py','tests/test_cli.py']
BUILD+=['assets/'+line for line in (ROOT/'assets/manifest.txt').read_text().splitlines()]
BUILD+=['templates/'+name for name in (ROOT/'assets/templates.txt').read_text().splitlines()]

def encoded(obj):
    return (json.dumps(obj,ensure_ascii=False,indent=2,sort_keys=True)+'\n').encode()

def digest(data):return hashlib.sha256(data).hexdigest()

def skill(full):
    files={}
    for name in sorted(set(BASE+(BUILD if full else []))):
        path=ROOT/name
        if not path.resolve().is_relative_to(ROOT) or path.resolve()!=path or not path.is_file():
            raise ValueError('Unsafe resource '+name)
        data=path.read_bytes()
        if any(token in data for token in [str(Path.home()).encode()+b'/',str(ROOT).encode(),
                b'-----BEGIN '+b'PRIVATE KEY-----', b'-----BEGIN '+b'OPENSSH PRIVATE KEY-----']):
            raise ValueError('Local material in '+name)
        if name.endswith(('.request','.permit','.pem','.zip','known_hosts')):raise ValueError(name)
        files[name]=data
    if not full:
        files['docs/CLI.md']=files['docs/CLI.md'].split('## 仅限私有完整版'.encode())[0]
    files['files.json']=encoded({k:digest(v) for k,v in files.items()})
    return files

def plugin(files,full):
    display='Kingfisher Builder' if full else 'Kingfisher'
    market='kingfisher-private' if full else 'kingfisher-local'
    desc='Kingfisher 住宅主备部署、稳定性分析、环境构建与私有管理' if full else 'Kingfisher 桌面部署、验证和项目映射'
    manifest=dict(name='kingfisher',version=VERSION,description=desc,author={'name':'Kingfisher Kit'})
    codex=dict(manifest,skills='./skills/',interface=dict(displayName=display,shortDescription=desc,
                 longDescription=desc,developerName='Kingfisher Kit',category='Developer Tools',
                 defaultPrompt=['用 Kingfisher 离线检查当前工具和客户端包。']))
    src='./plugins/kingfisher'
    index=dict(name=market,interface=dict(displayName=display),plugins=[
          dict(name='kingfisher',source={'source':'local','path':src},
               policy=dict(installation='AVAILABLE',authentication='ON_INSTALL'),category='Developer Tools')])
    claude=dict(name=market,owner=manifest['author'],metadata=dict(description=desc),plugins=[dict(manifest,source=src)])
    items={'.agents/plugins/marketplace.json':encoded(index),'.claude-plugin/marketplace.json':encoded(claude),
           'plugins/kingfisher/.claude-plugin/plugin.json':encoded(manifest),
           'plugins/kingfisher/.codex-plugin/plugin.json':encoded(codex)}
    items.update({'plugins/kingfisher/skills/kingfisher/'+k:v for k,v in files.items()})
    items['plugins/kingfisher/README.md']=files['docs/CLI.md'].replace(b'](P5.md)',b'](skills/kingfisher/docs/P5.md)')
    for name in ('LICENSE','LICENSE-NO-AI-TRAINING'):
        items['plugins/kingfisher/'+name]=files['assets/Kingfisher/bundle/'+name]
    items['plugins/kingfisher/.claude-plugin/icon.png']=(ROOT/'assets/Kingfisher/bundle/desktop/root/usr/share/selkies/web/icon-512.png').read_bytes()
    return items

def release(dest):
    dest=Path(dest)
    if dest.is_symlink() or dest.resolve().is_relative_to(ROOT):raise ValueError('Use a new folder outside kit')
    dest.mkdir(mode=0o700,exist_ok=False)
    try:
        client=skill(False)
        archives={'Kingfisher-Skill':{'kingfisher/'+k:v for k,v in client.items()},
                  'Kingfisher-Plugin':plugin(client,False),'Kingfisher-Builder-PRIVATE':plugin(skill(True),True)}
        for variant in ('client','private'):
            (dest/variant).mkdir(mode=0o700)
        for name,entries in archives.items():
            entries['install.py']=(ROOT/'scripts/install_cli.py').read_bytes()
            entries['README.md']=(ROOT/'docs/INSTALL.md').read_bytes().replace(
                '[P5 操作说明](P5.md)'.encode(),'server/P5.md'.encode())
            paths={name+'/'+k:v for k,v in entries.items()}
            folder=dest/('private' if name.endswith('PRIVATE') else 'client')
            write_zip(folder/(name+'.zip'),paths,{k for k in paths if k.endswith('/bin/kingfisher')})
        import resident_bundle
        (dest/'server').mkdir(mode=0o700)
        resident_bundle.export(dest/'server/Kingfisher-Resident.pyz')
        shutil.copyfile(ROOT/'docs/P5.md',dest/'server/P5.md')
        (dest/'INSTALL.md').write_bytes((ROOT/'docs/INSTALL.md').read_bytes().replace(b'](P5.md)',b'](server/P5.md)'))
        (dest/'SHA256SUMS').write_text(''.join(digest(p.read_bytes())+'  '+p.relative_to(dest).as_posix()+'\n'
                                                for p in sorted(dest.rglob('*')) if p.is_file()))
    except BaseException:
        shutil.rmtree(dest)
        raise

if __name__=='__main__':
    os.umask(0o077)
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--output',type=Path,required=True)
    release(a.parse_args().output)
