"""Check the conditions for inventory reuse using visible symptoms and read-only tools."""
import re
from datetime import date, datetime, timedelta, timezone

DAG = "erp_inventory_snapshot"
PREFIX = "gs://bcf-erp-landing/inventory/"
SENSOR = "wait_for_inventory_file"
RULES = {
    "late": "Reuse only for a skipped sensor and an absent partition when the expected file arrived after timeout. "
            "Rule out this fix if the object path differs.",
    "misfiled": "Reuse only for a skipped sensor and an absent partition when the export arrived on time in a "
                "different folder. Waiting longer cannot repair the path.",
}
VERIFY = "Verify the raw partition and the Inventory Health report for the affected day after recovery."


def _mentioned(day, text, created):
    month = day.strftime("%b")
    number = f"0?{day.day}"
    pattern = rf"\b(?:{day}|{month}[a-z]*\s+{number}|{number}\s+{month}[a-z]*)\b"
    return bool(re.search(pattern, text, re.I) or
                ("yesterday" in text.lower() and day == created.date() - timedelta(days=1)))


def _utc(stamp):
    value = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    if value.tzinfo is None:
        raise ValueError("missing timezone")
    return value.astimezone(timezone.utc)


def inspect_inventory(subject, body, created_at, sim):
    """None means unrelated. An inconclusive finding never authorizes a shortcut."""
    text = subject + "\n" + body
    if not re.search(r"\b(inventory|stock (snapshot|levels?|figures|count))\b", text, re.I):
        return None
    finding = {"kind": "unknown", "reason": "Confirm the data date and ERP export with the producer."}
    try:
        created = _utc(created_at)
        history = sim.call("get_erp_job_history", {"job_name": "INV_SNAPSHOT_EXPORT"})
        runs = [r for r in history["runs"] if re.fullmatch(r"\d{4}-\d\d-\d\d", r["for_ds"])
                and _mentioned(date.fromisoformat(r["for_ds"]), text, created)]
        if len(runs) != 1 or runs[0]["status"] != "Succeeded":
            return finding
        job = runs[0]
        ds = job["for_ds"]
        config = sim.call("get_dag_config", {"dag_id": DAG})
        run = sim.call("get_dag_run", {"dag_id": DAG, "ds": ds})
        tasks = {task["task_id"]: task for task in run["tasks"]}
        sensor = config["task_config"][SENSOR]
        timeout = int(re.search(r"current value: (\d+)\)", sensor["timeout"])[1])
        finding.update(ds=ds, reason="Check the sensor, schedule, skipped tasks and raw partition before reloading.")
        if (config["is_paused"] or config["schedule_utc"] != "0 8 * * *" or not sensor["soft_fail"]
                or run["ds"] != ds or run["run_type"] != "scheduled" or run["state"] != "success"
                or timeout <= 0 or tasks[SENSOR]["duration_s"] != timeout * 3600
                or any(tasks[name]["state"] != "skipped" for name in (SENSOR, "load_inventory", "refresh_inventory_health"))):
            return finding
        raw = sim.call("get_partition_stats", {"table": "erp_raw.inventory_snapshots", "ds": ds})
        if raw["ds"] != ds or raw["partition_exists"] is not False or raw["row_count"] != 0:
            return finding
        start = datetime.fromisoformat(ds).replace(hour=8, tzinfo=timezone.utc) + timedelta(days=1)
        deadline = start + timedelta(hours=timeout)
        expected = sensor["object"].replace("<ds>", ds).replace("<ds_nodash>", ds.replace("-", ""))
        finding.update(expected=expected, cutoff=deadline.isoformat(), dag=DAG, sensor=SENSOR,
                       skipped=list(tasks), partition=raw["table"], load=config["task_config"]["load_inventory"],
                       export_note=job.get("message", ""), reason="Ask ERP to confirm one nonempty export and its location.")
        objects = sim.call("list_gcs_objects", {"prefix": PREFIX})["objects"]
        matches = [o for o in objects if o["name"].rsplit("/", 1)[-1] == expected.rsplit("/", 1)[-1]]
        if len(matches) != 1 or matches[0]["size"] <= 0:
            return finding
        obj = matches[0]
        arrival = _utc(obj["updated"])
        finding.update(actual=obj["name"], arrived=arrival.isoformat(),
                       reason="Export location or timestamps conflict. Confirm the object and run with ERP.")
        if (arrival != _utc(job["finished_utc"]) or job.get("output", obj["name"]) != obj["name"]
                or arrival < start or max(arrival, deadline) > created):
            return finding
        if obj["name"] == expected and arrival > deadline:
            finding.update(kind="late", reason="The file reached the watched folder after the sensor timed out.")
        elif obj["name"] != expected and arrival < deadline and job.get("output") == obj["name"]:
            finding.update(kind="misfiled", reason="The file arrived on time in a different folder. Waiting longer will fail.")
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        # Missing fields, malformed tool replies and naive timestamps are not evidence of a match.
        pass
    return finding


def select_fixes(hits, sources, finding):
    """The local reviewed proposal binds a condition to an exact retrieved memory."""
    allowed, withheld = [], {}
    for hit in hits:
        fid = hit["metadata"]["fix_id"]
        kind = sources[fid]["inventory_kind"]
        if finding is None and not kind:
            allowed.append(hit)
        elif finding and kind in RULES and kind == finding["kind"]:
            allowed.append(hit)
        elif kind in RULES:
            withheld[fid] = RULES[kind]
        elif sources[fid]["family"] == "late_file" or kind:
            withheld[fid] = "No verified inventory condition on the original review."
    return allowed, withheld


def unsafe_wait(finding, actions):
    """Flag affirmative timeout extensions on a confirmed path mismatch for correction."""
    if not finding or finding["kind"] != "misfiled":
        return False
    for action in actions:
        for clause in re.split(r"[.;\n]", action.lower()):
            if re.search(r"\b(do not|don't|never|avoid|without|no need to)\b", clause):
                continue
            if re.search(r"\b(extend|increase|raise|lengthen|bump|double)\b.{0,65}(wait|timeout|sensor|window)"
                         r"|\bwait (longer|another)|\bset\b.{0,40}timeout.{0,12}\d", clause):
                return True
    return False
