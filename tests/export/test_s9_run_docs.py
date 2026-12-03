"""F-017, R-002: S9 run documentation must reflect the actual decide command integration."""

from pathlib import Path

from curation.cli import compose


def test_s9_documentation_mentions_decide_entry() -> None:
    root = Path(__file__).resolve().parents[2]
    code = Path(compose.__file__).read_text(encoding="utf-8")
    assert 'chain.append(Step("S9 export", export_step, needs))' in code
    assert '"decide": _decide' in code
    doc = (root / "docs/stages/S9-export.md").read_text(encoding="utf-8")
    assert "no command-line entry yet" not in doc
