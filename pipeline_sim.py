"""Simulated, read-only pipeline tools for one ticket.

Answers come from data/fixtures/world.json, with the ticket's incident overrides from
data/fixtures/incidents.json applied on top. The contract is in data/README.md.

    sim = PipelineSim(ticket)
    sim.call("get_dag_run", {"dag_id": "erp_orders_daily", "ds": "2026-11-01"})
"""
import copy
import json
import re
from datetime import date, timedelta
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
WORLD = json.loads((DATA / "fixtures/world.json").read_text(encoding="utf-8"))
INCIDENTS = json.loads((DATA / "fixtures/incidents.json").read_text(encoding="utf-8"))
NAME = re.compile(r"\{([a-z0-9_]+)\}")


def render(obj, params):
    """Fill {name} placeholders; a string that is exactly one placeholder takes the parameter's type."""
    if isinstance(obj, str):
        whole = NAME.fullmatch(obj)
        if whole and whole[1] in params:
            return params[whole[1]]
        return NAME.sub(lambda m: str(params[m[1]]) if m[1] in params else m[0], obj)
    if isinstance(obj, dict):
        return {render(k, params): render(v, params) for k, v in obj.items()}
    if isinstance(obj, list):
        return [render(v, params) for v in obj]
    return obj


def norm(value):
    s = str(value).strip().strip("`").lower()
    for prefix in ("bcf-analytics.", "bcf-analytics:", "bcf_erp."):
        s = s.removeprefix(prefix)
    if re.fullmatch(r"\d{8}", s):
        s = f"{s[:4]}-{s[4:6]}-{s[6:]}"
    elif re.match(r"\d{4}-\d{2}-\d{2}[t ]", s):
        s = s[:10]
    return s.rstrip("/")


def find(section, key):
    """(name, entry) from a world.json section, matching names loosely; (None, None) if absent."""
    for name, entry in WORLD[section].items():
        if norm(name) == norm(key):
            return name, entry
    return None, None


def apply(base, override):
    """A "$baseline": true override: baseline answer, then $remove_columns, $add_columns, $merge."""
    out = copy.deepcopy(base)
    if "columns" in out:
        drop = {norm(c) for c in override.get("$remove_columns", [])}
        cols = [c for c in out["columns"] if norm(c[0]) not in drop]
        have = {norm(c[0]) for c in cols}
        out["columns"] = cols + [c for c in override.get("$add_columns", []) if norm(c[0]) not in have]
    out.update(copy.deepcopy(override.get("$merge", {})))
    return out


def _arg(description):
    return {"type": "string", "description": description}


def _tool(tool_name, description, /, **args):
    return {"name": tool_name, "description": description, "strict": True,
            "input_schema": {"type": "object", "properties": args, "required": list(args), "additionalProperties": False}}


DS = "Data date (YYYY-MM-DD): the day the run covers, not the day it ran"
TOOLS = [
    _tool("get_dag_run", "State of an Airflow DAG run for one ds, with failed or skipped tasks.", dag_id=_arg("Airflow DAG id"), ds=_arg(DS)),
    _tool("get_task_log", "The log of one task in one DAG run.", dag_id=_arg("Airflow DAG id"), task_id=_arg("Task id"), ds=_arg(DS)),
    _tool("get_dag_config", "A DAG's schedule, pause state, tasks, connections and per-task settings.", dag_id=_arg("Airflow DAG id")),
    _tool("get_job_error", "The status and error of a BigQuery job.", job_id=_arg("BigQuery job id")),
    _tool("get_table_schema", "Columns and partitioning of a BigQuery table.", table=_arg("dataset.table, e.g. erp_raw.orders")),
    _tool("read_gcs_object", "Read a GCS object. Schema files under _schemas/ return their columns.", path=_arg("Full gs:// path")),
    _tool("get_source_columns", "Columns, notes and recent changes of an ERP (SQL Server) table or view.", source=_arg("e.g. dbo.SalesOrder")),
    _tool("sample_values", "Sample values of one column of a BigQuery table or an ERP source.", target=_arg("dataset.table or dbo.Name"), column=_arg("Column name"), ds=_arg(DS + "; empty for any")),
    _tool("get_partition_stats", "Row count, distinct keys and last modification of one day's partition.", table=_arg("dataset.table"), ds=_arg(DS)),
    _tool("list_gcs_objects", "List landing-bucket objects under a prefix.", prefix=_arg("gs:// prefix, e.g. gs://bcf-erp-landing/inventory/")),
    _tool("get_quota_usage", "BigQuery quota limits and recent usage for the project.", ds=_arg(DS + "; empty for today")),
    _tool("get_dq_results", "Results of the data-quality checks for one ds.", ds=_arg(DS)),
    _tool("get_credential_status", "Status of a service account (keys), a Secret Manager secret (versions) or a SQL login.", name=_arg("Service account email, secret name or SQL login")),
    _tool("get_connection_status", "An Airflow connection's settings, reachability and last error.", conn_id=_arg("Airflow connection id")),
    _tool("get_erp_job_history", "Schedule and recent runs of an ERP-side job.", job_name=_arg("ERP job name")),
]


