# LoreVault

![Python](https://img.shields.io/badge/Python-3.11+-blue?logo=python&logoColor=white)
![Version](https://img.shields.io/badge/version-v1.1.0-gold)
![License](https://img.shields.io/badge/license-MIT-green)
![Tests](https://img.shields.io/badge/tests-150%20passed-brightgreen)

**Local-first, zero-server-cost polite web archiver (v1.1.0).** Describe a target site with a minimal YAML file; LoreVault crawls it at low frequency, cleans public articles and knowledge entries into local Markdown with YAML frontmatter, and uses SQLite for deduplication, checkpoint resume, and incremental updates.

---

## English Summary

LoreVault is a **local-first** web content archiving framework designed for researchers, archivists, and data hoarders who want stable, low-frequency snapshots of public web content without running a server. Key properties:

- **Polite by default** — respects `robots.txt`, rate-limits requests, circuit-breaks on errors, and ships with a `public_knowledge` preset (3s delay, strict robots, 3 retries).
- **Composable profiles** — switch to `commercial_targeted` for sites that allow more aggressive crawling (4s delay, 2 retries, browser UA).
- **Ops-ready (v1.1.0)** — full failure tracking (`lv errors`, `lv run --retry-failed`), hot SQLite + output backups (`lv backup`), batch crawling of all enabled sites (`lv runall`), configurable storage paths (`LOREVAULT_OUTPUT_DIR` / `LOREVAULT_DB_PATH`), and a lightweight extractor plugin slot (`extractor.mode: plugin`).
- **Offline-first testing** — the full regression suite (150 tests) runs with zero network access via `httpx.MockTransport` and local fixtures.
- **Windows-native** — ships one-click `scripts/run_site.cmd` / `scripts/run_all.cmd` launchers that work with `conda run`, no manual environment activation needed, plus a one-liner `schtasks` setup for daily scheduled crawls.
- **Atomic writes** — Markdown files are written atomically (`.md.tmp` → rename), so a crash mid-write never leaves a half-written file.

---

## 3 分钟上手

### 1. 环境与安装

```bat
conda create -n LoreVault python=3.11 -y
conda activate LoreVault
cd E:\Space\LoreVault
pip install -e .
```

验证安装：`lv --help` 正常输出即成功。

### 2. 配置 .env（Clash 代理端口）

```bat
copy .env.example .env
```

打开 `.env`，确认 `LOREVAULT_PROXY_URL` 指向本机 Clash 的混合端口（常见 `7890` 或 `7897`）：

```ini
LOREVAULT_PROXY_URL=http://127.0.0.1:7897
```

站点 YAML 里 `use_proxy: true` 时才会读取该变量；不开代理的站点不受影响。

### 3. 常用 lv 命令

```bat
lv validate                  :: 校验所有站点 YAML，打印合并 profile 后的生效参数
lv validate nyfed_lse        :: 只校验单个站点
lv status                    :: 各站点队列统计（pending/done/failed/skipped）+ 最近一次运行
lv errors                    :: 查看最近失败记录（时间/站点/URL/状态码/错误原因），可加 [site_id] [--limit 20]
lv run nyfed_lse             :: 正式抓取（自动遵守 robots、限速、熔断、断点续传）
lv run nyfed_lse --max-pages 20   :: 临时覆盖单次上限（1~500）
lv run nyfed_lse --dry-run   :: 只跑发现层与过滤，打印前 20 条 URL，不抓正文
lv run nyfed_lse --refresh   :: 对已 done 的页面做增量重查（304 / 内容哈希比对）
lv run nyfed_lse --retry-failed :: 把 failed 项重置为 pending 后重跑
lv runall                    :: 顺序抓取 sites/ 下所有启用站点（enabled: false 可临时停用某站）
lv backup                    :: 热备 SQLite 库 + output/ 为带时间戳的 .zip（--out 可改目录）
lv sample <url> --out tests\fixtures\page.html --proxy   :: 抓单页原始 HTML 供离线调试
```

失败排查闭环：`lv errors` 定位失败原因 → `lv run <site_id> --retry-failed` 一键重置重跑；
失败的 URL 与错误原因会完整记录在 SQLite（`crawl_queue.error_msg` + `site_runs.error_detail`）。

### Windows 一键启动（无需手动激活环境）

```bat
scripts\run_site.cmd nyfed_lse
scripts\run_site.cmd nyfed_lse --max-pages 20
scripts\run_site.cmd sep_philosophy --refresh
```

脚本内部执行 `conda run -n LoreVault lv run %*`，适合挂后台窗口或配
Task Scheduler 定时任务（单次上限受 `max_pages_per_run` 1~500 硬护栏约束）。

### Windows 任务计划程序：每天自动抓取

以管理员身份打开cmd，注册一个每天 03:00 运行 `run_all.cmd` 的计划任务（一行命令）：

```bat
schtasks /Create /TN "LoreVaultDailyCrawl" /TR "\"C:\Program Files\LoreVault\scripts\run_all.cmd\"" /SC DAILY /ST 03:00 /F
```

（把 `/TR` 里的路径换成你机器上 `scripts\run_all.cmd` 的绝对路径。）

常用管理命令：

```bat
schtasks /Query /TN "LoreVaultDailyCrawl"     :: 查看任务状态
schtasks /Run /TN "LoreVaultDailyCrawl"       :: 立即手动触发一次
schtasks /Delete /TN "LoreVaultDailyCrawl" /F :: 删除任务
```

### 从备份 .zip 恢复（3 步）

`lv backup` 生成的 zip 内含 `lorevault.db`（数据库）与 `output/`（全部 Markdown）：

```bat
:: 1. 解压备份 zip 到任意目录
mkdir E:\Space\LoreVault\restore
tar -xf backups\lorevault-20261223-030000.zip -C E:\Space\LoreVault\restore

:: 2. 用 .env 指定数据库位置（或直接覆盖 data\lorevault.db）
::    在 .env 中加入：LOREVAULT_DB_PATH=E:\Space\LoreVault\restore\lorevault.db

:: 3. 把 output/ 移回项目目录（或同样用 LOREVAULT_OUTPUT_DIR 指定）
move E:\Space\LoreVault\restore\output E:\Space\LoreVault\output
```

恢复后运行 `lv status` 确认队列与文档数量，`lv run <site_id> --refresh` 校验增量链路。

---

## 2 分钟新增一个站点

在 `sites/` 下新建 `<site_id>.yaml`，最小可用配置如下：

```yaml
site_id: my_blog
name: "My Blog"
profile: public_knowledge        # 默认预设：strict robots + 3s 限速 + 3 次熔断
base_url: "https://example.com"
allowed_domains:
  - "example.com"
use_proxy: true                  # true 时强制读取 .env 的 LOREVAULT_PROXY_URL
max_pages_per_run: 30            # 硬护栏：必须为 1~500 的正整数

discovery:
  mode: sitemap                  # sitemap | list_page | url_list
  entry_urls:
    - "https://example.com/sitemap.xml"
  include_patterns:
    - "^https://example\\.com/202[4-6]/.*"
  exclude_patterns:
    - "/tag/"
    - "\\.(pdf|zip|png|jpg|jpeg|gif|mp4)$"
```

然后：

```bat
lv validate my_blog     :: 确认配置合法
lv run my_blog --dry-run   :: 先看发现与过滤结果是否干净
lv run my_blog
```

### 切换 commercial_targeted 预设

商业/受控站点可显式切换预设（`robots_policy: ignore`、4s 限速、2 次熔断、
浏览器 UA），其余字段照旧：

```yaml
site_id: paid_site
profile: commercial_targeted
base_url: "https://paid.example.com"
allowed_domains: ["paid.example.com"]
max_pages_per_run: 100
```

未声明的差异项自动继承 profile 默认值，详见 `docs/spec.md` 第 1.1 节。

---

## 常见排查

| 现象 | 排查方法 |
| --- | --- |
| 连接超时 / 全部 timeout | 确认 Clash 已启动且混合端口正确：`netstat -ano \| findstr 7897`；对照 Clash 设置页 Mixed Port 修改 `.env` |
| 403 Forbidden | 多半是节点或 UA 问题：换一个 Clash 节点重试；`public_knowledge` 预设自带礼貌 UA，若站点仍 403 可在 `fetcher.headers` 加自定义头，或对该站点显式声明 `profile: commercial_targeted` |
| 发现 0 条 URL | 手动浏览器访问 `discovery.entry_urls` 里的 Sitemap 路径确认可访问；确认 `include_patterns` 没把目标路径全部排除（先跑 `--dry-run` 看过滤前后数量） |
| `DependencyWarning: SOCKS support in urllib3 ... PySocks` | 第三方导入噪音（trafilatura 引入 urllib3 的 SOCKS 模块）。测试套件已在 `tests/conftest.py` 过滤；如需在终端消除：`pip install PySocks` |
| 抓取中断后想续传 | 直接重跑 `lv run <site_id>`：已 done 的页不重抓，pending 页自动继续（`lv status` 可查看队列） |
| 单页被跳过且 error 为 `empty/noise content` | 页面正文过短（<150 字符或 <15 词）被当作噪音跳过，属预期行为 |

## 测试

```bat
pytest -v     :: 全量离线回归（httpx.MockTransport + 本地 fixtures，零联网请求）
```

## 目录结构

```
sites/          站点 YAML 配置（enabled: false 可停用某站）
plugins/        可选解析插件（extractor.mode: plugin + extractor.plugin 动态加载）
src/lorevault/  五层实现：config / frontier / fetcher / discovery / extractor + storage + runner
data/           SQLite 队列与审计库（gitignore；可用 LOREVAULT_DB_PATH 改路径）
output/         落盘 Markdown（gitignore；可用 LOREVAULT_OUTPUT_DIR 改路径）
backups/       lv backup 生成的带时间戳 .zip
tests/          离线测试套件 + fixtures
scripts/        Windows 一键启动脚本（run_site.cmd / run_all.cmd）
docs/           规格说明书与规则
```

## License

MIT
