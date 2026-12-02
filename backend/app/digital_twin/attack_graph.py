from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from backend.app.digital_twin.sync_engine import SyncedEdge, SyncedNode
from backend.app.digital_twin.vulnerability_model import VulnerabilityFinding


@dataclass(frozen=True, slots=True)
class AttackStepHypothesis:
    node_id: str
    name: str
    ip: str
    zone: str
    action: str
    vulnerability: str


@dataclass(frozen=True, slots=True)
class AttackPathHypothesis:
    id: int
    title: str
    score: int
    likelihood: str  # CRITICAL | HIGH | MEDIUM
    choke_point_node_id: str
    choke_point_name: str
    mitigation: str
    assumptions: list[str]
    steps: list[AttackStepHypothesis]


def build_attack_paths(
    nodes: list[SyncedNode],
    edges: list[SyncedEdge],
    vulnerabilities: list[VulnerabilityFinding],
    max_paths: int = 3,
) -> tuple[list[AttackPathHypothesis], set[tuple[str, str]]]:
    """Compute shortest lateral attack hypotheses from DMZ/entry nodes to Crown Jewels."""
    node_map = {n.id: n for n in nodes}
    vulns_by_node: dict[str, list[VulnerabilityFinding]] = {}
    for v in vulnerabilities:
        vulns_by_node.setdefault(v.node_id, []).append(v)

    adj: dict[str, list[str]] = {}
    for e in edges:
        adj.setdefault(e.source, []).append(e.target)

    entry_nodes = [n for n in nodes if n.zone == "DMZ"] or [
        n for n in nodes if n.status == "compromised"
    ]
    target_nodes = {n.id for n in nodes if n.zone == "CROWN_JEWELS"}

    if not entry_nodes or not target_nodes:
        return [], set()

    paths: list[AttackPathHypothesis] = []
    attack_edge_pairs: set[tuple[str, str]] = set()
    path_idx = 1

    for entry in entry_nodes:
        if len(paths) >= max_paths:
            break
        queue: deque[list[str]] = deque([[entry.id]])
        visited: set[str] = {entry.id}
        found_chain: list[str] | None = None

        while queue:
            curr_path = queue.popleft()
            curr_id = curr_path[-1]
            if curr_id in target_nodes and len(curr_path) >= 2:
                found_chain = curr_path
                break
            for nxt in adj.get(curr_id, []):
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append([*curr_path, nxt])

        if not found_chain:
            continue

        for i in range(len(found_chain) - 1):
            attack_edge_pairs.add((found_chain[i], found_chain[i + 1]))

        steps: list[AttackStepHypothesis] = []
        for idx, nid in enumerate(found_chain):
            n = node_map[nid]
            n_vulns = vulns_by_node.get(nid, [])
            if idx == 0:
                action = f"Perimeter entry via ports ({', '.join(map(str, n.open_ports[:4])) or 'edge'})"
            elif idx == len(found_chain) - 1:
                action = "Crown Jewel data access hypothesis"
            else:
                action = "Lateral pivot across internal trust boundary"

            steps.append(
                AttackStepHypothesis(
                    node_id=n.id,
                    name=n.name,
                    ip=n.ip,
                    zone=n.zone,
                    action=action,
                    vulnerability=n_vulns[0].weakness if n_vulns else "Permissive Zone Reachability",
                )
            )

        entry_vulns = vulns_by_node.get(entry.id, [])
        score = 88 if entry.status == "compromised" else 68
        likelihood = "CRITICAL" if score >= 80 else "HIGH"
        mitigation = (
            entry_vulns[0].resolution
            if entry_vulns
            else f"Segment {entry.zone} from Crown Jewels and close unnecessary ports."
        )

        paths.append(
            AttackPathHypothesis(
                id=path_idx,
                title=" → ".join(node_map[nid].name for nid in found_chain),
                score=score,
                likelihood=likelihood,
                choke_point_node_id=entry.id,
                choke_point_name=f"{entry.name} ({entry.ip})",
                mitigation=mitigation,
                assumptions=[
                    "Assumes permissive inter-zone routing along observed edge.",
                    "Hypothetical path only — not a confirmed exploit.",
                ],
                steps=steps,
            )
        )
        path_idx += 1

    return paths, attack_edge_pairs
