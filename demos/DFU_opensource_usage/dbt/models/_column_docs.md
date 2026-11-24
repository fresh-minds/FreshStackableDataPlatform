{# Shared column definitions, reused across bronze sources, silver and gold via doc(). #}

{% docs col_iso2_code %}
ISO 3166-1 alpha-2 code of the economy (e.g. `NL`, `DE`, `FR`). In the raw data `EU` is GitHub's
aggregate for the 27 EU member states.
{% enddocs %}

{% docs col_year %}
Calendar year of the quarter.
{% enddocs %}

{% docs col_quarter %}
Quarter within the year (1–4).
{% enddocs %}

{% docs col_year_quarter %}
Quarter label, e.g. `2024-Q3`.
{% enddocs %}

{% docs col_quarter_start_date %}
First day of the quarter. Use it as the time axis in charts.
{% enddocs %}

{% docs col_developers %}
Developers: GitHub accounts located in the economy with public activity in the quarter
(Innovation Graph metric `developers`).
{% enddocs %}

{% docs col_repositories %}
Repositories with public activity owned by accounts located in the economy in the quarter.
{% enddocs %}

{% docs col_organizations %}
GitHub organisations located in the economy with activity in the quarter.
{% enddocs %}

{% docs col_git_pushes %}
Number of `git push` events by developers located in the economy in the quarter.
{% enddocs %}

{% docs col_num_pushers %}
Distinct developers in the economy who pushed to repositories with this license or language in the quarter.
{% enddocs %}

{% docs col_pushers %}
Distinct developers across the EU27 who pushed in this category in the quarter (sum of `num_pushers`).
{% enddocs %}

{% docs col_spdx_license %}
SPDX license identifier of the repositories pushed to (e.g. `MIT`, `Apache-2.0`, `GPL-3.0`).
{% enddocs %}

{% docs col_license_family %}
License family derived from the SPDX id: `Permissive` (MIT, Apache, BSD, ISC, …), `Copyleft`
(GPL, LGPL, AGPL, MPL, EUPL, EPL, CC-BY-SA), `Other` or `Unspecified`.
{% enddocs %}

{% docs col_language %}
Programming language as detected by GitHub Linguist.
{% enddocs %}

{% docs col_language_type %}
Linguist language type: `programming`, `markup`, `data` or `prose`.
{% enddocs %}

{% docs col_country_name %}
Country name in English.
{% enddocs %}

{% docs col_region %}
UN geoscheme sub-region: Northern, Western, Southern or Eastern Europe.
{% enddocs %}

{% docs col_eu_member %}
`true` for the 27 EU member states (EU27). `false` for the EFTA countries (NO, IS, CH) and the United Kingdom.
{% enddocs %}

{% docs col_population_2024 %}
Population on 1 January 2024 (Eurostat `demo_pjan`, rounded to thousands; UK: ONS mid-2023).
{% enddocs %}

{% docs col_developers_per_1000 %}
Developers per 1,000 inhabitants: developers ÷ population 2024 × 1,000.
{% enddocs %}

{% docs col_data_source %}
Load metadata. `github_innovation_graph` for real data, `mock` when the ingest fell back to generated data.
{% enddocs %}

{% docs col_source_file %}
Load metadata: the raw CSV in MinIO this row came from (`s3://odap-raw/dfu_opensource_usage/…`).
{% enddocs %}

{% docs col_ingested_at %}
Load metadata: UTC timestamp at which Airflow task `ingest_to_minio` loaded the row.
{% enddocs %}
