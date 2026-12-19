"""Read-only guard for SQL that a model writes (tool run_sql).

Defence in depth. The real boundary is Trino + OPA: queries run as the
person, and people get no write rights through this server. Still, the
server only sends a statement when it is one read-only statement:

- one statement (a trailing semicolon is fine);
- it starts with SELECT, WITH, VALUES, TABLE, SHOW, DESCRIBE or EXPLAIN;
- no data-changing keyword anywhere outside strings, quoted identifiers and
  comments (INSERT, UPDATE, DELETE, MERGE, CREATE, DROP, ALTER, ..., and
  ANALYZE, so EXPLAIN ANALYZE, which executes its statement, is refused);
  SHOW and DESCRIBE are metadata only and skip this check (SHOW CREATE TABLE);
- no table functions: TABLE(...) can reach pass-through functions such as
  `system.query`, which run arbitrary SQL in a connector's source database.
"""

from __future__ import annotations

import re

MAX_SQL_LENGTH = 20_000

READ_STATEMENTS = {"SELECT", "WITH", "VALUES", "TABLE", "SHOW", "DESCRIBE", "DESC", "EXPLAIN"}
METADATA_STATEMENTS = {"SHOW", "DESCRIBE", "DESC"}
# Statements such as SET, USE or COMMENT are refused by the first keyword;
# inside a query those words are harmless (and common column names), so only
# keywords that could change data are refused anywhere.
FORBIDDEN_KEYWORDS = {
    "INSERT", "UPDATE", "DELETE", "MERGE", "CREATE", "DROP", "ALTER", "TRUNCATE",
    "GRANT", "REVOKE", "CALL", "EXECUTE", "ANALYZE",
}

_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_TABLE_FUNCTION = re.compile(r"\bTABLE\s*\(", re.IGNORECASE)


class UnsafeSQL(ValueError):
    """The statement is not a single read-only statement."""


def skeleton(sql: str) -> str:
    """The statement without comments, with string literals and quoted
    identifiers replaced by placeholders, so keywords can be found safely."""
    out: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""
        if ch == "-" and nxt == "-":
            j = sql.find("\n", i)
            i = n if j < 0 else j
            out.append(" ")
        elif ch == "/" and nxt == "*":
            j = sql.find("*/", i + 2)
            if j < 0:
                raise UnsafeSQL("unterminated /* comment")
            i = j + 2
            out.append(" ")
        elif ch in ("'", '"'):
            j = i + 1
            while True:
                j = sql.find(ch, j)
                if j < 0:
                    raise UnsafeSQL("unterminated string or quoted identifier")
                if j + 1 < n and sql[j + 1] == ch:  # doubled quote = escaped quote
                    j += 2
                    continue
                break
            out.append(" 'str' " if ch == "'" else " ident ")
            i = j + 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def check_read_only(sql: str) -> str:
    """Return the statement type (SELECT, SHOW, ...) or raise UnsafeSQL."""
    if not sql or not sql.strip():
        raise UnsafeSQL("empty statement")
    if len(sql) > MAX_SQL_LENGTH:
        raise UnsafeSQL(f"statement longer than {MAX_SQL_LENGTH} characters")
    body = skeleton(sql).strip()
    while body.endswith(";"):
        body = body[:-1].rstrip()
    if ";" in body:
        raise UnsafeSQL("only one statement per call")
    words = [w.upper() for w in _WORD.findall(body)]
    if not words:
        raise UnsafeSQL("no SQL statement found")
    first = words[0]
    if first not in READ_STATEMENTS:
        raise UnsafeSQL(f"{first} statements are not allowed: this server only reads "
                        "(SELECT, WITH, VALUES, TABLE, SHOW, DESCRIBE, EXPLAIN)")
    if first in METADATA_STATEMENTS:
        return "DESCRIBE" if first == "DESC" else first
    bad = sorted(set(words) & FORBIDDEN_KEYWORDS)
    if bad:
        raise UnsafeSQL(f"keyword {bad[0]} is not allowed: this server only reads")
    if _TABLE_FUNCTION.search(body):
        raise UnsafeSQL("table functions (TABLE(...)) are not allowed")
    return first


def quote_identifier(part: str) -> str:
    return '"' + part.replace('"', '""') + '"'


_PLAIN_NAME = re.compile(r"^[A-Za-z0-9_\-$]+$")


def split_table_name(name: str) -> list[str]:
    """`catalog.schema.table` (optionally with double quotes) into its parts."""
    parts, buf, i, quoted = [], [], 0, False
    name = name.strip()
    while i < len(name):
        ch = name[i]
        if ch == '"':
            if quoted and i + 1 < len(name) and name[i + 1] == '"':
                buf.append('"')
                i += 2
                continue
            quoted = not quoted
        elif ch == "." and not quoted:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    if quoted:
        raise ValueError(f"unbalanced quotes in table name {name!r}")
    parts.append("".join(buf))
    if any(not p or not _PLAIN_NAME.match(p) for p in parts):
        raise ValueError(f"not a valid table name: {name!r}")
    return parts
