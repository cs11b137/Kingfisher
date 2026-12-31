"""Inspect the Git index prior to committing. Output filenames and reasons only."""
from pathlib import Path
import hashlib
import ipaddress
import re
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from package_kit import BASE, BUILD

EXTRA={'.gitignore','.gitattributes','.github/workflows/verify.yml','README.md','CHANGELOG.md',
       'AGENTS.md','CLAUDE.md','.agents/skills/kingfisher/SKILL.md','docs/MAINTAINING.md',
       'Makefile','docs/INSTALL.md','assets/templates.txt','scripts/package_kit.py',
       'scripts/install_cli.py','scripts/check_source.py','scripts/check_release.py','scripts/test_relay_lab.py'}
DENY=re.compile(r'(?i)(^|/)(?:\.env(?:\..*)?|known_hosts.*|id_rsa.*|id_ed25519.*|authorized_keys|'
                r'instance\..*|private|backups?|GoldCage\.json|resident-input\.json|public\.json|'
                r'manage\.py|register\.py|Manage\.command)(?:/|$)|\.(permit|request|pem|key|zip|pyz|log|db|bak|pfx|p12)$')
SECRET=re.compile(rb'-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|(?:gh[pousr]_|github_pat_|sk-ant-|sk-proj-)[\w-]{18,}|'
                  rb'AKIA[A-Z0-9]{16}|https?://[^/\s:@]+:[^/\s@]+@|(?:vless|ss|hysteria2)://[a-zA-Z0-9_+-]{12,}|'
                  rb'(?m:^ssh-(?:ed25519|rsa) [A-Za-z0-9+/]{40,})')
IP=re.compile(rb'(?<![.\d])(?:\d{1,3}\.){3}\d{1,3}(?![.\d])')
PUBLIC_DNS={b'1.1.1.1',b'8.8.8.8',b'223.5.5.5'}

MEDIA={'assets/Kingfisher/bundle/desktop/root/usr/share/backgrounds/desktop/wallpaper.jpg': 'c75301d561ec12a4358f9d2dda3b1c688fd199871c0a785a2d7cd14dc5b63282',
       'assets/Kingfisher/bundle/desktop/root/usr/share/selkies/web/icon-512.png': '58412b889996177c57f3c5ce3c0947508ee40c763a6572222921f72174e1c320',
       'assets/Kingfisher/bundle/desktop/root/usr/share/selkies/www/icon.png': '9d7ed30938f9935ab946dbc17b34ba16be6175d4d1c41fa7def393f70cf366ae',
       'assets/Kingfisher/bundle/desktop/root/usr/local/share/notice/wallpaper.jpg': '77372583500e15eeb2bd29f3b059b5cd22f37681f318da12c4e66642a5099320'}

def git(*args):
    return subprocess.check_output(['git',*args],cwd=ROOT)

def inspect(name,data):
    if DENY.search(name):return 'private or generated filename'
    if SECRET.search(data):return 'possible credential'
    if name in MEDIA:
        if hashlib.sha256(data).hexdigest()!=MEDIA[name]:return 'review changed artwork'
        return
    if b'\0' in data:return 'unrecognized binary'
    if re.search(rb'/Users/(?!me/|alice/)[A-Za-z0-9._-]+/|/private/tmp/[A-Za-z0-9]|[A-Za-z]:\\Users\\[^\\]+\\',data):
        return 'local path'
    for token in set(IP.findall(data))-PUBLIC_DNS:
        try:addr=ipaddress.IPv4Address(token.decode())
        except ValueError:continue
        if addr.is_global and not addr.is_multicast:return 'review public endpoint'

def main():
    expected=set(BASE+BUILD)|EXTRA
    tracked=set()
    errors=[]
    for rec in git('ls-files','--stage','-z').split(b'\0'):
        if not rec:continue
        meta,path=rec.split(b'\t',1)
        mode,oid,stage=meta.split()
        name=path.decode()
        tracked.add(name)
        if stage!=b'0' or mode not in (b'100644',b'100755') or name not in expected:
            errors.append((name,'outside source manifest or unsupported type'))
            continue
        data=git('cat-file','blob',oid.decode())
        issue=inspect(name,data)
        f=ROOT/name
        if f.is_symlink() or not f.is_file() or f.read_bytes()!=data:issue='index differs from working tree'
        if name=='bin/kingfisher' and mode!=b'100755':issue='CLI must be executable'
        if issue:errors.append((name,issue))
    errors.extend((n,'missing source') for n in sorted(expected-tracked))
    if errors:
        for name,why in errors:print(name,why,file=sys.stderr)
        raise SystemExit(1)
    print(f'Checked {len(tracked)} source files in the index')

if __name__=='__main__':main()
