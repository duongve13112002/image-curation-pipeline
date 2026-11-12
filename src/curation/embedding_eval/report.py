"""The evidence report of the A4 bake-off as Markdown, from the dict `compare.compare` returns (numbers only; the
run facts such as VRAM and commands are added by the person who ran the GPU jobs)."""

from __future__ import annotations

from typing import Any

from .compare import SPLITS


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}"


def render(result: dict[str, Any], *, confidence: float, method: str) -> str:
    v = result["verdict"]
    a, b = result["chosen_arms"]["a"], result["chosen_arms"]["b"]
    lines = [
        "# A4 main embedding bake-off: numbers",
        "",
        f"Primary metric: `{result['metric']}` (share of units whose own item is within the top k; units: "
        f"{result['n_keyword_units']} image-keyword pairs, {result['n_images']} images). Intervals: {method}, "
        f"{confidence:.0%}; the difference uses a paired bootstrap over `split_group`.",
        f"Images per split: {result['images_per_split']}; groups per split: {result['groups_per_split']}.",
        "",
    ]
    if v["separated"]:
        lines.append(
            f"**Verdict: `{v['winner']}` wins** (the dev interval of the difference excludes 0 and the sign replicates on test)."
        )
    else:
        lines.append(
            "**Verdict: the gold set cannot separate the two models** "
            f"(dev interval excludes 0: {v['dev_separates']}; same sign on test: {v['test_replicates']})."
        )
    lines += [
        "",
        f"Chosen arms (best on dev per model): A = `{a}`, B = `{b}`.",
        "",
        "## Difference A - B (primary metric)",
        "",
    ]
    lines += ["| split | difference | low | high | groups |", "|---|---|---|---|---|"]
    for s in SPLITS:
        d = result["difference_a_minus_b"][s]
        lines.append(f"| {s} | {_pct(d['diff'])} | {_pct(d['low'])} | {_pct(d['high'])} | {d['groups']} |")
    lines += ["", "## Per arm (percent; interval in brackets)", ""]
    metrics = sorted({m for s in result["summaries"].values() for m in s})
    lines += ["| arm | metric | " + " | ".join(SPLITS) + " |", "|---|---|" + "---|" * len(SPLITS)]
    for arm, summary in sorted(result["summaries"].items()):
        for m in metrics:
            if m not in summary:
                continue
            cells = [
                f"{_pct(summary[m][s]['rate'])} [{_pct(summary[m][s]['low'])}, {_pct(summary[m][s]['high'])}] n={summary[m][s]['n']}"
                for s in SPLITS
            ]
            lines.append(f"| {arm} | {m} | " + " | ".join(cells) + " |")
    lines += ["", "## Concept query form of the chosen arms (best on dev, frozen for test)", ""]
    for arm, form in result["concept_query_form_of_chosen_arms"].items():
        lines.append(f"- `{arm}`: `{form}`")
    lines += ["", f"Per language: {result['per_language']}.", ""]
    return "\n".join(lines)
