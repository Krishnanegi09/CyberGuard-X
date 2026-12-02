import assert from 'node:assert/strict'
import test from 'node:test'
import { filterPacketList, mergeUniquePackets } from '../src/utils/packetStream.ts'
import type { WiresharkPacket } from '../src/services/backendAuth.ts'

function makePkt(id: number, protocol: string, overrides: Partial<WiresharkPacket> = {}): WiresharkPacket {
  return {
    id,
    time: '12:00:00.000',
    time_rel: id * 0.1,
    source: '127.0.0.1:50000',
    source_ip: '127.0.0.1',
    source_port: 50000,
    destination: '127.0.0.1:8000',
    destination_ip: '127.0.0.1',
    destination_port: 8000,
    protocol,
    length: 64,
    tcp_flags: 0x02,
    flags_desc: '[SYN]',
    info: `50000 -> 8000 [SYN] Len=64`,
    is_anomaly: false,
    anomaly_rule: null,
    anomaly_severity: null,
    ...overrides,
  }
}

test('mergeUniquePackets deduplicates by id and respects maxRetained', () => {
  const initial = [makePkt(1, 'TCP'), makePkt(2, 'UDP')]
  const incoming = [makePkt(2, 'UDP'), makePkt(3, 'ICMP'), makePkt(4, 'ARP')]
  const merged = mergeUniquePackets(initial, incoming, 3)

  assert.deepEqual(
    merged.map((p) => p.id),
    [2, 3, 4],
  )
})

test('filterPacketList filters by protocol and search query accurately', () => {
  const list = [
    makePkt(1, 'TCP'),
    makePkt(2, 'ICMP', { info: 'ICMP Type=8 Code=0 Len=64' }),
    makePkt(3, 'ICMPv6', { info: 'ICMPv6 Type=128 Code=0 Len=64' }),
    makePkt(4, 'ARP', { info: 'ARP Request: 127.0.0.1 -> 127.0.0.2' }),
    makePkt(5, 'TCP', { is_anomaly: true, anomaly_rule: 'TCP SYN Port Scan' }),
  ]

  assert.equal(filterPacketList(list, 'ALL', '').length, 5)
  assert.deepEqual(filterPacketList(list, 'ICMP', '').map((p) => p.id), [2])
  assert.deepEqual(filterPacketList(list, 'ICMPV6', '').map((p) => p.id), [3])
  assert.deepEqual(filterPacketList(list, 'ARP', '').map((p) => p.id), [4])
  assert.deepEqual(filterPacketList(list, 'ANOMALIES', '').map((p) => p.id), [5])
  assert.deepEqual(filterPacketList(list, 'ALL', 'Request').map((p) => p.id), [4])
})
