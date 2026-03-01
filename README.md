# News Scraper ETL

Spec-driven ETL pipeline for scraping news from user-provided websites.  
Discovery (robots + sitemaps) → filter news URLs → fetch (HTTP/Playwright) → extract (Trafilatura) → dedupe and write.

## Spec

See **[spec/SPEC.md](spec/SPEC.md)** for pipeline phases, config schema, data models, and module boundaries.

## Layout

```
webscraping/
├── spec/SPEC.md           # Specification
├── config/
│   └── sources.example.yaml
├── etl/
│   ├── extract/           # Phase 1 discovery, Phase 3a fetch
│   ├── transform/        # Phase 2 filter, Phase 3b listing + article extract
│   ├── load/              # Phase 4 output
│   ├── models.py
│   ├── config_loader.py
│   └── pipeline.py
├── main.py
└── requirements.txt
```

## Setup

```bash
cd webscraping
python -m venv .venv
source .venv/bin/activate   # or .venv\Scripts\activate on Windows
pip install -r requirements.txt
# For JS-rendered sites (e.g. StockEdge): install Playwright and browsers
python -m playwright install chromium
# On Linux, install browser deps if Chromium fails to launch:
python -m playwright install-deps chromium
```

**Simplest: pass URL(s).** The code chooses parameters (news paths, Playwright, etc.). No config file needed.

### Real-world example: StockEdge daily news

```bash
export PYTHONPATH=.
python main.py "https://web.stockedge.com/daily-updates?section=news" --output output/stockedge_news.jsonl --verify-phases
```

- Requires **network access** to `web.stockedge.com` and **Playwright** (Chromium) for this JS-rendered page.
- `--verify-phases` prints Phase 1–4 counts so you can confirm discovery, filter, fetch, and write.
- If Playwright is unavailable or the connection is blocked, the fetcher falls back to plain HTTP (may get no content on SPAs).

**Optional:** use `--config` with a YAML file for full control (see `config/sources.example.yaml`).

## Run

```bash
# From project root (so etl is importable)
export PYTHONPATH=.

# Pass one or more URLs — parameters are decided by the code
python main.py https://stockedge.com
python main.py https://stockedge.com https://web.stockedge.com --output output/articles.jsonl

# Optional: use a config file for advanced control
python main.py --config /path/to/sources.yaml --output output/articles.jsonl
python main.py --config config/sources.yaml --sources stockedge --output output/stockedge.jsonl
```

## Phases (summary)

1. **Extract (discovery)**: robots.txt → sitemaps → all page URLs per origin.
2. **Transform (filter)**: Keep URLs matching news path keywords; split listing vs article.
3. **Extract (fetch)** + **Transform (extract)**: Fetch HTML (requests or Playwright); parse listing for links + pagination; extract article with Trafilatura.
4. **Load**: Dedupe by URL; write JSON or JSONL.
