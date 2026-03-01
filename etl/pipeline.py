"""
Orchestrator: run full ETL pipeline (Phase 1 → 2 → 3 → 4).
Spec-driven; uses config for sources and defaults.
"""

import time
from pathlib import Path
from urllib.parse import urlparse

import requests

from etl.config_loader import load_config
from etl.extract.discovery import discover
from etl.extract.fetcher import fetch
from etl.load.output import dedupe_articles, write_articles
from etl.models import Article, DiscoveryResult, NewsURLSet, SourceConfig
from etl.transform.article_extract import extract_article
from etl.transform.listing_parser import parse_listing
from etl.transform.news_filter import filter_news


def _origin_from_url(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


def run_discovery(config: SourceConfig) -> list[DiscoveryResult]:
    """Phase 1: discover for each root URL; merge by origin."""
    by_origin: dict[str, DiscoveryResult] = {}
    session = requests.Session()
    session.headers["User-Agent"] = "NewsScraperETL/1.0"

    for root in config.root_urls:
        result = discover(root, session=session)
        origin = result.origin
        if origin not in by_origin:
            by_origin[origin] = result
        else:
            existing = by_origin[origin]
            existing.sitemap_urls = list(dict.fromkeys(existing.sitemap_urls + result.sitemap_urls))
            existing.page_urls = list(dict.fromkeys(existing.page_urls + result.page_urls))
            existing.rss_urls = list(dict.fromkeys(existing.rss_urls + result.rss_urls))

    return list(by_origin.values())


def run_filter(discoveries: list[DiscoveryResult], config: SourceConfig) -> list[NewsURLSet]:
    """Phase 2: filter to news URLs per origin."""
    news_sets = [filter_news(d, config) for d in discoveries]
    # When sitemap discovery yields no URLs (e.g. network failure), seed with root URL(s)
    # so the pipeline still runs: fetch homepage, parse for links, extract articles.
    for news_set in news_sets:
        if news_set.listing_urls or news_set.article_urls:
            continue
        root_for_origin = [u for u in config.root_urls if _origin_from_url(u) == news_set.origin]
        if root_for_origin:
            news_set.listing_urls = list(dict.fromkeys(root_for_origin))
    return news_sets


def run_fetch_and_extract(
    news_sets: list[NewsURLSet],
    config: SourceConfig,
) -> list[Article]:
    """Phase 3: fetch listing + article pages; extract articles; return list."""
    articles: list[Article] = []
    seen_article_urls: set[str] = set()
    delay = config.request_delay_seconds

    for news_set in news_sets:
        origin = news_set.origin
        source_name = config.name

        # 1) Process listing pages: fetch, parse for article links, then fetch those
        root_urls_set = set(config.root_urls)
        for listing_url in news_set.listing_urls[: 2 * config.max_listing_pages]:
            page = fetch(listing_url, config.use_playwright, origin, delay_seconds=delay)
            if not page.html:
                continue
            listing_result = parse_listing(page.html, listing_url)
            # If this is a root seed and no links found, treat the page itself as an article (direct URL case)
            if listing_url in root_urls_set and not listing_result.article_urls:
                art = extract_article(page.html, listing_url, source_name, origin)
                if art and (art.body or art.title != "Untitled"):
                    articles.append(art)
            for art_url in listing_result.article_urls:
                if art_url in seen_article_urls:
                    continue
                seen_article_urls.add(art_url)
                if delay > 0:
                    time.sleep(delay)
                fp = fetch(art_url, config.use_playwright, origin, delay_seconds=0)
                if fp.html:
                    art = extract_article(fp.html, art_url, source_name, origin)
                    if art and (art.body or art.title != "Untitled"):
                        articles.append(art)

            # Pagination: follow next page up to max_listing_pages
            next_url = listing_result.next_page_url
            for _ in range(config.max_listing_pages - 1):
                if not next_url:
                    break
                if delay > 0:
                    time.sleep(delay)
                page = fetch(next_url, config.use_playwright, origin, delay_seconds=0)
                if not page.html:
                    break
                listing_result = parse_listing(page.html, next_url)
                for art_url in listing_result.article_urls:
                    if art_url in seen_article_urls:
                        continue
                    seen_article_urls.add(art_url)
                    if delay > 0:
                        time.sleep(delay)
                    fp = fetch(art_url, config.use_playwright, origin, delay_seconds=0)
                    if fp.html:
                        art = extract_article(fp.html, art_url, source_name, origin)
                        if art and (art.body or art.title != "Untitled"):
                            articles.append(art)
                next_url = listing_result.next_page_url

        # 2) Direct article URLs from sitemap
        for art_url in news_set.article_urls:
            if art_url in seen_article_urls:
                continue
            seen_article_urls.add(art_url)
            if delay > 0:
                time.sleep(delay)
            fp = fetch(art_url, config.use_playwright, origin, delay_seconds=0)
            if fp.html:
                art = extract_article(fp.html, art_url, source_name, origin)
                if art and (art.body or art.title != "Untitled"):
                    articles.append(art)

    return articles


def run_with_sources(
    sources: list[SourceConfig],
    output_path: str | Path,
    output_format: str = "jsonl",
    sources_filter: list[str] | None = None,
    verify_phases: bool = False,
) -> list[Article]:
    """
    Run full ETL for given source configs (discovery → filter → fetch+extract → dedupe+write).
    If sources_filter is set, only run those source names.
    If verify_phases is True, print per-phase counts before running fetch.
    Returns list of articles written.
    """
    output_path = Path(output_path)
    if sources_filter:
        sources = [s for s in sources if s.name in sources_filter]
    if not sources:
        return []

    all_articles: list[Article] = []
    for config in sources:
        # Phase 1: Discovery
        discoveries = run_discovery(config)
        if verify_phases:
            for d in discoveries:
                print(f"[Phase 1] {d.origin}: sitemaps={len(d.sitemap_urls)}, page_urls={len(d.page_urls)}")
        # Phase 2: Filter
        news_sets = run_filter(discoveries, config)
        if verify_phases:
            for ns in news_sets:
                print(f"[Phase 2] {ns.origin}: listing_urls={len(ns.listing_urls)}, article_urls={len(ns.article_urls)}")
                if ns.listing_urls:
                    s = ns.listing_urls[0]
                    print(f"  listing_sample: {s[:80] + '...' if len(s) > 80 else s}")
        # Phase 3+4: Fetch, extract, then dedupe+write
        articles = run_fetch_and_extract(news_sets, config)
        if verify_phases:
            print(f"[Phase 3] extracted articles={len(articles)}")
        all_articles.extend(articles)

    deduped = dedupe_articles(all_articles)
    write_articles(deduped, output_path, format=output_format, dedupe=False)
    if verify_phases:
        print(f"[Phase 4] wrote {len(deduped)} articles to {output_path}")
    return deduped


def run(
    config_path: str | Path,
    output_path: str | Path,
    output_format: str = "jsonl",
    sources_filter: list[str] | None = None,
    verify_phases: bool = False,
) -> list[Article]:
    """
    Run full ETL from config file: load → run_with_sources.
    """
    config_path = Path(config_path)
    if not config_path.exists():
        return []
    sources = load_config(config_path)
    return run_with_sources(sources, output_path, output_format, sources_filter, verify_phases)
