{% docs __overview__ %}
# DFU_opensource_usage — Open source is booming in Europe

This dbt project is part of the **DFU_opensource_usage** demo on the Open Data &
Analytics Platform. It answers one question: *how fast is the use of open source
growing in Europe, and where?*

**Data (real, CC0-1.0):** [GitHub Innovation Graph](https://github.com/github/innovationgraph) —
quarterly per-economy counts of developers, repositories, organisations, git
pushes, licenses and programming languages since 2020-Q1.

| Layer | Where | What |
|---|---|---|
| Raw landing | `s3://odap-raw/dfu_opensource_usage/` | CSV exactly as downloaded |
| Bronze | `bronze.dfu_opensource_usage_bronze` | typed Delta tables (`raw_*`) |
| Silver | `silver.dfu_opensource_usage_silver` | `stg_*` conformed models, `int_*` joins, country seed |
| **Gold** | `gold.dfu_opensource_usage_gold` | `mart_oss_*` — consumed by Superset |

Orchestrated end-to-end by the Airflow DAG `DFU_opensource_usage`. Click the
lineage icon (bottom-right) to see the full graph from the bronze sources to
the gold marts.
{% enddocs %}
