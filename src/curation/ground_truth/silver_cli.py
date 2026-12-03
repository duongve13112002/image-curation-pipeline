"""`python -m curation.ground_truth silver --profile P --project-root R --run-id ID --scenario SID ...` (G step 3).

`--plan-only` prints what the run would ask (images, calls, the cap in force) and reads no image, builds no client and
calls nothing. Without it the run sends two requests per image through the S7 client to the backend the profile's
`vlm.roles.teacher` names (a cloud backend needs the PM's call authorization first: the cap `ground_truth.silver.max_images`
and the S7 ledger bound the calls). Exit code 0 on an accepted teacher, 2 on a refusal or a rejected teacher."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from curation.profile import ProfileError, load_profile
from curation.storage import Storage, StorageError, StorageSettings
from curation.storage.keys import validate_component

from .errors import GroundTruthError, SilverError, TeacherRejected
from .hooks import load_scenario
from .silver import Candidate, SilverSettings, Teacher, planned_calls, run_silver, select_candidates
from .silver_review import export_silver_review


def candidates_of(
    store: Storage, scenario_ids: Sequence[str], settings: SilverSettings
) -> tuple[list[Candidate], dict[str, int], dict[str, str]]:
    """(candidates, counts, crawl root by source id) of the finished scenarios named; a scenario with no crawl on disk
    (skipped, or `manifests` output) cannot be asked about and is refused by name."""
    labels: list[dict[str, Any]] = []
    roots: dict[str, str] = {}
    for sid in scenario_ids:
        scenario = load_scenario(store, sid)
        if scenario is None:
            raise SilverError(
                f"scenario {sid!r} is not built: run `python -m curation.ground_truth build` first"
            )
        if scenario.root is None:
            raise SilverError(
                f"scenario {sid!r} has no crawl copy to read images from (skipped or manifests output)"
            )
        labels.extend(scenario.labels)
        roots[sid] = scenario.root
    found, counts = select_candidates(labels, settings)
    return found, counts, roots


def image_reader(store: Storage, roots: dict[str, str]) -> Callable[[str, str], bytes]:
    def read(source_id: str, relative_path: str) -> bytes:
        return store.backend.read(f"{roots[source_id]}/{relative_path}")

    return read


def run_silver_command(
    profile: Path, project_root: Path, run_id: str, scenario_ids: Sequence[str], plan_only: bool
) -> int:
    from curation.review.settings import ReviewSettings
    from curation.vlm.client import VlmClient
    from curation.vlm.errors import VlmError
    from curation.vlm.settings import VlmSettings

    root = project_root.resolve()
    client: Any = None
    try:
        config = load_profile(profile, project_root=root)
        settings = SilverSettings.from_config(config)
        storage = StorageSettings.from_config(config)
        validate_component(run_id, what="run id")
        store = Storage.open_read_only(storage, root) if plan_only else Storage.open(storage, root, run_id)
    except (ProfileError, GroundTruthError, StorageError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    try:
        found, counts, roots = candidates_of(store, scenario_ids, settings)
        calls = planned_calls(len(found))
        cap = "no cap" if settings.max_images is None else f"capped at {settings.max_images} images"
        print(
            f"silver plan: {len(found)} images asked ({counts}), {calls} calls (two answer orders per image), {cap}, "
            f"{settings.chunk_images} images per resumable chunk"
        )
        if plan_only:
            return 0
        vlm = VlmSettings.from_config(config, root, ["teacher"])
        teacher = Teacher.from_vlm(vlm, "teacher")
        review = ReviewSettings.from_config(config)
        client = VlmClient(vlm, store)
        read = image_reader(store, roots)

        def export(rid: str, items: Sequence[Any]) -> list[str]:
            return export_silver_review(store, review, rid, items, read).written

        report = run_silver(
            store,
            client,
            teacher,
            settings,
            found,
            lambda c: read(c.source_id, c.relative_path),
            run_id,
            export,
            # the crawl copy of each scenario is a new directory per build attempt: a rebuilt scenario re-asks
            images_id=json.dumps(roots, sort_keys=True),
        )
    except TeacherRejected as exc:
        print(f"rejected: {exc}", file=sys.stderr)
        return 2
    except (ProfileError, GroundTruthError, StorageError, VlmError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    finally:
        if client is not None:
            client.close()
        if plan_only:
            store.close()
        else:
            store.close(run_id)
    print(
        f"silver run {report.run_id}: accepted, {report.labels} labels, {report.review_items} order disagreements "
        f"to review, {report.chunks} chunks ({report.resumed_chunks} resumed); {len(report.review_files)} review file(s)"
    )
    return 0
