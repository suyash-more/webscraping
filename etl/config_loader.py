"""
Load spec-driven config from YAML or build from URL(s).
When user passes only URL(s), parameters are chosen by the code (defaults).
"""

from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml

from etl.models import SourceConfig

DEFAULT_KEYWORDS = [
    "news", "media", "blog", "articles", "updates",
    "daily-updates", "whats-new", "press", "releases",
]


def config_from_urls(urls: list[str]) -> list[SourceConfig]:
    """
    Build source config from a list of URLs. Parameters are chosen by the code:
    - name: from first URL host (e.g. stockedge.com)
    - root_urls: normalized input URLs
    - use_playwright: True (so dynamic sites work without user having to decide)
    - news_path_keywords: default list
    - max_listing_pages / request_delay_seconds: defaults
    """
    if not urls:
        return []
    normalized = []
    for u in urls:
        u = (u or "").strip()
        if not u:
            continue
        if not u.startswith("http://") and not u.startswith("https://"):
            u = "https://" + u
        normalized.append(u)
    if not normalized:
        return []
    first = urlparse(normalized[0])
    name = first.netloc or "source"
    return [
        SourceConfig(
            name=name,
            root_urls=normalized,
            use_playwright=True,
            news_path_keywords=DEFAULT_KEYWORDS.copy(),
            max_listing_pages=50,
            request_delay_seconds=1.0,
        )
    ]


def load_config(config_path: str | Path) -> list[SourceConfig]:
    """Load YAML config and return list of SourceConfig."""
    path = Path(config_path)
    if not path.exists():
        return []

    with open(path) as f:
        data = yaml.safe_load(f) or {}

    defaults = data.get("defaults") or {}
    default_keywords = defaults.get("news_path_keywords") or DEFAULT_KEYWORDS
    default_playwright = defaults.get("use_playwright", False)
    default_max_listing = defaults.get("max_listing_pages", 50)
    default_delay = defaults.get("request_delay_seconds", 1.0)

    sources: list[SourceConfig] = []
    for raw in data.get("sources") or []:
        name = raw.get("name") or "unknown"
        root_urls = raw.get("root_urls") or []
        if not root_urls:
            continue
        sources.append(SourceConfig(
            name=name,
            root_urls=root_urls,
            use_playwright=raw.get("use_playwright", default_playwright),
            news_path_keywords=raw.get("news_path_keywords") or default_keywords,
            max_listing_pages=raw.get("max_listing_pages", default_max_listing),
            request_delay_seconds=raw.get("request_delay_seconds", default_delay),
        ))
    return sources
