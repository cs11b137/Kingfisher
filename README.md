# Kingfisher

把下面的地址单独发给能读取 GitHub 并执行本地命令的 Agent，即可让它按本页指引检查运行环境。无需安装插件或打包。

```text
https://github.com/cs11b137/Kingfisher
```

## Agent 只收到仓库地址时

1. 默认任务是完成一次离线自检。已有可信的当前仓库副本就直接使用，否则将 `main` 浅克隆到新的临时目录。不要覆盖现有工作区。
2. 先读根目录 [AGENTS.md](AGENTS.md) 和 [SKILL.md](SKILL.md)，按 AGENTS.md 第 1 节运行 `doctor --json`。仅检查本机工具，不读取已配置的客户端，不安装软件、不连接 VPS、不启动桌面。
3. 报告实测版本、可用能力和缺少的工具，然后停止。若无法读取仓库或执行命令，说明自检未运行和具体原因。

如果 Agent 只介绍了项目，可以补发一句「按 AGENTS.md 第 1 节完成离线自检」。

## 0.8.0 的新桌面

新版 Builder 构建的部署包在获批续装时自动启用物理网卡转发。网关保留 VLESS REALITY 加密和双源出口检查。仅允许当前实例访问指定入口，独立于宿主机代理规则。Mac 与 Windows 的安装条件、故障处理和旧包兼容见[安装说明](docs/INSTALL.md)。Windows 仍需实机验收。

## 常用任务

| 对 Agent 说 | 预期结果 |
|---|---|
| 检查指定 client 目录及本机实例，只读 | 核对包摘要、环境、实例和回环端口，注明是否实测出口 |
| 为一台全新 VPS 规划住宅主备，先不部署 | 列出前提、缺少的输入、检查顺序和回滚办法 |
| 分析这份选路日志，区分自然超时和故障演练 | 分窗口列出重试、成功、超时、取消和关断次数 |
| 为指定线路预览新桌面部署，不触发 Claude | 核对环境、目录、线路和宿主机权限，不启动实例 |
| 核对 CageDesk 能绑定哪个实例 | 说明实例、线路、端口与验证范围，不读取桌面密码 |

## Agent 入口

1. [AGENTS.md](AGENTS.md) 给出任务分流、执行边界和结果格式。[SKILL.md](SKILL.md) 是统一技能说明。
2. 仓库内的 [Kingfisher 技能](.agents/skills/kingfisher/SKILL.md) 可供支持工作区技能的 Agent 发现。其他 Agent 直接读取根目录指南即可。
3. 需要独立分发时查看 [安装说明](docs/INSTALL.md)。只有维护源码或发布版本时才需要 [维护指南](docs/MAINTAINING.md)。

仓库包含通用模板和合成测试数据。实际授权、凭据和实例文件留在对应环境。已有 GoldCage Kit schema 2 客户端可通过 `--client` 显式指定，保留原有配置、Docker 标签和服务状态路径。

桌面组件基于 [GoldCage](https://github.com/jidouqie/goldcage)，保留原作者署名、[许可](assets/Kingfisher/bundle/LICENSE)及[附加条款](assets/Kingfisher/bundle/LICENSE-NO-AI-TRAINING)。CageDesk 继续使用自身的应用名称。
