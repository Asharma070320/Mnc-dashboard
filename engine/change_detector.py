"""Compares a stored job with a freshly scraped one and describes what changed.

Each changed field becomes a `FieldChange`:
* `updated`: the source changed a value it had published. This is a real modification and
  bumps `last_modified_at`.
* `filled`: a value we didn't have arrived (e.g. details downloaded after a listing-only run).
  The posting itself did not change.

Listing-only data (`detail_complete=False`) never erases stored values.

Changes are grouped into kinds that matter to users: description, location, experience,
title, deadline, other.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from engine.job_normalizer import TRACKED_FIELDS, NormalizedJob

CHANGE_KIND = {
    "description_text": "description",
    "location_raw": "location",
    "city": "location",
    "state": "location",
    "country": "location",
    "is_remote": "location",
    "min_experience_years": "experience",
    "max_experience_years": "experience",
    "title": "title",
    "application_deadline": "deadline",
}
CHANGE_KINDS = ("description", "location", "experience", "title", "deadline", "other")


def kind_of(field: str) -> str:
    return CHANGE_KIND.get(field, "other")


@dataclass(frozen=True)
class FieldChange:
    field: str
    old: Any
    new: Any
    change_type: str  # "updated" | "filled"

    @property
    def kind(self) -> str:
        return kind_of(self.field)


def _same(old: Any, new: Any) -> bool:
    if isinstance(old, float) or isinstance(new, float):
        try:
            return old is not None and new is not None and abs(float(old) - float(new)) < 1e-9
        except (TypeError, ValueError):
            return False
    return old == new


def detect_changes(stored: Mapping[str, Any], incoming: NormalizedJob) -> list[FieldChange]:
    """`stored` maps tracked field names to the stored values."""
    changes: list[FieldChange] = []
    for name in TRACKED_FIELDS:
        old, new = stored.get(name), getattr(incoming, name)
        if old == new or _same(old, new):
            continue
        if new is None and not incoming.detail_complete:
            continue  # listing-only data must not erase details we already have
        changes.append(FieldChange(name, old, new, "filled" if old is None else "updated"))
    return changes


def summarize(changes: list[FieldChange]) -> list[str]:
    """Distinct kinds of real (updated) changes, in a stable order."""
    kinds = {c.kind for c in changes if c.change_type == "updated"}
    return [k for k in CHANGE_KINDS if k in kinds]
