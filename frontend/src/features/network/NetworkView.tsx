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
  type ReactFlowInstance,
} from '@xyflow/react'
import { ExternalLink, FileText, Hash, ListChecks, MapPin, Network, Phone, Smartphone, UserRound, X, type LucideIcon } from 'lucide-react'
import { useMemo, useRef, useState } from 'react'
import { Link } from 'react-router'
import { CategoryIcon, EmptyState, ErrorState, KeyValue, LoadingBlock } from '@/components/common'
import { PersonAvatar } from '@/components/PersonAvatar'
import { Button } from '@/components/ui/button'
import { Badge, Card } from '@/components/ui/primitives'
import { RecordSheet } from '@/features/evidence/components'
import { useApi } from '@/hooks/useApi'
import { api } from '@/lib/api'
import { FINDING_STATUS, PERSON_ROLE } from '@/lib/labels'
import { cn } from '@/lib/utils'
import type { FindingStatus, NetworkData, NetworkEdge, NetworkNode } from '@/types/api'

const COLUMNS: Record<NetworkNode['type'], number> = { person: 0, statement: 1, claim: 2, evidence: 3, device: 4, phone: 4, location: 5 }
const COLUMN_TITLES = ['People', 'Statements', 'Claims', 'Evidence records', 'Devices & numbers', 'Places']
const PERSON_ROLE_TONE = Object.fromEntries(Object.values(PERSON_ROLE).map((r) => [r.label, r.tone]))
const COL_W = 238
const NODE_W = 202
const ROW_H = 84
const TOP = 44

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
  recorded: { label: 'Directly recorded', color: '#087d73', description: 'Present in an imported source record.' },
  investigator_confirmed: { label: 'Investigator-confirmed', color: '#202927', description: 'Entered or confirmed by an investigator.' },
  system_derived: { label: 'System-derived (rules)', color: '#64706c', dash: '6 4', description: 'Produced by deterministic rules (correlation engine, distance checks).' },
  ai_suggested: { label: 'AI-suggested', color: '#675a9e', dash: '2 4', description: 'Produced by an AI model and not yet confirmed.' },
}

type EntityNode = Node<{ node: NetworkNode; dim: boolean }, 'entity'>
type MapNode = EntityNode | HeadingNode
type HeadingNode = Node<{ title: string; count: number }, 'heading'>

function HeadingNodeView({ data }: NodeProps<HeadingNode>) {
  return (
    <div className="flex items-baseline gap-2 border-b-2 border-ink/80 pb-1.5 text-[13px] font-semibold text-ink" style={{ width: NODE_W }}>
      {data.title} <span className="font-normal tabular text-muted">{data.count}</span>
    </div>
  )
}

function EntityNodeView({ data, selected }: NodeProps<EntityNode>) {
  const n = data.node
  const s = TYPE_STYLE[n.type]
  const Icon = n.type === 'evidence' ? null : s.icon
  return (
    <div
      className={cn(
        'w-[202px] cursor-pointer rounded-lg border bg-surface px-2.5 py-2 shadow-card transition-[opacity,border-color] hover:border-brand',
        selected ? 'border-brand ring-2 ring-brand/30' : 'border-line',
        data.dim && 'opacity-25',
      )}
    >
      <Handle type="target" position={Position.Left} className="!size-1.5 !border-0 !bg-line-strong" />
      <div className="flex items-center gap-2">
        {n.type === 'person' ? (
          <PersonAvatar personId={n.data.person_id} name={n.label} version={n.data.photo_version} size="xs" />
        ) : (
          <span className={cn('flex size-6 shrink-0 items-center justify-center rounded-md', s.tone)}>
            {Icon ? <Icon className="size-3.5" /> : <CategoryIcon category={n.data.category ?? 'other'} className="size-3.5" />}
          </span>
        )}
        <span className="truncate text-[12.5px] font-semibold text-ink">{n.label}</span>
      </div>
      {n.sublabel && <p className="mt-1 line-clamp-2 text-[11px] leading-snug text-muted">{n.sublabel}</p>}
      <Handle type="source" position={Position.Right} className="!size-1.5 !border-0 !bg-line-strong" />
    </div>
  )
}

const nodeTypes = { entity: EntityNodeView, heading: HeadingNodeView }

