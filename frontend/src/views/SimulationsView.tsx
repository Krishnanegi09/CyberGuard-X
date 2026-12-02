import React, { useState } from 'react'
import {
  Play,
  ArrowRight,
  ShieldCheck,
  AlertTriangle,
  Lock,
  Layers,
  FileText,
  Check,
  X,
  ShieldAlert,
  Eye,
  GitBranch,
} from 'lucide-react'

interface MutationOption {
  id: string
  title: string
  category: 'FIREWALL_RULE' | 'ZONE_ISOLATION' | 'VIRTUAL_PATCH' | 'AUTH_POLICY'
  target: string
  zone: string
  cveOrTactic: string
  desc: string
  pathsSevered: number
  simulatedScore: number
  blockedHopIndex: 0 | 1 | 2
  blockedLabel: string
  attackerStep: string
  defenseStep: string
  outcomeStep: string
}

const MUTATIONS: MutationOption[] = [
  {
    id: 'close_port_21',
    title: 'Block Unencrypted FTP (Port 21) on DMZ',
    category: 'FIREWALL_RULE',
    target: '10.0.0.12 / 10.0.0.25 (Port 21)', // cgx-allow: lab replay telemetry
    zone: 'DMZ Perimeter',
    cveOrTactic: 'CVE-2011-2523 / T1133', // cgx-allow: lab replay telemetry
    desc: 'Deploy dynamic packet-filter shun dropping inbound and transit TCP traffic to port 21 across DMZ hosts.',
    pathsSevered: 5,
    simulatedScore: 28,
    blockedHopIndex: 0,
    blockedLabel: 'Port 21 Blocked',
    attackerStep: 'Attacker scans the DMZ and exploits exposed vsftpd (Port 21) on Core App Server (10.0.0.12).', // cgx-allow: lab replay telemetry
    defenseStep: 'Edge firewall drops all inbound TCP/21 packets before they reach the DMZ application host.',
    outcomeStep: 'Initial foothold is blocked. 5 lateral paths to the SQL Crown Jewels are severed immediately.',
  },
  {
    id: 'isolate_db',
    title: 'Isolate SQL Database to Crown Jewels Zone Only',
    category: 'ZONE_ISOLATION',
    target: '10.0.0.35 (Port 5432)', // cgx-allow: lab replay telemetry
    zone: 'Crown Jewels',
    cveOrTactic: 'T1005 (Data Access)',
    desc: 'Sever direct routing from DMZ hosts to PostgreSQL cluster. Require transit through zero-trust Auth Gateway.',
    pathsSevered: 7,
    simulatedScore: 16,
    blockedHopIndex: 2,
    blockedLabel: 'DB Zone Isolated',
    attackerStep: 'Attacker pivots from DMZ through Internal network toward PostgreSQL on Port 5432 (10.0.0.35).', // cgx-allow: lab replay telemetry
    defenseStep: 'Crown Jewels micro-segmentation blocks direct Internal-to-DB routing except verified Auth Gateway.',
    outcomeStep: 'SQL Database is completely isolated. Even a compromised DMZ host cannot reach Crown Jewel data.',
  },
  {
    id: 'auth_mfa',
    title: 'Enforce Strict MFA & Rate-Limiting on Auth Gateway',
    category: 'AUTH_POLICY',
    target: '10.0.0.18 (SSH Port 22)', // cgx-allow: lab replay telemetry
    zone: 'Internal Trust',
    cveOrTactic: 'T1110 (Brute Force)',
    desc: 'Rate-limit authentication exchanges to max 3 attempts per minute and require hardware token challenge.',
    pathsSevered: 4,
    simulatedScore: 36,
    blockedHopIndex: 1,
    blockedLabel: 'MFA + Rate Limit',
    attackerStep: 'Attacker attempts SSH brute-force lateral movement from DMZ into Auth Gateway (10.0.0.18).', // cgx-allow: lab replay telemetry
    defenseStep: 'Auth Gateway throttles SSH attempts (3/min) and requires hardware FIDO2/MFA verification.',
    outcomeStep: 'Credential stuffing and lateral pivot into Internal Trust zone fail at the Auth Gateway.',
  },
  {
    id: 'patch_cve_rpc',
    title: 'Simulate CVE-2024-38077 Virtual Patch on Core App', // cgx-allow: lab replay telemetry
    category: 'VIRTUAL_PATCH',
    target: '10.0.0.12 (RPC Endpoint 135)', // cgx-allow: lab replay telemetry
    zone: 'DMZ Perimeter',
    cveOrTactic: 'CVE-2024-38077 (RCE)', // cgx-allow: lab replay telemetry
    desc: 'Apply deep packet inspection filter dropping malformed Remote Procedure Call packets.',
    pathsSevered: 6,
    simulatedScore: 24,
    blockedHopIndex: 0,
    blockedLabel: 'Virtual Patch Active',
    attackerStep: 'Attacker sends malformed RPC payload to Port 135 on Core App Server (10.0.0.12) for RCE.', // cgx-allow: lab replay telemetry
    defenseStep: 'Virtual DPI signature drops malformed RPC frames at the perimeter without rebooting the server.',
    outcomeStep: 'Zero-downtime exploit neutralization: 6 downstream lateral attack trajectories are eliminated.',
  },
]

