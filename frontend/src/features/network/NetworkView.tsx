import '@xyflow/react/dist/style.css'
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react'
import { ExternalLink, FileText, Hash, ListChecks, MapPin, Network, Phone, Smartphone, UserRound, type LucideIcon } from 'lucide-react'
import { useMemo, useState } from 'react'
import { CategoryIcon, EmptyState, ErrorState, KeyValue, LoadingBlock } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Badge, Card } from '@/components/ui/primitives'
import { RecordSheet } from '@/features/evidence/components'
import { useApi } from '@/hooks/useApi'
import { api } from '@/lib/api'
import { FINDING_STATUS } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { FindingStatus, NetworkData, NetworkEdge, NetworkNode } from '@/types/api'

const COLUMNS: Record<NetworkNode['type'], number> = { person: 0, statement: 1, claim: 2, evidence: 3, device: 4, phone: 4, location: 5 }
const COLUMN_TITLES = ['People', 'Statements', 'Claims', 'Evidence records', 'Devices & numbers', 'Places']
const COL_W = 290
const ROW_H = 86

const TYPE_STYLE: Record<NetworkNode['type'], { icon: LucideIcon; tone: string; label: string }> = {
  person: { icon: UserRound, tone: 'bg-ink text-white', label: 'Person' },
  statement: { icon: FileText, tone: 'bg-subtle text-ink-2', label: 'Statement' },
  claim: { icon: ListChecks, tone: 'bg-ai-soft text-ai', label: 'Claim' },
  evidence: { icon: Hash, tone: 'bg-brand-soft text-brand-strong', label: 'Evidence record' },
  device: { icon: Smartphone, tone: 'bg-subtle text-ink-2', label: 'Device' },
  phone: { icon: Phone, tone: 'bg-subtle text-ink-2', label: 'Phone number' },
  location: { icon: MapPin, tone: 'bg-subtle text-ink-2', label: 'Place' },
}

export const BASIS: Record<NetworkEdge['basis'], { label: string; color: string; dash?: string; description: string }> = {
  recorded: { label: 'Directly recorded', color: '#0f766e', description: 'Present in an imported source record.' },
  investigator_confirmed: { label: 'Investigator-confirmed', color: '#1d2327', description: 'Entered or confirmed by an investigator.' },
  system_derived: { label: 'System-derived (rules)', color: '#6b747b', dash: '6 4', description: 'Produced by deterministic rules (correlation engine, distance checks).' },
  ai_suggested: { label: 'AI-suggested', color: '#6d4fc2', dash: '2 4', description: 'Produced by an AI model and not yet confirmed.' },
}

type EntityNode = Node<{ node: NetworkNode; dim: boolean }, 'entity'>

function EntityNodeView({ data, selected }: NodeProps<EntityNode>) {
  const n = data.node
  const s = TYPE_STYLE[n.type]
  const Icon = n.type === 'evidence' ? null : s.icon
  return (
    <div
      className={cn(
        'w-[230px] rounded-lg border bg-surface px-3 py-2 shadow-card transition-opacity',
        selected ? 'border-brand ring-2 ring-brand/30' : 'border-line',
        data.dim && 'opacity-30',
      )}
    >
      <Handle type="target" position={Position.Left} className="!size-1.5 !border-0 !bg-line-strong" />
      <div className="flex items-center gap-2">
        <span className={cn('flex size-6 shrink-0 items-center justify-center rounded-md', s.tone)}>
          {Icon ? <Icon className="size-3.5" /> : <CategoryIcon category={n.data.category ?? 'other'} className="size-3.5" />}
        </span>
        <span className="truncate text-[12.5px] font-semibold text-ink">{n.label}</span>
      </div>
      {n.sublabel && <p className="mt-1 line-clamp-2 text-[11px] leading-snug text-muted">{n.sublabel}</p>}
      <Handle type="source" position={Position.Right} className="!size-1.5 !border-0 !bg-line-strong" />
    </div>
  )
}

const nodeTypes = { entity: EntityNodeView }