/** Details of a person clicked on the map: photograph, role and everything linked to them. */
function PersonProfile({ node, data, caseId }: { node: NetworkNode; data: NetworkData; caseId: string }) {
  const byId = new Map(data.nodes.map((n) => [n.id, n]))
  const linked = data.edges
    .filter((e) => e.source === node.id || e.target === node.id)
    .map((e) => ({ edge: e, other: byId.get(e.source === node.id ? e.target : e.source) }))
    .filter((x): x is { edge: NetworkEdge; other: NetworkNode } => !!x.other)
  const groups: [string, NetworkNode['type'][]][] = [
    ['Statements', ['statement']],
    ['Phone numbers and devices', ['phone', 'device']],
    ['Places', ['location']],
    ['Mentioned in claims', ['claim']],
  ]
  const role = node.data.role || node.sublabel || 'Person'
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3 pr-6">
        <PersonAvatar personId={node.data.person_id} name={node.label} version={node.data.photo_version} size="lg" />
        <div className="min-w-0">
          <p className="truncate text-[15px] font-semibold text-ink">{node.label}</p>
          <Badge className={PERSON_ROLE_TONE[role] ?? 'bg-subtle text-ink-2'}>{role}</Badge>
        </div>
      </div>
      {node.data.notes && <p className="text-[13px] text-ink-2">{node.data.notes}</p>}
      {groups.map(([title, types]) => {
        const items = linked.filter((x) => types.includes(x.other.type))
        if (items.length === 0) return null
        return (
          <div key={title}>
            <p className="text-xs font-medium text-muted">{title}</p>
            <ul className="mt-1 space-y-1">
              {items.map(({ edge, other }) => (
                <li key={edge.id} className="text-[13px] text-ink-2">
                  <span className="font-medium text-ink">{other.label}</span>
                  <span className="text-muted"> · {edge.label}</span>
                </li>
              ))}
            </ul>
          </div>
        )
      })}
      <p className="text-xs text-faint">Links to devices and numbers are investigator-entered associations, not proof of use.</p>
      <Link to={`/cases/${caseId}`} className="inline-flex items-center gap-1.5 text-[13px] font-medium text-brand hover:text-brand-strong">
        <UserRound className="size-3.5" /> Open person details in case overview
      </Link>
    </div>
  )
}

/** Start at the top-left with the six columns filling the width, never so small that labels cannot be read. */
function startView(flow: ReactFlowInstance<MapNode, Edge>, width: number) {
  const zoom = Math.min(1, Math.max(0.72, (width - 32) / (COL_W * 5 + NODE_W)))
  void flow.setViewport({ x: 16, y: 16, zoom })
}

