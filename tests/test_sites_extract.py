"""Offline extraction + path-filtering regression for the three target
sites (SEP / Gwern / OWID) using real article snapshots under
tests/fixtures/ (sep_article.html, gwern_article.html, owid_article.html).
"""

from __future__ import annotations

from pathlib import Path

from lorevault.extractor.html_extractor import HtmlExtractor
from lorevault.frontier.url_utils import filter_urls

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _read(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class TestSEPExtraction:
    def test_auto_extracts_full_decision_theory_entry(self):
        extractor = HtmlExtractor(mode="auto", preserve_embed_links=True)
        doc = extractor.extract(
            _read("sep_article.html"),
            "https://plato.stanford.edu/entries/decision-theory/",
        )
        assert doc is not None
        assert "Decision Theory" in (doc.title or "")
        # Core body content present
        assert "expected utility" in doc.markdown.lower()
        assert "preferences" in doc.markdown.lower()
        # SEP nav / archives / footer noise must not leak
        assert "Browse" not in doc.markdown
        assert "Archives" not in doc.markdown
        assert "All rights reserved" not in doc.markdown

    def test_archives_path_is_excluded(self):
        urls = [
            "https://plato.stanford.edu/entries/decision-theory/",
            "https://plato.stanford.edu/archives/win2025/entries/decision-theory/",
        ]
        filtered = filter_urls(urls, ["plato.stanford.edu"], None, ["/archives/"])
        assert "https://plato.stanford.edu/entries/decision-theory/" in filtered
        assert not any("/archives/" in u for u in filtered)


class TestGwernExtraction:
    def test_selector_extracts_markdown_body_without_metadata_leak(self):
        extractor = HtmlExtractor(
            mode="selector",
            content_selector="#markdownBody",
            remove_selectors=["nav", "footer", ".sidebar"],
            preserve_embed_links=True,
        )
        doc = extractor.extract(
            _read("gwern_article.html"),
            "https://www.gwern.net/spaced-repetition",
        )
        assert doc is not None
        assert "Spaced repetition" in (doc.markdown or "")  # abstract present
        assert "centuries-old" in (doc.markdown or "")
        # page-metadata div (class=markdownBody id=page-metadata) must NOT leak
        assert "Haskell, nootropic" not in doc.markdown
        assert "link-tags" not in doc.markdown
        # footer noise stripped
        assert "Anonymous Feedback" not in doc.markdown
        assert "All rights reserved" not in doc.markdown

    def test_doc_path_is_excluded(self):
        urls = [
            "https://www.gwern.net/spaced-repetition",
            "https://www.gwern.net/doc/spaced-repetition/2004-cools.pdf",
        ]
        filtered = filter_urls(urls, ["www.gwern.net", "gwern.net"], None, ["/doc/"])
        assert "https://www.gwern.net/spaced-repetition" in filtered
        assert not any("/doc/" in u for u in filtered)


class TestOWIDExtraction:
    def test_chart_placeholder_links_preserved(self):
        extractor = HtmlExtractor(mode="auto", preserve_embed_links=True)
        doc = extractor.extract(
            _read("owid_article.html"),
            "https://ourworldindata.org/economic-growth",
        )
        assert doc is not None
        assert "Economic Growth" in (doc.title or "")
        assert "economic growth" in doc.markdown.lower()
        # Inline chart placeholders are <a class="span-linked-chart"> links;
        # they must survive as clickable Markdown links to /grapher/
        assert "grapher/" in doc.markdown
        assert "without food" in doc.markdown
        # nav noise stripped
        assert "Introduction" not in doc.markdown

    def test_grapher_path_is_excluded(self):
        urls = [
            "https://ourworldindata.org/economic-growth",
            "https://ourworldindata.org/grapher/economic-growth",
        ]
        filtered = filter_urls(urls, ["ourworldindata.org"], None, ["/grapher/"])
        assert "https://ourworldindata.org/economic-growth" in filtered
        assert not any("/grapher/" in u for u in filtered)

