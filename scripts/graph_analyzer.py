#!/usr/bin/env python3
"""Analyze the gbrain knowledge graph.

Subcommands:
  python3 scripts/graph_analyzer.py communities
  python3 scripts/graph_analyzer.py gaps
  python3 scripts/graph_analyzer.py visualize
  python3 scripts/graph_analyzer.py all

The script is intentionally read-only against gbrain. It extracts pages and links
through a tiny Bun/TypeScript helper that uses gbrain's configured engine, then
runs local graph analytics and writes static artifacts under memory/graph/.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

try:
    import networkx as nx
except ImportError as exc:  # pragma: no cover - environment guard
    raise SystemExit(
        "networkx is required. Install with `python3 -m pip install networkx`."
    ) from exc

ROOT = Path(__file__).resolve().parents[1]
GBRAIN_DIR = ROOT / "skills" / "rainevo" / "gbrain"
OUT_DIR = ROOT / "memory" / "graph"
GRAPH_DATA = OUT_DIR / "graph_data.json"
COMMUNITIES_JSON = OUT_DIR / "communities.json"
COMMUNITY_REPORT = OUT_DIR / "community_report.md"
GAP_REPORT = OUT_DIR / "gap_report.md"
GRAPH_HTML = OUT_DIR / "graph_viz.html"

# Rendering all 4k+ nodes in a browser force simulation is heavy. The analytics
# remain full-graph; the embedded visualization keeps the most connected nodes
# plus their edges so the static HTML opens reliably.
DEFAULT_VIZ_LIMIT = 1200


@dataclass(frozen=True)
class GraphData:
    generated_at: str
    pages: list[dict[str, Any]]
    links: list[dict[str, Any]]


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def ensure_dirs() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)


def run_bun_export() -> GraphData:
    """Fetch pages and links from gbrain via its configured engine.

    gbrain's MCP CLI caps list_pages at 100, so we use the package's public-ish
    engine factory with a reserved read-only connection and direct SELECTs.
    """
    if not GBRAIN_DIR.exists():
        raise SystemExit(f"gbrain checkout not found: {GBRAIN_DIR}")
    if shutil.which("bun") is None:
        raise SystemExit("bun is required to read the configured gbrain engine")

    helper = """
import { loadConfig, toEngineConfig } from './src/core/config.ts';
import { createEngine } from './src/core/engine-factory.ts';

