from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models.nids_alerts import NIDSAlertRecord
from backend.app.db.models.observations import Asset, PortObservation
from backend.app.digital_twin import build_attack_paths, build_live_twin_state


@dataclass(frozen=True, slots=True)
class InvestigationReport:
    target_ip: str
    asset_name: str | None
    risk_score: int
    risk_category: str  # Critical | High | Medium | Low
    risk_explanation: str
    decision: str  # MONITOR | COLLECT_EVIDENCE | ESCALATE_INCIDENT | REQUEST_ANALYST_APPROVAL
    decision_rationale: str
    confirmed_facts: list[str]
    strongly_supported_hypotheses: list[str]
    unverified_possibilities: list[str]
    missing_evidence: list[str]
    recommended_actions: list[str]
    cited_alert_ids: list[str]
    generated_at: str
    provenance: str = "DERIVED"


def investigate_soc_target(
    db: Session,
    organization_id: UUID,
    target_ip: str,
) -> InvestigationReport:
    """
    Autonomous AI Investigation Agent: inspects real DB records (alerts, assets,
    ports, and Digital Twin relationships) and generates an auditable report.
    """
    now_iso = datetime.now(timezone.utc).isoformat()

    alerts = db.scalars(
        select(NIDSAlertRecord)
        .where(
            NIDSAlertRecord.organization_id == organization_id,
            (NIDSAlertRecord.source_ip == target_ip)
            | (NIDSAlertRecord.destination_ip == target_ip),
        )
        .order_by(NIDSAlertRecord.occurred_at.desc())
        .limit(50)
    ).all()

    asset = db.scalar(
        select(Asset).where(
            Asset.organization_id == organization_id,
            Asset.ip_address == target_ip,
        )
    )

    ports: list[PortObservation] = []
    if asset is not None:
        ports = list(
            db.scalars(
                select(PortObservation).where(PortObservation.asset_id == asset.id)
            ).all()
        )

    synced_nodes, synced_edges, vulns, _ = build_live_twin_state(db, organization_id)
    attack_paths, _ = build_attack_paths(synced_nodes, synced_edges, vulns)

    confirmed_facts: list[str] = []
    hypotheses: list[str] = []
    unverified: list[str] = []
    missing: list[str] = []

    if asset is not None:
        confirmed_facts.append(
            f"Asset {asset.hostname or asset.ip_address} ({asset.ip_address}) observed via discovery; OS: {asset.operating_system or 'Unknown'}."
        )
    else:
        missing.append(f"No Asset inventory record found for {target_ip} (external or unscanned host).")

    if ports:
        port_list = ", ".join(f"{p.port}/{p.protocol} ({p.service or 'unknown'})" for p in ports[:10])
        confirmed_facts.append(f"Observed open ports on {target_ip}: {port_list}.")
    elif asset is not None:
        missing.append(f"No open port observations recorded for {target_ip}.")

    for a in alerts[:8]:
        confirmed_facts.append(
            f"Alert {str(a.id)[:8]} [{a.rule_id} · {a.severity.upper()}]: {a.source_ip} -> {a.destination_ip} ({a.evidence})."
        )

    target_vulns = [v for v in vulns if v.ip == target_ip]
    for v in target_vulns:
        if v.verification_status == "potential":
            unverified.append(f"{v.weakness} (requires patch verification on {v.affected_software}).")
        else:
            hypotheses.append(f"Exposed service weakness: {v.weakness} — {v.attacker_impact}")

    related_paths = [
        p for p in attack_paths if any(s.ip == target_ip for s in p.steps)
    ]
    for p in related_paths:
        hypotheses.append(
            f"Digital Twin attack path #{p.id} ({p.title}) traverses {target_ip} with {p.score}% reachability risk."
        )

    missing.append("Host-level endpoint process telemetry and OS authentication logs are not yet connected.")

    # Explainable heuristic risk calculation (0-100)
    open_alerts = [a for a in alerts if a.status == "open"]
    crit_alerts = sum(1 for a in open_alerts if a.severity == "critical")
    high_alerts = sum(1 for a in open_alerts if a.severity == "high")
    risk_score = min(
        98,
        10
        + crit_alerts * 22
        + high_alerts * 14
        + len(open_alerts) * 4
        + (15 if len(open_alerts) >= 3 else 0)
        + len(target_vulns) * 10
        + (15 if related_paths else 0),
    ) if (alerts or target_vulns) else 10

    if risk_score >= 80:
        risk_category = "Critical"
    elif risk_score >= 55:
        risk_category = "High"
    elif risk_score >= 30:
        risk_category = "Medium"
    else:
        risk_category = "Low"

    risk_explanation = (
        f"Heuristic score {risk_score}/100 derived from {len(open_alerts)} open alert(s), "
        f"{len(target_vulns)} port/CVE weakness(es), and {len(related_paths)} twin attack path(s). "
        f"Not a calibrated statistical probability."
    )

    # Policy-based autonomous decision
    if risk_score >= 75 and open_alerts:
        decision = "REQUEST_ANALYST_APPROVAL"
        rationale = "High/Critical active alerts with lateral reachability; requesting four-eyes approval for temporary firewall shun."
        actions = [
            f"Recommend 15-minute TTL firewall shun against {target_ip} (requires four-eyes approval).",
            "Isolate affected DMZ/Internal host in Digital Twin Resolving Snapshot to verify impact.",
        ]
    elif open_alerts or target_vulns:
        decision = "ESCALATE_INCIDENT"
        rationale = "Confirmed indicators or exposed services warrant analyst triage and vulnerability verification."
        actions = [
            f"Run targeted service/version scan on {target_ip} to verify potential CVE applicability.",
            "Monitor Wire NIDS stream for lateral movement from/to this host.",
        ]
    else:
        decision = "MONITOR"
        rationale = "No active high-severity alerts or exposed risky ports observed for this IP."
        actions = ["Continue passive Wire NIDS monitoring."]

    return InvestigationReport(
        target_ip=target_ip,
        asset_name=asset.hostname if asset else None,
        risk_score=risk_score,
        risk_category=risk_category,
        risk_explanation=risk_explanation,
        decision=decision,
        decision_rationale=rationale,
        confirmed_facts=confirmed_facts or [f"No alerts or asset records observed for {target_ip}."],
        strongly_supported_hypotheses=hypotheses,
        unverified_possibilities=unverified,
        missing_evidence=missing,
        recommended_actions=actions,
        cited_alert_ids=[str(a.id) for a in alerts[:10]],
        generated_at=now_iso,
        provenance="DERIVED",
    )
