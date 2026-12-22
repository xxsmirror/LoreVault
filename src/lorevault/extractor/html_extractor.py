"""HTML extractor: trafilatura auto mode + BeautifulSoup selector mode.

- auto: trafilatura extracts body/title/author/date as clean Markdown.
- selector: strip remove_selectors noise nodes, then extract the
  content_selector region and convert it to clean Markdown.
- preserve_embed_links: iframe / embed / object placeholders are kept as
  readable Markdown links to the original source instead of being dropped.
"""

from __future__ import annotations

import importlib.util
import inspect
import logging
import re
from dataclasses import dataclass
from pathlib import Path

import trafilatura
from bs4 import BeautifulSoup, NavigableString, Tag

logger = logging.getLogger(__name__)

# Tags that embed interactive content (charts, maps, players, ...)
_EMBED_TAGS = ("iframe", "embed", "object")
_MAX_AUTHOR_LEN = 200

# Project-root plugins/ directory: extractor.mode = "plugin" + extractor.plugin
# = "<module name>" dynamically loads plugins/<module name>.py and calls its
# extract(html, url) -> ExtractedDocument function.
PLUGINS_DIR = Path(__file__).resolve().parent.parent.parent.parent / "plugins"


@dataclass
class ExtractedDocument:
    """One page's extracted metadata + cleaned Markdown body."""

    url: str
    title: str | None
    author: str | None
    published_at: str | None
    markdown: str


def _clean_author(raw: str | None) -> str | None:
    """Trim byline junk such as 'Jane Doe; March 10, 2025'."""
    if not raw:
        return None
    first = re.split(r"[;|]", raw.strip(), maxsplit=1)[0].strip()
    first = first[2:].strip() if first.lower().startswith("by ") else first
    return first[:_MAX_AUTHOR_LEN] or None


