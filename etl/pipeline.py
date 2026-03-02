"""
Multi-strategy ETL pipeline: probe -> filter -> extract(RSS/HTML/JSON) -> load.
No browser automation - pure requests-based with intelligent strategy selection.
"""

import time
from pathlib import Path
from urllib.parse import urlparse

from etl.config_loader import load_config
from etl.extract.fetcher import create_session, fetch
from etl.extract.prober import probe_multiple_origins
from etl.load.output import dedupe_articles, write_articles
from etl.models import Article, SiteProfile, NewsURLSet, SourceConfig
from etl.transform.article_extract import extract_article
from etl.transform.listing_parser import parse_listing
from etl.transform.news_filter import filter_multiple_profiles
from etl.transform.rss_extract import extract_from_multiple_feeds


def run_probe(config: SourceConfig, session) -> list[SiteProfile]:
    """Phase 0: Probe sites for RSS, SPA detection, related subdomains."""
    profiles = probe_multiple_origins(config.root_urls, session)
    return profiles


def run_filter(profiles: list[SiteProfile], config: SourceConfig) -> list[NewsURLSet]:
    """Phase 1: Filter URLs by extraction strategy."""
    return filter_multiple_profiles(profiles, config)


def run_extract_rss(
    news_sets: list[NewsURLSet],
    config: SourceConfig,
    session
) -> list[Article]:
    """Extract articles from RSS feeds (highest quality)."""
    articles = []
    
    for news_set in news_sets:
        if not news_set.rss_urls:
            continue
            
        rss_articles = extract_from_multiple_feeds(
            feed_urls=news_set.rss_urls,
            source_name=config.name,
            origin=news_set.origin,
            session=session,
            fetch_full_content=True,
            max_articles_per_feed=25
        )
        
        articles.extend(rss_articles)
        
        # Delay between origins
        if rss_articles:
            time.sleep(config.request_delay_seconds)
    
    return articles


MAX_DIRECT_ARTICLE_URLS = 25


