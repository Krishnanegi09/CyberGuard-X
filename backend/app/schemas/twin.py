from typing import Literal

from pydantic import BaseModel, Field


class TwinNode(BaseModel):
    id: str
    name: str
    ip: str
    os: str
    asset_type: str = "server"
    criticality: Literal["LOW", "MEDIUM", "HIGH", "CROWN_JEWEL"] = "MEDIUM"
    zone: Literal["DMZ", "INTERNAL", "CROWN_JEWELS"]
    status: Literal["normal", "compromised", "protected"] = "normal"
    availability: Literal["online", "stale", "offline"] = "online"
    services: list[str] = Field(default_factory=list)
    open_ports: list[int] = Field(default_factory=list)
    findings: list[str] = Field(default_factory=list)
    connected_to: list[str] = Field(default_factory=list)
    first_seen: str | None = None
    last_seen: str | None = None
    provenance: Literal["OBSERVED", "DERIVED", "SIMULATED"] = "OBSERVED"


class TwinEdge(BaseModel):
    source: str
    target: str
    protocol: str = "TCP"
    evidence_source: str = "zone_reachability_model"
    observed_at: str | None = None
    is_attack_path: bool = False
    provenance: Literal["DERIVED", "SIMULATED"] = "DERIVED"


class TwinWeakness(BaseModel):
    id: str
    node_id: str
    node_name: str
    ip: str
    zone: Literal["DMZ", "INTERNAL", "CROWN_JEWELS"]
    severity: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
    cve_id: str | None = None
    affected_software: str = ""
    weakness: str
    attacker_impact: str
    resolution: str
    verification_status: Literal["potential", "verified"] = "verified"
    source: str = "nmap_port_observation"
    discovered_at: str | None = None
    target_port: int | None = None
    provenance: Literal["DERIVED", "OBSERVED"] = "DERIVED"


class TwinAttackStep(BaseModel):
    node_id: str
    name: str
    ip: str
    zone: str
    action: str
    vulnerability: str


class TwinAttackPath(BaseModel):
    id: int
    title: str
    score: int
    likelihood: Literal["CRITICAL", "HIGH", "MEDIUM"]
    choke_point_node_id: str
    choke_point_name: str
    mitigation: str
    assumptions: list[str] = Field(default_factory=list)
    steps: list[TwinAttackStep] = Field(default_factory=list)


class TwinSyncStatus(BaseModel):
    sync_state: Literal["SYNCHRONIZED", "STALE", "DISCONNECTED"]
    last_sync_at: str | None = None
    total_assets: int = 0
    online_assets: int = 0
    stale_assets: int = 0
    offline_assets: int = 0
    new_assets_24h: int = 0
    sources: list[str] = Field(default_factory=list)


class PredictiveRiskResponse(BaseModel):
    infrastructure_risk_score: int
    trend: str
    predicted_weaknesses: list[str] = Field(default_factory=list)
    model_version: str
    confidence: float
    limitations: str
    provenance: Literal["PREDICTED"] = "PREDICTED"


class ResolvingSnapshot(BaseModel):
    baseline_risk: int
    resolved_risk: int
    risk_reduction_pct: int
    severed_paths: int
    summary: str
    steps: list[str] = Field(default_factory=list)
    provenance: Literal["SIMULATED"] = "SIMULATED"


class NetworkInterfaceSchema(BaseModel):
    interface: str
    status: str
    mac_address: str | None = None
    ipv4_addresses: list[str] = Field(default_factory=list)
    ipv6_addresses: list[str] = Field(default_factory=list)
    netmask: str | None = None
    broadcast: str | None = None
    is_primary: bool = False


class ConnectedNetworkSchema(BaseModel):
    id: str
    name: str
    interface: str
    subnet_cidr: str | None = None
    gateway_ip: str | None = None
    gateway_mac: str | None = None
    dns_servers: list[str] = Field(default_factory=list)
    ssid: str | None = None
    status: str = "connected"
    provenance: Literal["OBSERVED"] = "OBSERVED"


class ListeningServiceSchema(BaseModel):
    port: int
    protocol: str
    process: str
    bind_address: str


class LocalSystemSchema(BaseModel):
    id: str
    hostname: str
    os: str
    architecture: str
    primary_ip: str | None = None
    mac_address: str | None = None
    active_interface: str | None = None
    interfaces: list[NetworkInterfaceSchema] = Field(default_factory=list)
    listening_ports: list[ListeningServiceSchema] = Field(default_factory=list)
    provenance: Literal["OBSERVED"] = "OBSERVED"


class ConnectedSystemSchema(BaseModel):
    id: str
    ip: str
    hostname: str | None = None
    mac_address: str | None = None
    interface: str | None = None
    relationship: Literal["gateway", "lan_neighbor", "remote_peer", "local_service"] = "remote_peer"
    protocols: list[str] = Field(default_factory=list)
    remote_ports: list[int] = Field(default_factory=list)
    local_ports: list[int] = Field(default_factory=list)
    processes: list[str] = Field(default_factory=list)
    states: list[str] = Field(default_factory=list)
    connection_count: int = 0
    provenance: Literal["OBSERVED"] = "OBSERVED"


class LocalHostTopologySchema(BaseModel):
    networks: list[ConnectedNetworkSchema] = Field(default_factory=list)
    system: LocalSystemSchema
    connected_systems: list[ConnectedSystemSchema] = Field(default_factory=list)
    collected_at: str
    provenance: Literal["OBSERVED"] = "OBSERVED"


class TwinGraphResponse(BaseModel):
    nodes: list[TwinNode]
    edges: list[TwinEdge]
    zones: list[str] = ["DMZ", "INTERNAL", "CROWN_JEWELS"]
    total_nodes: int
    sync_status: TwinSyncStatus | None = None
    predictive_risk: PredictiveRiskResponse | None = None
    weaknesses: list[TwinWeakness] = Field(default_factory=list)
    attack_paths: list[TwinAttackPath] = Field(default_factory=list)
    resolving_snapshot: ResolvingSnapshot | None = None
    local_topology: LocalHostTopologySchema | None = None
    generated_at: str | None = None
    provenance: Literal["OBSERVED", "DERIVED", "SIMULATED"] = "DERIVED"


class SimulationRequest(BaseModel):
    scenario: Literal[
        "close_port",
        "isolate_zone",
        "node_unavailable",
        "expose_port",
        "mitigate_all",
    ] = "mitigate_all"
    target_node_id: str | None = None
    target_port: int | None = Field(default=None, ge=1, le=65535)


class SimulationComparisonResponse(BaseModel):
    scenario: str
    baseline_risk: int
    simulated_risk: int
    risk_delta: int
    risk_reduction_pct: int
    baseline_paths_count: int
    simulated_paths_count: int
    severed_paths: int
    affected_assets: list[str] = Field(default_factory=list)
    recommendation: str
    provenance: Literal["SIMULATED"] = "SIMULATED"


class TwinHistoryEvent(BaseModel):
    timestamp: str
    event_type: Literal["DISCOVERY_SCAN", "ASSET_SEEN", "PORT_OBSERVED", "NIDS_ALERT"]
    summary: str
    provenance: Literal["OBSERVED", "DERIVED"] = "OBSERVED"


class TwinHistoryResponse(BaseModel):
    events: list[TwinHistoryEvent]
    total_events: int
    provenance: Literal["DERIVED"] = "DERIVED"
