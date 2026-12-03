"""F-047, R-001 and R-031: adopted decode must not retain a stale below-minimum-size feature."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "stages"))
import stage_helpers as h
from curation.storage.adopt import AdoptRefused


def test_adoption_after_minimum_size_change(tmp_path: Path) -> None:
    root = tmp_path / "p"
    inp = root / "input"
    inp.mkdir(parents=True)
    h.write_tree(inp, {"cat/image.png": h.png(2, size=(30, 30))})
    store = h.open_store(root)
    vals = h.profile_values(root, inp)
    old = h.settings_of(h.override(vals, "integrity.min_side_px", 40))
    # test double: InlinePool only replaces worker scheduling; it calls the real decode worker.
    first = h.run_inline(store, old)
    assert h.read_all(store, first)[1][0]["below_min_side"] is True
    new_vals = h.override(vals, "integrity.min_side_px", 20)
    new_vals = h.override(new_vals, "runtime.adopt_stale_config", ["decode"])
    try:
        second = h.run_inline(store, h.settings_of(new_vals))
    except AdoptRefused:
        return
    assert h.read_all(store, second)[1][0]["below_min_side"] is False
