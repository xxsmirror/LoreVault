"""Markdown storage: safe file paths, YAML frontmatter, atomic writes."""

from __future__ import annotations

import hashlib
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from lorevault.extractor.html_extractor import ExtractedDocument

logger = logging.getLogger(__name__)

# Windows-illegal filename characters, replaced with underscore
_ILLEGAL_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_MAX_SEGMENT_LEN = 80
_HASH_SUFFIX_LEN = 8
# Headroom under the Windows 260-char MAX_PATH for long output roots:
# relative paths longer than this trigger leading-segment trimming.
_MAX_RELATIVE_LEN = 150


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sanitize_segment(segment: str) -> str:
    """Make one URL path segment safe for Windows filesystems."""
    cleaned = _ILLEGAL_FILENAME_CHARS.sub("_", segment)
    cleaned = cleaned.strip(" .")
    if not cleaned:
        cleaned = "index"
    if len(cleaned) > _MAX_SEGMENT_LEN:
        cleaned = cleaned[:_MAX_SEGMENT_LEN].rstrip(" .")
    return cleaned or "index"


def build_file_path(site_id: str, url: str, url_hash: str) -> Path:
    """Map a normalized URL to a safe relative path under output/<site_id>/."""
    from urllib.parse import urlparse

    parsed = urlparse(url)
    segments = [s for s in parsed.path.split("/") if s] or ["index"]
    safe = [_sanitize_segment(s) for s in segments]
    safe[-1] = f"{safe[-1]}_{url_hash[:_HASH_SUFFIX_LEN]}"
    # Over-long / very deep URLs: drop leading directory segments until the
    # relative path fits the Windows MAX_PATH headroom budget. The article
    # segment itself is always kept (only ancestor dirs are trimmed).
    while len("/".join(safe)) > _MAX_RELATIVE_LEN and len(safe) > 1:
        safe.pop(0)
    return Path(site_id) / Path(*safe).with_suffix(".md")


def content_hash_of(markdown: str) -> str:
    """SHA-256 of the pure body Markdown (frontmatter excluded)."""
    return hashlib.sha256(markdown.encode("utf-8")).hexdigest()


def _yaml_quote(value: str | None) -> str:
    """Quote a frontmatter string value safely for YAML."""
    if value is None:
        value = ""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def canonical_body(doc: ExtractedDocument) -> str:
    """Normalize the pure body Markdown: drop a duplicate title heading, single trailing newline."""
    body = doc.markdown.strip()
    title = (doc.title or "").strip()
    lines = body.splitlines()
    if title and lines:
        first = lines[0].lstrip()
        if first.startswith("# ") and first[2:].strip() == title:
            body = "\n".join(lines[1:]).strip()
    return body + "\n"


def render_markdown(
    *,
    site_id: str,
    url: str,
    url_hash: str,
    doc: ExtractedDocument,
    body: str,
    fetched_at: str,
    content_hash: str,
) -> str:
    """Assemble the full .md file content (frontmatter + body)."""
    lines = [
        "---",
        f"title: {_yaml_quote(doc.title)}",
        f"site_id: {_yaml_quote(site_id)}",
        f"source_url: {_yaml_quote(url)}",
        f"author: {_yaml_quote(doc.author)}",
        f"published_at: {_yaml_quote(doc.published_at)}",
        f"fetched_at: {_yaml_quote(fetched_at)}",
        f"content_hash: {_yaml_quote(content_hash)}",
        "---",
        "",
    ]
    title = doc.title or url
    return "\n".join(lines) + f"# {title}\n\n{body}"


class MarkdownStore:
    """Write extracted documents to output/<site_id>/ as atomic .md files."""

    def __init__(self, output_dir: str | Path) -> None:
        self.output_dir = Path(output_dir)

    def file_path(self, site_id: str, url: str, url_hash: str) -> Path:
        relative = build_file_path(site_id, url, url_hash)
        return self.output_dir / relative

    def save(
        self,
        *,
        site_id: str,
        url: str,
        url_hash: str,
        doc: ExtractedDocument,
        fetched_at: str | None = None,
        existing_hash: str | None = None,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> dict:
        """Atomically write one Markdown file. Returns the documents row fields.

        When *existing_hash* is provided and equals the freshly computed hash,
        the file is NOT rewritten (incremental refresh optimization); the row is
        still returned so the caller can upsert metadata.
        """
        fetched_at = fetched_at or _utcnow_iso()
        body = canonical_body(doc)
        chash = content_hash_of(body)
        file_path = self.file_path(site_id, url, url_hash)

        if existing_hash is not None and existing_hash == chash:
            logger.info("Unchanged content, skipped rewrite: %s", url)
        else:
            file_path.parent.mkdir(parents=True, exist_ok=True)
            content = render_markdown(
                site_id=site_id,
                url=url,
                url_hash=url_hash,
                doc=doc,
                body=body,
                fetched_at=fetched_at,
                content_hash=chash,
            )

            tmp_path = file_path.with_name(file_path.name + ".tmp")
            with open(tmp_path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(content)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, file_path)
            logger.info("Saved %s (%d words)", file_path, len(doc.markdown.split()))

        row = {
            "url_hash": url_hash,
            "site_id": site_id,
            "url": url,
            "title": doc.title,
            "author": doc.author,
            "published_at": doc.published_at,
            "content_hash": chash,
            "etag": etag,
            "last_modified": last_modified,
            "file_path": str(file_path.relative_to(self.output_dir)),
            "word_count": len(doc.markdown.split()),
            "fetched_at": fetched_at,
        }
        return row
