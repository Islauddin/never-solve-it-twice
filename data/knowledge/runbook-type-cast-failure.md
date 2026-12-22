# Runbook: Load fails on a type conversion

**Symptom:** a BigQuery load fails with `Could not parse '<value>' as <TYPE> for field <column>` or a similar message.
**Likely cause:** the source started sending a numeric or date column in a different format, or started putting placeholder values in it.

1. Read the job error: note the field, the value and the file.
2. Sample the source values of that field for the failing date. Group them by company code, record type or other attributes to see which rows differ.
3. Decide whether it is a format change (the same data written differently) or bad or placeholder data.
4. Fix it at the earliest sensible point: in the extract query, or in a staging step that normalises the value or uses `SAFE_CAST`. Keep the target column's type.
5. Reload the failed partition and check its totals against the source.
6. Tell the source's owner what changed.

**Escalate** to the data owner before turning placeholder values in financial amounts into NULL or zero.
Never change a target column's type to `STRING` to make a load pass.
