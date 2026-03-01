# News Scraper ETL — Specification

## 1. Overview

ETL pipeline for scraping news from user-provided websites:

- **Extract**: Discover URLs via robots.txt and sitemaps; fetch HTML for news pages (HTTP or Playwright).
- **Transform**: Filter to news URLs; parse listing pages for article links; extract article content (Trafilatura); normalize to canonical schema.
- **Load**: Deduplicate and write output (JSON/JSONL or stream).

Pipeline is **spec-driven**: config and data shapes are defined here; code implements to this spec.

---

## 2. Pipeline Phases

| Phase | ETL Stage | Description | Input | Output |
|-------|-----------|-------------|--------|--------|
| 1 | Extract | Discovery: robots.txt → sitemap(s) → recursive sitemap crawl | Root URL(s) | All sitemap URLs + all page URLs per origin |
| 2 | Transform | Filter collected URLs to “news” (path keywords / config) | Page URLs + config | News listing URLs + news article URLs (and optional RSS) |
| 3a | Extract | Fetch HTML for news URLs (requests or Playwright) | News URLs | Raw HTML per URL |
| 3b | Transform | Parse listing pages (links + pagination); extract article (Trafilatura) | HTML | Article links from listings; normalized article records |
| 4 | Load | Deduplicate, normalize, write | Article records | JSON/JSONL/stream |

---

## 3. Configuration Schema

**Input**: User can pass **URL(s) only**; the code then chooses all parameters (news path keywords, use_playwright, max_listing_pages, delay). Optionally user can pass a config file via `--config` for full control. Single source = one or more root URLs sharing the same origin(s).

```yaml
# Global defaults (optional)
defaults:
  use_playwright: false
  request_delay_seconds: 1.0
  max_listing_pages: 50
  news_path_keywords:
    - news
    - media
    - blog
    - articles
    - updates
    - daily-updates
    - whats-new
    - press
    - releases

sources:
  - name: stockedge
    root_urls:
      - https://stockedge.com
      - https://web.stockedge.com
    use_playwright: true
    news_path_keywords:
      - news
      - media
      - blog
      - daily-updates
      - whats-new
    max_listing_pages: 23
```

**Schema (logical)**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `sources` | list | yes | List of source configs |
| `sources[].name` | string | yes | Identifier for the source |
| `sources[].root_urls` | list[string] | yes | Root URL(s); each will be used for robots/sitemap discovery |
| `sources[].use_playwright` | bool | no | Use browser for fetch (default from defaults) |
| `sources[].news_path_keywords` | list[string] | no | Path segments that mark “news” (default from defaults) |
| `sources[].max_listing_pages` | int | no | Max pagination depth per listing (default from defaults) |
| `defaults.request_delay_seconds` | float | no | Delay between requests |
| `defaults.max_listing_pages` | int | no | Default max listing pages |

---

## 4. Data Schemas

### 4.1 Discovery (Phase 1)

- **Input**: `root_url: str` (or list of roots per source).
- **Output**: `DiscoveryResult` per origin.

```yaml
DiscoveryResult:
  origin: string          # e.g. "https://stockedge.com"
  sitemap_urls: [string]  # All sitemap document URLs seen
  page_urls: [string]     # All <loc> URLs from leaf sitemaps
  rss_urls: [string]      # Optional, from link rel="alternate"
```

### 4.2 News URL set (Phase 2)

- **Input**: `DiscoveryResult` + config (news_path_keywords).
- **Output**: `NewsURLSet`

```yaml
NewsURLSet:
  origin: string
  listing_urls: [string]   # URLs that are listing pages (paginated lists)
  article_urls: [string]   # URLs that look like article pages (or from RSS)
  rss_urls: [string]
```

Listing vs article can be heuristic: e.g. path contains “media” or “blog” with pagination → listing; else article. Or from RSS: item URLs = article_urls.

### 4.3 Raw fetch (Phase 3a)

