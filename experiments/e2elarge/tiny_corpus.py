"""TEST-ONLY helpers: a tiny synthetic project (public sets, a defect pool, a gold tree) and a spec for it.

Everything here is a labelled test value (48-pixel noise images, a handful of classes); no real data is read.
"""

from __future__ import annotations

import copy
import random
import sys
from pathlib import Path
from typing import Any

import yaml
from PIL import Image

EXAMPLE = Path(__file__).with_name("corpus.example.yaml")
_GT_TESTS = Path(__file__).resolve().parents[2] / "tests" / "ground_truth"
if str(_GT_TESTS) not in sys.path:
    sys.path.insert(0, str(_GT_TESTS))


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
