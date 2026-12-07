"""Feature switches (v0.3): ASKWELL_FEATURES_OFF names the features to turn off; an
unknown name stops startup rather than silently leaving a feature on."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from askwell.config import Settings
from askwell.core.features import ALL, DEFAULT, DEFAULT_OFF, FEATURES, parse_off
from askwell.workspace.ask import _GENERAL, explain


def test_every_feature_is_on_by_default() -> None:
    assert {"agree", "second_pass"} == DEFAULT_OFF
    assert DEFAULT == ALL - DEFAULT_OFF
    assert Settings(_env_file=None).features == DEFAULT  # pyright: ignore[reportCallIssue]
    assert {
        "link_roles",
        "inferred_links",
        "numeric_text",
        "computed",
        "durations",
        "has",
        "vs_aggregate",
        "median",
        "two_step",
        "agree",
        "second_pass",
        "keep_zero",
        "metric_math",
        "computed3",
        "second_agree",
        "share",
        "rank_within",
        "grouped_stats",
        "per_group",
    } == FEATURES


def test_named_features_turn_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASKWELL_FEATURES_OFF", " link_roles , numeric_text,")
    assert Settings(_env_file=None).features == DEFAULT - {"link_roles", "numeric_text"}  # pyright: ignore[reportCallIssue]


def test_default_off_feature_turns_on_and_off_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASKWELL_FEATURES_ON", " agree ,")
    assert Settings(_env_file=None).features == DEFAULT | {"agree"}  # pyright: ignore[reportCallIssue]
    monkeypatch.setenv("ASKWELL_FEATURES_OFF", "agree")
    assert Settings(_env_file=None).features == DEFAULT  # pyright: ignore[reportCallIssue]


def test_an_unknown_feature_name_fails_at_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASKWELL_FEATURES_OFF", "link_role")
    with pytest.raises(ValidationError, match="unknown features"):
        Settings(_env_file=None)  # pyright: ignore[reportCallIssue]
    monkeypatch.delenv("ASKWELL_FEATURES_OFF")
    monkeypatch.setenv("ASKWELL_FEATURES_ON", "agre")
    with pytest.raises(ValidationError, match="unknown features"):
        Settings(_env_file=None)  # pyright: ignore[reportCallIssue]
    with pytest.raises(ValueError, match="link_role"):
        parse_off("link_role")


def test_unknown_link_has_plain_text() -> None:
    result = {
        "refusal": "the intent failed validation twice",
        "intent": {"intent_type": "row_list"},
        "validation": {
            "ok": False,
            "attempts": [{"issues": [{"code": "unknown_link", "message": "m"}]}],
        },
    }
    explanation = explain(result)
    assert explanation is not None
    assert explanation["message"] != _GENERAL[0]
    assert "unknown_link" not in explanation["message"] + explanation["suggestion"]


def test_the_deploy_ships_link_roles_off() -> None:
    # The link-role gate failed (ADR-008); the hosted app runs with the feature off.
    from pathlib import Path

    import yaml

    compose = Path(__file__).resolve().parents[2] / "compose.prod.yaml"
    env = yaml.safe_load(compose.read_text())["services"]["app"]["environment"]
    assert parse_off(env["ASKWELL_FEATURES_OFF"]) == {"link_roles"}
