# Kingfisher · Agent 部署说明

可直接给 Agent 发送以下任务。

> 在本机按 AGENT-DEPLOY.md 部署 Kingfisher-Share.zip。使用 agent 模式，保留独立授权、专线校验和断网保护，启用 hostrun 和独立工作目录。需要人工批准时停在该步骤，只说明下一步。成功后报告本地地址、用户名、出口和各项自检结果。不得输出或转发密码、私钥、许可内容或节点信息。

## 1. 确认目标

1. 仅在本人信任的 Mac 或 Windows 电脑上运行，使用当前用户和本机 Docker 引擎。检查 `docker context show`、`docker info --format '{{.OSType}}'` 和 `docker compose version`。需要 Linux 容器、支持 [isolated 内部网桥](https://docs.docker.com/engine/network/port-publishing/#gateway-modes) 的 Docker Engine（建议 28 或以上）、支持 [interface_name](https://docs.docker.com/reference/compose-file/services/#interface_name) 的 Compose 2.36 或以上、TUN、NET_ADMIN、nftables 和约 15 GB 可用空间。支持 Docker Desktop，Mac 也支持 OrbStack。禁止远程 Docker 上下文。
2. 新实例将原始 ZIP 完整解压到独立可写目录，进入包含 Start.command 和 Start.ps1 的 Kingfisher 文件夹。放在共享目录和网盘之外。每个实例单独解压，禁止复制已初始化目录、私钥、Docker 卷或其他实例的许可。
3. 下述原地升级仅用于不含旧映射脚本的共享版。升级前先 Stop，备份目录和卷，将新版文件覆盖到原目录，保留 instance.user（如有）、instance.id、instance.route（如有）、授权文件与卷。保留 instance.workspace（如有），不要删除原共享目录。不要用此流程覆盖单独安装的 alex 实例。
4. Mac 开启「系统设置 → 通用 → 共享 → 远程登录」，只允许目标用户。需要 tmux，上游初始化可通过已安装的 Homebrew 补装。Windows 使用本地账号，用户名用英文字母、数字、下划线等，勿用含空格、域或微软在线账户名。使用普通 PowerShell 启动，按系统提示由用户确认 UAC。若脚本被系统拦截，核对来源后由用户批准，不关闭系统安全策略。

### 物理网卡转发

1. Python 3.11+。在实例获批续装时，Start 为当前用户创建一个登录任务，Mac 使用 LaunchAgent，Windows 使用用户计划任务。凭据文件 instance.relay 仅供 net 只读挂载，禁止复制、输出或上传。
2. net 通过带认证的本机回环服务将加密连接转发到指定服务器入口。物理接口、地址或网关变化会关闭旧连接。缺少物理网络、强制 VPN 阻断或 Docker 无法访问回环时不提供直连备用路径。不要将服务改为局域网监听。
3. 转发服务存放在 Mac 的 ~/Library/Application Support/Kingfisher/relays 或 Windows 的 %LOCALAPPDATA%\Kingfisher\relays。Stop、disconnect 都会移除本实例的转发服务、登录任务和转发凭据。若部署中途失败，先保留实例状态以便检查，需要停止时使用原目录 Stop。Windows 仍需原生验收。

### 独立路由网关

1. Mac 和 Windows 均按实例编号分配独立内部网桥、网段和本地端口。启动器排除已占用的 Docker 网段，重启复用本项目的网段。并发创建发生地址冲突时逐个重新启动，禁止删除其他项目网络。
2. desktop 与 lan 共用网络，lan 负责设置路由和防火墙。桌面只应有 lo、eth0，默认路由经本实例的 .2 地址。仅 net 运行专线进程、连接 TUN 和读取专线授权。桌面不挂载 TUN 设备或授权卷。hostrun 仍允许在宿主机执行命令，不能据此承诺宿主机信息不可见。
3. 只读排查时按 instance.id 确认项目 gch-加编号。检查 net 和 lan 健康状态，在 desktop 查看 ip -4 route 和 /sys/class/net。若有 tun0 或默认路由错误，停止本次验收。旧版双容器需按升级流程处理。禁止接入其他实例的网关。
4. 网关中断时桌面无直连备用出口，网页也可能暂时不可用。修复后重跑原目录的启动器，使用新打印的本机端口。不要在共享生产线路上模拟断线。

## 2. 申请和启动

新建时可指定用户名，留空自动选择英文名。支持 3–24 位小写英文字母和数字，以字母开头，避开系统保留名。系统用户、用户组和网页登录名一致。不同实例可能随机选到同名，身份和密码仍然独立。保留 instance.user，续装沿用原名，旧共享版没有此文件时沿用 alex。不要通过修改文件给已有实例改名。

用户指定名称时，Mac 在路线参数后追加用户名，例如 `bash Start.command agent vps james`。Windows 在启动命令后追加 `-UserName james`。未指定用户名时省略该参数，由启动器自动生成。核对 instance.user 与启动器输出，USER_MISMATCH 时先核对原目录，不要重建数据卷。

新建时明确选择一条线路。未指定时先询问，不代选。

| 选项 | 参数 | 入口端口 | 唯一允许出口 | 管理目录 |
|---|---|---|---|---|
| 1 住宅专线 | residential | @HOME_PORT@ | @HOME_IP@ | Kingfisher-Admin |
| 2 VPS 直出 | vps | @DIRECT_PORT@ | @VPS_IP@ | Kingfisher-Direct-Admin |

住宅服务保留主备自动切换、恢复回切和双线失败阻断。VPS 通过独立加密网关连接直出服务，保留固定源地址和服务端健康检查。两种模式均不跨线路回退，也不回退到宿主机出口。两条线路都使用 96 DPI、GTK/Qt 两倍缩放并关闭 CSS 叠加缩放。

启动器将选择保存到 instance.route 和独立身份卷。继续时沿用原目录，可省略线路参数。首次无参数的 agent 会返回 6 和 ROUTE_REQUIRED。旧包没有线路记录时先核实原线路，仅按原线路升级。遇到 ROUTE_MISMATCH 请核对目录和参数，禁止改卷。更换线路要用新目录重新申请。不要覆盖已定制端口的实例。

在 Kingfisher 目录执行对应命令。下方以住宅为例，VPS 请把 residential 替换为 vps。首次构建可能需要数十分钟，构建下载使用宿主机网络。

**macOS**

```bash
bash Start.command agent residential
```

**Windows PowerShell**

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\Start.ps1 -Mode agent -Route residential
```

1. 输出 WAIT_PERMIT 且退出码为 3 时，记录 24 位实例编号和同名 .request 文件路径。请用户将所选线路和该文件一并交给管理 Mac。只传申请文件，不自行批准。
2. 管理者通过上表对应管理目录下的 Manage.command 核对编号、批准并交回同名 .permit。请使用新版动态管理端，授权和撤销通过服务器本地 HandlerService 生效，核验运行状态及持久配置。失败时不要使用旧版管理端或重启中转。目标机无需 VPS 密码或住宅节点账号。
3. 将 .permit 放在启动脚本旁，重跑同一条命令。已授权的实例直接启动。若仅想生成申请，把 agent 换为 prepare。
4. Windows 缺少 OpenSSH Server 时启动器会尝试安装并启动服务。管理员账号使用独立的 SID 公钥文件，首次配置会备份、验证 sshd_config 并重启服务，可能打断现有 SSH 会话。自定义 SSH 策略需要本机管理员核实。不要把实例公钥加到所有管理员通用的密钥文件。
5. agent 模式不显示桌面密码、不打开浏览器。用户本人用 Mac 的 Start.command 或 Windows 的 Start.cmd 打开桌面，在本地终端查看登录密码。不要让用户把密码发给 Agent。

## 3. 验收

1. 仅在退出码为 0、出现 `PASS hostrun SSH + 1/1 workspace` 和本机地址后报告成功。端口由 Docker 动态分配，使用本次输出。桌面和 Linux 用户均与 instance.user 一致，纯深灰背景，无顶部横幅。
2. 启动器检查独立网关的 TUN、出站和转发默认拒绝规则，以及桌面网卡和默认路由，验证未登录访问返回 401、所选用户可登录、实际显示分辨率密度为 96×96 DPI，api.ipify.org 和 checkip.amazonaws.com 均返回所选线路的唯一允许出口。启动检查无法保证第三方代理逐包不变，也不代表做过故障切换演练。
3. SSH 通过新建连接验证公钥免密登录，关闭密钥串联动。工作目录用临时随机文件验证容器写入、hostrun 在宿主机对应目录读取、容器删除。不要输出用户目录内容。需要额外核实时在容器终端运行 Mac 的 `hostrun -H uname -s` 或 Windows 的 `hostrun -H whoami`。
4. 报告格式为「本机地址 … ｜用户 … ｜独立网关 … ｜双源出口 … ｜SSH 通过/失败 ｜工作目录路径及读写结果 …」。未通过时说明失败步骤，不将“容器在运行”当作成功。

Mac 和 Windows 每个实例默认共享一个工作目录。宿主机用户主目录下的 `<用户名>-workspace` 映射到 `/workspace/code`。首次创建时若目录名已占用，自动追加实例编号，避免复用已有文件。保留 `instance.workspace`，续装时沿用原目录。目录丢失或指向链接时停止并核查。原有 code、技能库、桌面及下载目录不再挂载，也不会自动搬移文件。hostrun 仍以宿主机用户权限运行，能访问工作目录之外的文件。

验收时检查 desktop 的可写绑定挂载只有 `/workspace/code`，源目录与 instance.workspace 一致。禁止将其他实例、用户主目录或 Docker 套接字挂进桌面。

## 4. 权限与恢复

1. **hostrun 能以宿主机登录用户身份运行命令，权限超出工作目录。** 宿主机命令走宿主机网络。Claude 和 Claude Code 留在容器内运行，不得通过 hostrun 转发流量。仅向可信用户开放桌面。Docker 管理员能访问卷和网络命名空间。
2. 网关只准连接本机转发服务。hostrun 单独允许桌面连接宿主机 SSH。无需修改宿主机代理。桌面仅监听 127.0.0.1，不发布代理端口。授权失败或出口不符时停止排查，禁止切直连、放宽防火墙或把专线导入宿主机。服务端授权和本地 SSH 授权分别管理。
3. SSH 失败时检查远程登录、sshd、当前用户和 Docker 到宿主机 22 端口。新装 Windows OpenSSH 的默认入站规则限制为回环地址；若 Docker 后端来源不同，请管理员核实实际来源后最小范围放行。共享失败时检查 Docker 文件共享、系统隐私权限和云文件是否已下载。修复后重跑 agent。初始化失败也可能已有运行中的桌面或已写入的公钥。
4. 临时停止双击 Stop.command 或 Stop.cmd。要停止并移除本实例的 SSH 公钥，Mac 执行 `bash Start.command disconnect`，Windows 执行 `powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\Start.ps1 -Mode disconnect`。保留数据卷、宿主机服务和配置，再次 Start 会重新授权。Mac 上游工具会维护 ~/.zshenv 中带标记的环境配置。
5. 永久停用时先 disconnect，再联系管理 Mac 撤销对应 24 位编号。撤销阻止新连接，已建立的连接可能持续到关闭。不要删除其他实例、全局清理 Docker、删除整份 authorized_keys 或自动关闭共享的 SSH 服务。

## 项目映射由独立客户端管理

1. 一键工具只部署、启动和检查基础服务、hostrun 与独立工作目录。不要在部署中读取、写入、迁移、恢复或测试项目映射，也不要自动安装客户端。部署验收无需额外项目。宿主机需安装 Python 3.11+，Windows 需要 pythonw.exe。
2. Mac 新实例使用 CageDesk 1.6，按 ⌘N 添加本机端口，再按 ⇧⌘P 管理。Windows 单独下载并解压 CageProjects-Windows.zip，双击 Projects.cmd 输入端口。需要 Python 3.9+。两个客户端均使用本机 Docker。源码和打包说明见 https://github.com/cs11b137/CageDesk 。
3. OrbStack 有时会保留原挂载，桌面重启不等于撤销授权。重启后先用客户端核对或恢复映射，再使用项目。主机上的管理记录不挂入桌面。hostrun 从内存读取本次路径表，仍能以宿主机用户身份执行命令。只读只限制直接文件写入。
4. 本次拆分用于新部署。不要覆盖定制实例，也不要直接覆盖带有旧映射脚本的目录。旧版映射不会自动导入。升级前先由用户确认保留项目及权限，备份后按单独的升级计划处理。
