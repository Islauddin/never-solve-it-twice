# Bramblecote Foods ERP data pipeline: overview

Bramblecote Foods is a food and beverage wholesaler: the US parent is company code 1000, the German subsidiary Bramblecote GmbH is company code 2000. This document describes how ERP data reaches BigQuery and the dashboards. Times are UTC unless stated otherwise.

## Systems

| System | Details |
|---|---|
| ERP | SQL Server 2019, database `BCF_ERP`. Primary `erp-sql01.bcf.internal`. A read-only availability-group replica, `erp-sql02`, is reached through the listener `erp-ag-listener.bcf.internal`. ERP `DATETIME` columns hold the server's local time (US Central). |
| Network | GCP reaches the data centre over the Cloud VPN tunnel `vpn-erp-dc1`. |
| Landing | GCS bucket `gs://bcf-erp-landing/`: one prefix per entity, one folder per day (`dt=YYYY-MM-DD/`). The schema files that loads pass to BigQuery live under `_schemas/`. |
| Warehouse | BigQuery project `bcf-analytics`. `erp_raw`: data as extracted, partitioned by `dt`. `erp_curated`: modelled tables and mapping tables. `reporting`: the marts behind the dashboards. |
| Orchestration | Cloud Composer (Airflow 2) environment `bcf-composer-prod`. |
| Dashboards | Looker Studio: Daily Revenue, Orders, Inventory Health. |

## DAGs

| DAG | Schedule (UTC) | What it does |
|---|---|---|
| `erp_orders_daily` | 06:00 | Extracts orders and order lines to Parquet; loads `erp_raw.orders` and `erp_raw.order_lines` |
| `erp_customers_daily` | 06:30 | Extracts the customer master (a full snapshot) and loads `erp_raw.customers` |
| `erp_invoices_daily` | 07:00 | Extracts invoices and credit notes to CSV; loads `erp_raw.invoices` and `erp_raw.credit_notes` |
| `erp_inventory_snapshot` | 08:00 | Waits for the ERP's nightly inventory export in GCS, loads `erp_raw.inventory_snapshots`, refreshes `reporting.inventory_health` |
| `erp_shipments_hourly` | :15 past every hour | Loads carrier shipment files into `erp_raw.shipments` |
| `carrier_events_hourly` | :45 past every hour | Loads carrier tracking-event files into `erp_raw.carrier_events` |
| `erp_curated_build` | 09:00 | Waits for the ERP loads, builds the `erp_curated` tables, runs the data-quality checks |
| `finance_revenue_mart` | 10:00 | Waits for `erp_curated_build`, builds `reporting.daily_revenue` |

Each DAG run covers one day of data, its `ds`, and runs the day after it.

## Connections and credentials

| Airflow connection | Used for |
|---|---|
| `mssql_erp` | ERP extracts |
| `mssql_erp_ro` | The read-only replica, for reporting queries |
| `gcp_erp_loader` | ERP loads into `erp_raw` |
| `gcp_transform` | `erp_curated_build` |
| `gcp_reporting` | `finance_revenue_mart` |
| `gcp_carrier_ingest` | The hourly carrier loads |

Each GCP connection uses its own service account, whose key file is kept in Secret Manager. The extracts log in to SQL Server as `svc_erp_extract`; its password is also in Secret Manager.

## Service levels

| Data | Ready by |
|---|---|
| `erp_raw` daily loads | 09:00 |
| `erp_curated` | 10:00 |
| `reporting.daily_revenue` | 11:00 |
| `reporting.inventory_health` | 12:00 |

## Owners

| Team | Owns |
|---|---|
| Data Platform | Composer, BigQuery, GCS; runs the on-call rota |
| Finance Analytics | Revenue data and `reporting.daily_revenue` (data owner) |
| Supply Chain Ops | Inventory data (data owner) |
| ERP application team | ERP schema, views and exports |
| DBA team | SQL Server instances, logins and maintenance |
| Network team | VPN and connectivity |
