from __future__ import annotations

import ipaddress
import platform
import re
import socket
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass(frozen=True, slots=True)
class NetworkInterfaceInfo:
    interface: str
    status: str  # active | inactive
    mac_address: str | None = None
    ipv4_addresses: list[str] = field(default_factory=list)
    ipv6_addresses: list[str] = field(default_factory=list)
    netmask: str | None = None
    broadcast: str | None = None
    is_primary: bool = False


@dataclass(frozen=True, slots=True)
class ConnectedNetworkInfo:
    id: str
    name: str
    interface: str
    subnet_cidr: str | None = None
    gateway_ip: str | None = None
    gateway_mac: str | None = None
    dns_servers: list[str] = field(default_factory=list)
    ssid: str | None = None
    status: str = "connected"
    provenance: str = "OBSERVED"


@dataclass(frozen=True, slots=True)
class ListeningServiceInfo:
    port: int
    protocol: str
    process: str
    bind_address: str


@dataclass(frozen=True, slots=True)
class LocalSystemInfo:
    id: str
    hostname: str
    os: str
    architecture: str
    primary_ip: str | None = None
    mac_address: str | None = None
    active_interface: str | None = None
    interfaces: list[NetworkInterfaceInfo] = field(default_factory=list)
    listening_ports: list[ListeningServiceInfo] = field(default_factory=list)
    provenance: str = "OBSERVED"


@dataclass(frozen=True, slots=True)
class ConnectedSystemInfo:
    id: str
    ip: str
    hostname: str | None = None
    mac_address: str | None = None
    interface: str | None = None
    relationship: str = "remote_peer"  # gateway | lan_neighbor | remote_peer | local_service
    protocols: list[str] = field(default_factory=list)
    remote_ports: list[int] = field(default_factory=list)
    local_ports: list[int] = field(default_factory=list)
    processes: list[str] = field(default_factory=list)
    states: list[str] = field(default_factory=list)
    connection_count: int = 0
    provenance: str = "OBSERVED"


@dataclass(frozen=True, slots=True)
class LocalHostTopology:
    networks: list[ConnectedNetworkInfo]
    system: LocalSystemInfo
    connected_systems: list[ConnectedSystemInfo]
    collected_at: str
    provenance: str = "OBSERVED"


