"""Interactive knowledge-graph rendering (PyVis / vis-network) with path highlighting."""

from __future__ import annotations

import json

import networkx as nx
from pyvis.network import Network

from ..graph.traversal import Subgraph

STYLE = {
    "Paper": {"color": "#3B82F6", "shape": "dot", "size": 18},
    "Repository": {"color": "#10B981", "shape": "square", "size": 16},
    "Topic": {"color": "#F59E0B", "shape": "triangle", "size": 13},
    "Author": {"color": "#8B5CF6", "shape": "dot", "size": 11},
    "Institution": {"color": "#94A3B8", "shape": "dot", "size": 10},
    "Account": {"color": "#14B8A6", "shape": "dot", "size": 10},
    "Investigation": {"color": "#EF4444", "shape": "star", "size": 24},
    "Discovery": {"color": "#EC4899", "shape": "diamond", "size": 12},
}
EDGE_STYLE = {
    "HAS_TOPIC": {"color": "#CBD5E1", "width": 1, "dashes": True},
    "CITES": {"color": "#60A5FA", "width": 1.6, "dashes": False},
    "MENTIONS_PAPER": {"color": "#DC2626", "width": 3.5, "dashes": False},
    "REFERENCES_REPOSITORY": {"color": "#DC2626", "width": 3.5, "dashes": False},
    "AUTHORED_BY": {"color": "#C4B5FD", "width": 1, "dashes": False},
    "OWNED_BY": {"color": "#99F6E4", "width": 1, "dashes": False},
    "DISCOVERED": {"color": "#FCA5A5", "width": 0.8, "dashes": True},
    "AFFILIATED_WITH": {"color": "#E2E8F0", "width": 1, "dashes": False},
}
HIGHLIGHT = "#F97316"

LEGEND = [("Paper", "●"), ("Repository", "■"), ("Topic", "▲"), ("Author", "●"), ("Account", "●"), ("Investigation", "★")]


def legend_html() -> str:
    items = "".join(
        f'<span style="margin-right:14px;white-space:nowrap"><span style="color:{STYLE[k]["color"]};font-size:15px">{sym}</span> {k}</span>'
        for k, sym in LEGEND
    )
    edges = ('<span style="margin-right:14px"><span style="color:#DC2626;font-weight:700">━</span> explicit reference</span>'
             '<span style="margin-right:14px"><span style="color:#60A5FA">━</span> citation</span>'
             '<span style="margin-right:14px"><span style="color:#CBD5E1">┅</span> shared topic</span>'
             f'<span><span style="color:{HIGHLIGHT};font-weight:700">━</span> discovered path</span>')
    return f'<div style="font-size:13px;color:#475569;line-height:1.9">{items}<br>{edges}</div>'


def _tooltip(node: dict) -> str:
    lines = [f"{node['label']}: {node.get('name')}"]
    if node.get("year"):
        lines.append(f"Year: {node['year']}")
    if node.get("cited_by_count") is not None and node["label"] == "Paper":
        lines.append(f"Cited by: {node['cited_by_count']}")
    if node.get("stars") is not None and node["label"] == "Repository":
        lines.append(f"Stars: {node['stars']}")
    if node.get("role"):
        lines.append(f"Role: {str(node['role']).replace('_', ' ')}")
    if node.get("previous"):
        lines.append("Earlier investigation")
    if node.get("url"):
        lines.append(node["url"])
    return "\n".join(lines)


def highlight_sets(paths: list[dict], lineage: list[dict], sub: Subgraph) -> tuple[set[str], set[tuple[str, str]]]:
    """Node ids and undirected edge pairs that lie on discovered paths."""
    nodes: set[str] = set()
    edges: set[tuple[str, str]] = set()
    for p in paths:
        ids = [n["id"] for n in p.get("nodes", [])]
        nodes.update(ids)
        edges.update({tuple(sorted(pair)) for pair in zip(ids, ids[1:])})
    by_key = {str(n.get("key")): n["id"] for n in sub.nodes.values() if n.get("key") is not None}
    for c in lineage:
        chain = [by_key.get(str(c.get("paper_id"))), by_key.get(str(c.get("via_id"))), by_key.get(str(c.get("repo_id")))]
        if all(chain):
            nodes.update(chain)  # type: ignore[arg-type]
            edges.update({tuple(sorted(pair)) for pair in zip(chain, chain[1:])})  # type: ignore[arg-type]
    return nodes, edges


def render_html(sub: Subgraph, *, height: int = 640, highlight_nodes: set[str] | None = None,
                highlight_edges: set[tuple[str, str]] | None = None, hide_labels_for: set[str] | None = None) -> str:
    highlight_nodes = highlight_nodes or set()
    highlight_edges = highlight_edges or set()
    hide_labels_for = hide_labels_for or {"Author", "Institution", "Account"}

    g = nx.Graph()
    g.add_nodes_from(sub.nodes)
    g.add_edges_from((e["source"], e["target"]) for e in sub.edges.values())
    degree = dict(g.degree())

    net = Network(height=f"{height}px", width="100%", directed=True, bgcolor="#FFFFFF", font_color="#0F172A",
                  cdn_resources="in_line")
    for nid, node in sub.nodes.items():
        style = STYLE.get(node["label"], {"color": "#64748B", "shape": "dot", "size": 10})
        color = style["color"] if not node.get("previous") else "#FCA5A5"
        size = style["size"] + min(degree.get(nid, 0), 12) * 1.1
        name = node.get("name") or "?"
        small_topic = node["label"] == "Topic" and degree.get(nid, 0) < 3 and nid not in highlight_nodes
        label = "" if (node["label"] in hide_labels_for or small_topic) else (name if len(name) <= 30 else name[:28] + "…")
        border = HIGHLIGHT if nid in highlight_nodes else color
        net.add_node(nid, label=label, title=_tooltip(node), shape=style["shape"], size=size,
                     color={"background": color, "border": border, "highlight": {"background": color, "border": "#0F172A"}},
                     borderWidth=4 if nid in highlight_nodes else 1, font={"size": 13 if node["label"] != "Topic" else 12})
    for e in sub.edges.values():
        es = EDGE_STYLE.get(e["type"], {"color": "#94A3B8", "width": 1, "dashes": False})
        on_path = tuple(sorted((e["source"], e["target"]))) in highlight_edges
        title = e["type"] + (f"\n{e['excerpt'][:200]}" if e.get("excerpt") else "") + (
            f"\nmethod: {e['method']}" if e.get("method") else "")
        net.add_edge(e["source"], e["target"], title=title, color=HIGHLIGHT if on_path else es["color"],
                     width=max(es["width"], 3.5) if on_path else es["width"], dashes=es["dashes"] and not on_path,
                     arrows="to" if e["type"] not in {"HAS_TOPIC"} else "")
    net.set_options(json.dumps({
        "physics": {"solver": "forceAtlas2Based",
                    "forceAtlas2Based": {"gravitationalConstant": -110, "centralGravity": 0.008, "springLength": 150,
                                         "springConstant": 0.045, "avoidOverlap": 0.6},
                    "stabilization": {"iterations": 220}},
        "interaction": {"hover": True, "tooltipDelay": 120, "navigationButtons": True, "keyboard": False},
        "edges": {"smooth": {"type": "continuous"}, "arrows": {"to": {"scaleFactor": 0.5}}},
        "nodes": {"font": {"face": "Inter, Segoe UI, sans-serif"}},
    }))
    return net.generate_html(notebook=False)
