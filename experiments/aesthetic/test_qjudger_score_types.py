"""F-090: R-004 rejects boolean and noninteger checklist codes instead of scoring them."""

import pytest

from experiments.aesthetic.qjudger import QJudgerSettings, reduce_checklist


@pytest.mark.parametrize("bad", [True, False, 1.9, 2.9])
def test_invalid_codes_are_not_scored(bad: object) -> None:
    settings = QJudgerSettings("fixed", "image", 0, 50, 100)
    assert reduce_checklist({"Composition": {"score": bad}}, settings) is None