def _run_cmd(args: list[str], timeout: float = 2.5) -> str:
    """Run a read-only OS inspection command using an argument list (never a shell)."""
    try:
        proc = subprocess.run(
            args,
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.stdout or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _split_host_port(endpoint: str) -> tuple[str, int | None]:
    """Parse IPv4 (`1.2.3.4:443`), IPv6 (`[fe80::1]:443`), or wildcard (`*:80`) endpoints."""
    ep = endpoint.strip()
    if ep.startswith("["):
        end_bracket = ep.find("]")
        if end_bracket != -1:
            host = ep[1:end_bracket]
            rest = ep[end_bracket + 1 :]
            port = int(rest[1:]) if rest.startswith(":") and rest[1:].isdigit() else None
            return host, port
    if ":" in ep:
        host, maybe_port = ep.rsplit(":", 1)
        if maybe_port.isdigit():
            return host, int(maybe_port)
        if maybe_port == "*":
            return host, None
    return ep, None


def _strip_zone_id(ip: str) -> str:
    return ip.split("%", 1)[0]


def _normalize_mac(mac: str | None) -> str | None:
    if not mac or mac in ("(incomplete)", "ff:ff:ff:ff:ff:ff"):
        return None
    return mac.lower()


def _parse_ifconfig(output: str, primary_iface: str | None) -> list[NetworkInterfaceInfo]:
    """Parse `ifconfig` output into active non-loopback/non-tunnel interfaces (plus lo0 if needed)."""
    interfaces: list[NetworkInterfaceInfo] = []
    current_name: str | None = None
    current_lines: list[str] = []

    def flush() -> None:
        if not current_name:
            return
        block = "\n".join(current_lines)
        is_up = "UP" in block and "status: active" in block
        if current_name == "lo0":
            is_up = "UP" in block and "RUNNING" in block
        # Only include interfaces that are actually active or have an IP address
        mac_match = re.search(r"ether\s+([0-9a-fA-F:]{17})", block)
        ipv4_matches = re.findall(
            r"inet\s+(\d+\.\d+\.\d+\.\d+)(?:\s+netmask\s+(0x[0-9a-fA-F]+|\d+\.\d+\.\d+\.\d+))?(?:\s+broadcast\s+(\d+\.\d+\.\d+\.\d+))?",
            block,
        )
        ipv6_matches = re.findall(r"inet6\s+([0-9a-fA-F:]+(?:%[a-zA-Z0-9]+)?)", block)

        ipv4s = [m[0] for m in ipv4_matches]
        netmask_raw = ipv4_matches[0][1] if ipv4_matches and ipv4_matches[0][1] else None
        broadcast = ipv4_matches[0][2] if ipv4_matches and ipv4_matches[0][2] else None
        netmask = None
        if netmask_raw:
            if netmask_raw.startswith("0x"):
                try:
                    netmask = str(ipaddress.IPv4Address(int(netmask_raw, 16)))
                except ValueError:
                    netmask = netmask_raw
            else:
                netmask = netmask_raw

        if not (is_up and (ipv4s or ipv6_matches)):
            return
        # Skip internal Apple peer-to-peer / utun unless they carry an IPv4 address
        if current_name.startswith(("awdl", "llw", "anpi", "ap", "bridge", "gif", "stf")) and not ipv4s:
            return

        interfaces.append(
            NetworkInterfaceInfo(
                interface=current_name,
                status="active" if is_up else "inactive",
                mac_address=mac_match.group(1).lower() if mac_match else None,
                ipv4_addresses=ipv4s,
                ipv6_addresses=ipv6_matches,
                netmask=netmask,
                broadcast=broadcast,
                is_primary=(current_name == primary_iface),
            )
        )

    for line in output.splitlines():
        if line and not line[0].isspace():
            flush()
            current_name = line.split(":", 1)[0].strip()
            current_lines = [line]
        elif current_name:
            current_lines.append(line)
    flush()
    return interfaces


def _parse_default_routes(output: str) -> dict[str, str]:
    """Return mapping of interface -> default gateway IP from `netstat -rn`."""
    gateways: dict[str, str] = {}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[0] == "default":
            gw = parts[1]
            iface = parts[3]
            if gw.startswith("link#") or gw.endswith("%" + iface) or "%" in gw:
                # Prefer IPv4 default gateway if already present, else store cleaned IPv6
                if iface not in gateways:
                    gateways[iface] = _strip_zone_id(gw)
            else:
                # IPv4 gateway takes priority as primary display gateway
                gateways[iface] = gw
    return gateways


def _parse_neighbors(arp_output: str, ndp_output: str) -> dict[str, tuple[str | None, str | None]]:
    """Return IP -> (mac_address, interface) from `arp -an` and `ndp -an`."""
    neighbors: dict[str, tuple[str | None, str | None]] = {}

    for line in arp_output.splitlines():
        # ? (192.0.0.1) at 62:fd:a6:5:2e:64 on en0 ifscope [ethernet]
        m = re.search(r"\((\d+\.\d+\.\d+\.\d+)\)\s+at\s+(\S+)\s+on\s+(\S+)", line)
        if m:
            ip, mac, iface = m.group(1), _normalize_mac(m.group(2)), m.group(3)
            if mac:
                neighbors[ip] = (mac, iface)

    for line in ndp_output.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0] != "Neighbor":
            ip = _strip_zone_id(parts[0])
            mac = _normalize_mac(parts[1])
            iface = parts[2]
            if mac and ip not in neighbors:
                neighbors[ip] = (mac, iface)

    return neighbors


