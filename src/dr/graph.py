"""Claim graph: entities + edges in SQLite, GraphML and SVG export (§9.1–§9.4)."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

# escape() only serializes text; this module does not parse untrusted XML.
from xml.sax.saxutils import escape  # nosec B406

_WS = re.compile(r"\s+")


def _name(value: str | None) -> str:
    return _WS.sub(" ", (value or "")).strip()


def _ensure_entity(store, project: str, name: str) -> None:
    if not name:
        return
    store.conn.execute(
        "INSERT OR IGNORE INTO entities (project, name, type, aliases) VALUES (?,?,?,?)",
        (project, name, "entity", None),
    )


def build(store, project: str) -> dict[str, int]:
    """Rebuild the project's graph projection from its stored claims."""
    store.conn.execute("DELETE FROM edges WHERE project = ?", (project,))
    store.conn.execute("DELETE FROM entities WHERE project = ?", (project,))
    claims = [dict(r) for r in store.conn.execute(
        "SELECT id, subject, predicate, object, contested, source_page FROM claims"
        " WHERE project = ? ORDER BY id", (project,)
    ).fetchall()]
    if not claims:
        return {"entities": 0, "edges": 0, "contested_edges": 0}

    dates: dict[int, str | None] = {}
    for row in store.conn.execute(
        "SELECT id, published_date FROM pages WHERE project = ?", (project,)
    ).fetchall():
        dates[int(row["id"])] = row["published_date"]

    for claim in claims:
        _ensure_entity(store, project, _name(claim["subject"]))
        _ensure_entity(store, project, _name(claim["object"]))
    store.conn.commit()

    for claim in claims:
        src, dst, rel = _name(claim["subject"]), _name(claim["object"]), _name(claim["predicate"])
        if not (src and dst and rel):
            continue
        existing = store.conn.execute(
            "SELECT id, weight, valid_from FROM edges WHERE project = ? AND src = ? AND dst = ? AND rel = ?",
            (project, src, dst, rel),
        ).fetchone()
        if existing:
            store.conn.execute(
                "UPDATE edges SET weight = weight + 1, evidence_claim_id = COALESCE(evidence_claim_id, ?)"
                " WHERE id = ?",
                (claim["id"], existing["id"]),
            )
            continue
        valid_from = dates.get(int(claim["source_page"] or 0))
        store.conn.execute(
            "INSERT INTO edges (project, src, dst, rel, weight, evidence_claim_id, valid_from)"
            " VALUES (?,?,?,?,?,?,?)",
            (project, src, dst, rel, 1.0, claim["id"], valid_from),
        )
    store.conn.commit()

    # bitemporal edges (§9.4): only a contested claim may retire an older edge
    rows = store.conn.execute(
        "SELECT e.id, e.src, e.rel, e.dst, e.valid_from, c.contested"
        " FROM edges e JOIN claims c ON c.id = e.evidence_claim_id"
        " WHERE e.project = ? AND c.contested = 1", (project,)
    ).fetchall()
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault((row["src"], row["rel"]), []).append(dict(row))
    retired = 0
    for edges in groups.values():
        if len({e["dst"] for e in edges}) < 2:
            continue
        edges.sort(key=lambda e: (e["valid_from"] or "", e["id"]))
        newest = edges[-1]
        for edge in edges[:-1]:
            store.conn.execute(
                "UPDATE edges SET valid_to = ?, superseded_by = ? WHERE id = ?",
                (newest["valid_from"] or "", newest["id"], edge["id"]),
            )
            retired += 1
    store.conn.commit()

    entities = store.conn.execute(
        "SELECT COUNT(*) FROM entities WHERE project = ?", (project,)).fetchone()[0]
    edges_count = store.conn.execute(
        "SELECT COUNT(*) FROM edges WHERE project = ?", (project,)).fetchone()[0]
    contested = store.conn.execute(
        "SELECT COUNT(*) FROM edges e JOIN claims c ON c.id = e.evidence_claim_id"
        " WHERE e.project = ? AND c.contested = 1", (project,)).fetchone()[0]
    return {"entities": int(entities), "edges": int(edges_count),
            "contested_edges": int(contested), "retired_edges": retired}


