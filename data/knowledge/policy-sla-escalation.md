# Policy: severities, service levels and escalation

## Severity

| Severity | When | Response |
|---|---|---|
| SEV1 | Finance figures wrong or missing during month-end close (the first three business days of a month), or data lost | Respond in 15 minutes, update hourly |
| SEV2 | A daily SLA missed, or a dashboard wrong outside close | Respond in 1 hour |
| SEV3 | Degraded, with a workaround | Next business day |

## Who decides what

| Change | Who decides |
|---|---|
| Re-running or clearing tasks; reloading a partition with `WRITE_TRUNCATE` | On-call (standard change) |
| Airflow Variables, connections, DAG parameters | On-call; record the change in the ticket |
| Adding a NULLABLE column | On-call |
| Renaming or retyping a column; any table migration | Change request, approved by the Data Platform lead |
| Data-quality rules and thresholds | The data owner |
| Deleting data from production tables | The Data Platform lead |
| SQL Server logins, passwords and maintenance jobs | DBA team |
| VPN and network | Network team |
| ERP views, exports and schema | ERP application team |

## Escalating

Hand over to the owning team with the ticket, what failed, the evidence (errors, run and job ids) and what you have ruled out.

An agent may propose a fix, but a person approves it before it is applied or saved as a known fix.
