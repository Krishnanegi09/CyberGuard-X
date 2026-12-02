from __future__ import annotations

import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models.nids_alerts import NIDSAlertRecord
from backend.app.db.models.observations import Asset
from backend.app.detection.correlator import correlate_organization_incidents
from backend.app.detection.investigator import investigate_soc_target
from backend.app.digital_twin import build_live_twin_state

IP_REGEX = re.compile(
    r"(?:\b(?:\d{1,3}\.){3}\d{1,3}\b|(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4})"
)


@dataclass(frozen=True, slots=True)
class CopilotAnswer:
    question: str
    answer: str
    citations: list[str]
    data_available: bool
    provenance: str = "DERIVED"


def answer_soc_question(
    db: Session,
    organization_id: UUID,
    question: str,
) -> CopilotAnswer:
    """
    Evidence-backed AI SOC Analyst Copilot: answers questions strictly from
    live PostgreSQL telemetry, Digital Twin state, and correlated incidents.
    """
    q = question.strip().lower()
    alerts = db.scalars(
        select(NIDSAlertRecord)
        .where(NIDSAlertRecord.organization_id == organization_id)
        .order_by(NIDSAlertRecord.occurred_at.desc())
        .limit(50)
    ).all()
    assets = db.scalars(
        select(Asset).where(Asset.organization_id == organization_id)
    ).all()
    incidents = correlate_organization_incidents(db, organization_id)
    synced_nodes, _, vulns, _ = build_live_twin_state(db, organization_id)

    ip_match = IP_REGEX.search(question)
    if ip_match:
        target_ip = ip_match.group(0)
        report = investigate_soc_target(db, organization_id, target_ip)
        if not report.cited_alert_ids and report.asset_name is None:
            return CopilotAnswer(
                question=question,
                answer=f"No telemetry, assets, or alerts were found in this organization for IP {target_ip}.",
                citations=[],
                data_available=False,
            )
        return CopilotAnswer(
            question=question,
            answer=(
                f"Investigation for {target_ip}: Risk {report.risk_score}/100 ({report.risk_category}). "
                f"Decision: {report.decision}. "
                f"Confirmed facts: {' '.join(report.confirmed_facts[:3])}"
            ),
            citations=[f"alert:{aid[:8]}" for aid in report.cited_alert_ids[:5]],
            data_available=True,
        )

    if "highest risk" in q or "riskiest" in q or "which asset" in q:
        if not synced_nodes:
            return CopilotAnswer(
                question=question,
                answer="No discovered assets exist in this organization yet. Run a discovery scan first.",
                citations=[],
                data_available=False,
            )
        compromised = [n for n in synced_nodes if n.status == "compromised"]
        top_node = compromised[0] if compromised else synced_nodes[0]
        return CopilotAnswer(
            question=question,
            answer=(
                f"Highest-risk asset: {top_node.name} ({top_node.ip}) in {top_node.zone} "
                f"[status={top_node.status}, ports={top_node.open_ports}]. "
                f"Findings: {', '.join(top_node.findings[:3]) or 'None'}."
            ),
            citations=[f"asset:{top_node.asset_id}"],
            data_available=True,
        )

    if "vulnerabilit" in q or "weakness" in q or "cve" in q:
        if not vulns:
            return CopilotAnswer(
                question=question,
                answer="No port exposures or potential CVE weaknesses are currently recorded for this organization.",
                citations=[],
                data_available=False,
            )
        top_v = vulns[:4]
        summary = "; ".join(f"{v.node_name} ({v.ip}): {v.weakness}" for v in top_v)
        return CopilotAnswer(
            question=question,
            answer=f"Identified {len(vulns)} weakness(es): {summary}",
            citations=[v.id for v in top_v],
            data_available=True,
        )

    if "recommend" in q or "contain" in q or "action" in q:
        if not incidents and not vulns:
            return CopilotAnswer(
                question=question,
                answer="No active incidents or high-risk exposures require containment right now.",
                citations=[],
                data_available=False,
            )
        recs = [v.resolution for v in vulns[:3]]
        if incidents:
            recs.insert(0, f"Review four-eyes firewall block for {incidents[0].source_ip} (incident {incidents[0].id}).")
        return CopilotAnswer(
            question=question,
            answer="Recommended containment actions (require analyst approval): " + " | ".join(recs),
            citations=[i.id for i in incidents[:3]] + [v.id for v in vulns[:2]],
            data_available=True,
        )

    # Default: summarize current threats / alerts / incidents
    if not alerts and not assets:
        return CopilotAnswer(
            question=question,
            answer="No security alerts or monitored assets have been ingested yet for this organization.",
            citations=[],
            data_available=False,
        )

    open_alerts = [a for a in alerts if a.status == "open"]
    top_alerts = "; ".join(
        f"[{a.rule_id}] {a.name} ({a.source_ip} -> {a.destination_ip})"
        for a in open_alerts[:3]
    )
    return CopilotAnswer(
        question=question,
        answer=(
            f"SOC Summary: {len(assets)} monitored asset(s), {len(open_alerts)} open alert(s), "
            f"{len(incidents)} correlated incident(s). "
            + (f"Recent open threats: {top_alerts}" if top_alerts else "No open threats.")
        ),
        citations=[f"alert:{str(a.id)[:8]}" for a in open_alerts[:4]] + [i.id for i in incidents[:2]],
        data_available=True,
    )
