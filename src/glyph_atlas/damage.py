"""Loss of source ink, independent of the cut, its identity and its review state."""

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool


class Reconstruction(BaseModel):
    """A conjectural reading and a citation identifying the parallel passage."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reading: str = Field(min_length=1, max_length=64)
    witness: str = Field(min_length=1, max_length=256)
    locator: str = Field(min_length=1, max_length=128)


class SourceDamage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    cause: Literal["insect", "unknown"]
    unrecoverable: StrictBool
    attribution: str = Field(min_length=1, max_length=256)
    reconstruction: Reconstruction | None = None


def damage_fields(meta: dict[str, Any] | str | None) -> dict[str, Any]:
    """Expose only the typed annotation from Unit.meta or its Parquet JSON."""
    if not meta or "source_damage" not in meta:
        return {}
    if isinstance(meta, str):
        meta = json.loads(meta)
    if not isinstance(meta, dict) or "source_damage" not in meta:
        return {}
    damage = SourceDamage.model_validate(meta["source_damage"])
    return {"source_damage": damage.model_dump(exclude_none=True)}
