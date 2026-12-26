"""Each data-quality check catches the error it exists for, and only that check fails."""

from __future__ import annotations

import json
import shutil

import duckdb
import pytest

from pa import quality

EXTERNAL_HIRE = """SELECT min(a.application_id) FROM stg_applications a JOIN stg_requisitions r USING (req_id)
                   WHERE a.final_stage = 'Hired' AND NOT r.internal_fill"""
DEFECTS = {
    "unique_worker": """INSERT INTO stg_workers SELECT * FROM stg_workers
                        WHERE pid = (SELECT min(pid) FROM stg_workers WHERE hire_source = 'Pre-migration')""",
    "history_has_worker": "INSERT INTO stg_job_history SELECT * REPLACE ('nobody' AS pid) FROM stg_job_history LIMIT 1",
    "manager_exists": """UPDATE stg_job_history SET manager_pid = 'nobody'
                         WHERE event_id = (SELECT min(event_id) FROM stg_job_history)""",
    "application_has_req": """UPDATE stg_applications SET req_id = 'REQ999999'
                              WHERE application_id = (SELECT min(application_id) FROM stg_applications WHERE final_stage = 'Applied')""",
    "snapshot_has_job": """UPDATE fct_employee_month SET org_unit = NULL
                           WHERE pid = (SELECT min(pid) FROM fct_employee_month)""",
    "compa_plausible": """UPDATE fct_employee_month SET compa_ratio = 1.7
                          WHERE pid = (SELECT min(pid) FROM fct_employee_month)""",
    "payroll_reconciles": """UPDATE stg_payroll SET paid_headcount = paid_headcount + 10
                             WHERE pay_period = (SELECT max(pay_period) FROM stg_payroll) AND legal_entity = 'PA UK Ltd'""",
    "ats_hires_reconcile": f"UPDATE stg_applications SET final_stage = 'Offer Declined' WHERE application_id = ({EXTERNAL_HIRE})",
}


def _failed(report: dict) -> list[str]:
    return [c["check"] for c in report["checks"] if not c["passed"]]


def test_every_check_has_a_planted_error() -> None:
    assert set(DEFECTS) == set(quality.CHECKS)


@pytest.mark.parametrize("check", list(DEFECTS))
def test_check_catches_its_own_error(pipeline, tmp_path, check) -> None:
    paths, _ = pipeline
    db = tmp_path / "people.duckdb"
    shutil.copy2(paths.warehouse, db)
    assert _failed(quality.run(db, paths.clean, tmp_path)) == []
    con = duckdb.connect(str(db))
    try:
        con.execute(DEFECTS[check])
    finally:
        con.close()
    report = quality.run(db, paths.clean, tmp_path)
    assert _failed(report) == [check] and report["passed"] is False
    assert next(c for c in report["checks"] if c["check"] == check)["failing_rows"] >= 1


def test_bad_source_rows_fail_the_contract_check(pipeline, tmp_path) -> None:
    paths, _ = pipeline
    report = json.loads((paths.clean / "ingest_report.json").read_text())
    report |= {"issue_count": 1, "issues_by_problem": {"rating must be 1-5": 1}}
    (tmp_path / "ingest_report.json").write_text(json.dumps(report))
    assert _failed(quality.run(paths.warehouse, tmp_path, tmp_path)) == ["ingest_contract"]
