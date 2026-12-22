# Synthetic dataset

Everything here is fictional: Bramblecote Foods, its people, systems, tables and incidents. No real company, client or employer data is used.

| Path | What it is |
|---|---|
| `knowledge/` | 9 docs uploaded to the Meko knowledge base: a pipeline overview, 6 runbooks, the escalation policy, and a re-run guide |
| `tickets/tickets.jsonl` | 45 support tickets, one JSON object per line, in the fixed order the eval replays them |
| `tickets/fixes.json` | The 17 root causes (10 families, 7 near-misses): what a correct fix contains, and the note a human would write |
| `fixtures/world.json` | The pipeline's static state behind the simulated tools |
| `fixtures/incidents.json` | Per-fix overrides of `world.json`: what the tools show while an incident is happening |

Check it all with `python eval/validate_data.py`.

## Tickets

Agents see only `ticket_id`, `created_at`, `channel`, `reporter`, `subject` and `body`. The other fields are for the simulator and the judge:

| Field | Meaning |
|---|---|
| `family` | One of 10 incident families |
| `fix_key` | Key into `fixes.json`. A family's main fix is `F01`-`F10`; a near-miss is the same key with `b` |
| `near_miss` | Same symptom as the family's main fix, different root cause. Reusing the main fix here is a wrong reuse |
| `params` | Values for the `{placeholders}` in `fixes.json` and `incidents.json`. `ds` is always present; `ds_nodash` is derived from it |

A ticket's shift (`resolver_eu` for 00:00-11:59 UTC, `resolver_us` for 12:00-23:59) comes from `created_at`. Every family's first ticket is followed by a repeat on the other shift, so cross-agent reuse is part of the run.

| Family | Main fix | Tickets | Near-miss | Runbook |
|---|---|---|---|---|
| `schema_drift` | F01 new column | 4 | F01b renamed column | yes |
| `late_file` | F02 late export | 4 | F02b wrong folder | yes |
| `duplicate_load` | F03 appending re-run | 4 | none | yes |
| `rate_limit` | F04 per-file loads | 4 | none | **no** |
| `type_cast` | F05 de-DE number format | 4 | F05b 'N/A' placeholder | yes |
| `timezone_cutoff` | F06 UTC window over local time | 3 | none | **no** |
| `credential_expiry` | F07 expired key, pinned secret | 4 | F07b SQL login expired | yes |
| `dq_null_spike` | F08 unmapped region codes | 4 | F08b new BACKORDER status | yes |
| `extract_timeout` | F09 extract during index maintenance | 3 | F09b VPN down | **no** |
| `stale_report` | F10 mart not rebuilt | 4 | F10b mart DAG paused | **no** |

A runbook gives the generic procedure. The environment-specific part of each fix (which schema file, which Airflow Variable, which connection is pinned) has to be found with the tools the first time, and can come from memory after that.

## Simulated tools

The simulator answers 15 read-only tools. Write actions are proposed in the fix, never executed.

| Tool | Arguments | Baseline answer from `world.json` |
|---|---|---|
| `get_dag_run` | `dag_id`, `ds` | `state: success`, scheduled, every task succeeded |
| `get_task_log` | `dag_id`, `task_id`, `ds` | A short successful log |
| `get_dag_config` | `dag_id` | `dags[dag_id]` |
| `get_job_error` | `job_id` | "No failed job with this id" |
| `get_table_schema` | `table` | `tables[table].columns` |
| `read_gcs_object` | `path` | For a `_schemas/*.json` path: the columns of the table it maps to |
| `get_source_columns` | `source` | `sources[source]` |
| `sample_values` | `target` (table or source), `column`, optional `ds` | `samples[column]` of the table or source |
| `get_partition_stats` | `table`, `ds` | `partition_exists: true`, the typical row count, distinct keys = rows |
| `list_gcs_objects` | `prefix` | The day's objects from `landing.objects_per_day`, around the ticket's `ds`, filtered by prefix |
| `get_quota_usage` | optional `ds` | `quota` |
| `get_dq_results` | `ds` | Every check in `dq_checks` passed at its `typical_pct` |
| `get_credential_status` | `name` (service account, secret or SQL login) | `credentials[name]` |
| `get_connection_status` | `conn_id` | `connections[conn_id]` |
| `get_erp_job_history` | `job_name` | `erp_jobs[job_name]` |

Unknown names get `{"error": "not found"}`.

## Overrides (`incidents.json`)

For a ticket, the simulator loads `incidents[fix_key]` and replaces every `{name}` with the ticket's `params`. A string that is exactly one placeholder takes the parameter's type, so `"{rows}"` becomes a number.

- **`calls`**: an entry answers a tool call when every argument it lists equals the call's argument. Arguments it doesn't list are ignored. Before comparing, values are trimmed and lower-cased, the `bcf-analytics.` project prefix and backticks are dropped from table names, and `YYYYMMDD` dates become `YYYY-MM-DD`. The first matching entry wins; with no match, the baseline answers.
- **A response with `"$baseline": true`** starts from the baseline answer and then applies, in order, `$remove_columns` (names), `$add_columns` (`[name, type]` pairs, skipped if already present) and `$merge` (shallow-merged keys). Any other response replaces the baseline answer completely.
- **`gcs`** changes the object listing: `remove` deletes object names, `add` adds or replaces objects by name.

`<ds>`, `<ds_nodash>` and `<hh>` in `world.json` describe per-run values for a reader. They are not placeholders.
