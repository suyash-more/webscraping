"""
Phase 0: Site probing -- discover RSS feeds, detect SPAs, find related subdomains.
This is the core intelligence that determines how to extract from each site.
"""

import re
import time
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from etl.models import SiteProfile


COMMON_SUBDOMAIN_PREFIXES = ["blog", "www", "news", "media"]
COMMON_RSS_PATHS = ["/feed/", "/rss", "/rss.xml", "/atom.xml", "/blog/feed/", "/news/feed/"]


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


def _discover_rss_from_html(html: str, base_url: str) -> list[str]:
    """Discover RSS/Atom feeds from HTML <link> tags."""
    feeds = []
    try:
        soup = BeautifulSoup(html, 'html.parser')
        for link in soup.find_all('link', rel='alternate'):
            type_attr = link.get('type', '').lower()
            if 'rss' in type_attr or 'atom' in type_attr or 'xml' in type_attr:
                href = link.get('href')
                if href:
                    feeds.append(urljoin(base_url, href))
    except Exception:
        pass
    return feeds


def _verify_rss_url(url: str, session: requests.Session) -> bool:
    """Check if URL is a valid RSS/Atom feed by fetching it."""
    try:
        resp = session.get(url, timeout=10)
        if resp.status_code != 200:
            return False
        ct = resp.headers.get('content-type', '').lower()
        text_start = resp.text[:500].lower()
        is_feed = (
            'xml' in ct or 'rss' in ct or 'atom' in ct
            or '<rss' in text_start
            or '<feed' in text_start
            or '<?xml' in text_start
        )
        return is_feed
    except Exception:
        return False


def _detect_spa(html: str) -> tuple[bool, list[str]]:
    """Detect if page is SPA and find embedded JSON keys."""
    is_spa = False
    json_keys = []

    try:
        soup = BeautifulSoup(html, 'html.parser')

        # Scan for embedded JSON BEFORE decomposing scripts
        for script in soup.find_all('script'):
            script_text = script.get_text() or ''
            patterns = [
                r'__NEXT_DATA__',
                r'window\.__INITIAL_STATE__',
                r'window\.__data',
                r'window\.APP_STATE',
                r'window\.REDUX_STATE'
            ]
            for pattern in patterns:
                if re.search(pattern, script_text, re.IGNORECASE):
                    json_keys.append(pattern.replace('window\\.', '').replace('\\', ''))

        # Now remove script/style for text content check
        for tag in soup(["script", "style"]):
            tag.decompose()

        body = soup.find('body')
        if body:
            text_content = body.get_text(strip=True)
            if len(text_content) < 500:
                is_spa = True

    except Exception:
        pass

    return is_spa, json_keys


def _find_related_origins(html: str, base_origin: str) -> list[str]:
    """Find related subdomains (blog.*, www.*, etc.) from links in HTML."""
    related = []
    try:
        soup = BeautifulSoup(html, 'html.parser')
        base_domain = urlparse(base_origin).netloc
        domain_parts = base_domain.split('.')
        root_domain = '.'.join(domain_parts[-2:]) if len(domain_parts) >= 2 else base_domain

        for link in soup.find_all('a', href=True):
            href = link.get('href', '')
            if href.startswith('http'):
                parsed = urlparse(href)
                if parsed.netloc != base_domain and root_domain in parsed.netloc:
                    origin = f"{parsed.scheme}://{parsed.netloc}"
                    related.append(origin)

    except Exception:
        pass

    return list(dict.fromkeys(related))


def _guess_subdomain_origins(origin: str) -> list[str]:
    """
    Generate plausible subdomain origins to probe.
    E.g. for stockedge.com, try blog.stockedge.com, www.stockedge.com, etc.
    """
    parsed = urlparse(origin)
    domain = parsed.netloc
    scheme = parsed.scheme

    domain_parts = domain.split('.')
    if len(domain_parts) >= 3:
        root_domain = '.'.join(domain_parts[-2:])
    else:
        root_domain = domain

    candidates = []
    for prefix in COMMON_SUBDOMAIN_PREFIXES:
        subdomain = f"{prefix}.{root_domain}"
        if subdomain != domain:
            candidates.append(f"{scheme}://{subdomain}")

    return candidates


def _crawl_sitemaps(sitemap_urls: list[str], session: requests.Session) -> list[str]:
    """Crawl sitemaps to get page URLs."""
    from etl.extract.discovery import crawl_sitemap_urls
    return crawl_sitemap_urls(sitemap_urls, session)


