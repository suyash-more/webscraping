"""
Phase 2: Transform — filter discovery page_urls to news-related URLs.
Output: NewsURLSet (listing_urls, article_urls) per origin.
"""

from urllib.parse import urlparse

from etl.models import DiscoveryResult, NewsURLSet, SourceConfig


def _path_lower(url: str) -> str:
    """Return path part of URL, lowercased."""
    p = urlparse(url)
    return (p.path or "/").lower()


def _matches_news_keywords(path: str, keywords: list[str]) -> bool:
    """True if path contains any of the keywords (as segment or substring)."""
    for kw in keywords:
        if kw.lower() in path:
            return True
    return False


def _is_likely_listing(path: str, keywords: list[str]) -> bool:
    """
    Heuristic: listing pages often have segment like media, blog, news (index).
    Article pages often have longer path with slugs/ids.
    """
    if not _matches_news_keywords(path, keywords):
        return False
    # Short path or ends with known listing segment → listing
    segments = [s for s in path.split("/") if s]
    listing_segments = {"media", "blog", "blogs", "news", "updates", "daily-updates", "whats-new", "press", "releases"}
    if segments and segments[-1] in listing_segments:
        return True
    if len(segments) <= 2 and _matches_news_keywords(path, keywords):
        return True
    return False


def filter_news(discovery: DiscoveryResult, config: SourceConfig) -> NewsURLSet:
    """
    From DiscoveryResult and SourceConfig, produce NewsURLSet for that origin.
    Classifies URLs into listing_urls (paginated list pages) vs article_urls.
    """
    keywords = config.news_path_keywords or ["news", "media", "blog"]
    listing_urls: list[str] = []
    article_urls: list[str] = []

    for url in discovery.page_urls:
        if discovery.origin not in url:
            continue
        path = _path_lower(url)
        if not _matches_news_keywords(path, keywords):
            continue
        if _is_likely_listing(path, keywords):
            listing_urls.append(url)
        else:
            article_urls.append(url)

    return NewsURLSet(
        origin=discovery.origin,
        listing_urls=list(dict.fromkeys(listing_urls)),
        article_urls=list(dict.fromkeys(article_urls)),
        rss_urls=list(discovery.rss_urls),
    )
