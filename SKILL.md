---
name: kingfisher
description: 用于 Kingfisher Kit 的新 VPS 住宅主备常驻部署、探测超时分析和稳定性采样、故障切换自测、VPS 配置构建、动态授权、住宅或 VPS 直出桌面的部署与续装、CageDesk 接入、项目映射和只读诊断。适用于明确提到 Kingfisher、CageDesk 或此套件的任务。不要用于普通 Docker、代理管理或旧版实例迁移。
---

# Kingfisher

从本文件所在目录定位脚本。使用绝对路径运行 `python3 -IB "<技能目录>/scripts/kingfisher.py" doctor --json`，Windows 可用 `py -3`。先读 [CLI 操作说明](docs/CLI.md)，再根据目标执行。所有路径以用户明确选择的文件或目录为准。无需切换到作者的项目目录。

1. 识别能力。doctor 的 edition 为 client 时只处理客户端，builder 才有 resident、build、audit-vps 和 admin。没有配置时仅做离线检查。需要已有环境时查找用户提供的 client 目录或 KINGFISHER_CLIENT，核验来源与摘要。拒绝演示包的实际部署。旧版没有环境标识，不接管或覆盖。
2. 新机住宅常驻只在 builder 中使用。先读 docs/P5.md，运行 resident selftest。新机只需 resident export 生成的服务器包，凭据在目标机输入。只用新机公开回执执行 build --residential-only。禁止将真实授权或其他环境凭据写进包。离线自测不能代替实机验收。排查自然超时按 docs/P5.md 第 5 节分开采集无故障窗口和演练窗口。已有日志用 resident report --log 离线汇总。不得为采样重装或重启已有环境。
3. 区分规划、检查和执行。规划和只读检查不用 --apply。list 和 verify 仅检查指定环境，除非用户明确要求主动检查，否则不加 --probe。不把元数据通过当成真实出口通过。
4. 核对 transport。physical-relay 需要 Python 3.11+，获批后会注册当前用户的登录转发服务，Stop 时移除。旧包 legacy-host-route 不自动迁移。部署前明确住宅 residential 或 VPS 直出 vps，缺失时只询问这一项。仅直出目标使用 --vps-only 构建并选择 vps，不需要住宅上游参数。告知 hostrun 使用宿主机用户权限和网络，项目只读权限不能约束它。对明确授权的新建或续装先预览，核对环境、原目录、线路和用户一致后再加 --apply。
5. WAIT_PERMIT 和退出码 3 表示等待批准。只报告申请路径、编号和线路。许可回到原实例后从原目录续装，禁止换线重建或自动签发。管理操作需明确授权及可信的私有构建。禁止在聊天、日志和提交中展示凭据、许可正文或私有配置。

**用户要求不触发 Claude 时只预览桌面部署，禁止运行标准启动器及 deploy --apply。** 由用户决定是否接入同环境 CageDesk、增删项目。新增映射默认只读。发生失败保留原数据、停在失败步骤，报告已验证与未验证项。禁止自动停止生产服务、修改宿主机代理、放宽防火墙、全局清理或跨线路回退。
