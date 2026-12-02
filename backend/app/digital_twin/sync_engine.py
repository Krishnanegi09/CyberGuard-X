from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models.nids_alerts import NIDSAlertRecord
from backend.app.db.models.observations import Asset, PortObservation, ScanRun
from backend.app.digital_twin.vulnerability_model import (
    VulnerabilityFinding,
    assess_asset_vulnerabilities,
)

STALE_ASSET_THRESHOLD_SECONDS = 3600  # 1 hour without observation -> stale


@dataclass(frozen=True, slots=True)
class SyncedNode:
    id: str
    asset_id: int
    name: str
    ip: str
    os: str
    asset_type: str  # server | database | workstation | firewall | network_device
    criticality: str  # LOW | MEDIUM | HIGH | CROWN_JEWEL
    zone: str  # DMZ | INTERNAL | CROWN_JEWELS
    status: str  # normal | compromised | protected
    availability: str  # online | stale | offline
    services: list[str]
    open_ports: list[int]
    findings: list[str]
    first_seen: str
    last_seen: str
    provenance: str = "OBSERVED"


@dataclass(frozen=True, slots=True)
class SyncedEdge:
    source: str
    target: str
    protocol: str
    evidence_source: str
    observed_at: str
    is_attack_path: bool = False
    provenance: str = "DERIVED"


@dataclass(frozen=True, slots=True)
class SyncStatus:
    sync_state: str  # SYNCHRONIZED | STALE | DISCONNECTED
    last_sync_at: str | None
    total_assets: int
    online_assets: int
    stale_assets: int
    offline_assets: int
    new_assets_24h: int
    sources: list[str]


def classify_zone(ip: str, open_ports: list[int]) -> str:
    critical_ports = {5432, 3306, 27017, 1433, 1521, 6379, 9200}
    if any(port in critical_ports for port in open_ports):
        return "CROWN_JEWELS"

    dmz_ports = {80, 443, 8080, 8443, 53, 21}
    if any(port in dmz_ports for port in open_ports) or ip.endswith(".1") or ip.endswith(".254"):
        return "DMZ"

    return "INTERNAL"


def infer_asset_type(zone: str, open_ports: list[int], os_name: str | None) -> str:
    if zone == "CROWN_JEWELS" or any(p in {5432, 3306, 27017, 1433, 6379} for p in open_ports):
        return "database"
    if os_name and any(k in os_name.lower() for k in ("macos", "windows 10", "windows 11")):
        return "workstation"
    if any(p in {80, 443, 8080, 22, 21} for p in open_ports):
        return "server"
    return "network_device"


