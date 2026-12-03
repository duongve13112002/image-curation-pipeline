"""AUD1-04, AGENTS section 10 and R-013: folder fallback must split the configured separator."""

from pathlib import Path

import yaml

from curation.concepts.discover import FolderRules, SourceInput, discover


def test_fallback_folder_separator(tmp_path):
    folder = tmp_path / "cat+dog"
    folder.mkdir()
    (folder / "image.jpg").write_bytes(b"synthetic")

    # test double: filesystem view supplies the discovery caller's read/stat interface.
    class View:
        def stat(self, key):
            p = tmp_path / key
            return p.stat() if p.exists() else None

        def read(self, key):
            return (tmp_path / key).read_bytes()

    profile = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "configs/curation.example.yaml").read_text(encoding="utf-8")
    )
    profile["input"]["folder_mode"]["keyword_separator"] = "+"
    rules = FolderRules.from_values(profile)
    source = SourceInput("main", str(tmp_path), "folder", "auto")
    (concept,) = discover(View(), source, rules, {"cat+dog": 1}).concepts
    assert concept.keywords == ("cat", "dog")
