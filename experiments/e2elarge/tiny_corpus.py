"""TEST-ONLY helpers: a tiny synthetic project (public sets, a defect pool, a gold tree) and a spec for it.

Everything here is a labelled test value (48-pixel noise images, a handful of classes); no real data is read.
"""

from __future__ import annotations

import copy
import random
import shutil
import sys
from pathlib import Path
from typing import Any

import yaml
from PIL import Image

EXAMPLE = Path(__file__).with_name("corpus.example.yaml")
REPO = Path(__file__).resolve().parents[2]
_GT_TESTS = REPO / "tests" / "ground_truth"
if str(_GT_TESTS) not in sys.path:
    sys.path.insert(0, str(_GT_TESTS))
if str(REPO / "tests") not in sys.path:
    sys.path.insert(0, str(REPO / "tests"))
from scratch_dirs import make_scratch_dir  # noqa: E402  (T-N209: a directory its parent's ACL covers, not `mkdtemp`'s)

# One short project-local base for every fixture that builds a corpus. A key store path is about 173 characters
# below the project root (`o/key/calibration/shards/<32 hex>/ground_truth/<32 hex>/<name>.parquet` plus the
# temporary suffix), and the Windows limit is 259, so the root may hold about 86: pytest's own base on the CI
# runner (`<checkout>/.tmp/ci/<tree>/popen-gwN/<name>`) is 93 and overflowed (run 44593822473).
SHORT_BASE = REPO / ".tmp" / "e2e"
SHORT_ROOTS: list[Path] = []


def short_project_root() -> Path:
    """A fresh, empty project root `<repo>/.tmp/e2e/<8 characters>`; removed at the end of the session (conftest)."""
    root = make_scratch_dir(SHORT_BASE, project_root=REPO, name_chars=8)
    SHORT_ROOTS.append(root)
    return root


def remove_short_roots(roots: list[Path] | None = None) -> None:
    """Delete `roots` (default: every root this process made; never a folder found by name) and the base when empty."""
    for root in list(SHORT_ROOTS if roots is None else roots):
        shutil.rmtree(root, ignore_errors=True)
        if root in SHORT_ROOTS:
            SHORT_ROOTS.remove(root)
    try:
        SHORT_BASE.rmdir()  # only when empty: another worker may still hold a root
    except OSError:
        pass


def noise_image(path: Path, seed: str, size: int = 48) -> None:
    rnd = random.Random(seed)
    im = Image.new("RGB", (size, size))
    im.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(size * size)])
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, format="JPEG", quality=90)


def make_project(root: Path, classes: int = 12, per_class: int = 10) -> dict[str, str]:
    """`root/data/datasets/{seta,setb}/gold/<class>/`, a pool, and a gold tree; returns the translated/ambiguous names."""
    from gt_helpers import make_gold

    for ds in ("seta", "setb"):
        for c in range(classes):
            for i in range(per_class):
                noise_image(
                    root / "data/datasets" / ds / "gold" / f"{c + 1:03d}.cls{c}" / f"{i}.jpg", f"{ds}{c}{i}"
                )
    for i in range(12):
        noise_image(root / "data/datasets/pool/images" / f"p{i}.jpg", f"pool{i}", size=96)
    make_gold(root)
    return {}


def names_file(path: Path) -> None:
    data = {
        "translated": {
            "seta/001.cls0": {"language": "vi", "name": "chó"},
            "seta/002.cls1": {"language": "ja", "name": "犬"},
            "setb/001.cls0": {"language": "ru", "name": "собака"},
        },
        "ambiguous": {
            "seta/003.cls2": {"folder": "bat", "keywords": ["bat", "animal"]},
            "setb/002.cls1": {"folder": "turtle", "keywords": ["turtle"]},
            "seta/010.cls9": {
                "folder": "ghost",
                "keywords": ["ghost"],
            },  # class absent on purpose? present: reported
        },
    }
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


def tiny_values(root: Path, *, workers: int = 2, gold: bool = True) -> dict[str, Any]:
    values: dict[str, Any] = copy.deepcopy(yaml.safe_load(EXAMPLE.read_text(encoding="utf-8")))
    names_file(root / "names.yaml")
    values["project_root"] = str(root)
    values["output_root"] = (
        "o"  # short on purpose: key-table paths must stay under the Windows 259-character limit
    )
    values["parallel"] = {"workers": workers, "shard_size": 40}
    values["runtime"]["teardown_timeout_s"] = 5
    values["storage"]["map_timeout_s"] = 30
    values["storage"]["claim_lease_s"] = 3600
    values["public_sets"] = [
        {
            "name": "seta",
            "root": "data/datasets/seta/gold",
            "seen_by_earlier_fits": True,
            "max_classes": 12,
            "take_per_class": 5,
            "extensions": [".jpg"],
        },
        {
            "name": "setb",
            "root": "data/datasets/setb/gold",
            "seen_by_earlier_fits": False,
            "max_classes": 12,
            "take_per_class": 5,
            "extensions": [".jpg"],
        },
    ]
    values["defect_pools"] = [
        {
            "name": "pool",
            "root": "data/datasets/pool/images",
            "extensions": [".jpg"],
            "take": 10,
            "defect": "watermark",
            "max_side_px": 64,
        }
    ]
    values["gold_copy"]["enabled"] = gold
    values["gold_copy"]["ground_truth"]["gold_source"]["root"] = "gold"
    values["layout"]["folder_source"]["folders"] = {
        "numbered": 2,
        "plain": 2,
        "translated": 2,
        "ambiguous": 2,
    }
    values["layout"]["free_style_source"] = {"name": "mixed-crawl", "images": 20, "subfolders": 3}
    values["layout"]["root_source"] = {"name": "root-files", "images": 8}
    values["layout"]["names_file"] = str(root / "names.yaml")
    values["defects"]["shares"] = {k: 0.06 for k in values["defects"]["shares"]}
    for soft in (
        "blur",
        "watermark",
        "caption",
    ):  # make the soft edits frequent enough to be present in a tiny corpus
        values["augment"]["ops"][soft]["weight"] = 40
    values["near_duplicates"]["share"] = 0.2
    values["off_topic"] = {"share_per_folder": 0.2, "pool_share": 0.5}
    return values
