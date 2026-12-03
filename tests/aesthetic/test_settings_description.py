"""F-092, decision 379: the aesthetic settings description must reflect implemented VLM support."""

from curation.aesthetic import settings


def test_vlm_source_is_not_documented_as_unimplemented():
    assert "not built yet" not in settings.__doc__
