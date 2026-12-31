# Kingfisher Kit 0.8.0

需要 Python 3.11+。公开用户版仅含本地工具，部署前另需管理员提供完整 client 目录。PRIVATE 是管理员本机专用构建包，不要转发。保留原始 LICENSE 与 LICENSE-NO-AI-TRAINING。检查来自可信来源的 SHA256SUMS，再解压所需 ZIP。建议只选一种集成方式，同名插件与独立技能不要重复安装。

空机安装需要 x86_64、Python 3.10+ 和 systemd 249+。管理端构建需支持 X25519 的 OpenSSL 3+。新机只部署住宅主备时，先读发行目录的 [P5 操作说明](P5.md)。管理机安装 private 下的 Builder 插件或用其 install.py 复制完整技能。新 VPS 仅需 server/Kingfisher-Resident.pyz。公开版不包含服务器管理能力。未授权触发 Claude 服务时不要运行 Claude 命令、启动器或实际部署桌面。

## 新实例的网络路径

1. 仅添加插件或复制技能时不启动服务。使用 0.8.0 Builder 新建环境包，运行 `kingfisher doctor --client CLIENT` 确认 `transport` 为 `physical-relay`。旧包显示 `legacy-host-route`，不会自动迁移。
2. 获批续装时自动为当前用户注册每实例独立的转发服务。Mac 使用 LaunchAgent，Windows 使用登录计划任务。目标机需要 Python 3.11+，Windows 需带 pythonw.exe 和计划任务权限。请保留稳定的解释器路径。
3. 网关先加密再经本机回环转发，连接只允许发往本实例的服务器和端口。服务绑定当前物理 IPv4 接口，网络切换后重新选择，原连接可能重连。不会修改系统路由和代理规则。强制 VPN、网络过滤或无法访问宿主机回环的 Docker 后端可能阻断服务。Windows 尚需原生实测。
4. 若启动未通过，请在原目录检查网络和授权。Stop 停止本实例，移除该登录任务和转发凭据，保留数据与 SSH 授权。disconnect 还会清理本实例的 hostrun 公钥。切勿发送 instance.relay 文件。

## 1. 命令行或独立技能

在解压出来的 Kingfisher-Skill、Kingfisher-Plugin 或 Kingfisher-Builder-PRIVATE 目录运行。目标必须不存在。安装只复制文件，不改 PATH，不启动服务。以下示例选择临时目录进行离线试用。

```sh
sandbox=$(mktemp -d)
python3 -IB install.py --destination "$sandbox/kingfisher"
"$sandbox/kingfisher/bin/kingfisher" doctor --json
```

安装为独立技能时改用目标 ~/.codex/skills/kingfisher 或 ~/.claude/skills/kingfisher。Windows 可用 py -3 -IB install.py 和 bin\kingfisher.cmd。仅需 CLI 时选择其他独立目录。复制安装后可以移动整个 kingfisher 目录。

## 2. 原生插件

将解压后的插件目录保留在固定位置。在 Kingfisher-Plugin 内，按使用的 Agent 选择对应的两条命令。PRIVATE 版本将下方的 kingfisher-local 改为 kingfisher-private。插件与 CLI 共用同一技能，原生插件安装不修改 PATH。

```sh
codex plugin marketplace add "$PWD"
codex plugin add kingfisher@kingfisher-local
```

```sh
claude plugin marketplace add "$PWD"
claude plugin install kingfisher@kingfisher-local
```

重新打开会话，Codex 可输入「用 Kingfisher 做离线检查」，Claude Code 使用 `/kingfisher:kingfisher`。无需安装也能运行 `python3 -IB plugins/kingfisher/skills/kingfisher/scripts/kingfisher.py doctor --json`。更多命令见技能内 docs/CLI.md。

## 3. 移除

Codex 使用 `codex plugin remove kingfisher@kingfisher-local`，Claude Code 使用 `claude plugin uninstall kingfisher@kingfisher-local`。随后可按需移除对应本地市场。独立技能或 CLI 只需移走安装时指定的独立目录。保留实例、数据卷、授权和配置。移除工具不会停止实例或撤销授权。

住宅常驻选路在原预算内对尚未收到响应的连接超时最多重试一次。服务器包提供 measure，私有 CLI 提供 resident report --log。已有环境不自动迁移，禁止覆盖安装。先按服务器说明核对测量范围。
