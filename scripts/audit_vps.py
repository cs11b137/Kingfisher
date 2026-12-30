"""Read-only snapshot on Debian. Run with python3 -B over a pinned SSH session."""
import json
from pathlib import Path
import subprocess as sp

def read(*args):
    return sp.check_output(args, text=True, stderr=sp.DEVNULL, timeout=6)

def seats(folder, port, tag):
    front = json.loads(Path('/etc', folder, 'front.json').read_text())
    clients = next(i for i in front['inbounds'] if i.get('tag') == tag)['settings']['clients']
    result = read('/opt/vps-clash/bin/xray', 'api', 'inbounduser',
                  '--server=127.0.0.1:' + str(port), '-tag=' + tag)
    users = json.loads(result).get('users', [])
    expected = sorted((c['email'], c['id'], c.get('flow', '')) for c in clients if c.get('email'))
    actual = sorted((u['email'], u['account']['id'], u['account'].get('flow', ''))
                    for u in users if u.get('email'))
    return {'named_count': len(expected), 'named_match': actual == expected}

def snapshot(direct_only=False,home_only=False):
    services = ('nginx vps-clash-xray vps-clash-hy cres-admin-guard cres-filter cres-guard '
                'cres-probes cres-fast cres-check cres-hy cres-xray gc-direct-guard '
                'gc-direct-check gc-direct').split()
    units = [n + '.service' for n in services] + ['cres-check.timer', 'vps-clash-renew.timer']
    if direct_only: units=[u for u in units if u.startswith('gc-direct')]
    if home_only:units=[u for u in units if u.startswith('cres-') and u not in ('cres-hy.service','cres-check.timer')]
    props = 'Id,ActiveState,SubState,MainPID,NRestarts,ActiveEnterTimestampMonotonic'
    raw = read('systemctl', 'show', '--property=' + props, *units)
    states = {}
    for record in raw.strip().split('\n\n'):
        item = dict(row.split('=', 1) for row in record.splitlines())
        states[item.pop('Id')] = item
    if set(states) != set(units):
        raise ValueError('unexpected systemd units')
    listeners = {}
    ports=set('80 443 8443 19082 19083 19084 19085 19089 19090'.split())
    for folder,tag in (('claude-egress','gc-front'),('gc-direct','gc-direct')):
        if home_only and tag!='gc-front':continue
        if direct_only and tag!='gc-direct': continue
        front=json.loads(Path('/etc',folder,'front.json').read_text())
        ports.add(str(int(next(i['port'] for i in front['inbounds'] if i.get('tag')==tag))))
    for row in read('ss', '-Hlnut').splitlines():
        proto, _, _, _, addr, *_ = row.split()
        ip, _, port = addr.rpartition(':')
        if port in ports:
            listeners.setdefault(proto + '/' + port, []).append('loopback' if ip == '127.0.0.1' else 'other')
    if direct_only:
        rules=read('nft','list','table','inet','gc_direct')
        return dict(units=states,listeners=listeners,
                    active_leases={'gc_direct':'expires' in read('nft','list','set','inet','gc_direct','valid')},
                    api_rules={'gc_direct':all('tcp dport 19090'+s in rules for s in (' drop',' meta skuid != 0 reject'))},
                    direct=seats('gc-direct',19090,'gc-direct'))
    route = Path('/run/cres-fast/valid')
    fields = route.read_text().split() if route.exists() else []
    if home_only:
        import time
        rules=read('nft','list','table','inet','cres_admin')
        lease='expires' in read('nft','list','set','inet','cres_gate','valid')
        valid=lease and len(fields)==3 and fields[1] in ('primary','backup') and 0<=time.monotonic()-float(fields[0])<7.8
        return dict(units=states,listeners=listeners,residential=fields[1] if valid else 'blocked',
                    active_leases={'cres_gate':lease},home=seats('claude-egress',19089,'gc-front'),
                    front_link=Path('/etc/claude-egress/current.json').resolve()==Path('/etc/claude-egress/front.json'),
                    api_rules={'cres_admin':all('tcp dport 19089'+r in rules for r in (' drop',' meta skuid != 0 reject'))})
    tables = {t: read('nft', 'list', 'table', 'inet', t)
              for t in ('cres', 'cres_gate', 'cres_admin', 'gc_direct')}
    return dict(units=states, listeners=listeners,
                residential=fields[1] if len(fields)==3 and fields[1] in ('primary','backup') else 'unknown',
                active_leases={t:'expires' in read('nft','list','set','inet',t,'valid')
                               for t in ('cres_gate','gc_direct')},
                api_rules={t:all('tcp dport '+p+rule in tables[t] for rule in (' drop',' meta skuid != 0 reject'))
                           for t,p in [('cres_admin','19089'),('gc_direct','19090')]},
                front_link=Path('/etc/claude-egress/current.json').resolve()==Path('/etc/claude-egress/front.json'),
                home=seats('claude-egress',19089,'gc-front'), direct=seats('gc-direct',19090,'gc-direct'))

if __name__ == '__main__':
    try:
        print(json.dumps(snapshot(globals().get("DIRECT_ONLY",False),globals().get("HOME_ONLY",False)), sort_keys=True))
    except Exception as exc:
        raise SystemExit('Snapshot incomplete: ' + type(exc).__name__)
