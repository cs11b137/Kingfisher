from pathlib import Path
import os
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import portable
from portable import ROOT, Error, Instance, check, find_port, local_engine, lock


# Keep CLI state separate even in cross-platform PowerShell tests.
portable.BASE=Path(os.environ.get('LOCALAPPDATA', Path.home()/'AppData/Local'))/'CageProjects'
if portable.PROFILE:
    portable.BASE=portable.BASE/portable.PROFILE['environment']


def cli(args):
    check(sys.version_info>=(3,9),'Requires Python 3.9+.')
    local_engine()
    check(len(args)>=2 and args[0].isdigit() and 0<int(args[0])<=65535,'请指定本机桌面端口。')
    port=int(args.pop(0))
    key=find_port(port)
    check(key,'找不到支持独立映射的桌面。')
    with lock(key) as folder:
        desk=Instance(key,folder,port=port)
        action=args[0]
        if action!='list':
            desk.recover()
        if action=='check':
            desk.probe()
        elif action in ('ro','rw','remove'):
            check(len(args)==2,'请提供项目路径或目录名。')
            if action=='remove':
                rows=[i for i in desk.items if Path(i['path']).name!=args[1] and Path(i['path'])!=Path(args[1])]
                check(len(rows)!=len(desk.items),'未找到该项目。')
            else:
                path=Path(args[1]).expanduser()
                check(path.is_absolute() and path.resolve()==path,'请选择无链接的绝对路径。')
                rows=[i for i in desk.items if i['path']!=path.as_posix()]
                rows.append(dict(path=path.as_posix(),readOnly=action=='ro'))
            desk.apply(rows)
        else:
            check(action in ('list','restore'),'支持 list、ro、rw、remove、restore、check。')
        print('Desktop',desk.port,'|',desk.user,'|',desk.mode)
        for row in desk.items:
            print('RO' if row['readOnly'] else 'RW',row['path'],'->',ROOT+'/'+Path(row['path']).name)


if __name__=='__main__':
    try:
        cli(sys.argv[1:])
    except Error as error:
        sys.exit(str(error))
    except Exception as error:
        sys.exit('Project operation failed: '+type(error).__name__+'. Check the local engine and instance files.')
