"""PF-017: the eager flags phase loads its inputs once."""

from pathlib import Path

from curation.flags import run_flags


def test_flags_loads_input_once(tmp_path, monkeypatch):
    for name in ("stages", "gpu_pass", "flags"):
        monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / name))
    from s5_helpers import S5Image, S5Memory, s5_inputs, s5_settings, s5_store

    source = S5Memory(s5_inputs([S5Image("one")], clusters={"one": "one"}))
    store = s5_store(tmp_path)
    try:
        result = run_flags(store, s5_settings(tmp_path), provider=source)
        assert result.status == "done"
        assert source.loads == 1
    finally:
        store.close()
