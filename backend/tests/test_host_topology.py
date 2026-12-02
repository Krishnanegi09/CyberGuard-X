from __future__ import annotations

from dataclasses import asdict

from backend.app.digital_twin.host_topology import (
    _parse_default_routes,
    _parse_ifconfig,
    _parse_lsof,
    _parse_neighbors,
    collect_local_host_topology,
)
from backend.app.schemas.twin import (
    ConnectedNetworkSchema,
    ConnectedSystemSchema,
    ListeningServiceSchema,
    LocalHostTopologySchema,
    LocalSystemSchema,
    NetworkInterfaceSchema,
    TwinGraphResponse,
)


def test_parse_ifconfig_and_routes_and_neighbors():
    ifconfig_sample = """lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
\tinet 127.0.0.1 netmask 0xff000000
\tinet6 ::1 prefixlen 128
en0: flags=88e3<UP,BROADCAST,SMART,RUNNING,NOARP,SIMPLEX,MULTICAST> mtu 1500
\tether 92:75:b6:2d:c1:89
\tinet 192.168.1.42 netmask 0xffffff00 broadcast 192.168.1.255
\tinet6 fe80::10a3:f475:b34c:bb2f%en0 prefixlen 64
\tstatus: active
"""
    routes_sample = """Destination        Gateway            Flags               Netif Expire
default            192.168.1.1        UGScg                 en0
"""
    arp_sample = "? (192.168.1.1) at 62:fd:a6:05:2e:64 on en0 ifscope [ethernet]\n"
    ndp_sample = "Neighbor Linklayer Address Netif Expire St Flgs Prbs\nfe80::1%en0 62:fd:a6:05:2e:64 en0 4s D R\n"

    gateways = _parse_default_routes(routes_sample)
    assert gateways == {"en0": "192.168.1.1"}

    interfaces = _parse_ifconfig(ifconfig_sample, primary_iface="en0")
    assert len(interfaces) == 2
    en0 = next(i for i in interfaces if i.interface == "en0")
    assert en0.is_primary is True
    assert en0.mac_address == "92:75:b6:2d:c1:89"
    assert en0.ipv4_addresses == ["192.168.1.42"]
    assert en0.netmask == "255.255.255.0"

    neighbors = _parse_neighbors(arp_sample, ndp_sample)
    assert neighbors["192.168.1.1"] == ("62:fd:a6:05:2e:64", "en0")


def test_parse_lsof_listening_and_peers():
    lsof_sample = """COMMAND     PID USER   FD   TYPE DEVICE SIZE/OFF NODE NAME
postgres    729 user    8u  IPv4 0x123 0t0 TCP 127.0.0.1:5433 (LISTEN)
Google    12969 user   22u  IPv6 0x456 0t0 UDP [2409:40d2:3052:eba7::1]:59448->[2001:4860:4860::8888]:443
rapportd    659 user   18u  IPv4 0x789 0t0 TCP 192.168.1.42:60492->192.168.1.10:63753 (ESTABLISHED)
"""
    listening, peers = _parse_lsof(lsof_sample, local_ips={"127.0.0.1", "192.168.1.42"})
    assert len(listening) == 1
    assert listening[0].port == 5433
    assert listening[0].process == "postgres"

    assert "2001:4860:4860::8888" in peers
    assert peers["2001:4860:4860::8888"]["remote_ports"] == {443}
    assert "192.168.1.10" in peers
    assert peers["192.168.1.10"]["processes"] == {"rapportd"}


def test_collect_local_host_topology_and_schema():
    topo = collect_local_host_topology()
    assert topo.provenance == "OBSERVED"
    assert topo.system.hostname
    assert topo.system.provenance == "OBSERVED"

    schema = LocalHostTopologySchema(
        networks=[ConnectedNetworkSchema(**asdict(n)) for n in topo.networks],
        system=LocalSystemSchema(
            id=topo.system.id,
            hostname=topo.system.hostname,
            os=topo.system.os,
            architecture=topo.system.architecture,
            primary_ip=topo.system.primary_ip,
            mac_address=topo.system.mac_address,
            active_interface=topo.system.active_interface,
            interfaces=[NetworkInterfaceSchema(**asdict(i)) for i in topo.system.interfaces],
            listening_ports=[ListeningServiceSchema(**asdict(p)) for p in topo.system.listening_ports],
            provenance="OBSERVED",
        ),
        connected_systems=[ConnectedSystemSchema(**asdict(cs)) for cs in topo.connected_systems],
        collected_at=topo.collected_at,
        provenance="OBSERVED",
    )
    resp = TwinGraphResponse(
        nodes=[],
        edges=[],
        total_nodes=0,
        local_topology=schema,
        provenance="DERIVED",
    )
    assert resp.local_topology is not None
    assert resp.local_topology.system.hostname == topo.system.hostname