export function NetworkView({ caseId, timezone }: { caseId: string; timezone: string }) {
  const { data, error, loading, reload } = useApi(() => api.get<NetworkData>(`/cases/${caseId}/network`).then((r) => r.data), [caseId])
  const [bases, setBases] = useState<Set<string>>(new Set(Object.keys(BASIS)))
  const [selected, setSelected] = useState<{ kind: 'node'; node: NetworkNode } | { kind: 'edge'; edge: NetworkEdge } | null>(null)
  const [recordId, setRecordId] = useState<string | null>(null)
  const [allRecords, setAllRecords] = useState(false)
  const frame = useRef<HTMLDivElement>(null)

  // Records that appear in at least one finding (they have an edge from a claim).
  const linked = useMemo(() => {
    if (!data) return new Set<string>()
    const type = new Map(data.nodes.map((n) => [n.id, n.type]))
    const ids = new Set<string>()
    for (const e of data.edges) {
      if (type.get(e.source) === 'claim' && type.get(e.target) === 'evidence') ids.add(e.target)
      if (type.get(e.target) === 'claim' && type.get(e.source) === 'evidence') ids.add(e.source)
    }
    return ids
  }, [data])
  const recordTotal = data?.nodes.filter((n) => n.type === 'evidence').length ?? 0
  const onlyLinked = !allRecords && linked.size > 0

  const { nodes, edges } = useMemo(() => {
    if (!data) return { nodes: [] as MapNode[], edges: [] as Edge[] }
    const shown = data.nodes.filter((n) => n.type !== 'evidence' || !onlyLinked || linked.has(n.id))
    const shownIds = new Set(shown.map((n) => n.id))
    const visibleEdges = data.edges.filter((e) => bases.has(e.basis) && shownIds.has(e.source) && shownIds.has(e.target))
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
    const order = [...shown].sort((a, b) => COLUMNS[a.type] - COLUMNS[b.type] || a.label.localeCompare(b.label, undefined, { numeric: true }))
    const nodes: MapNode[] = order.map((n) => {
      const col = COLUMNS[n.type]
      const row = perCol[col]++
      return {
        id: n.id,
        type: 'entity',
        position: { x: col * COL_W, y: row * ROW_H + TOP },
        data: { node: n, dim: !!focus && !neighbours.has(n.id) },
      }
    })
    COLUMN_TITLES.forEach((title, col) =>
      nodes.push({ id: `heading-${col}`, type: 'heading', position: { x: col * COL_W, y: 0 }, data: { title, count: perCol[col] }, selectable: false, draggable: false, focusable: false }),
    )
    const chosenEdge = selected?.kind === 'edge' ? selected.edge.id : null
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
        // Labels only where the investigator is looking; otherwise they bury the map.
        label: chosenEdge === e.id || (focus && !dim) ? e.label : undefined,
        animated: warn,
        style: { stroke: color, strokeWidth: chosenEdge === e.id ? 3 : warn ? 2.2 : 1.3, strokeDasharray: b.dash, opacity: dim ? 0.08 : focus || warn || chosenEdge === e.id ? 1 : 0.55 },
        labelStyle: { fontSize: 11, fill: '#414c49' },
        labelBgStyle: { fill: '#ffffff', fillOpacity: 0.9 },
        markerEnd: { type: MarkerType.ArrowClosed, color, width: 14, height: 14 },
        data: { edge: e },
      }
    })
    return { nodes, edges }
  }, [data, bases, selected, onlyLinked, linked])

  if (error) return <ErrorState message={error} onRetry={reload} />
  if (loading && !data) return <LoadingBlock rows={8} />
  if (!data || data.nodes.length === 0) return <EmptyState icon={Network} title="No relationships yet">Add people, statements and evidence, then run the analysis.</EmptyState>

  return (
    <div className="space-y-4">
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
          {linked.size > 0 && linked.size < recordTotal && (
            <label className="flex cursor-pointer items-center gap-2 text-xs text-ink-2 sm:ml-auto">
              <input type="checkbox" className="accent-brand" checked={allRecords} onChange={(e) => setAllRecords(e.target.checked)} />
              Show all {recordTotal} records (now {onlyLinked ? `${linked.size} used in findings` : 'all'})
            </label>
          )}
        </div>
        <div ref={frame} className="relative h-[min(72vh,760px)] min-h-[520px]">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            nodeTypes={nodeTypes}
            onInit={(flow) => startView(flow, frame.current?.clientWidth ?? 1100)}
            minZoom={0.2}
            zoomOnScroll={false}
            preventScrolling={false}
            nodesConnectable={false}
            onNodeClick={(_, n) => n.type === 'entity' && setSelected({ kind: 'node', node: n.data.node })}
            onEdgeClick={(_, e) => setSelected({ kind: 'edge', edge: (e.data as { edge: NetworkEdge }).edge })}
            onPaneClick={() => setSelected(null)}
          >
            <Background gap={24} size={1} color="#d9e0dc" />
            <Controls showInteractive={false} />
          </ReactFlow>
          {selected && (
            <div className="scroll-thin absolute inset-x-3 bottom-3 max-h-[60%] overflow-y-auto rounded-xl border border-line bg-surface p-4 shadow-pop sm:inset-x-auto sm:right-3 sm:top-3 sm:bottom-auto sm:max-h-[calc(100%-1.5rem)] sm:w-[310px]">
              <Button size="icon-sm" variant="ghost" className="absolute right-2 top-2" aria-label="Close details" onClick={() => setSelected(null)}>
                <X />
              </Button>
              {selected?.kind === 'node' && selected.node.type === 'person' && (
                <PersonProfile node={selected.node} data={data} caseId={caseId} />
              )}
              {selected?.kind === 'node' && selected.node.type !== 'person' && (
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
            </div>
          )}
        </div>
        <p className="border-t border-line px-4 py-2.5 text-xs text-muted">Click an item to trace its relationships, or a line to see what it is based on. Drag to move around; use the buttons to zoom.</p>
      </Card>

      <ul className="grid gap-x-8 gap-y-2 px-1 text-[13px] leading-relaxed text-muted md:grid-cols-3">
        <li>
          <b className="font-semibold text-warn">Amber, moving lines</b> join a claim to a record in a potential contradiction.
        </li>
        <li>
          <b className="font-semibold text-ok">Green lines</b> join a claim to a record in a consistent finding.
        </li>
        <li>A device or number linked to a person is an investigator’s association, not proof of who used it.</li>
      </ul>
      <RecordSheet recordId={recordId} tz={timezone} onClose={() => setRecordId(null)} />
    </div>
  )
}