export function NetworkView({ caseId, timezone }: { caseId: string; timezone: string }) {
  const { data, error, loading, reload } = useApi(() => api.get<NetworkData>(`/cases/${caseId}/network`).then((r) => r.data), [caseId])
  const [bases, setBases] = useState<Set<string>>(new Set(Object.keys(BASIS)))
  const [selected, setSelected] = useState<{ kind: 'node'; node: NetworkNode } | { kind: 'edge'; edge: NetworkEdge } | null>(null)
  const [recordId, setRecordId] = useState<string | null>(null)

  const { nodes, edges } = useMemo(() => {
    if (!data) return { nodes: [] as EntityNode[], edges: [] as Edge[] }
    const visibleEdges = data.edges.filter((e) => bases.has(e.basis))
    const focus = selected?.kind === 'node' ? selected.node.id : null
    const neighbours = new Set<string>()
    if (focus) {
      neighbours.add(focus)
      for (const e of visibleEdges) {
        if (e.source === focus) neighbours.add(e.target)
        if (e.target === focus) neighbours.add(e.source)
      }
    }
    const perCol: number[] = [0, 0, 0, 0, 0, 0]
    const order = [...data.nodes].sort((a, b) => COLUMNS[a.type] - COLUMNS[b.type] || a.label.localeCompare(b.label, undefined, { numeric: true }))
    const nodes: EntityNode[] = order.map((n) => {
      const col = COLUMNS[n.type]
      const row = perCol[col]++
      return {
        id: n.id,
        type: 'entity',
        position: { x: col * COL_W, y: row * ROW_H + 30 },
        data: { node: n, dim: !!focus && !neighbours.has(n.id) },
      }
    })
    const edges: Edge[] = visibleEdges.map((e) => {
      const b = BASIS[e.basis]
      const warn = e.status === 'potential_contradiction'
      const ok = e.status === 'consistent'
      const color = warn ? '#a4560a' : ok ? '#177245' : b.color
      const dim = !!focus && e.source !== focus && e.target !== focus
      return {
        id: e.id,
        source: e.source,
        target: e.target,
        label: e.label,
        animated: warn,
        style: { stroke: color, strokeWidth: warn ? 2.2 : 1.4, strokeDasharray: b.dash, opacity: dim ? 0.15 : 1 },
        labelStyle: { fontSize: 10, fill: '#3f474d' },
        labelBgStyle: { fill: '#ffffff', fillOpacity: 0.9 },
        markerEnd: { type: MarkerType.ArrowClosed, color, width: 14, height: 14 },
        data: { edge: e },
      }
    })
    return { nodes, edges }
  }, [data, bases, selected])

  if (error) return <ErrorState message={error} onRetry={reload} />
  if (loading && !data) return <LoadingBlock rows={8} />
  if (!data || data.nodes.length === 0) return <EmptyState icon={Network} title="No relationships yet">Add people, statements and evidence, then run the analysis.</EmptyState>

  const maxRows = Math.max(...[0, 1, 2, 3, 4, 5].map((c) => data.nodes.filter((n) => COLUMNS[n.type] === c).length))

  return (
    <div className="grid gap-4 xl:grid-cols-[1fr_320px]">
      <Card className="overflow-hidden">
        <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2.5">
          <span className="text-xs font-medium text-muted">Relationship basis:</span>
          {(Object.keys(BASIS) as NetworkEdge['basis'][]).map((k) => {
            const count = data.edges.filter((e) => e.basis === k).length
            return (
              <button
                key={k}
                onClick={() =>
                  setBases((s) => {
                    const n = new Set(s)
                    if (n.has(k)) n.delete(k)
                    else n.add(k)
                    return n
                  })
                }
                className={cn('flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium', bases.has(k) ? 'border-ink/20 bg-surface text-ink' : 'border-line bg-canvas text-faint')}
              >
                <svg width="22" height="6" aria-hidden="true">
                  <line x1="0" y1="3" x2="22" y2="3" stroke={BASIS[k].color} strokeWidth="2" strokeDasharray={BASIS[k].dash} />
                </svg>
                {BASIS[k].label} <span className="text-faint">{count}</span>
              </button>
            )
          })}
        </div>
        <div className="relative" style={{ height: Math.max(560, Math.min(900, maxRows * ROW_H + 120)) }}>
          <div className="pointer-events-none absolute inset-x-0 top-2 z-10 hidden gap-0 px-[52px] text-[10.5px] font-semibold uppercase tracking-wider text-faint lg:flex">
            {COLUMN_TITLES.map((t) => (
              <span key={t} className="flex-1">{t}</span>
            ))}
          </div>
          <ReactFlow
            nodes={nodes}
            edges={edges}
            nodeTypes={nodeTypes}
            fitView
            fitViewOptions={{ padding: 0.12 }}
            minZoom={0.2}
            nodesConnectable={false}
            onNodeClick={(_, n) => setSelected({ kind: 'node', node: (n as EntityNode).data.node })}
            onEdgeClick={(_, e) => setSelected({ kind: 'edge', edge: (e.data as { edge: NetworkEdge }).edge })}
            onPaneClick={() => setSelected(null)}
            proOptions={{ hideAttribution: true }}
          >
            <Background gap={24} size={1} color="#e4e6e3" />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
      </Card>

      <div className="space-y-4">
        <Card className="p-4">
          {!selected && (
            <div className="text-[13px] text-muted">
              <p className="font-medium text-ink">Select a node or a relationship</p>
              <p className="mt-1">Every relationship states its basis — whether it is directly recorded, confirmed by an investigator, derived by rules or suggested by AI.</p>
            </div>
          )}
          {selected?.kind === 'node' && (
            <div className="space-y-3">
              <Badge className={TYPE_STYLE[selected.node.type].tone}>{TYPE_STYLE[selected.node.type].label}</Badge>
              <p className="text-[15px] font-semibold text-ink">{selected.node.label}</p>
              {selected.node.sublabel && <p className="text-[13px] text-ink-2">{selected.node.sublabel}</p>}
              <KeyValue items={Object.entries(selected.node.data).filter(([k]) => !k.endsWith('_id')).map(([k, v]) => [k.replaceAll('_', ' '), String(v)])} />
              <p className="text-xs text-muted">{data.edges.filter((e) => e.source === selected.node.id || e.target === selected.node.id).length} relationships</p>
              {selected.node.type === 'evidence' && (
                <Button size="sm" variant="secondary" onClick={() => setRecordId(selected.node.data.record_id)}>
                  <ExternalLink /> Inspect source record
                </Button>
              )}
            </div>
          )}
          {selected?.kind === 'edge' && (
            <div className="space-y-3">
              <p className="text-xs text-muted">Relationship</p>
              <p className="text-[14px] font-semibold text-ink">
                {data.nodes.find((n) => n.id === selected.edge.source)?.label} <span className="font-normal text-muted">— {selected.edge.label} →</span>{' '}
                {data.nodes.find((n) => n.id === selected.edge.target)?.label}
              </p>
              <div className="flex flex-wrap gap-1.5">
                <Badge className="bg-subtle text-ink-2">{BASIS[selected.edge.basis].label}</Badge>
                {selected.edge.status && selected.edge.status !== 'context' && (
                  <Badge className={FINDING_STATUS[selected.edge.status as FindingStatus]?.tone}>{FINDING_STATUS[selected.edge.status as FindingStatus]?.label}</Badge>
                )}
                {selected.edge.status === 'context' && <Badge className="bg-subtle text-muted">context only</Badge>}
              </div>
              <div>
                <p className="text-xs font-medium text-muted">Basis</p>
                <p className="mt-0.5 text-[13px] text-ink-2">{selected.edge.basis_detail}</p>
              </div>
              <p className="text-xs text-faint">{BASIS[selected.edge.basis].description}</p>
            </div>
          )}
        </Card>
        <Card className="p-4 text-xs text-muted">
          <p className="mb-2 font-medium text-ink">Reading the network</p>
          <ul className="space-y-1.5">
            <li>• Amber animated lines connect a claim to a record in a <b className="text-warn">potential contradiction</b>.</li>
            <li>• Green lines connect a claim to a record in a <b className="text-ok">consistent</b> finding.</li>
            <li>• A device or number linked to a person is an investigator-entered association, not proof of who used it.</li>
            <li>• Click a node to highlight its direct relationships.</li>
          </ul>
        </Card>
      </div>
      <RecordSheet recordId={recordId} tz={timezone} onClose={() => setRecordId(null)} />
    </div>
  )
}
