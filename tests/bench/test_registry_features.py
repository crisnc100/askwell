"""Which switches change `registry init` is declared (REGISTRY_FEATURES), and the Spider
hash check depends on those alone. Each switch declared neutral must leave every
committed Spider registry byte-identical when turned off, and each declared registry
switch must change at least one, so a misdeclared switch fails here (s2)."""

from __future__ import annotations

import json
from functools import cache

import pytest

from askwell.bench import spider
from askwell.core.features import ALL, FEATURES, REGISTRY_FEATURES

DATABASES = sorted(json.loads(spider.HASHES.read_text(encoding="utf-8")))


@cache
def _generated(db_id: str, off: str = "") -> str:
    return spider.generate(db_id, ALL - {off})


@pytest.mark.parametrize("feature", sorted(FEATURES - REGISTRY_FEATURES))
def test_a_neutral_switch_never_changes_a_registry(feature: str) -> None:
    for db_id in DATABASES:
        assert _generated(db_id, feature) == _generated(db_id), (feature, db_id)


@pytest.mark.parametrize("feature", sorted(REGISTRY_FEATURES))
def test_a_registry_switch_changes_some_registry(feature: str) -> None:
    assert any(_generated(db_id, feature) != _generated(db_id) for db_id in DATABASES)


def test_the_hash_check_depends_on_the_registry_switches_only() -> None:
    assert spider.HASH_CHECK_FEATURES == REGISTRY_FEATURES
    for feature in FEATURES - REGISTRY_FEATURES:
        assert ALL - {feature} >= spider.HASH_CHECK_FEATURES
