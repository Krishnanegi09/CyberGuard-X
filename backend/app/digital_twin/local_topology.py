from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import ipaddress
import platform
import re
import socket
import subprocess


@dataclass(frozen=True, slots=True)
class LocalListeningService:
    port: int
    protocol: str
    process: str
    bind_address: str
    provenance: str = "OBSERVED"


@dataclass(frozen=True, slots=True)
class LocalConnectedNetwork:
    interface: str
    network_name: str
    connection_type: str
    subnet_cidr: str | None
    gateway_ip: str | None
    gateway_mac: str | None
    dns_servers: list[str] = field(default_factory=list)
    ipv6_prefix: str | None = None
    status: str = "connected"
    provenance: str = "OBSERVED"


@dataclass(frozen=True, slots=True)
class LocalSystemHost:
    hostname: str
    os: str
    interface: str
    ipv4: str | None
    ipv6: str | None
    mac: str | None
    listening_services: list[LocalListeningService] = field(default_factory=list)
    active_connection_count: int = 0
    provenance: str = "OBSERVED"


@dataclass(frozen=True, slots=True)
class ConnectedSystemNode:
    id: str
    ip: str
    mac: str | None
    scope: str  # LAN | EXTERNAL | LOOPBACK
    protocols: list[str]
    remote_ports: list[int]
    local_processes: list[str]
    states: list[str]
    connection_count: int
    source: str  # lsof_active_socket | arp_neighbor | ndp_neighbor
    provenance: str = "OBSERVED"


@dataclass(frozen=True, slots=True)
class LocalNetworkTopology:
    network: LocalConnectedNetwork
    local_system: LocalSystemHost
    connected_systems: list[ConnectedSystemNode]
    total_connected_systems: int
    collected_at: str
    provenance: str = "OBSERVED"


def _run_cmd(args: list[str], timeout: float = 2.5) -> str:
    """Run a read-only OS inspection command safely without a shell."""
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.stdout or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def parse_default_route(netstat_output: str) -> tuple[str | None, str | None, str | None]:
    """Parse `netstat -rn` for (ipv4_gateway, ipv6_gateway, default_interface)."""
    ipv4_gw: str | None = None
    ipv6_gw: str | None = None
    default_iface: str | None = None

    for raw_line in netstat_output.splitlines():
        parts = raw_line.split()
        if len(parts) < 4:
            continue
        if parts[0] != "default":
            continue
        gw = parts[1]
        # netstat -rn columns: Destination Gateway Flags [Netif ...]
        # Find interface column (e.g. en0, utun0, lo0)
        iface = parts[3] if len(parts) >= 4 else None
        if iface and iface.startswith(("utun", "llw", "awdl", "lo")):
            continue
        if ":" in gw:
            if ipv6_gw is None:
                ipv6_gw = gw.split("%")[0]
                if default_iface is None and iface:
                    default_iface = iface
        else:
            if ipv4_gw is None:
                ipv4_gw = gw
                if iface:
                    default_iface = iface

    return ipv4_gw, ipv6_gw, default_iface