- **Input**: URL + use_playwright flag.
- **Output**: `FetchedPage`

```yaml
FetchedPage:
  url: string
  html: string
  status_code: int
  origin: string
```

### 4.4 Extracted article (Phase 3b + 4)

Canonical schema for every article (Trafilatura + fallbacks):

```yaml
Article:
  title: string
  url: string
  published_at: string | null   # ISO 8601 or null
  author: string | null
  body: string
  image: string | null          # Main image URL
  source: string                # Source name (from config)
  origin: string                # e.g. "https://stockedge.com"
```

### 4.5 Load output (Phase 4)

- **Input**: Stream or list of `Article`.
- **Output**: Deduplicated by `url`; then write to:
  - JSON array file, or
  - JSONL file (one Article per line), or
  - Stdout / stream.

---

## 5. Module Boundaries

| Module | Phase | Responsibility |
|--------|-------|----------------|
| `etl.extract.discovery` | 1 | Fetch robots.txt; parse sitemap index/urlset; recurse; return DiscoveryResult |
| `etl.transform.news_filter` | 2 | From DiscoveryResult + config → NewsURLSet |
| `etl.extract.fetcher` | 3a | Fetch URL → HTML (requests or Playwright); return FetchedPage |
| `etl.transform.listing_parser` | 3b | Parse listing HTML → list of article URLs + next page URL |
| `etl.transform.article_extract` | 3b | HTML → Article (Trafilatura) |
| `etl.load.output` | 4 | Dedupe by url; write JSON/JSONL |
| `etl.pipeline` | all | Orchestrate phases; apply config; error handling |

---

## 6. File Layout

```
webscraping/
├── spec/
│   └── SPEC.md
├── config/
│   └── sources.example.yaml
├── etl/
│   ├── __init__.py
│   ├── extract/
│   │   ├── __init__.py
│   │   ├── discovery.py
│   │   └── fetcher.py
│   ├── transform/
│   │   ├── __init__.py
│   │   ├── news_filter.py
│   │   ├── listing_parser.py
│   │   └── article_extract.py
│   ├── load/
│   │   ├── __init__.py
│   │   └── output.py
│   ├── models.py
│   └── pipeline.py
├── requirements.txt
├── main.py
└── README.md
```

---

## 7. Interfaces (Python)

- **Discovery**: `discover(root_url: str) -> DiscoveryResult` (per root); caller can merge by origin.
- **News filter**: `filter_news(discovery: DiscoveryResult, config: SourceConfig) -> NewsURLSet`.
- **Fetcher**: `fetch(url: str, use_playwright: bool, origin: str) -> FetchedPage`.
- **Listing parser**: `parse_listing(html: str, page_url: str) -> ListingResult` where `ListingResult = { "article_urls": [...], "next_page_url": str | None }`.
- **Article extract**: `extract_article(html: str, url: str, source_name: str, origin: str) -> Article | None`.
- **Load**: `write_articles(articles: Iterable[Article], path: str, format: "json" | "jsonl")`; dedupe inside by url.
- **Pipeline**: `run(config_path, output_path, ...)` (from file) or `run_with_sources(sources: list[SourceConfig], output_path, ...)`. When user passes only URL(s), `config_from_urls(urls)` builds `SourceConfig` with parameters chosen by the code.

---

## 8. Dependencies

- requests
- beautifulsoup4
- trafilatura
- playwright (optional)
- pyyaml
- pydantic (for models/schema validation)

---

## 9. Execution Order (Phase-wise Implementation)

1. **Phase 1**: `models.py` (data classes) → `extract/discovery.py`.
2. **Phase 2**: Config load + `transform/news_filter.py`.
3. **Phase 3**: `extract/fetcher.py` → `transform/listing_parser.py` → `transform/article_extract.py`.
4. **Phase 4**: `load/output.py` → `pipeline.py` → `main.py`.
