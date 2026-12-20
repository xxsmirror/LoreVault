# LoreVault — Agent 指南

LoreVault 是一个用于整理、管理与生成世界设定 / 虚构宇宙文档的项目。

## 项目结构

```
LoreVault/
├── docs/
│   ├── spec.md                 # 项目规格说明
│   └── rules/                 # 规则文档（单一事实来源）
├── sites/                     # 生成的静态站点输出
├── src/lorevault/             # 核心源码包
├── tests/fixtures/            # 测试固件
├── data/                       # 运行时数据（不进 Git）
├── output/                     # 生成产物（不进 Git）
├── AGENT.md                    # 本文件
├── HANDOFF.md                  # 交接文档
├── .env.example                # 环境变量示例
└── .gitignore
```

## 规则来源

所有项目规则以 `docs/rules/` 下的文档为准（单一事实来源）：

- `00-project-context.md` — 项目上下文
- `10-architecture.md` — 架构
- `20-coding-standards.md` — 编码标准
- `30-testing.md` — 测试
- `40-security.md` — 安全

项目整体规格见 `docs/spec.md`。

## 给 Agent 的约定

1. 在动手前先阅读 `docs/rules/` 下相关规则文档与 `docs/spec.md`。
2. 遵循 Conventional Commits 提交规范。
3. 不要把 `data/` 与 `output/` 的内容提交到仓库。
4. 变更涉及规则时，同步更新 `docs/rules/` 对应文档。

## 环境变量

参考 `.env.example`，真实密钥不要提交到仓库。
