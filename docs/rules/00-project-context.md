# LoreVault 项目上下文

## 项目定位
LoreVault 是一个本地优先（Local-First）、零服务器成本的通用公开内容与知识站点采集框架。
核心目标：通过极简的 YAML 站点配置，低频、礼貌、稳定地在后台抓取目标网站的文章与知识条目，清洗为带 YAML Frontmatter 的本地 Markdown 文件，并借助 SQLite 实现去重、断点续传与增量更新。

## 运行环境与命令约定
- 操作系统：Windows
- Python 环境：Conda 虚拟环境 `LoreVault`（Python 3.11）
- 命令行入口：`lv`（如 `lv run <site_id>`、`lv status`、`lv inspect <site_id>`）
- 依赖安装：按切片需要由开发过程逐步安装，v1 保持极简，禁止引入重型爬虫框架（如 Scrapy）或重型 ORM（如 SQLAlchemy）。

## 首批验收靶场站（4 个公开知识站）
1. Liberty Street Economics (`libertystreeteconomics.newyorkfed.org`)：标准博客、Sitemap/专题发现与增量更新验证。
2. Stanford Encyclopedia of Philosophy (`plato.stanford.edu`)：种子列表、路径白名单（严格排除 `/archives/`）与去重验证。
3. Gwern.net (`gwern.net`)：复杂长文排版（脚注/侧边注/公式）、自定义 CSS 选择器接管与排除 `/doc/` 大文件验证。
4. Our World in Data (`ourworldindata.org`)：长文提纯与交互式图表占位降级为原链接验证。