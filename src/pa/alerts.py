"""Rule-based alerts on the monthly outputs. In CI each alert becomes a GitHub issue.

Rules are deliberately simple and explainable: an HRBP should be able to read the rule and the
evidence and decide what to do. No alert ever names a person.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from pa.config import OUTPUTS, SETTINGS

log = logging.getLogger(__name__)

ATTRITION_RISE_PP: float = SETTINGS["alerts"]["attrition_rise"]
ENGAGEMENT_DROP: float = SETTINGS["alerts"]["engagement_drop"]
HIGH: float = SETTINGS["attrition"]["band_high"]


@dataclass
class Alert:
    rule: str
    severity: str
    scope: str
    message: str

    @property
    def title(self) -> str:
        return f"[{self.severity}] {self.rule}: {self.scope}"


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        found: dict[str, Any] = json.loads(path.read_text())
        return found
    except (OSError, json.JSONDecodeError):
        return None


def evaluate(out: Path = OUTPUTS) -> list[Alert]:
    alerts: list[Alert] = []
    dq = _read_json(out / "dq_report.json")
    if dq is None:
        alerts.append(Alert("dq_report_missing", "high", "pipeline", "The data-quality report was not produced."))
    elif not dq.get("passed", False):
        failed = [c["check"] for c in dq["checks"] if not c["passed"]]
        alerts.append(
            Alert(
                "data_quality",
                "high",
                "pipeline",
                f"Data-quality checks failed: {', '.join(failed)}. Outputs should not be published.",
            )
        )
    if alerts:
        return alerts  # the other outputs are from an earlier run: alerts built on them would be out of date

    kpi_path = out / "kpi_unit_month.parquet"
    if kpi_path.exists():
        from pa.kpis import latest

        lat = latest(pd.read_parquet(kpi_path))
        for _, r in lat[lat["kpi"] == "voluntary_attrition_12m"].dropna(subset=["change"]).iterrows():
            if r["change"] >= ATTRITION_RISE_PP:
                alerts.append(
                    Alert(
                        "attrition_rising",
                        "medium",
                        r["business_unit"],
                        f"Rolling 12-month voluntary attrition is {r['value']:.1%}, up "
                        f"{100 * r['change']:.1f} points on a year ago.",
                    )
                )
        for _, r in lat[lat["kpi"] == "engagement"].dropna(subset=["change"]).iterrows():
            if r["change"] <= -ENGAGEMENT_DROP:
                alerts.append(
                    Alert(
                        "engagement_falling",
                        "medium",
                        r["business_unit"],
                        f"Engagement is {r['value']:.2f}, down {-r['change']:.2f} on a year ago.",
                    )
                )

    risk_path = out / "attrition_team_risk.parquet"
    if risk_path.exists():
        risk = pd.read_parquet(risk_path)
        for _, r in risk[risk["band"] == "high"].iterrows():
            alerts.append(
                Alert(
                    "team_attrition_risk",
                    "medium",
                    r["org_unit"],
                    f"Expected six-month voluntary exit rate {r['expected_rate_6m']:.1%} "
                    f"(~{r['expected_exits_6m']:.0f} of {r['headcount']}), at least {HIGH:g}x the company "
                    f"rate. Main drivers: {r['top_drivers']}. Suggested: HRBP review with the team lead.",
                )
            )

    alerts += _drift(_read_json(out / "monitoring.json") or {})

    pay = _read_json(out / "pay_equity.json")
    if pay:
        for cat in pay.get("flagged", []):
            alerts.append(
                Alert(
                    "pay_gap_5pct",
                    "high",
                    str(cat),
                    "Adjusted gender pay gap is 5% or more in this category: a joint pay assessment "
                    "is required under the EU Pay Transparency Directive unless it is justified.",
                )
            )
    return alerts


def _drift(found: dict[str, Any]) -> list[Alert]:
    """Alerts for whoever owns the data or the model, from the figures of ``models/monitor.py``."""
    if not found:
        return []
    alerts, inputs, model, past = [], found["inputs"], found["model"], found["predictions"]
    for f in inputs["features"]:
        if f["drifted"]:
            alerts.append(
                Alert(
                    "input_drift",
                    "medium",
                    f["feature"],
                    f"{f['feature']} is distributed differently in {inputs['month']} than in {inputs['compared_with']}: stability index "
                    f"{f['psi']:.2f}, limit {f['limit']:.2f}. Check the source system before using this month's model results.",
                )
            )
    low, high = model["calibration_limits"]
    if model["calibration_drifted"]:
        last = model["snapshots"][-1]
        twice = model["calibration_drifted_twice"]
        alerts.append(
            Alert(
                "model_calibration",
                "high" if twice else "medium",
                "attrition model",
                f"The model expected {last['expected_over_observed']:.2f} times the exits seen in the six months after {last['month']} "
                f"(allowed: {low:g} to {high:g})."
                + (
                    " The snapshot before was outside as well: stop using the team bands until the model is reviewed."
                    if twice
                    else ""
                ),
            )
        )
    if model["ranking_drifted"]:
        alerts.append(
            Alert(
                "model_ranking",
                "medium",
                "attrition model",
                f"The model ranks leavers worse than before: ROC-AUC at most {model['ranking_ci'][1]:.3f} on the latest snapshot, "
                f"{model['ranking_reference']:.3f} on the earlier ones. Review the features before relying on the team bands.",
            )
        )
    if past and past["drifted"]:
        alerts.append(
            Alert(
                "predictions_missed",
                "high",
                "attrition model",
                f"The team risk published for {past['made_for']} expected {past['expected_exits']:.0f} exits by {past['until']}; "
                f"{past['observed_exits']} people left. Decide whether to change or stop using the model.",
            )
        )
    return alerts


def open_issues(alerts: list[Alert], label: str = "people-analytics-alert") -> int:
    """Create one GitHub issue per alert with the gh CLI; skip ones already open. Returns issues created."""
    if shutil.which("gh") is None:
        log.warning("gh CLI not found; alerts written to file only")
        return 0
    try:
        existing = subprocess.run(
            ["gh", "issue", "list", "--label", label, "--state", "open", "--json", "title", "--limit", "200"],
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )
        open_titles = {i["title"] for i in json.loads(existing.stdout or "[]")}
    except (subprocess.SubprocessError, json.JSONDecodeError) as exc:
        log.warning("could not list issues (%s); not creating any", exc)
        return 0
    created = 0
    for a in alerts:
        if a.title in open_titles:
            continue
        try:
            subprocess.run(
                ["gh", "issue", "create", "--title", a.title, "--body", a.message, "--label", label],
                check=True,
                capture_output=True,
                text=True,
                timeout=60,
            )
            created += 1
        except subprocess.SubprocessError as exc:
            log.warning("could not create issue %r: %s", a.title, exc)
    return created


def run(out: Path = OUTPUTS, create_issues: bool = False) -> list[Alert]:
    alerts = evaluate(out)
    (out / "alerts.json").write_text(json.dumps([asdict(a) for a in alerts], indent=2))
    if create_issues:
        open_issues(alerts)
    return alerts
