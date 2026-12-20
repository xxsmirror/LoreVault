# LoreVault Agent 协作入口

在修改任何代码或执行命令前，请先阅读以下规范文件：
1. `docs/rules/00-project-context.md`（项目背景与 Conda 环境）
2. `docs/rules/10-architecture.md`（五层架构与机制/策略分离）
3. `docs/rules/20-coding-standards.md`（编码标准、代理与优雅退出）
4. `docs/rules/30-testing.md`（离线测试红线与验收要求）
5. `docs/rules/40-security.md`（安全护栏与密钥管理）

当前开发任务、数据契约与切片边界详见 `docs/spec.md`，进度交接详见 `HANDOFF.md`。
每次只执行当前指定的单个切片，严禁越界修改未授权目录，切片完成后必须跑通 `pytest -q`。