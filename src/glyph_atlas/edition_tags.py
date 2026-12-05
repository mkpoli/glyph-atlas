"""Edition labels supported by the source registry, shared with the site and Roadmap."""

import json
from pathlib import Path

TAGS = json.loads((Path(__file__).resolve().parents[2] / "data/vocab/edition-tags.json").read_text())


def book_edition_tags(book_id: str) -> list[str]:
    return [key for key, tag in TAGS.items()
            if book_id.partition(":")[0] in tag["sources"]]


def edition_search_terms(book_id: str) -> list[str]:
    return [alias for key in book_edition_tags(book_id) for alias in TAGS[key]["aliases"]]
