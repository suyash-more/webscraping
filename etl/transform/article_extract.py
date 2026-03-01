"""
Phase 3b: Extract article content from HTML using Trafilatura.
Output: Article (canonical schema) or None if extraction fails.
"""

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
) -> Article | None:
    """
    Extract title, date, author, body, image from HTML (Trafilatura).
    Returns Article or None if no meaningful content.
    """
    if not trafilatura:
        return _fallback_extract(html, url, source_name, origin)

    try:
        extracted = trafilatura.extract(
            html,
            url=url,
            include_comments=False,
            include_tables=False,
            output_format="dict",
            favor_precision=True,
        )
    except Exception:
        return _fallback_extract(html, url, source_name, origin)

    if not extracted:
        return _fallback_extract(html, url, source_name, origin)

    title = (extracted.get("title") or "").strip() or "Untitled"
    body = (extracted.get("text") or "").strip()
    if not body and not title:
        return None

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


def _fallback_extract(html: str, url: str, source_name: str, origin: str) -> Article | None:
    """Minimal extraction when Trafilatura is missing or fails. Works for SPAs."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    title_el = soup.find("title")
    title = (title_el.get_text() if title_el else "").strip() or "Untitled"
    body = ""
    meta = soup.find("meta", attrs={"name": "description"}) or soup.find("meta", attrs={"property": "og:description"})
    if meta and meta.get("content"):
        body = meta["content"].strip()
    if not body:
        # Prefer main content container (SPA / article pages)
        for selector in ("main", "article", "[role='main']", ".content", ".article-body", ".post-content", "[class*='article']", "[class*='content']"):
            el = soup.select_one(selector)
            if el:
                body = (el.get_text(separator=" ", strip=True) or "").strip()
                if len(body) > 50:
                    break
    if not body:
        for p in soup.find_all("p"):
            t = (p.get_text() or "").strip()
            if len(t) > 80:
                body = t
                break
    return Article(
        title=title,
        url=url,
        published_at=None,
        author=None,
        body=body or "",
        image=None,
        source=source_name,
        origin=origin,
    )
