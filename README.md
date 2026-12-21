# LoreVault

![Python](https://img.shields.io/badge/Python-3.11+-blue?logo=python&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-green)
![Tests](https://img.shields.io/badge/tests-130%20passed-brightgreen)

**Local-first, zero-server-cost polite web archiver.** Describe a target site with a minimal YAML file; LoreVault crawls it at low frequency, cleans public articles and knowledge entries into local Markdown with YAML frontmatter, and uses SQLite for deduplication, checkpoint resume, and incremental updates.

---

## English Summary

LoreVault is a **local-first** web content archiving framework designed for researchers, archivists, and data hoarders who want stable, low-frequency snapshots of public web content without running a server. Key properties:

- **Polite by default** — respects `robots.txt`, rate-limits requests, circuit-breaks on errors, and ships with a `public_knowledge` preset (3s delay, strict robots, 3 retries).
- **Composable profiles** — switch to `commercial_targeted` for sites that allow more aggressive crawling (4s delay, 2 retries, browser UA).
- **Offline-first testing** — the full regression suite (130 tests) runs with zero network access via `httpx.MockTransport` and local fixtures.
- **Windows-native** — ships a one-click `scripts/run_site.cmd` launcher that works with `conda run`, no manual environment activation needed.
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
lv run nyfed_lse             :: 正式抓取（自动遵守 robots、限速、熔断、断点续传）
lv run nyfed_lse --max-pages 20   :: 临时覆盖单次上限（1~500）
lv run nyfed_lse --dry-run   :: 只跑发现层与过滤，打印前 20 条 URL，不抓正文
lv run nyfed_lse --refresh   :: 对已 done 的页面做增量重查（304 / 内容哈希比对）
lv sample <url> --out tests\fixtures\page.html --proxy   :: 抓单页原始 HTML 供离线调试
```

### Windows 一键启动（无需手动激活环境）

```bat
scripts\run_site.cmd nyfed_lse
scripts\run_site.cmd nyfed_lse --max-pages 20
scripts\run_site.cmd sep_philosophy --refresh
```

脚本内部执行 `conda run -n LoreVault lv run %*`，适合挂后台窗口或配
Task Scheduler 定时任务（单次上限受 `max_pages_per_run` 1~500 硬护栏约束）。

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
sites/          站点 YAML 配置
src/lorevault/  五层实现：config / frontier / fetcher / discovery / extractor + storage + runner
data/           SQLite 队列与审计库（gitignore）
output/         落盘 Markdown（gitignore）
tests/          离线测试套件 + fixtures
scripts/        Windows 一键启动脚本
docs/           规格说明书与规则
```

## License

MIT
