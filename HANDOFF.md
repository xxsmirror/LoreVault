# LoreVault 开发交接台账

## 当前阶段
- 已完成：项目骨架初始化与 `docs/rules/` 五份工程规范落盘。
- 已完成：切片 1 - 配置校验、URL 规范化与 SQLite 队列层。
- 已完成：切片 2 - 礼貌抓取器、Robots 门卫、熔断器与发现层。
- 已完成：切片 3 - 正文提纯（trafilatura auto + CSS selector 降级）、Markdown 原子落盘与端到端闭环（首站 Liberty Street Economics 已通过真机验收）。
- 待完成：启动切片 4 开发（增量 --refresh、图片本地化、Playwright 插槽与其余三靶场站）。

## 最近一次检查
- Git Commit：`feat(slice3): add extractor, atomic markdown storage, runner and nyfed_lse site`
- Pytest 状态：88 passed in ~3s（全部通过，零联网请求）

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
