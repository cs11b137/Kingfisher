"""CageDesk Kit has no legacy mount or migration fallback."""
import json
import os
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import portable

if __name__ == '__main__':
    os.umask(0o077)
    try:
        portable.check(portable.PROFILE, '缺少当前环境配置。')
        os.environ['DOCKER_HOST']='unix://'+str(Path.home()/'.orbstack/run/docker.sock')
        request=json.load(sys.stdin)
        result=portable.app_request(request)
        portable.check(result is not None, '请核对当前环境和实例端口。')
    except portable.Error as exc:
        result={'error':str(exc)}
    except Exception:
        result={'error':'无法确认本机实例与工作目录。'}
    print(json.dumps(result))
