"""The source registry: one YAML file per upstream in data/sources/."""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path

import yaml

from .schema import Rights, Source

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ROOT / "data" / "sources"


def load(folder: Path = SOURCES) -> list[Source]:
    found = []
    for path in sorted(folder.glob("*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        found.append(Source.model_validate({k: raw[k] for k in Source.model_fields if k in raw}))
    return found


def copy_image_rights(copy: dict) -> Rights:
    """Read a copy's image licence and any separate terms stated by the holder."""
    return Rights(
        licence=copy["licence"],
        holder_terms=copy.get("holder_terms"),
        holder=copy["holder"],
        attribution=copy["attribution"],
        evidence=copy.get("licence_evidence", copy["repository"]),
    )


def unhosted_documents(folder: Path = SOURCES) -> frozenset[str]:
    """The document ids explicitly opted out of hosted whole-page photographs (`unhosted_pages`)."""
    return frozenset(document for source in load(folder) for document in source.unhosted_pages)


def unhosted_sources(folder: Path = SOURCES) -> frozenset[str]:
    """The source ids whose documents are all opted out of hosted whole-page photographs (`host_pages: false`),
    and those that link their holder's page images instead (`link_pages: true`)."""
    return frozenset(source.id for source in load(folder) if not source.host_pages or source.link_pages)


def linked_sources(folder: Path = SOURCES) -> frozenset[str]:
    """The source ids whose crops take their holder's whole-page image as context (`link_pages: true`)."""
    return frozenset(source.id for source in load(folder) if source.link_pages)


def is_linked_page_context(record: dict, linked: Collection[str] | None = None) -> bool:
    """Whether a crop record's context is its holder's whole-page image, linked at an HTTPS URL
    (`link_pages`): the record is of a linking source, its basis `page_photo`, its box the whole page."""
    url, box = record.get("context_image"), record.get("context_box") or {}
    document = ((record.get("source") or {}).get("document_id") or "").split(":", 1)[0]
    sources = linked_sources() if linked is None else linked
    return (document in sources and record.get("context_basis") == "page_photo"
            and isinstance(url, str) and url.startswith("https://")
            and box.get("x") == 0 and box.get("y") == 0 and (box.get("w") or 0) > 0 and (box.get("h") or 0) > 0)


def is_page_hosting_opted_out(
    document_id: str,
    *,
    unhosted: Collection[str] | None = None,
    unhosted_source_ids: Collection[str] | None = None,
    folder: Path = SOURCES,
) -> bool:
    """Whether `document_id` has opted out of hosted whole-page photographs."""
    docs = unhosted_documents(folder) if unhosted is None else unhosted
    if document_id in docs:
        return True
    sources = unhosted_sources(folder) if unhosted_source_ids is None else unhosted_source_ids
    prefix = document_id.split(":", 1)[0]
    return prefix in sources
