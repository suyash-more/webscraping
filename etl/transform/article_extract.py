"""
Article content extraction from HTML using Trafilatura and embedded JSON.
Handles server-rendered pages and SPAs with embedded data.
"""

import json
import re
from urllib.parse import urlparse

from etl.models import Article

try:
    import trafilatura
except ImportError:
    trafilatura = None


def extract_article(
    html: str,
    url: str,
    source_name: str,
    origin: str,
    embedded_json_keys: list[str] | None = None,
) -> Article | None:
    """
    Extract title, date, author, body, image from HTML.
    
    Strategy:
    1. Try embedded JSON extraction if keys provided
    2. Use Trafilatura for server-rendered content
    3. Fall back to BeautifulSoup parsing
    
    Args:
        html: Raw HTML content
        url: Article URL
        source_name: Name of the news source
        origin: Origin domain
        embedded_json_keys: List of JSON keys to look for (e.g., ['__NEXT_DATA__'])
    
    Returns:
        Article object or None if extraction fails
    """
    # Try embedded JSON first if we have keys to look for
    if embedded_json_keys:
        article = _extract_from_embedded_json(html, url, source_name, origin, embedded_json_keys)
        if article:
            return article
    
    # Try Trafilatura for server-rendered content
    if trafilatura:
        try:
            extracted = trafilatura.extract(
                html,
                url=url,
                include_comments=False,
                include_tables=False,
                output_format="dict",
                favor_precision=True,
            )
            
            if extracted:
                title = (extracted.get("title") or "").strip() or "Untitled"
                body = (extracted.get("text") or "").strip()
                
                if title or body:  # Accept if we have at least title or body
                    date_str = extracted.get("date")
                    if date_str and hasattr(date_str, "isoformat"):
                        date_str = date_str.isoformat()
                    author = extracted.get("author")

                    return Article(
                        title=title,
                        url=url,
                        published_at=str(date_str) if date_str else None,
                        author=author,
                        body=body,
                        image=extracted.get("image") or None,
                        source=source_name,
                        origin=origin,
                    )
        except Exception:
            pass
    
    # Fallback to BeautifulSoup parsing
    return _fallback_extract(html, url, source_name, origin)


def _extract_from_embedded_json(
    html: str,
    url: str,
    source_name: str,
    origin: str,
    json_keys: list[str]
) -> Article | None:
    """
    Extract article data from embedded JSON in script tags.
    Common patterns: __NEXT_DATA__, window.__INITIAL_STATE__, etc.
    """
    from bs4 import BeautifulSoup
    
    try:
        soup = BeautifulSoup(html, 'html.parser')
        
        # Look for script tags with embedded JSON
        for script in soup.find_all('script'):
            script_text = script.get_text() or ''
            
            # Check each JSON key pattern
            for key in json_keys:
                # Pattern 1: <script id="__NEXT_DATA__">{"props":...}</script>
                if script.get('id') == key:
                    try:
                        data = json.loads(script_text)
                        article = _parse_json_for_article(data, url, source_name, origin)
                        if article:
                            return article
                    except json.JSONDecodeError:
                        continue
                
                # Pattern 2: window.__NEXT_DATA__ = {"props":...}
                pattern = rf'{re.escape(key)}\s*=\s*(\{{.*?\}});?'
                match = re.search(pattern, script_text, re.DOTALL)
                if match:
                    try:
                        json_str = match.group(1)
                        data = json.loads(json_str)
                        article = _parse_json_for_article(data, url, source_name, origin)
                        if article:
                            return article
                    except json.JSONDecodeError:
                        continue
    
    except Exception:
        pass
    
    return None


