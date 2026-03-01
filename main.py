"""
Entry point: run ETL pipeline. Pass URL(s) and the code chooses parameters.
Usage:
  python main.py https://example.com [https://web.example.com ...] [--output OUTPUT]
  python main.py --config /path/to/sources.yaml [--output OUTPUT]  # optional advanced config
"""

import argparse
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="News scraper ETL. Pass URL(s) and the code decides parameters; or use --config for advanced control.",
    )
    parser.add_argument(
        "urls",
        nargs="*",
        metavar="URL",
        help="One or more root URLs to scrape (e.g. https://stockedge.com). Parameters are chosen automatically.",
    )
    parser.add_argument(
        "--config",
        metavar="PATH",
        help="Optional: path to sources YAML for full control. If set, URLs are ignored.",
    )
    parser.add_argument(
        "--output",
        default="output/articles.jsonl",
        help="Output file path (default: output/articles.jsonl)",
    )
    parser.add_argument(
        "--format",
        choices=["json", "jsonl"],
        default="jsonl",
        help="Output format (default: jsonl)",
    )
    parser.add_argument(
        "--sources",
        type=str,
        default=None,
        help="Comma-separated source names to run when using --config (default: all)",
    )
    parser.add_argument(
        "--verify-phases",
        action="store_true",
        help="Print Phase 1–4 counts and samples to verify each phase.",
    )
    args = parser.parse_args()

    sources_filter = [s.strip() for s in args.sources.split(",")] if args.sources else None
    verify_phases = getattr(args, "verify_phases", False)

    if args.config:
        config_path = Path(args.config)
        if not config_path.exists():
            print(f"Error: config file not found: {config_path}", file=sys.stderr)
            sys.exit(1)
        from etl.pipeline import run
        articles = run(
            config_path=config_path,
            output_path=args.output,
            output_format=args.format,
            sources_filter=sources_filter,
            verify_phases=verify_phases,
        )
    elif args.urls:
        from etl.config_loader import config_from_urls
        from etl.pipeline import run_with_sources
        sources = config_from_urls(list(args.urls))
        articles = run_with_sources(
            sources,
            output_path=args.output,
            output_format=args.format,
            sources_filter=sources_filter,
            verify_phases=verify_phases,
        )
    else:
        print("Provide at least one URL or --config.", file=sys.stderr)
        print("Example: python main.py https://stockedge.com", file=sys.stderr)
        sys.exit(1)

    print(f"Wrote {len(articles)} articles to {args.output}")


if __name__ == "__main__":
    main()
