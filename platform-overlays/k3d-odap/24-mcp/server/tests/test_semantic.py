from pathlib import Path

import pytest

from platform_mcp.semantic import Filter, SemanticError, SemanticModel, concept_locations, load_mappings

MODEL = SemanticModel.from_yaml((Path(__file__).parent / "dfu.semantic_model.yaml").read_text())


def test_metric_metadata():
    assert MODEL.metrics["git_pushes"].semi_additive is False
    assert MODEL.metrics["developers"].semi_additive is True
    assert MODEL.metrics["eu27_developers"].datasets == ["country", "country_quarter_activity"]
    assert MODEL.datasets["country_quarter_activity"].time_field == "quarter_start_date"


def test_snapshot_metric_without_time_dimension_takes_latest_quarter():
    q = MODEL.compile(["developers"], ["region"])
    assert "LEFT JOIN country ON country_quarter_activity.\"country\" = country.\"country\"" in q.sql
    assert "= (SELECT max(\"quarter_start_date\") FROM country_quarter_activity)" in q.sql
    assert q.as_of and q.columns == ["region", "developers", "as_of"]
    assert "GROUP BY 1" in q.sql and "latest quarter" in q.notes[0]


def test_snapshot_metric_per_quarter_is_not_restricted():
    for dims in (["quarter_start_date"], ["year_quarter"], ["quarter_start_date__quarter", "region"]):
        q = MODEL.compile(["developers"], dims)
        assert "SELECT max(" not in q.sql and not q.notes and not q.as_of


def test_snapshot_metric_per_year_takes_last_quarter_of_each_year_within_period():
    q = MODEL.compile(["eu27_developers"], ["quarter_start_date__year"], start_date="2022-01-01")
    assert "IN (SELECT max(\"quarter_start_date\") FROM country_quarter_activity WHERE \"quarter_start_date\" >= DATE '2022-01-01' GROUP BY date_trunc('year', \"quarter_start_date\"))" in q.sql
    assert "date_trunc('year', country_quarter_activity.\"quarter_start_date\") AS \"quarter_start_date__year\"" in q.sql


def test_additive_metric_sums_over_time():
    q = MODEL.compile(["git_pushes"], ["country"], start_date="2024-01-01", end_date="2024-12-31")
    assert "SELECT max(" not in q.sql and not q.as_of
    assert "<= DATE '2024-12-31'" in q.sql


def test_mixing_additive_and_snapshot_needs_a_per_quarter_query():
    with pytest.raises(SemanticError, match="adds up over time"):
        MODEL.compile(["git_pushes", "developers"], ["region"])
    assert MODEL.compile(["git_pushes", "developers"], ["quarter_start_date"]).sql


def test_filters_are_escaped_and_typed():
    q = MODEL.compile(["developers"], ["country_name"], [
        Filter("country_name", "in", values=["Côte d'Ivoire", "Netherlands"]),
        Filter("eu_member", "=", "true"),
        Filter("quarter_start_date", ">=", "2024-01-01"),
        Filter("developers", ">", 1000),
    ])
    assert "IN ('Côte d''Ivoire', 'Netherlands')" in q.sql
    assert 'country."eu_member" = TRUE' in q.sql
    assert "country_quarter_activity.\"quarter_start_date\" >= DATE '2024-01-01'" in q.sql
    assert "HAVING (SUM(country_quarter_activity.developers)) > 1000" in q.sql


@pytest.mark.parametrize("value", ["2024-13-01", "x'; DROP TABLE t; --", 5])
def test_time_values_must_be_dates(value):
    with pytest.raises(SemanticError):
        MODEL.compile(["git_pushes"], [], [Filter("quarter_start_date", "=", value)])


def test_errors_explain_what_is_possible():
    with pytest.raises(SemanticError, match="available: git_pushes"):
        MODEL.compile(["nope"])
    with pytest.raises(SemanticError, match="cannot be joined"):
        MODEL.compile(["developers", "license_pushers"])
    with pytest.raises(SemanticError, match="usable dimensions here: country"):
        MODEL.compile(["developers"], ["economy_name"])
    with pytest.raises(SemanticError, match="use one of"):
        MODEL.compile(["developers"], ["region"], order_by=["population"])
    with pytest.raises(SemanticError, match="unknown operator"):
        MODEL.compile(["developers"], [], [Filter("region", "~", "x")])
    with pytest.raises(SemanticError, match="time grain"):
        MODEL.compile(["developers"], ["region__year"])


def test_order_and_limit():
    q = MODEL.compile(["developers_per_1000_inhabitants"], ["country_name"], order_by=["-developers_per_1000_inhabitants"], limit=5)
    assert q.sql.endswith('ORDER BY "developers_per_1000_inhabitants" DESC\nLIMIT 5')


def test_dimension_values():
    sql, ref = MODEL.compile_values("license_family", "perm", 10)
    assert ref.field.dataset == "license_mix_eu"
    assert "strpos(lower(CAST(license_mix_eu.\"license_family\" AS varchar)), 'perm') > 0" in sql
    with pytest.raises(SemanticError):
        MODEL.compile_values("nope")


def test_concept_locations_from_the_ossie_mapping():
    mapping = load_mappings(str(Path(__file__).parent))["dfu_opensource_usage"]
    assert mapping["model"] == MODEL.name
    where = {w["table"]: [(c["column"], c["relationship"]) for c in w["columns"]]
             for w in concept_locations(mapping, "EconomyQuarter", [MODEL])}
    # the outermost relationship counts: economy, not the Economy's own `code`
    assert where["gold.dfu_opensource_usage_gold.mart_oss_europe_vs_world"] == [
        ("iso2_code", "economy"), ("quarter_start_date", "quarter"), ("developers", "developers")]
    country = {w["table"]: [(c["column"], c["relationship"]) for c in w["columns"]]
               for w in concept_locations(mapping, "EuropeanCountry", [MODEL])}
    # an identifier keeps its first relationship; the WHERE column of eu_member gets eu_member
    assert country["silver.dfu_opensource_usage_silver.dfu_european_countries"] == [
        ("iso2_code", "code"), ("country_name", "name"), ("region", "region"), ("eu_member", "eu_member")]
    assert concept_locations(mapping, "NoSuchConcept", [MODEL]) == []
    assert concept_locations({"model": "other", "concepts": mapping["concepts"]}, "EconomyQuarter", [MODEL]) == []
