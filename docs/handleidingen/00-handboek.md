# Handboek — UWV Referentie Data- en Analyseplatform per rol

**Eén gebundeld handboek met alle rollen.**

> Dit document bundelt alle per-rol handleidingen achter elkaar. Voor het
> delen met één specifieke gebruiker is de aparte rol-handleiding vaak
> handiger; dit handboek is bedoeld voor distributie naar het hele team,
> bibliotheek-archief, of als training-materiaal.

---

Dit is de gebruikersdocumentatie van het UWV Referentie Data- en Analyseplatform,
opgesplitst per rol. Elke rol heeft zijn eigen handleiding met:

1. **Inloggen, MFA & applicaties** — hoe je begint
2. **Welke data je wel en niet ziet** — catalogs, schemas, kolom-maskers, rij-filters
3. **Dagelijkse workflows met voorbeelden** — concrete scenario's, queries, dashboards
4. **Hulp, fouten & escalatie** — wat te doen bij problemen

> **Belangrijk.** Dit platform is een **fictieve, illustratieve referentie-implementatie**.
> Alle datasets zijn synthetisch (alleen 9-prefix BSN's, `meta.synthetic: true`).
> De handleidingen beschrijven hoe het platform *werkt*, niet hoe productie-UWV werkt.
> Productie-installaties verwijzen naar dit document als blauwdruk, niet als procedure.

---

--8<-- "_snippets/url-modes.md"

## Overzicht van rollen

Het platform onderscheidt **3 menselijke rollen** + **1 systeemrol**, gemodelleerd
in [`infrastructure/helm/keycloak/realm-uwv.json`](../../infrastructure/helm/keycloak/realm-uwv.json)
en [`opa-policies-src/data/uwv_role_mappings.json`](../../opa-policies-src/data/uwv_role_mappings.json).

### Technische rollen (platform-team)

1. **Data-steward** — datakwaliteit, governance, lineage, sensitive-review
2. **Data-engineer** — pipelines, ingestion, transformaties, JIT op bronze
3. **Platform-admin** — cluster, security, break-glass, incident-respons

### Systeemrol

4. **Smoketest** — service-account voor automated tests + dbt-runs (geen mens)

---

## Eén gebundeld handboek

Voor distributie of offline lezen is er een **gebundeld handboek** met alle
rollen achter elkaar:

- Markdown: [00-handboek.md](00-handboek.md)
- Word (.docx): `UWV_Platform_Handboek_per_rol.docx` in de hoofdmap

---

## Veelgebruikte begrippen

| Term | Uitleg |
|---|---|
| **Catalog** | Trino-namespace die overeenkomt met een datazone: `bronze`, `silver`, `gold`, `sensitive`, `sandbox`. |
| **Schema** | Domein binnen een catalog, bv. `silver.<domein>` of `gold.<use-case>`. |
| **OPA** | Open Policy Agent — bepaalt bij elke query wie wat mag zien. |
| **Doelbinding** | De wettelijke taak waarvoor data verwerkt mag worden. Toegang vereist een geldig doel. |
| **PII** | Persoonlijk Identificeerbare Informatie (BSN, naam, geboortedatum, adres). |
| **Pseudonimisering** | Vervangen van BSN door een hash + zout — niet herleidbaar zonder sleutel. |
| **Sensitive Vault** | Aparte catalog voor bijzondere persoonsgegevens (art. 9 AVG). |
| **Mart** | Eindproduct van dbt: een tabel/view klaar voor consumptie in `gold.*`. |
| **JIT-toegang** | Just-in-time: tijdelijke verhoogde rechten met audit-log, alleen op aanvraag. |
| **Break-glass** | Noodprocedure: admin-toegang die altijd gelogd en achteraf gereviewd wordt. |

---

## Zes regels die voor iedereen gelden

1. **Doelbinding eerst** — gebruik data alleen voor de taak waarvoor je rol toegang heeft.
2. **Niets is "zomaar"** — elke query wordt gelogd, elke toegang is herleidbaar.
3. **Mens beslist** — algoritmes geven advies, jij neemt het besluit.
4. **Bij twijfel niet doen** — vraag eerst de data-steward of platform-admin.
5. **Geen schermafbeeldingen van persoonsgegevens** — ook niet voor bug-rapporten.
6. **Geen wachtwoorden delen** — ook niet "even snel" met collega's.

---

## Eerste hulp

Werkt iets niet? In deze volgorde:

1. **Lees** de sectie *Hulp, fouten & escalatie* in jouw rol-handleiding.
2. **Vraag** een collega met dezelfde rol.
3. **Mail** de data-steward (`data.steward@uwv-platform.local:8443`).
4. **Voor incidenten** (rare meldingen, plotse toegang verloren, vermoede inbreuk):
   bel de platform-admin direct, niet via e-mail.


---

## Handleiding — Data-steward

> Rol-key: `data_steward` · Domein: Datakwaliteit & governance · Risiconiveau toegang: hoog (PII voor DQ-controle)

Deze handleiding is voor **data-stewards**. Jij bent de spil tussen
data-engineers (die pipelines bouwen) en eindgebruikers (die data
gebruiken). Je zorgt voor kwaliteit, lineage, eigenaarschap en juiste
classificatie. Je ziet PII voor controledoeleinden, **niet** medische data.

---


## 1. Wat doet jouw rol?

Je bewaakt de governance van het platform. Je gebruikt het platform om:

- Datakwaliteit te bewaken (dbt-tests, OpenMetadata-profiler)
- Eigenaarschap, classificaties en doelbindingen actueel te houden
- Lineage te valideren (van bron tot dashboard)
- Glossary (CGM-begrippen) te onderhouden
- Sensitive-queries (4-eyes data-access-grants) te reviewen
- Eindgebruikers te helpen bij begrip en interpretatie van data

---

## 2. Inloggen, MFA & applicaties

| Applicatie | Wat doe je daar? | URL |
|---|---|---|
| **OpenMetadata** | Hoofdwerkplek: catalog, glossary, classificaties, profiler, lineage | https://openmetadata.uwv-platform.local:8443 |
| **Apache Superset** | Dashboards reviewen, ownership-overzichten | https://superset.uwv-platform.local:8443 |
| **Apache Airflow** | DQ-DAGs draaien | https://airflow.uwv-platform.local:8443 |
| **OpenSearch (Kibana-achtig)** | OPA-decision-logs reviewen | https://opensearch.uwv-platform.local:8443/logs |
| **dbt CLI / docs** | dbt-tests + lineage-docs | lokaal of via VS Code remote |

---

## 3. Welke data zie je wel en niet?

### 3.1 Catalogs

| Catalog | Toegang | Doel |
|---|---|---|
| `bronze` | **Ja** (kwaliteitscontrole) | Vergelijken bron met silver |
| `silver` | **Ja** | DQ-bewaking, profiler |
| `gold` | **Ja** | Validatie van marts |
| `sensitive` | **Nee** | Niet jouw doel — alleen via 4-eyes data-access-grant + admin |
| `sandbox` | **Nee** | Onderzoekszone (gepseudonimiseerd) |

### 3.2 Welke kolommen?

PII (BSN, naam, IBAN) zie je **volledig** voor DQ-controle. Medisch
(`diagnose`, `icd10`) zie je **niet** — daarvoor heb je geen doel.

> **Vuistregel.** Je hebt PII-toegang om datakwaliteit te valideren, niet om
> dossiers te lezen. Steekproeven, niet bulk-exports.

### 3.3 Doelbindingen

Purposes: **"sturingsinfo"** en **"kwaliteitscontrole"**. Sommige
doel-specifieke marts zijn voor jou alleen vanuit
kwaliteitscontrole-perspectief beschikbaar.

---

## 4. Dagelijkse workflows met voorbeelden

### 4.1 Workflow A — Dagstart: DQ-overzicht

1. Open **OpenMetadata** → **Quality** → **Test Suites**.
2. Bekijk welke dbt-tests vannacht faalden (rood).
3. Per fout: klik door naar de testbeschrijving + de records die faalden.

Of via Trino:

```sql
SELECT
  test_name,
  failures,
  last_run
FROM   gold.<dq-schema>.test_resultaten_daily
WHERE  status = 'failed'
ORDER  BY last_run DESC;
```

### 4.2 Workflow B — Profiler-vlag uitzoeken

**Scenario.** OpenMetadata toont rood vlag op `silver.wia.aanvraag.regio`:
"5% NULL, vorige week 0.2%". Je gaat onderzoeken.

```sql
-- Hoeveel NULL?
SELECT
  date_trunc('day', aanvraag_datum) AS dag,
  100.0 * SUM(CASE WHEN regio IS NULL THEN 1 ELSE 0 END) / COUNT(*) AS null_pct
FROM   silver.wia.aanvraag
WHERE  aanvraag_datum >= CURRENT_DATE - INTERVAL '14' DAY
GROUP  BY 1
ORDER  BY 1;
```

Vermoeden: ingestion-issue. Je escaleert naar de data-engineer.

### 4.3 Workflow C — Sensitive-review

**Dagelijks om 9:00.** Open OpenSearch / OPA decision-log:

```
filter: catalog="sensitive" AND user_role="data_engineer"
       AND timestamp >= "yesterday"
```

Bekijk per query: doel, tijdstip, gebruiker, kolommen. Vraag bij twijfel
de arbeidsdeskundige om context. Anomalieën meld je bij platform-admin.

### 4.4 Workflow D — Eigenaarschap actueel houden

1. Open OpenMetadata → **Governance** → **Ownership Coverage**.
2. Filter op tabellen zonder eigenaar.
3. Per tabel: vraag het domein-team wie de eigenaar wordt.
4. Leg vast in OpenMetadata.

### 4.5 Workflow E — Glossary-term toevoegen

**Scenario.** Het beleidsteam introduceert begrip "Voorschot-WIA-gehalte".

1. Open OpenMetadata → **Glossary** → **CGM**.
2. Voeg term toe: definitie, eigenaar, gerelateerd aan welke kolommen.
3. Koppel de term aan `silver.wia.voorschot.bedrag`.
4. Communiceer naar gebruikers (e-mail of dashboard-update).

### 4.6 Workflow F — Lineage valideren

```sql
-- Welke marts hangen van silver.wia.aanvraag?
SELECT downstream_table
FROM   metadata.lineage
WHERE  upstream_table = 'silver.wia.aanvraag';
```

Of in OpenMetadata: klik **Lineage** op `silver.wia.aanvraag` en zie alle
downstream-marts en dashboards.

### 4.7 Workflow G — DPIA-evidence verzamelen

Voor periodieke audits exporteer je:

- OPA-test-resultaten (`make opa-test`, 23/23 PASS)
- OpenMetadata classifications-export
- dbt-test-history van de laatste 30 dagen
- Decision-log statistieken

Zie [`docs/runbook.md` § 10](../runbook.md) voor de volledige procedure.

---

## 5. Verantwoordelijkheden in volgorde van prioriteit

1. **Kwaliteit van productie-zones** (silver/gold) — fouten hier raken besluiten.
2. **Sensitive-review** — dagelijks, 1e taak van de ochtend.
3. **Eigenaarschap-coverage** — > 95% van datasets moet een eigenaar hebben.
4. **DPIA-evidence** — actueel en toegankelijk voor toezichthouders.
5. **Glossary-onderhoud** — gebruikers moeten begrippen kunnen vinden.

---

## 6. Hulp, fouten & escalatie

| Probleem | Wat doe je? |
|---|---|
| dbt-test faalt structureel | Pair met data-engineer; los root-cause op, niet alleen test |
| Eigenaarschap-gap > 5% | Maak escalatielijst voor domein-leads |
| Sensitive-query buiten patroon | Bel platform-admin + arbeidsdeskundige (niet via mail) |
| Profiler-piek (NULL/duplicaten) | Open ticket bij data-engineer; flag in Slack `#dq-alerts` |
| Eindgebruiker vraagt access | Verwijs naar role-aanvraagprocedure (out-of-platform) |

| Probleem | Contact |
|---|---|
| Pipeline-issue | Data-engineer |
| Cluster-issue | Platform-admin |
| Beleid/wettelijke vraag | Data Office / privacy-officer |

---

## 7. Wat je nooit doet

- Een sensitive-query bekijken om "interessante cases" te vinden.
- PII-data exporteren naar je laptop voor DQ-werk — werk altijd in Trino.
- Een dbt-test "even disable-en" om een release te halen — los root-cause op.
- Eigenaarschap aan jezelf toewijzen voor alle datasets — eigenaar is het domein-team.

---

**Vorige:** [README.md](README.md) ·
**Volgende:** [10-data-engineer.md](10-data-engineer.md) ·
**Index:** [README.md](README.md)

---

## Handleiding — Data-engineer

> Rol-key: `data_engineer` · Domein: Data-pipelines & ingestion · Risiconiveau toegang: hoog (PII in bronze, JIT)

Deze handleiding is voor **data-engineers** die pipelines bouwen en
beheren. Je hebt **JIT-toegang** (just-in-time) tot `bronze.*` voor
debug-doeleinden — niet voor permanent gebruik. Je bouwt NiFi-flows,
Spark-jobs, dbt-modellen en Airflow-DAGs.

---


## 1. Wat doet jouw rol?

Je bouwt en onderhoudt de datastromen van bron tot mart. Je gebruikt het
platform om:

- Brondata via NiFi naar Kafka te krijgen
- Spark Structured Streaming jobs te draaien (Kafka → Delta op MinIO)
- dbt-modellen te bouwen (`silver.*` → `gold.*`)
- Airflow-DAGs voor batch en onderhoud te schedulen
- DQ-tests in te bouwen
- Bronze-data te debuggen wanneer nodig

---

## 2. Inloggen, MFA & applicaties

| Applicatie | Wat doe je daar? | URL |
|---|---|---|
| **Apache Airflow** | DAGs maken, runs monitoren | https://airflow.uwv-platform.local:8443 |
| **dbt CLI** | Lokaal of in CI | terminal |
| **kubectl + k9s** | Spark-jobs, pod-status, Hive Metastore | terminal |
| **Apache Superset** | Eigen build-dashboards reviewen | https://superset.uwv-platform.local:8443 |
| **OpenMetadata** | Service-config, lineage publishing | https://openmetadata.uwv-platform.local:8443 |
| **MinIO Console** | Bucket-debugging | https://minio.uwv-platform.local:8443 |

- NiFi-flows worden as-code beheerd in `nifi-flows/templates/` en geïmporteerd via `kubectl port-forward` (zie `nifi-flows/templates/delta/README.md`).
- dbt en Airflow benaderen Trino in-cluster; voor ad-hoc debug: `kubectl -n uwv-platform port-forward svc/uwv-trino-coordinator 8443:8443`.

---

## 3. Welke data zie je wel en niet?

### 3.1 Catalogs

| Catalog | Toegang | Hoe? |
|---|---|---|
| `bronze` | **JIT** — moet aanvragen | Via Trino, alleen na ticket-id in PR/PR-comment |
| `silver`, `gold` | **Indirect** — via dbt-runs en CI | Niet direct queryen voor business-doel |
| `sensitive`, `sandbox` | **Nee** | Alleen via een data-access-grant |

### 3.2 JIT-procedure

1. Ticket aanmaken in tracker (Linear/Jira) met **doel** en **scope**.
2. Platform-admin keurt goed; rol wordt 4 uur geactiveerd voor jouw account.
3. Jouw queries worden gelogd. Na 4 uur deactiveert toegang automatisch.
4. Voeg ticket-id toe als comment bij elke query (`-- TICKET-1234`).

### 3.3 Welke kolommen?

In `bronze.uwv.*`: alles ruw — inclusief BSN, naam, IBAN. Wees uiterst
zuinig: **kijk niet meer dan nodig**.

---

## 4. Dagelijkse workflows met voorbeelden

### 4.1 Workflow A — Nieuwe bron toevoegen

**Scenario.** Beleid vraagt om data van een nieuw bronsysteem `xyz`.

1. **Ontwerp**: schrijf een mini-spec voor de use-case (entiteiten, classificatie, doelbinding, bewaartermijn).
2. **NiFi-flow**: kopieer template `nifi-flows/templates/delta/source-xyz/` aan, pas processors aan.
3. **Kafka-topic**: definieer `uwv.xyz.event` in `platform/06-kafka/topics.yaml`.
4. **Spark-job** (optioneel): voeg een `SparkApplication` toe; lees `TABLE_FORMAT` uit env (zie `platform/08-spark/README.md`).
5. **Schema in HMS**: `CREATE TABLE bronze.uwv.xyz_events (...) USING DELTA LOCATION 's3a://uwv-bronze/xyz/'`.
6. **dbt-stg**: `dbt/models/staging/stg_xyz.sql` met basisvalidatie.
7. **OPA-update**: voeg purpose toe in `data/uwv_role_mappings.json::resource_purposes`.
8. **OpenMetadata**: voeg service-config toe (auto-discovery).
9. **CI**: `make opa-test`, `dbt parse`, smoke tests.
10. **PR review** door data-steward + platform-admin.

### 4.2 Workflow B — dbt-model maken

```sql
-- dbt/models/marts/uc_xyz/mart_xyz_daily.sql
{{ config(
    materialized = 'table',
    table_format = table_format_properties()['table_format']
) }}

WITH src AS (
    SELECT * FROM {{ ref('stg_xyz') }}
)
SELECT
    date_trunc('day', event_ts) AS dag,
    COUNT(*)                    AS aantal,
    AVG(value)                  AS gem_value
FROM src
GROUP BY 1
```

Met `schema.yml`:

```yaml
version: 2
models:
  - name: mart_xyz_daily
    meta:
      eigenaar: data.steward@uwv-platform.local:8443
      domain: xyz
      legal_basis: art_6_1e
      doelbinding: [sturingsinfo]
      bewaartermijn_jaren: 7
      pii_kolommen: []
    columns:
      - name: dag
        tests: [not_null]
      - name: aantal
        tests: [not_null]
```

Run: `dbt run --select mart_xyz_daily && dbt test --select mart_xyz_daily`.

### 4.3 Workflow C — Streaming-job debuggen

**Scenario.** Spark-job hangt in `streaming-bronze`.

1. `kubectl get sparkapp -n uwv-platform`
2. `kubectl logs -n uwv-platform <driver-pod>`
3. Spark UI port-forwarden:
   ```bash
   kubectl port-forward -n uwv-platform svc/spark-streaming-ui 4040:4040
   ```
   Open http://localhost:4040
4. Checkpoint-bucket inspecteren via MinIO Console: `s3://uwv-checkpoints/<job>/`
5. Zie [`docs/runbook.md` § 4.3](../runbook.md) voor scenario-stappen.

### 4.4 Workflow D — Pipeline-falen patchen

```bash
# Lokaal testen
make doctor                       # cluster-health
dbt parse --target dev
dbt build --select +mart_failed   # bouw upstream tot en met deze

# Naar cluster
kubectl apply -f platform/08-spark/apps/streaming-bronze-fixed.yaml
```

### 4.5 Workflow E — Onderhoud-DAG (compaction/vacuum)

Airflow-DAG `lakehouse_maintenance` draait dagelijks. Format-aware:

- Delta: `OPTIMIZE` + `VACUUM`
- Iceberg: `expire_snapshots` + `rewrite_data_files`

Bij falen: bekijk de Airflow-task-log; meestal is het MinIO disk-druk of
Hive-metastore lock.

### 4.6 Workflow F — JIT-aanvraag voor bronze

Stel: een dbt-test faalt met `IBAN format invalid`. Je wilt zien hoe de
ruwe IBAN binnenkomt vanuit bronze.

1. Open ticket: "TICKET-1234: debug iban-validatie in bronze, bronze toegang 4u"
2. Platform-admin keurt goed
3. Query met ticket-id:
   ```sql
   -- TICKET-1234
   SELECT iban, COUNT(*)
   FROM   bronze.uwv.wia_aanvraag_raw
   WHERE  ingest_dag = CURRENT_DATE
   GROUP  BY iban
   LIMIT  20;
   ```
4. Los root-cause op, deploy fix, sluit ticket. Toegang verloopt automatisch.

---

## 5. Code- en deploy-discipline

- **Geen `latest`-tags.** Pin altijd image-versies; release-pinning in `infrastructure/stackablectl/release.yaml`.
- **Geen plaintext secrets.** Gebruik Stackable secret-operator + Vault (productie).
- **Eén ADR per architectuurkeuze.** Zie `docs/adr/` voor format.
- **Format-agnostisch.** Geen hardcoded `delta` of `iceberg` buiten de switch-points (zie [docs/architecture.md § 4](../architecture.md)).
- **CI moet groen.** PR's met rode CI worden niet gereviewd.

---

## 6. Hulp, fouten & escalatie

| Probleem | Contact |
|---|---|
| Cluster down | Platform-admin (telefonisch) |
| OPA-policy verandering | Pair met platform-admin + data-steward |
| Schema-mismatch in bronze | Bron-eigenaar (UWV-zijde) |
| Productie-incident | Volg [`docs/runbook.md` § 4](../runbook.md) |

| Foutmelding | Actie |
|---|---|
| `Hive metastore connection refused` | `kubectl get hivecluster -A`; restart als nodig |
| `dbt test failed: bsn_valid` | Synthetische generator faalt? Of echte ingestion-fout? |
| `OPA bundle out of date` | `scripts/build-opa-bundle.sh && kubectl apply -f platform/10-opa/` |

---

## 7. Wat je nooit doet

- Permanente toegang tot `bronze.*` activeren — JIT, altijd JIT.
- Productie-data downloaden naar je laptop voor lokaal werk.
- Een Spark-job zonder unit-tests in productie deployen.
- Wijzigingen in `platform-config.yaml::table_format` zonder ADR.
- Direct `kubectl edit` op productie-CRDs — alles via PR + GitOps.

---

**Vorige:** [09-data-steward.md](09-data-steward.md) ·
**Volgende:** [11-platform-admin.md](11-platform-admin.md) ·
**Index:** [README.md](README.md)

---

## Handleiding — Platform-admin

> Rol-key: `platform_admin` · Domein: Cluster + security · Risiconiveau toegang: maximaal (break-glass)

Deze handleiding is voor **platform-admins**. Je hebt break-glass-toegang
tot **alle catalogs**, inclusief `sensitive` en `sandbox`. Je rol is **niet
voor day-to-day werk** — je bent er voor incidenten, structurele wijzigingen
en governance van het platform zelf. **Elke break-glass-actie wordt gelogd
en achteraf gereviewd.**

---


## 1. Wat doet jouw rol?

Je bent eindverantwoordelijk voor de werking en veiligheid van het
platform. Je gebruikt het platform om:

- Cluster-incidenten op te lossen
- Toegang en rollen te beheren in Keycloak
- OPA-policies te beoordelen en te deployen
- Backups en restores uit te voeren
- Compliance-evidence te exporteren
- JIT-aanvragen van data-engineers goed te keuren
- Structurele wijzigingen (architectuur, ADR's, security) te begeleiden

---

## 2. Inloggen, MFA & applicaties

| Applicatie | Wat doe je daar? | URL |
|---|---|---|
| **Keycloak Admin** | Rolbeheer, gebruikers, MFA-policies | https://keycloak.uwv-platform.local:8443/admin |
| **kubectl + k9s** | Alle clusters, alle pods | terminal |
| **Apache Airflow** | Maintenance-DAGs | https://airflow.uwv-platform.local:8443 |
| **OpenSearch / OPA-logs** | Audit-log review | via Vector ingestion |
| **OpenMetadata** | Service-config, governance | https://openmetadata.uwv-platform.local:8443 |
| **Prometheus + Grafana** | Metrics, alerts | https://grafana.uwv-platform.local:8443 |
| **MinIO Console** | Bucket-beheer | https://minio.uwv-platform.local:8443 |

- Trino break-glass queries: `kubectl -n uwv-platform port-forward svc/uwv-trino-coordinator 8443:8443` en dan via DBeaver op `localhost:8443`.

> **MFA verplicht en hardware-gebonden.** Voor productie: WebAuthn-passkey of
> hardware-token (YubiKey). Geen TOTP-app op een mobiel.

---

## 3. Welke data zie je wel en niet?

### 3.1 Catalogs

Je hebt toegang tot **alles**: `bronze`, `silver`, `gold`, `sensitive`,
`sandbox`. Toegang valt onder **break-glass**: elke query staat de
volgende ochtend op het reviewscherm van de data-steward.

> **Vuistregel break-glass.** Doe het alleen voor:
> 1. Incident-respons (productie down, data corrupt)
> 2. Compliance-evidence verzamelen
> 3. Onderhouds-validatie (niet voor begripsmatige queries)
>
> Voor "ik wilde even kijken" gebruik je een eigen non-admin account.

### 3.2 Audit-discipline

Elke break-glass-query begint met een comment:

```sql
-- BREAK-GLASS REASON: incident INC-2026-04-30 / cliënt 999000123 / data corruptie review
SELECT ... FROM sensitive.wajong.dossier WHERE bsn = '999000123';
```

De data-steward valideert de volgende ochtend dat deze comments er zijn.

---

## 4. Dagelijkse workflows met voorbeelden

### 4.1 Workflow A — Cluster-health checken

```bash
# Snelste overview
make doctor

# Per Stackable-laag
kubectl get pods -n uwv-platform
kubectl get pods -n uwv-data
kubectl get pods -n uwv-meta
kubectl get pods -n uwv-monitoring
kubectl get pods -n uwv-auth

# Custom resources
kubectl get trinocluster,kafkacluster,hivecluster,opacluster,airflowcluster,supersetcluster,nificluster -A
```

### 4.2 Workflow B — Nieuwe gebruiker toevoegen

> In productie: gebeurt via SSO-federatie (DigiD/eHerkenning of UWV-AD).
> In deze referentie via Keycloak Admin.

1. Open https://keycloak.uwv-platform.local:8443/admin → realm `uwv` → **Users → Add user**.
2. Vul username, email, voornaam, achternaam.
3. Tab **Credentials** → temporary password.
4. Tab **Role mappings** → wijs de juiste rol toe (één rol per persoon!).
5. Stuur de gebruiker zijn login-link + verzoek MFA in te stellen bij eerste login.

### 4.3 Workflow C — JIT-aanvraag goedkeuren

1. Data-engineer maakt ticket "TICKET-1234: bronze access 4u, doel debug iban".
2. Lees doel + scope. Bij twijfel: bel de data-engineer voor toelichting.
3. Activeer rol via Keycloak (4 uur). In productie: dit gaat via een
   automatiseringsscript dat de mapping in OPA tijdelijk aanpast.
4. Sluit het ticket met je goedkeuring; markeer in audit-log waarom.

### 4.4 Workflow D — OPA-policy deployen

Wijzigingen aan policies gebeuren in `opa-policies-src/`. Process:

```bash
# 1. Test lokaal
make opa-test                     # 23/23 PASS verwacht

# 2. Build bundle
scripts/build-opa-bundle.sh       # rendert ConfigMap

# 3. Deploy
kubectl apply -f platform/10-opa/

# 4. Verifieer
kubectl logs -n uwv-platform <opa-pod>
# en draai smoke test:
tests/smoke/08-opa-decisions.sh
```

> **Pair-review verplicht.** OPA-policies krijgen altijd een tweede paar ogen
> (data-steward of senior platform-engineer) vóór deploy.

### 4.5 Workflow E — Backup uitvoeren

Volgens [`docs/runbook.md` § 5](../runbook.md):

```bash
# MinIO mirror
mc mirror local/uwv-bronze backup-bucket/uwv-bronze/$(date -I)/
mc mirror local/uwv-silver backup-bucket/uwv-silver/$(date -I)/
mc mirror local/uwv-gold backup-bucket/uwv-gold/$(date -I)/
mc mirror local/uwv-sensitive backup-bucket/uwv-sensitive/$(date -I)/

# Postgres dumps (Hive Metastore, Airflow, Superset, OpenMetadata)
for db in hive airflow superset openmetadata; do
  kubectl exec -n uwv-platform postgres-$db-0 -- \
    pg_dump -U $db $db > backups/$db-$(date -I).sql
done

# Keycloak realm export
kubectl exec -n uwv-auth keycloak-0 -- \
  /opt/keycloak/bin/kc.sh export --file /tmp/uwv-realm.json --realm uwv
kubectl cp uwv-auth/keycloak-0:/tmp/uwv-realm.json backups/uwv-realm-$(date -I).json
```

### 4.6 Workflow F — Incident-response (cluster down)

Volgens [`docs/runbook.md` § 4](../runbook.md):

1. **Triage**: `make doctor`, lees recente alerts in Grafana.
2. **Communicatie**: meld incident in Slack `#uwv-incidents`; zet status-page.
3. **Stabilize**: rolling restart van het falende component (`kubectl rollout restart`).
4. **Diagnose**: pod-logs, OPA-decision-log, OpenSearch.
5. **Resolve**: pas patch toe; als infra-niveau, escaleer naar SRE.
6. **Post-mortem**: schrijf binnen 48u een incident-rapport (geen schuldvinger).

### 4.7 Workflow G — Compliance-evidence exporteren

Voor een audit:

```bash
# OPA-tests
make opa-test > evidence/opa-test-$(date -I).log

# OpenMetadata classifications
curl -H "Authorization: Bearer $TOKEN" \
  https://openmetadata.uwv-platform.local:8443/api/v1/tags?fields=classifications \
  > evidence/om-classifications-$(date -I).json

# dbt test history
dbt run --select metadata.dbt_test_results > evidence/dbt-tests-$(date -I).log

# OPA decision-log statistieken
opensearch-curl /uwv-logs-*/_search?q=opa.decision&size=0&_source=false \
  > evidence/opa-decisions-stats-$(date -I).json
```

Zie [`docs/runbook.md` § 10](../runbook.md) voor volledige procedure.

### 4.8 Workflow H — NIS2-meldplicht 24u/72u

Bij ernstig incident:

1. **Binnen 24u**: vroegsignalering bij Nationaal Cyber Security Centrum (NCSC).
2. **Binnen 72u**: officieel incident-rapport met scope, oorzaak, impact, mitigatie.
3. **Binnen 1 maand**: definitief evaluatierapport.

Templates en escalatie-paden: out-of-platform via UWV CISO.

---

## 5. Verantwoordelijkheden

In volgorde van prioriteit:

1. **Beschikbaarheid en integriteit** van het platform.
2. **Toegangs-discipline**: alleen wie het nodig heeft, alleen wat nodig is.
3. **Incident-respons**: snel, gestructureerd, navolgbaar.
4. **Backup en restore**: getest, niet alleen "ingericht".
5. **Compliance-evidence**: actueel, exporteerbaar.
6. **Beleidshygiëne**: ADR's, runbook, dependency-pinning.

---

## 6. Hulp, fouten & escalatie

| Probleem | Contact |
|---|---|
| Productie-incident | Volg runbook + UWV SRE-team |
| Beleidsvraag | UWV CISO + Data Office |
| Wettelijke vraag | Privacy Officer (FG) |
| Burnout / overbelasting | Manager + collega-admin (rol moet redundant zijn!) |

---

## 7. Wat je nooit doet

- Break-glass-toegang gebruiken voor "snelle vragen" — maak een non-admin account.
- Een productie-OPA-policy patchen zonder PR + tweede paar ogen.
- Direct `kubectl edit` op productie-CRDs — altijd via GitOps.
- Een wachtwoord in plaintext doorsturen, ook niet "tijdelijk".
- MFA disable-en voor "even debuggen".
- Nieuwe rollen creëren zonder vermelding in `uwv_role_mappings.json` + ADR.

---

**Vorige:** [10-data-engineer.md](10-data-engineer.md) ·
**Volgende:** [12-smoketest-systeem.md](12-smoketest-systeem.md) ·
**Index:** [README.md](README.md)

---

## Handleiding — Smoketest (systeemrol)

> Rol-key: `smoketest` · Type: **service-account, geen mens** · Risiconiveau toegang: middel

Dit is **geen rol voor mensen**. Het is een service-account voor
geautomatiseerde tests, dbt-runs in CI en smoke tests bij deploy.
Deze handleiding is voor de **platform-admins en data-engineers** die
deze rol configureren en bewaken.

---


## 1. Waar wordt deze rol gebruikt?

- **CI-pipeline** (`ci/github-actions/`) — bij elke PR run je `dbt parse`, `opa test`, smoke tests.
- **Smoke tests** (`scripts/run-smoke-tests.sh`, `tests/smoke/*.sh`) — verifiëren dat het cluster werkt.
- **dbt-runs** in Airflow voor `staging`/`marts` — non-interactief.
- **Geen interactieve gebruikers** — login geweigerd, alleen service-account-flow.

---

## 2. Hoe is deze rol opgezet?

### 2.1 In OPA

```json
"smoketest": {
  "_role_purpose": "Static-auth user voor smoke-tests + dbt-runs.",
  "catalogs": ["bronze", "silver", "gold"],
  "schemas": null,
  "purposes": ["*"],
  "can_see_pii": true,
  "can_see_medical": false,
  "can_see_bankrekening": false,
  "regio_filter": false,
  "break_glass": false
}
```

> **Waarom alle purposes (`*`)?** Smoke tests valideren dat queries
> *technisch* werken. De purposes zijn niet bedoeld als doelbinding maar
> als test-coverage. In productie wordt deze rol **alleen vanuit de CI**
> aangesproken, niet vanaf werkstations.

### 2.2 Authenticatie

Geen password-flow. Het service-account gebruikt:

- **Static OIDC client credentials** (Keycloak `client_credentials`-grant)
- Secret in `Stackable secret-operator` (productie: External Secrets + Vault)

### 2.3 Geen sensitive

`smoketest` heeft **geen** toegang tot `sensitive.*` of `sandbox.*`.

---

## 3. Wat doet deze rol concreet?

### 3.1 dbt-runs

```bash
# In Airflow-DAG of CI
dbt run --target prod --profiles-dir /etc/dbt/profiles
dbt test --target prod
```

Het `profiles.yml` haalt credentials uit env-vars (mounted via secret-operator).

### 3.2 Smoke tests

```bash
# tests/smoke/01-trino-up.sh
trino --user smoketest --catalog gold --execute "SELECT 1"

# tests/smoke/05-dbt-runs.sh
dbt build --select +<mart>

# tests/smoke/08-opa-decisions.sh
# verifieert dat OPA accept/deny correct werkt
```

### 3.3 Testdata laden

Er wordt geen synthetische demo-data meegeleverd. Laad testdata via een
CSV-upload in de portal of door bestanden in `s3a://uwv-raw/<bron>/` te
zetten (zie [runbook § 7](../runbook.md#7-data-herladen)).

---

## 4. Bewaking

### 4.1 Wat moet je monitoren?

| Metric | Verwacht | Alert-threshold |
|---|---|---|
| `smoketest` queries per uur | < 200 | > 500 = mogelijk runaway-job |
| `smoketest` access tot `silver/<domein>/<tabel>` | dagelijks 1-5x | > 50/dag = pipeline-loop |
| Failed auth voor `smoketest` | 0 | > 0 = secret-rotation issue |
| Decision-log entries `smoketest` op `gold.*` | normaal | sudden spike = onderzoeken |

Alerts gaan via Prometheus → AlertManager → Slack `#platform-alerts`.

### 4.2 Periodieke review

Maandelijks (data-steward + platform-admin):

1. Bekijk OPA decision-log voor `smoketest` op productie-zones.
2. Controleer of er **geen** queries zijn met cliënt-specifieke filters
   (`WHERE bsn = '...'`) — dat zou betekenen dat een mens deze rol misbruikt.
3. Verifieer dat secret-rotatie afgelopen periode is uitgevoerd.

---

## 5. Wat te doen bij anomalieën?

### 5.1 Onverwachte spike in smoke-queries

1. Check Airflow voor lopende DAGs — vermoedelijk een retry-loop.
2. Pauzeer de DAG.
3. Onderzoek de fout.
4. Hervat na fix.

### 5.2 `smoketest` doet plotseling sensitive-queries

Dit is **niet** mogelijk volgens OPA-policy: deny default. Als toch:

1. **Direct** smoke-test deactiveren in Keycloak.
2. Onderzoek hoe een sensitive-query überhaupt door OPA kwam.
3. Audit-log van laatste 24u exporteren.
4. Incident melden volgens NIS2-procedure (zie [11-platform-admin.md](11-platform-admin.md) § 4.8).

### 5.3 Failed auth — secret rotation

Als CI-runs failen met `401 Unauthorized` voor `smoketest`:

1. Secret is verlopen of geroteerd zonder propagatie.
2. Vernieuw via secret-operator:
   ```bash
   kubectl annotate secret smoketest-oidc-secret -n uwv-platform \
     stackable.tech/refresh=$(date +%s)
   ```
3. Restart de DAG / smoke-test.

---

## 6. Beveiligingsregels

- **Geen interactief gebruik.** Login als `smoketest` vanaf een werkstation
  is technisch geblokkeerd (geen direct grant).
- **Geen gedeeld secret.** Het OIDC-client-secret komt alleen uit de
  secret-operator; staat **niet** in code, niet in env-files, niet in chats.
- **Roteer per kwartaal** (productie). In dev: bij elke fresh `make bootstrap`.
- **Audit-log = bewijs.** Bij twijfel over wat de rol gedaan heeft, lees
  de log; vraag het niet aan de developers.

---

## 7. Wat je nooit doet

- `smoketest`-credentials gebruiken voor "snel een query" — gebruik je eigen account.
- `smoketest` extra rechten geven om een test te laten slagen — fix de test.
- Een productie-DAG schrijven die `smoketest` als impersonatie van een mens-rol gebruikt.

---

**Vorige:** [11-platform-admin.md](11-platform-admin.md) ·
**Index:** [README.md](README.md)
