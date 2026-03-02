"""
Sitemap crawling utilities — recursive sitemap crawl from robots.txt or direct URLs.
Used by prober.py for comprehensive site discovery.
"""

import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlparse

import requests

from etl.models import DiscoveryResult


# Namespaces for sitemap XML
SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
SITEMAP_INDEX_NS = SITEMAP_NS  # same for index


def _origin(url: str) -> str:
    """Return scheme + netloc for url."""
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}" if p.netloc else ""


def _get_text(el: ET.Element | None, default: str = "") -> str:
    if el is not None and el.text:
        return el.text.strip()
    return default


def _parse_robots_sitemaps(robots_url: str, session: requests.Session) -> list[str]:
    """Fetch robots.txt and return all Sitemap: URLs."""
    sitemaps: list[str] = []
    try:
        resp = session.get(robots_url, timeout=15)
        resp.raise_for_status()
        for line in resp.text.splitlines():
            line = line.strip()
            if line.lower().startswith("sitemap:"):
                sitemaps.append(line.split(":", 1)[1].strip())
    except Exception:
        pass
    return sitemaps


def _fetch_sitemap(sitemap_url: str, session: requests.Session) -> str | None:
    """Fetch sitemap and return response text or None."""
    try:
        resp = session.get(sitemap_url, timeout=30)
        resp.raise_for_status()
        return resp.text
    except Exception:
        return None


def _local_tag(tag: str) -> str:
    """Return local part of tag (no namespace)."""
    return tag.split("}")[-1] if tag and "}" in tag else (tag or "")


def _parse_sitemap_xml(xml_text: str, base_url: str) -> tuple[list[str], list[str]]:
    """
    Parse sitemap XML. Returns (child_sitemap_locs, page_locs).
    - If document is a sitemap index: child_sitemap_locs are <sitemap><loc>; page_locs = [].
    - If document is a urlset: child_sitemap_locs = []; page_locs are <url><loc>.
    """
    child_sitemaps: list[str] = []
    page_urls: list[str] = []

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return child_sitemaps, page_urls

    # Namespace-aware: find by local name (sitemap index and urlset use <loc>)
    for parent in root.iter():
        if parent.tag is None:
            continue
        local = _local_tag(parent.tag)
        if local == "sitemap":
            for loc in parent:
                if _local_tag(loc.tag) == "loc" and loc.text:
                    child_sitemaps.append(loc.text.strip())
        elif local == "url":
            for loc in parent:
                if _local_tag(loc.tag) == "loc" and loc.text:
                    page_urls.append(loc.text.strip())

    # Fallback: any <loc> not yet classified (some docs use no wrapper)
    if not child_sitemaps and not page_urls:
        for el in root.iter():
            if _local_tag(el.tag) == "loc" and el.text:
                u = el.text.strip()
                if u.endswith(".xml") or "sitemap" in u.lower():
                    child_sitemaps.append(u)
                else:
                    page_urls.append(u)

    # Dedupe and normalize (preserve absolute URLs as-is)
    def abs_url(u: str) -> str:
        if u.startswith("http://") or u.startswith("https://"):
            return u
        return urljoin(base_url, u)

    child_sitemaps = list(dict.fromkeys(abs_url(u) for u in child_sitemaps))
    page_urls = list(dict.fromkeys(abs_url(u) for u in page_urls))

    return child_sitemaps, page_urls


MAX_SITEMAP_CHILDREN = 20
MAX_PAGE_URLS = 500


def _crawl_sitemap_tree(
    sitemap_url: str,
    session: requests.Session,
    seen_sitemaps: set[str],
    result: DiscoveryResult,
) -> None:
    """Recursively crawl sitemap (index or urlset); fill result.sitemap_urls and result.page_urls."""
    if sitemap_url in seen_sitemaps:
        return
    if len(result.page_urls) >= MAX_PAGE_URLS:
        return
    seen_sitemaps.add(sitemap_url)
    result.sitemap_urls.append(sitemap_url)

    xml_text = _fetch_sitemap(sitemap_url, session)
    if not xml_text:
        return

    base = sitemap_url.rsplit("/", 1)[0] + "/"
    child_sitemaps, page_urls = _parse_sitemap_xml(xml_text, base)

    result.page_urls.extend(page_urls)

    # Cap child sitemaps to avoid crawling thousands of children
    for child in child_sitemaps[:MAX_SITEMAP_CHILDREN]:
        if len(result.page_urls) >= MAX_PAGE_URLS:
            break
        _crawl_sitemap_tree(child, session, seen_sitemaps, result)


def crawl_sitemaps_from_robots(origin: str, session: requests.Session) -> list[str]:
    """
    Crawl sitemaps discovered from robots.txt for the given origin.
    Returns list of page URLs found in all sitemaps.
    """
    result = DiscoveryResult(origin=origin)
    
    robots_url = f"{origin}/robots.txt"
    sitemap_urls = _parse_robots_sitemaps(robots_url, session)

    if not sitemap_urls:
        # Fallback: try common sitemap location
        sitemap_urls = [f"{origin}/sitemap.xml"]

    seen: set[str] = set()
    for sm in sitemap_urls:
        sm_abs = urljoin(origin + "/", sm)
        _crawl_sitemap_tree(sm_abs, session, seen, result)

    return list(dict.fromkeys(result.page_urls))


def crawl_sitemap_urls(sitemap_urls: list[str], session: requests.Session) -> list[str]:
    """
    Crawl a list of sitemap URLs and return all page URLs found.
    Used by prober.py for comprehensive sitemap crawling.
    """
    result = DiscoveryResult(origin="")
    seen: set[str] = set()
    
    for sitemap_url in sitemap_urls:
        _crawl_sitemap_tree(sitemap_url, session, seen, result)
    
    return list(dict.fromkeys(result.page_urls))
