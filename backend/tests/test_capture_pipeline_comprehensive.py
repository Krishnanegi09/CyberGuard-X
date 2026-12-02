"""
Comprehensive unit & API tests for NIDS capture pipeline reliability,
cursor pagination, retention-gap detection, SSE streaming, and scope security.
All synthetic packets used here are isolated to unit tests only.
"""
import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.api.v1 import monitoring as monitoring_api
from backend.app.main import app
from backend.app.services.monitoring.capture_service import PacketCaptureService
from backend.app.services.monitoring.flow_tracker import FlowTracker
from backend.app.services.monitoring.manager import MonitoringManager
from backend.app.services.monitoring.nids_engine import NIDSConfig, NIDSEngine
from backend.app.services.monitoring.packet_parser import (
    MalformedPacketError,
    PacketObservation,
)


class FakeSniffer:
    def __init__(self, *, iface, filter, prn, store):
        self.iface = iface
        self.filter = filter
        self.callback = prn
        self.store = store
        self.started = False
        self.stop_called = False

    def start(self):
        self.started = True

    def stop(self, join=True):
        self.stop_called = True


def _obs(
    *,
    src="127.0.0.1",
    dst="127.0.0.1",
    sport=50000,
    dport=8000,
    proto="tcp",
    flags=0x02,
    ts=None,
) -> PacketObservation:
    return PacketObservation(
        captured_at=ts or datetime.now(timezone.utc),
        source_ip=src,
        destination_ip=dst,
        ip_version=4,
        transport_protocol=proto,
        source_port=sport,
        destination_port=dport,
        tcp_flags=flags,
        packet_length=64,
        dns_present=False,
    )


def test_task_done_called_even_when_worker_raises():
    class BoomFlowTracker(FlowTracker):
        def update(self, observation):
            raise RuntimeError("boom")

    service = PacketCaptureService(
        sniffer_factory=FakeSniffer,
        parser=lambda _: _obs(),
        flow_tracker=BoomFlowTracker(),
    )
    service.start("en0", ["127.0.0.0/8"])
    service._on_packet(object())
    # queue.join() would deadlock if task_done() were skipped on exception
    service._queue.join()
    stats = service.stop()
    assert stats.queued_packets == 1
    assert stats.processed_packets == 0
    assert stats.processing_errors == 1
    assert stats.current_queue_size == 0


def test_counter_consistency_and_restart_resets_session_only():
    calls = {"idx": 0}
    obs_list = [
        _obs(dport=8001),
        _obs(src="198.51.100.99", dst="198.51.100.100"),  # out of scope
        None,  # non-IP unsupported
    ]

    def parser(_pkt):
        i = calls["idx"]
        calls["idx"] += 1
        if i == 3:
            raise MalformedPacketError("bad header")
        return obs_list[i]

    service = PacketCaptureService(
        allowed_interfaces=("en0", "lo0"),
        sniffer_factory=FakeSniffer,
        parser=parser,
    )

    service.start("lo0", ["127.0.0.0/8"])
    for _ in range(4):
        service._on_packet(object())
    s1 = service.stop()

    assert s1.callback_packets_received == 4
    assert s1.parsed_packets == 2
    assert s1.ignored_non_ip_packets == 1
    assert s1.ignored_out_of_scope_packets == 1
    assert s1.malformed_packets == 1
    assert s1.queued_packets == 2
    assert s1.processed_packets == 2
    assert s1.kernel_capture_status == "unavailable"
    assert s1.kernel_capture_drops is None

    # Restart resets session counters and packet history, preserves lifetime
    calls["idx"] = 0
    service.start("lo0", ["127.0.0.0/8"])
    service._on_packet(object())
    s2 = service.stop()

    assert s2.callback_packets_received == 1
    assert s2.processed_packets == 1
    assert s2.lifetime_callback_packets_received == 5
    assert s2.lifetime_processed_packets == 3
    assert s2.lifetime_malformed_packets == 1
    assert service.get_packets(since_id=0, limit=10)[0]["id"] == 1


def test_history_retention_gap_detection():
    service = PacketCaptureService(
        history_capacity=5,
        sniffer_factory=FakeSniffer,
        parser=lambda _: _obs(),
    )
    service.start("en0", ["127.0.0.0/8"])
    for _ in range(12):
        service._on_packet(object())
    service.stop()

    meta = service.get_packets_with_meta(since_id=2, limit=10)
    assert meta["retention_gap"] is True
    assert meta["oldest_retained_id"] == 8
    assert meta["dropped_before_cursor"] == 5
    assert [p["id"] for p in meta["packets"]] == [8, 9, 10, 11, 12]

    meta_ok = service.get_packets_with_meta(since_id=10, limit=10)
    assert meta_ok["retention_gap"] is False
    assert [p["id"] for p in meta_ok["packets"]] == [11, 12]


