"""Image localization: download body images into a sibling assets/ folder.

When ``extractor.download_images`` is enabled, the runner calls
:func:`localize_document` after extraction. Body Markdown image references are
downloaded (reusing the site fetcher's proxy / timeout / max_bytes guardrails)
and rewritten to relative ``assets/<file>`` paths. A single failed image never
aborts the article: the original link is kept and a warning is logged.
"""

from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path
from urllib.parse import urljoin, urlparse

from lorevault.extractor.html_extractor import ExtractedDocument

logger = logging.getLogger(__name__)

# Markdown image syntax: ![alt](url "optional title")
_IMG_RE = re.compile(r'!\[([^\]]*)\]\(([^)\s]+)(?:\s+"[^"]*")?\)')
_MAX_SEGMENT_LEN = 80


def _safe_image_name(url: str) -> str:
    """Derive a safe, collision-resistant filename from an image URL."""
    parsed = urlparse(url)
    base = parsed.path.rsplit("/", 1)[-1] or "image"
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base).strip(" .")
    if not cleaned or len(cleaned) > _MAX_SEGMENT_LEN:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:10]
        cleaned = f"image_{digest}"
    if "." not in cleaned:
        cleaned += ".png"
    return cleaned


def localize_document(
    doc: ExtractedDocument,
    *,
    base_url: str,
    assets_dir: Path,
    download_fn,
    max_bytes: int,
) -> ExtractedDocument:
    """Download images referenced in *doc.markdown* into *assets_dir*.

    ``download_fn`` is a callable ``(url: str) -> bytes | None`` (the fetcher's
    ``fetch_binary``). Returns a new :class:`ExtractedDocument` with rewritten
    Markdown; the original document is left untouched.
    """
    assets_dir = Path(assets_dir)
    assets_dir.mkdir(parents=True, exist_ok=True)

    def replace(match: re.Match[str]) -> str:
        alt = match.group(1)
        src = match.group(2)
        resolved = urljoin(base_url, src)
        filename = _safe_image_name(resolved)
        dest = assets_dir / filename

        if not dest.exists():
            data = download_fn(resolved)
            if data is None:
                logger.warning(
                    "Image download failed, keeping original link: %s", resolved
                )
                return match.group(0)
            dest.write_bytes(data)

        return f"![{alt}](assets/{filename})"

    new_markdown = _IMG_RE.sub(replace, doc.markdown)
    return ExtractedDocument(
        url=doc.url,
        title=doc.title,
        author=doc.author,
        published_at=doc.published_at,
        markdown=new_markdown,
    )
