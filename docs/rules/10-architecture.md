# LoreVault 架构规范

## 核心设计原则：机制与策略分离
- **底座铁律（所有站点强制生效，只可调阈值，禁止关闭）**：
  1. 异常熔断（Circuit Breaker）：连续遇到 403 / 429 / 5xx 触发指数退避，达到阈值自动停止当前站点任务。
  2. 单次预算上限（`max_pages_per_run`）：到达上限强制安全刹车，防止规则写歪导致失控抓取。
  3. URL 规范化去重与内容哈希增量：已抓且内容未变的页面不重复写盘。
- **站点策略（由 `sites/<site_id>.yaml` 显式配置）**：
  1. 策略预设 `profile`：内置 `public_knowledge`（默认：严格遵守 robots.txt、3~5 秒间隔、并发 1、诚实 UA）与 `commercial_targeted`（按需显式覆盖：可设 `robots_policy: ignore`、自定义请求头与更敏感的 403 熔断）。
  2. 独立频率控制：`min_delay_sec`、`jitter_sec`、`concurrency`。
  3. 网络与引擎切换：`use_proxy` 开关、`fetcher` 引擎（v1 默认 `httpx`，切片 4 扩展 `playwright`）。

## 五层解耦流水线（`src/lorevault/`）
1. `config/`：Pydantic 校验站点 YAML，合并 `profile` 默认值与站点覆盖项。
2. `discovery/`：链接发现层，支持 `sitemap`、`list_page`、`url_list` 三种模式。
3. `frontier/`：任务队列与状态层，基于本地 SQLite（WAL 模式）管理 URL 规范化、去重、状态流转（`pending` / `done` / `failed` / `skipped`）与断点续传。
4. `fetcher/`：抓取层，定义统一抽象接口 `BaseFetcher`（输入 URL + 站点策略，输出状态码、最终 URL、HTML 与响应头）。v1 实现 `HttpxFetcher`，为 `PlaywrightFetcher` 与未来扩展留好插槽。
5. `extractor/` 与 `storage/`：提纯与落盘层。默认使用 `trafilatura` 提取正文与元数据转 Markdown，支持 YAML 里的 `content_selector` 精准接管；落盘采用双写（SQLite 存元数据与正文 SHA-256 指纹，文件系统存带 YAML Frontmatter 的 `.md`）。

## 架构边界
- 严禁在核心引擎里为某一个具体网站写 `if site_id == "xxx"` 的硬编码分支；站点差异必须通过 YAML 配置或轻量可插拔 Hook 解决。
- 严禁在 v1 引入多 IP 代理池、分布式队列或 Web 管理后台。