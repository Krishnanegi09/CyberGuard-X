import asyncio
import json
from dataclasses import asdict
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import get_db, require_organization_permission
from backend.app.core.config import settings
from backend.app.db.models.network_scopes import NetworkScope, NetworkScopeRange
from backend.app.schemas.monitoring import MonitoringStart, MonitoringStats
from backend.app.services.monitoring.manager import MonitoringManager
from backend.app.services.monitoring.nids_alert_persistence import persist_nids_alert

router = APIRouter(
    prefix="/organizations/{organization_id}/network-scopes/{scope_id}/monitoring",
    tags=["NIDS Monitoring"],
)

monitoring_manager = MonitoringManager(settings.capture_allowed_interfaces)


def _scope_ranges(db: Session, organization_id: UUID, scope_id: UUID) -> list[str]:
    scope = db.scalar(select(NetworkScope).where(
        NetworkScope.id == scope_id,
        NetworkScope.organization_id == organization_id,
    ))
    if scope is None:
        raise HTTPException(status_code=404, detail="Network scope not found.")
    if scope.status != "active":
        raise HTTPException(status_code=409, detail="Only active network scopes can be monitored.")
    return [str(value) for value in db.scalars(select(NetworkScopeRange.cidr).where(
        NetworkScopeRange.organization_id == organization_id,
        NetworkScopeRange.network_scope_id == scope_id,
    )).all()]


def _stats(service) -> MonitoringStats:
    return MonitoringStats(**asdict(service.stats()))


org_router = APIRouter(
    prefix="/organizations/{organization_id}/monitoring",
    tags=["NIDS Monitoring"],
)


@org_router.get("/interfaces", response_model=list[str])
def list_org_monitoring_interfaces(
    organization_id: UUID,
    membership=Depends(require_organization_permission("observations.read")),
):
    return monitoring_manager.get_available_allowed_interfaces()


@router.get("/interfaces", response_model=list[str])
def list_monitoring_interfaces(
    organization_id: UUID,
    scope_id: UUID,
    membership=Depends(require_organization_permission("observations.read")),
):
    return monitoring_manager.get_available_allowed_interfaces()


@router.get("/status", response_model=MonitoringStats)
def monitoring_status(
    organization_id: UUID,
    scope_id: UUID,
    membership=Depends(require_organization_permission("observations.read")),
):
    service = monitoring_manager.get(organization_id, scope_id)
    if service is None:
        return MonitoringStats(
            status="stopped",
            interface=None,
            captured_packets=0,
            queued_packets=0,
            processed_packets=0,
            dropped_packets=0,
            ignored_packets=0,
            processing_errors=0,
            queue_size=0,
            kernel_capture_status="unavailable",
        )
    return _stats(service)