def run_extract_html(
    news_sets: list[NewsURLSet],
    config: SourceConfig,
    session,
    profiles_by_origin: dict[str, SiteProfile],
    verify_phases: bool = False,
) -> list[Article]:
    """Extract articles from HTML listings and direct article URLs."""
    articles = []
    seen_article_urls = set()
    delay = config.request_delay_seconds

    for news_set in news_sets:
        origin = news_set.origin
        source_name = config.name
        profile = profiles_by_origin.get(origin)
        embedded_json_keys = profile.embedded_json_keys if profile else []

        # 1) Process listing pages
        root_urls_set = set(config.root_urls)
        listing_batch = news_set.listing_urls[:config.max_listing_pages]
        if verify_phases and listing_batch:
            print(f"  [Extract-HTML] processing {len(listing_batch)} listing pages for {origin}...")

        for listing_url in listing_batch:
            page = fetch(listing_url, origin, session, delay_seconds=delay)
            if not page.html:
                continue

            listing_result = parse_listing(page.html, listing_url)

            # If this is a root seed and no links found, treat page as article
            if listing_url in root_urls_set and not listing_result.article_urls:
                art = extract_article(
                    page.html, listing_url, source_name, origin,
                    embedded_json_keys=embedded_json_keys
                )
                if art and (art.body or art.title != "Untitled"):
                    articles.append(art)

            # Extract from found article links (cap per listing page)
            for art_url in listing_result.article_urls[:MAX_DIRECT_ARTICLE_URLS]:
                if art_url in seen_article_urls:
                    continue
                seen_article_urls.add(art_url)

                if delay > 0:
                    time.sleep(delay)

                fp = fetch(art_url, origin, session, delay_seconds=0)
                if fp.html:
                    art = extract_article(
                        fp.html, art_url, source_name, origin,
                        embedded_json_keys=embedded_json_keys
                    )
                    if art and (art.body or art.title != "Untitled"):
                        articles.append(art)

            # Follow pagination
            next_url = listing_result.next_page_url
            for _ in range(config.max_listing_pages - 1):
                if not next_url:
                    break

                if delay > 0:
                    time.sleep(delay)

                page = fetch(next_url, origin, session, delay_seconds=0)
                if not page.html:
                    break

                listing_result = parse_listing(page.html, next_url)
                for art_url in listing_result.article_urls[:MAX_DIRECT_ARTICLE_URLS]:
                    if art_url in seen_article_urls:
                        continue
                    seen_article_urls.add(art_url)

                    if delay > 0:
                        time.sleep(delay)

                    fp = fetch(art_url, origin, session, delay_seconds=0)
                    if fp.html:
                        art = extract_article(
                            fp.html, art_url, source_name, origin,
                            embedded_json_keys=embedded_json_keys
                        )
                        if art and (art.body or art.title != "Untitled"):
                            articles.append(art)

                next_url = listing_result.next_page_url

        # 2) Direct article URLs from sitemaps (capped)
        direct_batch = news_set.article_urls[:MAX_DIRECT_ARTICLE_URLS]
        if verify_phases and direct_batch:
            total = len(news_set.article_urls)
            print(f"  [Extract-HTML] fetching {len(direct_batch)}/{total} direct article URLs for {origin}...")

        for art_url in direct_batch:
            if art_url in seen_article_urls:
                continue
            seen_article_urls.add(art_url)

            if delay > 0:
                time.sleep(delay)

            fp = fetch(art_url, origin, session, delay_seconds=0)
            if fp.html:
                art = extract_article(
                    fp.html, art_url, source_name, origin,
                    embedded_json_keys=embedded_json_keys
                )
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
    Run multi-strategy ETL pipeline:
    Phase 0: Probe sites (RSS discovery, SPA detection, related origins)
    Phase 1: Filter URLs by extraction strategy
    Phase 2a: Extract from RSS feeds (highest quality)
    Phase 2b: Extract from HTML listings and articles
    Phase 3: Dedupe and write
    """
    output_path = Path(output_path)
    if sources_filter:
        sources = [s for s in sources if s.name in sources_filter]
    if not sources:
        return []

    # Create shared session with proper headers and retry logic
    session = create_session()
    all_articles = []

    for config in sources:
        if verify_phases:
            print(f"\n=== Processing {config.name} ===")
        
        # Phase 0: Probe
        profiles = run_probe(config, session)
        if verify_phases:
            for profile in profiles:
                reachable_tag = "reachable" if profile.reachable else "UNREACHABLE"
                spa_status = "spa=yes" if profile.is_spa else "spa=no"
                rss_count = len(profile.rss_urls)
                sitemap_count = len(profile.sitemap_urls)
                page_count = len(profile.page_urls)
                related_count = len(profile.related_origins)
                json_keys = len(profile.embedded_json_keys)
                print(f"[Probe] {profile.origin}: {reachable_tag}, {spa_status}, rss={rss_count}, sitemaps={sitemap_count}, pages={page_count}, related={related_count}, json_keys={json_keys}")
                for err in profile.errors:
                    print(f"  !! {err}")
                if profile.rss_urls:
                    print(f"  rss: {profile.rss_urls}")
                if profile.related_origins:
                    print(f"  related: {profile.related_origins}")

        # Phase 1: Filter
        news_sets = run_filter(profiles, config)
        if verify_phases:
            total_rss = sum(len(ns.rss_urls) for ns in news_sets)
            total_listings = sum(len(ns.listing_urls) for ns in news_sets)
            total_articles = sum(len(ns.article_urls) for ns in news_sets)
            print(f"[Filter] {total_rss} RSS feeds, {total_listings} listing pages, {total_articles} article URLs")

        # Create lookup for profiles by origin
        profiles_by_origin = {p.origin: p for p in profiles}

        # Phase 2a: Extract from RSS (highest priority)
        rss_articles = run_extract_rss(news_sets, config, session)
        if verify_phases:
            print(f"[Extract-RSS] {len(rss_articles)} articles from RSS feeds")

        # Phase 2b: Extract from HTML
        html_articles = run_extract_html(news_sets, config, session, profiles_by_origin, verify_phases)
        if verify_phases:
            print(f"[Extract-HTML] {len(html_articles)} articles from HTML")

        all_articles.extend(rss_articles)
        all_articles.extend(html_articles)

    # Phase 3: Dedupe and write
    deduped = dedupe_articles(all_articles)
    write_articles(deduped, output_path, output_format=output_format, dedupe=False)
    
    if verify_phases:
        print(f"\n[Load] Wrote {len(deduped)} articles to {output_path}")
        print(f"Total articles before deduplication: {len(all_articles)}")
        print(f"Articles removed by deduplication: {len(all_articles) - len(deduped)}")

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