def export_graphml(store, project: str, path: str | Path) -> Path:
    nodes = [dict(r) for r in store.conn.execute(
        "SELECT id, name FROM entities WHERE project = ? ORDER BY name", (project,)).fetchall()]
    node_ids = {node["name"]: f'n{node["id"]}' for node in nodes}
    edges = [dict(r) for r in store.conn.execute(
        "SELECT id, src, dst, rel, weight, valid_from, valid_to FROM edges"
        " WHERE project = ? ORDER BY id", (project,)).fetchall()]
    path = Path(path)
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">',
        '  <key id="label" for="all" attr.name="label" attr.type="string"/>',
        '  <key id="weight" for="edge" attr.name="weight" attr.type="double"/>',
        '  <graph id="claim_graph" edgedefault="directed">',
    ]
    for node in nodes:
        lines.append(f'    <node id="{node_ids[node["name"]]}">'
                     f'<data key="label">{escape(node["name"])}</data></node>')
    for edge in edges:
        source = node_ids.get(edge["src"])
        target = node_ids.get(edge["dst"])
        if source is None or target is None:
            continue
        attrs = f'<data key="weight">{edge["weight"]}</data>'
        label = escape(str(edge["rel"]))
        lines.append(
            f'    <edge source="{source}" target="{target}" id="e{edge["id"]}">'
            f'<data key="label">{label}</data>{attrs}</edge>'
        )
    lines += ["  </graph>", "</graphml>", ""]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def export_svg(store, project: str, path: str | Path, max_nodes: int = 40) -> Path:
    """A dependency-free circular layout — enough to eyeball structure, not a Gephi chart."""
    degree: dict[str, int] = {}
    edges: list[tuple[str, str, str, int]] = []
    for row in store.conn.execute(
        "SELECT src, dst, rel, valid_to FROM edges WHERE project = ? ORDER BY id", (project,)
    ).fetchall():
        edges.append((row["src"], row["dst"], row["rel"], 1 if row["valid_to"] else 0))
        degree[row["src"]] = degree.get(row["src"], 0) + 1
        degree[row["dst"]] = degree.get(row["dst"], 0) + 1
    nodes = [n for n, _ in sorted(degree.items(), key=lambda kv: -kv[1])][:max_nodes]
    keep = set(nodes)

    width, height, margin = 1100, 760, 70
    cx, cy = width / 2, height / 2
    radius = min(width, height) / 2 - margin
    pos: dict[str, tuple[float, float]] = {}
    for i, name in enumerate(nodes):
        angle = 2 * math.pi * i / max(len(nodes), 1) - math.pi / 2
        pos[name] = (cx + radius * math.cos(angle), cy + radius * math.sin(angle))

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#0f1115"/>',
        '<g stroke="#4a5568" stroke-width="1">',
    ]
    for src, dst, _rel, retired in edges:
        if src not in keep or dst not in keep:
            continue
        x1, y1 = pos[src]
        x2, y2 = pos[dst]
        dash = ' stroke-dasharray="4 4"' if retired else ""
        parts.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}"{dash}/>')
    parts.append("</g>")
    for name in nodes:
        x, y = pos[name]
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="#7dd3fc"/>')
        parts.append(
            f'<text x="{x:.1f}" y="{y - 10:.1f}" fill="#e5e7eb" font-family="Segoe UI, sans-serif" '
            f'font-size="11" text-anchor="middle">{escape(name[:34])}</text>'
        )
    parts.append("</svg>")
    path = Path(path)
    path.write_text("\n".join(parts), encoding="utf-8")
    return path


def top_hubs(store, project: str, limit: int = 10) -> list[dict[str, Any]]:
    rows = store.conn.execute(
        "SELECT src AS name, COUNT(*) AS degree FROM edges WHERE project = ? GROUP BY src"
        " UNION ALL SELECT dst, COUNT(*) FROM edges WHERE project = ? GROUP BY dst",
        (project, project),
    ).fetchall()
    totals: dict[str, int] = {}
    for row in rows:
        totals[row["name"]] = totals.get(row["name"], 0) + int(row["degree"])
    return [{"name": k, "degree": v}
            for k, v in sorted(totals.items(), key=lambda kv: -kv[1])[:limit]]
