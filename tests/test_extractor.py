"""Offline tests for the HTML extractor (auto + selector modes, embed-link preservation)."""

from __future__ import annotations

from pathlib import Path

import pytest

from lorevault.extractor.html_extractor import HtmlExtractor

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(scope="module")
def sample_html() -> str:
    return (FIXTURES / "sample_article.html").read_text(encoding="utf-8")


class TestAutoMode:
    def test_extracts_title_body_and_drops_nav_noise(self, sample_html):
        extractor = HtmlExtractor(mode="auto", preserve_embed_links=True)
        doc = extractor.extract(sample_html, "https://example.com/2025/03/post")
        assert doc is not None
        assert "New York Fed Survey Shows Solid Growth" in (doc.title or "")
        assert "solid economic growth" in doc.markdown
        assert "manufacturing" in doc.markdown
        # Navigation / sidebar / footer noise must not leak into the body
        assert "Popular Posts" not in doc.markdown
        assert "Copyright 2025" not in doc.markdown
        assert "All rights reserved" not in doc.markdown

    def test_published_date_and_author_extracted(self, sample_html):
        extractor = HtmlExtractor(mode="auto", preserve_embed_links=True)
        doc = extractor.extract(sample_html, "https://example.com/2025/03/post")
        assert doc is not None
        assert doc.published_at and "2025-03-10" in doc.published_at
        assert doc.author and "Jane Doe" in doc.author

    def test_embed_links_preserved_when_requested(self, sample_html):
        extractor = HtmlExtractor(mode="auto", preserve_embed_links=True)
        doc = extractor.extract(sample_html, "https://example.com/2025/03/post")
        assert doc is not None
        assert "chart/embed/12345" in doc.markdown
        assert "[Embedded content:" in doc.markdown

    def test_embed_links_dropped_when_not_requested(self, sample_html):
        extractor = HtmlExtractor(mode="auto", preserve_embed_links=False)
        doc = extractor.extract(sample_html, "https://example.com/2025/03/post")
        assert doc is not None
        assert "chart/embed/12345" not in doc.markdown

    def test_body_links_become_markdown_links(self, sample_html):
        extractor = HtmlExtractor(mode="auto", preserve_embed_links=True)
        doc = extractor.extract(sample_html, "https://example.com/2025/03/post")
        assert doc is not None
        assert "[solid economic growth](https://www.newyorkfed.org/research/survey)" in doc.markdown

    def test_empty_html_returns_none(self):
        extractor = HtmlExtractor(mode="auto")
        assert extractor.extract("", "https://example.com/x") is None
        assert extractor.extract("   ", "https://example.com/x") is None


class TestSelectorMode:
    def test_extracts_content_selector_after_removing_noise(self, sample_html):
        extractor = HtmlExtractor(
            mode="selector",
            content_selector="main article",
            remove_selectors=[".sidebar", "footer", "nav"],
            preserve_embed_links=True,
        )
        doc = extractor.extract(sample_html, "https://example.com/2025/03/post")
        assert doc is not None
        assert "New York Fed Survey Shows Solid Growth" in (doc.title or "")
        assert "solid economic growth" in doc.markdown
        assert "Popular Posts" not in doc.markdown
        assert "Copyright 2025" not in doc.markdown
        assert "chart/embed/12345" in doc.markdown

    def test_missing_content_selector_returns_none(self, sample_html):
        extractor = HtmlExtractor(
            mode="selector",
            content_selector=".does-not-exist",
            remove_selectors=[],
        )
        assert extractor.extract(sample_html, "https://example.com/x") is None

    def test_selector_mode_renders_lists_and_quotes(self, sample_html):
        extractor = HtmlExtractor(
            mode="selector",
            content_selector="main article",
            remove_selectors=["nav", "footer", ".sidebar"],
        )
        doc = extractor.extract(sample_html, "https://example.com/2025/03/post")
        assert doc is not None
        assert "- Manufacturing: +2.1 points" in doc.markdown
        assert "> \"The survey points to a steady expansion" in doc.markdown
