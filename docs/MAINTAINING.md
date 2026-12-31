# Kingfisher 维护约定

1. 先看 Git 状态和上游。只在当前仓库维护源码。不要从其他工作区复制实例、环境配置、许可、凭据、备份、实际管理工具或实测日志。
2. 仓库入口为 AGENTS.md、CLAUDE.md 与 .agents/skills/kingfisher/SKILL.md。安装版以根目录 SKILL.md 为准。修改统一技能时同步核对 agents/openai.yaml、docs/CLI.md 与插件元数据。环境专用部署技能模板在 assets/kingfisher-deploy。
3. scripts/package_kit.py 区分客户端与私有构建文件。部署文件清单、可执行文件清单和服务模板清单位于 assets。新增仓库专用文件时更新 scripts/check_source.py 的清单。保留上游署名和兼容标识。
4. 使用仓库外新目录输出。按路径暂存，运行 make check 和 make package。自动测试只用合成数据，杜绝远程写入、生产故障注入、实际桌面启动和 Claude 连接。
5. 提交前审阅暂存差异与文件名。真实部署、发布或推送必须有明确授权。推送前确认远端为公开仓库 cs11b137/Kingfisher，并检查所有待推送提交是否含有敏感数据，推送后对比提交。禁止强推或覆盖已有环境。

## 离线验收与打包

从仓库根目录运行。需要 Python 3.11+、OpenSSL 3 和 Make，完整测试还会使用 Docker Compose CLI 和 PowerShell。先按路径暂存需要验证的改动。

```sh
make check
make package
```

1. `make check` 对照源码清单检查 Git 暂存区和工作树，再执行回归与模拟故障切换。
2. `make package` 包含上述检查，默认输出到仓库旁的全新版本目录。自定义目录用 `make package OUT="/path/to/new-directory"`。六项摘要、三种独立安装、插件标识和服务器包一致性均须通过。
3. 只改仓库入口时，复核发行物摘要没有变化。发布新版本时以 scripts/kingfisher.py 的 VERSION 为准，同步安装文档和 CHANGELOG.md。GitHub Actions 仅做离线验证，不部署或上传产物。

## 可选的 Mac 隔离验收

在本地 OrbStack 上执行 `python3 -IB scripts/test_relay_lab.py`。需要已缓存的固定 sing-box 镜像和 OpenSSL。测试创建随机项目，限用本机回环模拟两套远端和 TLS 目标，运行真实 net 和 lan。验证认证、VLESS REALITY、断路、恢复和密钥拒绝后按项目清理。不会启动 desktop 或登录任务。此项独立于 make check，不能代替物理外网、真实 VPN 或 Windows 测试。
