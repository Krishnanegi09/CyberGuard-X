from dataclasses import asdict
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import get_db, require_organization_permission
from backend.app.db.models.nids_alerts import NIDSAlertRecord
from backend.app.db.models.observations import Asset, PortObservation, ScanRun
from backend.app.digital_twin import (
    build_attack_paths,
    build_live_twin_state,
    collect_local_host_topology,
    compute_predictive_risk,
    run_whatif_simulation,
)
from backend.app.schemas.twin import (
    ConnectedNetworkSchema,
    ConnectedSystemSchema,
    ListeningServiceSchema,
    LocalHostTopologySchema,
    LocalSystemSchema,
    NetworkInterfaceSchema,
    PredictiveRiskResponse,
    ResolvingSnapshot,
    SimulationComparisonResponse,
    SimulationRequest,
    TwinAttackPath,
    TwinAttackStep,
    TwinEdge,
    TwinGraphResponse,
    TwinHistoryEvent,
    TwinHistoryResponse,
    TwinNode,
    TwinSyncStatus,
    TwinWeakness,
)

router = APIRouter(
    prefix="/organizations/{organization_id}/twin",
    tags=["Digital Twin"],
)


@router.get("/graph", response_model=TwinGraphResponse)
def get_digital_twin_graph(
    organization_id: UUID,
    membership=Depends(require_organization_permission("observations.read")),
    db: Session = Depends(get_db),
):
    """Synthesize real-time Digital Twin topology, sync status, CVEs, attack paths, and resolving snapshot."""
    now_iso = datetime.now(timezone.utc).isoformat()
    raw_local = collect_local_host_topology()
    local_topology = LocalHostTopologySchema(
        networks=[ConnectedNetworkSchema(**asdict(n)) for n in raw_local.networks],
        system=LocalSystemSchema(
            id=raw_local.system.id,
            hostname=raw_local.system.hostname,
            os=raw_local.system.os,
            architecture=raw_local.system.architecture,
            primary_ip=raw_local.system.primary_ip,
            mac_address=raw_local.system.mac_address,
            active_interface=raw_local.system.active_interface,
            interfaces=[NetworkInterfaceSchema(**asdict(i)) for i in raw_local.system.interfaces],
            listening_ports=[
                ListeningServiceSchema(**asdict(p)) for p in raw_local.system.listening_ports
            ],
            provenance="OBSERVED",
        ),
        connected_systems=[
            ConnectedSystemSchema(**asdict(cs)) for cs in raw_local.connected_systems
        ],
        collected_at=raw_local.collected_at,
        provenance="OBSERVED",
    )

    synced_nodes, synced_edges, vulns, sync_status = build_live_twin_state(
        db, organization_id
    )

    if not synced_nodes:
        return TwinGraphResponse(
            nodes=[],
            edges=[],
            total_nodes=0,
            sync_status=TwinSyncStatus(**asdict(sync_status)),
            predictive_risk=PredictiveRiskResponse(
                infrastructure_risk_score=0,
                trend="STABLE",
                predicted_weaknesses=[],
                model_version="twin-risk-heuristic-v1.0",
                confidence=0.0,
                limitations="No observed assets in organization; run discovery to populate Digital Twin.",
            ),
            weaknesses=[],
            attack_paths=[],
            resolving_snapshot=None,
            local_topology=local_topology,
            generated_at=now_iso,
            provenance="DERIVED",
        )

    attack_paths, attack_edge_pairs = build_attack_paths(
        synced_nodes, synced_edges, vulns
    )
    risk = compute_predictive_risk(synced_nodes, vulns, attack_paths)

    node_names = {n.id: n.name for n in synced_nodes}
    connected_map: dict[str, list[str]] = {n.id: [] for n in synced_nodes}
    edges: list[TwinEdge] = []
    for e in synced_edges:
        edges.append(
            TwinEdge(
                source=e.source,
                target=e.target,
                protocol=e.protocol,
                evidence_source=e.evidence_source,
                observed_at=e.observed_at,
                is_attack_path=(e.source, e.target) in attack_edge_pairs,
                provenance="DERIVED",
            )
        )
        if e.target in node_names:
            connected_map[e.source].append(node_names[e.target])

    nodes = [
        TwinNode(
            id=n.id,
            name=n.name,
            ip=n.ip,
            os=n.os,
            asset_type=n.asset_type,
            criticality=n.criticality,  # type: ignore[arg-type]
            zone=n.zone,  # type: ignore[arg-type]
            status=n.status,  # type: ignore[arg-type]
            availability=n.availability,  # type: ignore[arg-type]
            services=n.services,
            open_ports=n.open_ports,
            findings=n.findings,
            connected_to=connected_map.get(n.id, []),
            first_seen=n.first_seen,
            last_seen=n.last_seen,
            provenance="OBSERVED",
        )
        for n in synced_nodes
    ]

    weakness_schemas = [
        TwinWeakness(
            id=w.id,
            node_id=w.node_id,
            node_name=w.node_name,
            ip=w.ip,
            zone=w.zone,  # type: ignore[arg-type]
            severity=w.severity,  # type: ignore[arg-type]
            cve_id=w.cve_id,
            affected_software=w.affected_software,
            weakness=w.weakness,
            attacker_impact=w.attacker_impact,
            resolution=w.resolution,
            verification_status=w.verification_status,  # type: ignore[arg-type]
            source=w.source,
            discovered_at=w.discovered_at,
            target_port=w.target_port,
            provenance=w.provenance,  # type: ignore[arg-type]
        )
        for w in vulns
    ]

    path_schemas = [
        TwinAttackPath(
            id=p.id,
            title=p.title,
            score=p.score,
            likelihood=p.likelihood,  # type: ignore[arg-type]
            choke_point_node_id=p.choke_point_node_id,
            choke_point_name=p.choke_point_name,
            mitigation=p.mitigation,
            assumptions=p.assumptions,
            steps=[TwinAttackStep(**asdict(s)) for s in p.steps],
        )
        for p in attack_paths
    ]

    baseline_risk = risk.infrastructure_risk_score
    resolved_risk = max(8, round(baseline_risk * 0.22)) if baseline_risk > 0 else 0
    reduction_pct = (
        round(((baseline_risk - resolved_risk) / max(1, baseline_risk)) * 100)
        if baseline_risk > 0
        else 0
    )
    resolution_steps = list(dict.fromkeys(w.resolution for w in vulns[:5]))
    if not resolution_steps:
        resolution_steps = [
            "Maintain zero-trust zone segmentation and continue passive Wire NIDS monitoring."
        ]

    resolving_snapshot = ResolvingSnapshot(
        baseline_risk=baseline_risk,
        resolved_risk=resolved_risk,
        risk_reduction_pct=reduction_pct,
        severed_paths=max(len(path_schemas), 1 if vulns else 0),
        summary=(
            f"Applying {len(resolution_steps)} targeted remediation(s) isolates exposed choke points, "
            f"severs lateral reachability to Crown Jewels, and reduces risk by {reduction_pct}%."
        ),
        steps=resolution_steps,
        provenance="SIMULATED",
    )

    return TwinGraphResponse(
        nodes=nodes,
        edges=edges,
        total_nodes=len(nodes),
        sync_status=TwinSyncStatus(**asdict(sync_status)),
        predictive_risk=PredictiveRiskResponse(**asdict(risk)),
        weaknesses=weakness_schemas,
        attack_paths=path_schemas,
        resolving_snapshot=resolving_snapshot,
        local_topology=local_topology,
        generated_at=now_iso,
        provenance="DERIVED",
    )


