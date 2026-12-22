# LoreVault 开发交接台账

## 当前阶段
- 已完成：项目骨架初始化与 `docs/rules/` 五份工程规范落盘。
- 已完成：切片 1 - 配置校验、URL 规范化与 SQLite 队列层。
- 已完成：切片 2 - 礼貌抓取器、Robots 门卫、熔断器与发现层。
- 已完成：切片 3 - 正文提纯（trafilatura auto + CSS selector 降级）、Markdown 原子落盘与端到端闭环（首站 Liberty Street Economics 已通过真机验收）。
- 已完成：切片 4 - 增量 --refresh、图片本地化、Playwright 插槽与其余三靶场站（SEP / Gwern / OWID）。
- 已完成：切片 5 - 极端边界回归套件、Windows 启动脚本与 v1.0.0 封版（已打 tag `v1.0.0`）。
- **已完成：v1.1.0 收口升级 - 修复抓取器核心缺陷、补齐运维能力（错误追踪 / 可配置路径 / 插件插槽 / 热备 + 批量定时），已打 tag `v1.1.0`。项目封版，无后续切片。**

## 最近一次检查
- Git Commit：`feat(v1.1): fix fetcher bugs and complete ops, backup, error tracking and plugin hook`
- Pytest 状态：`pytest -v` 全量通过（150 passed = 130 原有 + 20 新增），零联网请求，零 Warning（PySocks 已列入 `pyproject.toml` 依赖并安装，urllib3 SOCKS 噪音从源头消除；`tests/conftest.py` 过滤保留兜底）。

## v1.1.0 交付摘要
### 第一部分：核心缺陷修复
1. `pyproject.toml`：版本升 1.1.0，依赖补齐 `httpx` / `trafilatura` / `beautifulsoup4` / `lxml` / `pysocks`，干净环境 `pip install -e .` 即可运行，无 PySocks 警告。
2. **条件请求头修复（`fetcher/httpx_fetcher.py`）**：v1.0 中 `If-None-Match` / `If-Modified-Since` 构建了 `extra_headers` 但从未传给 `client.get()`，增量 refresh 的条件头实际未发出。v1.1 改为 `client.stream("GET", url, headers=extra_headers)` 逐请求发送；新增离线回归 `test_conditional_headers_are_sent_to_server` / `test_no_conditional_headers_when_not_requested`。
3. **流式 max_bytes 拦截（`fetcher/httpx_fetcher.py`）**：`fetch` 全面改用 `client.stream`——先验 `Content-Length` 头（超限在不下载正文的情况下直接拒绝），再分块累加字节数，一旦超预算立刻掐断（覆盖无 Content-Length 的分块响应）；`fetch_binary` 保留 max_bytes 护栏。新增离线回归 `test_content_length_precheck_rejects_before_download` / `test_streaming_chunk_accumulation_enforces_max_bytes` / `test_streaming_fetch_reads_normal_body`。

### 第二部分：终态运维能力
1. **可配置存储路径（新增 `src/lorevault/paths.py`）**：`.env` 支持 `LOREVAULT_OUTPUT_DIR`（默认 `output`）与 `LOREVAULT_DB_PATH`（默认 `data/lorevault.db`），相对路径相对项目根解析；`cli` 的 status / run / runall / errors / backup 全部接入。`.env.example` 同步更新。
2. **失败明细追踪（`frontier/db.py` + `runner.py`）**：`crawl_queue` 每行失败 URL 完整记录 `http_status` + `error_msg`（报错类型与摘要）；`site_runs` 新增 `error_detail` 列（v1.0 旧库自动 `ALTER TABLE` 迁移），按次运行落盘 JSON 失败清单（时间 / URL / 状态码 / 原因）。新增 `lv errors [site_id] [--limit 20]` 命令清晰列出最近失败记录。
3. **失败重跑**：新增 `db.retry_failed(site_id)` 与 `lv run <site_id> --retry-failed`，将 failed 项重置为 pending（清空陈旧错误）后重跑。
4. **轻量解析插件插槽（`extractor/html_extractor.py` + `config/models.py`）**：`extractor.mode: plugin` + `extractor.plugin: "<模块名>"` 动态加载项目根 `plugins/<模块名>.py`，调用其 `extract(html, url) -> ExtractedDocument`；文件不存在抛 `FileNotFoundError`、签名不符抛 `TypeError`、返回类型不符抛 `TypeError`，报错信息均含修复指引。`plugins/README.md` 说明用法；离线单测覆盖加载成功 / 文件缺失 / 签名错误 / 返回类型错误 / 配置校验五条链路。
5. **安全备份（新增 `src/lorevault/backup.py`）**：`lv backup [--out backups/]` 使用 SQLite 原生 `sqlite3.Connection.backup()` 热备数据库（WAL 安全，规避直接拷文件损坏），并将备份库 + `output/` 一并打包为带时间戳 `.zip`（内含 `lorevault.db` 与 `output/**`）。
6. **批量定时（新增 `scripts/run_all.cmd` + `lv runall`）**：`lv runall` 顺序遍历 `sites/*.yaml` 仅抓启用站点（YAML 可 `enabled: false` 临时停用）；`scripts/run_all.cmd` 一行 `conda run -n LoreVault lv runall`，适配 schtasks 每日定时。
7. `README.md` 补充两小节：Windows 任务计划程序（schtasks 每天跑 run_all.cmd 的一行命令 + 查询/触发/删除管理命令）、从备份 .zip 恢复（解压 → `LOREVAULT_DB_PATH` 指向恢复库 → 移回 output/ 三步）。