def parse_ifconfig_interface(ifconfig_output: str) -> dict[str, str | None]:
    """Parse `ifconfig <iface>` output for IPv4, netmask, IPv6, MAC, and status."""
    ipv4: str | None = None
    netmask_hex: str | None = None
    ipv6_global: str | None = None
    ipv6_link: str | None = None
    mac: str | None = None
    status: str = "unknown"

    for raw_line in ifconfig_output.splitlines():
        line = raw_line.strip()
        if line.startswith("ether "):
            parts = line.split()
            if len(parts) >= 2:
                mac = parts[1]
        elif line.startswith("inet "):
            m_ip = re.search(r"inet\s+(\d+\.\d+\.\d+\.\d+)", line)
            m_mask = re.search(r"netmask\s+(0x[0-9a-fA-F]+)", line)
            if m_ip and ipv4 is None:
                ipv4 = m_ip.group(1)
            if m_mask and netmask_hex is None:
                netmask_hex = m_mask.group(1)
        elif line.startswith("inet6 "):
            m_ip6 = re.search(r"inet6\s+([0-9a-fA-F:]+)", line)
            if m_ip6:
                addr6 = m_ip6.group(1)
                if addr6.startswith("fe80:"):
                    if ipv6_link is None:
                        ipv6_link = addr6
                elif not addr6.startswith("::1") and ipv6_global is None:
                    ipv6_global = addr6
        elif line.startswith("status:"):
            status = line.split(":", 1)[1].strip()

    subnet_cidr: str | None = None
    if ipv4 and netmask_hex:
        try:
            mask_int = int(netmask_hex, 16)
            mask_str = str(ipaddress.IPv4Address(mask_int))
            net = ipaddress.IPv4Network(f"{ipv4}/{mask_str}", strict=False)
            subnet_cidr = str(net)
        except ValueError:
            subnet_cidr = f"{ipv4}/32"
    elif ipv4:
        subnet_cidr = f"{ipv4}/32"

    ipv6 = ipv6_global or ipv6_link
    ipv6_prefix: str | None = None
    if ipv6_global:
        try:
            net6 = ipaddress.IPv6Network(f"{ipv6_global}/64", strict=False)
            ipv6_prefix = str(net6)
        except ValueError:
            ipv6_prefix = None

    return {
        "ipv4": ipv4,
        "ipv6": ipv6,
        "ipv6_prefix": ipv6_prefix,
        "mac": mac,
        "subnet_cidr": subnet_cidr,
        "status": "connected" if status == "active" or ipv4 or ipv6_global else "disconnected",
    }


def parse_arp_and_ndp(arp_output: str, ndp_output: str, self_ips: set[str]) -> dict[str, str]:
    """Return mapping of neighbor IP -> MAC address, filtering multicast/broadcast/self."""
    neighbors: dict[str, str] = {}

    for line in arp_output.splitlines():
        m = re.search(r"\((\d+\.\d+\.\d+\.\d+)\)\s+at\s+([0-9a-fA-F:]+)", line)
        if not m:
            continue
        ip_str, mac_str = m.group(1), m.group(2)
        if ip_str in self_ips:
            continue
        try:
            addr = ipaddress.IPv4Address(ip_str)
            if addr.is_multicast or addr.is_loopback or ip_str.endswith(".255"):
                continue
        except ValueError:
            continue
        neighbors[ip_str] = mac_str

    for line in ndp_output.splitlines():
        parts = line.split()
        if len(parts) < 3 or parts[0] == "Neighbor":
            continue
        ip_raw, mac_str = parts[0], parts[1]
        if mac_str == "(incomplete)" or ":" not in mac_str:
            continue
        ip_clean = ip_raw.split("%")[0]
        if ip_clean in self_ips or ip_clean.startswith(("ff", "::1")):
            continue
        neighbors.setdefault(ip_clean, mac_str)

    return neighbors


def parse_dns_servers(scutil_output: str) -> list[str]:
    """Extract unique DNS nameservers from `scutil --dns`."""
    servers: list[str] = []
    seen: set[str] = set()
    for line in scutil_output.splitlines():
        m = re.search(r"nameserver\[\d+\]\s*:\s*(\S+)", line)
        if m:
            ns = m.group(1)
            if ns not in seen:
                seen.add(ns)
                servers.append(ns)
    return servers[:4]


def _split_host_port(endpoint: str) -> tuple[str, int | None]:
    """Split `192.0.0.2:59448` or `[2001:4860::8888]:443` or `*:7000`."""
    ep = endpoint.strip()
    if ep.startswith("["):
        m = re.match(r"^\[([^\]]+)\]:(\d+|\*)$", ep)
        if m:
            ip_part = m.group(1).split("%")[0]
            port_part = int(m.group(2)) if m.group(2).isdigit() else None
            return ip_part, port_part
    if ":" in ep:
        host, port_s = ep.rsplit(":", 1)
        host = host.split("%")[0]
        port = int(port_s) if port_s.isdigit() else None
        return host, port
    return ep, None


