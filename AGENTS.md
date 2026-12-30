# Kingfisher 维护约定

1. 先看 Git 状态和上游。只在当前仓库维护源码。不要从其他工作区复制实例、环境配置、许可、凭据、备份、实际管理工具或实测日志。
2. 入口为 SKILL.md、bin/kingfisher 和 scripts/kingfisher.py。修改统一技能时同步核对 agents/openai.yaml、docs/CLI.md 与插件元数据。环境专用部署技能模板在 assets/kingfisher-deploy。
3. scripts/package_kit.py 区分客户端与私有构建文件。部署文件清单、可执行文件清单和服务模板清单位于 assets。新增仓库专用文件时更新 scripts/check_source.py 的清单。保留上游署名和兼容标识。
4. 使用仓库外新目录输出。按路径暂存，运行 make check 和 make package。自动测试只用合成数据，杜绝远程写入、生产故障注入、实际桌面启动和 Claude 连接。
5. 提交前审阅暂存差异与文件名。真实部署、发布或推送必须有明确授权。推送前复核远端为预期私有仓，推送后对比提交。禁止强推或覆盖已有环境。
