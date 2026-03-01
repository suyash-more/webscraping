"""
Data models for the ETL pipeline (spec-driven).
See spec/SPEC.md for schema definitions.
"""

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class DiscoveryResult:
    """Output of Phase 1 discovery per origin."""
    origin: str
    sitemap_urls: list[str] = field(default_factory=list)
    page_urls: list[str] = field(default_factory=list)
    rss_urls: list[str] = field(default_factory=list)


@dataclass
class NewsURLSet:
    """Output of Phase 2: news-related URLs per origin."""
    origin: str
    listing_urls: list[str] = field(default_factory=list)
    article_urls: list[str] = field(default_factory=list)
    rss_urls: list[str] = field(default_factory=list)


@dataclass
class FetchedPage:
    """Output of Phase 3a fetch."""
    url: str
    html: str
    status_code: int
    origin: str


@dataclass
class Article:
    """Canonical article schema (Phase 3b + 4)."""
    title: str
    url: str
    published_at: Optional[str] = None
    author: Optional[str] = None
    body: str = ""
    image: Optional[str] = None
    source: str = ""
    origin: str = ""


@dataclass
class ListingResult:
    """Result of parsing a listing page (Phase 3b)."""
    article_urls: list[str] = field(default_factory=list)
    next_page_url: Optional[str] = None


@dataclass
class SourceConfig:
    """Per-source config (from YAML)."""
    name: str
    root_urls: list[str]
    use_playwright: bool = False
    news_path_keywords: list[str] = field(default_factory=list)
    max_listing_pages: int = 50
    request_delay_seconds: float = 1.0