## 切片 5 交付摘要
1. `tests/test_edge_cases.py`（19 tests，全部离线）：
   - 非 UTF-8 编码：GBK / ISO-8859-1 按 Content-Type charset 正确解码无乱码；header 无 charset 时回退 `<meta charset>` 嗅探；声明了未知 charset 时安全回退 UTF-8。
   - 无限重定向循环：`httpx` 超限抛 `TooManyRedirects`，fetcher 捕获为 error 结果，主循环不崩溃、后续页继续抓取。
   - 超时与断网重连：timeout 计入 `failed` 且循环继续；整轮超时后 pending 保留，网络恢复重跑无缝补齐。
   - 超限与二进制拦截：> max_bytes 的 HTML、PDF、ZIP 响应在 fetcher 层被拒（error），端到端验证不落盘任何 .md。
   - 空正文/纯噪音页：提取正文 <150 字符或 <15 词判为噪音 → status=skipped，绝不写空壳 Markdown；同时验证真实短文（过阈值）不被误杀。
   - Windows 路径安全：`:?*"<>|` 与控制字符全部清洗；单段限长 80 + 8 位 hash 后缀；超长深层 URL 裁剪前导目录段后安全落盘。
   - Ctrl+C 中断续传：中断后已完成页落盘、未完成页保持 pending，重启无缝续传；`site_runs` 审计记录 stop_reason=interrupted。
2. **核心 Bug 最小化修复（`src/lorevault/`，切片 5 授权范围内）**：
   - 修复非 UTF-8 乱码（`runner.py`）：主循环原先硬编码 `html.decode("utf-8", errors="replace")`，GBK 页面落盘为乱码。新增 `_declared_charset()`（Content-Type header → `<meta charset>` 嗅探 → UTF-8 兜底）与 `_decode_html()`，crawl/refresh 两条循环统一改用。
   - 修复空壳 Markdown（`runner.py`）：新增 `_is_noise()` 最小内容阈值（<150 字符或 <15 词），噪音/空正文页从 `failed` 改为优雅 `skipped` 且不写盘；阈值经调优不误杀切片 4 的图片短页 fixture。
   - 修复超长深层 URL 落盘失败（`storage/markdown_store.py`）：相对路径超 150 字符预算时丢弃前导目录段（文章段本身保留），避免 Windows 260 MAX_PATH 导致的 `FileNotFoundError`（边界测试实测暴露）。
3. `tests/conftest.py`：过滤 trafilatura → `urllib3.contrib.socks` 的第三方 `DependencyWarning`（PySocks 可选依赖噪音），满足验收"零 Warning"。
4. `scripts/run_site.cmd`：Windows 一键启动（`conda run -n LoreVault lv run %*`），支持透传站点 ID 与参数（`scripts\run_site.cmd nyfed_lse --max-pages 20`），免手动激活环境，适配后台挂机与定时任务。
5. `README.md`：3 分钟上手（环境 / .env Clash 代理 / validate / status / run / sample）、2 分钟新增站点 YAML（public_knowledge 与 commercial_targeted 切换）、常见排查表（Clash 端口、403 换节点、Sitemap 路径、PySocks 警告消除、中断续传）。
6. 封版：`git tag v1.0.0`。

## 切片 4 交付摘要

