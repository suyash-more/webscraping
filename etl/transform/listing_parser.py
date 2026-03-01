"""
Phase 3b: Parse listing pages — extract article links and next page URL.
Uses BeautifulSoup; heuristic for pagination (next, page=N).
"""

import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from etl.models import ListingResult


def parse_listing(html: str, page_url: str) -> ListingResult:
    """
    Parse listing page HTML; return article URLs and next page link if any.
    Heuristic: collect links that look like article URLs (same origin, path not just nav).
    """
    soup = BeautifulSoup(html, "html.parser")
    base_origin = f"{urlparse(page_url).scheme}://{urlparse(page_url).netloc}"
    article_urls: list[str] = []
    next_page_url: str | None = None

    # Find next page: links with "next", "page=2", "page/2", etc.
    for a in soup.find_all("a", href=True):
        href = a.get("href", "").strip()
        if not href or href.startswith("#"):
            continue
        full = urljoin(page_url, href)
        text = (a.get_text() or "").lower()
        if "next" in text or "next" in href.lower():
            next_page_url = full
            break
        if re.search(r"page[=/\-](\d+)", href, re.I):
            next_page_url = full
            break

    if not next_page_url:
        # Try rel="next"
        link_next = soup.find("link", rel="next", href=True)
        if link_next and link_next.get("href"):
            next_page_url = urljoin(page_url, link_next["href"])

    # Collect links that look like articles: same origin, not nav/footer, often longer path
    for a in soup.find_all("a", href=True):
        href = a.get("href", "").strip()
        if not href or href.startswith("#") or "javascript:" in href.lower():
            continue
        full = urljoin(page_url, href)
        try:
            p = urlparse(full)
        except Exception:
            continue
        if p.netloc != urlparse(page_url).netloc:
            continue
        if full in article_urls:
            continue
        # Skip common non-article paths
        path_lower = (p.path or "").lower()
        skip = any(x in path_lower for x in [
            "/login", "/register", "/account", "/cart", "/search",
            "/tag/", "/category/", "/author/", "/page/", "/feed",
            "javascript", ".pdf", ".xml", ".rss", "utm_",
        ])
        if skip:
            continue
        # Skip bare homepage / same-page links
        segments = [s for s in path_lower.split("/") if s]
        if not segments or (len(segments) == 1 and segments[0] in ("", "index", "index.html")):
            continue
        article_urls.append(full)

    return ListingResult(
        article_urls=list(dict.fromkeys(article_urls)),
        next_page_url=next_page_url,
    )
