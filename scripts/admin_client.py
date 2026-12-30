"""Private manager preamble. Populated by assemble.py, never part of client archives."""
import base64, hashlib, os, pathlib, re, subprocess, sys, tempfile

CONFIG = None
P = pathlib.Path
here = P(__file__).resolve().parent

def call(action, ident='', pubtext=''):
    if CONFIG['demo']:
        sys.exit('DEMO_ONLY')
    code='action,ident,pubtext='+repr((action,ident,pubtext))+'\n'+(here/'register.py').read_text()
    args=['ssh','-F','/dev/null','-o','StrictHostKeyChecking=yes','-o','ClearAllForwardings=yes',
          '-o','ForwardAgent=no','-o','UserKnownHostsFile="'+str(here/'known_hosts')+'"',
          '-o','GlobalKnownHostsFile=/dev/null','-o','HostKeyAlgorithms=ssh-ed25519',
          '-o','ConnectTimeout=15','-p',CONFIG['port'],'root@'+CONFIG['host'],'python3 -B -']
    return subprocess.check_output(args,input=code,text=True).strip()

def grant(file):
    p=P(file)
    if p.is_symlink() or not p.is_file() or p.stat().st_size>1024:
        sys.exit('INVALID_REQUEST')
    fields=p.read_text('ascii').split()
    if len(fields)!=3 or fields[0]!=CONFIG['scope']:
        sys.exit('PROFILE_OR_ROUTE_MISMATCH')
    scope,ident,pub=fields
    if p.name!=ident+'.request' or not re.fullmatch('[a-f0-9]{24}',ident) or not re.fullmatch('[A-Za-z0-9+/=]{500,640}',pub):
        sys.exit('INVALID_REQUEST')
    raw=base64.b64decode(pub,validate=True)
    if hashlib.sha256((scope+':').encode()+raw).hexdigest()[:24]!=ident:
        sys.exit('REQUEST_MISMATCH')
    out=p.with_suffix('.permit')
    if out.is_symlink() or (out.exists() and not out.is_file()):
        sys.exit('INVALID_OUTPUT')
    reply=call('grant',ident,pub)
    if len(base64.b64decode(reply,validate=True))!=384:
        sys.exit('INVALID_REPLY')
    fd,tmp=tempfile.mkstemp(dir=p.parent)
    try:
        with os.fdopen(fd,'w') as f:
            f.write(reply+'\n')
        os.replace(tmp,out)
    finally:
        P(tmp).unlink(missing_ok=True)
    print('已生成许可',out)
