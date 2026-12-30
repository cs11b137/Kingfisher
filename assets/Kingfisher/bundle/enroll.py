import base64, hashlib, os, pathlib, re, secrets, subprocess, sys, uuid
if sys.argv[1] == "network":
    from ipaddress import ip_network
    key = sys.argv[2]
    if not re.fullmatch("[0-9a-f]{16}", key):
        sys.exit("Invalid instance")
    occupied, own = [], None
    pool = ip_network("10.64.0.0/10")
    for row in sys.stdin:
        name, internal, *ranges = row.split()
        nets = [ip_network(r) for r in ranges]
        if name == "gch-" + key + "_private":
            if internal != "true" or len(nets) != 1:
                sys.exit("Unexpected private bridge")
            own = nets[0]
            if own.prefixlen != 29 or int(own.network_address) % 256 or not (own.subnet_of(pool) or own.subnet_of(ip_network("172.16.0.0/12"))):
                sys.exit("Unexpected private subnet")
        else:
            occupied.extend(n for n in nets if n.version == 4)
    if not occupied:
        sys.exit("Missing Docker network inventory")
    for offset in range(16384):
        slot = (int(key, 16) + offset) % 16384
        candidate = own or ip_network((int(pool.network_address) + slot * 256, 29))
        if not any(candidate.overlaps(n) for n in occupied):
            print(str(candidate.network_address).rsplit(".", 1)[0], "02:" + bytes.fromhex(key[:8]).hex(":"))
            sys.exit(0)
        if own:
            break
    sys.exit("Private subnet unavailable. Check Docker network conflicts.")

P=pathlib.Path
os.umask(0o077)
os.chdir('/identity')
def ssl(*args,data=None):
    return subprocess.run(['openssl',*args],input=data,stdout=subprocess.PIPE,check=True).stdout
def atomic(name,data):
    p=P(name+'.tmp');p.write_bytes(data);p.replace(name)
login=os.environ['GC_LOGIN']
if not re.fullmatch('[a-z][a-z0-9]{2,23}',login): sys.exit('INVALID_USER')
if not P('login').exists() and sys.argv[1]=='request':
    if P('private.pem').exists() and login!='alex': sys.exit('Legacy instance requires alex')
    with P('login').open('x') as f: f.write(login)
if P('login').read_text()!=login: sys.exit('USER_MISMATCH')
route=sys.argv[2]
if route not in ('residential','vps'): sys.exit('INVALID_ROUTE')
if not P('route').exists() and sys.argv[1]=='request':
    with P('route').open('x') as f: f.write(route)
if P('route').read_text()!=route: sys.exit('ROUTE_MISMATCH')
if not P('private.pem').exists():
    if P('ready').exists():sys.exit('Identity key missing. Refusing to replace it.')
    atomic('private.pem',ssl('genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:3072','-quiet'))
pub=ssl('pkey','-in','private.pem','-pubout','-outform','DER')
ident=hashlib.sha256(pub).hexdigest()[:24]
if not P('/web/password').exists():atomic('/web/password',secrets.token_hex(12).encode())
if sys.argv[1]=='request':
    print(ident,base64.b64encode(pub).decode(),int(P('ready').exists()))
elif sys.argv[1]=='activate':
    try:
        raw=base64.b64decode(sys.stdin.buffer.read(2048).strip(),validate=True)
        data=ssl('pkeyutl','-decrypt','-inkey','private.pem','-pkeyopt','rsa_padding_mode:oaep','-pkeyopt','rsa_oaep_md:sha256',data=raw)
        tag,user,sid=data.decode().split(':')
        if tag!=ident or str(uuid.UUID(user))!=user or not re.fullmatch('[0-9a-fA-F]{0,16}',sid): raise ValueError()
        payload=(user+'\n'+sid+'\n').encode()
        if not P('ready').exists() or P('ready').read_bytes()!=payload:
            atomic('ready',payload)
            print('updated')
        else: print('same')
    except Exception:
        sys.exit('Authorization file invalid or for another instance. No access granted.')
else: sys.exit(1)
