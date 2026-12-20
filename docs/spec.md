# LoreVault 规格说明书与切片任务单 (v1.0)

## 0. 项目与代理基础约定
- 项目名：`LoreVault`，Conda Python 3.11 环境：`LoreVault`，CLI 入口：`lv`（通过 `pyproject.toml` 注册 `lv = "lorevault.cli:main"` 并以 `pip install -e .` 可编辑安装）。
- 本地代理环境变量：`LOREVAULT_PROXY_URL`（默认本机 Clash 端口 `http://127.0.0.1:7897`，由 `.env` 加载，不进 Git）。
- 核心依赖（按切片逐步安装）：
  - 切片 1：`pydantic`、`pyyaml`、`python-dotenv`、`pytest`
  - 切片 2：`httpx`、`beautifulsoup4`、`lxml`
  - 切片 3：`trafilatura`
  - 切片 4（可选动态引擎）：`playwright`

---

## 1. 核心数据契约 (Data Contracts)

### 1.1 站点 YAML 配置 Schema (`sites/<site_id>.yaml`)
系统内置两套 `profile` 预设，站点 YAML 只需声明差异项，由 Pydantic 校验并合并默认值：

- `public_knowledge`（默认预设，适用于学术/公益/个人博客/政府站）：
  - `robots_policy`: `"strict"`
  - `rate_limit.min_delay_sec`: `3.0`
  - `rate_limit.jitter_sec`: `2.0`
  - `rate_limit.concurrency`: `1`
  - `circuit_breaker.max_consecutive_errors`: `3`
  - `circuit_breaker.error_statuses`: `[403, 429, 500, 502, 503, 504]`
  - `fetcher.engine`: `"httpx"`
  - `fetcher.user_agent`: `"LoreVault/0.1 (Personal Local Knowledge Archiver; polite-crawler)"`

- `commercial_targeted`（按需显式切换）：
  - `robots_policy`: `"ignore"`
  - `rate_limit.min_delay_sec`: `4.0`
  - `rate_limit.jitter_sec`: `2.5`
  - `rate_limit.concurrency`: `1`
  - `circuit_breaker.max_consecutive_errors`: `2`
  - `circuit_breaker.error_statuses`: `[403, 429, 500, 502, 503, 504]`
  - `fetcher.engine`: `"httpx"`
  - `fetcher.user_agent`: 常规现代桌面浏览器 UA

完整 YAML 字段示例：

    site_id: nyfed_lse
    name: "Liberty Street Economics"
    profile: public_knowledge          # 可选: public_knowledge | commercial_targeted
    base_url: "https://libertystreeteconomics.newyorkfed.org"
    allowed_domains:
      - "libertystreeteconomics.newyorkfed.org"
    use_proxy: true                    # true 时强制读取 .env 的 LOREVAULT_PROXY_URL
    robots_policy: strict              # strict | warn | ignore（不填则继承 profile）
    max_pages_per_run: 30              # 底座硬护栏：必须为 1~500 的正整数，禁止无上限

    discovery:
      mode: sitemap                    # sitemap | list_page | url_list
      entry_urls:
        - "https://libertystreeteconomics.newyorkfed.org/sitemap.xml"
      # list_page 模式专用：
      link_selector: null              # 如 "article h2 a"
      next_page_selector: null         # 如 "a.next-page"
      max_discovery_pages: 5           # 翻页发现上限
      # 路径白名单与黑名单（正则，作用于规范化后的 URL）：
      include_patterns:
        - "^https://libertystreeteconomics\\.newyorkfed\\.org/202[4-6]/.*"
      exclude_patterns:
        - "/tag/"
        - "/author/"
        - "\\.(pdf|zip|png|jpg|jpeg|gif|mp4)$"

    rate_limit:
      min_delay_sec: 3.0
      jitter_sec: 2.0
      concurrency: 1

    fetcher:
      engine: httpx                    # httpx | playwright
      timeout_sec: 20.0
      max_bytes: 10485760              # 10 MB 单页上限
      cookie_env: null                 # 仅填环境变量名，禁止明文 Cookie
      headers: {}                      # 额外自定义请求头

    extractor:
      mode: auto                       # auto (trafilatura) | selector (CSS精准接管)
      content_selector: null           # mode=selector 时必填，如 "main#markdownBody"
      remove_selectors: []             # 提取前需剔除的噪音节点，如 [".sidebar", "nav"]
      download_images: false           # v1 默认 false；true 时下载图片到同级 assets/
      preserve_embed_links: true       # 将 iframe/交互图表占位替换为原链接引用

### 1.2 SQLite 数据库表结构 (`data/lorevault.db`)
连接初始化必须执行：`PRAGMA journal_mode=WAL; PRAGMA busy_timeout=5000;`

