"""URL normalization, domain filtering, and include/exclude pattern matching."""

from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

# Tracking parameters to strip
_TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "utm_id", "ref", "ref_src", "gclid", "fbclid", "mc_cid", "mc_eid",
}


def normalize_url(raw_url: str) -> str:
    """Normalize a URL: lowercase domain, strip fragment, sort query, remove tracking params."""
    parsed = urlparse(raw_url)
    # Lowercase hostname
    netloc = parsed.netloc.lower()
    # Strip fragment
    fragment = ""
    # Remove tracking params and sort remaining
    query_params = parse_qs(parsed.query, keep_blank_values=True)
    filtered = {
        k: v for k, v in query_params.items()
        if k.lower() not in _TRACKING_PARAMS
    }
    # Sort keys and rebuild query string
    sorted_keys = sorted(filtered.keys())
    new_query = urlencode(
        [(k, filtered[k][0]) for k in sorted_keys if filtered[k]],
        doseq=True,
    )
    return urlunparse((parsed.scheme, netloc, parsed.path, parsed.params, new_query, fragment))


def url_hash(normalized_url: str) -> str:
    """Return SHA-256 hex digest of a normalized URL."""
    return hashlib.sha256(normalized_url.encode("utf-8")).hexdigest()


def is_same_domain(url: str, allowed_domains: list[str]) -> bool:
    """Check if a URL's hostname matches any of the allowed domains."""
    parsed = urlparse(url)
    hostname = parsed.hostname or ""
    for domain in allowed_domains:
        if hostname == domain or hostname.endswith("." + domain):
            return True
    return False


def matches_patterns(
    url: str,
    include_patterns: list[str] | None = None,
    exclude_patterns: list[str] | None = None,
) -> bool:
    """Check if URL passes include/exclude regex filters.

    - If include_patterns is non-empty, URL must match at least one.
    - If URL matches any exclude_pattern, it is rejected.
    """
    if exclude_patterns:
        for pat in exclude_patterns:
            if re.search(pat, url):
                return False
    if include_patterns:
        matched = False
        for pat in include_patterns:
            if re.search(pat, url):
                matched = True
                break
        if not matched:
            return False
    return True


def filter_urls(
    urls: list[str],
    allowed_domains: list[str],
    include_patterns: list[str] | None = None,
    exclude_patterns: list[str] | None = None,
) -> list[str]:
    """Batch-filter URLs by domain whitelist and regex patterns, returning normalized unique URLs."""
    seen: set[str] = set()
    result: list[str] = []
    for raw in urls:
        norm = normalize_url(raw)
        if norm in seen:
            continue
        if not is_same_domain(norm, allowed_domains):
            continue
        if not matches_patterns(norm, include_patterns, exclude_patterns):
            continue
        seen.add(norm)
        result.append(norm)
    return result
