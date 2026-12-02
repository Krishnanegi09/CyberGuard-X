import type { WiresharkPacket } from '../services/backendAuth'

export function mergeUniquePackets(
  existing: WiresharkPacket[],
  incoming: WiresharkPacket[],
  maxRetained = 1000,
): WiresharkPacket[] {
  if (incoming.length === 0) return existing
  const seen = new Set(existing.map((p) => p.id))
  const next = [...existing]
  for (const pkt of incoming) {
    if (!seen.has(pkt.id)) {
      seen.add(pkt.id)
      next.push(pkt)
    }
  }
  return next.slice(-maxRetained)
}

export function filterPacketList(
  packets: WiresharkPacket[],
  protocolFilter: string,
  searchQuery: string,
): WiresharkPacket[] {
  const q = searchQuery.trim().toLowerCase()
  return packets.filter((p) => {
    if (protocolFilter !== 'ALL') {
      const protoUpper = p.protocol.toUpperCase()
      if (protocolFilter === 'ANOMALIES') {
        if (!p.is_anomaly) return false
      } else if (protocolFilter === 'ICMP') {
        if (protoUpper !== 'ICMP') return false
      } else if (!protoUpper.includes(protocolFilter)) {
        return false
      }
    }
    if (!q) return true
    return (
      p.source.toLowerCase().includes(q) ||
      p.destination.toLowerCase().includes(q) ||
      p.protocol.toLowerCase().includes(q) ||
      p.info.toLowerCase().includes(q) ||
      (p.flags_desc && p.flags_desc.toLowerCase().includes(q))
    )
  })
}
