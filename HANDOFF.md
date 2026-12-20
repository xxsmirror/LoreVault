# LoreVault 开发交接台账

## 当前阶段
- 已完成：项目骨架初始化与 `docs/rules/` 五份工程规范落盘。
- 已完成：切片 1 — 配置校验、URL 规范化与 SQLite 队列层。
- 待完成：启动切片 2 开发（抓取器、Robots 门卫、熔断器与发现层）。

## 最近一次检查
- Git Commit：`feat(slice1): add config schema, URL normalizer, SQLite frontier and CLI skeleton`
- Pytest 状态：40 passed in 1.04s（全部通过）

## 切片 1 交付摘要
1. `pyproject.toml`：项目元数据、依赖（pydantic/pyyaml/python-dotenv/pytest）、`lv` 入口注册。
2. `config/models.py`：Pydantic v2 模型（RateLimitConfig / CircuitBreakerConfig / FetcherConfig / DiscoveryConfig / ExtractorConfig / SiteConfig），双 profile 预设合并，`max_pages_per_run` 护栏（1~500），`cookie_env` 安全校验，`model_fields_set` 区分用户显式设置与默认值。
3. `config/loader.py`：YAML 加载（`load_site_config` / `load_all_sites`），dotenv 自动加载。
4. `frontier/url_utils.py`：URL 规范化（小写域名、剥离 `#fragment`、清理 `utm_*` 等追踪参数、排序 query）、域名白名单、include/exclude 正则过滤、批量去重。
5. `frontier/db.py`：SQLite WAL 模式建表（crawl_queue / documents / site_runs）、批量入队去重、弹出 pending、状态流转、断点统计、文档 upsert、运行审计。
6. `cli.py`：`lv validate`（打印合并后生效参数）、`lv status`（队列统计 + 文档数 + 最近运行）、`lv run` / `lv sample` 占位。
7. `tests/test_config.py`：双 profile 合并、非法配置拦截、加载器测试（18 tests）。
8. `tests/test_frontier.py`：URL 去重/锚点剥离/追踪参数清理、域名过滤、include/exclude 正则、SQLite 断点状态流转（22 tests）。
