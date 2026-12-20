"""Fetcher layer: polite HTTP fetching with robots.txt compliance and circuit breaking."""

from lorevault.fetcher.base import BaseFetcher, FetchResult
from lorevault.fetcher.httpx_fetcher import HttpxFetcher

__all__ = ["BaseFetcher", "FetchResult", "HttpxFetcher"]
