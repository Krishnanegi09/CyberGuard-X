import React, { useState, useEffect, useCallback } from 'react'
import {
  RefreshCw,
  AlertTriangle,
  Shield,
  ShieldCheck,
  ZoomIn,
  ZoomOut,
  Maximize2,
  Lock,
  ChevronRight,
  X,
  Radio,
  Wrench,
} from 'lucide-react'

interface ApiTwinNode {
  id: string
  name: string
  ip: string
  os: string
  zone: 'DMZ' | 'INTERNAL' | 'CROWN_JEWELS'
  status: 'normal' | 'compromised' | 'protected'
  services: string[]
  open_ports: number[]
  findings: string[]
  connected_to: string[]
  provenance: 'OBSERVED' | 'DERIVED' | 'SIMULATED'
}

interface ApiTwinEdge {
  source: string
  target: string
  protocol: string
  is_attack_path: boolean
  provenance: 'DERIVED' | 'SIMULATED'
}

interface ApiTwinWeakness {
  id: string
  node_id: string
  node_name: string
  ip: string
  zone: 'DMZ' | 'INTERNAL' | 'CROWN_JEWELS'
  severity: 'CRITICAL' | 'HIGH' | 'MEDIUM'
  weakness: string
  attacker_impact: string
  resolution: string
  target_port?: number | null
  provenance: 'DERIVED' | 'OBSERVED'
}

interface ApiAttackStep {
  node_id: string
  name: string
  ip: string
  zone: string
  action: string
  vulnerability: string
}

interface ApiAttackPath {
  id: number
  title: string
  score: number
  likelihood: 'CRITICAL' | 'HIGH' | 'MEDIUM'
  choke_point_node_id: string
  choke_point_name: string
  mitigation: string
  steps: ApiAttackStep[]
}

interface ApiResolvingSnapshot {
  baseline_risk: number
  resolved_risk: number
  risk_reduction_pct: number
  severed_paths: number
  summary: string
  steps: string[]
  provenance: 'SIMULATED'
}

interface ApiTwinSyncStatus {
  sync_state: 'SYNCHRONIZED' | 'STALE' | 'DISCONNECTED'
  last_sync_at: string | null
  total_assets: number
  online_assets: number
  stale_assets: number
  offline_assets: number
  new_assets_24h: number
  sources: string[]
}

interface ApiPredictiveRisk {
  infrastructure_risk_score: number
  trend: string
  predicted_weaknesses: string[]
  model_version: string
  confidence: number
  limitations: string
  provenance: 'PREDICTED'
}

interface ApiNetworkInterface {
  interface: string
  status: string
  mac_address?: string | null
  ipv4_addresses: string[]
  ipv6_addresses: string[]
  netmask?: string | null
  broadcast?: string | null
  is_primary: boolean
}

interface ApiConnectedNetwork {
  id: string
  name: string
  interface: string
  subnet_cidr?: string | null
  gateway_ip?: string | null
  gateway_mac?: string | null
  dns_servers: string[]
  ssid?: string | null
  status: string
  provenance: 'OBSERVED'
}

interface ApiListeningService {
  port: number
  protocol: string
  process: string
  bind_address: string
}

interface ApiLocalSystem {
  id: string
  hostname: string
  os: string
  architecture: string
  primary_ip?: string | null
  mac_address?: string | null
  active_interface?: string | null
  interfaces: ApiNetworkInterface[]
  listening_ports: ApiListeningService[]
  provenance: 'OBSERVED'
}

interface ApiConnectedSystem {
  id: string
  ip: string
  hostname?: string | null
  mac_address?: string | null
  interface?: string | null
  relationship: 'gateway' | 'lan_neighbor' | 'remote_peer' | 'local_service'
  protocols: string[]
  remote_ports: number[]
  local_ports: number[]
  processes: string[]
  states: string[]
  connection_count: number
  provenance: 'OBSERVED'
}

interface ApiLocalHostTopology {
  networks: ApiConnectedNetwork[]
  system: ApiLocalSystem
  connected_systems: ApiConnectedSystem[]
  collected_at: string
  provenance: 'OBSERVED'
}

interface TwinGraphResponse {
  nodes: ApiTwinNode[]
  edges: ApiTwinEdge[]
  zones: string[]
  total_nodes: number
  sync_status: ApiTwinSyncStatus | null
  predictive_risk: ApiPredictiveRisk | null
  weaknesses: ApiTwinWeakness[]
  attack_paths: ApiAttackPath[]
  resolving_snapshot: ApiResolvingSnapshot | null
  local_topology?: ApiLocalHostTopology | null
  generated_at: string | null
  provenance: 'OBSERVED' | 'DERIVED' | 'SIMULATED'
}

interface PositionedNode extends ApiTwinNode {
  x: number
  y: number
}

interface DigitalTwinViewProps {
  organizationId?: string
  getIdToken?: () => Promise<string>
}

function truncateLabel(value: string, maxLen: number): string {
  return value.length > maxLen ? `${value.slice(0, maxLen - 1)}…` : value
}

