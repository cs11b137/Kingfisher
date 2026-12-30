# Kingfisher 变更记录

## 0.7.0 · 2026-12-30

1. 从 GoldCage Kit 0.6.0 的通用源文件建立独立仓库，统一 Kit、Skill、CLI、插件市场、环境部署包和服务器安装包名称。
2. 新命令为 `kingfisher`，插件为 `kingfisher@kingfisher-local` 或私有版 `kingfisher@kingfisher-private`。支持显式选择旧版 schema 2 客户端，按匹配的版本定位管理目录。
3. 保留原有住宅探测、限时重试、稳定性采样与离线汇总逻辑。新版本不会自动更新服务器或迁移实例。
4. 新增 Git 文件清单检查、安装包校验和离线自动回归。只维护源文件，发行物在受信任的本地目录生成。
