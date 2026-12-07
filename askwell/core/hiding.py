"""A visitor's choice of what the AI may see on a configured schema: whole tables, or
single fields, switched off for one ask.

The shared registry is never changed. `reduce` builds a new one for each ask, and
nothing caches it: a cache keyed by a visitor's choice would grow with every choice.

Key and link columns cannot be hidden on their own. Code joins, groups and breaks ties
through them whether or not the model may name them, so a hidden key would still show in
the SQL; they go only with their table.
"""

from __future__ import annotations

from collections.abc import Sequence

from askwell.core.registry import Registry


class HiddenNameError(ValueError):
    pass


def locked_fields(registry: Registry) -> set[tuple[str, str]]:
    """The (table, field) pairs that switch off only with their table: primary keys and
    both ends of every link."""
    locked = {
        (slug, key) for slug, entity in registry.entities.items() for key in entity.primary_key
    }
    for rel in registry.relationships:
        locked.add((rel.from_entity, rel.from_field))
        locked.add((rel.to_entity, rel.to_field))
    return locked


def check(registry: Registry, names: Sequence[str]) -> None:
    """Raises HiddenNameError unless every name is a table, or a field that may be
    switched off, named once. A name can only add hiding: a field the registry already
    hides is refused rather than read as a request to show it."""
    seen: set[str] = set()
    locked = locked_fields(registry)
    for name in names:
        if name in seen:
            raise HiddenNameError(f"{name} is listed twice")
        seen.add(name)
        table, dot, field = name.partition(".")
        entity = registry.entities.get(table)
        if entity is None:
            raise HiddenNameError(f"there is no table {table}")
        if not dot:
            continue
        fdef = entity.fields.get(field)
        if fdef is None:
            raise HiddenNameError(f"there is no field {name}")
        if (table, field) in locked:
            raise HiddenNameError(f"{name} connects tables and goes only with its table")
        if fdef.hidden:
            raise HiddenNameError(f"{name} is already hidden")


def reduce(registry: Registry, names: Sequence[str]) -> Registry:
    """A new registry without the named tables and fields. A hidden field loses its
    values and aliases (a hidden field may not carry them), a table whose label is hidden
    loses its label, and a hidden table goes with every link that touches it. Names are
    assumed to have passed `check`."""
    tables = {name for name in names if "." not in name}
    data = registry.model_dump()
    for slug in tables:
        del data["entities"][slug]
    for name in names:
        table, dot, field = name.partition(".")
        if not dot or table in tables:
            continue
        entity = data["entities"][table]
        entity["fields"][field].update(
            hidden=True, categorical=False, allowed_values=[], value_aliases={}
        )
        if entity["label"] == field:
            entity["label"] = None
    data["relationships"] = [
        rel
        for rel in data["relationships"]
        if rel["from_entity"] not in tables and rel["to_entity"] not in tables
    ]
    return Registry.model_validate(data)
