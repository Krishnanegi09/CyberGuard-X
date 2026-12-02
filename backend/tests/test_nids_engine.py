from datetime import datetime, timedelta, timezone

from backend.app.services.monitoring.nids_engine import NIDSEngine
from backend.app.services.monitoring.packet_parser import PacketObservation

BASE_TIME = datetime(2026, 11, 19, 10, 0, tzinfo=timezone.utc)


def make_observation(
    *,
    source="192.168.1.10",
    destination="192.168.1.20",
    protocol="tcp",
    destination_port=80,
    flags=2,
    seconds=0,
):
    return PacketObservation(
        captured_at=BASE_TIME + timedelta(seconds=seconds),
        source_ip=source,
        destination_ip=destination,
        ip_version=4,
        transport_protocol=protocol,
        source_port=50000,
        destination_port=destination_port,
        tcp_flags=flags if protocol == "tcp" else None,
        packet_length=60,
        dns_present=False,
    )


def test_detects_tcp_syn_port_scan():
    engine = NIDSEngine()

    alerts = []

    for port in range(1, 13):
        alerts.extend(
            engine.process(
                make_observation(
                    destination_port=port,
                    seconds=port / 2,
                )
            )
        )

    assert any(alert.rule_id == "NIDS-001" for alert in alerts)


def test_detects_udp_port_scan():
    engine = NIDSEngine()

    alerts = []

    for port in range(1, 16):
        alerts.extend(
            engine.process(
                make_observation(
                    protocol="udp",
                    destination_port=port,
                    seconds=port,
                )
            )
        )

    assert any(alert.rule_id == "NIDS-002" for alert in alerts)


def test_detects_network_port_sweep():
    engine = NIDSEngine()

    alerts = []

    for index in range(8):
        alerts.extend(
            engine.process(
                make_observation(
                    protocol="udp",
                    destination=f"192.168.1.{20 + index}",
                    destination_port=443,
                    seconds=index,
                )
            )
        )

    assert any(alert.rule_id == "NIDS-003" for alert in alerts)


def test_ignores_non_tcp_udp_protocol():
    engine = NIDSEngine()

    observation = make_observation()
    observation = PacketObservation(
        captured_at=observation.captured_at,
        source_ip=observation.source_ip,
        destination_ip=observation.destination_ip,
        ip_version=4,
        transport_protocol="other",
        source_port=None,
        destination_port=None,
        tcp_flags=None,
        packet_length=60,
        dns_present=False,
    )

    assert engine.process(observation) == ()


def test_stats_track_processed_observations():
    engine = NIDSEngine()

    engine.process(make_observation())

    stats = engine.stats()

    assert stats["observations_processed"] == 1
    assert stats["tracked_sources"] == 1
    assert stats["alerts_generated"] == 0


def test_detects_tcp_stealth_and_probe_packets():
    engine = NIDSEngine()

    null_alerts = engine.process(make_observation(flags=0, destination_port=80, seconds=1))
    assert any(a.rule_id == "NIDS-004" for a in null_alerts)

    xmas_alerts = engine.process(make_observation(flags=0x29, destination_port=80, seconds=2))
    assert any(a.rule_id == "NIDS-005" for a in xmas_alerts)

    fin_alerts = engine.process(make_observation(flags=0x01, destination_port=80, seconds=3))
    assert any(a.rule_id == "NIDS-006" for a in fin_alerts)

    syn_fin_alerts = engine.process(make_observation(flags=0x03, destination_port=80, seconds=4))
    assert any(a.rule_id == "NIDS-007" for a in syn_fin_alerts)

    probe_alerts = engine.process(make_observation(flags=0x02, destination_port=445, seconds=5))
    assert any(a.rule_id == "NIDS-008" for a in probe_alerts)


def test_detects_syn_flood_and_brute_force():
    from backend.app.services.monitoring.nids_engine import NIDSConfig

    engine = NIDSEngine(
        config=NIDSConfig(syn_flood_packets=5, brute_force_syns=4, syn_scan_ports=50)
    )
    alerts = []
    for i in range(6):
        alerts.extend(
            engine.process(make_observation(flags=0x02, destination_port=22, seconds=i * 0.1))
        )

    assert any(a.rule_id == "NIDS-011" for a in alerts)
    assert any(a.rule_id == "NIDS-009" for a in alerts)


def test_detects_icmp_flood_and_ping_sweep():
    from backend.app.services.monitoring.nids_engine import NIDSConfig

    engine = NIDSEngine(
        config=NIDSConfig(icmp_flood_packets=5, icmp_sweep_hosts=4)
    )
    alerts = []
    for i in range(5):
        alerts.extend(
            engine.process(
                PacketObservation(
                    captured_at=BASE_TIME + timedelta(seconds=i * 0.2),
                    source_ip="192.168.1.10",
                    destination_ip="192.168.1.20",
                    ip_version=4,
                    transport_protocol="icmp",
                    source_port=None,
                    destination_port=None,
                    tcp_flags=None,
                    packet_length=64,
                    dns_present=False,
                    icmp_type=8,
                    icmp_code=0,
                )
            )
        )
    assert any(a.rule_id == "NIDS-010" and "Flood" in a.name for a in alerts)

    sweep_alerts = []
    for i in range(4):
        sweep_alerts.extend(
            engine.process(
                PacketObservation(
                    captured_at=BASE_TIME + timedelta(seconds=10 + i * 0.2),
                    source_ip="192.168.1.11",
                    destination_ip=f"192.168.1.{30 + i}",
                    ip_version=4,
                    transport_protocol="icmp",
                    source_port=None,
                    destination_port=None,
                    tcp_flags=None,
                    packet_length=64,
                    dns_present=False,
                    icmp_type=8,
                    icmp_code=0,
                )
            )
        )
    assert any(a.rule_id == "NIDS-010" and "Sweep" in a.name for a in sweep_alerts)


def test_detects_dns_amplification():
    engine = NIDSEngine()
    alerts = engine.process(
        PacketObservation(
            captured_at=BASE_TIME,
            source_ip="192.168.1.10",
            destination_ip="192.168.1.20",
            ip_version=4,
            transport_protocol="udp",
            source_port=53,
            destination_port=51234,
            tcp_flags=None,
            packet_length=1400,
            dns_present=True,
        )
    )
    assert any(a.rule_id == "NIDS-012" for a in alerts)
