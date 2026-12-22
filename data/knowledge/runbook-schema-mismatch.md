# Runbook: BigQuery load fails with schema mismatch

**Symptom:** A BigQuery load job fails with a schema error, such as `Provided Schema does not match Table ... Cannot add fields` or `No such field`.
**Likely cause:** The source added a new column that the destination table's schema doesn't have yet.
1. Read the failed job's error with `bq show --format=prettyjson -j <job_id>`, and note the column it names.
2. Confirm the new column in the source by comparing the source file header or table against `bq show --schema --format=prettyjson <dataset>.<table>`.
3. Update the table schema: add the column as NULLABLE to `schema.json`, then run `bq update <dataset>.<table> schema.json`.
4. If the pipeline passes its own schema file to `bq load`, add the column there too, or the next run fails the same way.
5. Rerun the load with the same source URI and options, or re-trigger the pipeline run.
6. Verify that the job state is `DONE` with no `errorResult`, and that the new column is populated in a sample query.
**Escalate** if a column was renamed or changed type: that needs a table migration, not an in-place schema update.
