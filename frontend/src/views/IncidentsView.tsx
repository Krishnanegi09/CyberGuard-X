import React, { useState, useEffect, useCallback } from 'react'
import {
  ArrowRight,
  Clock,
  Search,
  ExternalLink,
  X,
  Lock,
  Bot,
  Send,
  ShieldCheck,
  RefreshCw,
} from 'lucide-react'

export interface IncidentItem {
  id: string
  title: string
  severity: 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW'
  status: 'NEW' | 'TRIAGED' | 'INVESTIGATING' | 'CONTAINMENT' | 'RESOLVED'
  affected_asset: string
  source_ip: string
  destination_ip: string
  opened_at: string
  confidence: number
  summary: string
  mitre_techniques: string[]
  detection_ids: string[]
  timeline: { time: string; event: string; source: string; alert_id?: string | null }[]
  provenance: string
}

interface InvestigationReport {
  target_ip: string
  asset_name: string | null
  risk_score: number
  risk_category: 'Critical' | 'High' | 'Medium' | 'Low'
  risk_explanation: string
  decision: string
  decision_rationale: string
  confirmed_facts: string[]
  strongly_supported_hypotheses: string[]
  unverified_possibilities: string[]
  missing_evidence: string[]
  recommended_actions: string[]
  cited_alert_ids: string[]
  generated_at: string
  provenance: string
}

interface CopilotResponse {
  question: string
  answer: string
  citations: string[]
  data_available: boolean
  provenance: string
}

interface IncidentsViewProps {
  organizationId?: string
  getIdToken?: () => Promise<string>
}

