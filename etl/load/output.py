"""
Phase 4: Load — deduplicate by url and write articles to JSON or JSONL.
"""

import json
from pathlib import Path
from typing import Iterable

from etl.models import Article


def _article_to_dict(a: Article) -> dict:
    return {
        "title": a.title,
        "url": a.url,
        "published_at": a.published_at,
        "author": a.author,
        "body": a.body,
        "image": a.image,
        "source": a.source,
        "origin": a.origin,
    }


def dedupe_articles(articles: Iterable[Article]) -> list[Article]:
    """Deduplicate by url; first occurrence wins."""
    seen: set[str] = set()
    out: list[Article] = []
    for a in articles:
        if a.url in seen:
            continue
        seen.add(a.url)
        out.append(a)
    return out


def write_articles(
    articles: Iterable[Article],
    path: str | Path,
    output_format: str = "jsonl",
    dedupe: bool = True,
) -> int:
    """
    Write articles to file. output_format: "json" (array) or "jsonl" (one JSON object per line).
    Returns count of articles written.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    if dedupe:
        articles = dedupe_articles(articles)
    else:
        articles = list(articles)

    if output_format == "json":
        data = [_article_to_dict(a) for a in articles]
        with open(path, "w") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    else:
        with open(path, "w") as f:
            for a in articles:
                f.write(json.dumps(_article_to_dict(a), ensure_ascii=False) + "\n")

    return len(articles)
