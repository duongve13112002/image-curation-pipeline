"""The `obj()` builder of the profile model (T-TAGS review P3): its meta parameters never shadow a profile key, and an
`Obj` refuses entries that could never act (a retired name that is also a live field, an optional name that is no field).

Platform note (Linux and Python 3.11): pure Python, no files."""

from __future__ import annotations

import pytest

from curation.profile.model import integer, obj
from curation.profile.spec import Bool, Obj


@pytest.mark.parametrize("name", ["optional", "retired", "fields", "doc", "sentinels", "nullable"])
def test_a_profile_key_may_carry_any_plain_name_including_the_old_meta_names(name: str) -> None:
    spec = obj(**{name: integer()})  # type: ignore[arg-type]  # mypy cannot know that no name here is a meta parameter
    assert list(spec.fields) == [name]
    assert spec.optional == frozenset() and spec.retired == {}
    assert list(spec.json()["properties"]) == [name]  # the schema shows the key (no hidden meta parameter)


def test_the_meta_parameters_still_mark_optional_and_retired_keys() -> None:
    spec = obj(_optional=("b",), _retired={"old": "decision 1: gone"}, a=integer(), b=Bool())
    assert spec.optional == frozenset({"b"}) and spec.retired == {"old": "decision 1: gone"}
    assert spec.json()["required"] == ["a"]


def test_a_retired_name_that_is_also_a_live_field_is_refused_at_construction() -> None:
    with pytest.raises(ValueError, match=r"retired keys \['a'\] are also live fields"):
        obj(_retired={"a": "why"}, a=integer())
    with pytest.raises(ValueError, match="also live fields"):
        Obj(fields={"a": integer()}, retired={"a": "why"})


def test_an_optional_name_that_is_no_field_is_refused_at_construction() -> None:
    with pytest.raises(ValueError, match=r"optional keys \['ghost'\] are not fields"):
        obj(_optional=("ghost",), a=integer())
