from __future__ import annotations

import json

import pytest

from beehaiive.configfiles.policy import (
    POLICY_KEY,
    POLICY_VALUE,
    registry_policy,
    settings_from,
)


def test_the_policy_value_is_read_from_the_user_policy_key() -> None:
    asked: list[tuple[str, str]] = []

    def read(key: str, name: str) -> object:
        asked.append((key, name))
        return json.dumps({"hooks": {"Stop": []}})

    assert registry_policy(read) == {"hooks": {"Stop": []}}
    assert asked == [(POLICY_KEY, POLICY_VALUE)]


@pytest.mark.parametrize(
    "value", [None, 5, b"{}", "", "not json", "[1, 2]", "null", '"text"']
)
def test_a_policy_that_is_not_a_json_object_reads_as_none(value: object) -> None:
    assert settings_from(value) == {}
