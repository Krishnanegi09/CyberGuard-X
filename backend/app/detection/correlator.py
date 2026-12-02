from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models.nids_alerts import NIDSAlertRecord
from backend.app.db.models.observations import Asset

RULE_TO_MITRE: dict[str, str] = {
    "NIDS-001": "T1046",
    "NIDS-002": "T1046",
    "NIDS-003": "T1046",
    "NIDS-004": "T1046",
    "NIDS-005": "T1046",
    "NIDS-006": "T1046",
    "NIDS-007": "T1046",
    "NIDS-008": "T1133",
    "NIDS-009": "T1498",
    "NIDS-010": "T1498",
    "NIDS-011": "T1110",
    "NIDS-012": "T1498",
    "NIDS-ML-001": "T1071",
}

SEVERITY_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1}


@dataclass(frozen=True, slots=True)
class IncidentTimelineEvent:
    time: str
    event: str
    source: str
    alert_id: str | None = None


@dataclass(frozen=True, slots=True)
class CorrelatedIncident:
    id: str
    title: str
    severity: str  # CRITICAL | HIGH | MEDIUM | LOW
    status: str  # NEW | TRIAGED | INVESTIGATING | CONTAINMENT | RESOLVED
    affected_asset: str
    source_ip: str
    destination_ip: str
    opened_at: str
    confidence: float
    summary: str
    mitre_techniques: list[str]
    detection_ids: list[str]
    timeline: list[IncidentTimelineEvent]
    provenance: str = "DERIVED"


def correlate_organization_incidents(
    db: Session,
    organization_id: UUID,
    limit: int = 25,
) -> list[CorrelatedIncident]:
    """
    Correlate real NIDSAlertRecord rows by source_ip + destination_ip into
    traceable multi-event incidents with preserved detection IDs and timelines.
    """
    alerts = db.scalars(
        select(NIDSAlertRecord)
        .where(NIDSAlertRecord.organization_id == organization_id)
        .order_by(NIDSAlertRecord.occurred_at.desc())
        .limit(200)
    ).all()

    if not alerts:
        return []

    assets = db.scalars(
        select(Asset).where(Asset.organization_id == organization_id)
    ).all()
    asset_by_ip = {a.ip_address: (a.hostname or a.ip_address) for a in assets}

    # Group by (source_ip, destination_ip) to correlate multi-stage activity
    groups: dict[tuple[str, str], list[NIDSAlertRecord]] = {}
    for alert in alerts:
        groups.setdefault((alert.source_ip, alert.destination_ip), []).append(alert)

    incidents: list[CorrelatedIncident] = []
    for (src_ip, dst_ip), group in groups.items():
        group_sorted = sorted(group, key=lambda a: a.occurred_at)
        max_sev_rank = max(SEVERITY_RANK.get(a.severity.lower(), 1) for a in group_sorted)
        if len(group_sorted) >= 3 and max_sev_rank >= 3:
            severity = "CRITICAL"
        elif max_sev_rank == 4:
            severity = "CRITICAL"
        elif max_sev_rank == 3:
            severity = "HIGH"
        elif max_sev_rank == 2:
            severity = "MEDIUM"
        else:
            severity = "LOW"

        statuses = {a.status for a in group_sorted}
        if statuses == {"resolved"}:
            lifecycle = "RESOLVED"
        elif "acknowledged" in statuses:
            lifecycle = "INVESTIGATING"
        else:
            lifecycle = "TRIAGED" if len(group_sorted) >= 2 else "NEW"

        techniques = sorted(
            {RULE_TO_MITRE[a.rule_id] for a in group_sorted if a.rule_id in RULE_TO_MITRE}
        )
        unique_rules = list(dict.fromkeys(a.name for a in group_sorted))

        if len(unique_rules) > 1:
            title = f"Multi-Stage Activity: {' + '.join(unique_rules[:2])}"
        else:
            title = unique_rules[0]

        confidence = min(0.98, round(0.65 + 0.08 * len(unique_rules) + 0.03 * len(group_sorted), 2))
        target_name = asset_by_ip.get(dst_ip, dst_ip)
        latest = group_sorted[-1]
        opened_at = group_sorted[0].occurred_at
        if opened_at.tzinfo is None:
            opened_at = opened_at.replace(tzinfo=timezone.utc)

        timeline = [
            IncidentTimelineEvent(
                time=a.occurred_at.strftime("%H:%M:%S"),
                event=f"[{a.rule_id}] {a.name} — {a.evidence}",
                source="Wire NIDS",
                alert_id=str(a.id),
            )
            for a in group_sorted[-10:]
        ]

        incidents.append(
            CorrelatedIncident(
                id=f"INC-{str(latest.id)[:8].upper()}",
                title=title,
                severity=severity,
                status=lifecycle,
                affected_asset=target_name,
                source_ip=src_ip,
                destination_ip=dst_ip,
                opened_at=opened_at.isoformat(),
                confidence=confidence,
                summary=(
                    f"Correlated {len(group_sorted)} detection(s) from {src_ip} targeting "
                    f"{target_name} ({dst_ip}) across {len(unique_rules)} rule(s)."
                ),
                mitre_techniques=techniques,
                detection_ids=[str(a.id) for a in group_sorted],
                timeline=timeline,
                provenance="DERIVED",
            )
        )

    incidents.sort(
        key=lambda i: (SEVERITY_RANK.get(i.severity.lower(), 0), i.opened_at),
        reverse=True,
    )
    return incidents[:limit]
