# Runbook: GCP credentials expired

**Symptom:** tasks fail with `invalid_grant`, `Invalid JWT Signature` or `Request had invalid authentication credentials`. Several DAGs that share a connection often fail together.
**Likely cause:** the service account key behind an Airflow connection expired or was disabled. In `bcf-analytics`, keys expire after 90 days (organisation policy).

1. Find the Airflow connection the failing tasks use, and its service account.
2. Check the service account's keys: which are expired or disabled.
3. Create a new key for the service account. Never paste key material into a ticket or a chat.
4. Store the new key as a new version of the connection's secret in Secret Manager.
5. Make sure the connection really uses the new secret version: check how it references the secret.
6. Re-run the failed tasks and confirm they authenticate.
7. Disable, then delete, the expired key.

SQL Server logins are not covered here: the DBA team owns them (see the escalation policy).
