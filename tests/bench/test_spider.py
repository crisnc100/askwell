"""Spider registry hash checks run whenever registry-generation features are all on."""

from __future__ import annotations

from pathlib import Path

import pytest

from askwell.bench import spider
from askwell.core.features import ALL, DEFAULT, FEATURES, REGISTRY_FEATURES, Features


def _patch_spider(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    generated: str,
    committed: dict[str, str],
) -> None:
    monkeypatch.setattr(spider, "REGISTRY_DIR", tmp_path / "registries")
    monkeypatch.setattr(spider, "generate", lambda _db_id, _features=ALL: generated)
    monkeypatch.setattr(spider, "committed_hashes", lambda: committed)


def test_registry_features_are_in_default_and_all() -> None:
    assert REGISTRY_FEATURES <= DEFAULT
    assert REGISTRY_FEATURES <= FEATURES


@pytest.mark.parametrize(
    "features",
    [
        DEFAULT,
        ALL,
        DEFAULT - {"link_roles"},
        DEFAULT - {"median", "two_step"},
    ],
    ids=["default_agree_off", "all_agree_on", "link_roles_off", "query_features_off"],
)
def test_schema_for_checks_committed_hash_when_registry_features_are_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, features: Features
) -> None:
    body = "schema_version: 1\ndraft: true\nentities: {}\n"
    expected = spider.sha256(body)
    _patch_spider(monkeypatch, tmp_path, generated=body, committed={"car_1": expected})

    schema, digest = spider.schema_for("car_1", features=features)
    assert digest == expected
    assert schema.id == "spider_car_1"
    assert schema.registry_path.read_text(encoding="utf-8") == body

    # Drift is caught whenever all registry-generation features are on, regardless of `agree`.
    _patch_spider(
        monkeypatch, tmp_path, generated=body + "# drift\n", committed={"car_1": expected}
    )
    with pytest.raises(spider.RegistryDriftError, match="regenerated registry"):
        spider.schema_for("car_1", features=features)

    # A database missing from spider_registries.json also fails the check.
    _patch_spider(monkeypatch, tmp_path, generated=body, committed={})
    with pytest.raises(spider.RegistryDriftError, match="no committed registry hash"):
        spider.schema_for("car_1", features=features)


@pytest.mark.parametrize("off", sorted(REGISTRY_FEATURES))
def test_schema_for_skips_hash_check_when_a_registry_feature_is_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, off: str
) -> None:
    body = "schema_version: 1\ndraft: true\nentities: {}\n"
    _patch_spider(
        monkeypatch,
        tmp_path,
        generated=body,
        committed={"car_1": "0" * 64},  # pragma: allowlist secret
    )

    _, digest = spider.schema_for("car_1", features=ALL - {off})
    assert digest == spider.sha256(body)


def test_schema_for_respects_check_false(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    body = "schema_version: 1\ndraft: true\nentities: {}\n"
    _patch_spider(
        monkeypatch,
        tmp_path,
        generated=body,
        committed={"car_1": "0" * 64},  # pragma: allowlist secret
    )

    _, digest = spider.schema_for("car_1", check=False, features=DEFAULT)
    assert digest == spider.sha256(body)
