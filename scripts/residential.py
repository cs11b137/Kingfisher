"""Single residential endpoint. Server-side rendering, no desktop or admin secrets."""
import base64
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
import zipfile

import render
from render import require

R='etc/claude-egress/'
U='etc/systemd/system/'
FAST='usr/local/lib/cres-fast.py'
UNITS=tuple('cres-'+n+'.service' for n in ('filter','admin-guard','guard','probes','fast','check','xray'))
FILES=[R+n for n in ('front.json','probes.json','guard.nft','admin.nft','probe-primary','probe-backup','monitor')]+[U+n for n in UNITS]+[FAST]
COMMON=set('VPS_IP HOME_IP HOME_PORT FRONT_SNI SSH_PORT'.split())
INPUT=COMMON | set('VPS_NET TARGET_IP CLIENT_IP PRIMARY_PORT BACKUP_PORT PRIMARY_UUID PRIMARY_PUBLIC PRIMARY_SNI PRIMARY_SHORT BACKUP_PASS'.split())
PUBLIC=COMMON | {'SSH_HOST_KEY','HOME_PUBLIC','HOME_DIGEST'}
FILTER="""table inet cres
flush table inet cres
table inet cres {
 chain output {
  type filter hook output priority 0; policy accept;
  meta skuid "cres-xray" jump xray
  meta skuid "cres-probe" jump probe
 }
 chain xray {
  ct direction reply accept
  ip daddr 127.0.0.1 tcp dport 19085 accept
  ip daddr {{TARGET_IP}} tcp dport 443 accept
  counter reject
 }
 chain probe {
  ct direction reply accept
  ip daddr {{HOME_IP}} tcp dport { {{PRIMARY_PORT}}, {{BACKUP_PORT}} } accept
  counter reject
 }
}
"""

def example():
    p=dict(render.example(),**render.PORTS,SSH_PORT='22',CLIENT_IP='192.0.2.25')
    return {k:p[k] for k in sorted(INPUT)}

def validate(p,public=False,demo=False):
    fields=PUBLIC if public else INPUT
    require(isinstance(p,dict) and set(p)==fields and all(isinstance(v,str) for v in p.values()),'fields')
    ordinary=fields-{'SSH_HOST_KEY','SSH_PORT','HOME_DIGEST'}
    render.validate_fields({k:p[k] for k in ordinary},ordinary)
    require(re.fullmatch('[1-9][0-9]{0,4}',p['SSH_PORT']) and int(p['SSH_PORT'])<65536,'SSH_PORT')
    reserved={'19082','19083','19084','19085','19089','19090'}
    require(not {p['HOME_PORT'],p['SSH_PORT']}&reserved and p['HOME_PORT']!=p['SSH_PORT'],'listener conflict')
    addresses={ipaddress.IPv4Address(p[k]) for k in fields if k.endswith('_IP')}
    require(len(addresses)==(2 if public else 4),'distinct IPs')
    key=p['HOME_PUBLIC' if public else 'PRIMARY_PUBLIC']
    require(base64.urlsafe_b64encode(base64.urlsafe_b64decode(key+'=')).decode()==key+'=','public key')
    if not demo:
        require(all(ip.is_global and not ip.is_multicast for ip in addresses),'public addresses')
        require(all(not p[k].lower().endswith('.invalid') for k in fields if k.endswith('_SNI')),'SNI')
    if public:
        pin=p['SSH_HOST_KEY']
        require(re.fullmatch('ssh-ed25519 [A-Za-z0-9+/]{68}',pin) and
                base64.b64decode(pin.split()[1]).startswith(b'\0\0\0\x0bssh-ed25519\0\0\0\x20'),'SSH_HOST_KEY')
        require(re.fullmatch('[0-9a-f]{64}',p['HOME_DIGEST']),'HOME_DIGEST')
    else:
        net=ipaddress.IPv4Network(p['VPS_NET'])
        require(ipaddress.IPv4Address(p['VPS_IP']) in net and
                all(ipaddress.IPv4Address(p[k]) not in net for k in ('HOME_IP','TARGET_IP')),'VPS_NET')
        require(p['PRIMARY_PORT']!=p['BACKUP_PORT'],'upstream ports')
        if not demo:
            sample=example()
            require(all(p[k]!=sample[k] for k in ('PRIMARY_UUID','PRIMARY_PUBLIC','PRIMARY_SHORT','BACKUP_PASS')),'sample secrets')