def load_plugin_extractor(plugin: str):
    """Dynamically load plugins/<plugin>.py and return its extract() callable.

    Raises clear errors when the module file is missing or the module does not
    expose a callable ``extract(html: str, url: str) -> ExtractedDocument``.
    """
    path = PLUGINS_DIR / f"{plugin}.py"
    if not path.is_file():
        raise FileNotFoundError(
            f"Plugin module not found: {path} "
            f"(set extractor.mode = 'plugin' and extractor.plugin = '{plugin}')"
        )

    spec = importlib.util.spec_from_file_location(f"lorevault_plugin_{plugin}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load plugin module: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    fn = getattr(module, "extract", None)
    if not callable(fn):
        raise TypeError(
            f"Plugin '{plugin}' must define extract(html: str, url: str) "
            f"-> ExtractedDocument, but no callable 'extract' was found"
        )

    try:
        params = [
            p
            for p in inspect.signature(fn).parameters.values()
            if p.kind
            in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
    except (TypeError, ValueError) as exc:
        raise TypeError(
            f"Plugin '{plugin}' extract() signature cannot be inspected: {exc}"
        ) from exc
    if len(params) < 2:
        raise TypeError(
            f"Plugin '{plugin}' extract() must accept (html, url); "
            f"got signature ({inspect.signature(fn)})"
        )
    return fn


def _preserve_embed_links(html: str) -> str:
    """Replace iframe/embed/object nodes with anchor placeholders before extraction."""
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(_EMBED_TAGS):
        src = tag.get("src") or tag.get("data") or ""
        if not src:
            continue
        link = soup.new_tag("a", href=src)
        link.string = f"Embedded content: {src}"
        tag.replace_with(link)
    return str(soup)


class HtmlExtractor:
    """Extract clean Markdown + metadata from raw HTML per site config."""

    def __init__(
        self,
        mode: str = "auto",
        content_selector: str | None = None,
        remove_selectors: list[str] | None = None,
        preserve_embed_links: bool = True,
        plugin: str | None = None,
    ) -> None:
        self.mode = mode
        self.content_selector = content_selector
        self.remove_selectors = list(remove_selectors or [])
        self.preserve_embed_links = preserve_embed_links
        self.plugin = plugin
        self._plugin_fn = None

    def extract(self, html: str, url: str) -> ExtractedDocument | None:
        """Extract one page. Returns None when no usable content is found."""
        if not html or not html.strip():
            return None
        if self.mode == "selector":
            return self._extract_selector(html, url)
        if self.mode == "plugin":
            return self._extract_plugin(html, url)
        return self._extract_auto(html, url)

    # ── plugin mode (custom extractor module) ─────────────────────────────

    def _extract_plugin(self, html: str, url: str) -> ExtractedDocument | None:
        if not self.plugin:
            raise ValueError(
                "extractor.plugin must name a module when extractor.mode is 'plugin'"
            )
        if self._plugin_fn is None:
            self._plugin_fn = load_plugin_extractor(self.plugin)
        doc = self._plugin_fn(html, url)
        if not isinstance(doc, ExtractedDocument):
            raise TypeError(
                f"Plugin '{self.plugin}' extract() must return ExtractedDocument, "
                f"got {type(doc).__name__}"
            )
        return doc

    # ── auto mode (trafilatura) ──────────────────────────────────────────

    def _extract_auto(self, html: str, url: str) -> ExtractedDocument | None:
        if self.preserve_embed_links:
            html = _preserve_embed_links(html)

        metadata = trafilatura.extract(
            html,
            url=url,
            output_format="json",
            with_metadata=True,
            include_links=True,
            include_comments=False,
        )
        markdown = trafilatura.extract(
            html,
            url=url,
            output_format="markdown",
            include_links=True,
            include_images=True,
            include_comments=False,
            include_tables=True,
        )
        if not markdown or not markdown.strip():
            logger.info("Auto extraction produced empty body for %s", url)
            return None

        title = author = published_at = None
        if metadata:
            import json

            try:
                meta = json.loads(metadata)
            except json.JSONDecodeError:
                meta = {}
            title = (meta.get("title") or "").strip() or None
            author = _clean_author(meta.get("author"))
            published_at = (meta.get("date") or "").strip() or None

        if not title:
            title = self._title_from_markdown(markdown)
        return ExtractedDocument(
            url=url,
            title=title,
            author=author,
            published_at=published_at,
            markdown=markdown.strip() + "\n",
        )

    @staticmethod
    def _title_from_markdown(markdown: str) -> str | None:
        for line in markdown.splitlines():
            stripped = line.strip()
            if stripped.startswith("# ") and len(stripped) > 2:
                return stripped[2:].strip()
        return None

    # ── selector mode (BeautifulSoup) ─────────────────────────────────────

    def _extract_selector(self, html: str, url: str) -> ExtractedDocument | None:
        soup = BeautifulSoup(html, "lxml")

        for selector in self.remove_selectors:
            for node in soup.select(selector):
                node.decompose()

        node = soup.select_one(self.content_selector) if self.content_selector else None
        if node is None:
            logger.info("content_selector %r matched nothing for %s", self.content_selector, url)
            return None

        body = self._node_to_markdown(node).strip()
        if not body:
            return None

        title: str | None = None
        heading = node.find(["h1", "h2"])
        if heading and heading.get_text(strip=True):
            title = heading.get_text(strip=True)
        if not title and soup.title and soup.title.get_text(strip=True):
            title = soup.title.get_text(strip=True)

        return ExtractedDocument(
            url=url,
            title=title,
            author=None,
            published_at=None,
            markdown=body + "\n",
        )

    def _node_to_markdown(self, node: Tag | NavigableString) -> str:
        """Convert a DOM subtree into clean Markdown (recursive)."""
        if isinstance(node, NavigableString):
            return str(node)

        name = node.name.lower()
        if name in ("script", "style", "noscript"):
            return ""
        if name in _EMBED_TAGS:
            return self._embed_link(node)
        if name == "img":
            return self._image_markdown(node)
        if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
            level = int(name[1])
            return f"\n{'#' * level} {node.get_text(strip=True)}\n\n"
        if name == "pre":
            # Preserve code blocks verbatim (newlines + spaces) inside a fenced
            # block so internal lines starting with '#' are NOT parsed as ATX
            # headings. <pre> may wrap <code> or contain raw text; get_text()
            # gathers all descendant text while keeping whitespace intact.
            code_text = node.get_text()
            code_text = code_text.rstrip("\n")
            return f"\n```\n{code_text}\n```\n\n"
        if name == "code":
            # Inline code (a <code> not inside <pre>, which is handled above).
            text = node.get_text()
            return f"`{text}`" if text else ""
        if name == "p":
            return f"{self._children_markdown(node)}\n\n"
        if name == "a":
            href = node.get("href") or ""
            text = node.get_text(strip=True)
            if href and text:
                return f"[{text}]({href})"
            return text
        if name in ("ul", "ol"):
            return self._list_markdown(node)
        if name == "li":
            return self._children_markdown(node).strip() + "\n"
        if name == "blockquote":
            inner = self._children_markdown(node).strip()
            return "\n" + "\n".join(f"> {ln}" for ln in inner.splitlines()) + "\n\n"
        if name == "br":
            return "\n"
        if name == "hr":
            return "\n---\n\n"
        # Fallback: keep text content of any other element
        return self._children_markdown(node)

    def _children_markdown(self, node: Tag) -> str:
        return "".join(self._node_to_markdown(child) for child in node.children)

    def _embed_link(self, tag: Tag) -> str:
        src = tag.get("src") or tag.get("data") or ""
        if not src:
            return ""
        label = (tag.get("title") or tag.get("aria-label") or "").strip()
        text = label or f"Embedded content: {src}"
        return f"\n[{text}]({src})\n\n"

    def _image_markdown(self, tag: Tag) -> str:
        src = tag.get("src") or ""
        alt = tag.get("alt") or ""
        if not src:
            return ""
        return f"\n![{alt}]({src})\n\n"

    def _list_markdown(self, list_node: Tag) -> str:
        items = list_node.find_all("li", recursive=False)
        if not items:
            return ""
        marker = "- " if list_node.name == "ul" else "1. "
        lines = []
        for li in items:
            text = self._children_markdown(li).strip().replace("\n", " ")
            if text:
                lines.append(f"{marker}{text}\n")
        return "\n" + "".join(lines) + "\n"
