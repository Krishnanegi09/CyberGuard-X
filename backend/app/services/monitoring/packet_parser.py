from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from ipaddress import ip_address
from typing import Literal

from scapy.layers.dns import DNS
from scapy.layers.inet import ICMP, IP, TCP, UDP
from scapy.layers.inet6 import (
    IPv6,
    IPv6ExtHdrDestOpt,
    IPv6ExtHdrFragment,
    IPv6ExtHdrHopByHop,
    IPv6ExtHdrRouting,
    _ICMPv6,
)
from scapy.layers.l2 import ARP, Ether, Loopback
from scapy.packet import Packet

TransportProtocol = Literal["tcp", "udp", "icmp", "icmpv6", "arp", "other"]

_IPV6_EXT_HEADER_NAMES: tuple[tuple[type, str], ...] = (
    (IPv6ExtHdrHopByHop, "HopByHop"),
    (IPv6ExtHdrRouting, "Routing"),
    (IPv6ExtHdrFragment, "Fragment"),
    (IPv6ExtHdrDestOpt, "DestOpt"),
)

_IPV6_EXT_NEXT_HEADERS: dict[int, str] = {
    0: "HopByHop",
    43: "Routing",
    44: "Fragment",
    50: "ESP",
    51: "AH",
    60: "DestOpt",
}


class MalformedPacketError(ValueError):
    """Raised when a captured packet has invalid or corrupted header metadata."""


@dataclass(frozen=True, slots=True)
class PacketObservation:
    captured_at: datetime
    source_ip: str
    destination_ip: str
    ip_version: int
    transport_protocol: TransportProtocol
    source_port: int | None
    destination_port: int | None
    tcp_flags: int | None
    packet_length: int
    dns_present: bool
    icmp_type: int | None = None
    icmp_code: int | None = None
    l2_protocol: str | None = None
    source_mac: str | None = None
    destination_mac: str | None = None
    eth_type: int | None = None
    network_protocol: str | None = None
    arp_op: int | None = None
    ipv6_next_header: int | None = None
    ipv6_ext_headers: tuple[str, ...] = ()
    provenance: Literal["OBSERVED"] = "OBSERVED"


def _extract_timestamp(packet: Packet) -> datetime:
    try:
        return datetime.fromtimestamp(
            float(packet.time),
            tz=timezone.utc,
        )
    except (AttributeError, TypeError, ValueError, OverflowError, OSError) as exc:
        raise MalformedPacketError("Packet timestamp is invalid") from exc


def _extract_l2_metadata(
    packet: Packet,
) -> tuple[str | None, str | None, str | None, int | None]:
    if Ether in packet:
        eth = packet[Ether]
        eth_type = getattr(eth, "type", None)
        try:
            eth_type_int = int(eth_type) if eth_type is not None else None
        except (TypeError, ValueError):
            eth_type_int = None
        src_mac = getattr(eth, "src", None)
        dst_mac = getattr(eth, "dst", None)
        return (
            "Ethernet",
            str(src_mac) if src_mac is not None else None,
            str(dst_mac) if dst_mac is not None else None,
            eth_type_int,
        )
    if Loopback in packet:
        lo = packet[Loopback]
        lo_type = getattr(lo, "type", None)
        try:
            lo_type_int = int(lo_type) if lo_type is not None else None
        except (TypeError, ValueError):
            lo_type_int = None
        return ("Loopback", None, None, lo_type_int)
    return (None, None, None, None)


def _safe_packet_length(packet: Packet, fallback_layer: Packet) -> int:
    # Scapy may rebuild an unresolved L2 packet when ``len(packet)`` is
    # requested. For IPv6/Ether packets that can trigger a live neighbor
    # lookup, which is unsafe and unnecessary for metadata-only inspection.
    # Prefer captured bytes and fall back to the packet's declared length.
    original = getattr(packet, "original", b"")
    if isinstance(original, (bytes, bytearray)) and len(original) > 0:
        return len(original)
    try:
        length = len(packet)
        if length > 0:
            return length
    except Exception:
        pass
    try:
        return len(bytes(fallback_layer))
    except Exception as exc:
        raise MalformedPacketError("Unable to determine packet length") from exc


def _validate_ip(raw_ip: object, label: str) -> str:
    if raw_ip is None:
        raise MalformedPacketError(f"Missing {label} IP address")
    ip_str = str(raw_ip).strip()
    try:
        ip_address(ip_str)
    except ValueError as exc:
        raise MalformedPacketError(f"Invalid {label} IP address: {ip_str!r}") from exc
    return ip_str


def _extract_ipv6_ext_headers(
    packet: Packet,
    network_layer: Packet,
) -> tuple[tuple[str, ...], int | None]:
    headers: list[str] = []
    for cls, name in _IPV6_EXT_HEADER_NAMES:
        if cls in packet:
            headers.append(name)

    nh = getattr(network_layer, "nh", None)
    try:
        nh_int = int(nh) if nh is not None else None
    except (TypeError, ValueError):
        nh_int = None

    if not headers and nh_int in _IPV6_EXT_NEXT_HEADERS:
        headers.append(_IPV6_EXT_NEXT_HEADERS[nh_int])

    # Walk extension header layers to find the final upper-layer next-header
    final_nh = nh_int
    current = getattr(network_layer, "payload", None)
    visited = 0
    while current is not None and visited < 16:
        visited += 1
        if isinstance(current, (IPv6ExtHdrHopByHop, IPv6ExtHdrRouting, IPv6ExtHdrFragment, IPv6ExtHdrDestOpt)):
            cur_nh = getattr(current, "nh", None)
            if cur_nh is not None:
                try:
                    final_nh = int(cur_nh)
                except (TypeError, ValueError):
                    pass
            current = getattr(current, "payload", None)
        else:
            break

    return tuple(headers), final_nh


