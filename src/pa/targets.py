"""Were the success targets met? Targets are in docs/success-metrics.md and were set before these seeds were ever run."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

SEEDS = tuple(range(7, 17))


def check(runs: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per target: the rule, what was found, and whether it was met. ``runs`` are stability summaries."""
    n = len(runs)

    def bands_right(r: dict[str, Any]) -> bool:
        ratio = r["team_validation"]["high_over_normal"]
        return ratio is not None and ratio > 1  # hidden or missing counts as not shown

    beats = sum(r["chosen_minus_tenure"][0] > 0 for r in runs)
    bands = sum(bands_right(r) for r in runs)
    false_flags = {r["seed"]: extra for r in runs if (extra := sorted(set(r["pay_flagged"]) - set(r["pay_planted"])))}
    covered, reported = sum(r["pay_covered"] for r in runs), sum(r["pay_reported"] for r in runs)
    gini = max(r["highest_gini"] for r in runs)
    best = sum(r["forecast_published"] == r["forecast_best"] for r in runs)
    inside = [r["forecast_coverage"] for r in runs]
    pooled = sum(inside) / n
    gender = [r["seed"] for r in runs if (g := r["gender_recall_gap"]) and (g[1] > 0 or g[2] < 0)]
    found = sum(len(set(r["pay_flagged"]) & set(r["pay_planted"])) for r in runs)
    planted = sum(len(r["pay_planted"]) for r in runs)
    return [
        {
            "target": "Attrition model beats tenure-only, interval above zero, on at least 8 of 10 seeds",
            "found": f"{beats} of {n}",
            "met": beats >= 0.8 * n,
        },
        {
            "target": "High teams leave more than normal teams on at least 9 of 10 seeds",
            "found": f"{bands} of {n}",
            "met": bands >= 0.9 * n,
        },
        {"target": "No unplanted pay category flagged on any seed", "found": false_flags or "none", "met": not false_flags},
        {
            "target": "Pay interval covers the planted gap in at least 90% of reported categories",
            "found": f"{covered} of {reported} ({covered / reported:.1%}); planted gaps flagged: {found} of {planted}",
            "met": covered >= 0.9 * reported,
        },
        {"target": "No unreviewed feature above 0.35 Gini", "found": round(gini, 3), "met": gini <= 0.35},
        {
            "target": "The published forecast has the lowest backtest error of its run",
            "found": f"{best} of {n}",
            "met": best == n,
        },
        {
            "target": "80% forecast ranges hold 70% to 90% of actual values",
            "found": f"{pooled:.1%} over all seeds; {sum(0.7 <= x <= 0.9 for x in inside)} of {n} seeds inside the band, "
            f"from {min(inside):.1%} to {max(inside):.1%}",
            "met": 0.7 <= pooled <= 0.9,  # judged over all seeds together, settled before seeds 7 to 16 were run
        },
        {
            "target": "Gender recall gap reported on every run; reviewed in writing where its interval excludes zero",
            "found": f"excludes zero on seeds {gender}" if gender else "excludes zero on no seed",
            "met": None,  # a person writes the review
        },
    ]