## 切片 3 交付摘要
1. `extractor/html_extractor.py`：
   - `auto` 模式：trafilatura 提取标题 / 作者 / 发布日期 / 干净 Markdown 正文（正文链接保留为 Markdown 链接）。
   - `selector` 模式：BeautifulSoup 先移除 `remove_selectors` 噪音节点，再提取 `content_selector` 目标区域并转干净 Markdown（标题 / 列表 / 引用 / 图片 / embed 占位全覆盖）。
   - `preserve_embed_links=True`：iframe / embed / object 占位节点转为可读 `[Embedded content: src](src)` Markdown 链接，绝不静默丢弃。
2. `storage/markdown_store.py`：
   - 安全路径映射：替换 Windows 非法字符 `<>:"/\|?*`、单段限长 80 字符、末尾附 8 位 url_hash 短后缀防重名。
   - 标准 YAML Frontmatter（title / site_id / source_url / author / published_at / fetched_at / content_hash）。
   - `content_hash = SHA-256(纯正文 Markdown)`；`canonical_body()` 去除与 Frontmatter 标题重复的正文 H1。
   - 原子写盘：先写 `.tmp` -> fsync -> `os.replace`，UTF-8 编码。
3. `runner.py`：`CrawlRunner` 串联 Discovery -> Frontier -> Robots -> Fetcher -> Extractor -> Storage 完整主循环；写入 `site_runs` 审计记录；`max_pages` 刹车（stop_reason=max_pages）、熔断停机（circuit_breaker）、SIGINT 优雅退出（当前页落盘 + SQLite 提交后干净退出，stop_reason=interrupted，pending 页下次启动无缝续传）。
4. `cli.py`：`lv run` 接入完整管线；`--dry-run` 改为打印域名/正则过滤后的 URL；帮助文案长破折号换为 ASCII 连字符（Windows 终端乱码小修）。
5. `sites/nyfed_lse.yaml`：profile=public_knowledge、use_proxy=true、max_pages_per_run=10、sitemap 入口、`202[4-6]` 路径白名单 + tag/author/媒体黑名单。
6. `tests/test_extractor.py`（8 tests）+ `tests/test_runner.py`（11 tests）+ `tests/fixtures/sample_article.html`：正文提取、噪音剥离、embed 链接保留/丢弃、原子写盘与 Frontmatter 哈希一致性、Windows 非法文件名映射、url_hash 防重名、max_pages 刹车、SIGINT 断点续传、robots skip、失败标记、内容未变不重写。
7. 真机验收通过：`--dry-run` 链接过滤干净；`--max-pages 5` 在 `output/nyfed_lse/` 落盘 5 篇质量 Markdown；复跑确认 0 重复抓取（fetched=0，stop_reason=completed）。

## 切片 2 交付摘要
1. `fetcher/base.py`：`FetchResult` dataclass（status_code / ok / is_html）+ `BaseFetcher` ABC。
2. `fetcher/robots.py`：`RobotsGatekeeper` 按域名缓存 robots.txt，严格区分 strict / warn / ignore 三档，支持 Crawl-delay 读取。
3. `fetcher/rate_limit.py`：`RateLimiter` 单域名 min_delay + 随机 jitter 限速。
4. `fetcher/circuit_breaker.py`：`CircuitBreaker` 连续 403/429/5xx 指数退避，达阈值抛 `CircuitBreakerOpen`。
5. `fetcher/httpx_fetcher.py`：`HttpxFetcher` 强制 `trust_env=False`，仅 `use_proxy=True` 时读 `.env` 的 `LOREVAULT_PROXY_URL`，严格校验 Content-Type（仅 HTML/XHTML）与 max_bytes 上限。
6. `discovery/sitemap.py`：`SitemapDiscovery` 解析 `<urlset>` + 嵌套 `<sitemapindex>`。
7. `discovery/list_page.py`：`ListPageDiscovery` BeautifulSoup CSS 选择器提取 + 翻页上限。
8. `discovery/url_list.py`：`UrlListDiscovery` 静态 URL 清单归一化去重。
9. `cli.py`：补全 `lv sample <url> --out <path> [--proxy]` 与 `lv run <site_id> --dry-run`。
10. `tests/test_fetcher.py`（29 tests）：三档 robots、熔断触发/重置、自定义错误码、HTML/XHTML 接受、非 HTML 拒绝、max_bytes 截断、代理参数注入、超时错误。
11. `tests/test_discovery.py`（10 tests）：扁平/嵌套 Sitemap、去重、列表页 CSS 提取、翻页上限、URL 清单归一化。
12. 手工验收：`lv sample` 抓 Liberty Street Economics 首页经 Clash 7897 代理成功（Status 200，存入 `tests/fixtures/nyfed_home.html`）。
