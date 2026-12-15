"""DAG-aanroeper — silver_<domain> per bron in de YAML-registry.

Genereert één DAG per bron in platform/11-airflow/sources/ (nu leeg).
Elke DAG:
  - Schedule: bronze-Dataset van die bron
  - Body: Cosmos genereert taak per dbt-staging-model met dat tag
  - Output: silver-Dataset (triggert gold-DAGs)

Zie docs/adr/0007-airflow-pipeline-architecture.md.
"""

from __future__ import annotations

from silver_factory import build_all_silver_dags

# Cosmos vereist dat DAG-objecten op module-niveau bestaan.
# globals().update() registreert ze bij Airflow's DagBag.
for dag_id, dag in build_all_silver_dags().items():
    globals()[dag_id] = dag
