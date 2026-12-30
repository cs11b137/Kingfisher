---
name: kingfisher
description: 在 Kingfisher 仓库内执行 VPS 住宅主备规划、稳定性分析、桌面部署预览和续装、授权管理或 CageDesk 诊断。适用于明确指定 Kingfisher 或其环境的任务。
---

# Kingfisher

1. 从当前文件所在目录向上三级定位仓库根目录，先读 [Agent 操作入口](../../../AGENTS.md) 与 [完整技能说明](../../../SKILL.md)。
2. 使用该根目录下的 `scripts/kingfisher.py`，从 `doctor --json` 开始。仅按任务读取相关文档。不要因加载本技能自动安装、打包、连接服务器或启动桌面。
3. 先核对目标、权限与返回状态。遇到 WAIT_PERMIT 时保留原实例和线路。报告实测范围及未验证项，不输出凭据或许可正文。