def _parse_dns_servers() -> list[str]:
    out = _run_cmd(["scutil", "--dns"])
    servers: list[str] = []
    for line in out.splitlines():
        m = re.search(r"nameserver\[\d+\]\s*:\s*(\S+)", line)
        if m and m.group(1) not in servers:
            servers.append(m.group(1))
    if not servers:
        try:
            with open("/etc/resolv.conf", encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("nameserver"):
                        parts = line.split()
                        if len(parts) >= 2 and parts[1] not in servers:
                            servers.append(parts[1])
        except OSError:
            pass
    return servers[:6]


def _get_wifi_ssid(interface: str) -> str | None:
    out = _run_cmd(["networksetup", "-getairportnetwork", interface], timeout=1.5)
    m = re.search(r"Current Wi-Fi Network:\s*(.+)", out)
    if m:
        return m.group(1).strip()
    return None


def _compute_cidr(ip: str, netmask: str | None) -> str | None:
    if not ip or not netmask:
        return None
    try:
        net = ipaddress.IPv4Network(f"{ip}/{netmask}", strict=False)
        return str(net)
    except ValueError:
        return None


def _parse_lsof(
    output: str,
    local_ips: set[str],
) -> tuple[list[ListeningServiceInfo], dict[str, dict[str, object]]]:
    """Parse `lsof -i -n -P` into listening services and remote/local connected peers."""
    listening_seen: set[tuple[int, str, str, str]] = set()
    listening: list[ListeningServiceInfo] = []
    peers: dict[str, dict[str, object]] = {}

    for line in output.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 9:
            continue
        process = parts[0].replace("\\x20", " ")
        # Find TCP or UDP token
        proto = None
        addr_idx = -1
        for idx, tok in enumerate(parts):
            if tok in ("TCP", "UDP"):
                proto = tok
                addr_idx = idx + 1
                break
        if not proto or addr_idx >= len(parts):
            continue

        addr_spec = parts[addr_idx]
        state = parts[addr_idx + 1].strip("()") if addr_idx + 1 < len(parts) else ("UDP" if proto == "UDP" else "ACTIVE")

        if "->" not in addr_spec:
            if state == "LISTEN":
                bind_host, port = _split_host_port(addr_spec)
                if port is not None:
                    key = (port, proto, process, bind_host)
                    if key not in listening_seen:
                        listening_seen.add(key)
                        listening.append(
                            ListeningServiceInfo(
                                port=port,
                                protocol=proto,
                                process=process,
                                bind_address=bind_host,
                            )
                        )
            continue

        local_ep, remote_ep = addr_spec.split("->", 1)
        _, local_port = _split_host_port(local_ep)
        remote_host, remote_port = _split_host_port(remote_ep)
        remote_ip = _strip_zone_id(remote_host)
        if not remote_ip or remote_ip == "*":
            continue

        entry = peers.setdefault(
            remote_ip,
            {
                "protocols": set(),
                "remote_ports": set(),
                "local_ports": set(),
                "processes": set(),
                "states": set(),
                "count": 0,
                "is_loopback": remote_ip in ("127.0.0.1", "::1") or remote_ip in local_ips,
            },
        )
        entry["protocols"].add(proto)  # type: ignore[attr-defined]
        if remote_port is not None:
            entry["remote_ports"].add(remote_port)  # type: ignore[attr-defined]
        if local_port is not None:
            entry["local_ports"].add(local_port)  # type: ignore[attr-defined]
        entry["processes"].add(process)  # type: ignore[attr-defined]
        entry["states"].add(state)  # type: ignore[attr-defined]
        entry["count"] = int(entry["count"]) + 1  # type: ignore[arg-type]

    listening.sort(key=lambda item: (item.port, item.protocol, item.process))
    return listening, peers


def collect_local_host_topology() -> LocalHostTopology:
    """
    Collect real-time local network, local laptop/system, and connected peer systems
    from live OS telemetry (`ifconfig`, `netstat`, `arp`, `ndp`, `lsof`).
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    hostname = socket.gethostname()
    os_label = f"{platform.system()} {platform.release()} ({platform.machine()})"

    route_out = _run_cmd(["netstat", "-rn"])
    gateways = _parse_default_routes(route_out)
    # Primary interface is the first non-utun default route (typically en0 on macOS)
    primary_iface = next(
        (iface for iface in gateways if not iface.startswith("utun")),
        next(iter(gateways), None),
    )

    ifconfig_out = _run_cmd(["ifconfig"])
    interfaces = _parse_ifconfig(ifconfig_out, primary_iface)
    if not primary_iface and interfaces:
        primary_iface = next((i.interface for i in interfaces if i.interface != "lo0"), interfaces[0].interface)

    arp_out = _run_cmd(["arp", "-an"])
    ndp_out = _run_cmd(["ndp", "-an"])
    neighbors = _parse_neighbors(arp_out, ndp_out)
    dns_servers = _parse_dns_servers()

    local_ips: set[str] = {"127.0.0.1", "::1"}
    primary_ip: str | None = None
    primary_mac: str | None = None

    for iface in interfaces:
        for ip in iface.ipv4_addresses:
            local_ips.add(ip)
        for ip6 in iface.ipv6_addresses:
            local_ips.add(_strip_zone_id(ip6))
        if iface.interface == primary_iface:
            primary_ip = iface.ipv4_addresses[0] if iface.ipv4_addresses else (
                _strip_zone_id(iface.ipv6_addresses[0]) if iface.ipv6_addresses else None
            )
            primary_mac = iface.mac_address

    if not primary_ip:
        for iface in interfaces:
            if iface.interface != "lo0" and iface.ipv4_addresses:
                primary_ip = iface.ipv4_addresses[0]
                primary_mac = iface.mac_address
                break

    networks: list[ConnectedNetworkInfo] = []
    gateway_ips: set[str] = set()
    for iface in interfaces:
        if iface.interface == "lo0":
            continue
        gw_ip = gateways.get(iface.interface)
        if gw_ip:
            gateway_ips.add(gw_ip)
        gw_mac = neighbors.get(gw_ip, (None, None))[0] if gw_ip else None
        cidr = _compute_cidr(iface.ipv4_addresses[0], iface.netmask) if iface.ipv4_addresses else None
        ssid = _get_wifi_ssid(iface.interface) if iface.interface.startswith("en") else None
        net_label = ssid or (f"Network {cidr}" if cidr else f"Interface {iface.interface}")
        networks.append(
            ConnectedNetworkInfo(
                id=f"net-{iface.interface}",
                name=net_label,
                interface=iface.interface,
                subnet_cidr=cidr,
                gateway_ip=gw_ip,
                gateway_mac=gw_mac,
                dns_servers=dns_servers if iface.interface == primary_iface else [],
                ssid=ssid,
                status="connected" if iface.status == "active" else "disconnected",
                provenance="OBSERVED",
            )
        )

    lsof_out = _run_cmd(["lsof", "-i", "-n", "-P"], timeout=3.0)
    listening_ports, lsof_peers = _parse_lsof(lsof_out, local_ips)

    connected_systems: list[ConnectedSystemInfo] = []
    seen_ips: set[str] = set()

    # 1. Include active remote/local peers from lsof socket connections
    for ip, info in lsof_peers.items():
        seen_ips.add(ip)
        mac, iface = neighbors.get(ip, (None, None))
        if ip in gateway_ips:
            rel = "gateway"
        elif info["is_loopback"]:
            rel = "local_service"
        elif mac is not None or ip.startswith(("192.168.", "10.", "172.16.", "192.0.0.", "fe80:")):
            rel = "lan_neighbor"
        else:
            rel = "remote_peer"

        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "-", ip)
        connected_systems.append(
            ConnectedSystemInfo(
                id=f"peer-{safe_id}",
                ip=ip,
                hostname=None,
                mac_address=mac,
                interface=iface,
                relationship=rel,
                protocols=sorted(info["protocols"]),  # type: ignore[arg-type]
                remote_ports=sorted(info["remote_ports"]),  # type: ignore[arg-type]
                local_ports=sorted(info["local_ports"]),  # type: ignore[arg-type]
                processes=sorted(info["processes"]),  # type: ignore[arg-type]
                states=sorted(info["states"]),  # type: ignore[arg-type]
                connection_count=int(info["count"]),  # type: ignore[arg-type]
                provenance="OBSERVED",
            )
        )

    # 2. Include gateway & LAN ARP/NDP neighbors not already in lsof_peers (excluding self & multicast)
    for ip, (mac, iface) in neighbors.items():
        if ip in seen_ips or ip in local_ips:
            continue
        if ip.startswith(("224.", "239.", "ff02:", "ff01:")):
            continue
        if primary_mac and mac == primary_mac:
            continue
        rel = "gateway" if ip in gateway_ips else "lan_neighbor"
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "-", ip)
        connected_systems.append(
            ConnectedSystemInfo(
                id=f"peer-{safe_id}",
                ip=ip,
                hostname=None,
                mac_address=mac,
                interface=iface,
                relationship=rel,
                protocols=[],
                remote_ports=[],
                local_ports=[],
                processes=[],
                states=["NEIGHBOR_CACHE"],
                connection_count=0,
                provenance="OBSERVED",
            )
        )

    # Sort connected systems: gateway first, then lan_neighbor, then remote_peer, then local_service, then by connection count
    order = {"gateway": 0, "lan_neighbor": 1, "remote_peer": 2, "local_service": 3}
    connected_systems.sort(key=lambda s: (order.get(s.relationship, 9), -s.connection_count, s.ip))

    system_info = LocalSystemInfo(
        id="local-system",
        hostname=hostname,
        os=os_label,
        architecture=platform.machine(),
        primary_ip=primary_ip,
        mac_address=primary_mac,
        active_interface=primary_iface,
        interfaces=interfaces,
        listening_ports=listening_ports,
        provenance="OBSERVED",
    )

    return LocalHostTopology(
        networks=networks,
        system=system_info,
        connected_systems=connected_systems,
        collected_at=now_iso,
        provenance="OBSERVED",
    )