@router.post("/start", response_model=MonitoringStats, status_code=status.HTTP_201_CREATED)
def start_monitoring(
    organization_id: UUID,
    scope_id: UUID,
    payload: MonitoringStart,
    membership=Depends(require_organization_permission("monitoring.manage")),
    db: Session = Depends(get_db),
):
    networks = _scope_ranges(db, organization_id, scope_id)
    if not networks:
        raise HTTPException(status_code=409, detail="This scope has no approved CIDR ranges.")

    def handle_alert(alert):
        persist_nids_alert(alert, organization_id, scope_id)

    try:
        service = monitoring_manager.start(
            organization_id, scope_id, payload.interface.strip(), networks, handle_alert
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Unable to start packet capture.") from exc
    return _stats(service)


@router.post("/stop", response_model=MonitoringStats)
def stop_monitoring(
    organization_id: UUID,
    scope_id: UUID,
    membership=Depends(require_organization_permission("monitoring.manage")),
):
    try:
        stats = monitoring_manager.stop(organization_id, scope_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if stats is None:
        return monitoring_status(organization_id, scope_id, membership)
    return MonitoringStats(**asdict(stats))


@router.get("/packets")
def get_monitoring_packets(
    organization_id: UUID,
    scope_id: UUID,
    since_id: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    membership=Depends(require_organization_permission("observations.read")),
):
    service = monitoring_manager.get(organization_id, scope_id)
    if service is None:
        return {
            "packets": [],
            "total_captured": 0,
            "latest_id": 0,
            "oldest_retained_id": 0,
            "newest_retained_id": 0,
            "retention_gap": False,
            "dropped_before_cursor": 0,
            "has_more": False,
            "history_size": 0,
            "history_capacity": 2000,
            "is_capturing": False,
        }
    meta = service.get_packets_with_meta(since_id=since_id, limit=limit)
    stats = service.stats()
    return {
        "packets": meta["packets"],
        "total_captured": stats.captured_packets,
        "latest_id": meta["latest_id"],
        "oldest_retained_id": meta["oldest_retained_id"],
        "newest_retained_id": meta["newest_retained_id"],
        "retention_gap": meta["retention_gap"],
        "dropped_before_cursor": meta["dropped_before_cursor"],
        "has_more": meta["has_more"],
        "history_size": meta["history_size"],
        "history_capacity": meta["history_capacity"],
        "is_capturing": stats.status == "running",
    }


@router.get("/anomalies")
def get_monitoring_anomalies(
    organization_id: UUID,
    scope_id: UUID,
    since_seq: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    membership=Depends(require_organization_permission("observations.read")),
):
    service = monitoring_manager.get(organization_id, scope_id)
    if service is None:
        return {"anomalies": [], "total_anomalies": 0, "latest_seq": 0}
    anomalies = service.get_anomalies(limit=limit, since_seq=since_seq)
    latest_seq = anomalies[-1]["seq_id"] if anomalies else since_seq
    return {
        "anomalies": anomalies,
        "total_anomalies": len(anomalies),
        "latest_seq": latest_seq,
    }


@router.get("/stream")
async def stream_monitoring_packets(
    organization_id: UUID,
    scope_id: UUID,
    since_id: int = Query(default=0, ge=0),
    since_seq: int = Query(default=0, ge=0),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    membership=Depends(require_organization_permission("observations.read")),
):
    initial_id = since_id
    if initial_id == 0 and last_event_id is not None:
        try:
            parsed = int(last_event_id.strip())
            if parsed > 0:
                initial_id = parsed
        except ValueError:
            pass

    async def event_generator():
        last_id = initial_id
        last_anom_seq = since_seq
        while True:
            service = monitoring_manager.get(organization_id, scope_id)
            if service is None:
                yield f"data: {json.dumps({'type': 'status', 'status': 'stopped'})}\n\n"
                await asyncio.sleep(1.0)
                continue

            meta = service.get_packets_with_meta(since_id=last_id, limit=250)
            packets = meta["packets"]
            if meta["retention_gap"]:
                gap_payload = {
                    "type": "retention_gap",
                    "dropped_before_cursor": meta["dropped_before_cursor"],
                    "oldest_retained_id": meta["oldest_retained_id"],
                }
                yield f"data: {json.dumps(gap_payload)}\n\n"
                if not packets:
                    last_id = meta["latest_id"]

            if packets:
                last_id = meta["latest_id"]
                payload = {
                    "type": "packets",
                    "packets": packets,
                    "latest_id": last_id,
                    "has_more": meta["has_more"],
                }
                yield f"id: {last_id}\ndata: {json.dumps(payload)}\n\n"

            anomalies = service.get_anomalies(limit=50, since_seq=last_anom_seq)
            if anomalies:
                last_anom_seq = anomalies[-1]["seq_id"]
                yield f"data: {json.dumps({'type': 'anomalies', 'anomalies': anomalies, 'latest_seq': last_anom_seq})}\n\n"

            if meta["has_more"]:
                await asyncio.sleep(0.02)
            else:
                await asyncio.sleep(0.3)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