def _classify_ip_scope(ip_str: str) -> str:
    try:
        addr = ipaddress.ip_address(ip_str)
        if addr.is_loopback:
            return "LOOPBACK"
        if addr.is_private or addr.is_link_local:
            return "LAN"
        return "EXTERNAL"
    except ValueError:
        return "EXTERNAL"


def parse_lsof_connections(
    lsof_output: str,
) -> tuple[list[LocalListeningService], dict[str, dict]]:
    """
    Parse `lsof -i -n -P` into:
    - listening_services: deduplicated list of LocalListeningService
    - remote_map: remote_ip -> aggregated connection metadata
    """
    listening: list[LocalListeningService] = []
    seen_listen: set[tuple[int, str, str]] = set()
    remote_map: dict[str, dict] = {}

    for line in lsof_output.splitlines():
        if line.startswith("COMMAND ") or not line.strip():
            continue
        parts = line.split()
        if len(parts) < 9:
            continue
        process = parts[0].replace("\\x20", " ")
        proto = next((p for p in parts if p in ("TCP", "UDP")), "TCP")
        name_col = parts[8] if len(parts) == 9 else " ".join(parts[8:])

        state = ""
        m_state = re.search(r"\(([^)]+)\)\s*$", name_col)
        if m_state:
            state = m_state.group(1)
            name_col = name_col[: m_state.start()].strip()

        if "->" in name_col:
            _, remote_ep = name_col.split("->", 1)
            remote_ip, remote_port = _split_host_port(remote_ep)
            if not remote_ip or remote_ip == "*":
                continue
            entry = remote_map.setdefault(
                remote_ip,
                {
                    "protocols": set(),
                    "remote_ports": set(),
                    "local_processes": set(),
                    "states": set(),
                    "connection_count": 0,
                },
            )
            entry["protocols"].add(proto)
            if remote_port is not None:
                entry["remote_ports"].add(remote_port)
            entry["local_processes"].add(process)
            if state:
                entry["states"].add(state)
            elif proto == "UDP":
                entry["states"].add("CONNECTED")
            entry["connection_count"] += 1
        elif state == "LISTEN":
            bind_addr, listen_port = _split_host_port(name_col)
            if listen_port is None:
                continue
            key = (listen_port, proto, process)
            if key not in seen_listen:
                seen_listen.add(key)
                listening.append(
                    LocalListeningService(
                        port=listen_port,
                        protocol=proto,
                        process=process,
                        bind_address=bind_addr or "*",
                        provenance="OBSERVED",
                    )
                )

    listening.sort(key=lambda s: (s.port, s.process))
    return listening, remote_map


