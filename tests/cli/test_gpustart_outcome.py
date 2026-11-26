"""T-GPUSTART QA feedback (decisions 517, 520, 521): the `worker lifecycle durations (s)` evidence line is printed for
S3 as well as S2, from one formatting helper. Found by the dev-GPU smoke `gpustart-m01`: the S3 outcome showed no
line, so its samples were lost. The reports are the real `PassReport` / `ConceptsReport` dataclasses with
hand-filled durations (no stage runs)."""

from __future__ import annotations

from curation.cli import outcome as oc
from curation.concepts.run import ConceptsReport, SourceReport
from curation.gpu_pass.run import PassReport

KEYS = ("start_s", "ready_s", "graceful_exit_s", "reap_s", "vram_return_s")
LINE = (
    "worker lifecycle durations (s): graceful_exit_s 1.968; ready_s 1.500 2.000; reap_s 0.000; start_s 0.250; "
    "vram_return_s 0.062"
)


def _pass(stage: str) -> PassReport:
    report = PassReport(stage)
    for key, value in zip(KEYS, (0.25, 1.5, 1.968, 0.0, 0.062), strict=True):
        report.add_duration(key, value)
    report.add_duration("ready_s", 2.0)  # a second worker's sample: every sample is printed, in order
    return report


def test_the_s3_outcome_prints_every_duration_sample_of_its_pass() -> None:
    report = ConceptsReport(
        sources={"main": SourceReport("main", ran=["concept_scores"])}, executions=[_pass("concepts")]
    )
    lines = oc.from_concepts(report).lines
    assert LINE in lines
    printed = next(line for line in lines if line.startswith("worker lifecycle durations (s): "))
    assert all(f"{key} " in printed for key in KEYS)


def test_s2_and_s3_print_the_same_line_from_one_helper() -> None:
    s3 = oc.from_concepts(
        ConceptsReport(
            sources={"main": SourceReport("main", ran=["concepts"])}, executions=[_pass("concepts")]
        )
    )
    assert oc._duration_lines(_pass("gpu_pass")) == [LINE]
    assert LINE in oc._evidence_lines(_pass("gpu_pass"))
    assert [line for line in s3.lines if line.startswith("worker lifecycle")] == [LINE]


def test_a_pass_without_samples_prints_no_durations_line() -> None:
    report = ConceptsReport(
        sources={"main": SourceReport("main", ran=["concepts"])}, executions=[PassReport("concepts")]
    )
    assert not [line for line in oc.from_concepts(report).lines if "durations" in line]
