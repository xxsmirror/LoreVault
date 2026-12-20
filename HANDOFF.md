# LoreVault 开发交接台账

## 当前阶段
- 已完成：项目骨架初始化与 `docs/rules/` 五份工程规范落盘。
- 已完成：切片 1 — 配置校验、URL 规范化与 SQLite 队列层。
- 已完成：切片 2 — 礼貌抓取器、Robots 门卫、熔断器与发现层。
- 待完成：启动切片 3 开发（Extractor、Storage 与端到端闭环）。

## 最近一次检查
- Git Commit：`feat(slice2): add httpx fetcher, robots policy, circuit breaker and discovery`
- Pytest 状态：69 passed in 1.55s（全部通过）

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
