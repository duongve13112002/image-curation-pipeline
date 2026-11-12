"""The evidence report of the A4 bake-off as Markdown, from the dict `compare.compare` returns (numbers only; the
run facts such as VRAM and commands are added by the person who ran the GPU jobs)."""

from __future__ import annotations

from typing import Any

from .compare import SPLITS


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}"


def _difference_table(diff: dict[str, Any]) -> list[str]:
    lines = ["| split | difference | low | high | groups |", "|---|---|---|---|---|"]
    for s in SPLITS:
        d = diff[s]
        lines.append(f"| {s} | {_pct(d['diff'])} | {_pct(d['low'])} | {_pct(d['high'])} | {d['groups']} |")
    return lines


def render(result: dict[str, Any], *, confidence: float, method: str) -> str:
    v = result["verdict"]
    a, b = result["chosen_arms"]["a"], result["chosen_arms"]["b"]
    scope = result["verdict_on"]
    lines = [
        "# A4 main embedding bake-off: numbers",
        "",
        f"Primary metric: `{result['metric']}` (share of units whose own item is within the top k; units in all scopes: "
        f"{result['n_keyword_units']} image-keyword pairs, {result['n_images']} images). Siblings: "
        f"`{result['siblings']}` (`keyword@k` counts the image's other gold keywords as competitors, `keyword-nosib@k` "
        f"removes them; both are reported). Verdict scope: `{scope}`"
        + ("" if result["pinned_folders"] is None else f" ({result['pinned_folders']} pinned folders)")
        + ".",
        f"Intervals: {method} {confidence:.0%} per arm (units taken as independent: too narrow) and a bootstrap over "
        "`split_group` (`groups`); the difference uses a paired bootstrap over `split_group`.",
        f"Images per split (verdict scope): {result['images_per_split']}; groups per split: {result['groups_per_split']}.",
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
        f"## Difference A - B (primary metric, scope `{scope}`)",
        "",
        *_difference_table(result["difference_a_minus_b"]),
    ]
    reading = result.get("reading")
    if reading is not None:
        lines += ["", f"## Reading, not the verdict: scope `{reading['scope']}`", ""]
        if reading["difference_a_minus_b"] is None:
            lines.append("No unit of that scope on one of the splits.")
        else:
            lines += _difference_table(reading["difference_a_minus_b"])
            w = reading["verdict_with_these_arms"]
            lines += [
                "",
                f"With the arms `{a}` and `{b}` chosen on the verdict scope's dev (not re-chosen on this "
                f"scope), the interval test on this scope gives: winner `{w['winner']}`.",
            ]
    lines += [
        "",
        f"## Per arm (percent, scope `{scope}`; {method} interval, then the `split_group` bootstrap interval)",
        "",
    ]
    metrics = sorted({m for s in result["summaries"].values() for m in s})
    lines += ["| arm | metric | " + " | ".join(SPLITS) + " |", "|---|---|" + "---|" * len(SPLITS)]
    for arm, summary in sorted(result["summaries"].items()):
        for m in metrics:
            if m not in summary:
                continue
            cells = []
            for s in SPLITS:
                c = summary[m][s]
                cells.append(
                    f"{_pct(c['rate'])} [{_pct(c['low'])}, {_pct(c['high'])}] groups [{_pct(c['group_low'])}, "
                    f"{_pct(c['group_high'])}] n={c['n']} g={c['groups']}"
                )
            lines.append(f"| {arm} | {m} | " + " | ".join(cells) + " |")
    lines += [
        "",
        f"## Concept query form of the chosen arms (best on dev of scope `{scope}`, frozen for test)",
        "",
    ]
    for arm, form in result["concept_query_form_of_chosen_arms"].items():
        lines.append(f"- `{arm}`: `{form}`")
    lines += ["", f"Per language: {result['per_language']}.", ""]
    return "\n".join(lines)
