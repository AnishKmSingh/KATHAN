import { FileText, Mic, Video, type LucideIcon } from 'lucide-react'
import type { Basis } from '@/lib/evidenceMap'

/** What a relationship rests on. Solid lines are recorded or confirmed; broken lines still need a person to check them. */
export const BASIS: Record<Basis, { label: string; color: string; dash?: string; tone: string; description: string }> = {
  recorded: { label: 'Directly recorded', color: '#087d73', tone: 'text-brand-strong', description: 'Present in an imported source record.' },
  investigator_confirmed: { label: 'Investigator-confirmed', color: '#202927', tone: 'text-ink', description: 'Entered or confirmed by an investigator.' },
  system_derived: { label: 'System-derived', color: '#64706c', dash: '6 4', tone: 'text-muted', description: 'Produced by fixed rules, such as comparing times and distances. Check it against the records.' },
  ai_suggested: { label: 'AI-suggested', color: '#675a9e', dash: '2 4', tone: 'text-ai', description: 'Suggested by an AI model. Not a verified fact until an investigator confirms it.' },
}
export const BASES = Object.keys(BASIS) as Basis[]

/** How a record relates to a claim, in plain words. */
export const RELATION: Record<string, { label: string; tone: string }> = {
  potential_contradiction: { label: 'May conflict', tone: 'bg-warn-soft text-warn' },
  consistent: { label: 'Consistent', tone: 'bg-ok-soft text-ok' },
  insufficient_evidence: { label: 'Related, not conclusive', tone: 'bg-subtle text-ink-2' },
  unverifiable: { label: 'Related, not comparable', tone: 'bg-subtle text-ink-2' },
  context: { label: 'Background', tone: 'bg-subtle text-muted' },
}

const STATEMENT_KIND: Record<string, { label: string; icon: LucideIcon }> = {
  audio: { label: 'Audio recording', icon: Mic },
  video: { label: 'Video recording', icon: Video },
}
export const statementKind = (type: string) => STATEMENT_KIND[type] ?? { label: 'Written statement', icon: FileText }
