"""Monthly HRBP pack: one self-contained HTML page per business unit plus a company page.

HTML rather than PDF so it renders anywhere without a PDF engine; the stylesheet has print rules,
so 'Print > Save as PDF' in a browser produces the PDF version.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pandas as pd
from jinja2 import Environment, FileSystemLoader, select_autoescape

from pa.config import OUTPUTS
from pa.kpis import catalogue, latest

TEMPLATES = Path(__file__).with_name("templates")
TILES = [
    "headcount",
    "voluntary_attrition_12m",
    "regretted_attrition_12m",
    "internal_fill_rate_12m",
    "time_to_fill_days",
    "offer_acceptance_12m",
    "cost_per_hire_eur_12m",
    "engagement",
]


def fmt(value: object, unit: str) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "–"
    v = float(value)  # type: ignore[arg-type]
    return {
        "rate": f"{v:.1%}",
        "eur": f"€{v:,.0f}",
        "days": f"{v:.0f}",
        "people": f"{v:,.0f}",
        "score": f"{v:.2f}",
        "ratio": f"{v:.3f}",
    }.get(unit, f"{v:,.2f}")


def fmt_change(change: object, unit: str) -> str:
    if change is None or pd.isna(change):
        return "no comparison"
    c = float(change)  # type: ignore[arg-type]
    if abs(c) < {"rate": 0.0005, "score": 0.005, "ratio": 0.0005}.get(unit, 0.5):
        return "no change vs last year"
    sign = "+" if c > 0 else ""
    body = {
        "rate": f"{sign}{100 * c:.1f} pts",
        "eur": f"{sign}€{c:,.0f}",
        "days": f"{sign}{c:.0f} days",
        "people": f"{sign}{c:,.0f}",
        "score": f"{sign}{c:.2f}",
        "ratio": f"{sign}{c:.3f}",
    }.get(unit, f"{sign}{c:.2f}")
    return f"{body} vs last year"


def tone(change: object, better: str) -> str:
    if change is None or pd.isna(change) or better == "none" or float(change) == 0:  # type: ignore[arg-type]
        return "neutral"
    good = (float(change) > 0) == (better == "higher")  # type: ignore[arg-type]
    return "good" if good else "bad"


def sparkline(values: list[float], width: int = 220, height: int = 48) -> str:
    """Inline SVG polyline; no JavaScript, so the page prints and emails cleanly."""
    pts = [v for v in values if v is not None and not pd.isna(v)]
    if len(pts) < 2:
        return ""
    lo, hi = min(pts), max(pts)
    span = (hi - lo) or 1.0
    step = width / (len(pts) - 1)
    coords = " ".join(f"{i * step:.1f},{height - 4 - (v - lo) / span * (height - 8):.1f}" for i, v in enumerate(pts))
    return (
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" aria-label="trend">'
        f'<polyline fill="none" stroke="currentColor" stroke-width="2" points="{coords}"/></svg>'
    )


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _load(out: Path) -> dict[str, Any]:
    def pq(name: str) -> pd.DataFrame:
        p = out / name
        return pd.read_parquet(p) if p.exists() else pd.DataFrame()

    def js(name: str) -> dict[str, Any]:
        p = out / name
        return json.loads(p.read_text()) if p.exists() else {}

    return {
        "kpis": pq("kpi_unit_month.parquet"),
        "risk": pq("attrition_team_risk.parquet"),
        "forecast": pq("headcount_forecast.parquet"),
        "pay": pq("pay_equity.parquet"),
        "dq": js("dq_report.json"),
        "fc_eval": js("forecast.json"),
        "attrition": js("attrition_metrics.json"),
        "alerts": json.loads((out / "alerts.json").read_text()) if (out / "alerts.json").exists() else [],
    }


def render(out: Path = OUTPUTS, dest: Path | None = None) -> list[Path]:
    dest = dest or out / "reports"
    dest.mkdir(parents=True, exist_ok=True)
    data = _load(out)
    kpis: pd.DataFrame = data["kpis"]
    if kpis.empty:
        raise FileNotFoundError("kpi_unit_month.parquet is missing; run the KPI step first")
    cat = catalogue()
    lat = latest(kpis)
    as_of = pd.Timestamp(kpis["month"].max())
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html", "j2"]))
    tmpl = env.get_template("hrbp_pack.html.j2")
    units = ["All"] + sorted(u for u in kpis["business_unit"].unique() if u != "All")
    attr = data["attrition"]
    chosen = attr.get("chosen_model") if attr else None
    model_line = None
    if chosen:
        m = attr["models"][chosen]
        model_line = (
            f"Model: {chosen.replace('_', ' ')} · PR-AUC {m['pr_auc']:.3f} vs base rate "
            f"{attr['models']['base_rate']['pr_auc']:.3f}"
        )
        if m["recall_at_capacity"] is not None:
            model_line += f" · top-10% recall {m['recall_at_capacity']:.0%}"
        tv = attr.get("team_validation")
        if tv and tv["high_over_normal"]:
            b = tv["bands"]
            model_line += (
                f". On past data, high teams lost {b['high']['observed_rate']:.1%} against "
                f"{b['normal']['observed_rate']:.1%} for normal teams, so treat a band as a prompt to look, not a finding"
            )
    fc_by_unit = data["fc_eval"].get("by_business_unit", {}) if data["fc_eval"] else {}
    written = []
    for unit in units:
        tiles = []
        for k in TILES:
            spec = cat[k]
            row = lat[(lat["kpi"] == k) & (lat["business_unit"] == unit)]
            val = row["value"].iloc[0] if len(row) else None
            chg = row["change"].iloc[0] if len(row) else None
            hist = kpis[(kpis["kpi"] == k) & (kpis["business_unit"] == unit)].tail(24)["value"].tolist()
            tiles.append(
                {
                    "label": spec["label"],
                    "value": fmt(val, spec["unit"]),
                    "change": fmt_change(chg, spec["unit"]),
                    "tone": tone(chg, spec["better"]),
                    "spark": sparkline(hist),
                    "definition": spec["definition"],
                }
            )
        risk: pd.DataFrame = data["risk"]
        teams = risk if unit == "All" else risk[risk["business_unit"] == unit]
        teams = teams.head(12) if unit == "All" else teams
        fc: pd.DataFrame = data["forecast"]
        if not fc.empty:
            fc = (
                fc.groupby("month", as_index=False)["forecast_headcount"].sum()
                if unit == "All"
                else fc[fc["business_unit"] == unit]
            )
        alerts = [a for a in data["alerts"] if unit == "All" or a["scope"] == unit or str(a["scope"]).startswith(unit + " - ")]
        html = tmpl.render(
            unit=unit,
            unit_title="Company" if unit == "All" else unit,
            as_of=as_of.strftime("%B %Y"),
            tiles=tiles,
            teams=teams.astype(object).where(teams.notna(), None).to_dict("records"),
            forecast=[
                {"month": pd.Timestamp(r["month"]).strftime("%b %Y"), "value": f"{r['forecast_headcount']:,.0f}"}
                for r in fc.to_dict("records")
            ]
            if not fc.empty
            else [],
            pay_flags=data["pay"][data["pay"]["status"] == "flag"].to_dict("records") if not data["pay"].empty else [],
            fc_wins=sum(v["ets_damped"] < v["naive"] for v in fc_by_unit.values()),
            fc_units=len(fc_by_unit),
            alerts=alerts,
            dq=data["dq"],
            model_line=model_line,
            units=[{"name": "Company" if u == "All" else u, "file": f"{_slug(u)}.html"} for u in units],
        )
        path = dest / f"{_slug(unit)}.html"
        path.write_text(html, encoding="utf-8")
        written.append(path)
    (dest / "index.html").write_text((dest / "all.html").read_text(encoding="utf-8"), encoding="utf-8")
    return written
