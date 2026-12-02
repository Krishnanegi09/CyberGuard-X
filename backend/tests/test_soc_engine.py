from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.api.deps import get_db
from backend.app.db.models.network_scopes import NetworkScope, NetworkScopeRange
from backend.app.db.models.nids_alerts import NIDSAlertRecord
from backend.app.db.models.observations import Asset, PortObservation
from backend.app.db.models.users import User
from backend.app.db.session import engine
from backend.app.main import app


@pytest.fixture
def soc_client():
    with engine.connect() as connection:
        database_name = connection.execute(
            text("SELECT current_database()")
        ).scalar_one()
        connection.rollback()
        assert database_name == "cyberguard_x_restore_test"

        outer_tx = connection.begin()

        def override_get_db():
            db = Session(bind=connection, autoflush=False, autocommit=False)
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        try:
            with TestClient(app) as client:
                yield client, connection
        finally:
            app.dependency_overrides.pop(get_db, None)
            if outer_tx.is_active:
                outer_tx.rollback()


def test_soc_correlation_investigation_and_copilot(soc_client, monkeypatch):
    client, conn = soc_client
    db = Session(bind=conn, autoflush=False, autocommit=False)
    try:
        uid = f"soc-user-{uuid4().hex}"
        email = f"{uid}@example.com"
        user = User(
            full_name="SOC Analyst",
            email=email,
            firebase_uid=uid,
            is_active=True,
            is_verified=True,
        )
        db.add(user)
        db.commit()
    finally:
        db.close()

    monkeypatch.setattr(
        "backend.app.api.deps.verify_firebase_id_token",
        lambda token: {"uid": uid, "sub": uid, "email": email, "email_verified": True},
    )
    headers = {"Authorization": "Bearer test-firebase-token"}

    org_res = client.post(
        "/api/v1/organizations",
        headers=headers,
        json={"name": "SOC Org", "slug": f"soc-org-{uuid4().hex[:8]}"},
    )
    assert org_res.status_code == 201
    org_id = org_res.json()["id"]

    # Seed scope, asset, port, and correlated NIDS alerts
    db = Session(bind=conn, autoflush=False, autocommit=False)
    try:
        scope = NetworkScope(
            organization_id=UUID(org_id),
            name="SOC Scope",
            status="active",
        )
        db.add(scope)
        db.flush()
        db.add(
            NetworkScopeRange(
                organization_id=UUID(org_id),
                network_scope_id=scope.id,
                cidr="192.0.2.0/24",
            )
        )

        asset = Asset(
            organization_id=UUID(org_id),
            ip_address="192.0.2.12",
            hostname="app-core.local",
            operating_system="Ubuntu 24.04",
        )
        db.add(asset)
        db.flush()
        db.add(
            PortObservation(
                asset_id=asset.id,
                port=21,
                protocol="tcp",
                service="ftp",
                product="vsftpd",
                version="vsftpd 2.3.4",
                detection_method="nmap",
            )
        )

        now = datetime.now(timezone.utc)
        db.add_all([
            NIDSAlertRecord(
                organization_id=UUID(org_id),
                network_scope_id=scope.id,
                rule_id="NIDS-001",
                name="TCP SYN Port Scan",
                severity="high",
                occurred_at=now - timedelta(seconds=30),
                source_ip="192.0.2.105",
                destination_ip="192.0.2.12",
                description="Multi-port SYN scan",
                evidence="Unique destination ports: 15",
                status="open",
            ),
            NIDSAlertRecord(
                organization_id=UUID(org_id),
                network_scope_id=scope.id,
                rule_id="NIDS-011",
                name="SSH Brute Force Attempt",
                severity="high",
                occurred_at=now - timedelta(seconds=10),
                source_ip="192.0.2.105",
                destination_ip="192.0.2.12",
                description="Repeated SSH SYN probes",
                evidence="Attempts in 15s: 12",
                status="open",
            ),
            NIDSAlertRecord(
                organization_id=UUID(org_id),
                network_scope_id=scope.id,
                rule_id="NIDS-ML-001",
                name="ML Flow Anomaly (Random Forest)",
                severity="high",
                occurred_at=now,
                source_ip="192.0.2.105",
                destination_ip="192.0.2.12",
                description="Random Forest flagged flow as ATTACK",
                evidence="model=v1.0, packets=10",
                status="open",
            ),
        ])
        db.commit()
    finally:
        db.close()

    # 1. Overview
    ov_res = client.get(f"/api/v1/organizations/{org_id}/soc/overview", headers=headers)
    assert ov_res.status_code == 200
    ov = ov_res.json()
    assert ov["monitored_assets"] == 1
    assert ov["active_alerts"] == 3
    assert ov["critical_incidents"] == 1
    assert ov["operational_status"] == "ACTIVE"

    # 2. Correlated Incidents
    inc_res = client.get(f"/api/v1/organizations/{org_id}/soc/incidents", headers=headers)
    assert inc_res.status_code == 200
    incs = inc_res.json()
    assert len(incs) == 1
    assert incs[0]["severity"] == "CRITICAL"
    assert incs[0]["source_ip"] == "192.0.2.105"
    assert len(incs[0]["timeline"]) == 3
    assert "T1046" in incs[0]["mitre_techniques"]

    # 3. Autonomous AI Investigation Agent
    inv_res = client.post(
        f"/api/v1/organizations/{org_id}/soc/investigate",
        headers=headers,
        json={"target_ip": "192.0.2.105"},
    )
    assert inv_res.status_code == 200
    inv = inv_res.json()
    assert inv["provenance"] == "DERIVED"
    assert inv["risk_score"] >= 75
    assert inv["decision"] == "REQUEST_ANALYST_APPROVAL"
    assert len(inv["confirmed_facts"]) >= 3
    assert len(inv["missing_evidence"]) >= 1

    # 4. AI SOC Analyst Copilot
    cop_res = client.post(
        f"/api/v1/organizations/{org_id}/soc/copilot",
        headers=headers,
        json={"question": "Why was 192.0.2.105 flagged?"},
    )
    assert cop_res.status_code == 200
    cop = cop_res.json()
    assert cop["data_available"] is True
    assert len(cop["citations"]) >= 1

    # Unknown IP -> explicitly reports unavailable
    unknown_res = client.post(
        f"/api/v1/organizations/{org_id}/soc/copilot",
        headers=headers,
        json={"question": "Why was 203.0.113.99 flagged?"},
    )
    assert unknown_res.status_code == 200
    assert unknown_res.json()["data_available"] is False
