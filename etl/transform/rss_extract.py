"""
RSS/Atom feed extraction using feedparser.
High-quality structured data source for news articles.
"""

import time
from datetime import datetime
from typing import Optional

import feedparser
import requests
import trafilatura

from etl.models import Article


def _parse_published_date(entry) -> Optional[str]:
    """Extract and normalize published date from feed entry."""
    # Try different date fields
    date_fields = ['published_parsed', 'updated_parsed', 'created_parsed']
    
    for field in date_fields:
        if hasattr(entry, field) and getattr(entry, field):
            try:
                time_struct = getattr(entry, field)
                if time_struct:
                    # Convert to ISO format
                    dt = datetime(*time_struct[:6])
                    return dt.isoformat()
            except (ValueError, TypeError):
                continue
    
    # Try string date fields
    string_fields = ['published', 'updated', 'created']
    for field in string_fields:
        if hasattr(entry, field) and getattr(entry, field):
            try:
                date_str = getattr(entry, field)
                # feedparser often provides already parsed dates
                return date_str
            except:
                continue
    
    return None


def _extract_author(entry) -> Optional[str]:
    """Extract author from feed entry."""
    if hasattr(entry, 'author') and entry.author:
        return entry.author
    
    if hasattr(entry, 'authors') and entry.authors:
        # Take first author if multiple
        if isinstance(entry.authors, list) and entry.authors:
            first_author = entry.authors[0]
            if isinstance(first_author, dict) and 'name' in first_author:
                return first_author['name']
            elif isinstance(first_author, str):
                return first_author
    
    return None


def _extract_image(entry) -> Optional[str]:
    """Extract image URL from feed entry."""
    # Try media content
    if hasattr(entry, 'media_content') and entry.media_content:
        for media in entry.media_content:
            if media.get('type', '').startswith('image/'):
                return media.get('url')
    
    # Try enclosures
    if hasattr(entry, 'enclosures') and entry.enclosures:
        for enclosure in entry.enclosures:
            if enclosure.get('type', '').startswith('image/'):
                return enclosure.get('href')
    
    # Try media thumbnail
    if hasattr(entry, 'media_thumbnail') and entry.media_thumbnail:
        if isinstance(entry.media_thumbnail, list) and entry.media_thumbnail:
            return entry.media_thumbnail[0].get('url')
        elif isinstance(entry.media_thumbnail, dict):
            return entry.media_thumbnail.get('url')
    
    return None


def _get_full_article_content(url: str, session: requests.Session) -> str:
    """
    Fetch full article content from URL using trafilatura.
    Falls back to RSS description if extraction fails.
    """
    try:
        resp = session.get(url, timeout=30)
        resp.raise_for_status()
        
        # Extract with trafilatura
        extracted = trafilatura.extract(
            resp.text,
            output_format='dict',
            include_comments=False,
            include_tables=True,
        )
        
        if extracted and extracted.get('text'):
            return extracted['text']
    
    except Exception:
        pass
    
    return ""


def extract_from_rss(
    feed_url: str,
    source_name: str,
    origin: str,
    session: requests.Session | None = None,
    fetch_full_content: bool = True,
    max_articles: int = 50
) -> list[Article]:
    """
    Extract articles from RSS/Atom feed.
    
    Args:
        feed_url: URL of the RSS/Atom feed
        source_name: Name of the news source
        origin: Origin domain (e.g., "https://blog.example.com")
        session: Requests session for fetching full content
        fetch_full_content: Whether to fetch full article content from URLs
        max_articles: Maximum number of articles to extract
    
    Returns:
        List of Article objects
    """
    if session is None:
        from etl.extract.fetcher import create_session
        session = create_session()
    
    articles = []
    
    try:
        # Fetch RSS feed
        resp = session.get(feed_url, timeout=30)
        resp.raise_for_status()
        
        # Parse with feedparser
        feed = feedparser.parse(resp.text)
        
        if not feed.entries:
            return articles
        
        # Extract articles from entries
        for entry in feed.entries[:max_articles]:
            try:
                # Required fields
                title = getattr(entry, 'title', '').strip()
                link = getattr(entry, 'link', '').strip()
                
                if not title or not link:
                    continue
                
                # Optional fields
                published_at = _parse_published_date(entry)
                author = _extract_author(entry)
                image = _extract_image(entry)
                
                # Body content
                body = ""
                
                # Try to get description/summary from RSS first
                if hasattr(entry, 'summary') and entry.summary:
                    body = entry.summary
                elif hasattr(entry, 'description') and entry.description:
                    body = entry.description
                elif hasattr(entry, 'content') and entry.content:
                    if isinstance(entry.content, list) and entry.content:
                        body = entry.content[0].get('value', '')
                    elif isinstance(entry.content, dict):
                        body = entry.content.get('value', '')
                
                # Optionally fetch full article content
                if fetch_full_content and link:
                    full_content = _get_full_article_content(link, session)
                    if full_content and len(full_content) > len(body):
                        body = full_content
                    
                    # Small delay between requests
                    time.sleep(0.5)
                
                article = Article(
                    title=title,
                    url=link,
                    published_at=published_at,
                    author=author,
                    body=body,
                    image=image,
                    source=source_name,
                    origin=origin
                )
                
                articles.append(article)
                
            except Exception as e:
                # Skip problematic entries but continue processing
                continue
    
    except Exception as e:
        # Return empty list if feed parsing fails entirely
        pass
    
    return articles


def extract_from_multiple_feeds(
    feed_urls: list[str],
    source_name: str,
    origin: str,
    session: requests.Session | None = None,
    fetch_full_content: bool = True,
    max_articles_per_feed: int = 25
) -> list[Article]:
    """
    Extract articles from multiple RSS/Atom feeds.
    
    Args:
        feed_urls: List of RSS/Atom feed URLs
        source_name: Name of the news source
        origin: Origin domain
        session: Requests session
        fetch_full_content: Whether to fetch full article content
        max_articles_per_feed: Max articles per individual feed
    
    Returns:
        Combined list of Article objects from all feeds
    """
    if session is None:
        from etl.extract.fetcher import create_session
        session = create_session()
    
    all_articles = []
    
    for feed_url in feed_urls:
        try:
            articles = extract_from_rss(
                feed_url=feed_url,
                source_name=source_name,
                origin=origin,
                session=session,
                fetch_full_content=fetch_full_content,
                max_articles=max_articles_per_feed
            )
            all_articles.extend(articles)
            
            # Delay between feeds
            time.sleep(1.0)
            
        except Exception:
            # Continue with other feeds if one fails
            continue
    
    return all_articles