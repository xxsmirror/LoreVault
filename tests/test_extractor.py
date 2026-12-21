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


# R console output (and many code samples) live inside <pre><code> blocks and
# their lines frequently start with '#'. Without a fenced code block every
# such line is parsed by Markdown as an ATX heading (large underlined text),
# destroying the code block and column alignment.
R_OUTPUT_HTML = """<html><head><title>Nootropics</title></head><body>
<div id="markdownBody">
<p>Some analysis:</p>
<pre class="sourceCode R"><code class="sourceCode r"># Coefficients:
#             Estimate Std. Error t value Pr(&gt;|t|)
# (Intercept)   3.0613     0.0591    51.8   &lt;2e-16
# Lithium      -0.0425     0.0841    -0.5     0.61
#
# Residual standard error: 0.3469 on 318 degrees of freedom
# Multiple R-squared:  0.3251,    Adjusted R-squared:  0.3206
</code></pre>
<p>Inline value is <code>3.557e-4</code> minutes a day.</p>
</div>
</body></html>"""


class TestPreCodeBlocks:
    def _extract(self) -> str:
        extractor = HtmlExtractor(
            mode="selector",
            content_selector="#markdownBody",
            remove_selectors=["nav", "footer"],
        )
        doc = extractor.extract(R_OUTPUT_HTML, "https://www.gwern.net/nootropics")
        assert doc is not None
        return doc.markdown

    def test_pre_code_becomes_fenced_block(self):
        md = self._extract()
        assert "```" in md
        # The R output must live INSIDE a fenced block, not as loose lines.
        fenced = md.split("```")
        inside = [fenced[i] for i in range(1, len(fenced), 2)]
        assert any("# Coefficients:" in b for b in inside)
        assert any("(Intercept)" in b for b in inside)
        assert any("# Multiple R-squared:" in b for b in inside)

    def test_hash_lines_not_rendered_as_headings(self):
        md = self._extract()
        # Text outside code fences must not contain the '#'-prefixed R lines
        # (i.e. they must not leak out as bare ATX headings).
        fenced = md.split("```")
        outside = "```".join([fenced[0]] + fenced[2::2])
        assert "# Coefficients:" not in outside
        assert "# (Intercept)" not in outside

    def test_pre_preserves_newlines_and_column_alignment(self):
        md = self._extract()
        # Newlines and the leading spaces that align the coefficient columns
        # must survive verbatim inside the fence.
        assert "#             Estimate Std. Error t value" in md
        assert "# (Intercept)   3.0613     0.0591    51.8" in md

    def test_inline_code_becomes_backticks(self):
        md = self._extract()
        assert "`3.557e-4`" in md