class PipelineSim:
    def __init__(self, ticket):
        params = dict(ticket["params"], ds_nodash=ticket["params"]["ds"].replace("-", ""))
        self.ds = params["ds"]
        incident = render(INCIDENTS[ticket["fix_key"]], params)
        self.overrides = incident.get("calls", [])
        self.gcs = incident.get("gcs", {})
        self.steps = 0

    def call(self, tool, args):
        """Answer one tool call. Never raises: problems come back as {"error": ...}."""
        self.steps += 1
        handler = getattr(self, "_" + tool, None)
        if handler is None:
            return {"error": f"unknown tool {tool}"}
        args = {k: v for k, v in args.items() if v not in (None, "")}
        try:
            for o in self.overrides:
                if o["tool"] == tool and all(norm(args.get(k, "")) == norm(v) for k, v in o["args"].items()):
                    r = o["response"]
                    return apply(handler(**args), r) if isinstance(r, dict) and r.get("$baseline") else copy.deepcopy(r)
            return handler(**args)
        except (TypeError, ValueError) as e:
            return {"error": f"bad arguments for {tool}: {e}"}

    # Baseline answers from world.json.

    def _get_dag_run(self, dag_id, ds):
        name, dag = find("dags", dag_id)
        if not dag:
            return {"error": f"DAG {dag_id} not found"}
        return {"dag_id": name, "ds": ds, "state": "success", "run_type": "scheduled",
                "tasks": [{"task_id": t, "state": "success"} for t in dag["tasks"]]}

    def _get_task_log(self, dag_id, task_id, ds):
        name, dag = find("dags", dag_id)
        if not dag or task_id not in dag["tasks"]:
            return {"error": f"task {dag_id}.{task_id} not found"}
        return {"lines": [f"INFO - Running {task_id} for ds {ds}", "INFO - Task exited with return code 0", "INFO - Task succeeded"]}

    def _get_dag_config(self, dag_id):
        name, dag = find("dags", dag_id)
        return {"dag_id": name, **copy.deepcopy(dag)} if dag else {"error": f"DAG {dag_id} not found"}

    def _get_job_error(self, job_id):
        return {"error": f"no failed BigQuery job with id {job_id}"}

    def _get_table_schema(self, table):
        name, t = find("tables", table)
        if not t:
            return {"error": f"table {table} not found"}
        return {"table": name, "partitioning": t["partitioning"], "columns": copy.deepcopy(t["columns"])}

    def _read_gcs_object(self, path):
        for obj, table in WORLD["landing"]["schema_objects"].items():
            if norm(obj) == norm(path):
                return {"path": obj, "columns": self._get_table_schema(table)["columns"]}
        if any(norm(o["name"]) == norm(path) for o in self._objects()):
            return {"path": path, "note": "binary data file; inspect the loaded table instead"}
        return {"error": f"object {path} not found"}

    def _get_source_columns(self, source):
        name, s = find("sources", source)
        return {"source": name, **{k: copy.deepcopy(v) for k, v in s.items() if k != "samples"}} if s else {"error": f"source {source} not found"}

    def _sample_values(self, target, column, ds=None):
        name, entry = find("tables", target)
        if not entry:
            name, entry = find("sources", target)
        if not entry:
            return {"error": f"{target} not found"}
        values = entry.get("samples", {}).get(column)
        return {"target": name, "column": column, "values": values or [], **({} if values else {"note": "nothing notable"})}

    def _get_partition_stats(self, table, ds):
        name, t = find("tables", table)
        if not t:
            return {"error": f"table {table} not found"}
        rows = t["typical_rows_per_day"]
        day_after = (date.fromisoformat(norm(ds)) + timedelta(days=1)).isoformat()
        return {"table": name, "ds": norm(ds), "partition_exists": True, "row_count": rows, "distinct_keys": rows,
                "key_column": t["key"], "last_modified": f"{day_after}T09:05:00Z"}

    def _objects(self):
        """Daily landing objects for the four days up to the ticket's ds, then the incident's gcs changes."""
        bucket, objects = WORLD["landing"]["bucket"], []
        for back in range(3, -1, -1):
            day = date.fromisoformat(self.ds) - timedelta(days=back)
            for entity, patterns in WORLD["landing"]["objects_per_day"].items():
                for p in patterns:
                    name = f"{bucket}/" + p.replace("<ds>", day.isoformat()).replace("<ds_nodash>", day.strftime("%Y%m%d"))
                    if "<hh>" in name:  # hourly entities: one entry per day folder
                        name, note = name.split("hour=<hh>")[0], name.split("(")[-1].rstrip(")")
                        objects.append({"name": name, "note": f"24 hour= folders, {note}"})
                    else:
                        arrival = WORLD["landing"]["typical_arrival_utc"].get(entity, "06:00")[:5]
                        objects.append({"name": name, "updated": f"{day + timedelta(days=1)}T{arrival}:00Z", "size": 18_400_000})
        removed = {norm(r) for r in self.gcs.get("remove", [])}
        added = {norm(a["name"]): a for a in self.gcs.get("add", [])}
        return [o for o in objects if norm(o["name"]) not in removed | set(added)] + list(added.values())

    def _list_gcs_objects(self, prefix):
        found = [o for o in self._objects() if norm(o["name"]).startswith(norm(prefix))]
        return {"prefix": prefix, "objects": sorted(found, key=lambda o: o["name"])}

    def _get_quota_usage(self, ds=None):
        return copy.deepcopy(WORLD["quota"])

    def _get_dq_results(self, ds):
        return {"ds": norm(ds), "checks": [{"check_id": c["check_id"], "status": "PASSED", "measured_pct": c["typical_pct"],
                                            "threshold_pct": c["threshold_pct"], "rule": c["rule"], "table": c["table"]}
                                           for c in WORLD["dq_checks"]]}

    def _get_credential_status(self, name):
        key, c = find("credentials", name)
        return {"name": key, **copy.deepcopy(c)} if c else {"error": f"credential {name} not found"}

    def _get_connection_status(self, conn_id):
        key, c = find("connections", conn_id)
        return {"conn_id": key, **copy.deepcopy(c)} if c else {"error": f"connection {conn_id} not found"}

    def _get_erp_job_history(self, job_name):
        key, j = find("erp_jobs", job_name)
        return {"job_name": key, **copy.deepcopy(j)} if j else {"error": f"ERP job {job_name} not found"}
