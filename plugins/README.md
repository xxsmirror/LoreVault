# LoreVault 解析插件目录（可选）

站点 YAML 中设置：

```yaml
extractor:
  mode: plugin
  plugin: "<模块名>"        # 加载本目录下的 <模块名>.py
```

`plugins/<模块名>.py` 必须实现：

```python
def extract(html: str, url: str) -> ExtractedDocument:
    ...
```

返回 `lorevault.extractor.html_extractor.ExtractedDocument`（url / title /
author / published_at / markdown）。文件不存在或签名不符时 LoreVault 会抛出
清晰报错。本目录不内置任何站点插件，按站点需要自行添加。
