"""Data-quality checks and cross-system reconciliation on the warehouse.

Each check is a SQL query that returns the offending rows; a check passes when it returns none.
Ingestion issues (schema, duplicates, ranges) are folded in so one report covers the whole intake.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb

from pa.config import CLEAN, OUTPUTS, SETTINGS, WAREHOUSE

_CFG: dict[str, Any] = SETTINGS["quality"]
COMPA_LOW, COMPA_HIGH = float(_CFG["compa_low"]), float(_CFG["compa_high"])
PAYROLL: dict[str, Any] = {k.removeprefix("payroll_"): v for k, v in _CFG.items() if k.startswith("payroll_")}

CHECKS: dict[str, tuple[str, str]] = {
    "unique_worker": (
        "Each pseudonymised worker appears once",
        "SELECT pid, count(*) n FROM stg_workers GROUP BY pid HAVING n > 1",
    ),
    "history_has_worker": (
        "Every job-history row belongs to a known worker",
        "SELECT DISTINCT j.pid FROM stg_job_history j LEFT JOIN stg_workers w USING (pid) WHERE w.pid IS NULL",
    ),
    "manager_exists": (
        "Every manager reference points to a known worker",
        "SELECT DISTINCT j.manager_pid FROM stg_job_history j LEFT JOIN stg_workers w ON w.pid = j.manager_pid "
        "WHERE j.manager_pid IS NOT NULL AND w.pid IS NULL",
    ),
    "application_has_req": (
        "Every application belongs to a known requisition",
        "SELECT a.application_id FROM stg_applications a LEFT JOIN stg_requisitions r USING (req_id) WHERE r.req_id IS NULL",
    ),
    "snapshot_has_job": (
        "Every monthly snapshot has a job record and a pay range",
        "SELECT pid, month FROM fct_employee_month WHERE org_unit IS NULL OR compa_ratio IS NULL",
    ),
    "compa_plausible": (
        f"Compa-ratios sit inside a plausible {COMPA_LOW}-{COMPA_HIGH} band",
        f"SELECT pid, month, compa_ratio FROM fct_employee_month WHERE compa_ratio NOT BETWEEN {COMPA_LOW} AND {COMPA_HIGH}",  # nosec B608 # numbers from settings
    ),
    "payroll_reconciles": (
        f"HRIS headcount at the payroll cut-off is within {PAYROLL['tolerance_share']:.1%} or {PAYROLL['tolerance_people']} people "
        "of paid headcount, per legal entity",
        # joiners after the cut-off are left out, because payroll first pays them the next month
        f"""WITH hris AS (
                SELECT last_day(f.month) AS period, f.legal_entity,
                       count(*) FILTER (WHERE active_end AND NOT (hired_in_month AND day(w.hire_date) > {int(PAYROLL["cutoff_day"])})) AS hc
                FROM fct_employee_month f JOIN (SELECT DISTINCT pid, hire_date FROM stg_workers) w USING (pid) GROUP BY ALL)
            SELECT coalesce(p.pay_period, h.period) AS period, p.paid_headcount, h.hc
            FROM stg_payroll p FULL JOIN hris h ON h.period = p.pay_period AND h.legal_entity = p.legal_entity
            WHERE coalesce(abs(h.hc - p.paid_headcount)
                           > greatest({int(PAYROLL["tolerance_people"])}, {float(PAYROLL["tolerance_share"])} * h.hc), TRUE)""",  # nosec B608 # numbers from settings
    ),
    "ats_hires_reconcile": (
        "External ATS hires per month equal HRIS new joiners per month",
        """WITH ats AS (
                                 SELECT date_trunc('month', w.hire_date) m, count(*) n
                                 FROM stg_applications a JOIN stg_requisitions r USING (req_id)
                                 JOIN stg_workers w ON w.pid = a.hired_pid
                                 WHERE a.final_stage = 'Hired' AND NOT r.internal_fill GROUP BY 1),
                               hris AS (SELECT month m, count(*) n FROM fct_employee_month WHERE hired_in_month GROUP BY 1)
                               SELECT coalesce(a.m, h.m) m, a.n ats, h.n hris FROM ats a FULL JOIN hris h USING (m)
                               WHERE a.n IS DISTINCT FROM h.n""",
    ),
}


def run(db: Path = WAREHOUSE, clean: Path = CLEAN, out: Path = OUTPUTS) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db), read_only=True)
    results = []
    try:
        for name, (desc, sql) in CHECKS.items():
            rows = con.execute(f"SELECT count(*) FROM ({sql})").fetchone()[0]  # type: ignore[index]  # nosec B608 # queries from CHECKS above
            results.append({"check": name, "description": desc, "failing_rows": int(rows), "passed": rows == 0})
    finally:
        con.close()
    ingest = json.loads((clean / "ingest_report.json").read_text())
    by_problem: dict[str, int] = ingest["issues_by_problem"]
    results.append(
        {
            "check": "ingest_contract",
            "description": "Every source row meets its schema contract",
            "failing_rows": int(ingest["issue_count"]),
            "passed": ingest["issue_count"] == 0,
            "detail": by_problem,
        }
    )
    report = {"passed": all(r["passed"] for r in results), "checks": results}
    (out / "dq_report.json").write_text(json.dumps(report, indent=2))
    return report