export const DigitalTwinView: React.FC<DigitalTwinViewProps> = ({
  organizationId,
  getIdToken,
}) => {
  const [twinData, setTwinData] = useState<TwinGraphResponse | null>(null)
  const [selectedTrajectoryId, setSelectedTrajectoryId] = useState<number>(1)
  const [activeZoneFilter, setActiveZoneFilter] = useState<
    'ALL' | 'DMZ' | 'INTERNAL' | 'CROWN_JEWELS'
  >('ALL')
  const [peerFilter, setPeerFilter] = useState<
    'ALL' | 'gateway' | 'lan_neighbor' | 'remote_peer' | 'local_service'
  >('ALL')
  const [viewMode, setViewMode] = useState<'host' | 'live' | 'resolving'>('host')
  const [liveSync, setLiveSync] = useState<boolean>(true)
  const [inspectedNode, setInspectedNode] = useState<PositionedNode | null>(null)
  const [inspectedHostItem, setInspectedHostItem] = useState<
    | { kind: 'network'; data: ApiConnectedNetwork }
    | { kind: 'system'; data: ApiLocalSystem }
    | { kind: 'peer'; data: ApiConnectedSystem }
    | null
  >(null)
  const [zoomLevel, setZoomLevel] = useState<number>(1)
  const [isRebuilding, setIsRebuilding] = useState<boolean>(false)
  const [lastSyncedAt, setLastSyncedAt] = useState<string | null>(null)

  const fetchGraph = useCallback(async () => {
    if (!organizationId || !getIdToken) return
    try {
      const token = await getIdToken()
      const res = await fetch(
        `/api/v1/organizations/${encodeURIComponent(organizationId)}/twin/graph`,
        {
          headers: { Authorization: `Bearer ${token}` },
        }
      )
      if (res.ok) {
        const data: TwinGraphResponse = await res.json()
        setTwinData(data)
        setLastSyncedAt(new Date().toLocaleTimeString())
      }
    } catch (e) {
      console.warn('Failed to load digital twin graph', e)
    }
  }, [organizationId, getIdToken])

  useEffect(() => {
    if (!organizationId || !getIdToken) return
    let active = true
    const load = async () => {
      try {
        const token = await getIdToken()
        const res = await fetch(
          `/api/v1/organizations/${encodeURIComponent(organizationId)}/twin/graph`,
          {
            headers: { Authorization: `Bearer ${token}` },
          }
        )
        if (active && res.ok) {
          const data: TwinGraphResponse = await res.json()
          setTwinData(data)
          setLastSyncedAt(new Date().toLocaleTimeString())
        }
      } catch (e) {
        console.warn('Failed to load digital twin graph', e)
      }
    }
    void load()
    return () => {
      active = false
    }
  }, [organizationId, getIdToken])

  // Real-time polling every 4 seconds when Live Sync is active
  useEffect(() => {
    if (!liveSync || !organizationId || !getIdToken) return
    const timer = setInterval(() => {
      void fetchGraph()
    }, 4000)
    return () => clearInterval(timer)
  }, [liveSync, organizationId, getIdToken, fetchGraph])

  const handleRebuildTwin = async () => {
    setIsRebuilding(true)
    await fetchGraph()
    setTimeout(() => setIsRebuilding(false), 300)
  }

  const nodes = twinData?.nodes ?? []
  const edges = twinData?.edges ?? []
  const weaknesses = twinData?.weaknesses ?? []
  const attackPaths = twinData?.attack_paths ?? []
  const resolvingSnapshot = twinData?.resolving_snapshot ?? null

  // Position nodes cleanly into 3 non-overlapping trust zone columns
  const zoneColumns: Record<'DMZ' | 'INTERNAL' | 'CROWN_JEWELS', number> = {
    DMZ: 135,
    INTERNAL: 370,
    CROWN_JEWELS: 605,
  }

  const positionedNodes: PositionedNode[] = []
  const byZone: Record<'DMZ' | 'INTERNAL' | 'CROWN_JEWELS', ApiTwinNode[]> = {
    DMZ: nodes.filter((n) => n.zone === 'DMZ'),
    INTERNAL: nodes.filter((n) => n.zone === 'INTERNAL'),
    CROWN_JEWELS: nodes.filter((n) => n.zone === 'CROWN_JEWELS'),
  }

  const maxRows = Math.max(
    1,
    byZone.DMZ.length,
    byZone.INTERNAL.length,
    byZone.CROWN_JEWELS.length
  )
  const svgHeight = Math.max(360, 100 + maxRows * 92)

  ;(['DMZ', 'INTERNAL', 'CROWN_JEWELS'] as const).forEach((zoneKey) => {
    const list = byZone[zoneKey]
    const totalSpan = list.length * 90
    const startY = Math.max(105, (svgHeight + 30 - totalSpan) / 2 + 35)
    list.forEach((node, idx) => {
      positionedNodes.push({
        ...node,
        x: zoneColumns[zoneKey],
        y: startY + idx * 90,
      })
    })
  })

  const nodeMap = new Map(positionedNodes.map((n) => [n.id, n]))

  const activeTrajectory =
    attackPaths.find((t) => t.id === selectedTrajectoryId) || attackPaths[0] || null

  const isZoneMatch = (zone: 'DMZ' | 'INTERNAL' | 'CROWN_JEWELS') => {
    if (activeZoneFilter === 'ALL') return true
    return activeZoneFilter === zone
  }

  const isResolvingMode = viewMode === 'resolving'
  const isHostMode = viewMode === 'host'
  const localTopo = twinData?.local_topology ?? null
  const hostNetworks = localTopo?.networks ?? []
  const hostSystem = localTopo?.system ?? null
  const filteredPeers = (localTopo?.connected_systems ?? []).filter((p) =>
    peerFilter === 'ALL' ? true : p.relationship === peerFilter
  )
  const hostSvgHeight = Math.max(
    420,
    110 + Math.max(hostNetworks.length, 1, filteredPeers.length) * 76
  )

  return (
    <div className="view-container">
      {/* View Header */}
      <div className="view-header">
        <div>
          <h2 className="view-title">Network Digital Twin &amp; Attack Graph Modeling</h2>
          <p className="view-subtitle">
            Real-time topological twin synthesized from live host discoveries, open ports, and NIDS alerts—highlighting targetable weaknesses and how to resolve them.
          </p>
        </div>
        <div className="header-action-group">
          <button
            type="button"
            className={`btn-secondary ${liveSync ? 'twin-live-active' : ''}`}
            onClick={() => setLiveSync((prev) => !prev)}
            title="Toggle 4-second real-time topology polling"
          >
            <Radio size={14} className={liveSync ? 'text-emerald' : ''} />
            <span>{liveSync ? 'Live Sync: ON' : 'Live Sync: PAUSED'}</span>
          </button>
          <button
            type="button"
            className="btn-secondary"
            onClick={handleRebuildTwin}
            disabled={isRebuilding}
          >
            <RefreshCw size={14} className={isRebuilding ? 'anim-spin' : ''} />
            <span>{isRebuilding ? 'Syncing...' : 'Rebuild Twin Snapshot'}</span>
          </button>
        </div>
      </div>

      {/* Real-Time Sync & Posture Strip */}
      {twinData && (
        <div className="twin-sync-strip">
          <div className="twin-sync-pill">
            <span className="twin-sync-label">SYNC STATE</span>
            <strong
              className={
                twinData.sync_status?.sync_state === 'SYNCHRONIZED'
                  ? 'text-emerald'
                  : twinData.sync_status?.sync_state === 'STALE'
                    ? 'text-amber'
                    : 'text-rose'
              }
            >
              {twinData.sync_status?.sync_state || 'DISCONNECTED'}
            </strong>
          </div>
          <div className="twin-sync-pill">
            <span className="twin-sync-label">ASSETS</span>
            <strong>
              {twinData.total_nodes} Total ({twinData.sync_status?.online_assets ?? 0} Online ·{' '}
              {twinData.sync_status?.stale_assets ?? 0} Stale)
            </strong>
          </div>
          <div className="twin-sync-pill">
            <span className="twin-sync-label">WEAKNESSES</span>
            <strong className={weaknesses.length > 0 ? 'text-rose' : 'text-emerald'}>
              {weaknesses.length} Identified
            </strong>
          </div>
          <div className="twin-sync-pill">
            <span className="twin-sync-label">PREDICTED RISK</span>
            <strong
              className={
                (twinData.predictive_risk?.infrastructure_risk_score ?? 0) >= 60
                  ? 'text-rose'
                  : 'text-cyan'
              }
            >
              {twinData.predictive_risk?.infrastructure_risk_score ?? 0}/100 (
              {twinData.predictive_risk?.trend ?? 'STABLE'})
            </strong>
          </div>
        </div>
      )}

      {/* Resolving Snapshot Summary Banner when in Resolving Mode */}
      {isResolvingMode && resolvingSnapshot && (
        <div className="twin-resolving-banner">
          <div className="twin-resolving-banner-head">
            <ShieldCheck size={18} className="text-emerald" />
            <div>
              <strong>Resolving Snapshot Active (How to Fix Network Weaknesses)</strong>
              <p>{resolvingSnapshot.summary}</p>
            </div>
            <div className="twin-resolving-score-pill mono">
              <span>Risk: {resolvingSnapshot.baseline_risk}</span>
              <ChevronRight size={14} />
              <strong className="text-emerald">
                {resolvingSnapshot.resolved_risk}/100 (-{resolvingSnapshot.risk_reduction_pct}%)
              </strong>
            </div>
          </div>
          <ol className="twin-resolving-steps">
            {resolvingSnapshot.steps.map((step, i) => (
              <li key={i}>{step}</li>
            ))}
          </ol>
        </div>
      )}

      {/* Main Grid Layout */}
      <div className="twin-layout-split">
        {/* Left: Interactive Canvas Card */}
        <div className="cg-card twin-main-card">
          <div className="card-header">
            <div className="twin-header-left">
              <h3 className="card-title">Live Topological Twin Projection</h3>
              <span className={`badge-provenance ${isResolvingMode ? 'simulated' : 'observed'}`}>
                {isResolvingMode
                  ? 'RESOLVING SNAPSHOT (SIMULATED)'
                  : `LIVE REAL-TIME · ${lastSyncedAt || 'SYNCING'}`}
              </span>
            </div>

            {/* Canvas Toolbar */}
            <div className="twin-canvas-controls">
              <div className="zone-filter-pills">
                <button
                  type="button"
                  className={`zone-pill-btn ${viewMode === 'host' ? 'active' : ''}`}
                  onClick={() => setViewMode('host')}
                >
                  Host Topology
                </button>
                <button
                  type="button"
                  className={`zone-pill-btn ${viewMode === 'live' ? 'active' : ''}`}
                  onClick={() => setViewMode('live')}
                >
                  Trust Zones
                </button>
                <button
                  type="button"
                  className={`zone-pill-btn ${viewMode === 'resolving' ? 'active' : ''}`}
                  onClick={() => setViewMode('resolving')}
                >
                  Resolving Snapshot
                </button>
              </div>

              {isHostMode ? (
                <div className="zone-filter-pills">
                  {(
                    [
                      ['ALL', 'ALL'],
                      ['gateway', 'GATEWAY'],
                      ['lan_neighbor', 'LAN'],
                      ['remote_peer', 'REMOTE'],
                      ['local_service', 'LOCAL'],
                    ] as const
                  ).map(([key, label]) => (
                    <button
                      key={key}
                      type="button"
                      className={`zone-pill-btn ${peerFilter === key ? 'active' : ''}`}
                      onClick={() => setPeerFilter(key)}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              ) : (
                <div className="zone-filter-pills">
                  {(
                    [
                      ['ALL', 'ALL'],
                      ['DMZ', 'DMZ'],
                      ['INTERNAL', 'INTERNAL'],
                      ['CROWN_JEWELS', 'CROWN'],
                    ] as const
                  ).map(([key, label]) => (
                    <button
                      key={key}
                      type="button"
                      className={`zone-pill-btn ${activeZoneFilter === key ? 'active' : ''}`}
                      onClick={() => setActiveZoneFilter(key)}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              )}

              <div className="zoom-btn-group">
                <button
                  type="button"
                  className="btn-icon"
                  onClick={() => setZoomLevel((z) => Math.min(z + 0.15, 1.45))}
                  title="Zoom In"
                >
                  <ZoomIn size={14} />
                </button>
                <button
                  type="button"
                  className="btn-icon"
                  onClick={() => setZoomLevel((z) => Math.max(z - 0.15, 0.7))}
                  title="Zoom Out"
                >
                  <ZoomOut size={14} />
                </button>
                <button
                  type="button"
                  className="btn-icon"
                  onClick={() => setZoomLevel(1)}
                  title="Reset Zoom"
                >
                  <Maximize2 size={14} />
                </button>
              </div>
            </div>
          </div>

          {/* SVG Canvas Area */}
          <div className="full-twin-canvas-wrap">
            {isHostMode && localTopo && hostSystem ? (
              <svg
                viewBox={`0 0 740 ${hostSvgHeight}`}
                className="full-twin-svg"
                style={{ transform: `scale(${zoomLevel})`, transformOrigin: 'center center' }}
              >
                <defs>
                  <pattern
                    id="hostGridPattern"
                    width="30"
                    height="30"
                    patternUnits="userSpaceOnUse"
                  >
                    <path
                      d="M 30 0 L 0 0 0 30"
                      fill="none"
                      stroke="rgba(255, 255, 255, 0.03)"
                      strokeWidth="1"
                    />
                  </pattern>
                </defs>

                <rect width="100%" height="100%" fill="url(#hostGridPattern)" />

                {[
                  {
                    title: `CONNECTED NETWORK (${hostNetworks.length})`,
                    x: 20,
                    w: 210,
                    color: '#38bdf8',
                    fill: 'rgba(6, 182, 212, 0.03)',
                    headerFill: 'rgba(6, 182, 212, 0.1)',
                    stroke: 'rgba(6, 182, 212, 0.3)',
                  },
                  {
                    title: 'MY SYSTEM (LAPTOP)',
                    x: 255,
                    w: 220,
                    color: '#34d399',
                    fill: 'rgba(16, 185, 129, 0.04)',
                    headerFill: 'rgba(16, 185, 129, 0.12)',
                    stroke: 'rgba(16, 185, 129, 0.35)',
                  },
                  {
                    title: `CONNECTED SYSTEMS (${filteredPeers.length})`,
                    x: 495,
                    w: 225,
                    color: '#c084fc',
                    fill: 'rgba(168, 85, 247, 0.03)',
                    headerFill: 'rgba(168, 85, 247, 0.1)',
                    stroke: 'rgba(168, 85, 247, 0.3)',
                  },
                ].map((col) => (
                  <g key={col.title}>
                    <rect
                      x={col.x}
                      y={20}
                      width={col.w}
                      height={hostSvgHeight - 36}
                      rx={10}
                      fill={col.fill}
                      stroke={col.stroke}
                      strokeDasharray="4 4"
                    />
                    <rect
                      x={col.x}
                      y={20}
                      width={col.w}
                      height={26}
                      rx={10}
                      fill={col.headerFill}
                    />
                    <text
                      x={col.x + 12}
                      y={37}
                      fill={col.color}
                      fontSize="10"
                      fontFamily="var(--font-mono)"
                      fontWeight="700"
                    >
                      {col.title}
                    </text>
                  </g>
                ))}

                {(() => {
                  const sysX = 365
                  const sysY = Math.max(145, hostSvgHeight / 2)
                  const netStartY = Math.max(
                    105,
                    (hostSvgHeight + 30 - hostNetworks.length * 76) / 2 + 25
                  )
                  const peerStartY = Math.max(
                    95,
                    (hostSvgHeight + 30 - filteredPeers.length * 72) / 2 + 20
                  )

                  return (
                    <>
                      {/* Network -> My System Edges */}
                      {hostNetworks.map((net, idx) => {
                        const netY = netStartY + idx * 76
                        return (
                          <path
                            key={`edge-net-${net.id}`}
                            d={`M 218 ${netY} C 245 ${netY}, 248 ${sysY}, 275 ${sysY}`}
                            fill="none"
                            stroke="#38bdf8"
                            strokeWidth={1.8}
                            strokeOpacity={0.65}
                          />
                        )
                      })}

                      {/* My System -> Connected Systems Edges */}
                      {filteredPeers.map((peer, idx) => {
                        const peerY = peerStartY + idx * 72
                        const edgeColor =
                          peer.relationship === 'gateway'
                            ? '#f59e0b'
                            : peer.relationship === 'lan_neighbor'
                              ? '#38bdf8'
                              : peer.relationship === 'local_service'
                                ? '#10b981'
                                : '#a855f7'
                        return (
                          <path
                            key={`edge-peer-${peer.id}`}
                            d={`M 455 ${sysY} C 480 ${sysY}, 482 ${peerY}, 505 ${peerY}`}
                            fill="none"
                            stroke={edgeColor}
                            strokeWidth={peer.relationship === 'gateway' ? 2 : 1.3}
                            strokeOpacity={0.6}
                          />
                        )
                      })}

                      {/* Column 1: Connected Network Cards */}
                      {hostNetworks.length === 0 ? (
                        <text
                          x={125}
                          y={sysY}
                          textAnchor="middle"
                          fill="#64748b"
                          fontSize="10.5"
                        >
                          No active network interface
                        </text>
                      ) : (
                        hostNetworks.map((net, idx) => {
                          const netY = netStartY + idx * 76
                          const isSelected =
                            inspectedHostItem?.kind === 'network' &&
                            inspectedHostItem.data.id === net.id
                          return (
                            <g
                              key={net.id}
                              transform={`translate(125, ${netY})`}
                              onClick={() => setInspectedHostItem({ kind: 'network', data: net })}
                              style={{ cursor: 'pointer' }}
                            >
                              <rect
                                x="-93"
                                y="-28"
                                width="186"
                                height="56"
                                rx="8"
                                fill="#0b121a"
                                stroke={isSelected ? '#ffffff' : '#38bdf8'}
                                strokeWidth={isSelected ? 2 : 1.5}
                              />
                              <circle cx="-78" cy="-9" r="4" fill="#38bdf8" />
                              <text
                                x="-68"
                                y="-5"
                                fill="#f8fafc"
                                fontSize="10.5"
                                fontWeight="700"
                              >
                                {truncateLabel(net.name, 19)}
                              </text>
                              <text
                                x="-68"
                                y="9"
                                fill="#94a3b8"
                                fontSize="9"
                                fontFamily="var(--font-mono)"
                              >
                                {net.interface} · {net.subnet_cidr || 'Active Link'}
                              </text>
                              <text
                                x="-68"
                                y="21"
                                fill="#38bdf8"
                                fontSize="8.5"
                                fontFamily="var(--font-mono)"
                              >
                                GW: {net.gateway_ip || 'Direct / None'}
                              </text>
                            </g>
                          )
                        })
                      )}

                      {/* Column 2: My System (This Laptop) */}
                      <g
                        transform={`translate(${sysX}, ${sysY})`}
                        onClick={() =>
                          setInspectedHostItem({ kind: 'system', data: hostSystem })
                        }
                        style={{ cursor: 'pointer' }}
                      >
                        <rect
                          x="-90"
                          y="-48"
                          width="180"
                          height="96"
                          rx="10"
                          fill="#081a17"
                          stroke={
                            inspectedHostItem?.kind === 'system' ? '#ffffff' : '#10b981'
                          }
                          strokeWidth={inspectedHostItem?.kind === 'system' ? 2.2 : 1.8}
                        />
                        <circle cx="-74" cy="-26" r="4.5" fill="#10b981" />
                        <text
                          x="-64"
                          y="-22"
                          fill="#f8fafc"
                          fontSize="11"
                          fontWeight="700"
                        >
                          {truncateLabel(hostSystem.hostname, 18)}
                        </text>
                        <text
                          x="-64"
                          y="-6"
                          fill="#34d399"
                          fontSize="9.5"
                          fontFamily="var(--font-mono)"
                        >
                          {hostSystem.primary_ip || 'No IP'} ({hostSystem.active_interface || 'n/a'})
                        </text>
                        <text
                          x="-64"
                          y="10"
                          fill="#94a3b8"
                          fontSize="8.5"
                          fontFamily="var(--font-mono)"
                        >
                          {truncateLabel(hostSystem.os, 24)}
                        </text>
                        <text
                          x="-64"
                          y="24"
                          fill="#94a3b8"
                          fontSize="8.5"
                          fontFamily="var(--font-mono)"
                        >
                          MAC: {hostSystem.mac_address || 'n/a'}
                        </text>
                        <text
                          x="-64"
                          y="38"
                          fill="#38bdf8"
                          fontSize="8.5"
                          fontFamily="var(--font-mono)"
                        >
                          {hostSystem.listening_ports.length} listening ports · Click to inspect
                        </text>
                      </g>

                      {/* Column 3: Connected Systems */}
                      {filteredPeers.length === 0 ? (
                        <text
                          x={608}
                          y={sysY}
                          textAnchor="middle"
                          fill="#64748b"
                          fontSize="10.5"
                        >
                          No connected systems in filter
                        </text>
                      ) : (
                        filteredPeers.map((peer, idx) => {
                          const peerY = peerStartY + idx * 72
                          const peerColor =
                            peer.relationship === 'gateway'
                              ? '#f59e0b'
                              : peer.relationship === 'lan_neighbor'
                                ? '#38bdf8'
                                : peer.relationship === 'local_service'
                                  ? '#10b981'
                                  : '#c084fc'
                          const isSelected =
                            inspectedHostItem?.kind === 'peer' &&
                            inspectedHostItem.data.id === peer.id
                          const subtitle =
                            peer.processes.length > 0
                              ? `${peer.processes.slice(0, 2).join(', ')} · :${peer.remote_ports.slice(0, 3).join(',') || '*'}`
                              : peer.mac_address
                                ? `MAC ${peer.mac_address}`
                                : peer.states[0] || 'OBSERVED'

                          return (
                            <g
                              key={peer.id}
                              transform={`translate(607, ${peerY})`}
                              onClick={() =>
                                setInspectedHostItem({ kind: 'peer', data: peer })
                              }
                              style={{ cursor: 'pointer' }}
                            >
                              <rect
                                x="-102"
                                y="-28"
                                width="204"
                                height="56"
                                rx="8"
                                fill="#0b121a"
                                stroke={isSelected ? '#ffffff' : peerColor}
                                strokeWidth={isSelected ? 2 : 1.4}
                              />
                              <circle cx="-87" cy="-9" r="4" fill={peerColor} />
                              <text
                                x="-77"
                                y="-5"
                                fill="#f8fafc"
                                fontSize="10"
                                fontWeight="700"
                                fontFamily="var(--font-mono)"
                              >
                                {truncateLabel(peer.ip, 22)}
                              </text>
                              <text
                                x="-77"
                                y="9"
                                fill={peerColor}
                                fontSize="8.5"
                                fontFamily="var(--font-mono)"
                              >
                                {peer.relationship.toUpperCase()}
                                {peer.protocols.length > 0 ? ` · ${peer.protocols.join('/')}` : ''}
                                {peer.connection_count > 0 ? ` (${peer.connection_count})` : ''}
                              </text>
                              <text
                                x="-77"
                                y="21"
                                fill="#94a3b8"
                                fontSize="8.5"
                                fontFamily="var(--font-mono)"
                              >
                                {truncateLabel(subtitle, 26)}
                              </text>
                            </g>
                          )
                        })
                      )}
                    </>
                  )
                })()}
              </svg>
            ) : twinData && twinData.total_nodes === 0 ? (
              <div
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  justifyContent: 'center',
                  height: '100%',
                  minHeight: '340px',
                  gap: '12px',
                  color: 'var(--text-muted)',
                  padding: '40px',
                }}
              >
                <Shield size={44} style={{ color: 'var(--accent-cyan)', opacity: 0.6 }} />
                <span style={{ fontSize: '15px', fontWeight: 600, color: 'var(--text-primary)' }}>
                  No Discovered Topology In This Organization
                </span>
                <span
                  style={{
                    fontSize: '12.5px',
                    color: 'var(--text-secondary)',
                    maxWidth: '460px',
                    textAlign: 'center',
                    lineHeight: 1.5,
                  }}
                >
                  The Digital Twin replicates your real network directly from observed hosts and ports. Run a discovery scan in <strong>Scopes &amp; Scans</strong> to populate live nodes, weaknesses, and attack paths.
                </span>
              </div>
            ) : (
              <svg
                viewBox={`0 0 740 ${svgHeight}`}
                className="full-twin-svg"
                style={{ transform: `scale(${zoomLevel})`, transformOrigin: 'center center' }}
              >
                <defs>
                  <pattern
                    id="twinGridPattern"
                    width="30"
                    height="30"
                    patternUnits="userSpaceOnUse"
                  >
                    <path
                      d="M 30 0 L 0 0 0 30"
                      fill="none"
                      stroke="rgba(255, 255, 255, 0.03)"
                      strokeWidth="1"
                    />
                  </pattern>
                </defs>

                <rect width="100%" height="100%" fill="url(#twinGridPattern)" />

                {/* 3 Clean Non-Overlapping Trust Zone Columns */}
                {(
                  [
                    {
                      key: 'DMZ' as const,
                      title: 'DMZ PERIMETER',
                      x: 25,
                      w: 220,
                      color: '#38bdf8',
                      fill: 'rgba(6, 182, 212, 0.03)',
                      headerFill: 'rgba(6, 182, 212, 0.1)',
                      stroke: 'rgba(6, 182, 212, 0.3)',
                    },
                    {
                      key: 'INTERNAL' as const,
                      title: 'INTERNAL TRUST',
                      x: 260,
                      w: 220,
                      color: '#a5b4fc',
                      fill: 'rgba(99, 102, 241, 0.03)',
                      headerFill: 'rgba(99, 102, 241, 0.1)',
                      stroke: 'rgba(99, 102, 241, 0.3)',
                    },
                    {
                      key: 'CROWN_JEWELS' as const,
                      title: 'CROWN JEWELS',
                      x: 495,
                      w: 220,
                      color: '#34d399',
                      fill: 'rgba(16, 185, 129, 0.03)',
                      headerFill: 'rgba(16, 185, 129, 0.1)',
                      stroke: 'rgba(16, 185, 129, 0.3)',
                    },
                  ]
                ).map((z) => (
                  <g
                    key={z.key}
                    style={{
                      opacity: isZoneMatch(z.key) ? 1 : 0.18,
                      transition: 'opacity 0.2s ease',
                    }}
                  >
                    <rect
                      x={z.x}
                      y={20}
                      width={z.w}
                      height={svgHeight - 36}
                      rx={10}
                      fill={z.fill}
                      stroke={z.stroke}
                      strokeDasharray="4 4"
                    />
                    <rect
                      x={z.x}
                      y={20}
                      width={z.w}
                      height={26}
                      rx={10}
                      fill={z.headerFill}
                    />
                    <text
                      x={z.x + 12}
                      y={37}
                      fill={z.color}
                      fontSize="10"
                      fontFamily="var(--font-mono)"
                      fontWeight="700"
                    >
                      {z.title} ({byZone[z.key].length})
                    </text>
                  </g>
                ))}

                {/* Edges */}
                {edges.map((edge, idx) => {
                  const src = nodeMap.get(edge.source)
                  const dst = nodeMap.get(edge.target)
                  if (!src || !dst) return null

                  const isAttack = edge.is_attack_path
                  const blocked = isResolvingMode && isAttack
                  const stroke = blocked
                    ? '#10b981'
                    : isAttack
                      ? '#f43f5e'
                      : 'rgba(148, 163, 184, 0.35)'

                  const midX = (src.x + dst.x) / 2
                  const midY = (src.y + dst.y) / 2

                  return (
                    <g key={`${edge.source}-${edge.target}-${idx}`}>
                      <line
                        x1={src.x + 74}
                        y1={src.y}
                        x2={dst.x - 74}
                        y2={dst.y}
                        stroke={stroke}
                        strokeWidth={isAttack ? 2.4 : 1.3}
                        strokeDasharray={blocked ? '4 4' : isAttack ? '6 3' : undefined}
                      />
                      {blocked && (
                        <g transform={`translate(${midX}, ${midY})`}>
                          <rect
                            x="-28"
                            y="-10"
                            width="56"
                            height="20"
                            rx="10"
                            fill="#06281e"
                            stroke="#10b981"
                            strokeWidth="1.2"
                          />
                          <text
                            x="0"
                            y="3"
                            textAnchor="middle"
                            fontSize="8.5"
                            fontWeight="700"
                            fill="#34d399"
                          >
                            BLOCKED
                          </text>
                        </g>
                      )}
                    </g>
                  )
                })}

                {/* Nodes — clean card geometry with zero text overlap */}
                {positionedNodes.map((node) => {
                  const effectiveStatus = isResolvingMode ? 'protected' : node.status
                  const strokeColor =
                    effectiveStatus === 'compromised'
                      ? '#f43f5e'
                      : effectiveStatus === 'protected'
                        ? '#10b981'
                        : '#38bdf8'

                  const isSelected = inspectedNode?.id === node.id
                  const zoneVisible = isZoneMatch(node.zone)

                  return (
                    <g
                      key={node.id}
                      transform={`translate(${node.x}, ${node.y})`}
                      onClick={() => setInspectedNode(node)}
                      style={{
                        cursor: 'pointer',
                        opacity: zoneVisible ? 1 : 0.2,
                        transition: 'opacity 0.2s ease',
                      }}
                    >
                      <rect
                        x="-74"
                        y="-30"
                        width="148"
                        height="60"
                        rx="8"
                        fill="#0b121a"
                        stroke={isSelected ? '#ffffff' : strokeColor}
                        strokeWidth={isSelected ? 2 : 1.5}
                      />
                      {/* Status indicator dot on far left (never touches label) */}
                      <circle cx="-58" cy="-10" r="4.5" fill={strokeColor} />
                      <text
                        x="-48"
                        y="-6"
                        fill="#f8fafc"
                        fontSize="10.5"
                        fontWeight="700"
                      >
                        {truncateLabel(node.name, 16)}
                      </text>
                      <text
                        x="-48"
                        y="10"
                        fill="#94a3b8"
                        fontSize="9.5"
                        fontFamily="var(--font-mono)"
                      >
                        {node.ip}
                      </text>
                      <text
                        x="-48"
                        y="22"
                        fill={strokeColor}
                        fontSize="8"
                        fontFamily="var(--font-mono)"
                      >
                        {isResolvingMode
                          ? 'RESOLVED / PROTECTED'
                          : node.open_ports.length > 0
                            ? `Ports: ${node.open_ports.slice(0, 4).join(', ')}`
                            : 'No open ports'}
                      </text>
                    </g>
                  )
                })}
              </svg>
            )}
          </div>

          {/* Canvas Legend */}
          <div className="twin-legend-strip">
            <span className="legend-item">
              <span className="legend-dot" style={{ background: '#38bdf8' }} />
              Normal Observed Host
            </span>
            <span className="legend-item">
              <span className="legend-dot" style={{ background: '#f43f5e' }} />
              Targetable Weakness / Alert
            </span>
            <span className="legend-item">
              <span className="legend-dot" style={{ background: '#10b981' }} />
              Protected / Resolved
            </span>
          </div>
        </div>

        {/* Right: Weaknesses & Attack Paths */}
        <div className="twin-side-column">
          {/* Targeted Weaknesses Card */}
          <div className="cg-card">
            <div className="card-header">
              <div>
                <h3 className="card-title">Targetable Network Weaknesses</h3>
                <p className="card-subtitle">
                  Vulnerable services &amp; alerts an attacker can exploit ({weaknesses.length})
                </p>
              </div>
              {weaknesses.length > 0 && (
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() =>
                    setViewMode((prev) => (prev === 'live' ? 'resolving' : 'live'))
                  }
                >
                  <Wrench size={13} />
                  <span>{isResolvingMode ? 'View Live' : 'Show Fix'}</span>
                </button>
              )}
            </div>

            {weaknesses.length === 0 ? (
              <div className="twin-empty-side">
                <ShieldCheck size={20} className="text-emerald" />
                <span>No high-risk exposed ports or open NIDS alerts detected on current hosts.</span>
              </div>
            ) : (
              <div className="twin-weakness-list">
                {weaknesses.map((w) => (
                  <div key={w.id} className="twin-weakness-card">
                    <div className="twin-weakness-top">
                      <span className={`traj-likelihood-badge ${w.severity.toLowerCase()}`}>
                        {w.severity}
                      </span>
                      <span className="mono text-cyan" style={{ fontSize: '11.5px' }}>
                        {w.node_name} ({w.ip})
                      </span>
                    </div>
                    <div className="twin-weakness-title">{w.weakness}</div>
                    <div className="twin-weakness-impact">
                      <strong>Target Risk:</strong> {w.attacker_impact}
                    </div>
                    <div className="twin-weakness-fix">
                      <strong>How to Resolve:</strong> {w.resolution}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Attack Trajectories Card */}
          <div className="cg-card">
            <div className="card-header">
              <div>
                <h3 className="card-title">Attack Trajectories</h3>
                <p className="card-subtitle">Live reachability paths toward Crown Jewels</p>
              </div>
            </div>

            {attackPaths.length === 0 ? (
              <div className="twin-empty-side">
                <Shield size={18} className="text-muted" />
                <span>No multi-zone lateral attack trajectories detected.</span>
              </div>
            ) : (
              <div className="trajectories-list">
                {attackPaths.map((traj) => {
                  const isActive = activeTrajectory?.id === traj.id
                  return (
                    <div
                      key={traj.id}
                      className={`trajectory-card ${isActive ? 'active' : ''}`}
                      onClick={() => setSelectedTrajectoryId(traj.id)}
                    >
                      <div className="traj-header">
                        <span className="traj-id mono">PATH #{traj.id}</span>
                        <span className={`traj-likelihood-badge ${traj.likelihood.toLowerCase()}`}>
                          {traj.score}% Risk
                        </span>
                      </div>
                      <h4 className="traj-title">{traj.title}</h4>
                      <div className="traj-choke">
                        <AlertTriangle size={12} className="text-rose" />
                        <span>Choke Point: {traj.choke_point_name}</span>
                      </div>
                      <div className="traj-mitigation">
                        <Lock size={12} className="text-cyan" />
                        <span>{traj.mitigation}</span>
                      </div>
                    </div>
                  )
                })}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Host Topology Inspector Modal */}
      {inspectedHostItem && (
        <div className="incident-drawer-overlay" onClick={() => setInspectedHostItem(null)}>
          <div className="modal-dialog-box" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <div>
                <h3 className="modal-title">
                  {inspectedHostItem.kind === 'network'
                    ? inspectedHostItem.data.name
                    : inspectedHostItem.kind === 'system'
                      ? inspectedHostItem.data.hostname
                      : inspectedHostItem.data.ip}
                </h3>
                <span className="mono text-muted" style={{ fontSize: '12px' }}>
                  {inspectedHostItem.kind === 'network'
                    ? `Interface ${inspectedHostItem.data.interface} · ${inspectedHostItem.data.status.toUpperCase()} · OBSERVED`
                    : inspectedHostItem.kind === 'system'
                      ? `${inspectedHostItem.data.primary_ip || 'No IP'} · ${inspectedHostItem.data.os} · OBSERVED`
                      : `${inspectedHostItem.data.relationship.toUpperCase()} · ${inspectedHostItem.data.protocols.join('/') || 'NEIGHBOR'} · OBSERVED`}
                </span>
              </div>
              <button
                type="button"
                className="btn-icon-close"
                onClick={() => setInspectedHostItem(null)}
              >
                <X size={16} />
              </button>
            </div>
            <div className="modal-body" style={{ maxHeight: '65vh', overflowY: 'auto' }}>
              {inspectedHostItem.kind === 'network' && (
                <>
                  <p>
                    <strong>Interface:</strong> {inspectedHostItem.data.interface}
                  </p>
                  <p>
                    <strong>Subnet CIDR:</strong> {inspectedHostItem.data.subnet_cidr || 'Not reported'}
                  </p>
                  <p>
                    <strong>Gateway IP:</strong> {inspectedHostItem.data.gateway_ip || 'None'}
                    {inspectedHostItem.data.gateway_mac
                      ? ` (${inspectedHostItem.data.gateway_mac})`
                      : ''}
                  </p>
                  <p>
                    <strong>DNS Servers:</strong>{' '}
                    {inspectedHostItem.data.dns_servers.length > 0
                      ? inspectedHostItem.data.dns_servers.join(', ')
                      : 'System resolver'}
                  </p>
                </>
              )}

              {inspectedHostItem.kind === 'system' && (
                <>
                  <p>
                    <strong>Primary IP / MAC:</strong> {inspectedHostItem.data.primary_ip || 'None'} ·{' '}
                    {inspectedHostItem.data.mac_address || 'n/a'}
                  </p>
                  <p>
                    <strong>Active Interfaces ({inspectedHostItem.data.interfaces.length}):</strong>
                  </p>
                  <ul style={{ margin: '4px 0 12px 18px', fontSize: '12px' }}>
                    {inspectedHostItem.data.interfaces.map((iface) => (
                      <li key={iface.interface} className="mono">
                        {iface.interface} ({iface.status}) — IPv4:{' '}
                        {iface.ipv4_addresses.join(', ') || 'none'}
                        {iface.mac_address ? ` · MAC ${iface.mac_address}` : ''}
                      </li>
                    ))}
                  </ul>
                  <p>
                    <strong>
                      Listening Services ({inspectedHostItem.data.listening_ports.length}):
                    </strong>
                  </p>
                  <ul style={{ margin: '4px 0 0 18px', fontSize: '12px' }}>
                    {inspectedHostItem.data.listening_ports.map((svc, idx) => (
                      <li key={`${svc.port}-${svc.protocol}-${svc.process}-${idx}`} className="mono">
                        {svc.protocol} {svc.bind_address}:{svc.port} — {svc.process}
                      </li>
                    ))}
                  </ul>
                </>
              )}

              {inspectedHostItem.kind === 'peer' && (
                <>
                  <p>
                    <strong>Relationship:</strong> {inspectedHostItem.data.relationship}
                  </p>
                  <p>
                    <strong>MAC / Interface:</strong>{' '}
                    {inspectedHostItem.data.mac_address || 'n/a'} ·{' '}
                    {inspectedHostItem.data.interface || 'routed'}
                  </p>
                  <p>
                    <strong>Active Processes:</strong>{' '}
                    {inspectedHostItem.data.processes.length > 0
                      ? inspectedHostItem.data.processes.join(', ')
                      : 'None (ARP/NDP cache entry)'}
                  </p>
                  <p>
                    <strong>Remote Ports:</strong>{' '}
                    {inspectedHostItem.data.remote_ports.length > 0
                      ? inspectedHostItem.data.remote_ports.join(', ')
                      : 'None'}
                  </p>
                  <p>
                    <strong>Local Ports:</strong>{' '}
                    {inspectedHostItem.data.local_ports.length > 0
                      ? inspectedHostItem.data.local_ports.join(', ')
                      : 'None'}
                  </p>
                  <p>
                    <strong>Connection States:</strong>{' '}
                    {inspectedHostItem.data.states.join(', ') || 'None'} (
                    {inspectedHostItem.data.connection_count} socket(s))
                  </p>
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Host Topology Inspector Modal */}
      {inspectedHostItem && (
        <div
          className="incident-drawer-overlay"
          onClick={() => setInspectedHostItem(null)}
        >
          <div className="modal-dialog-box" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <div>
                <h3 className="modal-title">
                  {inspectedHostItem.kind === 'network'
                    ? inspectedHostItem.data.name
                    : inspectedHostItem.kind === 'system'
                      ? inspectedHostItem.data.hostname
                      : inspectedHostItem.data.ip}
                </h3>
                <span className="mono text-muted" style={{ fontSize: '12px' }}>
                  {inspectedHostItem.kind === 'network'
                    ? `Interface ${inspectedHostItem.data.interface} · ${inspectedHostItem.data.status} · OBSERVED`
                    : inspectedHostItem.kind === 'system'
                      ? `${inspectedHostItem.data.os} · ${inspectedHostItem.data.primary_ip || 'No IP'} · OBSERVED`
                      : `${inspectedHostItem.data.relationship.toUpperCase()} · ${inspectedHostItem.data.connection_count} socket(s) · OBSERVED`}
                </span>
              </div>
              <button
                type="button"
                className="btn-icon-close"
                onClick={() => setInspectedHostItem(null)}
              >
                <X size={16} />
              </button>
            </div>
            <div className="modal-body">
              {inspectedHostItem.kind === 'network' && (
                <>
                  <p>
                    <strong>Subnet / CIDR:</strong>{' '}
                    {inspectedHostItem.data.subnet_cidr || 'Not assigned'}
                  </p>
                  <p>
                    <strong>Default Gateway:</strong>{' '}
                    {inspectedHostItem.data.gateway_ip || 'None'}{' '}
                    {inspectedHostItem.data.gateway_mac
                      ? `(${inspectedHostItem.data.gateway_mac})`
                      : ''}
                  </p>
                  <p>
                    <strong>DNS Servers:</strong>{' '}
                    {inspectedHostItem.data.dns_servers.length > 0
                      ? inspectedHostItem.data.dns_servers.join(', ')
                      : 'System default'}
                  </p>
                </>
              )}

              {inspectedHostItem.kind === 'system' && (
                <>
                  <p>
                    <strong>Primary MAC / Interface:</strong>{' '}
                    {inspectedHostItem.data.mac_address || 'Unknown'} on{' '}
                    {inspectedHostItem.data.active_interface || 'Unknown'}
                  </p>
                  <p>
                    <strong>Active Interfaces:</strong>{' '}
                    {inspectedHostItem.data.interfaces
                      .map(
                        (i) =>
                          `${i.interface} (${i.ipv4_addresses[0] || i.ipv6_addresses[0] || 'no ip'})`
                      )
                      .join(', ')}
                  </p>
                  <p>
                    <strong>Listening Services ({inspectedHostItem.data.listening_ports.length}):</strong>
                  </p>
                  <div style={{ maxHeight: '180px', overflowY: 'auto', fontSize: '12px' }}>
                    {inspectedHostItem.data.listening_ports.map((svc, idx) => (
                      <div key={idx} className="mono" style={{ padding: '2px 0' }}>
                        {svc.protocol} {svc.bind_address}:{svc.port} — {svc.process}
                      </div>
                    ))}
                  </div>
                </>
              )}

              {inspectedHostItem.kind === 'peer' && (
                <>
                  <p>
                    <strong>MAC Address / Interface:</strong>{' '}
                    {inspectedHostItem.data.mac_address || 'Off-subnet / Unknown'}{' '}
                    {inspectedHostItem.data.interface
                      ? `(${inspectedHostItem.data.interface})`
                      : ''}
                  </p>
                  <p>
                    <strong>Local Processes:</strong>{' '}
                    {inspectedHostItem.data.processes.length > 0
                      ? inspectedHostItem.data.processes.join(', ')
                      : 'None (ARP/NDP neighbor)'}
                  </p>
                  <p>
                    <strong>Protocols &amp; Remote Ports:</strong>{' '}
                    {inspectedHostItem.data.protocols.join(', ') || 'L2/L3'}{' '}
                    {inspectedHostItem.data.remote_ports.length > 0
                      ? `→ ports ${inspectedHostItem.data.remote_ports.join(', ')}`
                      : ''}
                  </p>
                  <p>
                    <strong>States:</strong>{' '}
                    {inspectedHostItem.data.states.join(', ') || 'OBSERVED'}
                  </p>
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Node Inspector Modal */}
      {inspectedNode && (
        <div className="incident-drawer-overlay" onClick={() => setInspectedNode(null)}>
          <div className="modal-dialog-box" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <div>
                <h3 className="modal-title">{inspectedNode.name}</h3>
                <span className="mono text-muted" style={{ fontSize: '12px' }}>
                  {inspectedNode.ip} · {inspectedNode.zone} · {inspectedNode.os}
                </span>
              </div>
              <button
                type="button"
                className="btn-icon-close"
                onClick={() => setInspectedNode(null)}
              >
                <X size={16} />
              </button>
            </div>
            <div className="modal-body">
              <p>
                <strong>Observed Services:</strong>{' '}
                {inspectedNode.services.length > 0
                  ? inspectedNode.services.join(', ')
                  : 'None recorded'}
              </p>
              <p>
                <strong>Findings / Weaknesses:</strong>{' '}
                {inspectedNode.findings.length > 0
                  ? inspectedNode.findings.join(' · ')
                  : 'No active findings'}
              </p>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
