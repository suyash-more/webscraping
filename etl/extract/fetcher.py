"""
HTTP fetching with retry logic, session reuse, and proper headers.
No browser automation - pure requests-based fetching.
"""

import time
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from etl.models import FetchedPage


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


def create_session() -> requests.Session:
    """Create a requests session with proper headers and retry logic."""
    session = requests.Session()
    
    # Set proper headers to avoid being blocked
    session.headers.update({
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.5',
        'Accept-Encoding': 'gzip, deflate',
        'Connection': 'keep-alive',
        'Upgrade-Insecure-Requests': '1',
    })
    
    # Configure retry strategy
    retry_strategy = Retry(
        total=3,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["HEAD", "GET", "OPTIONS"]
    )
    
    adapter = HTTPAdapter(max_retries=retry_strategy)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    
    return session


def fetch(
    url: str,
    origin: str,
    session: requests.Session | None = None,
    delay_seconds: float = 0,
) -> FetchedPage:
    """
    Fetch URL and return FetchedPage using requests with retry logic.
    """
    if delay_seconds > 0:
        time.sleep(delay_seconds)

    if session is None:
        session = create_session()
    
    try:
        resp = session.get(url, timeout=30)
        return FetchedPage(
            url=url,
            html=resp.text,
            status_code=resp.status_code,
            origin=origin,
        )
    except Exception as e:
        return FetchedPage(
            url=url,
            html="",
            status_code=0,
            origin=origin,
        )


def fetch_rss(url: str, session: requests.Session | None = None) -> str:
    """
    Fetch RSS/XML content for feedparser.
    Returns raw XML text or empty string on failure.
    """
    if session is None:
        session = create_session()
    
    try:
        resp = session.get(url, timeout=30)
        resp.raise_for_status()
        return resp.text
    except Exception:
        return ""