export const IncidentsView: React.FC<IncidentsViewProps> = ({
  organizationId,
  getIdToken,
}) => {
  const [incidents, setIncidents] = useState<IncidentItem[]>([])
  const [loading, setLoading] = useState(false)
  const [search, setSearch] = useState('')
  const [severityFilter, setSeverityFilter] = useState<
    'ALL' | 'CRITICAL' | 'HIGH' | 'MEDIUM'
  >('ALL')
  const [statusFilter, setStatusFilter] = useState<
    'ALL' | 'NEW' | 'TRIAGED' | 'INVESTIGATING' | 'RESOLVED'
  >('ALL')
  const [selectedIncident, setSelectedIncident] = useState<IncidentItem | null>(null)
  const [investigation, setInvestigation] = useState<InvestigationReport | null>(null)
  const [investigating, setInvestigating] = useState(false)
  const [investigationError, setInvestigationError] = useState<string | null>(null)
  const [investigateTargetIp, setInvestigateTargetIp] = useState<string>('')
  const [triageLoading, setTriageLoading] = useState(false)
  const [triageFeedback, setTriageFeedback] = useState<string | null>(null)

  // AI SOC Analyst Copilot state
  const [copilotQuestion, setCopilotQuestion] = useState('')
  const [copilotLoading, setCopilotLoading] = useState(false)
  const [copilotAnswer, setCopilotAnswer] = useState<CopilotResponse | null>(null)
  const [copilotError, setCopilotError] = useState<string | null>(null)

  const loadIncidents = useCallback(async () => {
    if (!organizationId || !getIdToken) return
    setLoading(true)
    try {
      const token = await getIdToken()
      const res = await fetch(
        `/api/v1/organizations/${encodeURIComponent(organizationId)}/soc/incidents`,
        { headers: { Authorization: `Bearer ${token}` } }
      )
      if (res.ok) {
        const data: IncidentItem[] = await res.json()
        setIncidents(data)
      }
    } catch (e) {
      console.warn('Failed to load correlated SOC incidents', e)
    } finally {
      setLoading(false)
    }
  }, [organizationId, getIdToken])

  useEffect(() => {
    if (!organizationId || !getIdToken) return
    let active = true
    const load = async () => {
      try {
        const token = await getIdToken()
        const res = await fetch(
          `/api/v1/organizations/${encodeURIComponent(organizationId)}/soc/incidents`,
          { headers: { Authorization: `Bearer ${token}` } }
        )
        if (active && res.ok) {
          const data: IncidentItem[] = await res.json()
          setIncidents(data)
        }
      } catch (e) {
        console.warn('Failed to load correlated SOC incidents', e)
      }
    }
    void load()
    return () => {
      active = false
    }
  }, [organizationId, getIdToken])

  const handleInvestigate = useCallback(
    async (targetIp: string) => {
      if (!organizationId || !getIdToken || !targetIp) return
      setInvestigating(true)
      setInvestigationError(null)
      setInvestigateTargetIp(targetIp)
      try {
        const token = await getIdToken()
        const res = await fetch(
          `/api/v1/organizations/${encodeURIComponent(organizationId)}/soc/investigate`,
          {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              Authorization: `Bearer ${token}`,
            },
            body: JSON.stringify({ target_ip: targetIp }),
          }
        )
        if (res.ok) {
          const report: InvestigationReport = await res.json()
          setInvestigation(report)
        } else {
          setInvestigationError(`Investigation failed (HTTP ${res.status})`)
        }
      } catch (e) {
        console.warn('Failed to run AI investigation', e)
        setInvestigationError('Network error while running AI investigation.')
      } finally {
        setInvestigating(false)
      }
    },
    [organizationId, getIdToken]
  )

  const openIncidentDrawer = (inc: IncidentItem) => {
    setSelectedIncident(inc)
    setInvestigation(null)
    setInvestigationError(null)
    setTriageFeedback(null)
    void handleInvestigate(inc.source_ip)
  }

  const handleTriageAction = async (
    action: 'acknowledge' | 'resolve' | 'reopen' | 'request_containment'
  ) => {
    if (!selectedIncident || !organizationId || !getIdToken) return
    setTriageLoading(true)
    setTriageFeedback(null)
    try {
      const token = await getIdToken()
      const res = await fetch(
        `/api/v1/organizations/${encodeURIComponent(organizationId)}/soc/incidents/triage`,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({
            detection_ids: selectedIncident.detection_ids,
            action,
          }),
        }
      )
      if (res.ok) {
        const data: {
          updated_alerts: number
          resulting_status: IncidentItem['status']
          message: string
        } = await res.json()
        setTriageFeedback(data.message)
        setSelectedIncident((prev) =>
          prev ? { ...prev, status: data.resulting_status } : null
        )
        void loadIncidents()
      } else {
        setTriageFeedback(`Action failed (HTTP ${res.status})`)
      }
    } catch (e) {
      console.warn('Incident triage action failed', e)
      setTriageFeedback('Network error while updating incident status.')
    } finally {
      setTriageLoading(false)
    }
  }

  const submitCopilotQuery = async (questionText: string) => {
    const trimmed = questionText.trim()
    if (!trimmed || !organizationId || !getIdToken) return
    setCopilotQuestion(trimmed)
    setCopilotLoading(true)
    setCopilotError(null)
    try {
      const token = await getIdToken()
      const res = await fetch(
        `/api/v1/organizations/${encodeURIComponent(organizationId)}/soc/copilot`,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({ question: trimmed }),
        }
      )
      if (res.ok) {
        const ans: CopilotResponse = await res.json()
        setCopilotAnswer(ans)
      } else {
        setCopilotError(`Copilot request failed (HTTP ${res.status})`)
      }
    } catch (e) {
      console.warn('Copilot query failed', e)
      setCopilotError('Network error while querying AI SOC Copilot.')
    } finally {
      setCopilotLoading(false)
    }
  }

  const handleAskCopilot = async (e: React.FormEvent) => {
    e.preventDefault()
    await submitCopilotQuery(copilotQuestion)
  }

  const filtered = incidents.filter((inc) => {
    const matchSev = severityFilter === 'ALL' || inc.severity === severityFilter
    const matchStat = statusFilter === 'ALL' || inc.status === statusFilter
    const matchQuery =
      inc.id.toLowerCase().includes(search.toLowerCase()) ||
      inc.title.toLowerCase().includes(search.toLowerCase()) ||
      inc.affected_asset.toLowerCase().includes(search.toLowerCase()) ||
      inc.destination_ip.includes(search) ||
      inc.source_ip.includes(search)
    return matchSev && matchStat && matchQuery
  })

  const criticalCount = incidents.filter((i) => i.severity === 'CRITICAL').length
  const highCount = incidents.filter((i) => i.severity === 'HIGH').length
  const resolvedCount = incidents.filter((i) => i.status === 'RESOLVED').length

  return (
    <div className="view-container">
      {/* Header with Quick Stat Pills */}
      <div className="view-header">
        <div>
          <h2 className="view-title">Autonomous AI SOC &amp; Security Incidents</h2>
          <p className="view-subtitle">
            Correlated multi-indicator incidents, Autonomous AI Investigation reports, policy-driven decisions, and evidence-cited Analyst Copilot.
          </p>
        </div>
        <div className="incident-stat-strip">
          <div className="stat-pill-item critical">
            <span className="stat-pill-label">Critical</span>
            <span className="stat-pill-val">{criticalCount}</span>
          </div>
          <div className="stat-pill-item high">
            <span className="stat-pill-label">High</span>
            <span className="stat-pill-val">{highCount}</span>
          </div>
          <div className="stat-pill-item contained">
            <span className="stat-pill-label">Resolved</span>
            <span className="stat-pill-val">{resolvedCount}</span>
          </div>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => void loadIncidents()}
            disabled={loading}
          >
            <RefreshCw size={14} className={loading ? 'anim-spin' : ''} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {/* Interactive AI SOC Analyst Copilot */}
      <div className="cg-card copilot-card">
        <div className="card-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <Bot size={18} className="text-cyan" />
            <div>
              <h3 className="card-title">AI SOC Analyst Copilot</h3>
              <p className="card-subtitle">
                Ask about current threats, risky assets, IP flags, vulnerabilities, or containment recommendations (cited from live DB records).
              </p>
            </div>
          </div>
          <span className="badge-provenance derived">EVIDENCE-BACKED COPILOT</span>
        </div>

        <form onSubmit={handleAskCopilot} className="copilot-form">
          <input
            type="text"
            className="copilot-input"
            placeholder="e.g. What threats are currently detected? / Which asset has the highest risk? / Investigate 192.0.0.2"
            value={copilotQuestion}
            onChange={(e) => setCopilotQuestion(e.target.value)}
          />
          <button
            type="submit"
            className="btn-primary"
            disabled={copilotLoading || !copilotQuestion.trim()}
          >
            <Send size={14} />
            <span>{copilotLoading ? 'Analyzing...' : 'Ask Copilot'}</span>
          </button>
        </form>

        <div className="copilot-chips">
          {[
            'What threats are currently detected?',
            'Which asset has the highest risk?',
            'List vulnerabilities & CVEs',
            'Recommend containment actions',
          ].map((prompt) => (
            <button
              key={prompt}
              type="button"
              className="copilot-chip"
              onClick={() => void submitCopilotQuery(prompt)}
              disabled={copilotLoading}
            >
              {prompt}
            </button>
          ))}
        </div>

        {copilotError && <div className="copilot-error">{copilotError}</div>}

        {copilotAnswer && (
          <div className="copilot-response">
            <div className="copilot-response-head">
              <span>COPILOT RESPONSE · {copilotAnswer.provenance}</span>
              <span>
                {copilotAnswer.data_available
                  ? `${copilotAnswer.citations.length} Citation(s)`
                  : 'No Matching Telemetry'}
              </span>
            </div>
            <div style={{ color: 'var(--text-primary)' }}>{copilotAnswer.answer}</div>
            {copilotAnswer.citations.length > 0 && (
              <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                {copilotAnswer.citations.map((c, idx) => (
                  <span key={idx} className="mitre-tag mono">
                    {c}
                  </span>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Filter Toolbar */}
      <div className="toolbar-row">
        <div className="toolbar-search">
          <Search size={15} className="toolbar-search-icon" />
          <input
            type="text"
            className="toolbar-search-input"
            placeholder="Search incidents by ID, title, asset, or IP..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>

        <div className="toolbar-filters">
          <span className="filter-label">Severity:</span>
          {(['ALL', 'CRITICAL', 'HIGH', 'MEDIUM'] as const).map((sev) => (
            <button
              key={sev}
              type="button"
              className={`filter-btn ${severityFilter === sev ? 'active' : ''}`}
              onClick={() => setSeverityFilter(sev)}
            >
              {sev}
            </button>
          ))}
        </div>

        <div className="toolbar-filters">
          <span className="filter-label">Status:</span>
          {(['ALL', 'NEW', 'TRIAGED', 'INVESTIGATING', 'RESOLVED'] as const).map((stat) => (
            <button
              key={stat}
              type="button"
              className={`filter-btn ${statusFilter === stat ? 'active' : ''}`}
              onClick={() => setStatusFilter(stat)}
            >
              {stat}
            </button>
          ))}
        </div>
      </div>

      {/* Incident Cards Grid */}
      {filtered.length === 0 ? (
        <div className="cg-card" style={{ padding: '36px', textAlign: 'center' }}>
          <ShieldCheck size={36} className="text-emerald" style={{ marginBottom: '10px' }} />
          <h3 className="card-title">No Correlated Security Incidents</h3>
          <p className="card-subtitle" style={{ maxWidth: '480px', margin: '6px auto 0' }}>
            The correlation engine builds incidents automatically from real Wire NIDS alerts and discovery findings. Start Wire NIDS capture or run a scan to ingest live telemetry.
          </p>
        </div>
      ) : (
        <div className="incidents-list">
          {filtered.map((inc) => (
            <div
              key={inc.id}
              className="cg-card incident-row-card"
              onClick={() => openIncidentDrawer(inc)}
            >
              <div className="inc-card-left">
                <div className="inc-top-row">
                  <span className="inc-id mono">{inc.id}</span>
                  <span className={`severity-badge ${inc.severity.toLowerCase()}`}>
                    {inc.severity}
                  </span>
                  <span className={`inc-status-pill ${inc.status.toLowerCase()}`}>
                    {inc.status}
                  </span>
                  <span className="inc-time text-muted">
                    <Clock size={12} /> {new Date(inc.opened_at).toLocaleString()}
                  </span>
                </div>

                <h3 className="inc-title">{inc.title}</h3>
                <p className="inc-summary">{inc.summary}</p>

                <div className="inc-tags-row">
                  {inc.mitre_techniques.map((t) => (
                    <span key={t} className="mitre-tag mono">
                      {t}
                    </span>
                  ))}
                  <span className="inc-analyst">
                    Confidence: {Math.round(inc.confidence * 100)}%
                  </span>
                </div>
              </div>

              <div className="inc-card-right">
                <div className="inc-asset-box">
                  <span className="asset-box-label">Source → Target</span>
                  <span className="asset-box-name">{inc.affected_asset}</span>
                  <span className="asset-box-ip mono">
                    {inc.source_ip} → {inc.destination_ip}
                  </span>
                </div>
                <button type="button" className="btn-secondary">
                  <span>Investigate</span>
                  <ArrowRight size={14} />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Incident Detail & Autonomous AI Investigation Drawer */}
      {selectedIncident && (
        <div className="incident-drawer-overlay" onClick={() => setSelectedIncident(null)}>
          <div className="incident-drawer" onClick={(e) => e.stopPropagation()}>
            <div className="drawer-header">
              <div>
                <span className="inc-id mono">{selectedIncident.id}</span>
                <h2 className="drawer-title">{selectedIncident.title}</h2>
              </div>
              <button
                type="button"
                className="btn-icon-close"
                onClick={() => setSelectedIncident(null)}
              >
                <X size={18} />
              </button>
            </div>

            <div className="drawer-body">
              <div className="drawer-meta-grid">
                <div className="meta-item">
                  <span className="meta-label">Target Asset</span>
                  <span className="meta-val">
                    {selectedIncident.affected_asset} ({selectedIncident.destination_ip})
                  </span>
                </div>
                <div className="meta-item">
                  <span className="meta-label">Source IP</span>
                  <span className="meta-val mono">{selectedIncident.source_ip}</span>
                </div>
                <div className="meta-item">
                  <span className="meta-label">Severity / Status</span>
                  <span className="meta-val">
                    {selectedIncident.severity} · {selectedIncident.status}
                  </span>
                </div>
              </div>

              <div className="drawer-section">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px', flexWrap: 'wrap', marginBottom: '6px' }}>
                  <h4 className="drawer-section-title" style={{ margin: 0 }}>
                    Autonomous AI Investigation Agent
                  </h4>
                  <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                    <button
                      type="button"
                      className={investigateTargetIp === selectedIncident.source_ip ? 'btn-primary' : 'btn-secondary'}
                      onClick={() => void handleInvestigate(selectedIncident.source_ip)}
                      disabled={investigating}
                    >
                      <Bot size={14} />
                      <span>
                        {investigating && investigateTargetIp === selectedIncident.source_ip
                          ? 'Investigating...'
                          : 'Investigate Source'}
                      </span>
                    </button>
                    {selectedIncident.destination_ip !== selectedIncident.source_ip && (
                      <button
                        type="button"
                        className={investigateTargetIp === selectedIncident.destination_ip ? 'btn-primary' : 'btn-secondary'}
                        onClick={() => void handleInvestigate(selectedIncident.destination_ip)}
                        disabled={investigating}
                      >
                        <Bot size={14} />
                        <span>
                          {investigating && investigateTargetIp === selectedIncident.destination_ip
                            ? 'Investigating...'
                            : 'Investigate Target'}
                        </span>
                      </button>
                    )}
                  </div>
                </div>

                {investigationError && (
                  <div className="copilot-error">{investigationError}</div>
                )}

                {investigating && !investigation && (
                  <div className="copilot-response">
                    <span className="text-muted">
                      Running Autonomous AI Investigation against PostgreSQL alerts, assets, and Digital Twin...
                    </span>
                  </div>
                )}

                {investigation && (
                  <div
                    style={{
                      padding: '12px',
                      borderRadius: 'var(--radius-md)',
                      background: 'var(--bg-canvas)',
                      border: '1px solid var(--border-subtle)',
                      fontSize: '12.5px',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: '8px',
                    }}
                  >
                    <div>
                      <strong>Target:</strong>{' '}
                      <span className="mono">{investigation.target_ip}</span>
                      {' · '}
                      <strong>Risk Score:</strong>{' '}
                      <span className="text-rose">{investigation.risk_score}/100 ({investigation.risk_category})</span>
                      {' · '}
                      <strong>Policy Decision:</strong>{' '}
                      <span className="text-cyan">{investigation.decision}</span>
                    </div>
                    <div className="text-muted">{investigation.risk_explanation}</div>
                    <div>
                      <strong>Decision Rationale:</strong> {investigation.decision_rationale}
                    </div>
                    <div>
                      <strong>Confirmed Facts:</strong>
                      <ul style={{ margin: '4px 0 0 18px' }}>
                        {investigation.confirmed_facts.map((f, i) => (
                          <li key={i}>{f}</li>
                        ))}
                      </ul>
                    </div>
                    {investigation.strongly_supported_hypotheses.length > 0 && (
                      <div>
                        <strong>Supported Hypotheses:</strong>
                        <ul style={{ margin: '4px 0 0 18px' }}>
                          {investigation.strongly_supported_hypotheses.map((h, i) => (
                            <li key={i}>{h}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {investigation.unverified_possibilities.length > 0 && (
                      <div>
                        <strong>Unverified Possibilities:</strong>
                        <ul style={{ margin: '4px 0 0 18px' }}>
                          {investigation.unverified_possibilities.map((u, i) => (
                            <li key={i}>{u}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {investigation.missing_evidence.length > 0 && (
                      <div className="text-muted">
                        <strong>Missing Evidence:</strong> {investigation.missing_evidence.join(' ')}
                      </div>
                    )}
                    <div>
                      <strong>Recommended Actions:</strong>
                      <ul style={{ margin: '4px 0 0 18px' }}>
                        {investigation.recommended_actions.map((a, i) => (
                          <li key={i}>{a}</li>
                        ))}
                      </ul>
                    </div>
                  </div>
                )}
              </div>

              <div className="drawer-section">
                <h4 className="drawer-section-title">Correlated Incident Timeline</h4>
                <div className="timeline-list">
                  {selectedIncident.timeline.map((step, idx) => (
                    <div key={idx} className="timeline-item">
                      <div className="timeline-dot" />
                      <div className="timeline-content">
                        <div className="timeline-head">
                          <span className="timeline-time mono">{step.time}</span>
                          <span className="timeline-actor">{step.source}</span>
                        </div>
                        <p className="timeline-event">{step.event}</p>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {triageFeedback && (
                <div className="copilot-response">
                  <span style={{ color: '#34d399', fontWeight: 600 }}>{triageFeedback}</span>
                </div>
              )}

              <div className="drawer-actions">
                <button
                  type="button"
                  className="btn-primary"
                  disabled={triageLoading}
                  onClick={() => void handleTriageAction('request_containment')}
                >
                  <Lock size={14} />
                  <span>{triageLoading ? 'Updating...' : 'Request Four-Eyes Containment'}</span>
                </button>
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={triageLoading}
                  onClick={() => void handleTriageAction('acknowledge')}
                >
                  <ShieldCheck size={14} />
                  <span>Start Investigation</span>
                </button>
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={triageLoading}
                  onClick={() => void handleTriageAction('resolve')}
                >
                  <span>Mark Resolved</span>
                </button>
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => setSelectedIncident(null)}
                >
                  <ExternalLink size={14} />
                  <span>Close</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