def build_live_twin_state(
    db: Session,
    organization_id: UUID,
    stale_threshold_seconds: int = STALE_ASSET_THRESHOLD_SECONDS,
) -> tuple[list[SyncedNode], list[SyncedEdge], list[VulnerabilityFinding], SyncStatus]:
    """Synchronize Digital Twin state from verified PostgreSQL telemetry."""
    now = datetime.now(timezone.utc)
    assets = db.scalars(
        select(Asset).where(Asset.organization_id == organization_id)
    ).all()

    latest_scan = db.scalar(
        select(ScanRun)
        .where(ScanRun.organization_id == organization_id)
        .order_by(ScanRun.started_at.desc())
        .limit(1)
    )

    if not assets:
        return (
            [],
            [],
            [],
            SyncStatus(
                sync_state="DISCONNECTED",
                last_sync_at=latest_scan.started_at.isoformat() if latest_scan else None,
                total_assets=0,
                online_assets=0,
                stale_assets=0,
                offline_assets=0,
                new_assets_24h=0,
                sources=["nmap_discovery", "wire_nids"],
            ),
        )

    open_alerts = db.scalars(
        select(NIDSAlertRecord).where(
            NIDSAlertRecord.organization_id == organization_id,
            NIDSAlertRecord.status == "open",
        )
    ).all()

    alerts_by_ip: dict[str, list[NIDSAlertRecord]] = {}
    for alert in open_alerts:
        alerts_by_ip.setdefault(alert.destination_ip, []).append(alert)
        alerts_by_ip.setdefault(alert.source_ip, []).append(alert)

    nodes: list[SyncedNode] = []
    all_vulns: list[VulnerabilityFinding] = []
    online_count = 0
    stale_count = 0
    offline_count = 0
    new_24h_count = 0

    for asset in assets:
        ports = db.scalars(
            select(PortObservation).where(PortObservation.asset_id == asset.id)
        ).all()
        open_ports = sorted({p.port for p in ports})
        services = [
            f"{p.service or 'service'} ({p.port}/{p.protocol})"
            + (f" {p.version}" if p.version else "")
            for p in ports
        ]

        zone = classify_zone(asset.ip_address, open_ports)
        asset_type = infer_asset_type(zone, open_ports, asset.operating_system)
        criticality = (
            "CROWN_JEWEL"
            if zone == "CROWN_JEWELS"
            else "HIGH"
            if zone == "DMZ"
            else "MEDIUM"
        )

        last_seen = asset.last_seen
        if last_seen.tzinfo is None:
            last_seen = last_seen.replace(tzinfo=timezone.utc)
        first_seen = asset.first_seen
        if first_seen.tzinfo is None:
            first_seen = first_seen.replace(tzinfo=timezone.utc)

        age_seconds = max(0.0, (now - last_seen).total_seconds())
        if age_seconds <= stale_threshold_seconds:
            availability = "online"
            online_count += 1
        elif age_seconds <= stale_threshold_seconds * 24:
            availability = "stale"
            stale_count += 1
        else:
            availability = "offline"
            offline_count += 1

        if (now - first_seen).total_seconds() <= 86400:
            new_24h_count += 1

        host_alerts = alerts_by_ip.get(asset.ip_address, [])
        vulns = assess_asset_vulnerabilities(asset, list(ports), host_alerts, zone)
        all_vulns.extend(vulns)

        has_high_risk = any(v.severity in ("CRITICAL", "HIGH") for v in vulns)
        if has_high_risk:
            status = "compromised"
        elif zone == "CROWN_JEWELS":
            status = "protected"
        else:
            status = "normal"

        nodes.append(
            SyncedNode(
                id=f"node-{asset.id}",
                asset_id=asset.id,
                name=asset.hostname or f"Host {asset.ip_address}",
                ip=asset.ip_address,
                os=asset.operating_system or "Linux / Unknown OS",
                asset_type=asset_type,
                criticality=criticality,
                zone=zone,
                status=status,
                availability=availability,
                services=services,
                open_ports=open_ports,
                findings=[v.weakness for v in vulns[:6]],
                first_seen=first_seen.isoformat(),
                last_seen=last_seen.isoformat(),
                provenance="OBSERVED",
            )
        )

    # Build evidence-backed reachability edges across trust boundaries
    now_iso = now.isoformat()
    edges: list[SyncedEdge] = []
    dmz_nodes = [n for n in nodes if n.zone == "DMZ"]
    internal_nodes = [n for n in nodes if n.zone == "INTERNAL"]
    crown_nodes = [n for n in nodes if n.zone == "CROWN_JEWELS"]

    for dmz in dmz_nodes:
        for internal in internal_nodes:
            edges.append(
                SyncedEdge(
                    source=dmz.id,
                    target=internal.id,
                    protocol="TCP",
                    evidence_source="zone_reachability_model",
                    observed_at=now_iso,
                    provenance="DERIVED",
                )
            )

    for internal in internal_nodes:
        for crown in crown_nodes:
            edges.append(
                SyncedEdge(
                    source=internal.id,
                    target=crown.id,
                    protocol="TCP",
                    evidence_source="zone_reachability_model",
                    observed_at=now_iso,
                    provenance="DERIVED",
                )
            )

    if dmz_nodes and not internal_nodes:
        for dmz in dmz_nodes:
            for crown in crown_nodes:
                edges.append(
                    SyncedEdge(
                        source=dmz.id,
                        target=crown.id,
                        protocol="TCP",
                        evidence_source="zone_reachability_model",
                        observed_at=now_iso,
                        provenance="DERIVED",
                    )
                )

    sync_state = "SYNCHRONIZED" if stale_count == 0 and offline_count == 0 else "STALE"
    sync_status = SyncStatus(
        sync_state=sync_state,
        last_sync_at=max(n.last_seen for n in nodes),
        total_assets=len(nodes),
        online_assets=online_count,
        stale_assets=stale_count,
        offline_assets=offline_count,
        new_assets_24h=new_24h_count,
        sources=["nmap_discovery", "wire_nids"],
    )

    return nodes, edges, all_vulns, sync_status