interface SnapshotDiagramProps {
  mode: 'before' | 'after'
  mutation: MutationOption
  baselineScore: number
  riskReductionPercent: number
}

const SnapshotDiagram: React.FC<SnapshotDiagramProps> = ({
  mode,
  mutation,
  baselineScore,
  riskReductionPercent,
}) => {
  const isBefore = mode === 'before'
  const hop = mutation.blockedHopIndex

  // Determine per-hop status in "after" mode
  const hop0Blocked = !isBefore && hop === 0
  const hop1Blocked = !isBefore && hop <= 1
  const hop2Blocked = !isBefore && hop <= 2

  const nodes = [
    {
      label: 'Attacker / Edge',
      sub: 'External Ingress',
      zone: 'EXTERNAL',
      x: 52,
      state: isBefore ? 'threat' : 'threat',
    },
    {
      label: 'Core App Server',
      sub: '10.0.0.12 · Port 21/135', // cgx-allow: lab replay telemetry
      zone: 'DMZ',
      x: 184,
      state: isBefore ? 'exposed' : hop === 0 ? 'protected' : 'exposed',
    },
    {
      label: 'Auth Gateway',
      sub: '10.0.0.18 · SSH 22', // cgx-allow: lab replay telemetry
      zone: 'INTERNAL',
      x: 316,
      state: isBefore ? 'exposed' : hop <= 1 ? 'protected' : 'exposed',
    },
    {
      label: 'Primary SQL DB',
      sub: '10.0.0.35 · PG 5432', // cgx-allow: lab replay telemetry
      zone: 'CROWN JEWEL',
      x: 448,
      state: isBefore ? 'critical' : 'protected',
    },
  ]

  const links = [
    { x1: 98, x2: 138, blocked: hop0Blocked, label: hop0Blocked ? mutation.blockedLabel : 'Exploit' },
    { x1: 230, x2: 270, blocked: hop1Blocked, label: hop1Blocked ? mutation.blockedLabel : 'Pivot' },
    { x1: 362, x2: 402, blocked: hop2Blocked, label: hop2Blocked ? mutation.blockedLabel : 'Exfil' },
  ]

  return (
    <div className={`sim-snapshot-panel ${isBefore ? 'before' : 'after'}`}>
      <div className="sim-snapshot-panel-header">
        <div className="sim-snapshot-badge-row">
          {isBefore ? (
            <span className="sim-snap-tag danger">
              <ShieldAlert size={13} />
              BEFORE · BASELINE SNAPSHOT
            </span>
          ) : (
            <span className="sim-snap-tag safe">
              <ShieldCheck size={13} />
              AFTER · SIMULATED SNAPSHOT
            </span>
          )}
          <span className="sim-snap-score mono">
            Risk:{' '}
            <strong className={isBefore ? 'text-rose' : 'text-emerald'}>
              {isBefore ? `${baselineScore}/100` : `${mutation.simulatedScore}/100 (-${riskReductionPercent}%)`}
            </strong>
          </span>
        </div>
        <p className="sim-snapshot-caption">
          {isBefore
            ? 'Unmitigated lateral path: an attacker can traverse from DMZ to the Crown Jewel SQL database.'
            : `With "${mutation.title}", the attack chain is broken and Crown Jewels are unreachable.`}
        </p>
      </div>

      <div className="sim-svg-wrap">
        <svg viewBox="0 0 500 156" className="sim-snapshot-svg" role="img" aria-label={`${mode} network twin snapshot`}>
          {/* Trust Zone Background Bands */}
          <rect x="12" y="12" width="90" height="132" rx="8" className="sim-zone-band ext" />
          <rect x="114" y="12" width="136" height="132" rx="8" className="sim-zone-band dmz" />
          <rect x="260" y="12" width="114" height="132" rx="8" className="sim-zone-band int" />
          <rect x="384" y="12" width="104" height="132" rx="8" className="sim-zone-band crown" />

          {/* Links between nodes */}
          {links.map((link, idx) => {
            const isExactCut = !isBefore && idx === hop
            return (
              <g key={idx}>
                <line
                  x1={link.x1}
                  y1={76}
                  x2={link.x2}
                  y2={76}
                  stroke={link.blocked ? '#10b981' : '#f43f5e'}
                  strokeWidth={link.blocked ? 2 : 2.5}
                  strokeDasharray={link.blocked ? '4 4' : '6 3'}
                />
                {!link.blocked ? (
                  <polygon
                    points={`${link.x2},76 ${link.x2 - 6},72 ${link.x2 - 6},80`}
                    fill="#f43f5e"
                  />
                ) : (
                  <g transform={`translate(${(link.x1 + link.x2) / 2}, 76)`}>
                    <circle r="10" fill={isExactCut ? '#10b981' : '#0f172a'} stroke="#10b981" strokeWidth="1.5" />
                    <path d="M-4,-4 L4,4 M4,-4 L-4,4" stroke={isExactCut ? '#06120e' : '#10b981'} strokeWidth="2" />
                  </g>
                )}
                <text
                  x={(link.x1 + link.x2) / 2}
                  y={58}
                  textAnchor="middle"
                  fontSize="8.5"
                  fontWeight="600"
                  fill={link.blocked ? '#34d399' : '#fda4af'}
                >
                  {isExactCut ? 'BLOCKED' : link.blocked ? 'SAFE' : link.label}
                </text>
              </g>
            )
          })}

          {/* Nodes */}
          {nodes.map((node, idx) => {
            const strokeColor =
              node.state === 'protected'
                ? '#10b981'
                : node.state === 'critical'
                  ? '#f43f5e'
                  : node.state === 'threat'
                    ? '#f59e0b'
                    : '#f43f5e'
            const badgeBg =
              node.state === 'protected'
                ? 'rgba(16, 185, 129, 0.16)'
                : node.state === 'threat'
                  ? 'rgba(245, 158, 11, 0.16)'
                  : 'rgba(244, 63, 94, 0.14)'

            return (
              <g key={idx} transform={`translate(${node.x}, 76)`}>
                <rect
                  x="-44"
                  y="-30"
                  width="88"
                  height="60"
                  rx="8"
                  fill="#0b121a"
                  stroke={strokeColor}
                  strokeWidth="1.6"
                />
                <rect
                  x="-36"
                  y="-24"
                  width="72"
                  height="13"
                  rx="3"
                  fill={badgeBg}
                />
                <text
                  x="0"
                  y="-15"
                  textAnchor="middle"
                  fontSize="7.5"
                  fontWeight="700"
                  fill={strokeColor}
                >
                  {node.zone}
                </text>
                <text
                  x="0"
                  y="2"
                  textAnchor="middle"
                  fontSize="9.5"
                  fontWeight="700"
                  fill="#f8fafc"
                >
                  {node.label}
                </text>
                <text
                  x="0"
                  y="15"
                  textAnchor="middle"
                  fontSize="7.2"
                  fill="#94a3b8"
                >
                  {node.sub}
                </text>
              </g>
            )
          })}
        </svg>
      </div>
    </div>
  )
}

