# LoreVault — Agent 指南

LoreVault 是一个用于整理、管理与生成世界设定 / 虚构宇宙文档的项目。

## 项目结构

```
LoreVault/
├── docs/rules/        # 规则文档（单一事实来源）
├── sites/             # 生成的静态站点输出
├── src/lorevault/     # 核心源码包
├── tests/fixtures/    # 测试固件
├── data/              # 运行时数据（不进 Git）
├── output/            # 生成产物（不进 Git）
├── AGENTS.md          # 本文件
├── HANDOFF.md         # 交接文档
├── .env.example       # 环境变量示例
└── .gitignore
```

## 规则来源

所有项目规则以 `docs/rules/` 下的文档为准（单一事实来源）：

- `01-engineering.md` — 工程规范
- `02-git.md` — Git 规范
- `03-documentation.md` — 文档规范
- `04-code-style.md` — 代码风格
- `05-testing.md` — 测试规范

## 给 Agent 的约定

1. 在动手前先阅读 `docs/rules/` 下相关规则文档。
2. 遵循 Conventional Commits 提交规范。
3. 不要把 `data/` 与 `output/` 的内容提交到仓库。
4. 变更涉及规则时，同步更新 `docs/rules/` 对应文档。

## 环境变量

参考 `.env.example`，真实密钥不要提交到仓库。
