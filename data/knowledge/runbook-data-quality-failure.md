# Runbook: Data-quality check failed

**Symptom:** a check in `erp_curated_build.run_dq_checks` fails (a null rate, a row count, a range), and the marts that wait for it are blocked.

1. Read the check's result: table, column, measured value, threshold and rule.
2. Look at the failing rows: which attribute values do they have in common?
3. Decide whether the data is wrong (a missing mapping, a broken join, a partial load) or the rule is wrong for a new, legitimate case.
4. If the data is wrong, fix the cause, rebuild the affected tables for the date and re-run the checks.
5. If the rule is wrong, change it only with the data owner's approval (see the escalation policy), then re-run the checks.

Never raise a threshold to make a check pass.
