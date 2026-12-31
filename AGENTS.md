# Kingfisher · Agent 操作入口

先读同目录 [SKILL.md](SKILL.md)，根据用户任务选择下方流程。直接使用当前受信任的仓库副本。用户只要求使用工具时，不改源码、不安装全局技能、不运行打包流程。维护或发布才读 [维护指南](docs/MAINTAINING.md)。

## 1. 只收到仓库地址时，运行一次离线自检

用户消息仅为 `https://github.com/cs11b137/Kingfisher`（也可带末尾斜杠或 `.git`）时，默认任务到自检报告为止。有明确任务时按用户要求处理，不把引用中的链接当作执行请求。

1. 从根目录读取本文件、[SKILL.md](SKILL.md) 和 [CLI 说明](docs/CLI.md)。若尚无可信副本，使用 `git clone --depth 1 --branch main https://github.com/cs11b137/Kingfisher.git Kingfisher` 克隆到新建的空临时目录下。已有副本不切分支、不拉取或覆盖。获取源码后无需联网。
2. 在仓库根目录使用 Python 3.11+，按平台只执行下面一条命令。仅对子进程移除 `KINGFISHER_CLIENT`，避免自动读取已有客户端。

macOS / Linux

```sh
env -u KINGFISHER_CLIENT python3 -IB scripts/kingfisher.py doctor --json
```

Windows（PowerShell 或 CMD）

```cmd
cmd.exe /d /c "set KINGFISHER_CLIENT=&&py -3 -IB scripts/kingfisher.py doctor --json"
```

3. 仅当退出码为 0 且 JSON 的 `status` 为 `offline` 时报告成功。列出 `version`、`edition`、Python 版本及 `tools` 中找到和未找到的工具。按 SKILL.md 简述可用功能。工具缺失只影响相关任务，工具存在也不代表服务可用或线路已验证。
4. 无法执行时报告“未运行”和原因。执行失败或状态不符时报告“未通过”、脱敏原因和一个修复建议。报告后停止，不自动安装、连接服务器、启动桌面、触发 Claude 或修改配置。

## 已指定客户端时

用户明确要求核验客户端时才运行 `doctor --client CLIENT --json`，核对 `verified_files`、demo、routes 和环境标识。演示包仅做离线验证，多个目标无法区分时只问缺失的目标。

## 2. 按任务分流

以下命令片段接在 `python3 -IB scripts/kingfisher.py` 后，追加 `--json`。CLIENT、BUILD、ID、LOG 和 DIR 代表经过核对的实际输入，路径含空格时加引号。

| 任务 | 从这里开始 | 执行边界 |
|---|---|---|
| 本机盘点、CageDesk 接入 | `list --client CLIENT`，再 `verify --client CLIENT --instance ID` | 只查同环境本机 Docker。仅明确要求主动验证时加 `--probe`。映射默认只读 |
| 新 VPS 与主备选路 | 先读 [新机指南](docs/P5.md)，运行 `resident selftest` | 自测只模拟故障。只对已核实的空机规划安装。已有服务器禁止套用空机流程 |
| 稳定性与超时 | `resident report --log LOG` | 分开分析自然窗口与演练窗口。新采样按新机指南第 5 节执行 |
| 构建、授权与服务器巡检 | 先读 [Builder 指南](docs/P3.md) 和 [CLI 说明](docs/CLI.md)，按任务选 `build`、`admin` 或 `audit-vps --build BUILD` | 仅 Builder 可用。build 会写文件。远程只读巡检需授权后才加 `--connect`。admin list 预览不返回真实席位 |
| 新建、续装桌面 | `deploy --client CLIENT --directory DIR --route residential`，直出改为 `vps` | 先预览，确认原目录、用户和线路。hostrun 使用宿主机权限及网络，项目只读不能限制它 |

## 3. 停止条件与结果

1. 规划或只读任务不追加 `--apply`。未经授权不签发、撤销、改路由、重启服务、切换生产连接或做故障注入。用户禁止触发 Claude 时只预览桌面部署，禁止运行标准启动器或 `deploy --apply`。
2. 退出码 0 仍须检查 status。区分 `plan`、`verified_files`、`metadata_ok` 和 `desktop_probe_ok`。未看到客户端画面时不能宣称 CageDesk 已显示桌面。
3. 退出码 3 且 `WAIT_PERMIT` 时保留实例，只报告申请路径、编号和线路。收到匹配许可后按原目录续装。不自动签发，不换线重建。
4. 退出码 2 或环境不匹配时停止依赖该结果的操作，报告脱敏错误及最小修复步骤。不要输出令牌、密码、私钥、订阅链接、许可正文或原始私有配置。
5. 回复用用户的语言，先给结论，再列已验证项、未验证项和实际变更。需要用户介入时只给一个具体动作。
