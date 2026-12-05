import sys
from pathlib import Path
from typing import Any, cast

import pytest

from curation.fit import probe
from curation.profile import load


def test_probe_resolves_linked_project_root_before_loading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "linked"
    try:
        if sys.platform == "win32":
            import _winapi

            cast(Any, _winapi).CreateJunction(str(real), str(link))
        else:
            link.symlink_to(real, target_is_directory=True)
    except OSError:
        pytest.skip("directory link creation unavailable")

    # TEST DOUBLE: emulate a cwd API preserving the junction spelling.
    monkeypatch.setattr(Path, "cwd", lambda: link)

    def inspect_profile(*args: object, **kwargs: object) -> None:
        assert kwargs["project_root"] == real.resolve()
        raise LookupError("root checked")

    monkeypatch.setattr(load, "load_profile", inspect_profile)
    with pytest.raises(LookupError, match="root checked"):
        probe.main(["--profile", "x", "--labels", "x", "--run-id", "r", "--write-artifact"])
