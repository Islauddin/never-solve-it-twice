# Guide: re-runs, reloads and backfills

**Clearing a task.** Clear a task for one `ds` in the Airflow UI, or with `airflow tasks clear -s <ds> -e <ds> -t <task_regex> <dag_id>`. Add `--downstream` to clear the tasks after it as well.

**Partition decorators.** `erp_raw.orders$20261103` addresses one day's partition. A load with `WRITE_TRUNCATE` and a decorator replaces only that partition.

**Before re-running a load,** check its write disposition: re-running an appending load adds a second copy.

**Cross-DAG dependencies** use `ExternalTaskSensor`, which waits only for the upstream DAG's scheduled run. Re-running an upstream DAG by hand doesn't re-run downstream DAGs that have already finished: clear them yourself, in dependency order.

**Backfills.** `airflow dags backfill -s <start> -e <end> <dag_id>` runs as many runs in parallel as the DAG's `max_active_runs` allows. Keep an eye on BigQuery quotas while it runs.

**Paused DAGs** create no runs. After you unpause one, the missed runs are created only if `catchup` is on; otherwise trigger or backfill them yourself.

**Dashboards.** Looker Studio caches its data sources. After correcting data, refresh the data source, or the dashboard keeps showing the old figures until the cache expires.