def _parse_json_for_article(data: dict, url: str, source_name: str, origin: str) -> Article | None:
    """
    Parse JSON data structure to extract article fields.
    This is heuristic-based since JSON structures vary by site.
    """
    try:
        # Common patterns for article data in JSON
        article_data = None
        
        # Pattern 1: Next.js pageProps structure
        if 'props' in data and 'pageProps' in data['props']:
            pageProps = data['props']['pageProps']
            
            # Look for article/post/content keys
            for key in ['article', 'post', 'content', 'data', 'item']:
                if key in pageProps:
                    article_data = pageProps[key]
                    break
        
        # Pattern 2: Direct article data
        elif any(key in data for key in ['article', 'post', 'content']):
            for key in ['article', 'post', 'content']:
                if key in data:
                    article_data = data[key]
                    break
        
        # Pattern 3: Nested in other structures
        elif 'data' in data:
            nested = data['data']
            if isinstance(nested, dict):
                for key in ['article', 'post', 'content', 'item']:
                    if key in nested:
                        article_data = nested[key]
                        break
        
        if not article_data or not isinstance(article_data, dict):
            return None
        
        # Extract fields from article data
        title = ""
        body = ""
        author = None
        published_at = None
        image = None
        
        # Title extraction
        for title_key in ['title', 'headline', 'name', 'subject']:
            if title_key in article_data and article_data[title_key]:
                title = str(article_data[title_key]).strip()
                break
        
        # Body extraction
        for body_key in ['body', 'content', 'text', 'description', 'summary']:
            if body_key in article_data and article_data[body_key]:
                body = str(article_data[body_key]).strip()
                break
        
        # Author extraction
        for author_key in ['author', 'byline', 'writer']:
            if author_key in article_data and article_data[author_key]:
                author_val = article_data[author_key]
                if isinstance(author_val, dict) and 'name' in author_val:
                    author = str(author_val['name']).strip()
                elif isinstance(author_val, str):
                    author = author_val.strip()
                break
        
        # Date extraction
        for date_key in ['publishedAt', 'published_at', 'date', 'createdAt', 'created_at']:
            if date_key in article_data and article_data[date_key]:
                published_at = str(article_data[date_key]).strip()
                break
        
        # Image extraction
        for img_key in ['image', 'featuredImage', 'thumbnail', 'photo']:
            if img_key in article_data and article_data[img_key]:
                img_val = article_data[img_key]
                if isinstance(img_val, dict) and 'url' in img_val:
                    image = str(img_val['url']).strip()
                elif isinstance(img_val, str):
                    image = img_val.strip()
                break
        
        # Return article if we have at least title or body
        if title or body:
            return Article(
                title=title or "Untitled",
                url=url,
                published_at=published_at,
                author=author,
                body=body,
                image=image,
                source=source_name,
                origin=origin,
            )
    
    except Exception:
        pass
    
    return None


def _fallback_extract(html: str, url: str, source_name: str, origin: str) -> Article | None:
    """Minimal extraction when Trafilatura fails. Enhanced for SPA content."""
    from bs4 import BeautifulSoup
    
    soup = BeautifulSoup(html, "html.parser")
    
    # Title extraction
    title = ""
    title_el = soup.find("title")
    if title_el:
        title = title_el.get_text().strip()
    
    # Try Open Graph title
    if not title:
        og_title = soup.find("meta", attrs={"property": "og:title"})
        if og_title and og_title.get("content"):
            title = og_title["content"].strip()
    
    title = title or "Untitled"
    
    # Body extraction
    body = ""
    
    # Try meta description first
    meta = soup.find("meta", attrs={"name": "description"}) or soup.find("meta", attrs={"property": "og:description"})
    if meta and meta.get("content"):
        body = meta["content"].strip()
    
    # Try main content containers (enhanced for SPAs)
    if not body or len(body) < 100:
        selectors = [
            "main", "article", "[role='main']", 
            ".content", ".article-body", ".post-content", 
            "[class*='article']", "[class*='content']", "[class*='post']",
            ".entry-content", ".article-content", ".story-body",
            "[data-testid*='article']", "[data-testid*='content']"
        ]
        
        for selector in selectors:
            el = soup.select_one(selector)
            if el:
                text = el.get_text(separator=" ", strip=True).strip()
                if len(text) > len(body):
                    body = text
                if len(body) > 200:  # Good enough content found
                    break
    
    # Last resort: find longest paragraph
    if not body or len(body) < 50:
        longest_p = ""
        for p in soup.find_all("p"):
            text = p.get_text().strip()
            if len(text) > len(longest_p):
                longest_p = text
        if len(longest_p) > len(body):
            body = longest_p
    
    # Image extraction
    image = None
    og_image = soup.find("meta", attrs={"property": "og:image"})
    if og_image and og_image.get("content"):
        image = og_image["content"].strip()
    
    # Return article if we have meaningful content
    if title != "Untitled" or len(body) > 20:
        return Article(
            title=title,
            url=url,
            published_at=None,
            author=None,
            body=body,
            image=image,
            source=source_name,
            origin=origin,
        )
    
    return None