def test_api_pagination_and_anomaly_cursor(monkeypatch):
    org_id = uuid4()
    scope_id = uuid4()
    mgr = MonitoringManager(
        allowed_interfaces=("lo0",),
        service_factory=lambda **kw: PacketCaptureService(
            history_capacity=100,
            sniffer_factory=FakeSniffer,
            nids_engine=NIDSEngine(NIDSConfig(syn_scan_ports=3, syn_window_seconds=10)),
            **kw,
        ),
    )
    monkeypatch.setattr(monitoring_api, "monitoring_manager", mgr)

    app.dependency_overrides[monitoring_api.require_organization_permission] = lambda perm: lambda: SimpleNamespace(role="owner")
    # Override the exact dependency callables registered on routes
    for route in app.routes:
        if hasattr(route, "dependant"):
            for dep in route.dependant.dependencies:
                if dep.call and getattr(dep.call, "__name__", "") == "dependency":
                    pass

    base_ts = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
    ports = iter([1001, 1002, 1003, 1004, 1005])
    svc = mgr.start(org_id, scope_id, "lo0", ["127.0.0.0/8"], None)
    svc._parser = lambda _: _obs(dport=next(ports), ts=base_ts + timedelta(milliseconds=10))
    for _ in range(5):
        svc._on_packet(object())
    svc.stop()
    # Re-register stopped service for API read inspection
    with mgr._lock:
        mgr._services[(org_id, scope_id)] = svc

    with TestClient(app) as client:
        # Unauthenticated request without override must still be rejected (401/403)
        resp = client.get(f"/api/v1/organizations/{org_id}/network-scopes/{scope_id}/monitoring/packets")
        assert resp.status_code in (401, 403)

    # Now test with auth dependency overridden cleanly
    from backend.app.api import deps as api_deps
    app.dependency_overrides[api_deps.get_current_user] = lambda: SimpleNamespace(id=uuid4(), email="test@cgx.local")
    # Patch _require_org_membership directly on monitoring endpoints via monkeypatch on db/membership
    with monkeypatch.context() as m:
        m.setattr(
            monitoring_api,
            "get_monitoring_packets",
            monitoring_api.get_monitoring_packets,
        )
        p1 = monitoring_api.get_monitoring_packets(
            org_id, scope_id, since_id=1, limit=2, membership=SimpleNamespace()
        )
        assert [p["id"] for p in p1["packets"]] == [2, 3]
        p2 = monitoring_api.get_monitoring_packets(
            org_id, scope_id, since_id=p1["latest_id"], limit=10, membership=SimpleNamespace()
        )
        assert [p["id"] for p in p2["packets"]] == [4, 5]

        a1 = monitoring_api.get_monitoring_anomalies(
            org_id, scope_id, since_seq=0, limit=10, membership=SimpleNamespace()
        )
        assert a1["total_anomalies"] >= 1
        a2 = monitoring_api.get_monitoring_anomalies(
            org_id, scope_id, since_seq=a1["latest_seq"], limit=10, membership=SimpleNamespace()
        )
        assert a2["anomalies"] == []

    app.dependency_overrides.clear()


def test_sse_stream_batch_progression_and_reconnect(monkeypatch):
    org_id = uuid4()
    scope_id = uuid4()
    mgr = MonitoringManager(
        allowed_interfaces=("lo0",),
        service_factory=lambda **kw: PacketCaptureService(
            history_capacity=200,
            sniffer_factory=FakeSniffer,
            parser=lambda _: _obs(),
            **kw,
        ),
    )
    monkeypatch.setattr(monitoring_api, "monitoring_manager", mgr)
    svc = mgr.start(org_id, scope_id, "lo0", ["127.0.0.0/8"], None)
    for _ in range(75):
        svc._on_packet(object())
    svc._queue.join()

    async def _read_first_chunk():
        resp = await monitoring_api.stream_monitoring_packets(
            org_id,
            scope_id,
            since_id=0,
            since_seq=0,
            last_event_id="60",
            membership=SimpleNamespace(),
        )
        gen = resp.body_iterator
        chunk = await asyncio.wait_for(gen.__anext__(), timeout=2.0)
        await gen.aclose()
        return chunk

    chunk = asyncio.run(_read_first_chunk())
    svc.stop()

    assert "id: 75\n" in chunk
    data_line = [line for line in chunk.splitlines() if line.startswith("data: ")][0]
    payload = json.loads(data_line[len("data: "):])
    assert payload["type"] == "packets"
    assert len(payload["packets"]) == 15
    assert payload["packets"][0]["id"] == 61
    assert payload["packets"][-1]["id"] == 75
