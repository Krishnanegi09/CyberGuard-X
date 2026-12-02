from __future__ import annotations

import logging
import struct
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from ipaddress import ip_address, ip_network
from queue import Empty, Full, Queue
from threading import Event, Lock, Thread
from typing import Callable, Iterable, Literal

from scapy.all import AsyncSniffer, ETH_P_ALL, get_if_list, resolve_iface
from scapy.packet import Packet

from backend.app.services.monitoring.flow_tracker import FlowTracker
from backend.app.services.monitoring.nids_engine import (
    NIDSAlert,
    NIDSEngine,
)
from backend.app.services.monitoring.packet_parser import (
    MalformedPacketError,
    PacketObservation,
    parse_packet,
)

logger = logging.getLogger(__name__)


def format_tcp_flags(flags: int | None) -> str:
    if flags is None:
        return ""
    names = []
    if flags & 0x02:
        names.append("SYN")
    if flags & 0x10:
        names.append("ACK")
    if flags & 0x01:
        names.append("FIN")
    if flags & 0x04:
        names.append("RST")
    if flags & 0x08:
        names.append("PSH")
    if flags & 0x20:
        names.append("URG")
    return f"[{', '.join(names)}]" if names else ""


CaptureStatus = Literal[
    "stopped",
    "starting",
    "running",
    "stopping",
    "failed",
]

KernelCaptureStatus = Literal["available", "unavailable", "unsupported"]


@dataclass(frozen=True, slots=True)
class CaptureStats:
    """
    Mathematically consistent capture pipeline statistics.

    Counter relationships (within a capture session):
    - callback_packets_received == parsed_packets + ignored_non_ip_packets + malformed_packets + callback_parse_errors
    - parsed_packets == queued_packets + queue_dropped_packets + ignored_out_of_scope_packets + scope_validation_errors
    - queued_packets == processed_packets + worker_processing_errors + current_queue_size (when drained, current_queue_size == 0)
    - ignored_packets == ignored_non_ip_packets + ignored_out_of_scope_packets
    - processing_errors == callback_parse_errors + scope_validation_errors + worker_processing_errors
    """

    status: CaptureStatus
    interface: str | None
    captured_packets: int
    queued_packets: int
    processed_packets: int
    dropped_packets: int
    ignored_packets: int
    processing_errors: int
    queue_size: int

    # Detailed session metrics
    callback_packets_received: int = 0
    parsed_packets: int = 0
    queue_dropped_packets: int = 0
    ignored_non_ip_packets: int = 0
    ignored_out_of_scope_packets: int = 0
    malformed_packets: int = 0
    current_queue_size: int = 0
    maximum_queue_capacity: int = 16384
    packet_history_size: int = 0
    packet_history_capacity: int = 2000
    capture_started_at: str | None = None
    capture_duration: float = 0.0
    capture_interface: str | None = None
    active_capture_filter: str | None = None

    # Kernel / BPF / platform capture metrics (None when unavailable)
    kernel_capture_received: int | None = None
    kernel_capture_drops: int | None = None
    kernel_capture_status: KernelCaptureStatus = "unavailable"
    interface_drop_metrics: dict[str, int | str] | None = None
    capture_buffer_bytes: int | None = None

    # Lifetime metrics across all sessions on this service instance
    lifetime_callback_packets_received: int = 0
    lifetime_parsed_packets: int = 0
    lifetime_queued_packets: int = 0
    lifetime_processed_packets: int = 0
    lifetime_queue_dropped_packets: int = 0
    lifetime_ignored_non_ip_packets: int = 0
    lifetime_ignored_out_of_scope_packets: int = 0
    lifetime_malformed_packets: int = 0
    lifetime_processing_errors: int = 0


def _query_bpf_stats(bpf_socket: object | None) -> tuple[int | None, int | None, int | None, KernelCaptureStatus]:
    """Query macOS/BSD BPF BIOCGSTATS and BIOCGBLEN if supported by the socket."""
    if bpf_socket is None:
        return None, None, None, "unavailable"

    received: int | None = None
    dropped: int | None = None
    buffer_bytes: int | None = None

    get_stats_fn = getattr(bpf_socket, "get_stats", None)
    if callable(get_stats_fn):
        try:
            recv_val, drop_val = get_stats_fn()
            if recv_val is not None and drop_val is not None:
                received = int(recv_val)
                dropped = int(drop_val)
        except Exception as exc:
            logger.debug("Unable to query BPF stats: %s", exc)

    bpf_fd = getattr(bpf_socket, "bpf_fd", None)
    if bpf_fd is not None:
        try:
            import fcntl
            from scapy.arch.bpf.supersocket import BIOCGBLEN

            raw = fcntl.ioctl(bpf_fd, BIOCGBLEN, struct.pack("I", 0))
            buffer_bytes = int(struct.unpack("I", raw)[0])
        except Exception as exc:
            logger.debug("Unable to query BPF buffer length: %s", exc)

    status: KernelCaptureStatus = "available" if (received is not None or dropped is not None) else "unsupported"
    return received, dropped, buffer_bytes, status


