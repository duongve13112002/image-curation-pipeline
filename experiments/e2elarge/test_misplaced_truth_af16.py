"""F-085 / R-007: misplaced images retain source-class truth, including ambiguous folders."""

from pathlib import Path

from experiments.e2elarge.extras import plan_extras, spec_from_mapping
from experiments.e2elarge.layout import humanize, load_names
from experiments.e2elarge.spec import spec_from_mapping as corpus_spec
from experiments.e2elarge.tiny_corpus import make_project, tiny_values


def test_misplaced_truth_comes_from_source(tmp_path: Path) -> None:
    make_project(tmp_path)
    base = corpus_spec(tiny_values(tmp_path, gold=False), tmp_path)
    values = {
        "base_spec": "unused.yaml",
        "output_root": "x",
        "seed": 7,
        "workers": 2,
        "source": {"name": "calx", "key_kind": "wrong_folder"},
        "folders": {"numbered": 1, "plain": 2, "translated": 2, "ambiguous": 1},
        "keyword_origin_shares": {"text_file": 0.5, "csv": 0.25, "folder_name": 0.25},
        "own_per_folder": 1,
        "misplaced_per_folder": 2,
        "dev_share": 0.5,
        "side": "calibration",
        "used_inputs": [],
    }
    xs = spec_from_mapping(values, tmp_path, base)
    outs = plan_extras(xs, load_names(base.names_file), {}).outs
    misplaced = [o for o in outs if o.off_topic]
    assert misplaced
    assert all(o.true_tags == (humanize(o.src.cls),) for o in misplaced)
