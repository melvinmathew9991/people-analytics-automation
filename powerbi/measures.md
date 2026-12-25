# Power BI measures

These DAX measures mirror the KPI definitions in `src/pa/kpis.yaml`, so the Power BI report and the
Python outputs (HRBP pack, Streamlit, API) answer the same question the same way. Verify them after
building the report: on the company total for the latest month, **Voluntary Attrition 12M** should
equal `voluntary_attrition_12m` for `All` in `data/powerbi/fct_kpi.csv`.

> Status: written against the exported star schema and checked by hand against the SQL definitions.
> They have not been executed in Power BI Desktop from this repository's build environment (Linux);
> run the check above when you build the `.pbix`.

Rates come from `fct_kpi`, which holds one value per KPI, month and business unit (`All` = company) with small
groups already hidden. They cannot be rebuilt from the team tables, where counts of 1–9 people are blank.
"Last year" uses an explicit month rather than time-intelligence functions, because `dim_date` is at month grain
and DATEADD expects a day-level calendar.

## Workforce

```dax
Headcount =
VAR m = MAX ( dim_date[month] )
RETURN CALCULATE ( SUM ( fct_unit_month[headcount_end] ), dim_date[month] = m )

-- the selected business unit, or the company when none is selected
Selected Unit = IF ( ISFILTERED ( dim_org[business_unit] ), SELECTEDVALUE ( dim_org[business_unit] ), "All" )

Voluntary Attrition 12M =
VAR m = MAX ( dim_date[month] )
VAR u = [Selected Unit]
RETURN
    CALCULATE ( MAX ( fct_kpi[value] ), fct_kpi[kpi] = "voluntary_attrition_12m",
                fct_kpi[business_unit] = u, fct_kpi[month] = m )

Voluntary Attrition 12M LY =
VAR m = EDATE ( MAX ( dim_date[month] ), -12 )
VAR u = [Selected Unit]
RETURN
    CALCULATE ( MAX ( fct_kpi[value] ), fct_kpi[kpi] = "voluntary_attrition_12m",
                fct_kpi[business_unit] = u, fct_kpi[month] = m )

Regretted Attrition 12M =
VAR m = MAX ( dim_date[month] )
VAR u = [Selected Unit]
RETURN
    CALCULATE ( MAX ( fct_kpi[value] ), fct_kpi[kpi] = "regretted_attrition_12m",
                fct_kpi[business_unit] = u, fct_kpi[month] = m )

-- one team in one 12-month period; blank when the count is hidden, and blank for any wider selection
Team Attrition =
IF (
    HASONEVALUE ( dim_org[org_unit] ) && COUNTROWS ( fct_unit_year ) = 1,
    VAR exits = MAX ( fct_unit_year[voluntary_exits] )
    RETURN IF ( ISBLANK ( exits ), BLANK (), DIVIDE ( exits, MAX ( fct_unit_year[avg_headcount] ) ) )
)
```

## Hiring

The same pattern as Voluntary Attrition 12M, with a different KPI name:

| Measure | `fct_kpi[kpi]` |
|---|---|
| Internal Fill Rate | `internal_fill_rate_12m` |
| Median Days to Fill | `time_to_fill_days` |
| Offer Acceptance | `offer_acceptance_12m` |
| Cost per External Hire | `cost_per_hire_eur_12m` (to the nearest €100) |

## Risk and pay equity

```dax
Expected Exits 6M = SUM ( fct_team_risk[expected_exits_6m] )

Pay Categories Flagged = CALCULATE ( COUNTROWS ( fct_pay_equity ), fct_pay_equity[status] = "flag" )
```
