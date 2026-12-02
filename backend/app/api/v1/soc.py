from dataclasses import asdict
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.api.deps import get_db, require_organization_permission
from backend.app.db.models.nids_alerts import NIDSAlertRecord
from backend.app.db.models.observations import Asset
from backend.app.detection import (
    answer_soc_question,
    correlate_organization_incidents,
    investigate_soc_target,
)
from backend.app.digital_twin import build_live_twin_state
from backend.app.schemas.soc import (
    CopilotAnswerResponse,
    CopilotQueryRequest,
    CorrelatedIncidentResponse,
    IncidentTimelineItem,
    IncidentTriageRequest,
    IncidentTriageResponse,
    InvestigateRequest,
    InvestigationReportResponse,
    SOCOverviewResponse,
)

router = APIRouter(
    prefix="/organizations/{organization_id}/soc",
    tags=["Autonomous AI SOC"],
)


@router.get("/overview", response_model=SOCOverviewResponse)
def get_soc_overview(
    organization_id: UUID,
    membership=Depends(require_organization_permission("observations.read")),
    db: Session = Depends(get_db),
):
    """Return real-time Autonomous AI SOC operational metrics from PostgreSQL."""
    monitored_assets = (
        db.scalar(
            select(func.count())
            .select_from(Asset)
            .where(Asset.organization_id == organization_id)
        )
        or 0
    )
    active_alerts = (
        db.scalar(
            select(func.count())
            .select_from(NIDSAlertRecord)
            .where(
                NIDSAlertRecord.organization_id == organization_id,
                NIDSAlertRecord.status == "open",
            )
        )
        or 0
    )
    incidents = correlate_organization_incidents(db, organization_id)
    critical_incidents = sum(1 for i in incidents if i.severity == "CRITICAL")
    synced_nodes, _, _, _ = build_live_twin_state(db, organization_id)
    high_risk_assets = sum(1 for n in synced_nodes if n.status == "compromised")

    return SOCOverviewResponse(
        monitored_assets=monitored_assets,
        active_alerts=active_alerts,
        critical_incidents=critical_incidents,
        high_risk_assets=high_risk_assets,
        total_incidents=len(incidents),
        operational_status="ACTIVE" if (monitored_assets > 0 or active_alerts > 0) else "STANDBY",
        provenance="DERIVED",
    )


@router.get("/incidents", response_model=list[CorrelatedIncidentResponse])
def list_soc_incidents(
    organization_id: UUID,
    membership=Depends(require_organization_permission("observations.read")),
    db: Session = Depends(get_db),
):
    """Correlate observed NIDS alerts and asset telemetry into actionable incidents."""
    incidents = correlate_organization_incidents(db, organization_id)
    return [
        CorrelatedIncidentResponse(
            id=i.id,
            title=i.title,
            severity=i.severity,  # type: ignore[arg-type]
            status=i.status,  # type: ignore[arg-type]
            affected_asset=i.affected_asset,
            source_ip=i.source_ip,
            destination_ip=i.destination_ip,
            opened_at=i.opened_at,
            confidence=i.confidence,
            summary=i.summary,
            mitre_techniques=i.mitre_techniques,
            detection_ids=i.detection_ids,
            timeline=[IncidentTimelineItem(**asdict(t)) for t in i.timeline],
            provenance="DERIVED",
        )
        for i in incidents
    ]


@router.post("/investigate", response_model=InvestigationReportResponse)
def run_soc_investigation(
    organization_id: UUID,
    payload: InvestigateRequest,
    membership=Depends(require_organization_permission("observations.read")),
    db: Session = Depends(get_db),
):
    """Invoke the Autonomous AI Investigation Agent on a target IP using real DB evidence."""
    report = investigate_soc_target(db, organization_id, payload.target_ip.strip())
    return InvestigationReportResponse(**asdict(report))


@router.post("/copilot", response_model=CopilotAnswerResponse)
def query_soc_copilot(
    organization_id: UUID,
    payload: CopilotQueryRequest,
    membership=Depends(require_organization_permission("observations.read")),
    db: Session = Depends(get_db),
):
    """Answer analyst questions strictly from live SOC database telemetry and citations."""
    ans = answer_soc_question(db, organization_id, payload.question)
    return CopilotAnswerResponse(**asdict(ans))


@router.post("/incidents/triage", response_model=IncidentTriageResponse)
def triage_soc_incident(
    organization_id: UUID,
    payload: IncidentTriageRequest,
    membership=Depends(require_organization_permission("monitoring.manage")),
    db: Session = Depends(get_db),
):
    """Persist incident triage / containment / resolution state onto underlying NIDSAlertRecord rows."""
    parsed_ids: list[UUID] = []
    for raw_id in payload.detection_ids:
        try:
            parsed_ids.append(UUID(raw_id))
        except ValueError:
            continue

    if not parsed_ids:
        return IncidentTriageResponse(
            updated_alerts=0,
            resulting_status="NEW",
            message="No valid detection IDs provided.",
        )

    alerts = db.scalars(
        select(NIDSAlertRecord).where(
            NIDSAlertRecord.organization_id == organization_id,
            NIDSAlertRecord.id.in_(parsed_ids),
        )
    ).all()

    target_alert_status = {
        "acknowledge": "acknowledged",
        "request_containment": "acknowledged",
        "resolve": "resolved",
        "reopen": "open",
    }[payload.action]

    for alert in alerts:
        alert.status = target_alert_status
    db.commit()

    resulting_status = {
        "acknowledge": "INVESTIGATING",
        "request_containment": "INVESTIGATING",
        "resolve": "RESOLVED",
        "reopen": "NEW",
    }[payload.action]

    action_msg = {
        "acknowledge": f"Acknowledged {len(alerts)} correlated alert(s); incident moved to INVESTIGATING.",
        "request_containment": (
            f"Four-eyes containment requested and {len(alerts)} alert(s) acknowledged "
            "(pending secondary analyst approval before host block)."
        ),
        "resolve": f"Marked {len(alerts)} correlated alert(s) as resolved.",
        "reopen": f"Reopened {len(alerts)} correlated alert(s).",
    }[payload.action]

    return IncidentTriageResponse(
        updated_alerts=len(alerts),
        resulting_status=resulting_status,  # type: ignore[arg-type]
        message=action_msg,
    )