@router.post("/simulate", response_model=SimulationComparisonResponse)
def simulate_twin_whatif(
    organization_id: UUID,
    payload: SimulationRequest,
    membership=Depends(require_organization_permission("observations.read")),
    db: Session = Depends(get_db),
):
    """Run an isolated, read-only what-if simulation against the current Digital Twin snapshot."""
    synced_nodes, synced_edges, vulns, _ = build_live_twin_state(db, organization_id)
    result = run_whatif_simulation(
        synced_nodes,
        synced_edges,
        vulns,
        scenario=payload.scenario,
        target_node_id=payload.target_node_id,
        target_port=payload.target_port,
    )
    return SimulationComparisonResponse(**asdict(result))


@router.get("/history", response_model=TwinHistoryResponse)
def get_digital_twin_history(
    organization_id: UUID,
    membership=Depends(require_organization_permission("observations.read")),
    db: Session = Depends(get_db),
):
    """Reconstruct historical Digital Twin state changes from scans, asset sightings, and NIDS alerts."""
    events: list[TwinHistoryEvent] = []

    scans = db.scalars(
        select(ScanRun)
        .where(ScanRun.organization_id == organization_id)
        .order_by(ScanRun.started_at.desc())
        .limit(20)
    ).all()
    for s in scans:
        events.append(
            TwinHistoryEvent(
                timestamp=s.started_at.isoformat(),
                event_type="DISCOVERY_SCAN",
                summary=f"Nmap {s.scan_type} scan on {s.target} ({s.status})",
                provenance="OBSERVED",
            )
        )

    assets = db.scalars(
        select(Asset)
        .where(Asset.organization_id == organization_id)
        .order_by(Asset.last_seen.desc())
        .limit(20)
    ).all()
    for a in assets:
        events.append(
            TwinHistoryEvent(
                timestamp=a.last_seen.isoformat(),
                event_type="ASSET_SEEN",
                summary=f"Asset {a.hostname or a.ip_address} ({a.ip_address}) observed",
                provenance="OBSERVED",
            )
        )

    alerts = db.scalars(
        select(NIDSAlertRecord)
        .where(NIDSAlertRecord.organization_id == organization_id)
        .order_by(NIDSAlertRecord.occurred_at.desc())
        .limit(20)
    ).all()
    for al in alerts:
        events.append(
            TwinHistoryEvent(
                timestamp=al.occurred_at.isoformat(),
                event_type="NIDS_ALERT",
                summary=f"{al.rule_id} ({al.severity}): {al.name} on {al.destination_ip}",
                provenance="OBSERVED",
            )
        )

    events.sort(key=lambda e: e.timestamp, reverse=True)
    return TwinHistoryResponse(
        events=events[:50],
        total_events=len(events[:50]),
        provenance="DERIVED",
    )