class PacketCaptureService:
    """
    Controlled, scope-filtered packet capture.

    Security properties:
    - Only explicitly allowed interfaces can be selected.
    - An explicit, non-empty CIDR scope is required to start capture.
    - A validated BPF filter restricts capture to approved networks.
    - Both packet endpoints are checked again before queueing.
    - Only metadata observations enter the processing queue.
    - Full Scapy packets and payloads are never queued or persisted.
    - One worker owns the FlowTracker.
    """

    def __init__(
        self,
        *,
        queue_capacity: int = 16384,
        history_capacity: int = 2000,
        anomaly_history_capacity: int = 500,
        allowed_interfaces: Iterable[str] = ("en0",),
        sniffer_factory: Callable[..., object] = AsyncSniffer,
        parser: Callable[[Packet], PacketObservation | None] = parse_packet,
        flow_tracker: FlowTracker | None = None,
        nids_engine: NIDSEngine | None = None,
        alert_handler: Callable[[NIDSAlert], None] | None = None,
        worker_join_timeout: float = 5.0,
        interface_lister: Callable[[], Iterable[str]] = get_if_list,
    ) -> None:
        if queue_capacity < 1:
            raise ValueError("queue_capacity must be at least one")

        if history_capacity < 1:
            raise ValueError("history_capacity must be at least one")

        if worker_join_timeout <= 0:
            raise ValueError(
                "worker_join_timeout must be greater than zero"
            )

        interfaces = frozenset(
            interface.strip()
            for interface in allowed_interfaces
            if isinstance(interface, str) and interface.strip()
        )

        if not interfaces:
            raise ValueError(
                "At least one allowed capture interface is required"
            )

        self._queue_capacity = queue_capacity
        self._history_capacity = history_capacity
        self._anomaly_history_capacity = anomaly_history_capacity
        self._queue: Queue[tuple[PacketObservation, bool] | PacketObservation] = Queue(
            maxsize=queue_capacity
        )
        self._allowed_interfaces = interfaces
        self._allowed_networks = ()
        self._capture_filter: str | None = None

        self._sniffer_factory = sniffer_factory
        self._parser = parser
        self._interface_lister = interface_lister
        self.flow_tracker = (
            flow_tracker if flow_tracker is not None else FlowTracker()
        )
        self.nids_engine = (
            nids_engine if nids_engine is not None else NIDSEngine()
        )
        self._alert_handler = alert_handler
        self._worker_join_timeout = worker_join_timeout

        self._lifecycle_lock = Lock()
        self._stats_lock = Lock()
        self._packet_lock = Lock()

        self._status: CaptureStatus = "stopped"
        self._interface: str | None = None

        self._stop_event: Event | None = None
        self._worker: Thread | None = None
        self._sniffer: object | None = None
        self._bpf_socket: object | None = None

        # Session counters
        self._captured_packets = 0
        self._parsed_packets = 0
        self._queued_packets = 0
        self._processed_packets = 0
        self._dropped_packets = 0
        self._ignored_non_ip_packets = 0
        self._ignored_out_of_scope_packets = 0
        self._malformed_packets = 0
        self._processing_errors = 0

        # Lifetime counters
        self._lifetime_captured_packets = 0
        self._lifetime_parsed_packets = 0
        self._lifetime_queued_packets = 0
        self._lifetime_processed_packets = 0
        self._lifetime_dropped_packets = 0
        self._lifetime_ignored_non_ip_packets = 0
        self._lifetime_ignored_out_of_scope_packets = 0
        self._lifetime_malformed_packets = 0
        self._lifetime_processing_errors = 0

        # Kernel capture snapshot (updated live when available and preserved on stop)
        self._last_kernel_received: int | None = None
        self._last_kernel_drops: int | None = None
        self._last_buffer_bytes: int | None = None
        self._last_kernel_status: KernelCaptureStatus = "unavailable"

        # Bounded packet & anomaly history
        self._recent_packets: deque[dict] = deque(maxlen=history_capacity)
        self._recent_anomalies: deque[dict] = deque(maxlen=anomaly_history_capacity)
        self._packet_counter: int = 0
        self._anomaly_counter: int = 0
        self._start_time: float | None = None
        self._capture_started_at: datetime | None = None
        self._capture_stopped_at: datetime | None = None

    def _reset_session_state(self) -> None:
        """Reset per-session counters and buffers while preserving lifetime totals."""
        self._captured_packets = 0
        self._parsed_packets = 0
        self._queued_packets = 0
        self._processed_packets = 0
        self._dropped_packets = 0
        self._ignored_non_ip_packets = 0
        self._ignored_out_of_scope_packets = 0
        self._malformed_packets = 0
        self._processing_errors = 0

        self._last_kernel_received = None
        self._last_kernel_drops = None
        self._last_buffer_bytes = None
        self._last_kernel_status = "unavailable"

        with self._packet_lock:
            self._recent_packets.clear()
            self._recent_anomalies.clear()
            self._packet_counter = 0
            self._anomaly_counter = 0
            now = datetime.now(timezone.utc)
            self._capture_started_at = now
            self._capture_stopped_at = None
            self._start_time = now.timestamp()

    def get_packets_with_meta(self, since_id: int = 0, limit: int = 100) -> dict:
        """Return packets after since_id along with retention-gap metadata."""
        with self._packet_lock:
            history_size = len(self._recent_packets)
            oldest_id = self._recent_packets[0]["id"] if self._recent_packets else 0
            newest_id = self._recent_packets[-1]["id"] if self._recent_packets else 0

            retention_gap = False
            dropped_before_cursor = 0
            if since_id > 0 and self._recent_packets and (since_id + 1) < oldest_id:
                retention_gap = True
                dropped_before_cursor = oldest_id - (since_id + 1)

            if since_id <= 0:
                packets = list(self._recent_packets)[-limit:]
            else:
                packets = [p for p in self._recent_packets if p["id"] > since_id][:limit]

            latest_id = packets[-1]["id"] if packets else (newest_id if retention_gap else since_id)
            has_more = bool(packets and packets[-1]["id"] < newest_id)

            return {
                "packets": packets,
                "latest_id": latest_id,
                "oldest_retained_id": oldest_id,
                "newest_retained_id": newest_id,
                "retention_gap": retention_gap,
                "dropped_before_cursor": dropped_before_cursor,
                "has_more": has_more,
                "history_size": history_size,
                "history_capacity": self._history_capacity,
            }

    def get_packets(self, since_id: int = 0, limit: int = 100) -> list[dict]:
        return self.get_packets_with_meta(since_id=since_id, limit=limit)["packets"]

    def get_anomalies(self, limit: int = 50, since_seq: int = 0) -> list[dict]:
        with self._packet_lock:
            if since_seq <= 0:
                return list(self._recent_anomalies)[-limit:]
            return [a for a in self._recent_anomalies if a.get("seq_id", 0) > since_seq][:limit]

    @property
    def status(self) -> CaptureStatus:
        with self._stats_lock:
            return self._status

    @property
    def capture_filter(self) -> str | None:
        with self._stats_lock:
            return self._capture_filter

    def stats(self) -> CaptureStats:
        bpf_socket = self._bpf_socket
        if bpf_socket is not None:
            recv, drop, buf_bytes, k_status = _query_bpf_stats(bpf_socket)
        else:
            recv, drop, buf_bytes, k_status = (
                self._last_kernel_received,
                self._last_kernel_drops,
                self._last_buffer_bytes,
                self._last_kernel_status,
            )

        with self._packet_lock:
            history_size = len(self._recent_packets)
            started_at = self._capture_started_at
            stopped_at = self._capture_stopped_at

        duration = 0.0
        if started_at is not None:
            end_dt = stopped_at if stopped_at is not None else datetime.now(timezone.utc)
            duration = max(0.0, round((end_dt - started_at).total_seconds(), 3))

        interface_drop_metrics: dict[str, int | str] | None = None
        if k_status == "available":
            interface_drop_metrics = {
                "source": "bsd_bpf_biocgstats",
                "received": recv if recv is not None else 0,
                "dropped": drop if drop is not None else 0,
            }

        with self._stats_lock:
            if bpf_socket is not None and k_status == "available":
                self._last_kernel_received = recv
                self._last_kernel_drops = drop
                self._last_buffer_bytes = buf_bytes
                self._last_kernel_status = k_status

            q_size = self._queue.qsize()
            ignored_total = self._ignored_non_ip_packets + self._ignored_out_of_scope_packets
            return CaptureStats(
                status=self._status,
                interface=self._interface,
                captured_packets=self._captured_packets,
                queued_packets=self._queued_packets,
                processed_packets=self._processed_packets,
                dropped_packets=self._dropped_packets,
                ignored_packets=ignored_total,
                processing_errors=self._processing_errors,
                queue_size=q_size,
                callback_packets_received=self._captured_packets,
                parsed_packets=self._parsed_packets,
                queue_dropped_packets=self._dropped_packets,
                ignored_non_ip_packets=self._ignored_non_ip_packets,
                ignored_out_of_scope_packets=self._ignored_out_of_scope_packets,
                malformed_packets=self._malformed_packets,
                current_queue_size=q_size,
                maximum_queue_capacity=self._queue_capacity,
                packet_history_size=history_size,
                packet_history_capacity=self._history_capacity,
                capture_started_at=started_at.isoformat() if started_at is not None else None,
                capture_duration=duration,
                capture_interface=self._interface,
                active_capture_filter=self._capture_filter,
                kernel_capture_received=recv,
                kernel_capture_drops=drop,
                kernel_capture_status=k_status,
                interface_drop_metrics=interface_drop_metrics,
                capture_buffer_bytes=buf_bytes,
                lifetime_callback_packets_received=self._lifetime_captured_packets,
                lifetime_parsed_packets=self._lifetime_parsed_packets,
                lifetime_queued_packets=self._lifetime_queued_packets,
                lifetime_processed_packets=self._lifetime_processed_packets,
                lifetime_queue_dropped_packets=self._lifetime_dropped_packets,
                lifetime_ignored_non_ip_packets=self._lifetime_ignored_non_ip_packets,
                lifetime_ignored_out_of_scope_packets=self._lifetime_ignored_out_of_scope_packets,
                lifetime_malformed_packets=self._lifetime_malformed_packets,
                lifetime_processing_errors=self._lifetime_processing_errors,
            )

    @staticmethod
    def _validate_networks(
        allowed_networks: Iterable[str],
    ) -> tuple:
        """
        Parse and normalize the explicitly approved network boundaries.

        Strict=False normalizes valid host-address CIDRs to their
        canonical network representation.
        """
        if isinstance(allowed_networks, (str, bytes)):
            raise ValueError(
                "Allowed networks must be an iterable of CIDR strings"
            )

        try:
            values = tuple(allowed_networks)
        except TypeError as exc:
            raise ValueError(
                "Allowed networks must be an iterable of CIDR strings"
            ) from exc

        if not values:
            raise ValueError(
                "At least one approved CIDR network is required"
            )

        networks = set()

        for value in values:
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Every approved network must be a CIDR string")

            try:
                networks.add(ip_network(value.strip(), strict=False))
            except ValueError as exc:
                raise ValueError(
                    f"Invalid approved CIDR network: {value!r}"
                ) from exc

        return tuple(
            sorted(
                networks,
                key=lambda network: (
                    network.version,
                    int(network.network_address),
                    network.prefixlen,
                ),
            )
        )

    @staticmethod
    def _build_capture_filter(networks: tuple) -> str:
        """
        Build a BPF filter using only normalized ipaddress networks.

        User-provided strings are never interpolated directly.
        """
        clauses = []
        for network in networks:
            if network.prefixlen == 0:
                clauses.append("ip" if network.version == 4 else "ip6")
            elif (network.version == 4 and network.prefixlen == 32) or (
                network.version == 6 and network.prefixlen == 128
            ):
                clauses.append(f"host {network.network_address}")
            else:
                clauses.append(f"net {network.with_prefixlen}")

        return "(" + " or ".join(clauses) + ")"

    def _observation_is_in_scope(
        self,
        observation: PacketObservation,
    ) -> bool:
        try:
            source = ip_address(observation.source_ip)
            destination = ip_address(observation.destination_ip)
        except ValueError as exc:
            raise MalformedPacketError(
                "Packet parser returned an invalid IP address"
            ) from exc

        for network in self._allowed_networks:
            source_in_scope = (
                source.version == network.version and source in network
            )
            destination_in_scope = (
                destination.version == network.version and destination in network
            )

            if source_in_scope or destination_in_scope:
                return True

        return False

    def _on_packet(self, packet: Packet) -> None:
        """Parse, validate scope, and enqueue metadata without blocking."""
        with self._stats_lock:
            self._captured_packets += 1
            self._lifetime_captured_packets += 1

        try:
            observation = self._parser(packet)
        except MalformedPacketError as exc:
            logger.debug("Malformed packet dropped in callback: %s", exc)
            with self._stats_lock:
                self._malformed_packets += 1
                self._lifetime_malformed_packets += 1
                self._processing_errors += 1
                self._lifetime_processing_errors += 1
            return
        except Exception as exc:
            logger.warning("Unexpected packet parser failure: %s", exc)
            with self._stats_lock:
                self._processing_errors += 1
                self._lifetime_processing_errors += 1
            return

        if observation is None:
            with self._stats_lock:
                self._ignored_non_ip_packets += 1
                self._lifetime_ignored_non_ip_packets += 1
            return

        with self._stats_lock:
            self._parsed_packets += 1
            self._lifetime_parsed_packets += 1

        try:
            in_scope = self._observation_is_in_scope(observation)
        except MalformedPacketError as exc:
            logger.debug("Invalid IP in parsed observation: %s", exc)
            with self._stats_lock:
                self._malformed_packets += 1
                self._lifetime_malformed_packets += 1
                self._processing_errors += 1
                self._lifetime_processing_errors += 1
            return
        except Exception as exc:
            logger.warning("Scope validation error: %s", exc)
            with self._stats_lock:
                self._processing_errors += 1
                self._lifetime_processing_errors += 1
            return

        if not in_scope:
            with self._stats_lock:
                self._ignored_out_of_scope_packets += 1
                self._lifetime_ignored_out_of_scope_packets += 1

        try:
            self._queue.put_nowait((observation, in_scope))
        except Full:
            with self._stats_lock:
                self._dropped_packets += 1
                self._lifetime_dropped_packets += 1
            return

        with self._stats_lock:
            self._queued_packets += 1
            self._lifetime_queued_packets += 1

    @staticmethod
    def _format_protocol_and_info(observation: PacketObservation) -> tuple[str, str, str]:
        dport = observation.destination_port
        sport = observation.source_port
        flags_desc = format_tcp_flags(observation.tcp_flags)

        if observation.transport_protocol == "arp":
            op_label = "Request" if observation.arp_op == 1 else "Reply" if observation.arp_op == 2 else f"Op={observation.arp_op}"
            protocol = "ARP"
            info = f"ARP {op_label}: {observation.source_ip} → {observation.destination_ip} Len={observation.packet_length}"
            return protocol, flags_desc, info

        if observation.dns_present or dport == 53 or sport == 53:
            protocol = "DNS"
            info = f"Standard query/response ({sport} → {dport}) Len={observation.packet_length}"
            return protocol, flags_desc, info

        if observation.transport_protocol == "tcp":
            if dport in (80, 8080) or sport in (80, 8080):
                protocol = "HTTP"
            elif dport in (443, 8443) or sport in (443, 8443):
                protocol = "TLS"
            elif dport == 22 or sport == 22:
                protocol = "SSH"
            else:
                protocol = "TCP"
            info = f"{sport} → {dport} {flags_desc} Len={observation.packet_length}".strip()
            return protocol, flags_desc, info

        if observation.transport_protocol == "udp":
            protocol = "UDP"
            info = f"{sport} → {dport} Len={observation.packet_length}"
            return protocol, flags_desc, info

        if observation.transport_protocol == "icmpv6":
            protocol = "ICMPv6"
            info = f"ICMPv6 Type={observation.icmp_type} Code={observation.icmp_code} Len={observation.packet_length}"
            return protocol, flags_desc, info

        if observation.transport_protocol == "icmp" or observation.icmp_type is not None:
            protocol = "ICMP"
            info = f"ICMP Type={observation.icmp_type} Code={observation.icmp_code} Len={observation.packet_length}"
            return protocol, flags_desc, info

        protocol = f"IPv{observation.ip_version}"
        ext = f" [{','.join(observation.ipv6_ext_headers)}]" if observation.ipv6_ext_headers else ""
        info = f"Network layer frame ({protocol}{ext}) Len={observation.packet_length}"
        return protocol, flags_desc, info

    def _process_queue(self, stop_event: Event) -> None:
        """Single worker responsible for flow updates, NIDS rules, and packet history."""
        while not stop_event.is_set() or not self._queue.empty():
            try:
                queued_item = self._queue.get(timeout=0.1)
            except Empty:
                try:
                    self.flow_tracker.expire()
                except Exception as exc:
                    logger.warning("Flow tracker expiration failed: %s", exc)
                    with self._stats_lock:
                        self._processing_errors += 1
                        self._lifetime_processing_errors += 1
                continue

            if isinstance(queued_item, tuple):
                observation, in_scope = queued_item
            else:
                observation, in_scope = queued_item, True

            try:
                had_fatal_error = False
                flow_snapshot = None

                if in_scope:
                    try:
                        flow_snapshot = self.flow_tracker.update(observation)
                    except Exception as exc:
                        had_fatal_error = True
                        logger.warning("Flow tracker update failed: %s", exc)
                        with self._stats_lock:
                            self._processing_errors += 1
                            self._lifetime_processing_errors += 1

                alerts: list[NIDSAlert] = []
                if in_scope:
                    try:
                        alerts = list(self.nids_engine.process(observation))
                    except Exception as exc:
                        logger.warning("NIDS engine processing failed: %s", exc)
                        with self._stats_lock:
                            self._processing_errors += 1
                            self._lifetime_processing_errors += 1

                # Optional ML flow classification on active multi-packet flows
                ml_prediction_label: str | None = None
                ml_confidence: float | None = None
                ml_model_version_id: str | None = None

                if (
                    flow_snapshot is not None
                    and flow_snapshot.total_packets >= 3
                    and flow_snapshot.total_packets % 5 == 0
                ):
                    try:
                        from backend.app.schemas.ml import FlowFeaturesInput
                        from backend.app.services.ml.prediction_service import predict_flow

                        duration_ms = max(
                            1.0,
                            (flow_snapshot.last_seen - flow_snapshot.first_seen).total_seconds()
                            * 1000.0,
                        )
                        ml_input = FlowFeaturesInput(
                            src_port=observation.source_port or 0,
                            dst_port=observation.destination_port or 0,
                            proto_code=6 if observation.transport_protocol == "tcp" else 17,
                            packet_count=flow_snapshot.total_packets,
                            byte_count=flow_snapshot.total_bytes,
                            duration_ms=duration_ms,
                            tcp_flags_syn=flow_snapshot.syn_count,
                            tcp_flags_ack=flow_snapshot.ack_count,
                            tcp_flags_fin=flow_snapshot.fin_count,
                            tcp_flags_rst=flow_snapshot.rst_count,
                        )
                        ml_result = predict_flow(ml_input)
                        ml_prediction_label = ml_result.prediction
                        ml_confidence = round(float(ml_result.confidence), 4)
                        ml_model_version_id = ml_result.model_version_id
                        if (
                            ml_result.prediction == "ATTACK"
                            and ml_result.confidence >= 0.85
                        ):
                            ml_alert = self.nids_engine.create_external_alert(
                                rule_id="NIDS-ML-001",
                                name="ML Flow Anomaly (Random Forest)",
                                severity="high",
                                source=observation.source_ip,
                                destination=observation.destination_ip,
                                timestamp=observation.captured_at.timestamp(),
                                description=(
                                    f"ML classifier flagged flow as ATTACK "
                                    f"({ml_result.confidence * 100:.1f}% confidence)."
                                ),
                                evidence=(
                                    f"model={ml_result.model_version_id}, "
                                    f"packets={flow_snapshot.total_packets}, "
                                    f"bytes={flow_snapshot.total_bytes}"
                                ),
                                dedup_target=f"{observation.destination_ip}:{observation.destination_port}",
                            )
                            if ml_alert is not None:
                                alerts.append(ml_alert)
                    except Exception as exc:
                        logger.debug("Optional ML flow classification skipped: %s", exc)

                if alerts and self._alert_handler is not None:
                    for alert in alerts:
                        try:
                            self._alert_handler(alert)
                        except Exception as exc:
                            logger.warning("Alert handler failed for %s: %s", alert.rule_id, exc)
                            with self._stats_lock:
                                self._processing_errors += 1
                                self._lifetime_processing_errors += 1

                # Format Wireshark-compatible packet telemetry
                try:
                    protocol, flags_desc, info = self._format_protocol_and_info(observation)
                    dport = observation.destination_port
                    sport = observation.source_port

                    is_anomaly = bool(alerts)
                    first_alert = alerts[0] if alerts else None
                    anomaly_rule = first_alert.name if first_alert else None
                    anomaly_rule_id = first_alert.rule_id if first_alert else None
                    anomaly_severity = first_alert.severity if first_alert else None
                    anomaly_desc = first_alert.description if first_alert else None

                    with self._packet_lock:
                        self._packet_counter += 1
                        pkt_id = self._packet_counter
                        base_time = (
                            self._start_time
                            if self._start_time is not None
                            else observation.captured_at.timestamp()
                        )
                        rel_time = max(0.0, round(observation.captured_at.timestamp() - base_time, 4))

                        record = {
                            "id": pkt_id,
                            "time": observation.captured_at.strftime("%H:%M:%S.%f")[:-3],
                            "timestamp": observation.captured_at.isoformat(),
                            "time_rel": rel_time,
                            "source_ip": observation.source_ip,
                            "source_port": sport,
                            "source": f"{observation.source_ip}:{sport}" if sport is not None else observation.source_ip,
                            "destination_ip": observation.destination_ip,
                            "destination_port": dport,
                            "destination": f"{observation.destination_ip}:{dport}" if dport is not None else observation.destination_ip,
                            "ip_version": observation.ip_version,
                            "network_protocol": observation.network_protocol,
                            "l2_protocol": observation.l2_protocol,
                            "protocol": protocol,
                            "length": observation.packet_length,
                            "tcp_flags": observation.tcp_flags,
                            "flags_desc": flags_desc,
                            "info": info,
                            "provenance": observation.provenance,
                            "in_scope": in_scope,
                            "is_anomaly": is_anomaly,
                            "anomaly_rule": anomaly_rule,
                            "anomaly_rule_id": anomaly_rule_id,
                            "anomaly_severity": anomaly_severity,
                            "ml_prediction": ml_prediction_label,
                            "ml_confidence": ml_confidence,
                            "ml_model_version_id": ml_model_version_id,
                        }

                        self._recent_packets.append(record)

                        if is_anomaly:
                            self._anomaly_counter += 1
                            seq_id = self._anomaly_counter
                            anomaly_record = {
                                "id": f"anom-{pkt_id}",
                                "seq_id": seq_id,
                                "packet_id": pkt_id,
                                "timestamp": observation.captured_at.isoformat(),
                                "time": record["time"],
                                "rule_id": anomaly_rule_id or anomaly_rule or "ANOMALY_FLOW",
                                "name": anomaly_rule or "Suspicious Network Event",
                                "severity": (anomaly_severity or "medium").upper(),
                                "source": record["source"],
                                "destination": record["destination"],
                                "protocol": protocol,
                                "description": anomaly_desc or info,
                                "evidence": f"Packet #{pkt_id} [{protocol}] {flags_desc} Len={observation.packet_length}".strip(),
                                "provenance": "DERIVED",
                                "ml_prediction": ml_prediction_label,
                                "ml_confidence": ml_confidence,
                                "ml_model_version_id": ml_model_version_id,
                            }
                            self._recent_anomalies.append(anomaly_record)
                except Exception as exc:
                    had_fatal_error = True
                    logger.warning("Packet telemetry formatting failed: %s", exc)
                    with self._stats_lock:
                        self._processing_errors += 1
                        self._lifetime_processing_errors += 1

                if not had_fatal_error:
                    with self._stats_lock:
                        self._processed_packets += 1
                        self._lifetime_processed_packets += 1
            finally:
                self._queue.task_done()

    def _open_live_bpf_socket(self, interface: str) -> object | None:
        """
        Open a Scapy BPF socket synchronously without a kernel BPF filter
        so all interface frames are visible to the capture callback.
        Raises ValueError/PermissionError immediately if the interface is missing
        or /dev/bpf cannot be opened.
        """
        try:
            available = set(str(i).strip() for i in self._interface_lister())
        except Exception:
            available = set()

        if available and interface not in available:
            raise ValueError(
                f"Interface {interface!r} is not available on this host"
            )

        try:
            return resolve_iface(interface).l2listen()(
                type=ETH_P_ALL,
                iface=interface,
            )
        except PermissionError as exc:
            raise PermissionError(
                f"BPF capture permission denied for interface {interface!r}. "
                "On macOS, ensure the process user is in the 'access_bpf' group "
                "with read access to /dev/bpf*."
            ) from exc

    def start(
        self,
        interface: str,
        allowed_networks: Iterable[str],
    ) -> None:
        """
        Start capture on an authorized interface and approved CIDR scope.

        The caller must resolve scope authorization before invoking this
        method. The service independently enforces the supplied boundaries.
        """
        with self._lifecycle_lock:
            networks = self._validate_networks(allowed_networks)

            if not isinstance(interface, str) or not interface.strip():
                raise ValueError("A valid capture interface is required")

            interface = interface.strip()

            with self._stats_lock:
                if self._status != "stopped":
                    raise RuntimeError(
                        f"Cannot start capture while status is {self._status}"
                    )

                if interface not in self._allowed_interfaces:
                    raise ValueError(
                        f"Interface {interface!r} is not authorized"
                    )

                self._status = "starting"
                self._interface = interface
                self._allowed_networks = networks
                self._capture_filter = None
                self._reset_session_state()

            stop_event = Event()
            worker = Thread(
                target=self._process_queue,
                args=(stop_event,),
                name="cyberguard-packet-processor",
                daemon=True,
            )

            sniffer = None
            bpf_socket = None

            try:
                if self._sniffer_factory is AsyncSniffer:
                    bpf_socket = self._open_live_bpf_socket(interface)
                    self._bpf_socket = bpf_socket
                    sniffer = self._sniffer_factory(
                        opened_socket=bpf_socket,
                        prn=self._on_packet,
                        store=False,
                    )
                else:
                    sniffer = self._sniffer_factory(
                        iface=interface,
                        filter=None,
                        prn=self._on_packet,
                        store=False,
                    )

                self._stop_event = stop_event
                self._worker = worker
                self._sniffer = sniffer

                worker.start()
                sniffer.start()

                sniffer_exc = getattr(sniffer, "exception", None)
                if sniffer_exc is not None:
                    raise sniffer_exc

            except Exception:
                sniffer_stopped = sniffer is None

                if sniffer is not None:
                    try:
                        sniffer.stop(join=True)
                        sniffer_stopped = True
                    except Exception:
                        sniffer_stopped = False

                if bpf_socket is not None:
                    try:
                        bpf_socket.close()
                    except Exception:
                        pass
                    self._bpf_socket = None

                stop_event.set()

                if worker.is_alive():
                    worker.join(timeout=self._worker_join_timeout)

                with self._stats_lock:
                    self._status = "failed"

                if not worker.is_alive():
                    self._worker = None
                    self._stop_event = None

                if sniffer_stopped:
                    self._sniffer = None
                    self._allowed_networks = ()
                    self._capture_filter = None

                raise

            with self._stats_lock:
                self._status = "running"

    def stop(self) -> CaptureStats:
        """Stop capture and drain queued observations before returning."""
        with self._lifecycle_lock:
            with self._stats_lock:
                current_status = self._status

                if current_status == "failed":
                    raise RuntimeError(
                        "Capture service is in a failed state"
                    )

                if current_status == "stopped":
                    already_stopped = True
                elif current_status == "running":
                    already_stopped = False
                    self._status = "stopping"
                else:
                    raise RuntimeError(
                        f"Cannot stop capture while status is {current_status}"
                    )

            if already_stopped:
                return self.stats()

            sniffer_error: Exception | None = None

            # Snapshot kernel BPF stats before stopping/closing the socket
            if self._bpf_socket is not None:
                recv, drop, buf_bytes, k_status = _query_bpf_stats(self._bpf_socket)
                with self._stats_lock:
                    self._last_kernel_received = recv
                    self._last_kernel_drops = drop
                    self._last_buffer_bytes = buf_bytes
                    self._last_kernel_status = k_status

            try:
                if self._sniffer is not None:
                    self._sniffer.stop(join=True)
            except Exception as exc:
                sniffer_error = exc
            finally:
                if self._bpf_socket is not None:
                    try:
                        self._bpf_socket.close()
                    except Exception:
                        pass
                    self._bpf_socket = None

                if self._stop_event is not None:
                    self._stop_event.set()

                if self._worker is not None:
                    self._worker.join(
                        timeout=self._worker_join_timeout
                    )

            if self._worker is not None and self._worker.is_alive():
                with self._stats_lock:
                    self._status = "failed"

                raise RuntimeError(
                    "Packet processing worker did not stop in time"
                )

            if sniffer_error is None:
                self._sniffer = None

            self._worker = None
            self._stop_event = None

            with self._packet_lock:
                self._capture_stopped_at = datetime.now(timezone.utc)

            with self._stats_lock:
                self._status = (
                    "failed" if sniffer_error is not None else "stopped"
                )

                if sniffer_error is None:
                    self._allowed_networks = ()
                    self._capture_filter = None

            if sniffer_error is not None:
                raise RuntimeError(
                    "Packet capture failed while stopping"
                ) from sniffer_error

            return self.stats()
