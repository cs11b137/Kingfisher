# Kingfisher

Kingfisher 把住宅主备选路、VPS 直出、桌面部署和 CageDesk 接入放在同一套 Skill、CLI 和插件里。维护版本为 **0.7.0**，命令名为 `kingfisher`。

## 首次使用

在仓库根目录运行以下命令。需要 Python 3.11+、OpenSSL 3 和 Make。验收使用模拟输入，不启动桌面或登录服务器。

```sh
bin/kingfisher doctor --json
bin/kingfisher resident selftest
make package
```

安装包默认写入仓库旁的新目录 `Kingfisher-Kit-0.7.0`。可以用 `make package OUT="/path/to/new-directory"` 指定新目录。构建拒绝覆盖已有目录。Windows 可使用 `bin\kingfisher.cmd` 或 `py -3 -IB scripts/kingfisher.py`。

| 目标 | 入口 |
|---|---|
| 独立 Skill 与 CLI | [安装说明](docs/INSTALL.md) 中的 Kingfisher-Skill.zip |
| Codex 或 Claude Code 用户插件 | Kingfisher-Plugin.zip，插件名为 kingfisher |
| 私有构建、授权和只读巡检 | [Builder](docs/P3.md)，只在受信任的管理机使用 |
| 新 VPS 住宅主备与稳定性采样 | [服务器操作](docs/P5.md) 与 Kingfisher-Resident.pyz |
| 桌面部署、续装和项目映射 | [命令说明](docs/CLI.md) 与 [Agent 技能](SKILL.md) |

## 兼容与安全

1. 新版使用 `KINGFISHER_CLIENT` 或显式 `--client`。原 GoldCage Kit 的 schema 2 客户端可按原目录读取。保留 `GoldCage.json`、Docker 标签和服务状态目录，拒绝混用两个版本的部署包。不要在已有实例上执行空机安装。
2. 仓库只保存可复现构建的源码、未填值模板与合成测试数据。环境构建、实际管理工具、密钥、许可、私有配置、实例目录和备份必须留在仓库外。禁止把 Builder 或管理目录交给客户端。
3. `doctor` 与 `resident selftest` 可离线执行。启动标准桌面可能安装或连接 Claude。未获授权时只做离线检查和部署预览，保持现有线路和实例不变。

## 维护

1. 修改后按文件名暂存，再运行 `make check` 检查暂存区和回归测试。新增资源需同时更新相应清单，详见 [AGENTS.md](AGENTS.md)。
2. `make package` 重新构建并检查六项摘要、三种独立安装、插件标识及服务器包一致性。GitHub Actions 只运行测试与临时打包，不上传产物或执行部署。
3. 版本号以 [CLI](scripts/kingfisher.py) 的 VERSION 为准。同步更新安装文档和 [变更记录](CHANGELOG.md)，用通过验证的提交打版本标签。

桌面组件基于 [GoldCage](https://github.com/jidouqie/goldcage)，保留原作者署名、[许可](assets/Kingfisher/bundle/LICENSE)及[附加条款](assets/Kingfisher/bundle/LICENSE-NO-AI-TRAINING)。CageDesk 继续使用自身的应用名称。
