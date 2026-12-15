import xml.etree.ElementTree as ET

from dr.graph import build, export_graphml
from dr.store import Store


def _store_with_claims(path):
    store = Store(path)
    store.conn.executemany(
        "INSERT INTO claims (project, subject, predicate, object, status)"
        " VALUES ('project', ?, ?, ?, 'verified')",
        [("A", "relates to", "B"), ("A", "relates to", "B")],
    )
    store.conn.commit()
    return store


def test_graph_build_is_idempotent(tmp_path):
    store = _store_with_claims(tmp_path / "test.sqlite")
    try:
        build(store, "project")
        first = store.conn.execute(
            "SELECT src, dst, rel, weight FROM edges WHERE project = 'project'"
        ).fetchall()
        build(store, "project")
        second = store.conn.execute(
            "SELECT src, dst, rel, weight FROM edges WHERE project = 'project'"
        ).fetchall()

        assert [tuple(row) for row in first] == [tuple(row) for row in second]
        assert len(second) == 1
        assert second[0]["weight"] == 2
    finally:
        store.close()


def test_graphml_edges_reference_exported_node_ids(tmp_path):
    store = _store_with_claims(tmp_path / "test.sqlite")
    try:
        build(store, "project")
        path = export_graphml(store, "project", tmp_path / "graph.graphml")
        root = ET.parse(path).getroot()
        namespace = {"g": "http://graphml.graphdrawing.org/xmlns"}
        node_ids = {
            node.attrib["id"] for node in root.findall(".//g:node", namespace)
        }
        edges = root.findall(".//g:edge", namespace)

        assert edges
        assert all(
            edge.attrib["source"] in node_ids and edge.attrib["target"] in node_ids
            for edge in edges
        )
    finally:
        store.close()
