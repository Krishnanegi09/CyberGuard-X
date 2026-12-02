from datetime import datetime, timezone

import pytest
from scapy.layers.dns import DNS, DNSQR
from scapy.layers.inet import ICMP, IP, TCP, UDP
from scapy.layers.inet6 import (
    ICMPv6EchoRequest,
    IPv6,
    IPv6ExtHdrHopByHop,
    IPv6ExtHdrRouting,
)
from scapy.layers.l2 import ARP, Ether
from scapy.packet import Raw

from backend.app.services.monitoring.packet_parser import (
    MalformedPacketError,
    parse_packet,
)

CAPTURE_TIMESTAMP = 1_700_000_000


def make_packet(packet):
    packet.time = CAPTURE_TIMESTAMP
    return packet


def test_parse_ipv4_tcp_packet():
    packet = make_packet(
        Ether(src="00:11:22:33:44:55", dst="66:77:88:99:aa:bb")
        / IP(src="192.0.2.10", dst="198.51.100.20")
        / TCP(sport=51515, dport=443, flags="S")
    )

    observation = parse_packet(packet)

    assert observation is not None
    assert observation.source_ip == "192.0.2.10"
    assert observation.destination_ip == "198.51.100.20"
    assert observation.ip_version == 4
    assert observation.transport_protocol == "tcp"
    assert observation.source_port == 51515
    assert observation.destination_port == 443
    assert observation.tcp_flags == 2
    assert observation.l2_protocol == "Ethernet"
    assert observation.source_mac == "00:11:22:33:44:55"
    assert observation.destination_mac == "66:77:88:99:aa:bb"
    assert observation.provenance == "OBSERVED"
    assert observation.packet_length == len(packet)
    assert observation.dns_present is False
    assert observation.captured_at == datetime.fromtimestamp(
        CAPTURE_TIMESTAMP,
        tz=timezone.utc,
    )


def test_parse_ipv4_udp_dns_packet_without_retaining_query():
    packet = make_packet(
        Ether()
        / IP(src="192.0.2.10", dst="192.0.2.53")
        / UDP(sport=53000, dport=53)
        / DNS(
            rd=1,
            qd=DNSQR(qname="example.com"),
        )
    )

    observation = parse_packet(packet)

    assert observation is not None
    assert observation.transport_protocol == "udp"
    assert observation.source_port == 53000
    assert observation.destination_port == 53
    assert observation.tcp_flags is None
    assert observation.dns_present is True
    assert not hasattr(observation, "dns_query")


def test_parse_ipv4_icmp_packet():
    packet = make_packet(
        Ether()
        / IP(src="192.0.2.10", dst="192.0.2.20")
        / ICMP(type=8, code=0)
    )

    observation = parse_packet(packet)

    assert observation is not None
    assert observation.ip_version == 4
    assert observation.transport_protocol == "icmp"
    assert observation.icmp_type == 8
    assert observation.icmp_code == 0
    assert observation.source_port is None
    assert observation.destination_port is None
    assert observation.tcp_flags is None


def test_parse_ipv6_tcp_packet():
    packet = make_packet(
        Ether()
        / IPv6(src="2001:db8::10", dst="2001:db8::20")
        / TCP(sport=44444, dport=22, flags="SA")
    )

    observation = parse_packet(packet)

    assert observation is not None
    assert observation.ip_version == 6
    assert observation.transport_protocol == "tcp"
    assert observation.source_ip == "2001:db8::10"
    assert observation.destination_ip == "2001:db8::20"
    assert observation.source_port == 44444
    assert observation.destination_port == 22
    assert observation.tcp_flags == 0x12


def test_parse_ipv6_udp_packet():
    packet = make_packet(
        Ether()
        / IPv6(
            src="2001:db8::10",
            dst="2001:db8::20",
        )
        / UDP(sport=40000, dport=3478)
    )

    observation = parse_packet(packet)

    assert observation is not None
    assert observation.source_ip == "2001:db8::10"
    assert observation.destination_ip == "2001:db8::20"
    assert observation.ip_version == 6
    assert observation.transport_protocol == "udp"
    assert observation.source_port == 40000
    assert observation.destination_port == 3478
    assert observation.tcp_flags is None


def test_parse_ipv6_icmpv6_and_extension_headers():
    packet = make_packet(
        Ether()
        / IPv6(src="::1", dst="::1")
        / IPv6ExtHdrHopByHop()
        / IPv6ExtHdrRouting()
        / ICMPv6EchoRequest(id=1, seq=1)
    )

    observation = parse_packet(packet)

    assert observation is not None
    assert observation.ip_version == 6
    assert observation.transport_protocol == "icmpv6"
    assert observation.icmp_type == 128
    assert observation.icmp_code == 0
    assert "HopByHop" in observation.ipv6_ext_headers
    assert "Routing" in observation.ipv6_ext_headers


def test_parse_arp_packet():
    packet = make_packet(
        Ether(src="aa:bb:cc:dd:ee:ff", dst="ff:ff:ff:ff:ff:ff")
        / ARP(
            op=1,
            psrc="192.0.2.10",
            pdst="192.0.2.20",
        )
    )

    observation = parse_packet(packet)

    assert observation is not None
    assert observation.transport_protocol == "arp"
    assert observation.network_protocol == "ARP"
    assert observation.ip_version == 0
    assert observation.arp_op == 1
    assert observation.source_ip == "192.0.2.10"
    assert observation.destination_ip == "192.0.2.20"


def test_ignore_unsupported_non_ip_packet():
    packet = make_packet(
        Ether(type=0x88CC)
        / Raw(load=b"synthetic-lldp-frame")
    )

    assert parse_packet(packet) is None


def test_reject_invalid_packet_timestamp():
    packet = Ether() / IP(
        src="192.0.2.10",
        dst="192.0.2.20",
    ) / TCP()

    packet.time = "invalid"

    with pytest.raises(MalformedPacketError, match="Packet timestamp is invalid"):
        parse_packet(packet)


def test_reject_malformed_ip_address():
    packet = make_packet(
        Ether()
        / ARP(psrc="not-an-ip", pdst="192.0.2.20")
    )
    with pytest.raises(MalformedPacketError, match="Invalid ARP source IP"):
        parse_packet(packet)
