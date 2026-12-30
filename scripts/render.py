"""Generate a private staging tree only. No network, install or service operations."""
import argparse
import base64
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import uuid

ROOT = Path(__file__).resolve().parents[1]
TOKEN = re.compile(r'\{\{([A-Z_0-9]+)\}\}')
EXEC = {'etc/claude-egress/monitor', 'etc/vps-clash/reload'}
LINK = 'etc/claude-egress/current.json'
PORTS = dict(HOME_PORT='9443', DIRECT_PORT='9444', PRIMARY_PORT='14443', BACKUP_PORT='2443')

def require(ok, field):
    if not ok:
        raise ValueError('invalid field: ' + field)

def validate_fields(params, names):
    require(isinstance(params, dict) and set(params) == names, 'parameter set')
    for k, v in params.items():
        require(isinstance(v, str) and v.isascii(), k)
        if k.endswith('_IP') or k == 'VPS_NET':
            try:
                val = ipaddress.IPv4Network(v) if k == 'VPS_NET' else ipaddress.IPv4Address(v)
            except ValueError:
                raise ValueError('invalid address: ' + k) from None
            require(str(val) == v, k)
        elif k in PORTS:
            minimum=1 if k in ('PRIMARY_PORT','BACKUP_PORT') else 1024
            require(re.fullmatch('[1-9][0-9]{0,4}',v) and minimum <= int(v) <= 65535, k)
        elif k.endswith('_UUID'):
            try:
                require(str(uuid.UUID(v)) == v, k)
            except ValueError:
                raise ValueError('invalid UUID: ' + k) from None
        elif k.endswith('_SNI'):
            require(1 < len(v) <= 253 and '.' in v and
                    all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', x)
                        for x in v.split('.')), k)
        elif k == 'BACKUP_PASS':
            parts = v.split(':')
            require(len(parts) == 2 and all(re.fullmatch('[A-Za-z0-9+/]{22}==', x)
                                            for x in parts), k)
        else:
            pattern = {'INTERFACE':r'[a-zA-Z0-9_-]{1,15}', 'DIRECT_UID':r'[1-9][0-9]{0,8}',
                       'SUB_TOKEN':r'[0-9a-f]{64}'}.get(k, r'[A-Za-z0-9_-]{1,128}')
            if k.endswith(('_PUBLIC', '_PRIVATE')):
                pattern = r'[A-Za-z0-9_-]{43}'
            if k.endswith('_SHORT'):
                pattern = r'(?:[a-f0-9]{2}){1,8}'
            require(re.fullmatch(pattern, v), k)

def validate(params, names, direct=False):
    validate_fields(params,names)
    network = ipaddress.IPv4Network(params['VPS_NET'])
    if direct:
        require(params['DIRECT_PORT'] not in {'8443','19082','19083','19084','19085','19089','19090'}, 'listener conflict')
        require(ipaddress.IPv4Address(params['VPS_IP']) in network and
                ipaddress.IPv4Address(params['TARGET_IP']) not in network, 'VPS_NET')
        return
    require(len({params['HOME_PORT'],params['DIRECT_PORT'],'8443','19082','19083','19084','19085','19089','19090'})==9, 'listener conflict')
    require(params['PRIMARY_PORT'] != params['BACKUP_PORT'], 'upstream conflict')
    require(ipaddress.IPv4Address(params['VPS_IP']) in network and
            ipaddress.IPv4Address(params['HOME_IP']) not in network, 'VPS_NET')
    require(len({params[x] for x in ('VPS_IP','HOME_IP','TARGET_IP')}) == 3, 'distinct IPs')
    for suffix in ('_UUID', '_PRIVATE', '_PUBLIC', '_PASS'):
        items = [v for k,v in params.items() if k.endswith(suffix)]
        require(len(set(items)) == len(items), 'distinct ' + suffix)

