"""Run the production decode and GPU-pass stages in an isolated pilot store."""

from __future__ import annotations

import importlib
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from curation.cli import compose
from curation.cli import outcome as oc
from curation.decode import DecodeSettings
from curation.decode.shard import STAGE as DECODE
from curation.gpu_pass import GpuPassSettings
from curation.gpu_pass.plan import STAGE as GPU_PASS
from curation.profile import reads
from curation.profile.sentinels import Sentinel


def pilot_chain(config: Any, root: Path, run_id: str, runners: Any) -> Callable[[Any], list[compose.Step]]:
    """Validate pilot boundaries before storage opens, then use the real stage runners."""
    if config.values.get("status") != "ready":
        raise ValueError("pilot profile status must be ready")
    unresolved = [
        path
        for path, value in reads.iter_leaves(config.values)
        if isinstance(value, Sentinel) and reads.readers(path, config.values) & {"CORE", "S0", "S1", "S2"}
    ]
    if unresolved:
        raise ValueError("pilot profile contains unresolved sentinel keys: " + ", ".join(unresolved))
    decode = DecodeSettings.from_config(config)
    gpu = GpuPassSettings.from_config(config)
    data_root = (root / config.get("storage.data_root")).resolve()
    pilot_root = (root / "data" / "t021p").resolve()
    if (
        not pilot_root.is_relative_to(root)
        or not data_root.is_relative_to(pilot_root)
        or data_root == pilot_root
    ):
        raise ValueError("pilot storage.data_root must be a dedicated data/t021p child")
    if gpu.compute != "gpu" or gpu.schedule_mode != "eager" or gpu.download.enabled:
        raise ValueError("pilot requires GPU, eager schedule and disabled downloads")
    if {slot.slot for slot in gpu.slots} != {"main_embedding", "copy_descriptor"}:
        raise ValueError("pilot requires main embedding and copy descriptor slots only")
    if gpu.adopt_stale_config or decode.adopt_stale_config:
        raise ValueError("pilot refuses stale configuration adoption")
    if any(source.mode != "free_style" for source in decode.sources):
        raise ValueError("pilot sources must be free_style")
    settle = compose.s2_settle(gpu)  # the same S2 bound as `curate`, sampler exit included

    def steps(store: Any) -> list[compose.Step]:
        return [
            compose.Step(
                "S0/S1 decode", lambda: [oc.from_decode(runners.decode(store, decode))], stages=(DECODE,)
            ),
            compose.Step(
                "S2 gpu_pass",
                lambda: compose._gpu_pass_step(runners, store, gpu, run_id, None),
                ("S0/S1 decode",),
                (GPU_PASS,),
                reference_sources=gpu.source_ids,
                settle_s=settle,
            ),
        ]

    return steps


def main() -> None:
    """Use the production CLI supervisor, storage lifecycle and outcome handling."""
    cli = importlib.import_module("curation.cli.main")
    mode = "aigc-pilot"
    compose._CHAINS[mode] = pilot_chain
    compose.PROFILE_MODES[mode] = ()
    cli.__dict__["MODES"] = (*cli.__dict__["MODES"], mode)
    sys.argv.insert(1, mode)
    cli.entry()


if __name__ == "__main__":
    main()
