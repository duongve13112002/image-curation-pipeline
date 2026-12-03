"""F-002, R-031: never submit modified original bytes under the old committed content identity."""

import hashlib

from PIL import Image

from curation.aesthetic.settings import VlmRef
from curation.aesthetic.vlm import PromptFile, ScoreMap, VlmAssets
from curation.aesthetic.vlm_stage import Item, _requests


def test_changed_original_is_not_submitted_under_old_identity(tmp_path):
    path = tmp_path / "image.png"
    Image.new("RGB", (4, 4), "red").save(path)
    old_id = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    Image.new("RGB", (4, 4), "blue").save(path)
    ref = VlmRef("role", "prompt", "p", "scores", "s", {})
    assets = VlmAssets(
        PromptFile("p", ("A",), "prompt", "prompt", "p"),
        ScoreMap(("A",), "structured_answer", "confidence", (1.0,), "s"),
    )
    # test double: a local file reader replaces only the storage adapter; the request builder is real.
    requests = _requests(
        [Item(old_id, "s", path.name)],
        ref,
        assets,
        lambda source, relative: (tmp_path / relative).read_bytes(),
        "structured_answer",
        [],
    )
    try:
        request = next(requests)
    except (ValueError, OSError):
        return  # explicit refusal of a changed original
    assert "sha256:" + hashlib.sha256(request.image).hexdigest() == old_id
