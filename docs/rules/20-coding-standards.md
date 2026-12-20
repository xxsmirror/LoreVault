# LoreVault 编码规范

## 代码风格与类型
- 全面使用 Python 3.11 原生类型标注（如 `list[str]`、`dict[str, Any]`、`str | None`）。
- 配置模型与核心数据结构统一使用 `pydantic`（v2）或 `dataclass` 显式声明，拒绝无类型裸字典在各层之间乱传。
- 单个模块职责单一，单函数尽量控制在 50 行以内，拒绝过度抽象。

## 网络请求与代理硬规矩
- 使用 `httpx.Client` 时，**必须显式设置 `trust_env=False`**，禁止隐式读取 Windows 系统代理环境变量（防止系统代理开关变动导致随机 SSL/超时故障）。
- 当且仅当站点配置 `use_proxy: true` 时，从 `.env` 读取 `LOREVAULT_PROXY_URL`（如 Clash 本地混合端口 `http://127.0.0.1:7890`）显式传入 `httpx` 的 `proxy` 参数。
- 所有请求必须设置明确的超时时间（默认 `timeout=20.0`），并处理重定向与非 UTF-8 编码容错。

## 数据持久与优雅退出
- SQLite 连接必须开启 `PRAGMA journal_mode=WAL;` 与 `PRAGMA busy_timeout=5000;`。
- 写入本地 Markdown 文件必须使用 UTF-8 编码，优先采用“先写临时文件再原子替换”的方式，防止中途断电产生半截坏文件。
- 抓取主循环必须捕获 `SIGINT`（`Ctrl+C`）：收到中断信号后，等待当前单页落盘完成、提交 SQLite 事务并干净退出，保证下次启动无缝续传。

## 日志规范
- 使用标准库 `logging` 输出结构化可读日志（时间、级别、站点 ID、动作与耗时），禁止在业务代码里散落裸 `print()`（CLI 最终汇总输出除外）。