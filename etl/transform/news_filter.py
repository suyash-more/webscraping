"""
Strategy-based news URL filtering.
Classifies URLs by extraction strategy: RSS, HTML listings, direct articles, or SPA (skip).
"""

from urllib.parse import urlparse

from etl.models import SiteProfile, NewsURLSet, SourceConfig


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


def _classify_url_strategy(url: str, profile: SiteProfile, keywords: list[str]) -> str:
    """
    Classify URL by extraction strategy.
    Returns: 'rss', 'listing', 'article', or 'spa_skip'
    """
    # RSS URLs get RSS strategy
    if url in profile.rss_urls:
        return 'rss'
    
    path = _path_lower(url)
    
    # If site is SPA and URL doesn't match news keywords, skip
    if profile.is_spa and not _matches_news_keywords(path, keywords):
        return 'spa_skip'
    
    # If matches news keywords
    if _matches_news_keywords(path, keywords):
        if _is_likely_listing(path, keywords):
            return 'listing'
        else:
            return 'article'
    
    # Non-news URLs on SPA sites are likely not extractable
    if profile.is_spa:
        return 'spa_skip'
    
    # Non-news URLs on regular sites might still be worth trying
    return 'article'


def filter_news_by_strategy(profile: SiteProfile, config: SourceConfig) -> NewsURLSet:
    """
    Filter and classify URLs by extraction strategy.
    
    Returns NewsURLSet with:
    - rss_urls: RSS/Atom feeds (highest priority)
    - listing_urls: HTML listing pages to parse for article links
    - article_urls: Direct article URLs to extract content from
    - spa_urls: SPA URLs that can't be extracted (logged but skipped)
    """
    keywords = config.news_path_keywords or ["news", "media", "blog"]
    
    rss_urls = []
    listing_urls = []
    article_urls = []
    spa_urls = []
    
    # RSS feeds always get RSS strategy
    rss_urls.extend(profile.rss_urls)
    
    # Classify page URLs by strategy
    for url in profile.page_urls:
        if profile.origin not in url:
            continue
            
        strategy = _classify_url_strategy(url, profile, keywords)
        
        if strategy == 'rss':
            rss_urls.append(url)
        elif strategy == 'listing':
            listing_urls.append(url)
        elif strategy == 'article':
            article_urls.append(url)
        elif strategy == 'spa_skip':
            spa_urls.append(url)
    
    # If no listings found but we have the root URL, treat it as a listing
    # (common case: homepage has news links)
    if not listing_urls and not rss_urls:
        root_url = profile.origin
        if root_url not in article_urls and root_url not in spa_urls:
            listing_urls.append(root_url)
    
    return NewsURLSet(
        origin=profile.origin,
        listing_urls=list(dict.fromkeys(listing_urls)),
        article_urls=list(dict.fromkeys(article_urls)),
        rss_urls=list(dict.fromkeys(rss_urls)),
    )


def filter_multiple_profiles(profiles: list[SiteProfile], config: SourceConfig) -> list[NewsURLSet]:
    """Filter multiple site profiles and return list of NewsURLSet objects."""
    results = []
    for profile in profiles:
        news_urls = filter_news_by_strategy(profile, config)
        results.append(news_urls)
    return results
