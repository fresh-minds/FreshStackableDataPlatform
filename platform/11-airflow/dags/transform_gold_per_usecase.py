"""DAG-aanroeper — gold_<uc>_<name> voor alle actieve use-cases.

Genereert één DAG per use-case in gold_factory.ACTIVE_USE_CASES (nu leeg).
Elke DAG triggert pas wanneer ALLE benodigde silver-Datasets vers zijn.
Zie docs/adr/0007-airflow-pipeline-architecture.md.
"""

from __future__ import annotations

from gold_factory import build_all_gold_dags

for dag_id, dag in build_all_gold_dags().items():
    globals()[dag_id] = dag