export const SimulationsView: React.FC = () => {
  const [selectedMutationId, setSelectedMutationId] = useState<string>('close_port_21')
  const [running, setRunning] = useState<boolean>(false)
  const [appliedPolicyModal, setAppliedPolicyModal] = useState<boolean>(false)
  const [snapshotMode, setSnapshotMode] = useState<'side-by-side' | 'story'>('side-by-side')
  const [deployFeedback, setDeployFeedback] = useState<string | null>(null)

  const activeMutation =
    MUTATIONS.find((m) => m.id === selectedMutationId) || MUTATIONS[0]

  const baselineScore = 94
  const simulatedScore = activeMutation.simulatedScore
  const riskReductionPts = baselineScore - simulatedScore
  const riskReductionPercent = Math.round((riskReductionPts / baselineScore) * 100)

  const handleRunSimulation = () => {
    setRunning(true)
    setDeployFeedback(null)
    setTimeout(() => {
      setRunning(false)
    }, 500)
  }

  const handleExportReport = () => {
    const payload = {
      snapshot_id: 'Snapshot #2026-11-19T14:00',
      provenance: 'SIMULATED',
      selected_countermeasure: activeMutation.title,
      category: activeMutation.category,
      target: activeMutation.target,
      baseline_risk_score: baselineScore,
      simulated_risk_score: simulatedScore,
      risk_reduction_percent: riskReductionPercent,
      lateral_paths_severed: activeMutation.pathsSevered,
      story: {
        attacker_step: activeMutation.attackerStep,
        defense_step: activeMutation.defenseStep,
        outcome_step: activeMutation.outcomeStep,
      },
    }
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `cyberguard-simulation-${activeMutation.id}.json`
    link.click()
    URL.revokeObjectURL(url)
    setDeployFeedback(`Exported simulation snapshot report (${activeMutation.id}.json).`)
  }

  return (
    <div className="view-container">
      {/* Header */}
      <div className="view-header">
        <div>
          <h2 className="view-title">What-If Snapshot Simulator</h2>
          <p className="view-subtitle">
            Compare the live network snapshot before and after a defensive change so anyone can see exactly how an attack path is blocked.
          </p>
        </div>
        <div className="header-action-group">
          <span className="badge-provenance simulated">SIMULATED / OFFLINE TWIN</span>
        </div>
      </div>

      {deployFeedback && (
        <div className="sim-feedback-banner">
          <ShieldCheck size={16} className="text-emerald" />
          <span>{deployFeedback}</span>
          <button
            type="button"
            className="btn-icon-close"
            onClick={() => setDeployFeedback(null)}
            aria-label="Dismiss notification"
          >
            <X size={14} />
          </button>
        </div>
      )}

      {/* Visual Before / After Snapshot Comparison */}
      <div className="cg-card sim-snapshot-card">
        <div className="card-header">
          <div>
            <h3 className="card-title">Visual Snapshot Comparison (Before vs. After)</h3>
            <p className="card-subtitle">
              See how <strong className="text-cyan">{activeMutation.title}</strong> changes the attack path to your Crown Jewels
            </p>
          </div>
          <div className="sim-mode-toggle" role="tablist" aria-label="Snapshot view mode">
            <button
              type="button"
              className={`sim-toggle-btn ${snapshotMode === 'side-by-side' ? 'active' : ''}`}
              onClick={() => setSnapshotMode('side-by-side')}
            >
              <Eye size={13} />
              <span>Side-by-Side Snapshots</span>
            </button>
            <button
              type="button"
              className={`sim-toggle-btn ${snapshotMode === 'story' ? 'active' : ''}`}
              onClick={() => setSnapshotMode('story')}
            >
              <GitBranch size={13} />
              <span>Step-by-Step Story</span>
            </button>
          </div>
        </div>

        {snapshotMode === 'side-by-side' ? (
          <div className="sim-snapshots-grid">
            <SnapshotDiagram
              mode="before"
              mutation={activeMutation}
              baselineScore={baselineScore}
              riskReductionPercent={riskReductionPercent}
            />
            <SnapshotDiagram
              mode="after"
              mutation={activeMutation}
              baselineScore={baselineScore}
              riskReductionPercent={riskReductionPercent}
            />
          </div>
        ) : (
          <div className="sim-story-grid">
            <div className="sim-story-step danger">
              <span className="sim-story-num">STEP 1 · ATTACKER PATH</span>
              <h4>What the attacker tries</h4>
              <p>{activeMutation.attackerStep}</p>
            </div>
            <div className="sim-story-step action">
              <span className="sim-story-num">STEP 2 · COUNTERMEASURE</span>
              <h4>What your policy does</h4>
              <p>{activeMutation.defenseStep}</p>
            </div>
            <div className="sim-story-step safe">
              <span className="sim-story-num">STEP 3 · RESULTING SNAPSHOT</span>
              <h4>Why the network is safe</h4>
              <p>{activeMutation.outcomeStep}</p>
            </div>
          </div>
        )}
      </div>

      {/* Main Grid: 2 Columns with no overflow or collisions */}
      <div className="sim-layout-grid">
        {/* Left Column: Defensive Intervention Configurator */}
        <div className="cg-card sim-config-card">
          <div className="card-header">
            <div>
              <h3 className="card-title">Defensive Mutation Catalog</h3>
              <p className="card-subtitle">Select hypothetical policy to project on the digital twin</p>
            </div>
          </div>

          <div className="sim-form-body">
            {/* Snapshot Selector */}
            <div className="form-group">
              <label className="form-label">TARGET TWIN SNAPSHOT</label>
              <div className="snapshot-select-pill">
                <Layers size={14} className="text-cyan" />
                <span className="snapshot-name mono">Snapshot #2026-11-19T14:00</span>
                <span className="snapshot-meta">(4 Trust Zones · Baseline Risk 94/100)</span>
              </div>
            </div>

            {/* Mutation Selection Cards */}
            <div className="form-group">
              <label className="form-label">SELECT HYPOTHETICAL INTERVENTION</label>
              <div className="mutation-choices-list">
                {MUTATIONS.map((m) => {
                  const isSelected = selectedMutationId === m.id
                  return (
                    <div
                      key={m.id}
                      className={`mutation-card ${isSelected ? 'active' : ''}`}
                      onClick={() => setSelectedMutationId(m.id)}
                      role="button"
                      tabIndex={0}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault()
                          setSelectedMutationId(m.id)
                        }
                      }}
                    >
                      <div className="mutation-card-top">
                        <div className="mutation-card-title-group">
                          <div className={`radio-dot ${isSelected ? 'active' : ''}`}>
                            {isSelected && <Check size={10} strokeWidth={3} />}
                          </div>
                          <span className="mutation-title">{m.title}</span>
                        </div>
                        <span className="mutation-category-tag mono">{m.category}</span>
                      </div>

                      <p className="mutation-desc">{m.desc}</p>

                      <div className="mutation-card-footer">
                        <span className="mutation-meta-chip">
                          Target: <strong className="mono">{m.target}</strong>
                        </span>
                        <span className="mutation-meta-chip">
                          Tactic: <strong className="mono">{m.cveOrTactic}</strong>
                        </span>
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>

            {/* Primary Action Button with Consistent Height & Spacing */}
            <button
              type="button"
              className="btn-primary full-width"
              onClick={handleRunSimulation}
              disabled={running}
            >
              <Play size={14} fill="currentColor" className={running ? 'anim-spin' : ''} />
              <span>{running ? 'Re-evaluating Snapshot...' : 'Re-run Snapshot Simulation'}</span>
            </button>
          </div>
        </div>

        {/* Right Column: Differential Impact Analysis */}
        <div className="cg-card sim-results-card">
          <div className="card-header">
            <div>
              <h3 className="card-title">Differential Impact Analysis</h3>
              <p className="card-subtitle">Projected attack surface and reachability delta</p>
            </div>
            <span className="badge-provenance simulated">SIMULATED OUTCOME</span>
          </div>

          <div className="sim-results-body">
            {/* High-Contrast Score Comparison Strip */}
            <div className="score-compare-strip">
              <div className="score-box baseline">
                <span className="score-box-label">Baseline Org Risk</span>
                <div className="score-val-wrap">
                  <span className="score-box-val critical">{baselineScore}</span>
                  <span className="score-box-max">/100</span>
                </div>
                <span className="score-box-status critical">CRITICAL EXPOSURE</span>
              </div>

              <div className="score-arrow-cell">
                <ArrowRight size={22} className="text-muted" />
                <span className="score-delta-tag text-emerald">
                  -{riskReductionPts} pts ({riskReductionPercent}%)
                </span>
              </div>

              <div className="score-box mutated">
                <span className="score-box-label">Simulated Risk</span>
                <div className="score-val-wrap">
                  <span className="score-box-val low">{simulatedScore}</span>
                  <span className="score-box-max">/100</span>
                </div>
                <span className="score-box-status low">CONTROLLED SURFACE</span>
              </div>
            </div>

            {/* Structured 4-Metric Grid */}
            <div className="sim-metrics-grid">
              <div className="sim-metric-card">
                <span className="metric-card-label">Lateral Paths Severed</span>
                <span className="metric-card-val text-cyan">-{activeMutation.pathsSevered} Vectors</span>
                <span className="metric-card-hint">Shortest reachability paths neutralized</span>
              </div>

              <div className="sim-metric-card">
                <span className="metric-card-label">Surface Hardening</span>
                <span className="metric-card-val text-emerald">+{riskReductionPercent}% Safer</span>
                <span className="metric-card-hint">Calculated via MulVAL path cost delta</span>
              </div>

              <div className="sim-metric-card">
                <span className="metric-card-label">Production Impact</span>
                <span className="metric-card-val text-muted">0.0% Downtime</span>
                <span className="metric-card-hint">Applies strictly to targeted ports/rules</span>
              </div>

              <div className="sim-metric-card">
                <span className="metric-card-label">Choke Point Status</span>
                <span className="metric-card-val text-amber">DISARMED</span>
                <span className="metric-card-hint">Target isolated from database core</span>
              </div>
            </div>

            {/* Path Resolution Breakdown Table */}
            <div className="trajectory-resolution-box">
              <h4 className="box-title">Attack Trajectory Impact Breakdown</h4>
              <div className="trajectory-rows-list">
                <div className="traj-status-row blocked">
                  <div className="traj-meta">
                    <span className="traj-status-badge blocked">BLOCKED</span>
                    <span className="traj-name">Trajectory #1: Ingress ➔ Core App Server ➔ SQL DB</span>
                  </div>
                  <span className="traj-resolution text-emerald mono">
                    Severed ({activeMutation.blockedLabel})
                  </span>
                </div>

                <div className="traj-status-row surviving">
                  <div className="traj-meta">
                    <span className="traj-status-badge surviving">REROUTED</span>
                    <span className="traj-name">Trajectory #2: Phished Workstation ➔ Auth GW ➔ SQL DB</span>
                  </div>
                  <span className="traj-resolution text-amber mono">Path Cost Increased by +3 Hops</span>
                </div>
              </div>
            </div>

            {/* Recommendation & Enforcement Actions */}
            <div className="recommendation-box">
              <ShieldCheck size={20} className="text-emerald" />
              <div className="rec-text">
                <strong>Recommended Countermeasure:</strong> Deploying{' '}
                <em>"{activeMutation.title}"</em> eliminates{' '}
                <strong className="text-emerald">{activeMutation.pathsSevered} attack trajectories</strong> and reduces
                organizational risk by <strong>{riskReductionPercent}%</strong> without operational regression.
              </div>
            </div>

            {/* Bottom Action Strip */}
            <div className="sim-action-strip">
              <button
                type="button"
                className="btn-primary"
                onClick={() => setAppliedPolicyModal(true)}
              >
                <Lock size={14} />
                <span>Deploy Countermeasure to Firewall</span>
              </button>

              <button
                type="button"
                className="btn-secondary"
                onClick={handleExportReport}
              >
                <FileText size={14} />
                <span>Export Impact Report</span>
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Confirmation Modal */}
      {appliedPolicyModal && (
        <div className="incident-drawer-overlay" onClick={() => setAppliedPolicyModal(false)}>
          <div className="modal-dialog-box" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3 className="modal-title">Confirm Countermeasure Deployment</h3>
              <button
                type="button"
                className="btn-icon-close"
                onClick={() => setAppliedPolicyModal(false)}
              >
                <X size={16} />
              </button>
            </div>
            <div className="modal-body">
              <p>
                You are about to deploy the following policy to the production packet filter:{' '}
                <strong>{activeMutation.title}</strong> on target{' '}
                <strong className="mono">{activeMutation.target}</strong>.
              </p>
              <div className="alert-callout warning">
                <AlertTriangle size={16} />
                <span>All dynamic firewall shuns are bounded by a 15-minute TTL and logged to the immutable audit trail.</span>
              </div>
            </div>
            <div className="modal-footer">
              <button
                type="button"
                className="btn-secondary"
                onClick={() => setAppliedPolicyModal(false)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn-primary"
                onClick={() => {
                  setDeployFeedback(`Policy queued for four-eyes approval: ${activeMutation.title}`)
                  setAppliedPolicyModal(false)
                }}
              >
                Authorize & Deploy Policy
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
