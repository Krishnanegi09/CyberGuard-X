from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import Lock
from uuid import uuid4

from backend.app.services.monitoring.packet_parser import PacketObservation


@dataclass(frozen=True, slots=True)
class NIDSAlert:
    alert_id: str
    rule_id: str
    name: str
    severity: str
    occurred_at: datetime
    source_ip: str
    destination_ip: str
    description: str
    evidence: str


SENSITIVE_PROBE_PORTS = frozenset({21, 23, 445, 1433, 3389, 5900, 6379, 27017})
BRUTE_FORCE_PORTS = frozenset({22, 3389})


@dataclass(frozen=True, slots=True)
class NIDSConfig:
    syn_scan_ports: int = 12
    udp_scan_ports: int = 15
    port_sweep_hosts: int = 8
    syn_flood_packets: int = 50
    icmp_flood_packets: int = 40
    icmp_sweep_hosts: int = 8
    brute_force_syns: int = 10
    dns_amp_bytes: int = 512

    syn_window_seconds: int = 10
    udp_window_seconds: int = 15
    sweep_window_seconds: int = 20
    icmp_window_seconds: int = 10
    brute_force_window_seconds: int = 15

    alert_cooldown_seconds: int = 30
    max_tracked_sources: int = 10000


class NIDSEngine:
    """
    Lightweight, metadata-only network intrusion detection engine.

    Scans every TCP, UDP, and ICMP PacketObservation against:
      - Per-packet signature rules (NULL, XMAS, FIN, SYN-FIN, sensitive port probe, DNS amp)
      - Windowed behavioral rules (SYN scan, UDP scan, port sweep, SYN flood, ICMP flood/sweep, brute force)

    Only PacketObservation metadata is processed.
    Packet payloads are never accessed or stored.
    """

    def __init__(self, config: NIDSConfig | None = None) -> None:
        self.config = config or NIDSConfig()

        if (
            self.config.syn_scan_ports < 2
            or self.config.udp_scan_ports < 2
            or self.config.port_sweep_hosts < 2
            or self.config.syn_flood_packets < 2
            or self.config.icmp_flood_packets < 2
            or self.config.icmp_sweep_hosts < 2
            or self.config.brute_force_syns < 2
            or self.config.max_tracked_sources < 1
            or self.config.alert_cooldown_seconds < 0
        ):
            raise ValueError("Invalid NIDS configuration")

        self._lock = Lock()

        # source IP -> recent packet metadata:
        # (timestamp, destination, destination_port, protocol, tcp_flags)
        self._events: dict[
            str, deque[tuple[float, str, int | None, str, int | None]]
        ] = {}

        # rule/source/destination -> last alert timestamp
        self._last_alert: dict[tuple[str, str, str], float] = {}

        self._alerts_generated = 0
        self._observations_processed = 0

    def process(
        self, observation: PacketObservation
    ) -> tuple[NIDSAlert, ...]:
        """
        Process one real packet observation and return new alerts.
        """

        is_icmp = observation.transport_protocol in ("icmp", "icmpv6") or observation.icmp_type is not None
        if observation.transport_protocol not in ("tcp", "udp") and not is_icmp:
            return ()

        if observation.source_port is not None and not (
            0 <= observation.source_port <= 65535
        ):
            return ()

        if observation.destination_port is not None and not (
            0 <= observation.destination_port <= 65535
        ):
            return ()

        timestamp = observation.captured_at.timestamp()

        if timestamp < 0:
            return ()

        source = observation.source_ip
        destination = observation.destination_ip

        with self._lock:
            self._observations_processed += 1

            if source not in self._events:
                if len(self._events) >= self.config.max_tracked_sources:
                    oldest_source = next(iter(self._events))
                    del self._events[oldest_source]

                self._events[source] = deque()

            events = self._events[source]

            event_proto = "icmp" if is_icmp else observation.transport_protocol
            events.append(
                (
                    timestamp,
                    destination,
                    observation.destination_port,
                    event_proto,
                    observation.tcp_flags,
                )
            )

            max_window = max(
                self.config.syn_window_seconds,
                self.config.udp_window_seconds,
                self.config.sweep_window_seconds,
                self.config.icmp_window_seconds,
                self.config.brute_force_window_seconds,
            )

            cutoff = timestamp - max_window

            while events and events[0][0] < cutoff:
                events.popleft()

            alerts: list[NIDSAlert] = []

            if observation.transport_protocol == "tcp":
                alerts.extend(
                    self._detect_tcp_packet_anomalies(
                        source, destination, observation, timestamp
                    )
                )
                alerts.extend(
                    self._detect_syn_scan(
                        source, destination, timestamp, events
                    )
                )
                alerts.extend(
                    self._detect_syn_flood(
                        source, destination, timestamp, events
                    )
                )
                alerts.extend(
                    self._detect_brute_force(
                        source, destination, observation, timestamp, events
                    )
                )

            elif observation.transport_protocol == "udp":
                alerts.extend(
                    self._detect_udp_packet_anomalies(
                        source, destination, observation, timestamp
                    )
                )
                alerts.extend(
                    self._detect_udp_scan(
                        source, destination, timestamp, events
                    )
                )

            elif is_icmp:
                alerts.extend(
                    self._detect_icmp_anomalies(
                        source, destination, timestamp, events
                    )
                )

            if observation.transport_protocol in ("tcp", "udp"):
                alerts.extend(
                    self._detect_port_sweep(
                        source, timestamp, events
                    )
                )

            self._alerts_generated += len(alerts)

            self._cleanup_cooldowns(timestamp)

            return tuple(alerts)

    def _detect_tcp_packet_anomalies(
        self,
        source: str,
        destination: str,
        observation: PacketObservation,
        timestamp: float,
    ) -> list[NIDSAlert]:
        flags = observation.tcp_flags
        dport = observation.destination_port
        if flags is None:
            return []

        alerts: list[NIDSAlert] = []
        rule: tuple[str, str, str, str, str] | None = None

        if flags == 0:
            rule = (
                "NIDS-004",
                "STEALTH_SCAN: TCP NULL Scan",
                "high",
                "TCP packet with zero control flags detected.",
                f"dst_port={dport}, flags=0x00",
            )
        elif (flags & 0x29) == 0x29:
            rule = (
                "NIDS-005",
                "STEALTH_SCAN: TCP XMAS Scan",
                "high",
                "TCP packet with FIN, PSH, and URG flags set.",
                f"dst_port={dport}, flags=0x{flags:02x}",
            )
        elif flags == 0x01:
            rule = (
                "NIDS-006",
                "STEALTH_SCAN: TCP FIN Scan",
                "medium",
                "Unsolicited TCP FIN packet without ACK detected.",
                f"dst_port={dport}, flags=0x01",
            )
        elif (flags & 0x03) == 0x03:
            rule = (
                "NIDS-007",
                "TCP SYN-FIN Anomaly",
                "high",
                "Illegal TCP SYN+FIN flag combination detected.",
                f"dst_port={dport}, flags=0x{flags:02x}",
            )
        elif flags == 0x02 and dport in SENSITIVE_PROBE_PORTS:
            rule = (
                "NIDS-008",
                f"UNAUTHORIZED_PROBE: SYN Probe to Port {dport}",
                "medium",
                f"Direct TCP SYN probe to restricted service port {dport}.",
                f"dst_port={dport}, flags=SYN",
            )

        if rule is not None:
            rule_id, name, severity, desc, evidence = rule
            alert = self._create_alert(
                rule_id=rule_id,
                name=name,
                severity=severity,
                source=source,
                destination=destination,
                timestamp=timestamp,
                description=desc,
                evidence=evidence,
                dedup_target=f"{destination}:{dport}",
            )
            if alert:
                alerts.append(alert)

        return alerts

    def _detect_udp_packet_anomalies(
        self,
        source: str,
        destination: str,
        observation: PacketObservation,
        timestamp: float,
    ) -> list[NIDSAlert]:
        dport = observation.destination_port
        sport = observation.source_port
        is_dns = observation.dns_present or dport == 53 or sport == 53
        if is_dns and observation.packet_length > self.config.dns_amp_bytes:
            alert = self._create_alert(
                rule_id="NIDS-012",
                name="DNS Amplification / Oversized Packet",
                severity="medium",
                source=source,
                destination=destination,
                timestamp=timestamp,
                description="Oversized UDP DNS packet exceeding standard 512-byte threshold.",
                evidence=f"Packet length: {observation.packet_length} bytes ({sport} -> {dport})",
            )
            return [alert] if alert else []
        return []

    def _detect_syn_flood(
        self,
        source: str,
        destination: str,
        timestamp: float,
        events: deque,
    ) -> list[NIDSAlert]:
        window_start = timestamp - self.config.syn_window_seconds
        syn_count = sum(
            1
            for event_time, dst, _, protocol, flags in events
            if (
                event_time >= window_start
                and dst == destination
                and protocol == "tcp"
                and flags is not None
                and (flags & 0x02) != 0
                and (flags & 0x10) == 0
            )
        )
        if syn_count < self.config.syn_flood_packets:
            return []

        alert = self._create_alert(
            rule_id="NIDS-009",
            name="TCP SYN Flood",
            severity="critical",
            source=source,
            destination=destination,
            timestamp=timestamp,
            description="High-rate half-open TCP SYN flood targeting destination host.",
            evidence=f"SYN packets in {self.config.syn_window_seconds}s window: {syn_count}",
        )
        return [alert] if alert else []

    def _detect_brute_force(
        self,
        source: str,
        destination: str,
        observation: PacketObservation,
        timestamp: float,
        events: deque,
    ) -> list[NIDSAlert]:
        dport = observation.destination_port
        if dport not in BRUTE_FORCE_PORTS:
            return []

        window_start = timestamp - self.config.brute_force_window_seconds
        attempts = sum(
            1
            for event_time, dst, port, protocol, flags in events
            if (
                event_time >= window_start
                and dst == destination
                and protocol == "tcp"
                and port == dport
                and flags is not None
                and (flags & 0x02) != 0
                and (flags & 0x10) == 0
            )
        )
        if attempts < self.config.brute_force_syns:
            return []

        service_name = "SSH" if dport == 22 else "RDP"
        alert = self._create_alert(
            rule_id="NIDS-011",
            name=f"{service_name} Brute Force Attempt",
            severity="high",
            source=source,
            destination=destination,
            timestamp=timestamp,
            description=f"Repeated TCP SYN connection attempts targeting {service_name} (port {dport}).",
            evidence=f"Attempts in {self.config.brute_force_window_seconds}s: {attempts}",
            dedup_target=f"{destination}:{dport}",
        )
        return [alert] if alert else []

    def _detect_icmp_anomalies(
        self,
        source: str,
        destination: str,
        timestamp: float,
        events: deque,
    ) -> list[NIDSAlert]:
        window_start = timestamp - self.config.icmp_window_seconds
        icmp_events = [
            dst
            for event_time, dst, _, protocol, _ in events
            if event_time >= window_start and protocol == "icmp"
        ]
        alerts: list[NIDSAlert] = []

        dst_count = sum(1 for dst in icmp_events if dst == destination)
        if dst_count >= self.config.icmp_flood_packets:
            alert = self._create_alert(
                rule_id="NIDS-010",
                name="ICMP Flood",
                severity="high",
                source=source,
                destination=destination,
                timestamp=timestamp,
                description="High-rate ICMP packet flood targeting destination host.",
                evidence=f"ICMP packets in {self.config.icmp_window_seconds}s: {dst_count}",
            )
            if alert:
                alerts.append(alert)

        unique_hosts = set(icmp_events)
        if len(unique_hosts) >= self.config.icmp_sweep_hosts:
            alert = self._create_alert(
                rule_id="NIDS-010",
                name="ICMP Ping Sweep",
                severity="medium",
                source=source,
                destination="multiple",
                timestamp=timestamp,
                description="Single source probing multiple hosts via ICMP.",
                evidence=f"Unique ICMP targets in {self.config.icmp_window_seconds}s: {len(unique_hosts)}",
                dedup_target="icmp_sweep",
            )
            if alert:
                alerts.append(alert)

        return alerts

    def _detect_syn_scan(
        self,
        source: str,
        destination: str,
        timestamp: float,
        events: deque,
    ) -> list[NIDSAlert]:

        window_start = timestamp - self.config.syn_window_seconds

        syn_ports = {
            port
            for event_time, dst, port, protocol, flags in events
            if (
                event_time >= window_start
                and dst == destination
                and protocol == "tcp"
                and port is not None
                and flags is not None
                and (flags & 0x02) != 0
                and (flags & 0x10) == 0
            )
        }

        if len(syn_ports) < self.config.syn_scan_ports:
            return []

        alert = self._create_alert(
            rule_id="NIDS-001",
            name="TCP SYN Port Scan",
            severity="high",
            source=source,
            destination=destination,
            timestamp=timestamp,
            description=(
                "Multiple TCP SYN packets targeting different "
                "destination ports were observed."
            ),
            evidence=f"Unique destination ports: {len(syn_ports)}",
        )

        return [alert] if alert else []

    def _detect_udp_scan(
        self,
        source: str,
        destination: str,
        timestamp: float,
        events: deque,
    ) -> list[NIDSAlert]:

        window_start = timestamp - self.config.udp_window_seconds

        udp_ports = {
            port
            for event_time, dst, port, protocol, _ in events
            if (
                event_time >= window_start
                and dst == destination
                and protocol == "udp"
                and port is not None
            )
        }

        if len(udp_ports) < self.config.udp_scan_ports:
            return []

        alert = self._create_alert(
            rule_id="NIDS-002",
            name="UDP Port Scan",
            severity="medium",
            source=source,
            destination=destination,
            timestamp=timestamp,
            description=(
                "Multiple UDP destination ports were targeted "
                "within a short time window."
            ),
            evidence=f"Unique UDP ports: {len(udp_ports)}",
        )

        return [alert] if alert else []

    def _detect_port_sweep(
        self,
        source: str,
        timestamp: float,
        events: deque,
    ) -> list[NIDSAlert]:

        window_start = timestamp - self.config.sweep_window_seconds

        destinations: dict[
            tuple[str, int], set[str]
        ] = defaultdict(set)

        for event_time, dst, port, protocol, _ in events:
            if (
                event_time >= window_start
                and port is not None
                and protocol in ("tcp", "udp")
            ):
                destinations[(protocol, port)].add(dst)

        alerts = []

        for (protocol, port), hosts in destinations.items():
            if len(hosts) < self.config.port_sweep_hosts:
                continue

            target = f"{protocol}:{port}"

            alert = self._create_alert(
                rule_id="NIDS-003",
                name="Network Port Sweep",
                severity="medium",
                source=source,
                destination="multiple",
                timestamp=timestamp,
                description=(
                    "One source contacted the same destination port "
                    "on multiple network hosts."
                ),
                evidence=(
                    f"Protocol: {protocol}, port: {port}, "
                    f"unique destinations: {len(hosts)}"
                ),
                dedup_target=target,
            )

            if alert:
                alerts.append(alert)

        return alerts

    def _create_alert(
        self,
        *,
        rule_id: str,
        name: str,
        severity: str,
        source: str,
        destination: str,
        timestamp: float,
        description: str,
        evidence: str,
        dedup_target: str | None = None,
    ) -> NIDSAlert | None:

        target = dedup_target or destination
        key = (rule_id, source, target)

        previous = self._last_alert.get(key)

        if (
            previous is not None
            and timestamp - previous
            < self.config.alert_cooldown_seconds
        ):
            return None

        self._last_alert[key] = timestamp

        occurred_at = datetime.fromtimestamp(
            timestamp, tz=timezone.utc
        )

        return NIDSAlert(
            alert_id=str(uuid4()),
            rule_id=rule_id,
            name=name,
            severity=severity,
            occurred_at=occurred_at,
            source_ip=source,
            destination_ip=destination,
            description=description,
            evidence=evidence,
        )

    def _cleanup_cooldowns(self, timestamp: float) -> None:
        expiry = timestamp - max(
            self.config.syn_window_seconds,
            self.config.udp_window_seconds,
            self.config.sweep_window_seconds,
            self.config.alert_cooldown_seconds,
        ) * 2

        expired = [
            key
            for key, last_seen in self._last_alert.items()
            if last_seen < expiry
        ]

        for key in expired:
            del self._last_alert[key]

    def create_external_alert(
        self,
        *,
        rule_id: str,
        name: str,
        severity: str,
        source: str,
        destination: str,
        timestamp: float,
        description: str,
        evidence: str,
        dedup_target: str | None = None,
    ) -> NIDSAlert | None:
        """Thread-safe helper for external detectors (e.g. ML flow scorer) to emit deduplicated alerts."""
        with self._lock:
            alert = self._create_alert(
                rule_id=rule_id,
                name=name,
                severity=severity,
                source=source,
                destination=destination,
                timestamp=timestamp,
                description=description,
                evidence=evidence,
                dedup_target=dedup_target,
            )
            if alert is not None:
                self._alerts_generated += 1
            return alert

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "observations_processed": self._observations_processed,
                "alerts_generated": self._alerts_generated,
                "tracked_sources": len(self._events),
            }
