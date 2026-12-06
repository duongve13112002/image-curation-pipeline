"""Run the A5 language evaluation using stored A4 arms on CPU."""

from __future__ import annotations

import argparse
import importlib
from collections import Counter
from dataclasses import replace
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from curation.profile import load_profile, thaw
from curation.profile.paths import against_cwd, check_project_dir

from .language import LanguageSettings, evaluate
from .settings import BakeoffSettings
from .snapshot import load_arm


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--key-dir", type=Path, required=True)
    parser.add_argument("--arm", type=Path, action="append", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root = args.project_root.resolve()
    for name in ("key_dir", "arm"):
        paths = args.arm if name == "arm" else [args.key_dir]
        resolved = []
        for path in paths:
            absolute = against_cwd(path).resolve()
            if problem := check_project_dir(root, str(absolute)):
                raise ValueError(f"{name}: {problem}")
            resolved.append(absolute)
        if name == "arm":
            args.arm = resolved
        else:
            args.key_dir = resolved[0]
    out = args.out.resolve()
    if not out.is_relative_to(root):
        raise ValueError("output resolves outside the project root")
    config = load_profile(args.profile, project_root=root)
    values = thaw(config.values)
    settings = LanguageSettings.from_values(values["embedding"]["bakeoff"]["language"])
    bake = BakeoffSettings.from_config(config)
    settings.verify_evidence(root)
    model = importlib.import_module("fasttext").load_model(str(settings.verified_model(root)))
    if settings.labels == "model":
        labels = model.get_labels()
        prefix = "__label__"  # fastText wire format
        if not labels or any(not label.startswith(prefix) or not label[len(prefix) :] for label in labels):
            raise ValueError("model contains invalid language labels")
        settings = replace(settings, labels=frozenset(label[len(prefix) :] for label in labels))
    table, metrics = evaluate(args.key_dir, [load_arm(arm) for arm in args.arm], bake, settings, model.f)
    out.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(table), out / "languages.parquet")
    counts = Counter(row["language"] for row in table)
    overall_q1 = float(np.percentile([row["probability"] for row in table], 25))
    lines = [
        "# A5 language evaluation",
        "",
        "Language labels are model predictions, not gold annotations.",
        "Probabilities are the unmodified fastText outputs; numerical values can exceed 1.",
        "no cutoff"
        if settings.min_probability is None
        else f"cutoff user-set, not fitted: {settings.min_probability}",
        f"Key: {args.key_dir}; profile: {args.profile}; model SHA-256: {settings.model_sha256}.",
        f"Group bootstrap: {bake.resamples} resamples, seed {bake.seed}, confidence {bake.confidence}.",
        "A split with one group has a degenerate interval; it is not evidence of precision.",
        f"Keywords with shared-arm coverage: {sum(row['arm_covered'] for row in table)}; "
        f"without coverage: {sum(not row['arm_covered'] for row in table)} (no retrieval metric).",
        "",
        "| Language | Keywords | Min | Q1 | Median | Q3 | Max |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for language, count in sorted(counts.items()):
        probabilities = [row["probability"] for row in table if row["language"] == language]
        quantiles = np.percentile(probabilities, [0, 25, 50, 75, 100])
        lines.append(f"| {language} | {count} | " + " | ".join(f"{p:.6f}" for p in quantiles) + " |")
    lines.extend(["", f"Overall lower quartile: {overall_q1:.6f}. Keywords below it:", ""])
    lines.extend(
        f"- {row['keyword']} ({row['language']}, {row['probability']:.6f})"
        for row in table
        if row["probability"] < overall_q1
    )
    lines.extend(
        [
            "",
            "| Arm | Language | Split | k | n | Groups | Rate | Group interval |",
            "|---|---|---|---:|---:|---:|---:|---|",
        ]
    )
    for row in metrics:
        rate = "n/a" if row["rate"] is None else f"{row['rate']:.4f}"
        interval = "n/a" if row["low"] is None else f"[{row['low']:.4f}, {row['high']:.4f}]"
        lines.append(
            f"| {row['arm']} | {row['language']} | {row['split']} | {row['k']} | {row['n']} | "
            f"{row['groups']} | {rate} | {interval} |"
        )
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
