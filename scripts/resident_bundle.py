"""Only server code and unrendered resources may enter the server archive."""
from pathlib import Path
import hashlib
import residential
import render
from deployment import write_zip

def export(dest):
    root=render.ROOT
    dest=Path(dest)
    render.require(not dest.is_symlink() and not dest.resolve().is_relative_to(root),'new external archive')
    names={'__main__.py':'scripts/resident_host.py'}
    for name in ('render','residential','resident_test','resident_stats'):names[name+'.py']='scripts/'+name+'.py'
    for name in residential.FILES:
        key='templates/'+name+'.tmpl'
        names[key]=key
    entries={}
    for key,name in names.items():
        f=root/name
        render.require(f.resolve()==f and f.is_file(),name)
        entries[key]=f.read_bytes()
    write_zip(dest,entries)
    return dict(status='exported',sha256=hashlib.sha256(dest.read_bytes()).hexdigest(),path=str(dest))
