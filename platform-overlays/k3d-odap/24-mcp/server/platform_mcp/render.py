"""Text rendering for tool results: Markdown tables and Mermaid diagrams.

Every tool returns readable Markdown (for any client) plus the same data as
structured content (for clients that use it).
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

MAX_CELL = 120


def cell(v: Any, max_len: int = MAX_CELL) -> str:
    if v is None:
        return "∅"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        text = f"{v:,.4f}".rstrip("0").rstrip(".") if abs(v) < 1e15 else f"{v:.4g}"
    elif isinstance(v, int):
        text = f"{v:,}"
    else:
        text = str(v)
    text = text.replace("|", "\\|").replace("\n", " ").strip()
    return text if len(text) <= max_len else text[: max_len - 1] + "…"


def table(columns: list[str], rows: list[list[Any]], max_rows: int = 60) -> str:
    if not columns:
        return "_(no columns)_"
    out = ["| " + " | ".join(cell(c) for c in columns) + " |", "|" + "---|" * len(columns)]
    for r in rows[:max_rows]:
        out.append("| " + " | ".join(cell(v) for v in r) + " |")
    if not rows:
        out.append("| " + " | ".join("" for _ in columns) + " |")
    if len(rows) > max_rows:
        out.append(f"\n_{len(rows) - max_rows} more rows in the structured result._")
    return "\n".join(out)


def ms_to_date(ms: Any) -> str:
    try:
        return dt.datetime.fromtimestamp(int(ms) / 1000, dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (TypeError, ValueError, OSError):
        return "?"


def short_text(text: str | None, n: int = 300) -> str:
    t = re.sub(r"\s+", " ", (text or "").replace("**", "")).strip()
    return t if len(t) <= n else t[: n - 1] + "…"


def _node_id(i: int) -> str:
    return f"n{i}"


def mermaid_label(text: str) -> str:
    return re.sub(r'["<>{}\[\]|]', "", text)[:60]


def lineage_mermaid(focus_fqn: str, nodes: dict[str, dict], edges: list[tuple[str, str, str | None]]) -> str:
    """flowchart LR: tables as boxes, dashboards as rounded, pipelines on the edges."""
    ids = {fqn: _node_id(i) for i, fqn in enumerate(nodes)}
    lines = ["flowchart LR"]
    for fqn, n in nodes.items():
        label = mermaid_label(n.get("label") or fqn)
        layer = n.get("layer")
        text = f"{label}<br/><small>{layer}</small>" if layer else label
        shape = ('(["', '"])') if n.get("type") in ("dashboard", "dashboardDataModel", "chart") else ('["', '"]')
        lines.append(f"  {ids[fqn]}{shape[0]}{text}{shape[1]}")
    for a, b, via in edges:
        if a in ids and b in ids:
            arrow = f" -- {mermaid_label(via)} --> " if via else " --> "
            lines.append(f"  {ids[a]}{arrow}{ids[b]}")
    if focus_fqn in ids:
        lines.append(f"  style {ids[focus_fqn]} stroke:#2f45c2,stroke-width:3px")
    return "\n".join(lines)