def example():
    # Documentation ranges and deliberately synthetic byte sequences. Never install.
    p = dict(VPS_IP='192.0.2.7', VPS_NET='192.0.2.0/24', HOME_IP='198.51.100.8',
             TARGET_IP='203.0.113.9', INTERFACE='test0', DIRECT_UID='987',
             GATE_USER='test_gate', GATE_PASS='test_gate_only', HY_USER='test_hy',
             HY_PASS='test_hy_only', HOME_HY_PASS='test_home_only', BASE_HY_PASS='test_base_only',
             BASE_SNI='base.invalid', PRIMARY_SNI='primary.invalid', FRONT_SNI='front.invalid',
             SUB_TOKEN='a1' * 32,
             BACKUP_PASS=':'.join(base64.b64encode(bytes([i])*16).decode() for i in (20,21)))
    for i, name in enumerate(('BASE','HOME','DIRECT','PRIMARY'),1):
        p[name+'_SHORT'] = ('%02x' % i)*8
        if name != 'DIRECT':
            p[name+'_UUID'] = str(uuid.UUID(bytes=bytes([i+32])*16, version=4))
            p[name+'_PUBLIC'] = base64.urlsafe_b64encode(bytes([i])*32).decode().rstrip('=')
        if name != 'PRIMARY':
            p[name+'_PRIVATE'] = base64.urlsafe_b64encode(bytes([i+8])*32).decode().rstrip('=')
    return p

def render(params, direct=False):
    params = {**({'DIRECT_PORT':PORTS['DIRECT_PORT']} if direct else PORTS), **params}
    root = ROOT/'templates'
    templates = {str(f.relative_to(root).with_suffix('')): f.read_text()
                 for f in sorted(root.rglob('*.tmpl'))}
    if direct:
        templates={k:v for k,v in templates.items() if k.startswith(('etc/gc-direct/','etc/systemd/system/gc-direct'))}
        for name,item in [('front.json','          "{{HOME_IP}}/32",\n'),('guard.nft',',{{HOME_IP}}')]:
            key='etc/gc-direct/'+name
            require(templates[key].count(item)==1,key)
            templates[key]=templates[key].replace(item,'')
    validate(params, {k for text in templates.values() for k in TOKEN.findall(text)}, direct)
    files = {}
    for path,text in templates.items():
        value = TOKEN.sub(lambda m: params[m[1]], text)
        require('{{' not in value, path)
        if path.endswith(('.json', '.yaml')):
            json.loads(value)  # JSON is also valid YAML.
        files[path] = value
    return files

def stage(files, dest):
    dest = Path(dest).resolve()
    require(not dest.is_relative_to(ROOT), 'output must be outside kit')
    dest.mkdir(mode=0o700, parents=False, exist_ok=False)
    try:
        for name,text in files.items():
            path = dest/name
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with path.open('x') as out:
                os.fchmod(out.fileno(), 0o700 if name in EXEC else 0o600)
                out.write(text)
        if 'etc/claude-egress/front.json' in files: (dest/LINK).symlink_to('front.json')
    except BaseException:
        shutil.rmtree(dest)
        raise

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--params', type=Path, help='private JSON file outside the kit')
    parser.add_argument('--output', type=Path, help='new staging directory outside the kit')
    parser.add_argument('--example', action='store_true', help='print only synthetic example parameters')
    args = parser.parse_args()
    if args.example:
        if args.params or args.output:
            parser.error('--example is standalone')
        print(json.dumps(example(), indent=2, sort_keys=True))
        return
    if args.params:
        require(not args.params.resolve().is_relative_to(ROOT) and
                args.params.stat().st_mode & 0o077 == 0, 'private params file')
        params = json.loads(args.params.read_text())
    else:
        params = example()
    files = render(params)
    if args.output:
        stage(files, args.output)
    print('private input' if args.params else 'SYNTHETIC ONLY', len(files), 'templates',
          'staged with current.json link' if args.output else 'validated in memory')

if __name__ == '__main__':
    os.umask(0o077)
    try:
        main()
    except (ValueError, OSError) as e:
        raise SystemExit('Rendering failed: ' + str(e))
