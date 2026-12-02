
export interface AuthenticatedUser {
  id: string
  email: string
  full_name: string
  is_verified: boolean
  created_at: string
}

export interface Organization {
  id: string
  name: string
  slug: string
  is_active: boolean
  created_at: string
}

export interface NetworkScope {
  id: string
  organization_id: string
  name: string
  description: string | null
  status: 'active' | 'disabled'
  cidr_ranges: string[]
  created_at: string
  updated_at: string
}

export type DiscoveryProfile =
  | 'host_discovery'
  | 'tcp_service_discovery'

export type DiscoveryScanStatus =
  | 'queued'
  | 'running'
  | 'completed'
  | 'failed'
  | 'cancelled'

export interface DiscoveryScan {
  id: number
  organization_id: string
  network_scope_id: string
  target: string
  scan_type: string
  status: DiscoveryScanStatus
  started_at: string
  completed_at: string | null
  error_message: string | null
  scanner_name: string | null
  scanner_version: string | null
}

export interface DiscoveryScanList {
  items: DiscoveryScan[]
  total: number
}

export interface MonitoringStats {
  status: 'stopped' | 'starting' | 'running' | 'stopping' | 'failed'
  interface: string | null
  captured_packets: number
  queued_packets: number
  processed_packets: number
  dropped_packets: number
  ignored_packets: number
  processing_errors: number
  queue_size: number
  callback_packets_received: number
  parsed_packets: number
  queue_dropped_packets: number
  ignored_non_ip_packets: number
  ignored_out_of_scope_packets: number
  malformed_packets: number
  current_queue_size: number
  maximum_queue_capacity: number
  packet_history_size: number
  packet_history_capacity: number
  capture_started_at: string | null
  capture_duration: number
  capture_interface: string | null
  active_capture_filter: string | null
  kernel_capture_received: number | null
  kernel_capture_drops: number | null
  kernel_capture_status: 'available' | 'unavailable' | 'unsupported'
  interface_drop_metrics: Record<string, string | number> | null
  capture_buffer_bytes: number | null
  lifetime_callback_packets_received: number
  lifetime_parsed_packets: number
  lifetime_queued_packets: number
  lifetime_processed_packets: number
  lifetime_queue_dropped_packets: number
  lifetime_ignored_non_ip_packets: number
  lifetime_ignored_out_of_scope_packets: number
  lifetime_malformed_packets: number
  lifetime_processing_errors: number
}

export interface NIDSAlert {
  id: string
  rule_id: string
  name: string
  severity: string
  occurred_at: string
  source_ip: string
  destination_ip: string
  description: string
  evidence: string
  status: 'open' | 'acknowledged' | 'resolved'
}

export interface NIDSAlertList {
  items: NIDSAlert[]
  total: number
}

export class BackendRequestError extends Error {
  readonly status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'BackendRequestError'
    this.status = status
  }
}

async function authenticatedRequest<T>(
  endpoint: string,
  idToken: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await fetch(`/api-backend/api/v1${endpoint}`, {
    ...options,
    headers: {
      Accept: 'application/json',
      Authorization: `Bearer ${idToken}`,
      ...(options.body ? { 'Content-Type': 'application/json' } : {}),
      ...options.headers,
    },
    cache: 'no-store',
  })

  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)

    let detail = `Backend request failed (HTTP ${response.status}).`
    if (typeof body === 'object' && body !== null && 'detail' in body) {
      const rawDetail = (body as { detail: unknown }).detail
      if (typeof rawDetail === 'string') {
        detail = rawDetail
      } else if (Array.isArray(rawDetail)) {
        detail = rawDetail
          .map((item: { msg?: string; loc?: string[] }) =>
            item.msg ? `${item.loc?.slice(-1)[0] ?? 'field'}: ${item.msg}` : JSON.stringify(item),
          )
          .join('; ')
      }
    }

    throw new BackendRequestError(detail, response.status)
  }

  return response.json() as Promise<T>
}

export function synchronizeUser(
  fullName: string,
  idToken: string,
): Promise<AuthenticatedUser> {
  return authenticatedRequest<AuthenticatedUser>(
    '/auth/sync',
    idToken,
    {
      method: 'POST',
      body: JSON.stringify({ full_name: fullName }),
    },
  )
}

export function getAuthenticatedUser(
  idToken: string,
): Promise<AuthenticatedUser> {
  return authenticatedRequest<AuthenticatedUser>(
    '/auth/me',
    idToken,
  )
}

export function getOrganizations(
  idToken: string,
): Promise<Organization[]> {
  return authenticatedRequest<Organization[]>(
    '/organizations',
    idToken,
  )
}

export function createOrganization(
  name: string,
  slug: string,
  idToken: string,
): Promise<Organization> {
  return authenticatedRequest<Organization>(
    '/organizations',
    idToken,
    {
      method: 'POST',
      body: JSON.stringify({ name, slug }),
    },
  )
}

export function getNetworkScopes(
  organizationId: string,
  idToken: string,
): Promise<NetworkScope[]> {
  return authenticatedRequest<NetworkScope[]>(
    `/organizations/${encodeURIComponent(organizationId)}/network-scopes`,
    idToken,
  )
}

export function createNetworkScope(
  organizationId: string,
  name: string,
  description: string,
  cidrRanges: string[],
  idToken: string,
): Promise<NetworkScope> {
  return authenticatedRequest<NetworkScope>(
    `/organizations/${encodeURIComponent(organizationId)}/network-scopes`,
    idToken,
    {
      method: 'POST',
      body: JSON.stringify({
        name,
        description: description.trim() || null,
        cidr_ranges: cidrRanges,
      }),
    },
  )
}