表 1：`crawl_queue`（任务队列与断点续传核心）

    CREATE TABLE IF NOT EXISTS crawl_queue (
        url_hash        TEXT PRIMARY KEY,       -- SHA-256(normalized_url)
        site_id         TEXT NOT NULL,
        url             TEXT NOT NULL UNIQUE,   -- 规范化后的 URL
        status          TEXT NOT NULL,          -- pending | done | failed | skipped
        depth           INTEGER NOT NULL DEFAULT 0,
        retry_count     INTEGER NOT NULL DEFAULT 0,
        http_status     INTEGER,
        error_msg       TEXT,
        discovered_at   TEXT NOT NULL,          -- ISO-8601 UTC
        updated_at      TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_queue_site_status ON crawl_queue(site_id, status);

表 2：`documents`（文档元数据与正文增量指纹）

    CREATE TABLE IF NOT EXISTS documents (
        url_hash        TEXT PRIMARY KEY,
        site_id         TEXT NOT NULL,
        url             TEXT NOT NULL,
        title           TEXT,
        author          TEXT,
        published_at    TEXT,
        content_hash    TEXT NOT NULL,          -- SHA-256(清洗后的纯正文 Markdown)
        etag            TEXT,                   -- HTTP ETag（供增量校验）
        last_modified   TEXT,                   -- HTTP Last-Modified
        file_path       TEXT NOT NULL,          -- 相对 output/ 的落盘路径
        word_count      INTEGER NOT NULL DEFAULT 0,
        fetched_at      TEXT NOT NULL,
        updated_at      TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_docs_site ON documents(site_id);

表 3：`site_runs`（每次运行审计记录）

    CREATE TABLE IF NOT EXISTS site_runs (
        run_id          INTEGER PRIMARY KEY AUTOINCREMENT,
        site_id         TEXT NOT NULL,
        started_at      TEXT NOT NULL,
        finished_at     TEXT,
        pages_fetched   INTEGER NOT NULL DEFAULT 0,
        pages_saved     INTEGER NOT NULL DEFAULT 0,
        pages_unchanged INTEGER NOT NULL DEFAULT 0,
        pages_failed    INTEGER NOT NULL DEFAULT 0,
        stop_reason     TEXT                    -- completed | max_pages | circuit_breaker | interrupted
    );

### 1.3 本地 Markdown 落盘规范 (`output/<site_id>/...`)
- 路径映射：按规范化 URL 的路径段生成安全文件名（替换 Windows 非法字符 `<>:"/\|?*`，单段限长 80 字符，末尾加 8 位 `url_hash` 短后缀防重名），例：
  `output/nyfed_lse/2025/03/article-slug_a1b2c3d4.md`
- 原子写入：先写 `*.md.tmp`，成功后 `os.replace` 覆盖目标文件，UTF-8 编码。
- 文件头部必须包含标准 YAML Frontmatter：

    ---
    title: "文章标题"
    site_id: "nyfed_lse"
    source_url: "https://..."
    author: "作者名或空"
    published_at: "2025-03-10"
    fetched_at: "2026-12-20T18:00:00Z"
    content_hash: "sha256..."
    ---

    # 文章标题

    正文 Markdown 内容...

### 1.4 CLI 命令契约 (`lv`)
- `lv validate [site_id]`：校验所有或指定站点 YAML 配置是否合法，打印合并 `profile` 后的生效参数。
- `lv run <site_id> [--max-pages N] [--dry-run] [--refresh]`：
  - `--max-pages N`：临时覆盖单次上限（仍受 1~500 约束）。
  - `--dry-run`：仅运行发现层与路径过滤，打印前 20 条待抓取 URL 及总数，不抓取正文、不写盘。
  - `--refresh`：将已 `done` 页面重新检查更新（带 `If-None-Match` / `If-Modified-Since` 或比对 `content_hash`）。
- `lv status [site_id]`：输出各站点队列统计（pending / done / failed / skipped）、已落盘文档数及最近一次运行状态。
- `lv sample <url> --out <path> [--proxy]`：零侵入采样工具，抓取单个 URL 的原始 HTML 保存到 `tests/fixtures/` 供离线测试使用。

---

## 2. 分步开发切片任务单 (Sliced Iteration Plan)

每次新开 Agent 窗口只执行 **1 个切片**。切片完成必须跑通 `pytest -q` 并提交一次 `git commit`。

### 切片 1：地基 — 配置校验、URL 规范化与 SQLite 队列层
- **目标**：搭建包结构与 `lv` 入口，完成 YAML 配置模型（含双 profile 合并）、URL 规范化与过滤规则、SQLite WAL 数据库与任务队列操作。
- **允许修改目录**：`pyproject.toml`、`src/lorevault/__init__.py`、`src/lorevault/config/`、`src/lorevault/frontier/`、`src/lorevault/cli.py`、`tests/test_config.py`、`tests/test_frontier.py`、`HANDOFF.md`
- **禁止触碰目录**：`docs/rules/`、`sites/`（真实站点配置留到切片 3/4）、`output/`、`data/`
- **核心交付**：
  1. `pyproject.toml` 定义项目与 `lv` 命令，在 `LoreVault` 环境中安装依赖并执行 `pip install -e .`。
  2. `config/models.py` 与 `config/loader.py`：加载 YAML、按 `profile` 合并默认值、校验 `max_pages_per_run` 护栏（1~500）与 `cookie_env` 安全规则。
  3. `frontier/url_utils.py`：URL 规范化（转小写域名、移除 `#fragment`、清理常见追踪参数 `utm_*`、排序 query 参数、处理相对路径）、域名白名单与 include/exclude 正则过滤。
  4. `frontier/db.py`：建表（`crawl_queue` / `documents` / `site_runs`）、WAL 初始化、批量入队（自动去重）、弹出下一条 `pending`、状态更新与断点统计。
  5. `cli.py` 先实现 `lv validate` 和 `lv status`。
- **验收标准**：
  - 自动化：`pytest -q` 全部通过（覆盖双 profile 合并、非法配置拦截、URL 去重/锚点剥离/`/archives/` 过滤、SQLite 断点状态流转）。
  - 手工：终端执行 `lv --help` 和 `lv status` 正常返回。
- **Git Commit**：`feat(slice1): add config schema, URL normalizer, SQLite frontier and CLI skeleton`

---

### 切片 2：抓手 — 礼貌抓取器、Robots 门卫、熔断器与发现层
- **目标**：实现可插拔 `BaseFetcher` 接口与 `HttpxFetcher`（强制 `trust_env=False` + 显式读取 `LOREVAULT_PROXY_URL`）、三档 `robots_policy` 门卫、限速与异常熔断器，以及三种链接发现器（`sitemap` / `list_page` / `url_list`）。
- **允许修改目录**：`src/lorevault/fetcher/`、`src/lorevault/discovery/`、`src/lorevault/cli.py`、`tests/test_fetcher.py`、`tests/test_discovery.py`、`HANDOFF.md`
- **禁止触碰目录**：`docs/rules/`、`src/lorevault/config/`（除非补充必要字段并保留兼容）、`src/lorevault/frontier/`
- **核心交付**：
  1. `fetcher/base.py`：定义 `FetchResult` 与 `BaseFetcher` 抽象类。
  2. `fetcher/robots.py`：解析并按域名缓存 `robots.txt`，严格实现 `strict` / `warn` / `ignore` 三档行为，支持读取 `Crawl-delay`。
  3. `fetcher/rate_limit.py` 与 `fetcher/circuit_breaker.py`：单域名限速+随机抖动；连续 403/429/5xx 指数退避与熔断停机信号。
  4. `fetcher/httpx_fetcher.py`：强制 `trust_env=False`，仅在 `use_proxy=True` 时读取 `.env` 中的 `LOREVAULT_PROXY_URL`；校验 `Content-Type` 与 `max_bytes` 上限。
  5. `discovery/`：实现 Sitemap（含 Sitemap Index 嵌套解析）、列表页 CSS 翻页提取、静态 URL 清单导入。
  6. `cli.py` 补全 `lv sample` 与 `lv run --dry-run`。
- **验收标准**：
  - 自动化：`pytest -q` 全部通过（全部使用 `httpx.MockTransport` 离线模拟：验证 429 触发熔断、三档 robots 行为、代理参数注入、嵌套 Sitemap 解析、翻页上限）。
  - 手工（需开启 Clash 7897）：运行 `lv sample` 抓 1 页 Liberty Street Economics 存入 `tests/fixtures/` 验证代理通道畅通。
- **Git Commit**：`feat(slice2): add httpx fetcher, robots policy, circuit breaker and discovery`

---

### 切片 3：提纯与端到端闭环 — Extractor、Storage 与首站跑通 (NY Fed)
- **目标**：接入 `trafilatura` 正文提取与自定义 `content_selector` 降级接管，实现 Markdown 原子落盘与双写，串联完整 `lv run` 主循环（含 `SIGINT` 优雅退出），跑通第一个靶场站 **Liberty Street Economics**。
- **允许修改目录**：`src/lorevault/extractor/`、`src/lorevault/storage/`、`src/lorevault/runner.py`、`src/lorevault/cli.py`、`sites/nyfed_lse.yaml`、`tests/fixtures/`、`tests/test_extractor.py`、`tests/test_runner.py`、`HANDOFF.md`
- **禁止触碰目录**：`docs/rules/`
- **核心交付**：
  1. `extractor/html_extractor.py`：
     - `auto` 模式：`trafilatura` 提取正文、标题、作者、日期转 Markdown。
     - `selector` 模式：用 BeautifulSoup 按 `remove_selectors` 清洗噪音后，提取 `content_selector` 节点并转干净 Markdown。
     - 保留交互图表/iframe 占位链接（`preserve_embed_links`）。
  2. `storage/markdown_store.py`：安全路径生成、YAML Frontmatter 拼装、临时文件原子写入、`content_hash` 计算。
  3. `runner.py`：串联 Discovery -> Frontier -> Robots -> Fetcher -> Extractor -> Storage，捕获 `Ctrl+C` 优雅收尾并写入 `site_runs` 审计记录。
  4. 新增 `sites/nyfed_lse.yaml`，配置 `max_pages_per_run: 10`。
- **验收标准**：
  - 自动化：`pytest -q` 全部通过（基于 `tests/fixtures/` 离线 HTML 测试正文提取、原子写盘、模拟 `max_pages_per_run` 刹车与中断续传）。
  - 手工：先跑 `lv run nyfed_lse --dry-run` 确认链接过滤干净，再跑 `lv run nyfed_lse --max-pages 5`，检查 `output/nyfed_lse/` 生成的 5 篇 Markdown 质量，随后再跑一次确认 0 重复抓取。
- **Git Commit**：`feat(slice3): add extractor, atomic markdown storage, runner and nyfed_lse site`

---

### 切片 4：四站全通、增量更新与进阶能力 (SEP / Gwern / OWID + Playwright 插槽)
- **目标**：实现 `--refresh` 正文哈希增量更新与可选图片本地化，接入剩余三个靶场站配置并基于真实离线样本调优清洗规则，补齐 `PlaywrightFetcher` 动态渲染引擎插槽（按需加载，不强依赖安装）。
- **允许修改目录**：`src/lorevault/fetcher/playwright_fetcher.py`、`src/lorevault/extractor/`、`src/lorevault/runner.py`、`sites/`、`tests/fixtures/`、`tests/test_incremental.py`、`tests/test_sites_extract.py`、`HANDOFF.md`
- **禁止触碰目录**：`docs/rules/`
- **核心交付**：
  1. 增量更新逻辑：复抓时优先携带 `If-None-Match` / `If-Modified-Since` 处理 `304 Not Modified`，若返回 200 则比对 `content_hash`，内容未变跳过覆写。
  2. `download_images` 开关：开启时下载正文图片到文章同级 `assets/` 目录并改写 Markdown 图片相对路径。
  3. 新增 `PlaywrightFetcher`（延迟导入 `playwright`，未安装时给出清晰安装提示；支持读取 `LOREVAULT_PROXY_URL`）。
  4. 采样并配置剩余 3 站：
     - `sites/sep_philosophy.yaml`（`url_list` 种子模式 + 严格排除 `/archives/`）
     - `sites/gwern.yaml`（`url_list` 模式 + `selector` 自定义接管 + 排除 `/doc/`）
     - `sites/owid.yaml`（`sitemap` 或专题过滤 + 图表占位链接保留）
- **验收标准**：
  - 自动化：`pytest -q` 全部通过（覆盖 304 跳过、内容哈希未变不写盘、4 站离线样本提取回归测试）。
  - 手工：对 SEP、Gwern、OWID 各执行 `--max-pages 3` 实测落盘，人工抽检 Markdown 可读性。
- **Git Commit**：`feat(slice4): add incremental refresh, image localization, playwright slot and 3 target sites`

---

### 切片 5：压舱石 — 极端边界测试套件与后台运行收口
- **目标**：把剩余 Token 花在最值钱的“稳定性压测”上，补全极端边界离线测试用例，提供 Windows 一键后台运行脚本与简洁使用文档，打 `v1.0.0` 标签。
- **允许修改目录**：`tests/`、`scripts/`、`README.md`、`HANDOFF.md`
- **禁止触碰目录**：`docs/rules/`（若测试暴露核心 Bug，允许最小化修复 `src/lorevault/` 并在 commit 中注明）
- **核心交付**：
  1. `tests/test_edge_cases.py` 覆盖：非 UTF-8 乱码网页（GBK/ISO-8859-1）、无限重定向循环、超 10MB 二进制大文件拦截、断网超时重连、空正文页跳过、Windows 非法文件名字符（`:?*"<>|`）与超长路径截断、并发 `Ctrl+C` 中断重启续传。
  2. `scripts/run_site.cmd`：Windows 快捷启动脚本（自动激活 `LoreVault` Conda 环境并执行 `lv run`）。
  3. `README.md`：3 分钟上手指南（如何加新站点、如何切 `commercial_targeted`、如何排查 Clash 代理问题）。
- **验收标准**：
  - 自动化：`pytest -v` 100% 通过，零联网请求，零 Warning 报错。
  - Git 打标：`git tag v1.0.0`。
- **Git Commit**：`test(slice5): add edge-case regression suite, Windows launcher and v1.0 docs`