def read_template(name):
    member='templates/'+name+'.tmpl'
    if getattr(sys.modules[__name__].__loader__,'archive',None):
        with zipfile.ZipFile(sys.modules[__name__].__loader__.archive) as z:
            return z.read(member).decode()
    return (render.ROOT/member).read_text()

def keypair():
    der=subprocess.check_output(['openssl','genpkey','-algorithm','X25519','-outform','DER'])
    pub=subprocess.check_output(['openssl','pkey','-inform','DER','-pubout','-outform','DER'],input=der)
    return tuple(base64.urlsafe_b64encode(data[-32:]).decode().rstrip('=') for data in (der,pub))

def generate(params,pin,*,demo=False):
    validate(params,demo=demo)
    private,public=keypair()
    p=dict(params,HOME_PRIVATE=private,HOME_SHORT=secrets.token_hex(8),
           GATE_USER=secrets.token_hex(12),GATE_PASS=secrets.token_hex(24))
    templates={name:read_template(name) for name in FILES}
    templates[R+'filter.nft']=FILTER
    front=json.loads(templates[R+'front.json'].replace('{{HOME_PORT}}',p['HOME_PORT']))
    inbound=front['inbounds'][0]
    inbound['settings']['clients']=[]
    front['inbounds']=[inbound]
    front['routing']['domainStrategy']='AsIs'
    front['routing']['rules'].insert(0,dict(type='field',ip=[
        '127.0.0.0/8','10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','169.254.0.0/16',
        '100.64.0.0/10',p['VPS_NET'],p['HOME_IP']+'/32','::/0'],outboundTag='deny'))
    templates[R+'front.json']=json.dumps(front)
    guard=templates[R+'guard.nft'].replace('meta l4proto { tcp, udp } th dport','tcp dport')
    require(guard.count('tcp dport @valid')==1,'guard')
    templates[R+'guard.nft']=guard.replace('tcp dport @valid','tcp dport {{HOME_PORT}} ip saddr != {{CLIENT_IP}} drop\n   ip saddr {{CLIENT_IP}} tcp dport @valid')
    templates[U+'cres-probes.service']=templates[U+'cres-probes.service'].replace('User=cres-xray','User=cres-probe')
    templates[U+'cres-guard.service']=templates[U+'cres-guard.service'].replace(' cres-hy.service','')
    templates[U+'cres-xray.service']=templates[U+'cres-xray.service'].replace('[Unit]', '''[Unit]
Requires=cres-admin-guard.service cres-guard.service cres-check.service
After=cres-admin-guard.service cres-guard.service cres-check.service''')
    files={k:render.TOKEN.sub(lambda m:p[m[1]],s) for k,s in templates.items()}
    require(not any('{{' in s for s in files.values()),'unresolved template')
    probes=json.loads(files[R+'probes.json'])
    probes['log']['access']='none'
    for i in probes['inbounds']:i['settings']['udp']=False
    files[R+'probes.json']=json.dumps(probes)
    fixed=json.loads(files[R+'front.json'])['inbounds'][0]
    del fixed['settings']['clients']
    digest=hashlib.sha256(json.dumps(fixed,sort_keys=True).encode()).hexdigest()
    result=dict({k:p[k] for k in COMMON},SSH_HOST_KEY=pin,HOME_PUBLIC=public,HOME_DIGEST=digest)
    validate(result,public=True,demo=demo)
    for name in (FAST,R+'monitor'):compile(files[name],name,'exec')
    return files,result
