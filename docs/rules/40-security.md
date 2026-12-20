# LoreVault 安全与合规规范

## 密钥与隐私零泄漏
- 代理地址（`LOREVAULT_PROXY_URL`）及未来商业站可能用到的 Cookie / Header 凭证，**严禁硬编码在代码或 `sites/*.yaml` 中**。
- 站点 YAML 中只能声明环境变量名（如 `cookie_env: MY_SITE_COOKIE`），运行时由底座通过 `os.getenv` 读取。
- `.env`、`data/`、`output/`、`*.db`、`*.db-wal`、`*.db-shm` 必须在 `.gitignore` 中永久屏蔽。

## 抓取安全与防失控护栏
- 底座强制执行 `max_pages_per_run`（若站点未配，默认硬上限 `50`）与异常熔断器，任何站点配置不得将其设为无上限或关闭熔断。
- 未显式配置 `robots_policy` 时，默认严格按 `strict` 执行，保护公益、学术、个人博客与政府站点不被误伤。
- 默认只处理 `Content-Type` 为 `text/html` 或 `application/xhtml+xml` 的响应，自动跳过超大二进制文件（PDF/视频/压缩包），并限制单页最大响应体积（默认 10 MB），防止内存撑爆。