def _is_reachable(url: str, session: requests.Session) -> tuple[bool, str]:
    """
    Quick connectivity check with a dedicated short-timeout session.
    Does NOT use the shared session (which has retries that make failures very slow).
    Returns (reachable, error_message).
    """
    try:
        # Use a raw session for the reachability check so retries don't slow us down
        resp = requests.get(
            url,
            timeout=8,
            headers=session.headers,
            allow_redirects=True,
        )
        return True, ""
    except requests.exceptions.ConnectionError as e:
        return False, f"connection failed: {e}"
    except requests.exceptions.Timeout:
        return False, "request timed out"
    except Exception as e:
        return False, str(e)


def probe_site(url: str, session: requests.Session | None = None) -> SiteProfile:
    """
    Probe a site to determine extraction strategies.
    Reports errors instead of silently swallowing them.
    """
    if session is None:
        from etl.extract.fetcher import create_session
        session = create_session()

    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"

    profile = SiteProfile(origin=origin)

    # Step 1: Check basic connectivity
    reachable, err = _is_reachable(url, session)
    if not reachable:
        profile.reachable = False
        profile.errors.append(f"cannot reach {origin}: {err}")

        # Even if main origin is unreachable, try guessing subdomain origins
        guessed = _guess_subdomain_origins(origin)
        for guess_origin in guessed:
            ok, _ = _is_reachable(guess_origin, session)
            if ok:
                profile.related_origins.append(guess_origin)

        if not profile.related_origins:
            profile.errors.append("no reachable subdomains found either")

        return profile

    # Step 2: Fetch robots.txt for sitemaps
    robots_url = f"{origin}/robots.txt"
    sitemap_urls = _parse_robots_sitemaps(robots_url, session)
    if not sitemap_urls:
        # Only add default if robots.txt didn't yield anything
        sitemap_urls = [f"{origin}/sitemap.xml"]

    # Step 3: Fetch main page HTML
    html = ""
    try:
        resp = session.get(url, timeout=30)
        resp.raise_for_status()
        html = resp.text
    except Exception as e:
        profile.errors.append(f"failed to fetch main page {url}: {e}")

    # Step 4: Discover RSS feeds from HTML + common paths
    rss_candidates = []
    if html:
        rss_candidates = _discover_rss_from_html(html, url)

    # Always try common RSS paths
    for path in COMMON_RSS_PATHS:
        rss_candidates.append(origin + path)
    rss_candidates = list(dict.fromkeys(rss_candidates))

    # Verify which RSS URLs actually serve feeds
    verified_rss = []
    for rss_url in rss_candidates:
        if _verify_rss_url(rss_url, session):
            verified_rss.append(rss_url)
    profile.rss_urls = verified_rss

    # Step 5: SPA detection + embedded JSON
    if html:
        is_spa, json_keys = _detect_spa(html)
        profile.is_spa = is_spa
        profile.embedded_json_keys = json_keys

    # Step 6: Find related origins from page links
    if html:
        related = _find_related_origins(html, origin)
        profile.related_origins = related

    # Also try guessing subdomain origins not found in links
    guessed = _guess_subdomain_origins(origin)
    for guess_origin in guessed:
        if guess_origin not in profile.related_origins:
            ok, _ = _is_reachable(guess_origin, session)
            if ok:
                profile.related_origins.append(guess_origin)

    # Step 7: Crawl sitemaps
    page_urls = _crawl_sitemaps(sitemap_urls, session)
    profile.sitemap_urls = sitemap_urls
    profile.page_urls = page_urls

    return profile


def probe_multiple_origins(urls: list[str], session: requests.Session | None = None) -> list[SiteProfile]:
    """Probe multiple URLs and their discovered related origins."""
    if session is None:
        from etl.extract.fetcher import create_session
        session = create_session()

    profiles = []
    seen_origins = set()

    for url in urls:
        origin = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
        if origin in seen_origins:
            continue

        profile = probe_site(url, session)
        profiles.append(profile)
        seen_origins.add(origin)

        # Also probe discovered related origins
        for related_origin in profile.related_origins:
            if related_origin not in seen_origins:
                try:
                    related_profile = probe_site(related_origin, session)
                    profiles.append(related_profile)
                    seen_origins.add(related_origin)
                    time.sleep(0.5)
                except Exception:
                    continue

    return profiles