const cfg = loadConfig();
if (!cfg) throw new Error('No gbrain config found');
const engineConfig = toEngineConfig(cfg);
const engine = await createEngine(engineConfig);
await engine.connect(engineConfig);
try {
  const payload = await engine.withReservedConnection(async (conn) => {
    const pages = await conn.executeRaw(`
      SELECT id, source_id, slug, type, title, updated_at
      FROM pages
      ORDER BY slug ASC
    `);
    const links = await conn.executeRaw(`
      SELECT
        f.slug AS from_slug,
        t.slug AS to_slug,
        l.link_type,
        l.context,
        l.link_source
      FROM links l
      JOIN pages f ON f.id = l.from_page_id
      JOIN pages t ON t.id = l.to_page_id
      ORDER BY f.slug ASC, t.slug ASC, l.link_type ASC
    `);
    return { pages, links };
  });
  console.log(JSON.stringify(payload));
} finally {
  await engine.disconnect();
}
"""

    proc = subprocess.run(
        ["bun", "-e", helper],
        cwd=GBRAIN_DIR,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=180,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            "Failed to export gbrain graph data\n"
            f"exit={proc.returncode}\nSTDERR:\n{proc.stderr[-4000:]}\nSTDOUT:\n{proc.stdout[-1000:]}"
        )
    payload = json.loads(proc.stdout)
    return GraphData(generated_at=now_iso(), pages=payload["pages"], links=payload["links"])


def load_or_fetch_graph(refresh: bool = False) -> tuple[GraphData, nx.Graph]:
    ensure_dirs()
    if refresh or not GRAPH_DATA.exists():
        data = run_bun_export()
        GRAPH_DATA.write_text(
            json.dumps(
                {"generated_at": data.generated_at, "pages": data.pages, "links": data.links},
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    else:
        raw = json.loads(GRAPH_DATA.read_text(encoding="utf-8"))
        data = GraphData(raw["generated_at"], raw["pages"], raw["links"])
    return data, build_graph(data)


def build_graph(data: GraphData) -> nx.Graph:
    graph = nx.Graph()
    for page in data.pages:
        graph.add_node(
            page["slug"],
            title=page.get("title") or page["slug"],
            type=page.get("type") or "",
            source_id=page.get("source_id") or "default",
            updated_at=str(page.get("updated_at") or ""),
        )
    for link in data.links:
        source = link.get("from_slug")
        target = link.get("to_slug")
        if not source or not target or source == target:
            continue
        if source not in graph or target not in graph:
            continue
        if graph.has_edge(source, target):
            graph[source][target]["weight"] += 1
            graph[source][target]["link_types"].add(link.get("link_type") or "")
        else:
            graph.add_edge(
                source,
                target,
                weight=1,
                link_types={link.get("link_type") or ""},
            )
    return graph


def intra_edge_density(graph: nx.Graph, members: Iterable[str]) -> float:
    nodes = list(members)
    n = len(nodes)
    if n <= 1:
        return 0.0
    sub_edges = graph.subgraph(nodes).number_of_edges()
    possible = n * (n - 1) / 2
    return round(sub_edges / possible, 6)


def detect_louvain(graph: nx.Graph) -> tuple[list[set[str]], dict[str, int]]:
    if graph.number_of_nodes() == 0:
        return [], {}
    communities = nx.community.louvain_communities(graph, weight="weight", seed=42)
    # Stable numbering: large communities first, then lexicographic first slug.
    communities = sorted(communities, key=lambda c: (-len(c), sorted(c)[0] if c else ""))
    node_to_comm: dict[str, int] = {}
    for idx, members in enumerate(communities):
        for node in members:
            node_to_comm[node] = idx
    return communities, node_to_comm


def top_nodes(graph: nx.Graph, members: Iterable[str], limit: int = 10) -> list[dict[str, Any]]:
    member_set = set(members)
    ranked = sorted(
        member_set,
        key=lambda n: (-graph.degree(n), str(graph.nodes[n].get("title") or n), n),
    )[:limit]
    return [
        {
            "slug": node,
            "title": graph.nodes[node].get("title") or node,
            "degree": int(graph.degree(node)),
            "type": graph.nodes[node].get("type") or "",
        }
        for node in ranked
    ]


def community_records(data: GraphData, graph: nx.Graph) -> tuple[list[dict[str, Any]], dict[str, int]]:
    communities, node_to_comm = detect_louvain(graph)
    records: list[dict[str, Any]] = []
    for idx, members in enumerate(communities):
        members_sorted = sorted(members)
        sub = graph.subgraph(members_sorted)
        type_counts = Counter(str(graph.nodes[n].get("type") or "") for n in members_sorted)
        records.append(
            {
                "id": idx,
                "size": len(members_sorted),
                "edge_count": sub.number_of_edges(),
                "intra_edge_density": intra_edge_density(graph, members_sorted),
                "top_nodes": top_nodes(graph, members_sorted, 12),
                "type_counts": dict(type_counts.most_common()),
                "members": members_sorted,
            }
        )
    return records, node_to_comm


def write_communities(refresh: bool = False) -> tuple[GraphData, nx.Graph, list[dict[str, Any]], dict[str, int]]:
    data, graph = load_or_fetch_graph(refresh=refresh)
    records, node_to_comm = community_records(data, graph)
    modularity = nx.community.modularity(
        graph,
        [set(rec["members"]) for rec in records],
        weight="weight",
    ) if records and graph.number_of_edges() else 0.0
    payload = {
        "generated_at": now_iso(),
        "source_generated_at": data.generated_at,
        "algorithm": "networkx.community.louvain_communities(seed=42, weight='weight')",
        "node_count": graph.number_of_nodes(),
        "edge_count": graph.number_of_edges(),
        "directed_link_count": len(data.links),
        "community_count": len(records),
        "modularity": round(float(modularity), 6),
        "communities": records,
    }
    COMMUNITIES_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_community_report(payload)
    return data, graph, records, node_to_comm


def md_link(slug: str, title: str | None = None) -> str:
    label = title or slug
    return f"`{label}` ({slug})" if label != slug else f"`{slug}`"


def write_community_report(payload: dict[str, Any]) -> None:
    lines = [
        "# gbrain 社区检测报告",
        "",
        f"- 生成时间：{payload['generated_at']}",
        f"- 节点数：{payload['node_count']}",
        f"- 无向边数：{payload['edge_count']}（原始有向 links：{payload['directed_link_count']}）",
        f"- 社区数：{payload['community_count']}",
        f"- Louvain modularity：{payload['modularity']}",
        "",
        "## 社区概览",
        "",
        "| 社区 | 节点数 | 内部边 | 凝聚力(intra-edge density) | Top 节点 | 主要类型 |",
        "|---:|---:|---:|---:|---|---|",
    ]
    for rec in payload["communities"]:
        top = ", ".join(f"{n['title']}({n['degree']})" for n in rec["top_nodes"][:5])
        types = ", ".join(f"{k}:{v}" for k, v in list(rec["type_counts"].items())[:5])
        lines.append(
            f"| {rec['id']} | {rec['size']} | {rec['edge_count']} | {rec['intra_edge_density']:.4f} | {top} | {types} |"
        )
    lines.extend(["", "## 社区详情", ""])
    for rec in payload["communities"]:
        lines.extend(
            [
                f"### 社区 {rec['id']}（{rec['size']} 节点）",
                "",
                f"- 凝聚力：{rec['intra_edge_density']:.4f}",
                f"- 内部边：{rec['edge_count']}",
                "- Top 节点：",
            ]
        )
        for node in rec["top_nodes"][:10]:
            lines.append(f"  - {md_link(node['slug'], node['title'])} — degree {node['degree']}, type `{node['type']}`")
        lines.append("- 成员列表：")
        for slug in rec["members"]:
            lines.append(f"  - `{slug}`")
        lines.append("")
    COMMUNITY_REPORT.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def load_community_payload() -> dict[str, Any] | None:
    if not COMMUNITIES_JSON.exists():
        return None
    return json.loads(COMMUNITIES_JSON.read_text(encoding="utf-8"))


def ensure_communities(refresh: bool = False) -> tuple[GraphData, nx.Graph, list[dict[str, Any]], dict[str, int]]:
    data, graph = load_or_fetch_graph(refresh=refresh)
    payload = None if refresh else load_community_payload()
    if payload and payload.get("source_generated_at") == data.generated_at:
        records = payload["communities"]
        node_to_comm = {slug: int(rec["id"]) for rec in records for slug in rec["members"]}
        return data, graph, records, node_to_comm
    return write_communities(refresh=refresh)


def find_gaps(refresh: bool = False) -> dict[str, Any]:
    data, graph, records, node_to_comm = ensure_communities(refresh=refresh)
    degree = dict(graph.degree())

    isolated = sorted(
        [
            {
                "slug": node,
                "title": graph.nodes[node].get("title") or node,
                "degree": int(deg),
                "community": node_to_comm.get(node),
                "type": graph.nodes[node].get("type") or "",
            }
            for node, deg in degree.items()
            if deg <= 1
        ],
        key=lambda r: (r["degree"], str(r["community"]), r["slug"]),
    )

    sparse = [
        {
            "community": rec["id"],
            "size": rec["size"],
            "intra_edge_density": rec["intra_edge_density"],
            "top_nodes": rec["top_nodes"][:8],
        }
        for rec in records
        if rec["size"] >= 3 and rec["intra_edge_density"] < 0.15
    ]

    neighbor_comms: dict[str, set[int]] = defaultdict(set)
    for node in graph.nodes:
        own = node_to_comm.get(node)
        for neighbor in graph.neighbors(node):
            other = node_to_comm.get(neighbor)
            if other is not None and other != own:
                neighbor_comms[node].add(other)

    bridges = sorted(
        [
            {
                "slug": node,
                "title": graph.nodes[node].get("title") or node,
                "community": node_to_comm.get(node),
                "degree": int(graph.degree(node)),
                "bridged_communities": sorted(comms),
                "bridged_community_count": len(comms),
            }
            for node, comms in neighbor_comms.items()
            if len(comms) >= 3
        ],
        key=lambda r: (-r["bridged_community_count"], -r["degree"], r["slug"]),
    )

    # Knowledge gaps: pairs of sizeable communities with no direct cross edge,
    # prioritized by potential semantic/graph value: size product and shortest
    # path distance when connected indirectly.
    comm_sizes = {int(rec["id"]): int(rec["size"]) for rec in records}
    comm_top = {int(rec["id"]): rec["top_nodes"][:5] for rec in records}
    cross_edges: set[tuple[int, int]] = set()
    community_graph = nx.Graph()
    community_graph.add_nodes_from(comm_sizes)
    for u, v in graph.edges:
        cu, cv = node_to_comm.get(u), node_to_comm.get(v)
        if cu is None or cv is None or cu == cv:
            continue
        pair = tuple(sorted((cu, cv)))
        cross_edges.add(pair)
        if community_graph.has_edge(*pair):
            community_graph[pair[0]][pair[1]]["weight"] += 1
        else:
            community_graph.add_edge(pair[0], pair[1], weight=1)

    sizeable = [cid for cid, size in comm_sizes.items() if size >= 3]
    missing_pairs: list[dict[str, Any]] = []
    for i, a in enumerate(sizeable):
        for b in sizeable[i + 1 :]:
            pair = tuple(sorted((a, b)))
            if pair in cross_edges:
                continue
            distance = None
            if nx.has_path(community_graph, a, b):
                distance = nx.shortest_path_length(community_graph, a, b)
            priority = comm_sizes[a] * comm_sizes[b]
            if distance is not None:
                priority = priority / max(1, distance)
            missing_pairs.append(
                {
                    "community_a": a,
                    "community_b": b,
                    "size_a": comm_sizes[a],
                    "size_b": comm_sizes[b],
                    "community_graph_distance": distance,
                    "priority_score": round(float(priority), 3),
                    "suggested_anchor_a": comm_top[a],
                    "suggested_anchor_b": comm_top[b],
                }
            )
    missing_pairs.sort(key=lambda r: (-r["priority_score"], r["community_a"], r["community_b"]))

    result = {
        "generated_at": now_iso(),
        "node_count": graph.number_of_nodes(),
        "edge_count": graph.number_of_edges(),
        "community_count": len(records),
        "isolated_nodes": isolated,
        "isolated_node_count": len(isolated),
        "sparse_communities": sparse,
        "sparse_community_count": len(sparse),
        "bridge_nodes": bridges,
        "bridge_node_count": len(bridges),
        "missing_community_links": missing_pairs,
        "missing_community_link_count": len(missing_pairs),
    }
    write_gap_report(result)
    return result


def write_gap_report(result: dict[str, Any]) -> None:
    lines = [
        "# gbrain 知识空白与桥接节点报告",
        "",
        f"- 生成时间：{result['generated_at']}",
        f"- 节点数：{result['node_count']}",
        f"- 无向边数：{result['edge_count']}",
        f"- 社区数：{result['community_count']}",
        f"- 孤立/低连接节点（degree ≤ 1）：{result['isolated_node_count']}",
        f"- 稀疏社区（凝聚力 < 0.15 且 ≥ 3 节点）：{result['sparse_community_count']}",
        f"- 桥接节点（连接 ≥ 3 个不同社区）：{result['bridge_node_count']}",
        f"- 缺少直接链接的社区对：{result['missing_community_link_count']}",
        "",
        "## 1. 孤立节点（Top 100，可优先补链接）",
        "",
        "| degree | 社区 | 类型 | 页面 |",
        "|---:|---:|---|---|",
    ]
    for item in result["isolated_nodes"][:100]:
        lines.append(f"| {item['degree']} | {item['community']} | `{item['type']}` | `{item['slug']}` |")

    lines.extend(["", "## 2. 稀疏社区", "", "| 社区 | 节点数 | 凝聚力 | Top 节点 |", "|---:|---:|---:|---|"])
    for item in result["sparse_communities"]:
        top = ", ".join(f"`{n['slug']}`({n['degree']})" for n in item["top_nodes"][:5])
        lines.append(f"| {item['community']} | {item['size']} | {item['intra_edge_density']:.4f} | {top} |")

    lines.extend(["", "## 3. 桥接节点（Top 100）", "", "| 节点 | 所属社区 | degree | 连接社区数 | 连接到的社区 |", "|---|---:|---:|---:|---|"])
    for item in result["bridge_nodes"][:100]:
        lines.append(
            f"| `{item['slug']}` | {item['community']} | {item['degree']} | {item['bridged_community_count']} | {item['bridged_communities']} |"
        )

    lines.extend(
        [
            "",
            "## 4. 知识缺口：缺少直接链接的社区对（Top 100）",
            "",
            "说明：按 `size_a * size_b / 社区图距离` 粗略排序，优先检查大型且间接相近的社区是否应补桥接页或交叉引用。",
            "",
            "| 优先级 | 社区 A | 社区 B | 距离 | A Top 节点 | B Top 节点 |",
            "|---:|---:|---:|---:|---|---|",
        ]
    )
    for item in result["missing_community_links"][:100]:
        a_top = ", ".join(f"`{n['slug']}`" for n in item["suggested_anchor_a"][:3])
        b_top = ", ".join(f"`{n['slug']}`" for n in item["suggested_anchor_b"][:3])
        dist = item["community_graph_distance"] if item["community_graph_distance"] is not None else "∞"
        lines.append(
            f"| {item['priority_score']} | {item['community_a']} ({item['size_a']}) | {item['community_b']} ({item['size_b']}) | {dist} | {a_top} | {b_top} |"
        )

    GAP_REPORT.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def write_visualization(refresh: bool = False, limit: int = DEFAULT_VIZ_LIMIT) -> None:
    data, graph, records, node_to_comm = ensure_communities(refresh=refresh)
    degree = dict(graph.degree())
    selected = set(
        sorted(graph.nodes, key=lambda n: (-degree[n], str(graph.nodes[n].get("title") or n), n))[:limit]
    )
    # Keep all nodes for small graphs; for large graphs, static D3 gets the
    # induced high-degree subgraph, with counts displayed in the page header.
    nodes = [
        {
            "id": node,
            "title": graph.nodes[node].get("title") or node,
            "type": graph.nodes[node].get("type") or "",
            "community": node_to_comm.get(node, -1),
            "degree": int(degree[node]),
        }
        for node in sorted(selected)
    ]
    links = [
        {"source": u, "target": v, "weight": int(attrs.get("weight", 1))}
        for u, v, attrs in graph.edges(data=True)
        if u in selected and v in selected
    ]
    payload = {
        "generated_at": now_iso(),
        "fullNodeCount": graph.number_of_nodes(),
        "fullEdgeCount": graph.number_of_edges(),
        "renderedNodeCount": len(nodes),
        "renderedEdgeCount": len(links),
        "communityCount": len(records),
        "nodes": nodes,
        "links": links,
    }
    html = HTML_TEMPLATE.replace("__GRAPH_JSON__", json.dumps(payload, ensure_ascii=False))
    GRAPH_HTML.write_text(html, encoding="utf-8")


HTML_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>gbrain Graph Visualization</title>
  <style>
    body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background: #0f172a; color: #e5e7eb; }
    header { padding: 14px 18px; background: rgba(15, 23, 42, .94); border-bottom: 1px solid #334155; position: fixed; left: 0; right: 0; top: 0; z-index: 2; }
    h1 { margin: 0 0 6px; font-size: 18px; }
    .meta { color: #94a3b8; font-size: 13px; }
    #chart { width: 100vw; height: 100vh; }
    .tooltip { position: fixed; pointer-events: none; background: rgba(2, 6, 23, .92); color: #fff; border: 1px solid #475569; border-radius: 8px; padding: 8px 10px; font-size: 12px; max-width: 420px; display: none; z-index: 3; }
    .link { stroke: #64748b; stroke-opacity: .35; }
    .node { stroke: #0f172a; stroke-width: 1.2px; cursor: grab; }
    .node:hover { stroke: #fff; stroke-width: 2px; }
  </style>
</head>
<body>
  <header>
    <h1>gbrain 知识图谱可视化</h1>
    <div class="meta" id="meta"></div>
  </header>
  <svg id="chart"></svg>
  <div class="tooltip" id="tooltip"></div>
  <script src="https://cdn.jsdelivr.net/npm/d3@7"></script>
  <script>
    const graph = __GRAPH_JSON__;
    document.getElementById('meta').textContent =
      `生成：${graph.generated_at}｜全图 ${graph.fullNodeCount} 节点 / ${graph.fullEdgeCount} 边｜渲染 ${graph.renderedNodeCount} 节点 / ${graph.renderedEdgeCount} 边｜社区 ${graph.communityCount}`;

    const width = window.innerWidth;
    const height = window.innerHeight;
    const svg = d3.select('#chart').attr('viewBox', [0, 0, width, height]);
    const container = svg.append('g').attr('transform', 'translate(0,52)');
    svg.call(d3.zoom().scaleExtent([0.15, 8]).on('zoom', (event) => container.attr('transform', event.transform)));

    const color = d3.scaleOrdinal(d3.schemeTableau10.concat(d3.schemeSet3));
    const maxDegree = d3.max(graph.nodes, d => d.degree) || 1;
    const radius = d3.scaleSqrt().domain([0, maxDegree]).range([3, 18]);
    const tooltip = d3.select('#tooltip');

    const simulation = d3.forceSimulation(graph.nodes)
      .force('link', d3.forceLink(graph.links).id(d => d.id).distance(d => 36 + 8 / Math.max(1, d.weight)).strength(0.18))
      .force('charge', d3.forceManyBody().strength(-55))
      .force('center', d3.forceCenter(width / 2, height / 2))
      .force('collide', d3.forceCollide().radius(d => radius(d.degree) + 2));

    const link = container.append('g')
      .selectAll('line')
      .data(graph.links)
      .join('line')
      .attr('class', 'link')
      .attr('stroke-width', d => Math.sqrt(d.weight));

    const node = container.append('g')
      .selectAll('circle')
      .data(graph.nodes)
      .join('circle')
      .attr('class', 'node')
      .attr('r', d => radius(d.degree))
      .attr('fill', d => color(String(d.community)))
      .on('mousemove', (event, d) => {
        tooltip.style('display', 'block')
          .style('left', `${event.clientX + 14}px`)
          .style('top', `${event.clientY + 14}px`)
          .html(`<b>${escapeHtml(d.title)}</b><br/>slug: ${escapeHtml(d.id)}<br/>社区: ${d.community}<br/>degree: ${d.degree}<br/>type: ${escapeHtml(d.type)}`);
      })
      .on('mouseout', () => tooltip.style('display', 'none'))
      .call(drag(simulation));

    node.append('title').text(d => `${d.title}\n${d.id}\ncommunity ${d.community}, degree ${d.degree}`);

    simulation.on('tick', () => {
      link
        .attr('x1', d => d.source.x)
        .attr('y1', d => d.source.y)
        .attr('x2', d => d.target.x)
        .attr('y2', d => d.target.y);
      node
        .attr('cx', d => d.x)
        .attr('cy', d => d.y);
    });

    function drag(sim) {
      function dragstarted(event) { if (!event.active) sim.alphaTarget(0.3).restart(); event.subject.fx = event.subject.x; event.subject.fy = event.subject.y; }
      function dragged(event) { event.subject.fx = event.x; event.subject.fy = event.y; }
      function dragended(event) { if (!event.active) sim.alphaTarget(0); event.subject.fx = null; event.subject.fy = null; }
      return d3.drag().on('start', dragstarted).on('drag', dragged).on('end', dragended);
    }
    function escapeHtml(value) {
      return String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}[c]));
    }
  </script>
</body>
</html>
"""


def print_summary(command: str) -> None:
    payload = load_community_payload()
    if payload:
        print(
            f"{command}: {payload['node_count']} nodes, {payload['edge_count']} edges, "
            f"{payload['community_count']} communities"
        )
    else:
        print(f"{command}: done")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="gbrain graph analytics")
    parser.add_argument(
        "command",
        choices=["communities", "gaps", "visualize", "all"],
        help="analysis step to run",
    )
    parser.add_argument("--refresh", action="store_true", help="re-fetch graph data from gbrain")
    parser.add_argument(
        "--viz-limit",
        type=int,
        default=DEFAULT_VIZ_LIMIT,
        help=f"max nodes embedded in graph_viz.html (default: {DEFAULT_VIZ_LIMIT})",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    ensure_dirs()
    if args.command == "communities":
        write_communities(refresh=args.refresh)
    elif args.command == "gaps":
        find_gaps(refresh=args.refresh)
    elif args.command == "visualize":
        write_visualization(refresh=args.refresh, limit=args.viz_limit)
    elif args.command == "all":
        write_communities(refresh=args.refresh)
        find_gaps(refresh=False)
        write_visualization(refresh=False, limit=args.viz_limit)
    print_summary(args.command)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
