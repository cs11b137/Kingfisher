"""Copy one self-contained skill to an explicit new path, without editing shell profiles."""
import argparse
from pathlib import Path
import shutil
import os
import json
import hashlib

def install(source,dest):
    source=source.resolve()
    if dest.exists() or dest.is_symlink() or dest.resolve().is_relative_to(source):
        raise SystemExit('Choose a new destination outside the source.')
    if not (source/'SKILL.md').is_file():raise SystemExit('Skill not found')
    listed=json.loads((source/'files.json').read_bytes())
    actual={p.relative_to(source).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
            for p in source.rglob('*') if p.is_file() and p!=source/'files.json' and p.name!='.DS_Store'}
    if listed!=actual or any(p.is_symlink() for p in source.rglob('*')):
        raise SystemExit('Package contents changed')
    dest.mkdir(parents=True,mode=0o700)
    try:
        for key in [*listed,'files.json']:
            path=dest/key
            path.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source/key,path)
        (dest/'bin/kingfisher').chmod(0o700)
    except BaseException:
        shutil.rmtree(dest)
        raise
    print(dest/'bin/kingfisher')

if __name__=='__main__':
    os.umask(0o077)
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--destination',type=Path,required=True)
    args=a.parse_args()
    here=Path(__file__).resolve().parent
    source=here/'kingfisher'
    if not source.exists():source=here/'plugins/kingfisher/skills/kingfisher'
    install(source,args.destination.expanduser())