def collect_local_topology() -> LocalNetworkTopology:
    """Collect real-time observed topology of the connected network, this laptop, and connected systems."""
    now_iso = datetime.now(timezone.utc).isoformat()
    netstat_out = _run_cmd(["netstat", "-rn"])
    gw_v4, gw_v6, default_iface = parse_default_route(netstat_out)
    iface = default_iface or "en0"

    ifconfig_out = _run_cmd(["ifconfig", iface])
    if_info = parse_ifconfig_interface(ifconfig_out)

    # Detect Wi-Fi SSID if on macOS
    network_name = f"Interface {iface}"
    conn_type = "Ethernet"
    if platform.system() == "Darwin":
        airport_out = _run_cmd(["networksetup", "-getairportnetwork", iface])
        m_ssid = re.search(r"Current Wi-Fi Network:\s*(.+)", airport_out)
        if m_ssid:
            network_name = m_ssid.group(1).strip()
            conn_type = "Wi-Fi"
        elif "Wi-Fi" in airport_out or iface == "en0":
            conn_type = "Wi-Fi / LAN"

    self_ips: set[str] = {"127.0.0.1", "::1"}
    if if_info["ipv4"]:
        self_ips.add(if_info["ipv4"])
    if if_info["ipv6"]:
        self_ips.add(if_info["ipv6"])

    arp_out = _run_cmd(["arp", "-an"])
    ndp_out = _run_cmd(["ndp", "-an"])
    neighbors = parse_arp_and_ndp(arp_out, ndp_out, self_ips)

    gateway_ip = gw_v4 or gw_v6
    gateway_mac = neighbors.get(gateway_ip) if gateway_ip else None
    dns_servers = parse_dns_servers(_run_cmd(["scutil", "--dns"]))

    lsof_out = _run_cmd(["lsof", "-i", "-n", "-P"])
    listening_services, remote_map = parse_lsof_connections(lsof_out)

    connected_systems: list[ConnectedSystemNode] = []
    seen_ips: set[str] = set()

    # 1. Active socket connections from this laptop
    for remote_ip, info in remote_map.items():
        seen_ips.add(remote_ip)
        connected_systems.append(
            ConnectedSystemNode(
                id=f"sys-{remote_ip}",
                ip=remote_ip,
                mac=neighbors.get(remote_ip),
                scope=_classify_ip_scope(remote_ip),
                protocols=sorted(info["protocols"]),
                remote_ports=sorted(info["remote_ports"])[:8],
                local_processes=sorted(info["local_processes"])[:6],
                states=sorted(info["states"])[:4],
                connection_count=info["connection_count"],
                source="lsof_active_socket",
                provenance="OBSERVED",
            )
        )

    # 2. LAN neighbors observed in ARP/NDP not already in active sockets (excluding gateway)
    for neigh_ip, neigh_mac in neighbors.items():
        if neigh_ip in seen_ips or neigh_ip == gateway_ip:
            continue
        seen_ips.add(neigh_ip)
        connected_systems.append(
            ConnectedSystemNode(
                id=f"sys-{neigh_ip}",
                ip=neigh_ip,
                mac=neigh_mac,
                scope=_classify_ip_scope(neigh_ip),
                protocols=[],
                remote_ports=[],
                local_processes=[],
                states=["ARP_REACHABLE" if ":" not in neigh_ip else "NDP_REACHABLE"],
                connection_count=0,
                source="arp_neighbor" if ":" not in neigh_ip else "ndp_neighbor",
                provenance="OBSERVED",
            )
        )

    scope_rank = {"LAN": 0, "EXTERNAL": 1, "LOOPBACK": 2}
    connected_systems.sort(
        key=lambda c: (scope_rank.get(c.scope, 3), -c.connection_count, c.ip)
    )
    total_connected = len(connected_systems)

    mac_ver = platform.mac_ver()[0]
    os_label = (
        f"macOS {mac_ver} ({platform.machine()})"
        if platform.system() == "Darwin" and mac_ver
        else f"{platform.system()} {platform.release()} ({platform.machine()})"
    )

    network = LocalConnectedNetwork(
        interface=iface,
        network_name=network_name,
        connection_type=conn_type,
        subnet_cidr=if_info["subnet_cidr"],
        gateway_ip=gateway_ip,
        gateway_mac=gateway_mac,
        dns_servers=dns_servers,
        ipv6_prefix=if_info["ipv6_prefix"],
        status=if_info["status"] or "connected",
        provenance="OBSERVED",
    )

    local_system = LocalSystemHost(
        hostname=socket.gethostname(),
        os=os_label,
        interface=iface,
        ipv4=if_info["ipv4"],
        ipv6=if_info["ipv6"],
        mac=if_info["mac"],
        listening_services=listening_services[:20],
        active_connection_count=sum(c.connection_count for c in connected_systems),
        provenance="OBSERVED",
    )

    return LocalNetworkTopology(
        network=network,
        local_system=local_system,
        connected_systems=connected_systems[:40],
        total_connected_systems=total_connected,
        collected_at=now_iso,
        provenance="OBSERVED",
    )


def local_topology_to_dict(topo: LocalNetworkTopology) -> dict:
    return asdict(topo)
