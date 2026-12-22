# Runbook: Source file late or missing, partition not loaded

**Symptom:** a daily partition is missing, or a dashboard still shows the previous day. The DAG can still show success when a sensor was skipped.
**Likely cause:** the source file reached GCS after the DAG stopped waiting for it, or it never arrived.

1. Check the DAG run for the date (`ds`). A sensor that times out with `soft_fail` is marked skipped, the tasks after it are skipped too, and the run can still show success.
2. Read the sensor's log: note the exact path it waited for and when it gave up.
3. List the landing prefix for the date. Compare the object's path and update time with what the sensor expected.
4. If the file is there now, clear the sensor and its downstream tasks for that `ds` so the load runs. If it is still missing, contact whoever produces the file.
5. Check the partition's row count against recent days, and that dependent reports refreshed.
6. If the file is late again and again, find out why the producer is late before changing the sensor.

**Escalate** to the file's producer if the file is still missing after the SLA.