export function createDiscoveryScan(
  organizationId: string,
  scopeId: string,
  targetCidr: string,
  profile: DiscoveryProfile,
  idToken: string,
): Promise<DiscoveryScan> {
  return authenticatedRequest<DiscoveryScan>(
    `/organizations/${encodeURIComponent(organizationId)}/network-scopes/${encodeURIComponent(scopeId)}/scans`,
    idToken,
    {
      method: 'POST',
      body: JSON.stringify({
        target_cidr: targetCidr,
        profile,
      }),
    },
  )
}

export function getDiscoveryScans(
  organizationId: string,
  scopeId: string,
  idToken: string,
  limit = 50,
  offset = 0,
): Promise<DiscoveryScanList> {
  const query = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  })

  return authenticatedRequest<DiscoveryScanList>(
    `/organizations/${encodeURIComponent(organizationId)}/network-scopes/${encodeURIComponent(scopeId)}/scans?${query.toString()}`,
    idToken,
  )
}

export function getMonitoringStatus(organizationId: string, scopeId: string, idToken: string) {
  return authenticatedRequest<MonitoringStats>(
    `/organizations/${encodeURIComponent(organizationId)}/network-scopes/${encodeURIComponent(scopeId)}/monitoring/status`, idToken,
  )
}

export function startMonitoring(organizationId: string, scopeId: string, networkInterface: string, idToken: string) {
  return authenticatedRequest<MonitoringStats>(
    `/organizations/${encodeURIComponent(organizationId)}/network-scopes/${encodeURIComponent(scopeId)}/monitoring/start`, idToken,
    { method: 'POST', body: JSON.stringify({ interface: networkInterface }) },
  )
}

export function stopMonitoring(organizationId: string, scopeId: string, idToken: string) {
  return authenticatedRequest<MonitoringStats>(
    `/organizations/${encodeURIComponent(organizationId)}/network-scopes/${encodeURIComponent(scopeId)}/monitoring/stop`, idToken,
    { method: 'POST' },
  )
}

export function getNIDSAlerts(organizationId: string, scopeId: string, idToken: string) {
  return authenticatedRequest<NIDSAlertList>(
    `/organizations/${encodeURIComponent(organizationId)}/network-scopes/${encodeURIComponent(scopeId)}/nids-alerts?limit=50`, idToken,
  )
}

export function updateNIDSAlertStatus(organizationId: string, scopeId: string, alertId: string, status: NIDSAlert['status'], idToken: string) {
  return authenticatedRequest<NIDSAlert>(
    `/organizations/${encodeURIComponent(organizationId)}/network-scopes/${encodeURIComponent(scopeId)}/nids-alerts/${encodeURIComponent(alertId)}/status`, idToken,
    { method: 'PATCH', body: JSON.stringify({ status }) },
  )
}

export interface WiresharkPacket {
  id: number
  time: string
  timestamp?: string
  time_rel: number
  source: string
  source_ip: string
  source_port: number | null
  destination: string
  destination_ip: string
  destination_port: number | null
  ip_version?: number
  network_protocol?: string | null
  l2_protocol?: string | null
  protocol: string
  length: number
  tcp_flags: number | null
  flags_desc: string
  info: string
  provenance?: 'OBSERVED'
  in_scope?: boolean
  is_anomaly: boolean
  anomaly_rule: string | null
  anomaly_rule_id?: string | null
  anomaly_severity: string | null
  ml_prediction?: string | null
  ml_confidence?: number | null
  ml_model_version_id?: string | null
}

export interface AnomalyPacketRecord {
  id: string
  seq_id?: number
  packet_id: number
  timestamp: string
  time: string
  rule_id: string
  name: string
  severity: 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW'
  source: string
  destination: string
  protocol: string
  description: string
  evidence: string
  provenance?: 'DERIVED'
  ml_prediction?: string | null
  ml_confidence?: number | null
  ml_model_version_id?: string | null
}

export interface PacketsResponse {
  packets: WiresharkPacket[]
  total_captured: number
  latest_id: number
  oldest_retained_id: number
  newest_retained_id: number
  retention_gap: boolean
  dropped_before_cursor: number
  has_more: boolean
  history_size: number
  history_capacity: number
  is_capturing: boolean
}

export interface AnomaliesResponse {
  anomalies: AnomalyPacketRecord[]
  total_anomalies: number
  latest_seq?: number
}

export function getMonitoringPackets(
  organizationId: string,
  scopeId: string,
  idToken: string,
  sinceId = 0,
  limit = 250,
): Promise<PacketsResponse> {
  const query = new URLSearchParams({
    since_id: String(sinceId),
    limit: String(limit),
  })
  return authenticatedRequest<PacketsResponse>(
    `/organizations/${encodeURIComponent(organizationId)}/network-scopes/${encodeURIComponent(scopeId)}/monitoring/packets?${query.toString()}`,
    idToken,
  )
}

export function getMonitoringAnomalies(
  organizationId: string,
  scopeId: string,
  idToken: string,
  limit = 50,
  sinceSeq = 0,
): Promise<AnomaliesResponse> {
  const query = new URLSearchParams({
    limit: String(limit),
    since_seq: String(sinceSeq),
  })
  return authenticatedRequest<AnomaliesResponse>(
    `/organizations/${encodeURIComponent(organizationId)}/network-scopes/${encodeURIComponent(scopeId)}/monitoring/anomalies?${query.toString()}`,
    idToken,
  )
}