def parse_packet(packet: Packet) -> PacketObservation | None:
    """
    Extract metadata from an IPv4, IPv6, or ARP packet.

    No packet payload, DNS query content, or application data is retained.
    Never performs network neighbor lookups.
    Returns None for unsupported non-IP/non-ARP frames.
    Raises MalformedPacketError for corrupted or invalid packets.
    """
    l2_protocol, source_mac, destination_mac, eth_type = _extract_l2_metadata(packet)

    if IP in packet:
        network_layer = packet[IP]
        ip_version = 4
        network_protocol = "IPv4"
    elif IPv6 in packet:
        network_layer = packet[IPv6]
        ip_version = 6
        network_protocol = "IPv6"
    elif ARP in packet:
        arp_layer = packet[ARP]
        captured_at = _extract_timestamp(packet)
        source_ip = _validate_ip(getattr(arp_layer, "psrc", None), "ARP source")
        destination_ip = _validate_ip(getattr(arp_layer, "pdst", None), "ARP destination")
        try:
            arp_op = int(arp_layer.op) if getattr(arp_layer, "op", None) is not None else None
        except (TypeError, ValueError) as exc:
            raise MalformedPacketError("Invalid ARP opcode") from exc
        hwsrc = getattr(arp_layer, "hwsrc", None)
        hwdst = getattr(arp_layer, "hwdst", None)
        return PacketObservation(
            captured_at=captured_at,
            source_ip=source_ip,
            destination_ip=destination_ip,
            ip_version=0,
            transport_protocol="arp",
            source_port=None,
            destination_port=None,
            tcp_flags=None,
            packet_length=_safe_packet_length(packet, arp_layer),
            dns_present=False,
            l2_protocol=l2_protocol,
            source_mac=str(hwsrc) if hwsrc is not None else source_mac,
            destination_mac=str(hwdst) if hwdst is not None else destination_mac,
            eth_type=eth_type if eth_type is not None else 0x0806,
            network_protocol="ARP",
            arp_op=arp_op,
        )
    else:
        return None

    captured_at = _extract_timestamp(packet)
    source_ip = _validate_ip(getattr(network_layer, "src", None), "source")
    destination_ip = _validate_ip(getattr(network_layer, "dst", None), "destination")

    ipv6_ext_headers: tuple[str, ...] = ()
    ipv6_next_header: int | None = None
    if ip_version == 6:
        ipv6_ext_headers, ipv6_next_header = _extract_ipv6_ext_headers(packet, network_layer)

    source_port: int | None = None
    destination_port: int | None = None
    tcp_flags: int | None = None
    icmp_type: int | None = None
    icmp_code: int | None = None

    try:
        if TCP in packet:
            transport_protocol: TransportProtocol = "tcp"
            transport = packet[TCP]
            source_port = int(transport.sport)
            destination_port = int(transport.dport)
            tcp_flags = int(transport.flags)
            if not (0 <= source_port <= 65535 and 0 <= destination_port <= 65535):
                raise MalformedPacketError("TCP port out of range")

        elif UDP in packet:
            transport_protocol = "udp"
            transport = packet[UDP]
            source_port = int(transport.sport)
            destination_port = int(transport.dport)
            if not (0 <= source_port <= 65535 and 0 <= destination_port <= 65535):
                raise MalformedPacketError("UDP port out of range")

        elif ip_version == 4 and ICMP in packet:
            transport_protocol = "icmp"
            icmp_layer = packet[ICMP]
            icmp_type = int(icmp_layer.type)
            icmp_code = int(icmp_layer.code)

        elif ip_version == 6:
            icmp6_cls = next(
                (layer for layer in packet.layers() if issubclass(layer, _ICMPv6)),
                None,
            )
            if icmp6_cls is not None:
                transport_protocol = "icmpv6"
                icmp6_layer = packet[icmp6_cls]
                icmp_type = int(getattr(icmp6_layer, "type", 0))
                icmp_code = int(getattr(icmp6_layer, "code", 0))
            elif ipv6_next_header == 58:
                transport_protocol = "icmpv6"
                icmp_type = 0
                icmp_code = 0
            else:
                transport_protocol = "other"

        else:
            transport_protocol = "other"
    except MalformedPacketError:
        raise
    except (TypeError, ValueError, AttributeError) as exc:
        raise MalformedPacketError("Malformed transport header") from exc

    packet_length = _safe_packet_length(packet, network_layer)

    return PacketObservation(
        captured_at=captured_at,
        source_ip=source_ip,
        destination_ip=destination_ip,
        ip_version=ip_version,
        transport_protocol=transport_protocol,
        source_port=source_port,
        destination_port=destination_port,
        tcp_flags=tcp_flags,
        packet_length=packet_length,
        dns_present=DNS in packet,
        icmp_type=icmp_type,
        icmp_code=icmp_code,
        l2_protocol=l2_protocol,
        source_mac=source_mac,
        destination_mac=destination_mac,
        eth_type=eth_type,
        network_protocol=network_protocol,
        ipv6_next_header=ipv6_next_header,
        ipv6_ext_headers=ipv6_ext_headers,
    )
