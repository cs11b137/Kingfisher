# Kingfisher CLI

Python 3.11+，标准库。下面的 kingfisher 指本套件的 bin/kingfisher，Windows 使用 bin/kingfisher.cmd。也可用 python3 -IB 加脚本绝对路径运行 scripts/kingfisher.py。默认输出可读 JSON，--json 输出单行。退出码 0 成功，2 错误，3 等待许可。工具只验证本地摘要一致性，来源可信性由接收方核对。不要执行未知来源的启动器、应用或管理工具。

**禁止触发 Claude 时只做离线检查和部署预览，不运行标准启动器或 deploy --apply。** doctor --client 输出可用线路，只有 residential 的环境不支持 vps。

## 用户版与完整版通用

CLIENT 指来自同一构建的完整 client 目录，包含 GoldCage.json、SHA256SUMS 和各个压缩包。可以用环境变量 KINGFISHER_CLIENT 代替 --client。不要把输出目录放入安装目录、工作目录映射或网盘。PATH 不需要修改。

| 操作 | 示例 |
|---|---|
| 离线检查 | `kingfisher doctor --json` 或 `kingfisher doctor --client CLIENT` |
| 本机实例 | `kingfisher list --client CLIENT`，只列出该环境的实例 |
| 核对实例 | `kingfisher verify --client CLIENT --instance ID`，使用 16 位本机实例编号 |
| Mac 客户端 | `kingfisher client --client CLIENT --platform mac --destination /path/to/CageDesk.app` |
| Windows 客户端 | `kingfisher client --client CLIENT --platform windows --destination D:\Tools\CageProjects-Windows.zip` |

1. doctor 不启动 Docker 或 SSH。list 和 verify 要求本机 Docker。verify 检查标签、三容器、健康状态、回环端口、线路和网络命名空间。--probe 会在核实过的桌面运行 verify.sh，主动检查登录、屏幕及双源出口。未验证 hostrun 时单独说明。
2. 新建先预览 `kingfisher deploy --client CLIENT --directory NEW_DIR --route residential --user tulip`。选择直出用 vps。指定完整的新实例目录，父目录需已存在。用户名可省略，线路不可代选。明确授权后追加 --apply。首次使用需要 Docker、宿主机 SSH 和对应平台的依赖，详情见包内 AGENT-DEPLOY.md。Windows 初装可能变更 SSH 服务。
3. 等待许可时交给相应管理者。用 `kingfisher deploy --client CLIENT --directory ORIGINAL_DIR --permit FILE --apply` 续装。保留原部署目录、卷、工作目录和授权。目录或脚本校验失败时停止，不要覆盖。新包不用于旧版迁移。
4. client 默认只预览，追加 --apply 仅复制到新路径。Mac 打开同环境 CageDesk，按 ⌘N 选择已核实的实例，⇧⌘P 管理项目。Windows 解压后运行 Projects.cmd。客户端复制不会打开应用或导入登录凭据。
5. `kingfisher project list --client CLIENT --instance ID` 查看保存记录。改为 add 或 remove 并指定 --path PATH 可预览，--apply 才执行。仅在明确指定读写时用 add --write。挂载操作会核对已保存映射并同步 hostrun 路径，退出客户端不会自动撤销。

## 物理网卡转发

1. 查看 `doctor --client CLIENT` 和部署预览的 `transport`。0.8.0 新构建为 `physical-relay`，旧部署包为 `legacy-host-route`。单独更新工具不会改变既有线路。仅在获批并实际部署后注册当前用户的登录任务。
2. net 通过宿主机回环的实例认证连接转发加密流量。Mac 使用 IP_BOUND_IF，Windows 使用 IP_UNICAST_IF 和源地址绑定。仅允许指定 IPv4 和 TCP 端口。服务轮询物理默认网卡、地址和网关，变化时关闭旧连接。未检测到物理出口、认证失败或服务停止时不提供其他路径。强制 VPN 可能有更高优先级。
3. `verify` 检查新实例的只读挂载和标签。`verify --probe` 主动核对双源出口。镜像拉取、hostrun 及其他宿主机应用仍使用原网络。请勿删除已有桌面的代理排除项。
4. 出现 `PHYSICAL_RELAY_FAILED` 时，核对 Python 3.11+、本机当前用户登录任务、物理 IPv4 默认网关、专线入口和 Docker 到宿主机回环的连通性。不要放开 LAN 监听或停用组织安全策略。用原目录的 Stop 清理本实例转发服务，重新 Start 会重建。不要复制或公开 instance.relay。

## 仅限私有完整版

1. `kingfisher build --demo --output NEW_DIR` 本地构建演示树。加 --mac 编译 Mac 应用。演示参数不可部署，构建不安装服务器、不连接网络。真实参数及系统依赖见完整版 docs/P3.md。
2. `kingfisher build --example` 输出模拟参数。真实文件由管理者在套件外保管，权限 0600。使用 `kingfisher build --params FILE --output NEW_DIR --mac`。只将 client 子目录交给可信设备，private 仅留在管理员电脑。不要用整个构建目录作为分发包。
3. 管理前核对可信构建根目录 BUILD、环境和线路。使用 `kingfisher admin list --build BUILD --route residential`，授权用 grant --request FILE，撤销用 revoke --id ID。这里的 ID 是 24 位申请编号。均先预览，明确授权后追加 --apply 才通过 SSH 调用管理端。密码只在本地交互终端输入。撤销阻止新连接，已有连接可能持续。
4. `kingfisher audit-vps --build BUILD` 仅预览。明确要求远程只读核对时加 --connect。仅限已部署相应服务且主机公钥已核对的服务器。检查服务、回环监听、防火墙有效期和具名授权一致性，不修改线路。

仅直出环境用 `kingfisher build --example --vps-only` 查看参数，并在真实构建时保留 --vps-only。只支持 --route vps。


## 新 VPS 仅住宅主备

1. 先读 [新机部署与回滚](P5.md)。运行 `kingfisher resident selftest` 离线演练，再用 `kingfisher resident export --output /path/to/new.pyz` 生成服务器包。两者均不使用 SSH。
2. 仅使用新机成功安装后返回的公开文件。运行 `kingfisher build --residential-only --params /path/to/public.json --output NEW_DIR --mac`。离线体验用 --demo 替代 --params 及其路径。--example 只展示公开文件的模拟格式，上游输入示例由服务器包的 example 命令提供。
3. 住宅授权仅使用本次构建中的 Kingfisher-Admin。可撤销最后一个临时席位，服务保持零席位运行。管理与审计都需使用本次 BUILD。
4. 分析自然超时时，在已授权的实验机运行服务器包 measure，先预览时长和目标。具体命令和统计口径见 [稳定性采样](P5.md)。已有完整日志可用 `kingfisher resident report --log /path/to/cres-fast.log --json` 离线汇总，无需 SSH，不显示原始日志。不要把演练窗口混入自然超时统计。
