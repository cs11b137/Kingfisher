"""Build environment-specific artifacts from the offline, allowlisted deployment source."""
import hashlib
import io
import json
import re
import stat
import zipfile

def once(text,old,new):
    if text.count(old)!=1:
        raise ValueError('Source changed, review adapter: '+old[:36])
    return text.replace(old,new)

def write_zip(path,entries,executable=()):
    with zipfile.ZipFile(path,'x') as out:
        for name,data in sorted(entries.items()):
            item=zipfile.ZipInfo(name)
            item.create_system=3
            mode=0o755 if name in executable else 0o644
            item.external_attr=(stat.S_IFREG|mode)<<16
            out.writestr(item,data,compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(path) as check:
        if check.testzip(): raise ValueError('Archive integrity failure')

def direct_text(text):
    """Strip the inactive route before substituting the direct endpoint."""
    text=text.replace('residential:@HOME_IP@|','').replace(', @HOME_IP@','')
    text=text.replace("if route not in ('residential','vps'):", "if route!='vps':")
    text=re.sub(r'(?m)^  elif \[ -z "\$route" \]; then\n(?:    .*\n)+?  fi$',
                '  elif [ -z "$route" ] && [ "$mode" = start ]; then\n    route=vps\n  fi',text)
    text=re.sub(r'(?m)^    } elseif \(!\$Route\) {\n(?:        .*\n)+?    }$',
                "    } elseif (!$Route -and $Mode -eq 'start') { $Route='vps' }",text)
    text=re.sub(r"(?m)^ *(?:residential\)|'residential' \{|\| 1 住宅专线 |- \./template\.json:).*\n",'',text)
    text=re.sub(r'(?m)^住宅服务保留.*$', '仅支持 VPS 直出，出口异常时阻断。',text)
    text=re.sub(r'(?m)^首次双击 Start 输入.*$', '首次双击 Start 使用 VPS 直出（@VPS_IP@），不允许切换线路。',text)
    text=text.replace('下方以住宅为例，VPS 请把 residential 替换为 vps。','')
    text=text.replace('住宅 Kingfisher-Admin 或直出 ','').replace('住宅专线或 ','').replace('住宅专线 / ','')
    text=text.replace('住宅 @HOME_PORT@，','').replace('请勿把住宅节点导入系统代理。','')
    text=text.replace('或住宅节点账号','').replace('，无法保证第三方住宅代理逐包不更换 IP','')
    text=text.replace('agent residential','agent vps').replace('-Route residential','-Route vps')
    return text.replace('无参数的 agent 会返回 6 和 ROUTE_REQUIRED','无参数的 agent 会拒绝部署')

def home_text(text):
    """Remove direct selectors, launch paths and mounts from single-route builds."""
    text=text.replace('|vps:@VPS_IP@','').replace("if route not in ('residential','vps'):","if route!='residential':")
    text=re.sub(r'(?m)^  elif \[ -z "\$route" \]; then\n(?:    .*\n)+?  fi$',
                '  elif [ -z "$route" ] && [ "$mode" = start ]; then\n    route=residential\n  fi',text)
    text=re.sub(r'(?m)^    } elseif \(!\$Route\) {\n(?:        .*\n)+?    }$',
                "    } elseif (!$Route -and $Mode -eq 'start') { $Route='residential' }",text)
    text=re.sub(r"(?m)^ *(?:vps\)|'vps' \{|\| 2 VPS 直出 |- \./template-vps\.json:).*\n",'',text)
    text=re.sub(r'(?m)^住宅服务保留.*$', '仅住宅专线，主备自动切换和回切，双线故障阻断。',text)
    text=re.sub(r'(?m)^首次双击 Start 输入.*$', '首次双击 Start 使用住宅专线（@HOME_IP@），主备均失败时阻断。',text)
    for item in ('下方以住宅为例，VPS 请把 residential 替换为 vps。',' / VPS 直出','或 VPS 直出',' 或直出 Kingfisher-Direct-Admin','，VPS @DIRECT_PORT@'):
        text=text.replace(item,'')
    return text.replace('agent vps','agent residential').replace('无参数的 agent 会返回 6 和 ROUTE_REQUIRED','无参数的 agent 会拒绝部署')

def update_text(text,spec):
    routes=spec['routes']
    values={'VPS_IP':spec['server']}
    if 'vps' in routes:values['DIRECT_PORT']=routes['vps']['port']
    else:text=home_text(text)
    if 'residential' in routes:
        values.update(HOME_IP=routes['residential']['exit'],HOME_PORT=routes['residential']['port'])
    else:text=direct_text(text)
    for key,value in values.items():
        text=text.replace('@'+key+'@',str(value))
    return text

def launchers(mac,win,spec):
    env=spec['environment']
    # Guard even stop/disconnect before Docker discovery. Older instances have no environment file.
    sh="""if [ -e instance.id ] || [ -e instance.environment ]; then
  [ -f instance.environment ] && [ "$(cat instance.environment)" = '@ENV@' ] || { echo PROFILE_MISMATCH; exit 8; }
fi
"""
    ps="""if ((Test-Path instance.id) -or (Test-Path instance.environment)) {
    if (!(Test-Path instance.environment) -or ([IO.File]::ReadAllText((Join-Path $PSScriptRoot 'instance.environment'))).Trim() -cne '@ENV@') { throw 'PROFILE_MISMATCH' }
}
"""
    if spec['demo']:
        sh+='echo DEMO_ONLY; exit 9\n'
        ps+="throw 'DEMO_ONLY'\n"
    mac=once(mac,'umask 077\n','umask 077\n'+sh.replace('@ENV@',env))
    win=once(win,'Set-Location -LiteralPath $PSScriptRoot\n','Set-Location -LiteralPath $PSScriptRoot\n'+ps.replace('@ENV@',env))
    mac=once(mac,'if [ ! -f instance.id ]; then',f"""if [ ! -f instance.id ]; then
  case "$mode" in start|agent|test|prepare) echo '{env}' >instance.environment ;; esac""")
    win=once(win,"if (!(Test-Path instance.id)) { [IO.File]::WriteAllText",f"""if (!(Test-Path instance.id)) {{ [IO.File]::WriteAllText((Join-Path $PSScriptRoot 'instance.environment'),'{env}'); [IO.File]::WriteAllText""")
    mac=once(mac,'echo "$fingerprint $pub"',f'echo "{env}:$route $fingerprint $pub"')
    win=once(win,'-Value "$fp $pub"',f'-Value "{env}:$Route $fp $pub"')
    return mac,win

def enrollment(text,env):
    text=once(text,"login=os.environ",f"""profile='{env}'
if not P('environment').exists():
    if sys.argv[1]!='request' or any(P(n).exists() for n in ('login','private.pem','ready','route')):
        sys.exit('PROFILE_MISMATCH')
    with P('environment').open('x') as f: f.write(profile)
if P('environment').read_text()!=profile: sys.exit('PROFILE_MISMATCH')
login=os.environ""")
    text=once(text,'ident=hashlib.sha256(pub)',"scope=profile+':'+route\nident=hashlib.sha256((scope+':').encode()+pub)")
    text=once(text,'tag,user,sid=data.decode()', 'environment,approved,tag,user,sid=data.decode()')
    text=once(text,'if tag!=ident or','if environment!=profile or approved!=route or tag!=ident or')
    compile(text,'enroll.py','exec')
    return text

def notes(text,spec):
    intro='环境 '+spec['environment']+'。只允许全新目录或相同环境的原目录续装。禁止覆盖旧实例。'
    intro+=' 标准启动器可能安装 Claude。要求不触发 Claude 时仅执行离线检查和部署预览。'
    if spec['demo']:intro+=' 离线演示包，禁止部署。'
    text=re.sub(r'(?m)^3\. 下述原地升级.*$', '3. '+intro,text)
    text=re.sub(r'(?m)^升级旧版时.*$',intro,text)
    text=re.sub(r'(?m)^2\. Mac 新实例使用 CageDesk.*$',
        '2. 使用同一环境构建的 CageDesk 或 CageProjects-Windows.zip。Mac 按 ⌘N 选择已验证的实例，或输入验收输出的端口。Windows 运行 Projects.cmd 并输入该端口。',text)
    text=text.replace('旧包没有线路记录时先核实原线路，仅按原线路升级。','旧包必须另行迁移。')
    text=text.replace('旧包未记录线路时只选原线路。','旧实例必须另行迁移。')
    text=text.replace('，旧共享版没有此文件时沿用 alex','')
    text=text.replace('旧实例只按原线路升级，不覆盖定制实例。','旧实例需另行迁移。')
    text=text.replace('新建或升级前','新建或续装前').replace('新建、继续、升级和只读检查','新建、继续和只读检查')
    text=text.replace('单独安装的 alex 不属于共享版启动器管理范围。','环境不一致时停止。')
    if text.startswith('---'):
        text=once(text,'# Kingfisher 专线部署','# Kingfisher 专线部署\n\n'+intro)
        text=text.replace('新建、续装、升级或排查','新建、续装或排查')
        text=text.replace('升级按说明备份并保留实例身份。','不支持从旧包原地升级。')
    return text

def build(work,dest,spec):
    root=work/'Kingfisher'
    manifest=set((work/'manifest.txt').read_text().splitlines())
    paths={str(p.relative_to(work)):p for p in root.rglob('*') if p.is_file() or p.is_symlink()}
    if set(paths)!=manifest or any(p.is_symlink() or not p.is_file() for p in paths.values()):
        raise ValueError('Deployment source does not match manifest')
    entries={name:p.read_bytes() for name,p in paths.items()}
    def get(name):return update_text(entries['Kingfisher/'+name].decode(),spec)
    def put(name,text):entries['Kingfisher/'+name]=text.encode()
    mac,win=launchers(get('Start.command'),get('Start.ps1'),spec)
    mac=once(mac,'saved_user=alex','[ -f instance.user ] || { echo USER_REQUIRED; exit 7; }')
    win=once(win,"$savedUser='alex'","if (!(Test-Path instance.user)) { throw 'USER_REQUIRED' }")
    put('Start.command',mac)
    put('Start.ps1',win)
    env=spec['environment']
    if "residential" not in spec["routes"]:del entries["Kingfisher/bundle/template.json"]
    if "vps" not in spec["routes"]:del entries["Kingfisher/bundle/template-vps.json"]
    put('bundle/enroll.py',enrollment(get('bundle/enroll.py'),env))
    gateway=once(get('bundle/gateway.sh'),'test -s /identity/ready',f"""test "$(cat /identity/environment)" = '{env}'
test -s /identity/ready""")
    put('bundle/gateway.sh',gateway)
    relay_profile=dict(environment=env,server=spec['server'],demo=spec['demo'],
                       ports={key:node['port'] for key,node in spec['routes'].items()})
    relay=once(get('bundle/relay.py'),'PROFILE = None','PROFILE = '+repr(relay_profile))
    compile(relay,'relay.py','exec')
    put('bundle/relay.py',relay)
    for name in ('session.sh','verify.sh'):
        put('bundle/'+name,get('bundle/'+name))
    compose=get('bundle/compose.yaml')
    for role in ('net','lan','desktop'):
        label='      io.kingfisher.transport: physical-relay\n' if role=='net' else ''
        compose=once(compose,'\n  '+role+':\n',f'\n  {role}:\n    labels:\n      io.goldcage.environment: "{env}"\n{label}')
    put('bundle/compose.yaml',compose)
    for route,name in [('residential','template.json'),('vps','template-vps.json')]:
        if route not in spec["routes"]:continue
        obj=json.loads(get('bundle/'+name))
        node,=obj['outbounds']
        node.update(server=spec['server'],server_port=spec['routes'][route]['port'])
        node['detour']='physical-relay'
        obj['outbounds'].append(dict(type='socks',tag='physical-relay',version='5',
                                     server='HOSTIP',server_port='RELAY_PORT',username='kingfisher',
                                     password='RELAY_KEY',bind_interface='eth0'))
        node['tls']['server_name']=spec['sni']
        node['tls']['reality']['public_key']=spec['routes'][route]['publicKey']
        put('bundle/'+name,json.dumps(obj,indent=2)+'\n')
    for path in ('AGENT-DEPLOY.md','先读我.txt'):
        put(path,notes(get(path),spec))
    put('GoldCage.json',json.dumps(spec,indent=2,sort_keys=True)+'\n')
    package=dest/'Kingfisher-Share.zip'
    write_zip(package,entries,set((work/'executables.txt').read_text().splitlines()))
    skill=work/'kingfisher-deploy'
    text=notes(update_text((skill/'SKILL.md.in').read_text(),spec),spec)
    digest=hashlib.sha256(package.read_bytes()).hexdigest()
    text=once(text,'@ARCHIVE_DIGEST@',digest)
    write_zip(dest/'kingfisher-deploy.zip',{
        'kingfisher-deploy/SKILL.md': text.encode(),
        'kingfisher-deploy/assets/Kingfisher-Share.zip':package.read_bytes(),
        'kingfisher-deploy/agents/openai.yaml':(skill/'agents/openai.yaml.in').read_bytes(),
        'kingfisher-deploy/references/AGENT-DEPLOY.md':entries['Kingfisher/AGENT-DEPLOY.md']})

def audit(user,p):
    forbidden=[v.encode() for k,v in p.items() if k.endswith(('_PRIVATE','_PASS','_UUID'))
               or k in ('SUB_TOKEN','SSH_HOST_KEY','PRIMARY_PUBLIC')]
    forbidden.extend(('"'+v+'"').encode() for k,v in p.items() if k.endswith('_SHORT'))
    forbidden.extend(b'@'+key+b'@' for key in (b'HOME_IP',b'VPS_IP',b'FRONT_SNI',b'PUBLIC_KEY',b'HOME_PORT',b'DIRECT_PORT',b'ARCHIVE_DIGEST'))
    def check(name,data):
        if name.endswith('.zip'):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for member in z.namelist():check(member,z.read(member))
            return
        if any(v in data for v in forbidden) or name.endswith(('.request','.permit','known_hosts','register.py','manage.py')):
            raise ValueError('Forbidden value in client artifact: '+name)
    for f in user.rglob('*'):
        if f.is_file():check(f.name,f.read_bytes())
