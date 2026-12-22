# Runbook: Duplicate rows after a load

**Symptom:** totals or counts for one day are roughly doubled, or a key that should be unique appears more than once.
**Likely cause:** the same data was loaded into a partition twice, usually because a load that appends was run again.

1. Compare the partition's row count with its number of distinct keys, and with the days around it.
2. Check the DAG's run history for the date: manual re-runs, cleared tasks, backfills.
3. Check the load's write disposition. `WRITE_APPEND` adds a second copy when a run repeats; `WRITE_TRUNCATE` on a partition replaces it.
4. Reload the affected partition from the landing files with `WRITE_TRUNCATE` and the partition decorator (`dataset.table$YYYYMMDD`), so the partition is replaced rather than appended to.
5. Rebuild everything downstream of the partition for that date, then check counts and totals.
6. Record a follow-up to make the load safe to re-run.

Don't run `DELETE` statements on production tables without approval (see the escalation policy).
