"""
Phase 3a: Fetch — get HTML for a URL via requests or Playwright.
Output: FetchedPage (url, html, status_code, origin).
"""

import time
from urllib.parse import urlparse

import requests

from etl.models import FetchedPage


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


def fetch(
    url: str,
    use_playwright: bool,
    origin: str,
    session: requests.Session | None = None,
    delay_seconds: float = 0,
) -> FetchedPage:
    """
    Fetch URL and return FetchedPage.
    If use_playwright is True, use Playwright to render JS; else plain HTTP.
    """
    if delay_seconds > 0:
        time.sleep(delay_seconds)

    if use_playwright:
        result = _fetch_playwright(url, origin)
        # If Playwright fails (no HTML), fall back to requests so pipeline can still run
        if not result.html and not result.status_code:
            result = _fetch_requests(url, origin, session)
        return result
    return _fetch_requests(url, origin, session)


def _fetch_requests(
    url: str,
    origin: str,
    session: requests.Session | None,
) -> FetchedPage:
    if session is None:
        session = requests.Session()
        session.headers["User-Agent"] = "NewsScraperETL/1.0"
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


def _fetch_playwright(url: str, origin: str) -> FetchedPage:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return FetchedPage(url=url, html="", status_code=0, origin=origin)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            # Allow JS to render: wait for network to settle or for content
            try:
                page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass
            # Wait for at least one link (common on listing pages) or fixed delay for SPAs
            try:
                page.wait_for_selector("a[href]", timeout=10000)
            except Exception:
                time.sleep(3)
            html = page.content()
            browser.close()
            return FetchedPage(
                url=url,
                html=html,
                status_code=200,
                origin=origin,
            )
    except Exception:
        return FetchedPage(url=url, html="", status_code=0, origin=origin)
