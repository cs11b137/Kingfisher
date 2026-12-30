# Kingfisher · Agent 操作入口

先读同目录 [SKILL.md](SKILL.md)，根据用户任务选择下方流程。直接使用当前受信任的仓库副本。用户只要求使用工具时，不改源码、不安装全局技能、不运行打包流程。维护或发布才读 [维护指南](docs/MAINTAINING.md)。

## 1. 定位与自检

1. 以本文件所在目录为根目录。若用户只提供私有仓库链接，先查找已授权的本地副本，必要时用已有 GitHub 登录克隆到新目录。不要覆盖工作区或索取令牌。
2. 在根目录用 Python 3.11+ 运行以下命令。Windows 将 `python3` 换成 `py -3`。跨目录调用使用脚本绝对路径。

```sh
python3 -IB scripts/kingfisher.py doctor --json
```

3. 未指定客户端时，`offline` 返回版本、edition 和工具可用性。若设置了 KINGFISHER_CLIENT，可能直接返回 `verified_files`。需要判断版本能力时仅在自检子进程中移除该变量。工具能力不等于用户授权。
4. 已有环境优先使用指定的 client 目录。核对 `doctor --client CLIENT --json` 的 demo、routes 和环境标识。演示包仅做离线验证，多个目标无法区分时只问缺失的目标。没有环境时仍可执行离线自检。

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
