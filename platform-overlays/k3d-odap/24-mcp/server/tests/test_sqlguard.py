import pytest

from platform_mcp.sqlguard import UnsafeSQL, check_read_only, split_table_name


@pytest.mark.parametrize("sql,kind", [
    ("SELECT 1", "SELECT"),
    ("  select * from gold.s.t limit 5 ;", "SELECT"),
    ("WITH a AS (SELECT 1 AS x) SELECT x FROM a", "WITH"),
    ("(SELECT 1) UNION ALL (SELECT 2)", "SELECT"),
    ("SHOW CATALOGS", "SHOW"),
    ("SHOW CREATE TABLE gold.s.t", "SHOW"),
    ("DESCRIBE gold.s.t", "DESCRIBE"),
    ("desc gold.s.t", "DESCRIBE"),
    ("EXPLAIN SELECT 1", "EXPLAIN"),
    ("EXPLAIN (TYPE DISTRIBUTED) SELECT 1", "EXPLAIN"),
    ("VALUES 1, 2", "VALUES"),
    ("TABLE gold.s.t", "TABLE"),
    ("SELECT 'drop table x; delete' AS s", "SELECT"),           # keywords inside a string
    ('SELECT "update" FROM t', "SELECT"),                      # quoted identifier
    ("SELECT 1 -- ; DROP TABLE x", "SELECT"),                  # line comment
    ("SELECT /* insert into x */ 1", "SELECT"),                # block comment
    ("SELECT comment, set FROM t", "SELECT"),                  # harmless words as column names
])
def test_allows_reads(sql, kind):
    assert check_read_only(sql) == kind


@pytest.mark.parametrize("sql", [
    "", "   ", ";",
    "INSERT INTO t VALUES (1)",
    "DELETE FROM t",
    "UPDATE t SET a = 1",
    "MERGE INTO t USING s ON (t.a = s.a) WHEN MATCHED THEN DELETE",
    "CREATE TABLE x AS SELECT 1",
    "DROP TABLE x",
    "ALTER TABLE x ADD COLUMN y int",
    "CALL system.sync_partition_metadata('a', 'b', 'FULL')",
    "SET SESSION query_max_run_time = '1h'",
    "USE gold.s",
    "GRANT SELECT ON t TO u",
    "SELECT 1; SELECT 2",
    "SELECT 1; DROP TABLE x",
    "EXPLAIN ANALYZE SELECT 1",
    "EXPLAIN INSERT INTO t VALUES (1)",
    "WITH a AS (SELECT 1) INSERT INTO t SELECT * FROM a",
    "SELECT * FROM TABLE(postgresql.system.query(query => 'DELETE FROM x'))",
    "SELECT * FROM table (system.query(query => 'x'))",
    "SELECT 'unterminated",
    "SELECT /* unterminated",
    "PREPARE p FROM SELECT 1",
    "START TRANSACTION",
])
def test_refuses_anything_else(sql):
    with pytest.raises(UnsafeSQL):
        check_read_only(sql)


def test_length_limit():
    with pytest.raises(UnsafeSQL):
        check_read_only("SELECT " + "1," * 20000 + "1")


def test_split_table_name():
    assert split_table_name("gold.s.t") == ["gold", "s", "t"]
    assert split_table_name('"gold"."my-schema"."t"') == ["gold", "my-schema", "t"]
    for bad in ("gold..t", "gold.s.t; drop", 'gold."s', "a.b c"):
        with pytest.raises(ValueError):
            split_table_name(bad)
